import unittest
from unittest.mock import patch

from accounts.tests.conftest import make_test_accounts_app
from model import db


class AccountsAppFactoryTests(unittest.TestCase):
    def setUp(self):
        self.app = make_test_accounts_app("sqlite:///:memory:")
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()

    def test_factory_initializes_independently_with_host_only_cookie(self):
        self.assertEqual(self.app.name, "accounts")
        self.assertEqual(self.app.config["SESSION_COOKIE_NAME"], "accounts_session")
        self.assertIsNone(self.app.config["SESSION_COOKIE_DOMAIN"])
        self.assertTrue(self.app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(self.app.config["SESSION_COOKIE_SAMESITE"], "Lax")
        self.assertTrue(self.app.config["ACCOUNTS_READONLY_CRM_GUARD"])
        from accounts.extensions import acc_login_manager

        self.assertIs(self.app.login_manager, acc_login_manager)
        self.assertIn("sqlalchemy", self.app.extensions)
        self.assertIn("csrf", self.app.extensions)
        self.assertIn("limiter", self.app.extensions)
        self.assertIn("migrate", self.app.extensions)

    def test_health_endpoint_ok_and_security_headers(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.get_json(),
            {
                "status": "ok",
                "service": "glassentials-accounts",
                "db": "connected",
            },
        )
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")

    def test_health_endpoint_returns_503_without_leaking_secrets_on_db_error(self):
        with patch.object(db.session, "execute", side_effect=RuntimeError("db down secret-dsn")):
            resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 503)
        payload = resp.get_json()
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["db"], "unavailable")
        self.assertNotIn("secret-dsn", resp.get_data(as_text=True))

    def test_crm_app_imports_and_runs_alongside_accounts(self):
        import app as crm_module

        crm_app = crm_module.app
        self.assertNotEqual(crm_app.name, self.app.name)
        self.assertNotEqual(
            crm_app.config.get("SESSION_COOKIE_NAME"),
            self.app.config.get("SESSION_COOKIE_NAME"),
        )
        self.assertIn("accounts", crm_app.blueprints)
        self.assertIsNot(crm_app.login_manager, self.app.login_manager)


if __name__ == "__main__":
    unittest.main()
