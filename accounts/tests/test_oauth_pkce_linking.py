"""Comprehensive Phase 3 tests: Google & Microsoft PKCE S256 OAuth, replay, #EXT#, & linking."""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import re
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from flask import Flask

from accounts.auth.oauth import MICROSOFT_JWKS_URL, MICROSOFT_USERINFO_URL
from accounts.auth.services import hash_password
from accounts.tests.conftest import make_test_accounts_app
from model import (
    AccAuditLog,
    AccOAuthIdentity,
    AccOAuthProvider,
    AccOtpPurpose,
    AccPasswordResetOtp,
    AccUser,
    db,
)


def _extract_csrf(html_text: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_text)
    if not match:
        raise AssertionError("CSRF token input not found")
    return match.group(1)


def _extract_otp(text_body: str) -> str:
    match = re.search(r"\b(\d{6})\b", text_body)
    if not match:
        raise AssertionError("6-digit OTP not found")
    return match.group(1)


def _mock_response(status_code: int, payload: dict):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    return resp


def _make_rsa_jwk_signer(kid: str = "ms-test-key-1"):
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk_dict = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(priv.public_key()))
    jwk_dict.update({"kid": kid, "use": "sig", "alg": "RS256"})
    return priv, jwk_dict


def _mint_ms_id_token(
    priv_key,
    *,
    nonce: str,
    kid: str = "ms-test-key-1",
    tid: str = "11111111-2222-3333-4444-555555555555",
    iss: str | None = None,
    aud: str = "test-ms-client-id",
    sub: str = "ms-sub-1",
    oid: str = "ms-oid-1",
    exp_offset: int = 300,
    alg: str = "RS256",
    extra_claims: dict | None = None,
) -> str:
    now = int(time.time())
    claims = {
        "iss": iss if iss is not None else f"https://login.microsoftonline.com/{tid}/v2.0",
        "aud": aud,
        "sub": sub,
        "oid": oid,
        "tid": tid,
        "iat": now,
        "exp": now + exp_offset,
        "nonce": nonce,
    }
    if extra_claims:
        claims.update(extra_claims)
    return jwt.encode(claims, priv_key, algorithm=alg, headers={"kid": kid})


class AccountsPhase3OAuthPKCETests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "phase3_oauth_test.db"
        self.db_uri = f"sqlite:///{self.db_path.as_posix()}"

        setup_app = Flask("phase3_oauth_setup")
        setup_app.config.update(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": self.db_uri,
                "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            }
        )
        db.init_app(setup_app)
        with setup_app.app_context():
            try:
                db.create_all()
            finally:
                db.session.remove()
                db.engine.dispose()
        self.setup_app = setup_app

        self.sent_emails: list[dict] = []
        self.app = make_test_accounts_app(
            self.db_uri,
            extra_config={
                "ACCOUNTS_GOOGLE_CLIENT_ID": "test-google-client-id",
                "ACCOUNTS_GOOGLE_CLIENT_SECRET": "test-google-client-secret",
                "ACCOUNTS_MICROSOFT_CLIENT_ID": "test-ms-client-id",
                "ACCOUNTS_MICROSOFT_CLIENT_SECRET": "test-ms-client-secret",
                "ACCOUNTS_RL_LOGIN": "50 per minute",
                "ACCOUNTS_RL_OTP_REQUEST": "20 per minute",
                "ACCOUNTS_RL_API_DEFAULT": "50 per minute",
                "RATELIMIT_KEY_PREFIX": f"accounts_rl_oauth_{uuid.uuid4().hex[:8]}",
            },
        )
        self.app.extensions["acc_mail_sender"] = lambda **kw: (
            self.sent_emails.append(kw) or True
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        with self.setup_app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmpdir.cleanup()

    def test_01_pkce_s256_challenge_state_validation_and_replay_protection(self):
        start_resp = self.client.get("/auth/google/login", follow_redirects=False)
        self.assertEqual(start_resp.status_code, 302)
        parsed = urlparse(start_resp.headers["Location"])
        qs = parse_qs(parsed.query)
        self.assertEqual(qs["code_challenge_method"], ["S256"])
        challenge = qs["code_challenge"][0]
        state = qs["state"][0]
        self.assertTrue(len(state) >= 32)

        with patch("accounts.auth.oauth.requests.post") as mock_post, patch(
            "accounts.auth.oauth.requests.get"
        ) as mock_get:
            mock_post.return_value = _mock_response(200, {"access_token": "g-access-tok"})
            mock_get.return_value = _mock_response(
                200,
                {
                    "sub": "google-sub-1001",
                    "email": "oauth-new@example.com",
                    "email_verified": True,
                    "name": "OAuth Pioneer",
                },
            )

            # Invalid state rejected (and pops staged tx so replay also fails)
            bad_state = self.client.get(f"/auth/google/callback?code=authc&state=tampered-{state}")
            self.assertEqual(bad_state.status_code, 403)
            self.assertFalse(mock_post.called)

            # Fresh flow succeeds & sends exact PKCE code_verifier matching code_challenge
            start2 = self.client.get("/auth/google/login", follow_redirects=False)
            qs2 = parse_qs(urlparse(start2.headers["Location"]).query)
            state2 = qs2["state"][0]
            challenge2 = qs2["code_challenge"][0]

            ok_cb = self.client.get(f"/auth/google/callback?code=valid-code&state={state2}", follow_redirects=False)
            self.assertEqual(ok_cb.status_code, 302)
            self.assertIn("/auth/account", ok_cb.headers["Location"])

            sent_form = mock_post.call_args.kwargs["data"]
            verifier = sent_form["code_verifier"]
            expected_ch = (
                base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
                .rstrip(b"=")
                .decode("ascii")
            )
            self.assertEqual(expected_ch, challenge2)
            self.assertEqual(self.client.get("/auth/account").status_code, 200)

            # Replaying exact same callback (code + state) MUST fail closed (403)
            replay = self.client.get(f"/auth/google/callback?code=valid-code&state={state2}")
            self.assertEqual(replay.status_code, 403)

    def test_02_microsoft_ext_guest_rejection_and_unverified_email_blocked(self):
        # 1. Reject #EXT# B2B external guest account
        start_ms = self.client.get("/auth/microsoft/login", follow_redirects=False)
        ms_state = parse_qs(urlparse(start_ms.headers["Location"]).query)["state"][0]

        with patch("accounts.auth.oauth.requests.post") as mock_post, patch(
            "accounts.auth.oauth.requests.get"
        ) as mock_get:
            priv, jwk_dict = _make_rsa_jwk_signer()
            ms_nonce = parse_qs(urlparse(start_ms.headers["Location"]).query)["nonce"][0]
            ms_id_token = _mint_ms_id_token(
                priv,
                nonce=ms_nonce,
                oid="ms-oid-guest",
                extra_claims={
                    "preferred_username": "vendor_partner.com#EXT#@glassentials.onmicrosoft.com",
                    "email": "vendor@partner.com",
                    "email_verified": True,
                },
            )
            mock_post.return_value = _mock_response(
                200, {"access_token": "ms-tok", "id_token": ms_id_token}
            )
            mock_get.side_effect = lambda url, **kw: (
                _mock_response(200, {"keys": [jwk_dict]})
                if url == MICROSOFT_JWKS_URL
                else _mock_response(
                    200,
                    {
                        "id": "ms-oid-guest",
                        "userPrincipalName": "vendor_partner.com#EXT#@glassentials.onmicrosoft.com",
                        "mail": "vendor@partner.com",
                        "displayName": "External Guest",
                    },
                )
            )
            guest_cb = self.client.get(f"/auth/microsoft/callback?code=c1&state={ms_state}")
            self.assertEqual(guest_cb.status_code, 403)
            self.assertIn("#EXT#", guest_cb.get_data(as_text=True))

        with self.app.app_context():
            self.assertEqual(AccUser.query.count(), 0)
            self.assertEqual(AccOAuthIdentity.query.count(), 0)
            self.assertEqual(AccAuditLog.query.filter_by(event_type="oauth.guest_rejected").count(), 1)

        # 2. Reject unverified email from provider
        start_g = self.client.get("/auth/google/login", follow_redirects=False)
        g_state = parse_qs(urlparse(start_g.headers["Location"]).query)["state"][0]
        with patch("accounts.auth.oauth.requests.post") as mock_post, patch(
            "accounts.auth.oauth.requests.get"
        ) as mock_get:
            mock_post.return_value = _mock_response(200, {"access_token": "g-tok"})
            mock_get.return_value = _mock_response(
                200,
                {
                    "sub": "google-unverified",
                    "email": "unverified-oauth@example.com",
                    "email_verified": False,
                },
            )
            unver_cb = self.client.get(f"/auth/google/callback?code=c2&state={g_state}")
            self.assertEqual(unver_cb.status_code, 403)
        with self.app.app_context():
            self.assertEqual(AccUser.query.count(), 0)

    def test_03_explicit_account_linking_confirmation_and_conflict_409(self):
        with self.app.app_context():
            u = AccUser(
                full_name="Existing Owner",
                email="existing-owner@example.com",
                password_hash=hash_password("OwnerSecret!9"),
                email_verified_at=datetime.datetime.utcnow(),
                is_active=True,
                token_version=1,
            )
            db.session.add(u)
            db.session.commit()
            uid = u.id

        # Unlinked Google subject with matching email MUST NOT auto-login; must stage confirmation
        start_g = self.client.get("/auth/google/login", follow_redirects=False)
        g_state = parse_qs(urlparse(start_g.headers["Location"]).query)["state"][0]

        with patch("accounts.auth.oauth.requests.post") as mock_post, patch(
            "accounts.auth.oauth.requests.get"
        ) as mock_get:
            mock_post.return_value = _mock_response(200, {"access_token": "g-tok"})
            mock_get.return_value = _mock_response(
                200,
                {
                    "sub": "google-sub-linked-1",
                    "email": "existing-owner@example.com",
                    "email_verified": True,
                },
            )
            cb = self.client.get(f"/auth/google/callback?code=c3&state={g_state}", follow_redirects=False)
            self.assertEqual(cb.status_code, 302)
            self.assertIn("/auth/oauth/link-confirm", cb.headers["Location"])
            # User is still NOT signed in until confirmation completes
            self.assertEqual(self.client.get("/auth/account").status_code, 401)

        confirm_page = self.client.get("/auth/oauth/link-confirm")
        self.assertEqual(confirm_page.status_code, 200)
        csrf = _extract_csrf(confirm_page.get_data(as_text=True))

        # Wrong password rejected
        bad_pw = self.client.post(
            "/auth/oauth/link-confirm",
            data={"csrf_token": csrf, "confirm_method": "password", "password": "Wrong!"},
        )
        self.assertEqual(bad_pw.status_code, 403)
        self.assertEqual(self.client.get("/auth/account").status_code, 401)

        # Valid password confirms & creates link + sends security notice email
        csrf2 = _extract_csrf(bad_pw.get_data(as_text=True))
        ok_link = self.client.post(
            "/auth/oauth/link-confirm",
            data={"csrf_token": csrf2, "confirm_method": "password", "password": "OwnerSecret!9"},
            follow_redirects=False,
        )
        self.assertEqual(ok_link.status_code, 302)
        self.assertIn("/auth/account", ok_link.headers["Location"])
        self.assertEqual(self.client.get("/auth/account").status_code, 200)
        with self.app.app_context():
            linked = AccOAuthIdentity.query.filter_by(
                acc_user_id=uid, provider=AccOAuthProvider.GOOGLE
            ).one()
            self.assertEqual(linked.provider_subject_id, "google-sub-linked-1")

        # Same user tries to authenticate with a DIFFERENT Google subject -> 409 Conflict
        c_conflict = self.app.test_client()
        start_c = c_conflict.get("/auth/google/login", follow_redirects=False)
        c_state = parse_qs(urlparse(start_c.headers["Location"]).query)["state"][0]
        with patch("accounts.auth.oauth.requests.post") as mock_post, patch(
            "accounts.auth.oauth.requests.get"
        ) as mock_get:
            mock_post.return_value = _mock_response(200, {"access_token": "g-tok-2"})
            mock_get.return_value = _mock_response(
                200,
                {
                    "sub": "google-sub-DIFFERENT",
                    "email": "existing-owner@example.com",
                    "email_verified": True,
                },
            )
            conflict_cb = c_conflict.get(f"/auth/google/callback?code=c4&state={c_state}")
            self.assertEqual(conflict_cb.status_code, 409)

        with self.app.app_context():
            self.assertEqual(AccAuditLog.query.filter_by(event_type="oauth.link.conflict").count(), 1)

    def test_04_oauth_otp_linking_for_passwordless_user_and_mandatory_2fa(self):
        # User originally registered via Google (no password_hash) links Microsoft via Email OTP confirmation
        with self.app.app_context():
            u = AccUser(
                full_name="Passwordless SSO User",
                email="sso-only@example.com",
                password_hash=None,
                email_verified_at=datetime.datetime.utcnow(),
                is_active=True,
                token_version=1,
            )
            db.session.add(u)
            db.session.commit()
            uid = u.id

        start_ms = self.client.get("/auth/microsoft/login", follow_redirects=False)
        ms_state = parse_qs(urlparse(start_ms.headers["Location"]).query)["state"][0]

        with patch("accounts.auth.oauth.requests.post") as mock_post, patch(
            "accounts.auth.oauth.requests.get"
        ) as mock_get:
            priv, jwk_dict = _make_rsa_jwk_signer()
            ms_nonce = parse_qs(urlparse(start_ms.headers["Location"]).query)["nonce"][0]
            ms_id_token = _mint_ms_id_token(
                priv,
                nonce=ms_nonce,
                oid="ms-oid-99",
                extra_claims={
                    "email": "sso-only@example.com",
                    "email_verified": True,
                    "name": "Passwordless SSO User",
                },
            )
            mock_post.return_value = _mock_response(
                200, {"access_token": "ms-tok", "id_token": ms_id_token}
            )
            mock_get.side_effect = lambda url, **kw: (
                _mock_response(200, {"keys": [jwk_dict]})
                if url == MICROSOFT_JWKS_URL
                else _mock_response(
                    200,
                    {
                        "id": "ms-oid-99",
                        "mail": "sso-only@example.com",
                        "displayName": "Passwordless SSO User",
                    },
                )
            )
            cb = self.client.get(f"/auth/microsoft/callback?code=c5&state={ms_state}", follow_redirects=False)
            self.assertEqual(cb.status_code, 302)
            self.assertIn("/auth/oauth/link-confirm", cb.headers["Location"])

        confirm_html = self.client.get("/auth/oauth/link-confirm").get_data(as_text=True)
        otp_req_csrf = _extract_csrf(confirm_html)
        send_resp = self.client.post(
            "/auth/oauth/link-send-otp",
            data={"csrf_token": otp_req_csrf},
            follow_redirects=False,
        )
        self.assertEqual(send_resp.status_code, 302)
        otp_code = _extract_otp(self.sent_emails[-1]["text_body"])

        confirm_html2 = self.client.get("/auth/oauth/link-confirm").get_data(as_text=True)
        link_csrf = _extract_csrf(confirm_html2)
        linked_ok = self.client.post(
            "/auth/oauth/link-confirm",
            data={"csrf_token": link_csrf, "confirm_method": "otp", "otp_code": otp_code},
            follow_redirects=False,
        )
        self.assertEqual(linked_ok.status_code, 302)
        self.assertEqual(self.client.get("/auth/account").status_code, 200)
        with self.app.app_context():
            self.assertEqual(
                AccOAuthIdentity.query.filter_by(
                    acc_user_id=uid, provider=AccOAuthProvider.MICROSOFT
                ).count(),
                1,
            )

        # Mandatory 2FA policy enforces Email 2FA even on OAuth signups
        self.app.config["ACCOUNTS_REQUIRE_MANDATORY_2FA"] = True
        c_mand = self.app.test_client()
        start_m = c_mand.get("/auth/google/login", follow_redirects=False)
        m_state = parse_qs(urlparse(start_m.headers["Location"]).query)["state"][0]
        with patch("accounts.auth.oauth.requests.post") as mock_post, patch(
            "accounts.auth.oauth.requests.get"
        ) as mock_get:
            mock_post.return_value = _mock_response(200, {"access_token": "g-tok-mand"})
            mock_get.return_value = _mock_response(
                200,
                {
                    "sub": "google-mand-2fa",
                    "email": "mand-oauth@example.com",
                    "email_verified": True,
                    "name": "Mandatory 2FA OAuth",
                },
            )
            m_cb = c_mand.get(f"/auth/google/callback?code=c6&state={m_state}", follow_redirects=False)
            self.assertEqual(m_cb.status_code, 302)
            self.assertIn("/auth/2fa", m_cb.headers["Location"])
            self.assertEqual(c_mand.get("/auth/account").status_code, 401)

        mand_otp = _extract_otp(self.sent_emails[-1]["text_body"])
        m_2fa_csrf = _extract_csrf(c_mand.get("/auth/2fa").get_data(as_text=True))
        m_done = c_mand.post(
            "/auth/2fa",
            data={"csrf_token": m_2fa_csrf, "otp_code": mand_otp},
            follow_redirects=False,
        )
        self.assertEqual(m_done.status_code, 302)
        self.assertEqual(c_mand.get("/auth/account").status_code, 200)

    def test_05_microsoft_oidc_jwt_validation_rejects_invalid_sig_iss_aud_exp_nonce_replay(self):
        priv, jwk_dict = _make_rsa_jwk_signer("ms-trusted-kid")
        rogue_priv, _rogue_jwk = _make_rsa_jwk_signer("ms-trusted-kid")

        def _run_ms_callback(build_token_fn, *, expected_status=403):
            c = self.app.test_client()
            start = c.get("/auth/microsoft/login", follow_redirects=False)
            qs = parse_qs(urlparse(start.headers["Location"]).query)
            ms_state = qs["state"][0]
            ms_nonce = qs["nonce"][0]
            with patch("accounts.auth.oauth.requests.post") as mock_post, patch(
                "accounts.auth.oauth.requests.get"
            ) as mock_get:
                mock_post.return_value = _mock_response(
                    200, {"access_token": "ms-tok", "id_token": build_token_fn(ms_nonce)}
                )
                mock_get.side_effect = lambda url, **kw: (
                    _mock_response(200, {"keys": [jwk_dict]})
                    if url == MICROSOFT_JWKS_URL
                    else _mock_response(200, {"id": "ms-oid-x", "displayName": "Bad JWT"})
                )
                resp = c.get(f"/auth/microsoft/callback?code=code1&state={ms_state}")
                self.assertEqual(resp.status_code, expected_status)
                self.assertEqual(c.get("/auth/account").status_code, 401)
                return c, ms_state

        # 1. Invalid cryptographic signature (rogue private key)
        _run_ms_callback(
            lambda n: _mint_ms_id_token(
                rogue_priv, nonce=n, kid="ms-trusted-kid", extra_claims={"email": "a@example.com", "email_verified": True}
            )
        )
        # 2. Untrusted alg="none" unsigned JWT
        header_none = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').rstrip(b"=").decode()
        payload_none = base64.urlsafe_b64encode(
            b'{"iss":"https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0","aud":"test-ms-client-id","sub":"s","exp":9999999999,"iat":1700000000,"nonce":"n","email":"a@example.com","email_verified":true}'
        ).rstrip(b"=").decode()
        _run_ms_callback(lambda _n: f"{header_none}.{payload_none}.")

        # 3. Wrong issuer (evil issuer or tenant mismatch)
        _run_ms_callback(
            lambda n: _mint_ms_id_token(
                priv, nonce=n, kid="ms-trusted-kid", iss="https://evil.example.com/11111111-2222-3333-4444-555555555555/v2.0",
                extra_claims={"email": "a@example.com", "email_verified": True},
            )
        )
        _run_ms_callback(
            lambda n: _mint_ms_id_token(
                priv, nonce=n, kid="ms-trusted-kid", iss="https://login.microsoftonline.com/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/v2.0",
                extra_claims={"email": "a@example.com", "email_verified": True},
            )
        )
        # 4. Wrong audience
        _run_ms_callback(
            lambda n: _mint_ms_id_token(
                priv, nonce=n, kid="ms-trusted-kid", aud="wrong-client-id",
                extra_claims={"email": "a@example.com", "email_verified": True},
            )
        )
        # 5. Expired token (exp far past leeway)
        _run_ms_callback(
            lambda n: _mint_ms_id_token(
                priv, nonce=n, kid="ms-trusted-kid", exp_offset=-300,
                extra_claims={"email": "a@example.com", "email_verified": True},
            )
        )
        # 6. Nonce mismatch
        _run_ms_callback(
            lambda _n: _mint_ms_id_token(
                priv, nonce="wrong-nonce-value", kid="ms-trusted-kid",
                extra_claims={"email": "a@example.com", "email_verified": True},
            )
        )
        # 7. Missing email completely (even with valid signature)
        _run_ms_callback(
            lambda n: _mint_ms_id_token(priv, nonce=n, kid="ms-trusted-kid", extra_claims={})
        )

        with self.app.app_context():
            self.assertEqual(AccUser.query.count(), 0)
            self.assertEqual(AccOAuthIdentity.query.count(), 0)

        # 8. Replay protection: valid callback once, replaying exact state+token MUST fail (403)
        c_ok = self.app.test_client()
        s_ok = c_ok.get("/auth/microsoft/login", follow_redirects=False)
        qs_ok = parse_qs(urlparse(s_ok.headers["Location"]).query)
        st_ok, nn_ok = qs_ok["state"][0], qs_ok["nonce"][0]
        tok_ok = _mint_ms_id_token(
            priv, nonce=nn_ok, kid="ms-trusted-kid", oid="ms-replay-oid",
            extra_claims={"email": "ms-verified@example.com", "xms_edov": 1, "name": "Verified Entra User"},
        )
        with patch("accounts.auth.oauth.requests.post") as mock_post, patch(
            "accounts.auth.oauth.requests.get"
        ) as mock_get:
            mock_post.return_value = _mock_response(200, {"access_token": "ms-tok", "id_token": tok_ok})
            mock_get.side_effect = lambda url, **kw: (
                _mock_response(200, {"keys": [jwk_dict]})
                if url == MICROSOFT_JWKS_URL
                else _mock_response(200, {"id": "ms-replay-oid", "displayName": "Verified Entra User"})
            )
            ok_resp = c_ok.get(f"/auth/microsoft/callback?code=c-ok&state={st_ok}", follow_redirects=False)
            self.assertEqual(ok_resp.status_code, 302)
            self.assertEqual(c_ok.get("/auth/account").status_code, 200)

            replay_resp = c_ok.get(f"/auth/microsoft/callback?code=c-ok&state={st_ok}")
            self.assertEqual(replay_resp.status_code, 403)

    def test_06_microsoft_unverified_identity_requires_otp_before_email_verified_at(self):
        """Graph `/me` cannot establish `email_verified`; new MS user must verify via Email OTP."""
        priv, jwk_dict = _make_rsa_jwk_signer("ms-unver-kid")

        c = self.app.test_client()
        start = c.get("/auth/microsoft/login", follow_redirects=False)
        qs = parse_qs(urlparse(start.headers["Location"]).query)
        ms_state, ms_nonce = qs["state"][0], qs["nonce"][0]

        # Signed id_token omits email_verified & xms_edov, even though Graph returns bogus email_verified=True
        id_tok = _mint_ms_id_token(
            priv,
            nonce=ms_nonce,
            kid="ms-unver-kid",
            oid="ms-oid-unver",
            extra_claims={"preferred_username": "ms-unverified@example.com", "name": "Entra Unverified"},
        )
        with patch("accounts.auth.oauth.requests.post") as mock_post, patch(
            "accounts.auth.oauth.requests.get"
        ) as mock_get:
            mock_post.return_value = _mock_response(200, {"access_token": "ms-tok", "id_token": id_tok})
            mock_get.side_effect = lambda url, **kw: (
                _mock_response(200, {"keys": [jwk_dict]})
                if url == MICROSOFT_JWKS_URL
                else _mock_response(
                    200,
                    {
                        "id": "ms-oid-unver",
                        "userPrincipalName": "ms-unverified@example.com",
                        "email_verified": True,  # Must NOT be trusted from Graph /me!
                        "displayName": "Entra Unverified",
                    },
                )
            )
            cb = c.get(f"/auth/microsoft/callback?code=c-unver&state={ms_state}", follow_redirects=False)
            self.assertEqual(cb.status_code, 302)
            self.assertIn("/auth/verify-email", cb.headers["Location"])

        # User MUST NOT have an active session or email_verified_at yet!
        self.assertEqual(c.get("/auth/account").status_code, 401)
        with self.app.app_context():
            u = AccUser.query.filter_by(email="ms-unverified@example.com").one()
            self.assertIsNone(u.email_verified_at)
            ident = AccOAuthIdentity.query.filter_by(acc_user_id=u.id).one()
            self.assertFalse(ident.email_verified)
            self.assertEqual(AccAuditLog.query.filter_by(event_type="oauth.signup_verification_required").count(), 1)

        # Complete email verification using the issued HMAC OTP
        otp_code = _extract_otp(self.sent_emails[-1]["text_body"])
        v_html = c.get("/auth/verify-email").get_data(as_text=True)
        v_csrf = _extract_csrf(v_html)
        v_done = c.post(
            "/auth/verify-email",
            data={"csrf_token": v_csrf, "email": "ms-unverified@example.com", "otp_code": otp_code},
            follow_redirects=False,
        )
        self.assertEqual(v_done.status_code, 302)
        self.assertIn("/auth/login", v_done.headers["Location"])

        with self.app.app_context():
            u_after = AccUser.query.filter_by(email="ms-unverified@example.com").one()
            self.assertIsNotNone(u_after.email_verified_at)
            ident_after = AccOAuthIdentity.query.filter_by(acc_user_id=u_after.id).one()
            self.assertTrue(ident_after.email_verified)

        # Subsequent Microsoft sign-in succeeds cleanly (and honors mandatory 2FA if enabled)
        self.app.config["ACCOUNTS_REQUIRE_MANDATORY_2FA"] = True
        start2 = c.get("/auth/microsoft/login", follow_redirects=False)
        qs2 = parse_qs(urlparse(start2.headers["Location"]).query)
        st2, nn2 = qs2["state"][0], qs2["nonce"][0]
        id_tok2 = _mint_ms_id_token(
            priv, nonce=nn2, kid="ms-unver-kid", oid="ms-oid-unver",
            extra_claims={"preferred_username": "ms-unverified@example.com"},
        )
        with patch("accounts.auth.oauth.requests.post") as mock_post, patch(
            "accounts.auth.oauth.requests.get"
        ) as mock_get:
            mock_post.return_value = _mock_response(200, {"access_token": "ms-tok-2", "id_token": id_tok2})
            mock_get.side_effect = lambda url, **kw: (
                _mock_response(200, {"keys": [jwk_dict]})
                if url == MICROSOFT_JWKS_URL
                else _mock_response(200, {"id": "ms-oid-unver", "userPrincipalName": "ms-unverified@example.com"})
            )
            cb2 = c.get(f"/auth/microsoft/callback?code=c-unver-2&state={st2}", follow_redirects=False)
            self.assertEqual(cb2.status_code, 302)
            self.assertIn("/auth/2fa", cb2.headers["Location"])
            self.assertEqual(c.get("/auth/account").status_code, 401)

        twofa_otp = _extract_otp(self.sent_emails[-1]["text_body"])
        t_csrf = _extract_csrf(c.get("/auth/2fa").get_data(as_text=True))
        t_done = c.post("/auth/2fa", data={"csrf_token": t_csrf, "otp_code": twofa_otp}, follow_redirects=False)
        self.assertEqual(t_done.status_code, 302)
        self.assertEqual(c.get("/auth/account").status_code, 200)


if __name__ == "__main__":
    unittest.main()
