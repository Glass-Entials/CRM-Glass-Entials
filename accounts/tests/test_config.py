import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from accounts.config import (
    build_accounts_config,
    resolve_accounts_database_uri,
    validate_accounts_config,
)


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

    def test_dev_without_accounts_db_url_uses_isolated_dev_db_never_crm_database_url(self):
        env = {
            "ACCOUNTS_ENV": "development",
            "DATABASE_URL": "mysql+pymysql://crm_user:crm_pass@prod-db:3306/crm_db",
        }
        uri = resolve_accounts_database_uri(env)
        self.assertTrue(uri.startswith("sqlite:///"))
        self.assertTrue(uri.endswith("/var/accounts_dev.db"))
        self.assertNotIn("prod-db", uri)

        built = build_accounts_config(env)
        self.assertEqual(built["SQLALCHEMY_DATABASE_URI"], uri)

    def test_production_without_accounts_db_url_fails_closed_even_if_crm_database_url_set(self):
        env = {
            "ACCOUNTS_ENV": "production",
            "DATABASE_URL": "mysql+pymysql://crm_user:crm_pass@prod-db:3306/crm_db",
            "ACCOUNTS_SECRET_KEY": "A" * 40,
            "ACCOUNTS_OTP_HMAC_SECRET": "B" * 40,
            "CRM_ACCOUNTS_HANDOFF_SECRET": "C" * 40,
        }
        self.assertEqual(resolve_accounts_database_uri(env), "")
        built = build_accounts_config(env)
        with self.assertRaises(ValueError):
            validate_accounts_config(built)

    def test_production_with_explicit_accounts_db_url_targeting_shared_crm_db_passes(self):
        shared_uri = "mysql+pymysql://crm_user:crm_pass@127.0.0.1:3306/crm_db"
        env = {
            "ACCOUNTS_ENV": "production",
            "ACCOUNTS_DATABASE_URL": shared_uri,
            "ACCOUNTS_SECRET_KEY": "A" * 40,
            "ACCOUNTS_OTP_HMAC_SECRET": "B" * 40,
            "CRM_ACCOUNTS_HANDOFF_SECRET": "C" * 40,
        }
        self.assertEqual(resolve_accounts_database_uri(env), shared_uri)
        built = build_accounts_config(env)
        validate_accounts_config(built)
        self.assertEqual(built["SQLALCHEMY_DATABASE_URI"], shared_uri)

    def test_wsgi_loads_root_dotenv_before_evaluating_accounts_config(self):
        repo_root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = (Path(tmpdir) / "dotenv_loaded_accounts.db").as_posix()
            fake_dotenv = Path(tmpdir) / ".env"
            fake_dotenv.write_text(
                "\n".join(
                    [
                        "ACCOUNTS_ENV=development",
                        f"ACCOUNTS_DATABASE_URL=sqlite:///{temp_db}",
                        "ACCOUNTS_SECRET_KEY=dotenv-injected-accounts-secret-key-val",
                    ]
                ),
                encoding="utf-8",
            )

            script = (
                "import os, dotenv\n"
                "real_load_dotenv = dotenv.load_dotenv\n"
                "calls = []\n"
                "def fake_load(path, *a, **kw):\n"
                "    calls.append(os.path.normpath(path))\n"
                f"    return real_load_dotenv({str(fake_dotenv)!r}, override=True)\n"
                "dotenv.load_dotenv = fake_load\n"
                "for k in ('ACCOUNTS_ENV', 'ACCOUNTS_DATABASE_URL', 'ACCOUNTS_SECRET_KEY', 'FLASK_ENV', 'DATABASE_URL'):\n"
                "    os.environ.pop(k, None)\n"
                "import accounts.wsgi as w\n"
                f"expected_path = os.path.normpath(os.path.join({str(repo_root)!r}, '.env'))\n"
                "assert calls == [expected_path], f'unexpected calls: {calls}'\n"
                "assert w.application.config['ACCOUNTS_SECRET_KEY'] == 'dotenv-injected-accounts-secret-key-val'\n"
                f"assert w.application.config['SQLALCHEMY_DATABASE_URI'] == 'sqlite:///{temp_db}'\n"
                "print('WSGI_DOTENV_ORDER_OK')\n"
            )
            proc = subprocess.run(
                [sys.executable, "-c", script],
                cwd=str(repo_root),
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            self.assertIn("WSGI_DOTENV_ORDER_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
