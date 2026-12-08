import os
import sys
import unittest
from datetime import datetime

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from flask import g
from werkzeug.security import generate_password_hash
import app as app_module
from model import (
    db,
    Organization,
    User,
    UserRole,
    Employee,
    Project,
    Expense,
    ExpenseCategory,
    ExpenseStatus,
)


class ExpenseModuleFilterAndUITestCase(unittest.TestCase):
    """Integration tests for Expense Module Team Member & Month filters and upgraded UI."""

    @classmethod
    def setUpClass(cls):
        cls.flask_app = app_module.app
        cls.flask_app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            WTF_CSRF_ENABLED=False,
            SESSION_COOKIE_SECURE=False,
        )
        cls.ctx = cls.flask_app.app_context()
        cls.ctx.push()
        db.create_all()

        org1 = Organization(name="GlassEntials Exp Org1", unique_code="EX001")
        org2 = Organization(name="Foreign Exp Org2", unique_code="EX002")
        db.session.add_all([org1, org2])
        db.session.flush()
        cls.org1_id = org1.id
        cls.org2_id = org2.id

        u_admin = User(
            username="exp_admin1",
            email="exp_admin1@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org1.id,
        )
        u_emp1 = User(
            username="exp_emp1",
            email="exp_emp1@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.EMPLOYEE,
            organization_id=org1.id,
        )
        u_emp2 = User(
            username="exp_emp2",
            email="exp_emp2@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.EMPLOYEE,
            organization_id=org1.id,
        )
        u_foreign = User(
            username="exp_foreign",
            email="exp_foreign@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org2.id,
        )
        db.session.add_all([u_admin, u_emp1, u_emp2, u_foreign])
        db.session.flush()
        cls.u_admin_id = u_admin.id
        cls.u_emp1_id = u_emp1.id

        e_admin = Employee(user_id=u_admin.id, name="Rohan Mehta", position="Admin", organization_id=org1.id)
        e_emp1 = Employee(user_id=u_emp1.id, name="Asha Patel", position="Site Engineer", organization_id=org1.id)
        e_emp2 = Employee(user_id=u_emp2.id, name="Vikram Solanki", position="Coordinator", organization_id=org1.id)
        e_foreign = Employee(user_id=u_foreign.id, name="Foreign Intruder", position="Admin", organization_id=org2.id)
        db.session.add_all([e_admin, e_emp1, e_emp2, e_foreign])
        db.session.flush()
        cls.e_emp1_id = e_emp1.id
        cls.e_emp2_id = e_emp2.id

        proj = Project(name="Horizon Tower Facade", organization_id=org1.id, created_by=e_admin.id)
        db.session.add(proj)
        db.session.flush()

        exp1 = Expense(
            title="Site Visit Cab",
            amount=1500.0,
            date=datetime(2026, 11, 14, 10, 0),
            category=ExpenseCategory.TRAVEL,
            status=ExpenseStatus.PENDING,
            organization_id=org1.id,
            employee_id=e_emp1.id,
            project_id=proj.id,
        )
        exp2 = Expense(
            title="Silicone Sealant Purchase",
            amount=3200.0,
            date=datetime(2026, 12, 3, 14, 30),
            category=ExpenseCategory.MATERIALS,
            status=ExpenseStatus.APPROVED,
            organization_id=org1.id,
            employee_id=e_emp2.id,
            project_id=proj.id,
        )
        exp_foreign = Expense(
            title="Foreign Tenant Expense",
            amount=9999.0,
            date=datetime(2026, 12, 5, 9, 0),
            category=ExpenseCategory.OFFICE_SUPPLIES,
            status=ExpenseStatus.PAID,
            organization_id=org2.id,
            employee_id=e_foreign.id,
        )
        db.session.add_all([exp1, exp2, exp_foreign])
        db.session.commit()
        cls.exp1_id = exp1.id

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def _login(self, user_id):
        g.pop("_login_user", None)
        client = self.flask_app.test_client()
        with client.session_transaction() as sess:
            sess["_user_id"] = str(user_id)
            sess["_fresh"] = True
        return client

    def test_01_admin_sees_team_member_and_month_filters_with_tenant_isolation(self):
        client = self._login(self.u_admin_id)
        resp = client.get(f"/expenses/?member={self.e_emp1_id}&month=2026-11")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        # Upgraded UI controls & filter dropdowns present
        for token in (
            'id="memberFilter"',
            'id="monthFilter"',
            'id="categoryFilter"',
            'id="statusFilter"',
            'id="kpiTotalAmount"',
            'id="activeFilterChips"',
            'id="exportCsvBtn"',
            "Asha Patel",
            "Vikram Solanki",
            "November 2026",
            "December 2026",
            'data-month="2026-11"',
            f'data-employee-id="{self.e_emp1_id}"',
            f'option value="{self.e_emp1_id}" data-label="Asha Patel" selected',
            'option value="2026-11" data-label="November 2026" selected',
        ):
            self.assertIn(token, html)

        # Foreign org member/expense must NOT leak
        self.assertNotIn("Foreign Intruder", html)
        self.assertNotIn("Foreign Tenant Expense", html)

    def test_02_employee_sees_only_own_expenses_and_month_filter(self):
        client = self._login(self.u_emp1_id)
        resp = client.get(f"/expenses/?member={self.e_emp2_id}&month=2026-11")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn("Site Visit Cab", html)
        self.assertNotIn("Silicone Sealant Purchase", html)
        self.assertNotIn("Vikram Solanki", html)
        self.assertIn('id="monthFilter"', html)
        self.assertIn('<input type="hidden" id="memberFilter" value="">', html)

    def test_03_status_update_preserves_safe_filter_redirect_and_blocks_external(self):
        client = self._login(self.u_admin_id)
        target_next = f"/expenses/?member={self.e_emp1_id}&month=2026-11"
        resp = client.post(
            f"/expenses/status/{self.exp1_id}",
            data={"status": "Approved", "next": target_next},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn(target_next, resp.location)

        # Unsafe external redirect fallback to /expenses/
        resp_ext = client.post(
            f"/expenses/status/{self.exp1_id}",
            data={"status": "Paid", "next": "https://evil.example.com/phish"},
            follow_redirects=False,
        )
        self.assertEqual(resp_ext.status_code, 302)
        self.assertTrue(resp_ext.location.endswith("/expenses/"))


if __name__ == "__main__":
    unittest.main()
