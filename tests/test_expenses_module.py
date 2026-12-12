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

    def test_04_private_receipt_storage_authorization_and_profile_pic_route(self):
        tmp_dir = tempfile.mkdtemp(prefix="exp_priv_")
        prev_up = self.flask_app.config.get("UPLOAD_FOLDER")
        prev_priv = self.flask_app.config.get("PRIVATE_UPLOAD_FOLDER")
        self.flask_app.config["UPLOAD_FOLDER"] = tmp_dir
        self.flask_app.config["PRIVATE_UPLOAD_FOLDER"] = tmp_dir
        try:
            # 1. Saving receipt stores cleanly under PRIVATE_UPLOAD_FOLDER/receipts (outside static/)
            from routes.expenses import save_uploaded_files
            from werkzeug.datastructures import FileStorage

            png_hdr = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
            fs = FileStorage(stream=io.BytesIO(png_hdr + b"receipt-body"), filename="cab_bill.png", content_type="image/png")
            saved_name = save_uploaded_files([fs])
            self.assertTrue(saved_name and saved_name.endswith(".png"))
            priv_file = os.path.join(tmp_dir, "receipts", saved_name)
            self.assertTrue(os.path.isfile(priv_file))

            exp_no_proj = Expense(
                title="Cab Proof Standalone",
                amount=850.0,
                date=datetime(2026, 11, 20, 11, 0),
                category=ExpenseCategory.TRAVEL,
                status=ExpenseStatus.PENDING,
                organization_id=self.org1_id,
                employee_id=self.e_emp1_id,
                receipt_path=saved_name,
            )
            db.session.add(exp_no_proj)
            db.session.commit()

            # Reconciled templates render /expenses/receipt/<id>/<file> rather than static/uploads/receipts/
            owner_client = self._login(self.u_emp1_id)
            view_html = owner_client.get(f"/expenses/view/{exp_no_proj.id}").get_data(as_text=True)
            self.assertIn(f"/expenses/receipt/{exp_no_proj.id}/{saved_name}", view_html)
            self.assertNotIn("static/uploads/receipts", view_html)

            list_html = owner_client.get("/expenses/").get_data(as_text=True)
            self.assertIn(f"/expenses/receipt/{exp_no_proj.id}/{saved_name}", list_html)
            self.assertNotIn("static/uploads/receipts", list_html)

            edit_html = owner_client.get(f"/expenses/edit/{exp_no_proj.id}").get_data(as_text=True)
            self.assertIn(f"/expenses/receipt/{exp_no_proj.id}/{saved_name}", edit_html)
            self.assertNotIn("static/uploads/receipts", edit_html)

            # Owner & Admin can read privately served receipt
            r_own = owner_client.get(f"/expenses/receipt/{exp_no_proj.id}/{saved_name}")
            self.assertEqual(r_own.status_code, 200)
            r_own.close()
            admin_client = self._login(self.u_admin_id)
            adm_r = admin_client.get(f"/expenses/receipt/{exp_no_proj.id}/{saved_name}")
            self.assertEqual(adm_r.status_code, 200)
            self.assertIn("no-store", adm_r.headers.get("Cache-Control", ""))
            adm_r.close()

            # Other Org 1 employee -> 403 Forbidden; Manager in Org 1 -> 200 OK
            emp2_client = self._login(self.u_emp2_id)
            self.assertEqual(emp2_client.get(f"/expenses/receipt/{exp_no_proj.id}/{saved_name}").status_code, 403)
            u_emp2 = db.session.get(User, self.u_emp2_id)
            u_emp2.role = UserRole.MANAGER
            db.session.commit()
            try:
                mgr_client = self._login(self.u_emp2_id)
                mgr_r = mgr_client.get(f"/expenses/receipt/{exp_no_proj.id}/{saved_name}")
                self.assertEqual(mgr_r.status_code, 200)
                mgr_r.close()
            finally:
                u_emp2.role = UserRole.EMPLOYEE
                db.session.commit()

            # Foreign org admin -> 404; Unlisted / traversal / separator / null-byte paths -> 404
            foreign_client = self._login(self.u_foreign_id)
            self.assertEqual(foreign_client.get(f"/expenses/receipt/{exp_no_proj.id}/{saved_name}").status_code, 404)
            admin_client = self._login(self.u_admin_id)
            for bad_path in (
                "unlisted.png",
                f"../{saved_name}",
                f"sub/{saved_name}",
                f"..\\{saved_name}",
                f"{saved_name}%00.png",
            ):
                self.assertEqual(
                    admin_client.get(f"/expenses/receipt/{exp_no_proj.id}/{bad_path}").status_code,
                    404,
                    f"Expected 404 for {bad_path!r}",
                )

            g.pop("_login_user", None)
            unauth = self.flask_app.test_client().get(f"/expenses/receipt/{exp_no_proj.id}/{saved_name}")
            self.assertIn(unauth.status_code, (302, 401))

            # 2. Private employee profile pic route (/media/profile/<employee_id>)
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


if __name__ == "__main__":
    unittest.main()
