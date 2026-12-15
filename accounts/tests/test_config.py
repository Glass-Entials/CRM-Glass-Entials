import os
import unittest
from unittest.mock import patch

from accounts.config import validate_accounts_config


def _valid_prod_config() -> dict:
    return {
        "ACCOUNTS_ENV": "production",
        "TESTING": False,
        "SQLALCHEMY_DATABASE_URI": "mysql+pymysql://u:p@127.0.0.1:3306/crm_db",
        "ACCOUNTS_SECRET_KEY": "A" * 40,
        "ACCOUNTS_OTP_HMAC_SECRET": "B" * 40,
        "CRM_ACCOUNTS_HANDOFF_SECRET": "C" * 40,
        "SESSION_COOKIE_NAME": "accounts_session",
        "SESSION_COOKIE_DOMAIN": None,
        "SESSION_COOKIE_SECURE": True,
    }


class AccountsConfigValidationTests(unittest.TestCase):
    def test_valid_production_config_passes(self):
        cfg = _valid_prod_config()
        validate_accounts_config(cfg)
        self.assertEqual(cfg["SECRET_KEY"], cfg["ACCOUNTS_SECRET_KEY"])

    def test_missing_or_weak_secrets_fail_closed_in_production(self):
        for secret_key in (
            "ACCOUNTS_SECRET_KEY",
            "ACCOUNTS_OTP_HMAC_SECRET",
            "CRM_ACCOUNTS_HANDOFF_SECRET",
        ):
            with self.subTest(secret_key=secret_key):
                cfg = _valid_prod_config()
                cfg[secret_key] = "secret123"
                with self.assertRaises(ValueError) as ctx:
                    validate_accounts_config(cfg)
                self.assertNotIn("secret123", str(ctx.exception))

                cfg_short = _valid_prod_config()
                cfg_short[secret_key] = "too-short-secret"
                with self.assertRaises(ValueError) as ctx_short:
                    validate_accounts_config(cfg_short)
                self.assertNotIn("too-short-secret", str(ctx_short.exception))

    def test_reusing_crm_secret_key_fails_closed(self):
        cfg = _valid_prod_config()
        with patch.dict(os.environ, {"SECRET_KEY": "A" * 40}):
            with self.assertRaises(RuntimeError):
                validate_accounts_config(cfg)

    def test_reusing_otp_or_handoff_secrets_fails_closed(self):
        cfg1 = _valid_prod_config()
        cfg1["ACCOUNTS_OTP_HMAC_SECRET"] = cfg1["ACCOUNTS_SECRET_KEY"]
        with self.assertRaises(RuntimeError):
            validate_accounts_config(cfg1)

        cfg2 = _valid_prod_config()
        cfg2["CRM_ACCOUNTS_HANDOFF_SECRET"] = cfg2["ACCOUNTS_SECRET_KEY"]
        with self.assertRaises(RuntimeError):
            validate_accounts_config(cfg2)

    def test_invalid_db_uri_or_sqlite_in_prod_fails_closed(self):
        for bad_uri in ("", "not-a-uri", "redis://localhost:6379/0", "sqlite:///local.db"):
            with self.subTest(bad_uri=bad_uri):
                cfg = _valid_prod_config()
                cfg["SQLALCHEMY_DATABASE_URI"] = bad_uri
                with self.assertRaises(ValueError) as ctx:
                    validate_accounts_config(cfg)
                if bad_uri:
                    self.assertNotIn(bad_uri, str(ctx.exception))

    def test_cookie_isolation_requirements_enforced(self):
        cfg1 = _valid_prod_config()
        cfg1["SESSION_COOKIE_NAME"] = "session"
        with self.assertRaises(RuntimeError):
            validate_accounts_config(cfg1)

        cfg2 = _valid_prod_config()
        cfg2["SESSION_COOKIE_DOMAIN"] = ".glassentials.in"
        with self.assertRaises(RuntimeError):
            validate_accounts_config(cfg2)

        cfg3 = _valid_prod_config()
        cfg3["SESSION_COOKIE_SECURE"] = False
        with self.assertRaises(RuntimeError):
            validate_accounts_config(cfg3)

    def test_testing_flag_forbidden_in_production_mode(self):
        cfg = _valid_prod_config()
        cfg["TESTING"] = True
        with self.assertRaises(RuntimeError):
            validate_accounts_config(cfg)


if __name__ == "__main__":
    unittest.main()
