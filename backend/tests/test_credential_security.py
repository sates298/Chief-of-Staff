from __future__ import annotations

import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.security.credential_store import (
    CredentialStore,
    CredentialStoreCorrupt,
    CredentialStoreMissing,
    CredentialStoreUnavailable,
)
from app.security.key_handoff import (
    KeyHandoff,
    credential_directory_is_empty,
    receive_key,
)


class CredentialStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name) / "credentials"
        self.key = os.urandom(32)

    def store(self, key: bytes | None = None, context: str = "google.refresh") -> CredentialStore:
        encryption_key = self.key if key is None else key
        return CredentialStore(self.directory, lambda: encryption_key, context)

    def test_encrypted_entry_survives_store_restart_and_context_binding(self) -> None:
        credential_ref = "2f7df9e8-e55b-4a60-a3d0-9abddf8e05c1"
        token = "refresh-token-never-used-as-a-filename"
        self.store().write(credential_ref, token)

        restarted = CredentialStore(self.directory, lambda: self.key, "google.refresh")
        self.assertEqual(restarted.read(credential_ref), token)
        self.assertEqual(os.stat(self.directory).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(self.directory / f"{credential_ref}.bin").st_mode & 0o777, 0o600)
        self.assertNotIn(token, str(next(self.directory.iterdir())))
        with self.assertRaises(CredentialStoreCorrupt):
            CredentialStore(self.directory, lambda: self.key, "other.purpose").read(credential_ref)

    def test_wrong_key_and_tampered_ciphertext_fail_closed_without_overwrite(self) -> None:
        credential_ref = "01ef10c8-9d63-4aca-935b-b6e672c8718a"
        store = self.store()
        store.write(credential_ref, "refresh-token")
        path = self.directory / f"{credential_ref}.bin"
        original_ciphertext = path.read_bytes()
        with self.assertRaises(CredentialStoreCorrupt):
            self.store(os.urandom(32)).read(credential_ref)
        with self.assertRaises(CredentialStoreCorrupt):
            self.store(os.urandom(32)).write(credential_ref, "replacement-token")
        self.assertEqual(path.read_bytes(), original_ciphertext)

        ciphertext = bytearray(original_ciphertext)
        ciphertext[-1] ^= 0x01
        path.write_bytes(ciphertext)
        path.chmod(0o600)
        corrupt_ciphertext = path.read_bytes()
        with self.assertRaises(CredentialStoreCorrupt):
            store.read(credential_ref)
        with self.assertRaises(CredentialStoreCorrupt):
            store.write(credential_ref, "replacement-token")
        self.assertEqual(path.read_bytes(), corrupt_ciphertext)

    def test_interrupted_update_preserves_previous_ciphertext_and_token(self) -> None:
        credential_ref = "741eb3c0-cf9a-4f6e-9cb0-a682d4963114"
        store = self.store()
        store.write(credential_ref, "old-refresh-token")
        path = self.directory / f"{credential_ref}.bin"
        previous_ciphertext = path.read_bytes()

        with patch("app.security.credential_store.os.fsync", side_effect=OSError("disk error")):
            with self.assertRaises(CredentialStoreUnavailable):
                store.write(credential_ref, "new-refresh-token")

        self.assertEqual(path.read_bytes(), previous_ciphertext)
        self.assertEqual(store.read(credential_ref), "old-refresh-token")
        self.assertEqual(list(self.directory.glob(".*.tmp")), [])

    def test_remove_is_scoped_to_one_opaque_reference(self) -> None:
        first = "4f8a4612-c5aa-4ba8-978a-1042b7054c18"
        second = "996a3715-4c91-4ee8-8351-82bf0d62f125"
        store = self.store()
        store.write(first, "first-refresh-token")
        store.write(second, "second-refresh-token")

        store.remove(first)

        with self.assertRaises(CredentialStoreMissing):
            store.read(first)
        self.assertEqual(store.read(second), "second-refresh-token")


class KeyHandoffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name) / "handoff"
        self.directory.mkdir(mode=0o700)
        self.directory.chmod(0o700)
        self.path = self.directory / "unlock.key"

    def test_reader_never_observes_staging_file_and_consumes_published_key(self) -> None:
        key = os.urandom(32)
        real_link = os.link
        observations: list[bytes | None] = []

        def inspect_before_publish(source, destination, *args, **kwargs):
            observations.append(KeyHandoff(self.path).get_key())
            return real_link(source, destination, *args, **kwargs)

        with patch("app.security.key_handoff.os.link", side_effect=inspect_before_publish):
            receive_key(self.path, io.BytesIO(key))

        self.assertEqual(observations, [None])
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        handoff = KeyHandoff(self.path)
        self.assertEqual(handoff.get_key(), key)
        self.assertFalse(self.path.exists())
        self.assertEqual(handoff.get_key(), key)

    def test_bad_length_and_second_pending_key_do_not_replace_first(self) -> None:
        with self.assertRaises(CredentialStoreUnavailable):
            receive_key(self.path, io.BytesIO(b"short"))
        self.assertFalse(self.path.exists())

        first = os.urandom(32)
        receive_key(self.path, io.BytesIO(first))
        with self.assertRaises(CredentialStoreUnavailable):
            receive_key(self.path, io.BytesIO(os.urandom(32)))
        self.assertEqual(KeyHandoff(self.path).get_key(), first)

    def test_republishing_the_cached_key_is_idempotent_and_consumed(self) -> None:
        key = os.urandom(32)
        receive_key(self.path, io.BytesIO(key))
        handoff = KeyHandoff(self.path)
        self.assertEqual(handoff.get_key(), key)

        receive_key(self.path, io.BytesIO(key))
        self.assertTrue(self.path.exists())
        self.assertEqual(handoff.get_key(), key)
        self.assertFalse(self.path.exists())

    def test_different_published_key_fails_closed_until_restart(self) -> None:
        key = os.urandom(32)
        receive_key(self.path, io.BytesIO(key))
        handoff = KeyHandoff(self.path)
        self.assertEqual(handoff.get_key(), key)

        receive_key(self.path, io.BytesIO(os.urandom(32)))
        self.assertIsNone(handoff.get_key())
        self.assertEqual(handoff.state, "unavailable")
        self.assertFalse(self.path.exists())

        receive_key(self.path, io.BytesIO(key))
        self.assertIsNone(handoff.get_key())
        self.assertFalse(self.path.exists())

        receive_key(self.path, io.BytesIO(key))
        self.assertEqual(KeyHandoff(self.path).get_key(), key)
        self.assertFalse(self.path.exists())

    def test_key_creation_guard_detects_hidden_staging_files_and_uninspectable_paths(self) -> None:
        vault = self.directory / "vault"
        vault.mkdir(mode=0o700)
        vault.chmod(0o700)
        self.assertTrue(credential_directory_is_empty(vault))

        (vault / ".credential-stage.tmp").write_bytes(os.urandom(40))
        self.assertFalse(credential_directory_is_empty(vault))
        self.assertFalse(credential_directory_is_empty(vault / "missing"))


if __name__ == "__main__":
    unittest.main()
