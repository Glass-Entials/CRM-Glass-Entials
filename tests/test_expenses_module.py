import io
import os
import shutil
import sys
import tempfile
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
    AccOrganization,
    AccUser,
    AccOrgMember,
    AccOrgRole,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccMemberStatus,
)


class ExpenseModuleFilterAndUITestCase(unittest.TestCase):
    """CRM Expense lockdown, private avatar route, and role helper regression tests."""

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
        cls.u_emp2_id = u_emp2.id
        cls.u_foreign_id = u_foreign.id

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

    def test_01_legacy_crm_expenses_locked_with_migration_notice(self):
        client = self._login(self.u_admin_id)
        for path in ("/expenses/", "/expenses/add", f"/expenses/view/{self.exp1_id}"):
            resp = client.get(path)
            self.assertEqual(resp.status_code, 200)
            html = resp.get_data(as_text=True)
            self.assertIn("GlassEntials Accounts", html)
            self.assertIn('value="/expenses"', html)

        # Unauthenticated still redirects to login
        g.pop("_login_user", None)
        unauth = self.flask_app.test_client().get("/expenses/")
        self.assertIn(unauth.status_code, (302, 401))

    def test_02_legacy_crm_expense_mutations_blocked_403(self):
        client = self._login(self.u_admin_id)
        resp_add = client.post(
            "/expenses/add",
            data={"title": "BLOCKED_LEGACY_EXP", "amount": "500", "category": "Travel"},
        )
        self.assertEqual(resp_add.status_code, 403)
        self.assertTrue(resp_add.get_json().get("migrated"))
        self.assertIsNone(Expense.query.filter_by(title="BLOCKED_LEGACY_EXP").first())

        resp_status = client.post(
            f"/expenses/status/{self.exp1_id}",
            data={"status": "Approved"},
        )
        self.assertEqual(resp_status.status_code, 403)

    def test_03_private_receipt_storage_and_crm_profile_pic_route(self):
        tmp_dir = tempfile.mkdtemp(prefix="exp_priv_")
        prev_up = self.flask_app.config.get("UPLOAD_FOLDER")
        prev_priv = self.flask_app.config.get("PRIVATE_UPLOAD_FOLDER")
        self.flask_app.config["UPLOAD_FOLDER"] = tmp_dir
        self.flask_app.config["PRIVATE_UPLOAD_FOLDER"] = tmp_dir
        try:
            from routes.expenses import save_uploaded_files
            from werkzeug.datastructures import FileStorage

            png_hdr = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
            fs = FileStorage(stream=io.BytesIO(png_hdr + b"receipt-body"), filename="cab_bill.png", content_type="image/png")
            saved_name = save_uploaded_files([fs])
            self.assertTrue(saved_name and saved_name.endswith(".png"))
            priv_file = os.path.join(tmp_dir, "receipts", saved_name)
            self.assertTrue(os.path.isfile(priv_file))

            # Legacy CRM /expenses/receipt/... is locked down too
            admin_client = self._login(self.u_admin_id)
            self.assertEqual(admin_client.get(f"/expenses/receipt/{self.exp1_id}/{saved_name}").status_code, 403)

            # Private employee profile pic route (/media/profile/<employee_id>) remains active on CRM
            pic_dir = os.path.join(tmp_dir, "profile_pics")
            os.makedirs(pic_dir, exist_ok=True)
            with open(os.path.join(pic_dir, "asha_avatar.png"), "wb") as fp:
                fp.write(png_hdr + b"avatar")
            emp1 = db.session.get(Employee, self.e_emp1_id)
            emp1.profile_pic = "asha_avatar.png"
            db.session.commit()

            emp2_client = self._login(self.u_emp2_id)
            same_org_r = emp2_client.get(f"/media/profile/{emp1.id}")
            self.assertEqual(same_org_r.status_code, 200)
            self.assertTrue(same_org_r.data.startswith(png_hdr))
            same_org_r.close()

            foreign_client = self._login(self.u_foreign_id)
            foreign_pic = foreign_client.get(f"/media/profile/{emp1.id}")
            self.assertEqual(foreign_pic.status_code, 404)

            g.pop("_login_user", None)
            unauth_pic = self.flask_app.test_client().get(f"/media/profile/{emp1.id}")
            self.assertIn(unauth_pic.status_code, (302, 401))
        finally:
            self.flask_app.config["UPLOAD_FOLDER"] = prev_up
            self.flask_app.config["PRIVATE_UPLOAD_FOLDER"] = prev_priv
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_04_is_admin_or_accountant_role_resolution(self):
        """CRM Admin, Accountant Employee, and Accounts-linked Accountant resolve accurately."""
        from utils.security import is_admin_or_accountant

        u_acc = User(
            username="exp_crm_acc",
            email="exp_crm_acc@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.EMPLOYEE,
            organization_id=self.org1_id,
        )
        u_acc_portal = User(
            username="exp_portal_acc",
            email="exp_portal_acc@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.EMPLOYEE,
            organization_id=self.org1_id,
        )
        db.session.add_all([u_acc, u_acc_portal])
        db.session.flush()

        e_crm_acc = Employee(
            user_id=u_acc.id,
            name="Kavita Accountant",
            position="Accountant",
            organization_id=self.org1_id,
        )
        e_portal_acc = Employee(
            user_id=u_acc_portal.id,
            name="Neha Accounts Role",
            position="Coordinator",
            organization_id=self.org1_id,
        )
        db.session.add_all([e_crm_acc, e_portal_acc])
        db.session.flush()

        acc_user = AccUser(
            email="exp_portal_acc@glass.test",
            full_name="Neha Accounts Role",
            crm_user_id=u_acc_portal.id,
            is_active=True,
        )
        db.session.add(acc_user)
        db.session.flush()
        acc_org = AccOrganization(
            name="GlassEntials Exp Org1 Accounts",
            slug="glassentials-exp-org1-acc",
            acc_code="ACCEXP01",
            crm_organization_id=self.org1_id,
            origin=AccOrganizationOrigin.CRM_LINKED,
            status=AccOrganizationStatus.ACTIVE,
            created_by_acc_user_id=acc_user.id,
        )
        db.session.add(acc_org)
        db.session.flush()
        acc_member = AccOrgMember(
            acc_organization_id=acc_org.id,
            acc_user_id=acc_user.id,
            role=AccOrgRole.ACCOUNTANT,
            status=AccMemberStatus.ACTIVE,
            active_slot_sentinel=1,
        )
        db.session.add(acc_member)
        db.session.commit()

        try:
            self.assertTrue(is_admin_or_accountant(db.session.get(User, self.u_admin_id), self.org1_id))
            self.assertTrue(is_admin_or_accountant(u_acc, self.org1_id))
            self.assertTrue(is_admin_or_accountant(u_acc_portal, self.org1_id))
            self.assertFalse(is_admin_or_accountant(db.session.get(User, self.u_emp1_id), self.org1_id))
        finally:
            db.session.delete(acc_member)
            db.session.delete(acc_user)
            db.session.delete(acc_org)
            db.session.delete(e_crm_acc)
            db.session.delete(e_portal_acc)
            db.session.delete(u_acc)
            db.session.delete(u_acc_portal)
            db.session.commit()


if __name__ == "__main__":
    unittest.main()
