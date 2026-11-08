from __future__ import annotations

import json
from pathlib import Path
import tempfile
import time
import unittest
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth import crypt, jwt
import requests

from app.integrations.google_auth import (
    CALENDAR_SCOPES,
    GOOGLE_AUTH_URL,
    GOOGLE_EMAIL_SCOPE_ALIAS,
    GOOGLE_SCOPES,
    GOOGLE_TOKEN_URL,
    GoogleAuthError,
    GoogleIdentity,
    GoogleOAuthClient,
)


class GoogleOAuthLibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.client_file = Path(self.temporary.name) / "client.json"
        self.client_file.write_text(
            json.dumps(
                {
                    "installed": {
                        "client_id": "desktop-client-id.apps.googleusercontent.com",
                        "client_secret": "desktop-client-secret",
                        "auth_uri": "https://attacker.invalid/authorize",
                        "token_uri": "https://attacker.invalid/token",
                    }
                }
            ),
            encoding="utf-8",
        )
        self.client_file.chmod(0o600)
        self.redirect_uri = "http://127.0.0.1:8080/api/integrations/google/callback"
        self.client = GoogleOAuthClient(self.client_file, self.redirect_uri)

    def _signed_identity_token(self, signer=None, **claims) -> str:
        now = int(time.time())
        payload = {
            "iss": "https://accounts.google.com",
            "aud": "desktop-client-id.apps.googleusercontent.com",
            "iat": now,
            "exp": now + 3600,
            "sub": "google-subject",
            "email": "owner@example.test",
            "email_verified": True,
            "nonce": "transaction-nonce",
        }
        payload.update(claims)
        return jwt.encode(signer or self.signer, payload).decode("ascii")

    def _certificate_transport(self, certificate_pem: str):
        def send(_session, request, **kwargs):
            if request.url != "https://www.googleapis.com/oauth2/v1/certs":
                raise AssertionError("unexpected OIDC certificate request")
            response = requests.Response()
            response.status_code = 200
            response.headers["Content-Type"] = "application/json"
            response.encoding = "utf-8"
            response.url = request.url
            response.request = request
            response._content = json.dumps({"test-key": certificate_pem}).encode("utf-8")
            return response

        return patch.object(requests.Session, "send", autospec=True, side_effect=send)

    def test_real_flow_builds_google_pkce_authorization_url(self) -> None:
        url = self.client.authorization_url(
            state="browser-bound-state",
            nonce="oidc-transaction-nonce",
            code_verifier="a" * 64,
        )
        parsed = urlsplit(url)
        query = parse_qs(parsed.query)

        self.assertEqual(f"{parsed.scheme}://{parsed.netloc}{parsed.path}", GOOGLE_AUTH_URL)
        self.assertEqual(query["state"], ["browser-bound-state"])
        self.assertEqual(query["nonce"], ["oidc-transaction-nonce"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(set(query["scope"][0].split()), set(GOOGLE_SCOPES))
        self.assertEqual(query["redirect_uri"], [self.redirect_uri])
        self.assertNotIn("attacker.invalid", url)

    def test_real_flow_exchange_accepts_google_email_scope_alias_before_oauthlib_validation(self) -> None:
        scopes = " ".join((*CALENDAR_SCOPES, "openid", "email"))
        alias_scopes = " ".join((*CALENDAR_SCOPES, "openid", GOOGLE_EMAIL_SCOPE_ALIAS))
        responses = [scopes, alias_scopes]
        requests_seen: list[tuple[str, object]] = []

        def send(_session, request, **kwargs):
            requests_seen.append((request.url, kwargs.get("timeout")))
            response = requests.Response()
            response.status_code = 200
            response.headers["Content-Type"] = "application/json"
            response.encoding = "utf-8"
            response.url = request.url
            response.request = request
            response._content = json.dumps(
                {
                    "access_token": "test-access-token",
                    "refresh_token": "test-refresh-token",
                    "id_token": "test-id-token",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "scope": responses.pop(0),
                }
            ).encode("utf-8")
            return response

        with patch.object(requests.Session, "send", autospec=True, side_effect=send):
            standard = self.client.exchange(
                "single-use-code", state="browser-bound-state", code_verifier="a" * 64
            )
            aliased = self.client.exchange(
                "single-use-code", state="browser-bound-state", code_verifier="b" * 64
            )

        expected_scopes = frozenset((*CALENDAR_SCOPES, "openid", "email"))
        self.assertEqual(standard.granted_scopes, expected_scopes)
        self.assertEqual(aliased.granted_scopes, expected_scopes)
        self.assertEqual(standard.refresh_token, "test-refresh-token")
        self.assertEqual(aliased.refresh_token, "test-refresh-token")
        self.assertEqual(
            requests_seen,
            [(GOOGLE_TOKEN_URL, (3.05, 8.0)), (GOOGLE_TOKEN_URL, (3.05, 8.0))],
        )

    def test_real_flow_rejects_unapproved_scope_changes(self) -> None:
        body = json.dumps(
            {
                "access_token": "test-access-token",
                "id_token": "test-id-token",
                "token_type": "Bearer",
                "expires_in": 3600,
                "scope": " ".join((*CALENDAR_SCOPES, "openid", "email", "profile")),
            }
        ).encode("utf-8")

        def send(_session, request, **kwargs):
            response = requests.Response()
            response.status_code = 200
            response.headers["Content-Type"] = "application/json"
            response.encoding = "utf-8"
            response.url = request.url
            response.request = request
            response._content = body
            return response

        with patch.object(requests.Session, "send", autospec=True, side_effect=send):
            with self.assertRaises(GoogleAuthError) as raised:
                self.client.exchange(
                    "single-use-code", state="browser-bound-state", code_verifier="c" * 64
                )
        self.assertEqual(raised.exception.code, "required_scopes_missing")

    def test_client_file_mode_and_invalid_identity_token_fail_closed(self) -> None:
        self.client_file.chmod(0o644)
        with self.assertRaises(GoogleAuthError) as unsafe_file:
            self.client.authorization_url(state="s", nonce="n", code_verifier="v" * 64)
        self.assertEqual(unsafe_file.exception.code, "client_config_unavailable")

        self.client_file.chmod(0o600)
        with self._certificate_transport("not-a-certificate"):
            with self.assertRaises(GoogleAuthError) as invalid_token:
                self.client.verify_identity("not-a-jwt", nonce="transaction-nonce")
        self.assertEqual(invalid_token.exception.code, "identity_token_invalid")

    def test_oidc_signature_and_claim_validation_uses_local_certificate_transport(self) -> None:
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        signer = crypt.RSASigner.from_string(
            private_key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
            key_id="test-key",
        )
        self.signer = signer
        certificate_pem = private_key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")

        with self._certificate_transport(certificate_pem):
            identity = self.client.verify_identity(
                self._signed_identity_token(), nonce="transaction-nonce"
            )
        self.assertEqual(
            identity,
            GoogleIdentity(subject="google-subject", email="owner@example.test"),
        )

        wrong_private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        wrong_signer = crypt.RSASigner.from_string(
            wrong_private_key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
            key_id="test-key",
        )
        invalid_tokens = (
            ("signature", self._signed_identity_token(signer=wrong_signer), "transaction-nonce"),
            ("audience", self._signed_identity_token(aud="other-client"), "transaction-nonce"),
            ("issuer", self._signed_identity_token(iss="https://attacker.example"), "transaction-nonce"),
            ("expiry", self._signed_identity_token(exp=int(time.time()) - 3600), "transaction-nonce"),
            ("nonce", self._signed_identity_token(nonce="other-transaction"), "transaction-nonce"),
            ("email verification", self._signed_identity_token(email_verified=False), "transaction-nonce"),
        )
        for failure, token, nonce in invalid_tokens:
            with self.subTest(failure=failure):
                with self._certificate_transport(certificate_pem):
                    with self.assertRaises(GoogleAuthError) as rejected:
                        self.client.verify_identity(token, nonce=nonce)
                self.assertEqual(rejected.exception.code, "identity_token_invalid")


if __name__ == "__main__":
    unittest.main()
