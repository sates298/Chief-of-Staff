from __future__ import annotations

import io
import os
from pathlib import Path
import tempfile
import threading
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from app.domain.accounts import GoogleAuthorization, SourceAccount
from app.integrations.google_auth import (
    GOOGLE_SCOPES,
    GoogleAuthError,
    GoogleIdentity,
    GoogleGrant,
    RefreshedAccess,
)
from app.persistence.sqlite import SQLiteStore
from app.security.credential_store import CredentialStore, CredentialStoreUnavailable
from app.security.google_accounts import AuthorizationFailure, GoogleAccountService
from app.security.key_handoff import KeyHandoff, receive_key


class FakeGoogle:
    def __init__(self) -> None:
        self.exchange_results: list[GoogleGrant | GoogleAuthError] = []
        self.identities: dict[str, GoogleIdentity | GoogleAuthError] = {}
        self.refresh_results: list[RefreshedAccess | GoogleAuthError] = []
        self.revoke_result = True
        self.revoked_tokens: list[str] = []
        self.last_state: str | None = None
        self.last_nonce: str | None = None
        self.exchange_entered: threading.Event | None = None
        self.exchange_continue: threading.Event | None = None

    def configured(self) -> bool:
        return True

    def authorization_url(self, *, state: str, nonce: str, code_verifier: str) -> str:
        self.last_state = state
        self.last_nonce = nonce
        return f"https://accounts.google.com/o/oauth2/v2/auth?state={state}"

    def exchange(self, code: str, *, state: str, code_verifier: str) -> GoogleGrant:
        if self.exchange_entered is not None:
            self.exchange_entered.set()
            if self.exchange_continue is not None:
                self.exchange_continue.wait(timeout=5)
        result = self.exchange_results.pop(0)
        if isinstance(result, GoogleAuthError):
            raise result
        return result

    def verify_identity(self, id_token: str, *, nonce: str) -> GoogleIdentity:
        result = self.identities[id_token]
        if isinstance(result, GoogleAuthError):
            raise result
        return result

    def refresh(self, refresh_token: str) -> RefreshedAccess:
        result = self.refresh_results.pop(0)
        if isinstance(result, GoogleAuthError):
            raise result
        return result

    def revoke(self, refresh_token: str) -> bool:
        self.revoked_tokens.append(refresh_token)
        return self.revoke_result


class GoogleAccountLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.database = SQLiteStore(root / "brief.sqlite3")
        self.database.initialize()
        self.credentials_path = root / "credentials"
        self.credentials_path.mkdir(mode=0o700)
        self.credentials_path.chmod(0o700)
        handoff_directory = root / "handoff"
        handoff_directory.mkdir(mode=0o700)
        handoff_directory.chmod(0o700)
        self.key = os.urandom(32)
        key_path = handoff_directory / "unlock.key"
        receive_key(key_path, io.BytesIO(self.key))
        self.key_handoff = KeyHandoff(key_path)
        self.credential_store = CredentialStore(
            self.credentials_path,
            self.key_handoff.get_key,
            associated_context="google.refresh",
        )
        self.google = FakeGoogle()
        self.service = GoogleAccountService(
            self.database,
            self.key_handoff,
            self.credential_store,
            self.google,
        )
        self.session_id, _, _ = self.service.browser_session(None)
        self._grant_index = 0

    def queue_grant(
        self,
        subject: str,
        email: str,
        refresh_token: str | None,
        scopes: frozenset[str] = frozenset(GOOGLE_SCOPES),
    ) -> GoogleGrant:
        self._grant_index += 1
        grant = GoogleGrant(
            access_token=f"access-{self._grant_index}",
            refresh_token=refresh_token,
            id_token=f"id-token-{self._grant_index}",
            granted_scopes=scopes,
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        self.google.exchange_results.append(grant)
        self.google.identities[grant.id_token] = GoogleIdentity(subject=subject, email=email)
        return grant

    def begin(self, account_id: str | None = None, session_id: str | None = None) -> str:
        self.service.begin_authorization(session_id or self.session_id, account_id)
        assert self.google.last_state is not None
        return self.google.last_state

    def callback(self, state: str, session_id: str | None = None) -> str:
        return self.service.complete_callback(
            session_id or self.session_id,
            state=state,
            code="test-authorization-code",
            error=None,
            error_subtype=None,
        )

    def connect(self, subject: str, email: str, refresh_token: str) -> tuple[SourceAccount, GoogleAuthorization]:
        self.queue_grant(subject, email, refresh_token)
        state = self.begin()
        self.assertEqual(self.callback(state), "connected")
        result = self.database.get_google_authorization(
            self.database.find_google_account(subject).id
        )
        assert result is not None
        return result

    def test_reconnect_preserves_stable_ids_and_reference_and_isolates_accounts(self) -> None:
        first_account, first_authorization = self.connect(
            "google-sub-1", "one@example.test", "refresh-one"
        )
        second_account, second_authorization = self.connect(
            "google-sub-2", "two@example.test", "refresh-two"
        )
        self.queue_grant("google-sub-1", "updated@example.test", "rotated-refresh-one")
        state = self.begin(first_account.id)
        self.assertEqual(self.callback(state), "connected")

        refreshed = self.database.get_google_authorization(first_account.id)
        self.assertIsNotNone(refreshed)
        assert refreshed is not None
        self.assertEqual(refreshed[0].id, first_account.id)
        self.assertEqual(refreshed[1].id, first_authorization.id)
        self.assertEqual(refreshed[1].credential_ref, first_authorization.credential_ref)
        self.assertEqual(self.credential_store.read(refreshed[1].credential_ref), "rotated-refresh-one")
        self.assertEqual(self.credential_store.read(second_authorization.credential_ref), "refresh-two")
        self.assertNotEqual(first_account.id, second_account.id)
        self.assertEqual(len(self.database.list_google_authorizations()), 2)
        self.assertEqual(refreshed[0].display_name, "updated@example.test")

    def test_status_handles_persisted_scope_tuple(self) -> None:
        account, _ = self.connect("google-sub", "owner@example.test", "refresh-token")

        vault_status, client_configured, accounts = self.service.status()

        self.assertEqual(vault_status, "unlocked")
        self.assertTrue(client_configured)
        self.assertEqual(accounts[0].id, account.id)
        self.assertEqual(accounts[0].authorization_status, "connected")
        self.assertEqual(accounts[0].credential_status, "available")

    def test_denial_wrong_account_and_invalid_grant_do_not_replace_previous_credential(self) -> None:
        account, authorization = self.connect("google-sub", "owner@example.test", "usable-token")
        credential_ref = authorization.credential_ref
        assert credential_ref is not None

        denied_state = self.begin(account.id)
        denial = self.service.complete_callback(
            self.session_id,
            state=denied_state,
            code=None,
            error="access_denied",
            error_subtype=None,
        )
        self.assertEqual(denial, "authorization_denied")
        self.assertEqual(self.credential_store.read(credential_ref), "usable-token")
        current = self.database.get_google_authorization(account.id)
        self.assertIsNotNone(current)
        assert current is not None
        self.assertEqual(current[1].status, "connected")

        self.queue_grant("different-sub", "other@example.test", "wrong-token")
        wrong_state = self.begin(account.id)
        with self.assertRaises(AuthorizationFailure) as wrong_account:
            self.callback(wrong_state)
        self.assertEqual(wrong_account.exception.code, "wrong_account")
        self.assertEqual(self.google.revoked_tokens, [])
        self.assertEqual(self.credential_store.read(credential_ref), "usable-token")
        self.assertEqual(self.database.get_google_authorization(account.id)[1].status, "connected")

        # GoogleOAuthClient.exchange owns the scope check (covered in test_google_auth).
        self.google.exchange_results.append(GoogleAuthError("required_scopes_missing"))
        invalid_scope_state = self.begin(account.id)
        with self.assertRaises(AuthorizationFailure) as invalid_scopes:
            self.callback(invalid_scope_state)
        self.assertEqual(invalid_scopes.exception.code, "required_scopes_missing")
        self.assertEqual(self.credential_store.read(credential_ref), "usable-token")
        self.assertEqual(self.database.get_google_authorization(account.id)[1].status, "connected")

        for provider_code in ("invalid_grant", "workspace_policy_blocked"):
            self.google.exchange_results.append(GoogleAuthError(provider_code))
            failed_state = self.begin(account.id)
            with self.assertRaises(AuthorizationFailure) as exchange_failure:
                self.callback(failed_state)
            self.assertEqual(exchange_failure.exception.code, provider_code)
            self.assertEqual(self.credential_store.read(credential_ref), "usable-token")
            self.assertEqual(self.database.get_google_authorization(account.id)[1].status, "connected")

        invalid_identity_grant = self.queue_grant(
            "google-sub", "owner@example.test", "identity-failure-token"
        )
        self.google.identities[invalid_identity_grant.id_token] = GoogleAuthError(
            "identity_token_invalid"
        )
        identity_state = self.begin(account.id)
        with self.assertRaises(AuthorizationFailure) as invalid_identity:
            self.callback(identity_state)
        self.assertEqual(invalid_identity.exception.code, "identity_token_invalid")
        self.assertEqual(self.credential_store.read(credential_ref), "usable-token")
        self.assertEqual(self.database.get_google_authorization(account.id)[1].status, "connected")

    def test_reconnect_without_rotated_token_reuses_only_a_validated_connected_token(self) -> None:
        account, authorization = self.connect(
            "google-sub", "owner@example.test", "durable-token"
        )
        self.google.refresh_results.append(
            RefreshedAccess(
                access_token="validated-access-token",
                refresh_token=None,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
        self.queue_grant("google-sub", "owner@example.test", None)
        state = self.begin(account.id)
        self.assertEqual(self.callback(state), "connected")
        current = self.database.get_google_authorization(account.id)
        self.assertIsNotNone(current)
        assert current is not None
        self.assertEqual(current[1].credential_ref, authorization.credential_ref)
        self.assertEqual(
            self.credential_store.read(authorization.credential_ref),
            "durable-token",
        )

    def test_invalid_old_grant_requires_a_fresh_token_on_reconnect(self) -> None:
        account, authorization = self.connect(
            "google-sub", "owner@example.test", "durable-token"
        )
        self.google.refresh_results.append(GoogleAuthError("invalid_grant"))
        self.queue_grant("google-sub", "owner@example.test", None)
        state = self.begin(account.id)
        with self.assertRaises(AuthorizationFailure) as invalid_old_grant:
            self.callback(state)
        self.assertEqual(invalid_old_grant.exception.code, "invalid_grant")
        current = self.database.get_google_authorization(account.id)
        self.assertIsNotNone(current)
        assert current is not None
        self.assertEqual(current[1].status, "reconnect_required")
        self.assertEqual(self.credential_store.read(authorization.credential_ref), "durable-token")

        for status in ("reconnect_required", "policy_blocked", "staging"):
            row = self.database.get_google_authorization(account.id)
            self.assertIsNotNone(row)
            assert row is not None
            if status == "staging":
                self.database.save_google_authorization(
                    row[0], row[1].model_copy(update={"status": status})
                )
            else:
                self.database.mark_google_authorization_error(
                    account.id,
                    "invalid_grant" if status == "reconnect_required" else "workspace_policy_blocked",
                    status,
                )
            self.queue_grant("google-sub", "owner@example.test", None)
            state = self.begin(account.id)
            with self.assertRaises(AuthorizationFailure) as missing_new_token:
                self.callback(state)
            self.assertEqual(missing_new_token.exception.code, "refresh_token_missing")
            self.assertEqual(
                self.database.get_google_authorization(account.id)[1].status,
                status,
            )
        self.assertEqual(self.google.refresh_results, [])

        self.queue_grant("google-sub", "owner@example.test", "fresh-token")
        state = self.begin(account.id)
        self.assertEqual(self.callback(state), "connected")
        self.assertEqual(
            self.credential_store.read(authorization.credential_ref),
            "fresh-token",
        )

    def test_transient_validation_failure_does_not_report_reconnect_success(self) -> None:
        account, authorization = self.connect(
            "google-sub", "owner@example.test", "durable-token"
        )
        self.google.refresh_results.append(GoogleAuthError("provider_unavailable"))
        self.queue_grant("google-sub", "owner@example.test", None)
        state = self.begin(account.id)
        with self.assertRaises(AuthorizationFailure) as transient_failure:
            self.callback(state)
        self.assertEqual(transient_failure.exception.code, "provider_unavailable")
        current = self.database.get_google_authorization(account.id)
        self.assertIsNotNone(current)
        assert current is not None
        self.assertEqual(current[1].status, "connected")
        self.assertEqual(current[1].last_error_code, "provider_unavailable")
        self.assertEqual(
            self.credential_store.read(authorization.credential_ref),
            "durable-token",
        )

    def test_expired_access_from_old_refresh_is_not_accepted(self) -> None:
        account, authorization = self.connect(
            "google-sub", "owner@example.test", "durable-token"
        )
        self.google.refresh_results.append(
            RefreshedAccess(
                access_token="expired-access",
                refresh_token=None,
                expires_at=datetime.now(UTC) - timedelta(seconds=1),
            )
        )
        self.queue_grant("google-sub", "owner@example.test", None)
        state = self.begin(account.id)
        with self.assertRaises(AuthorizationFailure) as invalid_response:
            self.callback(state)
        self.assertEqual(invalid_response.exception.code, "provider_response_invalid")
        current = self.database.get_google_authorization(account.id)
        self.assertIsNotNone(current)
        assert current is not None
        self.assertEqual(current[1].status, "connected")
        self.assertEqual(current[1].last_error_code, "provider_response_invalid")
        self.assertEqual(
            self.credential_store.read(authorization.credential_ref),
            "durable-token",
        )

    def test_initial_authorization_without_refresh_token_is_not_persisted(self) -> None:
        self.queue_grant("google-sub", "owner@example.test", None)
        state = self.begin()
        with self.assertRaises(AuthorizationFailure) as missing_refresh:
            self.callback(state)
        self.assertEqual(missing_refresh.exception.code, "refresh_token_missing")
        self.assertIsNone(self.database.find_google_account("google-sub"))
        self.assertEqual(self.database.list_google_authorizations(), ())
        self.assertEqual(list(self.credentials_path.iterdir()), [])

    def test_staging_metadata_precedes_file_write_and_dangling_entries_stay_unusable(self) -> None:
        self.queue_grant("google-sub", "owner@example.test", "refresh-token")
        state = self.begin()
        observed: list[tuple[str, str | None, str, bool]] = []

        def fail_after_observing_staged_metadata(credential_ref: str, refresh_token: str) -> None:
            found = self.database.find_google_account("google-sub")
            self.assertIsNotNone(found)
            assert found is not None
            row = self.database.get_google_authorization(found.id)
            self.assertIsNotNone(row)
            assert row is not None
            observed.append(
                (
                    row[1].status,
                    row[1].credential_ref,
                    credential_ref,
                    (self.credentials_path / f"{credential_ref}.bin").exists(),
                )
            )
            raise CredentialStoreUnavailable("disk unavailable")

        with patch.object(
            self.credential_store,
            "write",
            side_effect=fail_after_observing_staged_metadata,
        ):
            with self.assertRaises(AuthorizationFailure) as failed:
                self.callback(state)
        self.assertEqual(failed.exception.code, "credential_store_unavailable")
        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0][0], "staging")
        self.assertEqual(observed[0][1], observed[0][2])
        self.assertFalse(observed[0][3])
        account = self.database.find_google_account("google-sub")
        assert account is not None
        _, _, views = self.service.status()
        self.assertEqual(views[0].authorization_status, "staging")
        self.assertEqual(views[0].credential_status, "unavailable")

    def test_reconnect_replaces_only_an_explicitly_unreadable_credential_ref(self) -> None:
        account, authorization = self.connect(
            "google-sub", "owner@example.test", "old-refresh-token"
        )
        old_ref = authorization.credential_ref
        assert old_ref is not None
        old_path = self.credentials_path / f"{old_ref}.bin"
        corrupted = bytearray(old_path.read_bytes())
        corrupted[-1] ^= 0x01
        old_path.write_bytes(corrupted)
        old_path.chmod(0o600)

        self.queue_grant("google-sub", "owner@example.test", "replacement-token")
        state = self.begin(account.id)
        self.assertEqual(self.callback(state), "connected")

        current = self.database.get_google_authorization(account.id)
        self.assertIsNotNone(current)
        assert current is not None
        self.assertEqual(current[0].id, account.id)
        self.assertNotEqual(current[1].credential_ref, old_ref)
        self.assertFalse(old_path.exists())
        self.assertEqual(
            self.credential_store.read(current[1].credential_ref),
            "replacement-token",
        )

    def test_state_is_single_use_browser_bound_and_expiring(self) -> None:
        second_session, _, _ = self.service.browser_session(None)
        self.queue_grant("google-sub", "owner@example.test", "refresh-token")
        with patch("app.security.google_accounts.time.monotonic", return_value=1000.0):
            state = self.begin(session_id=self.session_id)
            with self.assertRaises(AuthorizationFailure) as cross_browser:
                self.callback(state, session_id=second_session)
            self.assertEqual(cross_browser.exception.code, "authorization_state_invalid")
            self.assertEqual(self.callback(state), "connected")
            with self.assertRaises(AuthorizationFailure) as replay:
                self.callback(state)
            self.assertEqual(replay.exception.code, "authorization_state_invalid")

        another_session, _, _ = self.service.browser_session(None)
        with patch("app.security.google_accounts.time.monotonic", return_value=2000.0):
            expired_state = self.begin(session_id=another_session)
        with patch("app.security.google_accounts.time.monotonic", return_value=2601.0):
            with self.assertRaises(AuthorizationFailure) as expired:
                self.callback(expired_state, session_id=another_session)
        self.assertEqual(expired.exception.code, "authorization_state_invalid")

    def test_disconnect_clears_add_account_callback_and_persists_unconfirmed_revocation(self) -> None:
        account, authorization = self.connect("google-sub", "owner@example.test", "refresh-token")
        pending_state = self.begin()
        self.google.revoke_result = False

        self.assertEqual(self.service.disconnect(account.id), (True, False))
        with self.assertRaises(AuthorizationFailure) as late_callback:
            self.callback(pending_state)
        self.assertEqual(late_callback.exception.code, "authorization_state_invalid")
        current = self.database.get_google_authorization(account.id)
        self.assertIsNotNone(current)
        assert current is not None
        self.assertEqual(current[1].status, "disconnected")
        self.assertIsNone(current[1].credential_ref)
        self.assertTrue(current[1].revocation_unconfirmed)
        self.assertFalse((self.credentials_path / f"{authorization.credential_ref}.bin").exists())
        _, _, accounts = self.service.status()
        self.assertTrue(accounts[0].revocation_unconfirmed)
        self.assertEqual(self.google.revoked_tokens, ["refresh-token"])

    def test_disconnect_invalidates_target_and_unbound_flows_but_preserves_other_accounts(self) -> None:
        target, _ = self.connect("target-sub", "target@example.test", "target-token")
        other, _ = self.connect("other-sub", "other@example.test", "other-token")
        other_session, _, _ = self.service.browser_session(None)
        target_state = self.begin(target.id)
        other_state = self.begin(other.id, session_id=other_session)
        unbound_state = self.begin()

        self.assertEqual(self.service.disconnect(target.id), (True, True))
        for state, session_id in (
            (target_state, self.session_id),
            (unbound_state, self.session_id),
        ):
            with self.assertRaises(AuthorizationFailure) as invalidated:
                self.callback(state, session_id=session_id)
            self.assertEqual(invalidated.exception.code, "authorization_state_invalid")

        self.queue_grant("other-sub", "other@example.test", "other-reconnected-token")
        self.assertEqual(self.callback(other_state, session_id=other_session), "connected")
        self.assertEqual(self.database.get_google_authorization(other.id)[1].status, "connected")

    def test_locked_disconnect_deletes_locally_without_claiming_remote_revocation(self) -> None:
        account, authorization = self.connect(
            "google-sub", "owner@example.test", "refresh-token"
        )
        locked_handoff = KeyHandoff(self.key_handoff.path)
        locked_store = CredentialStore(
            self.credentials_path,
            locked_handoff.get_key,
            associated_context="google.refresh",
        )
        locked_service = GoogleAccountService(
            self.database,
            locked_handoff,
            locked_store,
            self.google,
        )

        self.assertEqual(locked_service.disconnect(account.id), (True, False))
        current = self.database.get_google_authorization(account.id)
        self.assertIsNotNone(current)
        assert current is not None
        self.assertEqual(current[1].status, "disconnected")
        self.assertIsNone(current[1].credential_ref)
        self.assertTrue(current[1].revocation_unconfirmed)
        self.assertFalse(
            (self.credentials_path / f"{authorization.credential_ref}.bin").exists()
        )
        self.assertEqual(self.google.revoked_tokens, [])

    def test_unconfirmed_revocation_notice_survives_reconnect(self) -> None:
        account, _ = self.connect("google-sub", "owner@example.test", "old-token")
        self.google.revoke_result = False
        self.assertEqual(self.service.disconnect(account.id), (True, False))

        self.queue_grant("google-sub", "owner@example.test", "new-token")
        self.assertEqual(self.callback(self.begin()), "connected")
        current = self.database.get_google_authorization(account.id)
        self.assertIsNotNone(current)
        assert current is not None
        self.assertEqual(current[0].id, account.id)
        self.assertEqual(current[1].status, "connected")
        self.assertTrue(current[1].revocation_unconfirmed)
        _, _, accounts = self.service.status()
        self.assertTrue(accounts[0].revocation_unconfirmed)

    def test_local_delete_failure_is_not_reported_as_success_or_revoked_remotely(self) -> None:
        account, authorization = self.connect("google-sub", "owner@example.test", "refresh-token")
        with patch.object(
            self.credential_store,
            "remove",
            side_effect=CredentialStoreUnavailable("disk error"),
        ):
            with self.assertRaises(AuthorizationFailure) as failed_delete:
                self.service.disconnect(account.id)
        self.assertEqual(failed_delete.exception.code, "local_delete_failed")
        current = self.database.get_google_authorization(account.id)
        self.assertIsNotNone(current)
        assert current is not None
        self.assertEqual(current[1].status, "local_delete_failed")
        self.assertTrue((self.credentials_path / f"{authorization.credential_ref}.bin").exists())
        self.assertEqual(self.google.revoked_tokens, [])
        with self.assertRaises(AuthorizationFailure) as blocked_refresh:
            self.service.refresh_access_token(account.id)
        self.assertEqual(blocked_refresh.exception.code, "reconnect_required")

    def test_refresh_rotation_and_invalid_grant_transition_are_account_local(self) -> None:
        account, authorization = self.connect("google-sub", "owner@example.test", "refresh-token")
        other_account, other_authorization = self.connect(
            "other-sub", "other@example.test", "other-refresh"
        )
        self.google.refresh_results.append(
            RefreshedAccess(
                access_token="memory-only-access-token",
                refresh_token="rotated-refresh-token",
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
        access = self.service.refresh_access_token(account.id)
        self.assertEqual(access, "memory-only-access-token")
        self.assertEqual(self.credential_store.read(authorization.credential_ref), "rotated-refresh-token")
        self.assertEqual(self.credential_store.read(other_authorization.credential_ref), "other-refresh")
        self.assertNotIn(b"memory-only-access-token", self.database.path.read_bytes())

        self.service._access_tokens.pop(account.id)
        self.google.refresh_results.append(GoogleAuthError("invalid_grant"))
        with self.assertRaises(AuthorizationFailure) as invalid_grant:
            self.service.refresh_access_token(account.id)
        self.assertEqual(invalid_grant.exception.code, "invalid_grant")
        self.assertEqual(self.database.get_google_authorization(account.id)[1].status, "reconnect_required")
        self.assertEqual(self.database.get_google_authorization(other_account.id)[1].status, "connected")

    def test_transient_refresh_and_workspace_policy_statuses_are_distinct(self) -> None:
        account, _ = self.connect("google-sub", "owner@example.test", "refresh-token")

        self.google.refresh_results.append(GoogleAuthError("provider_unavailable"))
        with self.assertRaises(AuthorizationFailure) as transient_failure:
            self.service.refresh_access_token(account.id)
        self.assertEqual(transient_failure.exception.code, "provider_unavailable")
        self.assertEqual(self.database.get_google_authorization(account.id)[1].status, "connected")

        self.google.refresh_results.append(GoogleAuthError("workspace_policy_blocked"))
        with self.assertRaises(AuthorizationFailure) as workspace_policy:
            self.service.refresh_access_token(account.id)
        self.assertEqual(workspace_policy.exception.code, "workspace_policy_blocked")
        self.assertEqual(self.database.get_google_authorization(account.id)[1].status, "policy_blocked")

    def test_disconnect_waiting_for_callback_cannot_leave_a_resurrected_grant(self) -> None:
        account, _ = self.connect("google-sub", "owner@example.test", "old-token")
        self.queue_grant("google-sub", "owner@example.test", "new-token")
        state = self.begin(account.id)
        entered = threading.Event()
        continue_exchange = threading.Event()
        self.google.exchange_entered = entered
        self.google.exchange_continue = continue_exchange
        errors: list[BaseException] = []

        def finish_callback() -> None:
            try:
                self.callback(state)
            except BaseException as error:
                errors.append(error)

        def disconnect() -> None:
            try:
                self.service.disconnect(account.id)
            except BaseException as error:
                errors.append(error)

        callback_thread = threading.Thread(target=finish_callback)
        callback_thread.start()
        self.assertTrue(entered.wait(timeout=5))
        disconnect_thread = threading.Thread(target=disconnect)
        disconnect_thread.start()
        continue_exchange.set()
        callback_thread.join(timeout=5)
        disconnect_thread.join(timeout=5)

        self.assertFalse(callback_thread.is_alive())
        self.assertFalse(disconnect_thread.is_alive())
        self.assertEqual(errors, [])
        current = self.database.get_google_authorization(account.id)
        self.assertIsNotNone(current)
        assert current is not None
        self.assertEqual(current[1].status, "disconnected")
        self.assertIsNone(current[1].credential_ref)
        self.assertEqual(list(self.credentials_path.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
