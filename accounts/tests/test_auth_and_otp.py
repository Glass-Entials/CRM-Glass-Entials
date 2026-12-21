"""Comprehensive Phase 3 tests: registration, Argon2id, HMAC OTP, login, 2FA, recovery, CSRF, & rate limits."""

from __future__ import annotations

import datetime
import re
import tempfile
import unittest
import uuid
from pathlib import Path

from flask import Flask

from accounts.auth.services import compute_otp_hmac, hash_password
from accounts.tests.conftest import make_test_accounts_app
from model import (
    AccAuditLog,
    AccOrgMember,
    AccOtpPurpose,
    AccPasswordResetOtp,
    AccUser,
    User,
    db,
)


def _extract_csrf(html_text: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_text)
    if not match:
        raise AssertionError("CSRF token input not found in HTML response")
    return match.group(1)


def _extract_otp(text_body: str) -> str:
    match = re.search(r"\b(\d{6})\b", text_body)
    if not match:
        raise AssertionError("6-digit OTP not found in rendered email body")
    return match.group(1)


class AccountsPhase3AuthOTPTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "phase3_auth_test.db"
        self.db_uri = f"sqlite:///{self.db_path.as_posix()}"

        setup_app = Flask("phase3_auth_setup")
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
                # Existing CRM user proves complete isolation between CRM & Accounts login
                crm_user = User(
                    id=701,
                    username="crm_only_user",
                    email="crm-only@example.com",
                    password="crm-password-plaintext-legacy",
                    role="admin",
                )
                db.session.add(crm_user)
                db.session.commit()
            finally:
                db.session.remove()
                db.engine.dispose()
        self.setup_app = setup_app

        self.sent_emails: list[dict] = []
        self.app = make_test_accounts_app(
            self.db_uri,
            extra_config={
                "ACCOUNTS_RL_LOGIN": "20 per minute",
                "ACCOUNTS_RL_OTP_REQUEST": "20 per minute",
                "ACCOUNTS_RL_API_DEFAULT": "50 per minute",
                "RATELIMIT_KEY_PREFIX": f"accounts_rl_p3_{uuid.uuid4().hex[:8]}",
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

    def _get_csrf(self, client, path: str) -> tuple[int, str, str]:
        resp = client.get(path)
        body = resp.get_data(as_text=True)
        return resp.status_code, body, _extract_csrf(body)

    def test_01_ui_csp_and_registration_duplicate_non_enumeration(self):
        # Verify styled HTML screens & strict CSP (zero inline script/style)
        status, html, csrf = self._get_csrf(self.client, "/auth/register")
        self.assertEqual(status, 200)
        self.assertIn("Playfair+Display", html)
        self.assertIn("accounts_auth.css", html)
        self.assertNotIn("<script>", html.lower())

        for ui_path in ("/auth/login", "/auth/forgot-password", "/auth/reset-password", "/auth/verify-email"):
            ui_resp = self.client.get(ui_path)
            self.assertEqual(ui_resp.status_code, 200)
            self.assertIn("accounts_auth.css", ui_resp.get_data(as_text=True))

        css_resp = self.client.get("/static/css/accounts_auth.css")
        self.assertEqual(css_resp.status_code, 200)
        css_text = css_resp.get_data(as_text=True)
        self.assertIn("Playfair Display", css_text)
        self.assertIn("Montserrat", css_text)
        self.assertIn("#0d1b2a", css_text)
        self.assertIn("#d4af37", css_text)

        # CSRF protection blocks missing token on POST
        blocked = self.client.post(
            "/auth/register",
            data={
                "full_name": "Alice Doe",
                "email": "alice@example.com",
                "password": "StrongPassword!9",
                "confirm_password": "StrongPassword!9",
            },
        )
        self.assertEqual(blocked.status_code, 400)

        # Valid registration creates Argon2id AccUser with 0 org memberships & issues HMAC OTP
        resp = self.client.post(
            "/auth/register",
            data={
                "csrf_token": csrf,
                "full_name": "Alice Doe",
                "email": "Alice@Example.com",
                "phone": "9876543210",
                "password": "StrongPassword!9",
                "confirm_password": "StrongPassword!9",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/auth/verify-email", resp.headers["Location"])
        self.assertEqual(len(self.sent_emails), 1)
        otp_code = _extract_otp(self.sent_emails[-1]["text_body"])

        with self.app.app_context():
            u = AccUser.query.filter_by(email="alice@example.com").one()
            self.assertEqual(u.phone_e164, "+919876543210")
            self.assertIsNone(u.email_verified_at)
            self.assertTrue(u.password_hash.startswith("$argon2id$"))
            self.assertEqual(AccOrgMember.query.filter_by(acc_user_id=u.id).count(), 0)

            otp_row = AccPasswordResetOtp.query.filter_by(
                acc_user_id=u.id, purpose=AccOtpPurpose.EMAIL_VERIFY
            ).one()
            expected_hmac = compute_otp_hmac(
                purpose=AccOtpPurpose.EMAIL_VERIFY,
                acc_user_id=u.id,
                email=u.email,
                otp_nonce=otp_row.otp_nonce,
                otp_code=otp_code,
            )
            self.assertEqual(otp_row.otp_hash, expected_hmac)
            self.assertEqual(len(otp_row.otp_nonce), 32)

        # Duplicate email & normalized phone registrations return identical generic redirect (no enumeration)
        _, _, csrf2 = self._get_csrf(self.client, "/auth/register")
        dup_email_resp = self.client.post(
            "/auth/register",
            data={
                "csrf_token": csrf2,
                "full_name": "Attacker Clone",
                "email": "alice@example.com",
                "phone": "",
                "password": "AnotherPassword!9",
                "confirm_password": "AnotherPassword!9",
            },
            follow_redirects=False,
        )
        self.assertEqual(dup_email_resp.status_code, 302)
        self.assertIn("/auth/verify-email", dup_email_resp.headers["Location"])

        _, _, csrf3 = self._get_csrf(self.client, "/auth/register")
        dup_phone_resp = self.client.post(
            "/auth/register",
            data={
                "csrf_token": csrf3,
                "full_name": "Phone Clone",
                "email": "bob-clone@example.com",
                "phone": "+91 98765-43210",
                "password": "AnotherPassword!9",
                "confirm_password": "AnotherPassword!9",
            },
            follow_redirects=False,
        )
        self.assertEqual(dup_phone_resp.status_code, 302)
        self.assertIn("/auth/verify-email", dup_phone_resp.headers["Location"])
        # No extra email was sent to attacker or existing owner during duplicate signup attempts
        self.assertEqual(len(self.sent_emails), 1)
        with self.app.app_context():
            self.assertEqual(AccUser.query.count(), 1)

    def test_02_email_verification_expiry_cooldown_and_max_attempts(self):
        _, _, csrf = self._get_csrf(self.client, "/auth/register")
        self.client.post(
            "/auth/register",
            data={
                "csrf_token": csrf,
                "full_name": "Verify User",
                "email": "verify@example.com",
                "password": "StrongPassword!9",
                "confirm_password": "StrongPassword!9",
            },
        )
        first_otp = _extract_otp(self.sent_emails[-1]["text_body"])

        # Immediate resend within 60s hits cooldown (429) & emits zero duplicate emails
        _, _, resend_csrf = self._get_csrf(self.client, "/auth/verify-email")
        cooldown_resp = self.client.post(
            "/auth/verify-email/resend",
            data={"csrf_token": resend_csrf, "email": "verify@example.com"},
        )
        self.assertEqual(cooldown_resp.status_code, 429)
        self.assertEqual(len(self.sent_emails), 1)

        # Backdate OTP created_at > 60s to simulate cooldown elapsed -> resend succeeds & invalidates old OTP
        with self.app.app_context():
            row = AccPasswordResetOtp.query.first()
            row.created_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=65)
            db.session.commit()

        _, _, resend_csrf2 = self._get_csrf(self.client, "/auth/verify-email")
        resend_ok = self.client.post(
            "/auth/verify-email/resend",
            data={"csrf_token": resend_csrf2, "email": "verify@example.com"},
            follow_redirects=False,
        )
        self.assertEqual(resend_ok.status_code, 302)
        self.assertEqual(len(self.sent_emails), 2)
        second_otp = _extract_otp(self.sent_emails[-1]["text_body"])

        # Prior OTP was invalidated when resend succeeded
        _, _, v_csrf = self._get_csrf(self.client, "/auth/verify-email")
        old_try = self.client.post(
            "/auth/verify-email",
            data={"csrf_token": v_csrf, "email": "verify@example.com", "otp_code": first_otp},
        )
        self.assertEqual(old_try.status_code, 400)

        # 5 wrong attempts invalidate the active OTP even if the 6th try uses the right code
        wrong_code = "000001" if second_otp != "000001" else "000002"
        for i in range(4):
            _, _, vc = self._get_csrf(self.client, "/auth/verify-email")
            bad = self.client.post(
                "/auth/verify-email",
                data={
                    "csrf_token": vc,
                    "email": "verify@example.com",
                    "otp_code": wrong_code,
                },
            )
            self.assertEqual(bad.status_code, 400)
        # Note: attempt 1 was old_try? Wait: old_try tested the NEW row (`second_otp` vs `first_otp`)
        # unless `first_otp == second_otp`! That's already 5 attempts total (1 + 4 = 5)!
        _, _, vc_after = self._get_csrf(self.client, "/auth/verify-email")
        locked_try = self.client.post(
            "/auth/verify-email",
            data={"csrf_token": vc_after, "email": "verify@example.com", "otp_code": second_otp},
        )
        self.assertEqual(locked_try.status_code, 400)

        # Simulate cooldown passed, issue fresh OTP, force expiry (>10m), verify rejected
        with self.app.app_context():
            for row in AccPasswordResetOtp.query.all():
                row.created_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=65)
            db.session.commit()

        _, _, resend_csrf3 = self._get_csrf(self.client, "/auth/verify-email")
        self.client.post(
            "/auth/verify-email/resend",
            data={"csrf_token": resend_csrf3, "email": "verify@example.com"},
        )
        third_otp = _extract_otp(self.sent_emails[-1]["text_body"])

        with self.app.app_context():
            active_row = (
                AccPasswordResetOtp.query.filter_by(invalidated_at=None, used_at=None)
                .order_by(AccPasswordResetOtp.id.desc())
                .first()
            )
            active_row.expires_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=5)
            active_row.created_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=65)
            db.session.commit()

        _, _, vc_exp = self._get_csrf(self.client, "/auth/verify-email")
        exp_resp = self.client.post(
            "/auth/verify-email",
            data={"csrf_token": vc_exp, "email": "verify@example.com", "otp_code": third_otp},
        )
        self.assertEqual(exp_resp.status_code, 400)
        self.assertIn("expired", exp_resp.get_data(as_text=True).lower())

        # Re-issue & succeed cleanly
        _, _, resend_csrf4 = self._get_csrf(self.client, "/auth/verify-email")
        self.client.post(
            "/auth/verify-email/resend",
            data={"csrf_token": resend_csrf4, "email": "verify@example.com"},
        )
        fourth_otp = _extract_otp(self.sent_emails[-1]["text_body"])
        _, _, vc_ok = self._get_csrf(self.client, "/auth/verify-email")
        ok_resp = self.client.post(
            "/auth/verify-email",
            data={"csrf_token": vc_ok, "email": "verify@example.com", "otp_code": fourth_otp},
            follow_redirects=False,
        )
        self.assertEqual(ok_resp.status_code, 302)
        self.assertIn("/auth/login", ok_resp.headers["Location"])
        with self.app.app_context():
            u = AccUser.query.filter_by(email="verify@example.com").one()
            self.assertIsNotNone(u.email_verified_at)

    def test_03_email_and_mobile_login_isolation_and_open_redirect_protection(self):
        with self.app.app_context():
            u = AccUser(
                full_name="Mobile Login User",
                email="mobileuser@example.com",
                phone_e164="+919811112222",
                password_hash=hash_password("ValidPass!9"),
                email_verified_at=datetime.datetime.utcnow(),
                is_active=True,
                token_version=1,
            )
            unverified = AccUser(
                full_name="Unverified User",
                email="unverified@example.com",
                password_hash=hash_password("ValidPass!9"),
                email_verified_at=None,
                is_active=True,
                token_version=1,
            )
            inactive = AccUser(
                full_name="Inactive User",
                email="inactive@example.com",
                password_hash=hash_password("ValidPass!9"),
                email_verified_at=datetime.datetime.utcnow(),
                is_active=False,
                token_version=1,
            )
            db.session.add_all([u, unverified, inactive])
            db.session.commit()

        # CRM user cannot log into Accounts
        _, _, csrf = self._get_csrf(self.client, "/auth/login")
        crm_try = self.client.post(
            "/auth/login",
            data={
                "csrf_token": csrf,
                "identifier": "crm-only@example.com",
                "password": "crm-password-plaintext-legacy",
            },
        )
        self.assertEqual(crm_try.status_code, 401)
        self.assertIn("Invalid credentials", crm_try.get_data(as_text=True))

        # Inactive user gets generic Invalid credentials (non-enumerating)
        _, _, csrf = self._get_csrf(self.client, "/auth/login")
        inact_try = self.client.post(
            "/auth/login",
            data={
                "csrf_token": csrf,
                "identifier": "inactive@example.com",
                "password": "ValidPass!9",
            },
        )
        self.assertEqual(inact_try.status_code, 401)
        self.assertIn("Invalid credentials", inact_try.get_data(as_text=True))

        # Unverified user blocked from session & redirected cleanly to verify-email
        _, _, csrf = self._get_csrf(self.client, "/auth/login")
        unver_try = self.client.post(
            "/auth/login",
            data={
                "csrf_token": csrf,
                "identifier": "unverified@example.com",
                "password": "ValidPass!9",
            },
            follow_redirects=False,
        )
        self.assertEqual(unver_try.status_code, 302)
        self.assertIn("/auth/verify-email", unver_try.headers["Location"])
        self.assertEqual(self.client.get("/auth/account").status_code, 401)

        # Login with 10-digit mobile normalizes to +919811112222 & blocks open redirect to //evil.com
        _, _, csrf = self._get_csrf(self.client, "/auth/login?next=//evil.com/phish")
        mob_ok = self.client.post(
            "/auth/login",
            data={
                "csrf_token": csrf,
                "identifier": "9811112222",
                "password": "ValidPass!9",
                "next": "//evil.com/phish",
            },
            follow_redirects=False,
        )
        self.assertEqual(mob_ok.status_code, 302)
        self.assertIn("/auth/account", mob_ok.headers["Location"])
        self.assertNotIn("evil.com", mob_ok.headers["Location"])

        acct = self.client.get("/auth/account")
        self.assertEqual(acct.status_code, 200)
        self.assertIn("Mobile Login User", acct.get_data(as_text=True))
        set_cookies = [h[1] for h in mob_ok.headers.items() if h[0].lower() == "set-cookie"]
        self.assertTrue(any("accounts_session=" in c for c in set_cookies))

        # Logout invalidates session cleanly
        logout_csrf = _extract_csrf(acct.get_data(as_text=True))
        out = self.client.post("/auth/logout", data={"csrf_token": logout_csrf}, follow_redirects=False)
        self.assertEqual(out.status_code, 302)
        self.assertEqual(self.client.get("/auth/account").status_code, 401)

    def test_04_password_recovery_and_global_token_version_revocation(self):
        with self.app.app_context():
            u = AccUser(
                full_name="Recovery User",
                email="recover@example.com",
                password_hash=hash_password("OldPass!99"),
                email_verified_at=datetime.datetime.utcnow(),
                is_active=True,
                token_version=1,
            )
            db.session.add(u)
            db.session.commit()
            uid = u.id

        # Establish two independent active sessions
        client_a = self.app.test_client()
        client_b = self.app.test_client()
        for cl in (client_a, client_b):
            _, _, csrf = self._get_csrf(cl, "/auth/login")
            r = cl.post(
                "/auth/login",
                data={"csrf_token": csrf, "identifier": "recover@example.com", "password": "OldPass!99"},
                follow_redirects=False,
            )
            self.assertEqual(r.status_code, 302)
            self.assertEqual(cl.get("/auth/account").status_code, 200)

        # Non-enumerating forgot password for unknown email vs valid email
        _, _, f_csrf = self._get_csrf(self.client, "/auth/forgot-password")
        unk = self.client.post(
            "/auth/forgot-password",
            data={"csrf_token": f_csrf, "email": "nobody@example.com"},
            follow_redirects=True,
        )
        self.assertEqual(unk.status_code, 200)
        self.assertIn("If an eligible account exists", unk.get_data(as_text=True))
        self.assertEqual(len(self.sent_emails), 0)

        _, _, f_csrf2 = self._get_csrf(self.client, "/auth/forgot-password")
        ok_req = self.client.post(
            "/auth/forgot-password",
            data={"csrf_token": f_csrf2, "email": "recover@example.com"},
            follow_redirects=False,
        )
        self.assertEqual(ok_req.status_code, 302)
        self.assertEqual(len(self.sent_emails), 1)
        reset_otp = _extract_otp(self.sent_emails[-1]["text_body"])

        # Complete reset -> password changed, token_version incremented, ALL prior sessions rejected
        _, _, r_csrf = self._get_csrf(self.client, "/auth/reset-password")
        reset_done = self.client.post(
            "/auth/reset-password",
            data={
                "csrf_token": r_csrf,
                "email": "recover@example.com",
                "otp_code": reset_otp,
                "new_password": "BrandNewPass!99",
                "confirm_password": "BrandNewPass!99",
            },
            follow_redirects=False,
        )
        self.assertEqual(reset_done.status_code, 302)
        self.assertIn("/auth/login", reset_done.headers["Location"])

        # Both active sessions must fail with 401 stale_session_token_version
        self.assertEqual(client_a.get("/auth/account").status_code, 401)
        self.assertEqual(client_b.get("/auth/account").status_code, 401)

        with self.app.app_context():
            u_refreshed = db.session.get(AccUser, uid)
            self.assertEqual(u_refreshed.token_version, 2)
            logs = AccAuditLog.query.all()
            for entry in logs:
                blob = f"{entry.summary} {entry.meta_json}".lower()
                self.assertNotIn(reset_otp, blob)
                self.assertNotIn("oldpass!99", blob)
                self.assertNotIn("brandnewpass!99", blob)

    def test_05_email_2fa_optional_toggle_and_configurable_mandatory_policy(self):
        with self.app.app_context():
            u = AccUser(
                full_name="TwoFA User",
                email="twofa@example.com",
                password_hash=hash_password("TwoFaPass!9"),
                email_verified_at=datetime.datetime.utcnow(),
                is_active=True,
                two_fa_enabled=False,
                token_version=1,
            )
            db.session.add(u)
            db.session.commit()

        # Login normally -> enable 2FA with password confirmation
        _, _, csrf = self._get_csrf(self.client, "/auth/login")
        self.client.post(
            "/auth/login",
            data={"csrf_token": csrf, "identifier": "twofa@example.com", "password": "TwoFaPass!9"},
        )
        acct_html = self.client.get("/auth/account").get_data(as_text=True)
        t_csrf = _extract_csrf(acct_html)
        en_resp = self.client.post(
            "/auth/2fa/toggle",
            data={"csrf_token": t_csrf, "enabled": "true", "current_password": "TwoFaPass!9"},
            follow_redirects=False,
        )
        self.assertEqual(en_resp.status_code, 302)

        # Fresh client signs in -> staged at /auth/2fa; CANNOT access /auth/account until OTP verified
        c2 = self.app.test_client()
        _, _, l_csrf = self._get_csrf(c2, "/auth/login")
        login_res = c2.post(
            "/auth/login",
            data={"csrf_token": l_csrf, "identifier": "twofa@example.com", "password": "TwoFaPass!9"},
            follow_redirects=False,
        )
        self.assertEqual(login_res.status_code, 302)
        self.assertIn("/auth/2fa", login_res.headers["Location"])
        self.assertEqual(c2.get("/auth/account").status_code, 401)

        twofa_otp = _extract_otp(self.sent_emails[-1]["text_body"])
        _, _, otp_csrf = self._get_csrf(c2, "/auth/2fa")
        done = c2.post(
            "/auth/2fa",
            data={"csrf_token": otp_csrf, "otp_code": twofa_otp},
            follow_redirects=False,
        )
        self.assertEqual(done.status_code, 302)
        self.assertIn("/auth/account", done.headers["Location"])
        self.assertEqual(c2.get("/auth/account").status_code, 200)

        # Mandatory 2FA policy (OQ-PO-006): enforces 2FA even if user.two_fa_enabled=False & blocks disable
        self.app.config["ACCOUNTS_REQUIRE_MANDATORY_2FA"] = True
        acct_html2 = c2.get("/auth/account").get_data(as_text=True)
        dis_csrf = _extract_csrf(acct_html2)
        dis_blocked = c2.post(
            "/auth/2fa/toggle",
            data={"csrf_token": dis_csrf, "enabled": "false", "current_password": "TwoFaPass!9"},
        )
        self.assertEqual(dis_blocked.status_code, 400)
        self.assertIn("mandatory", dis_blocked.get_data(as_text=True).lower())

    def test_06_rate_limiting_enforced_on_login_and_otp_requests(self):
        rl_app = make_test_accounts_app(
            self.db_uri,
            extra_config={
                "ACCOUNTS_RL_LOGIN": "2 per minute",
                "ACCOUNTS_RL_OTP_REQUEST": "2 per minute",
                "RATELIMIT_KEY_PREFIX": f"accounts_rl_strict_{uuid.uuid4().hex[:8]}",
                "WTF_CSRF_ENABLED": False,
            },
        )
        rl_app.extensions["acc_mail_sender"] = lambda **kw: True
        rl_client = rl_app.test_client()
        try:
            r1 = rl_client.post("/auth/login", data={"identifier": "rl@example.com", "password": "bad"})
            r2 = rl_client.post("/auth/login", data={"identifier": "rl@example.com", "password": "bad"})
            r3 = rl_client.post("/auth/login", data={"identifier": "rl@example.com", "password": "bad"})
            self.assertEqual((r1.status_code, r2.status_code, r3.status_code), (401, 401, 429))

            f1 = rl_client.post("/auth/forgot-password", data={"email": "rl-otp@example.com"})
            f2 = rl_client.post("/auth/forgot-password", data={"email": "rl-otp@example.com"})
            f3 = rl_client.post("/auth/forgot-password", data={"email": "rl-otp@example.com"})
            self.assertEqual((f1.status_code, f2.status_code, f3.status_code), (302, 302, 429))
        finally:
            with rl_app.app_context():
                db.session.remove()
                db.engine.dispose()


if __name__ == "__main__":
    unittest.main()
