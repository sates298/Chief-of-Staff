from __future__ import annotations

import os
import stat
import threading
import uuid
from pathlib import Path
from typing import Callable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


_MAGIC = b"COSC1"
_NONCE_BYTES = 12
_KEY_BYTES = 32


class CredentialStoreError(Exception):
    """Safe-to-report credential file failure; never includes file contents."""


class CredentialStoreLocked(CredentialStoreError):
    pass


class CredentialStoreUnavailable(CredentialStoreError):
    pass


class CredentialStoreMissing(CredentialStoreUnavailable):
    pass


class CredentialStoreCorrupt(CredentialStoreError):
    pass


def _reference_path(directory: Path, credential_ref: str) -> Path:
    try:
        normalized = str(uuid.UUID(credential_ref))
    except (ValueError, AttributeError, TypeError):
        raise CredentialStoreUnavailable("credential reference is invalid") from None
    if normalized != credential_ref:
        raise CredentialStoreUnavailable("credential reference is invalid")
    return directory / f"{normalized}.bin"


def _temporary_path(directory: Path, credential_ref: str) -> Path:
    return directory / f".{credential_ref}.tmp"


class CredentialStore:
    """AES-GCM encrypted files under opaque credential references."""

    def __init__(
        self,
        directory: Path,
        get_key: Callable[[], bytes | None],
        associated_context: str,
    ):
        if (
            not associated_context.isascii()
            or not 1 <= len(associated_context) <= 64
            or not all(
                character.isalnum() or character in "._-"
                for character in associated_context
            )
        ):
            raise ValueError("associated credential context is invalid")
        self.directory = Path(directory)
        self._get_key = get_key
        self._associated_context = associated_context
        self._lock = threading.RLock()

    def _key(self) -> bytes:
        key = self._get_key()
        if key is None:
            raise CredentialStoreLocked("credential encryption key is locked")
        if not isinstance(key, bytes) or len(key) != _KEY_BYTES:
            raise CredentialStoreUnavailable("credential encryption key is unavailable")
        return key

    def _ensure_directory(self) -> None:
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = self.directory.stat()
        except OSError:
            raise CredentialStoreUnavailable("credential directory is unavailable") from None
        if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700:
            raise CredentialStoreUnavailable("credential directory permissions are unsafe")
        if info.st_uid != os.geteuid():
            raise CredentialStoreUnavailable("credential directory ownership is unsafe")

    @staticmethod
    def _check_private_file(path: Path) -> bool:
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        except OSError:
            raise CredentialStoreUnavailable("credential file could not be inspected") from None
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_uid != os.geteuid()
        ):
            raise CredentialStoreUnavailable("credential file permissions are unsafe")
        return True

    def _decrypt_path(self, path: Path, credential_ref: str, key: bytes) -> bytes:
        descriptor = -1
        try:
            # O_NONBLOCK: a planted FIFO must not hang open(); harmless for regular files.
            descriptor = os.open(
                path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
            )
            # Check the opened inode itself, not the path, so a swap after the check is impossible.
            info = os.fstat(descriptor)
            if (
                not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.geteuid()
            ):
                raise CredentialStoreUnavailable("credential file permissions are unsafe")
            ciphertext = bytearray()
            while chunk := os.read(descriptor, 4096):
                ciphertext.extend(chunk)
        except FileNotFoundError:
            raise CredentialStoreMissing("credential file is missing") from None
        except CredentialStoreError:
            raise
        except OSError:
            raise CredentialStoreUnavailable("credential file is unavailable") from None
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        if len(ciphertext) < len(_MAGIC) + _NONCE_BYTES + 16 or not ciphertext.startswith(_MAGIC):
            raise CredentialStoreCorrupt("credential file is corrupt or uses another key")
        nonce_start = len(_MAGIC)
        nonce = bytes(ciphertext[nonce_start : nonce_start + _NONCE_BYTES])
        encrypted = bytes(ciphertext[nonce_start + _NONCE_BYTES :])
        associated_data = (
            f"cos:credential:v1:{self._associated_context}:{credential_ref}".encode("ascii")
        )
        try:
            return AESGCM(key).decrypt(nonce, encrypted, associated_data)
        except InvalidTag:
            raise CredentialStoreCorrupt("credential file is corrupt or uses another key") from None

    def _read_path(self, path: Path, credential_ref: str, key: bytes) -> str:
        try:
            return self._decrypt_path(path, credential_ref, key).decode("utf-8")
        except UnicodeDecodeError:
            raise CredentialStoreCorrupt("credential file is corrupt or uses another key") from None

    def read(self, credential_ref: str) -> str:
        with self._lock:
            key = self._key()
            self._ensure_directory()
            return self._read_path(_reference_path(self.directory, credential_ref), credential_ref, key)

    def verify(self, credential_ref: str) -> None:
        """Authenticate a credential with the current key without materializing the token."""
        with self._lock:
            key = self._key()
            self._ensure_directory()
            self._decrypt_path(_reference_path(self.directory, credential_ref), credential_ref, key)

    def write(self, credential_ref: str, refresh_token: str) -> None:
        if not isinstance(refresh_token, str) or not refresh_token:
            raise CredentialStoreUnavailable("refresh token is empty")
        try:
            plaintext = refresh_token.encode("utf-8")
            path = _reference_path(self.directory, credential_ref)
        except (UnicodeEncodeError, CredentialStoreError):
            raise CredentialStoreUnavailable("refresh token or reference is invalid") from None

        with self._lock:
            key = self._key()
            self._ensure_directory()
            if self._check_private_file(path):
                self._decrypt_path(path, credential_ref, key)
            temporary = _temporary_path(self.directory, credential_ref)
            if self._check_private_file(temporary):
                try:
                    temporary.unlink()
                except OSError:
                    raise CredentialStoreUnavailable(
                        "staged credential file could not be removed"
                    ) from None
            nonce = os.urandom(_NONCE_BYTES)
            associated_data = (
                f"cos:credential:v1:{self._associated_context}:{credential_ref}".encode("ascii")
            )
            encrypted = AESGCM(key).encrypt(nonce, plaintext, associated_data)
            payload = _MAGIC + nonce + encrypted
            descriptor = -1
            try:
                descriptor = os.open(
                    temporary,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                    0o600,
                )
                os.fchmod(descriptor, 0o600)
                view = memoryview(payload)
                while view:
                    written = os.write(descriptor, view)
                    view = view[written:]
                os.fsync(descriptor)
                os.close(descriptor)
                descriptor = -1
                os.replace(temporary, path)
                directory_fd = os.open(self.directory, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                raise CredentialStoreUnavailable("credential file could not be saved") from None
            finally:
                if descriptor >= 0:
                    os.close(descriptor)
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    def remove(self, credential_ref: str) -> None:
        """Delete encrypted files without decrypting, including interrupted writes."""
        with self._lock:
            self._ensure_directory()
            path = _reference_path(self.directory, credential_ref)
            temporary = _temporary_path(self.directory, credential_ref)
            files = [
                candidate
                for candidate in (path, temporary)
                if self._check_private_file(candidate)
            ]
            try:
                for candidate in files:
                    candidate.unlink()
                if files:
                    directory_fd = os.open(self.directory, os.O_RDONLY)
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
            except OSError:
                raise CredentialStoreUnavailable("credential file could not be removed") from None
