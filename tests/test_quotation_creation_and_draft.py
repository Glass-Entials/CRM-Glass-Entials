import os
import sys
import unittest
from datetime import date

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
    Customer,
    Quotation,
    QuotationSettings,
    QuotationStatus,
)


class QuotationCreationAndDraftTestCase(unittest.TestCase):
    """Regression tests for Quotation Save Draft, Create Quotation, and number sequencing."""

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

        org1 = Organization(name="GlassEntials Quote Org1", unique_code="QO001")
        org2 = Organization(name="GlassEntials Quote Org2", unique_code="QO002")
        db.session.add_all([org1, org2])
        db.session.flush()
        cls.org1_id = org1.id
        cls.org2_id = org2.id

        u1 = User(
            username="q_admin1",
            email="q_admin1@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org1.id,
        )
        u2 = User(
            username="q_admin2",
            email="q_admin2@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org2.id,
        )
        db.session.add_all([u1, u2])
        db.session.flush()
        cls.u1_id = u1.id
        cls.u2_id = u2.id

        emp1 = Employee(user_id=u1.id, name="Quote Maker", organization_id=org1.id)
        emp2 = Employee(user_id=u2.id, name="Other Maker", organization_id=org2.id)
        db.session.add_all([emp1, emp2])
        db.session.flush()
        cls.emp1_id = emp1.id

        cust1 = Customer(
            name="Apex Glazing Client",
            email="apex@glazing.test",
            phone_number="9876543211",
            organization_id=org1.id,
            created_by=emp1.id,
        )
        db.session.add(cust1)
        db.session.commit()
        cls.cust1_id = cust1.id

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

    def test_01_sequential_save_draft_and_create_quotation_advance_counter(self):
        client = self._login(self.u1_id)

        # Open /quotations/new -> preview GL/YY/0001
        g1 = client.get("/quotations/new")
        self.assertEqual(g1.status_code, 200)
        html1 = g1.get_data(as_text=True)
        year = date.today().strftime("%y")
        num1 = f"GL/{year}/0001"
        self.assertIn(num1, html1)
        self.assertIn('name="auto_preview_number"', html1)

        # 1. Save Draft in create mode using the pre-filled preview number
        p1 = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Draft Quote One",
                "doc_type": "Quotation",
                "quotation_number": num1,
                "auto_preview_number": num1,
                "issue_date": date.today().isoformat(),
                "customer_id": str(self.cust1_id),
                "status": "Draft",
                "item_name[]": ["12mm Toughened Glass"],
                "description[]": ["Clear facade glass"],
                "quantity[]": ["10"],
                "rate[]": ["500"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=True,
        )
        self.assertEqual(p1.status_code, 200)
        q1 = Quotation.query.filter_by(quotation_number=num1).first()
        self.assertIsNotNone(q1)
        self.assertEqual(q1.status, QuotationStatus.DRAFT)

        # Counter MUST have advanced so next /quotations/new does NOT suggest GL/YY/0001 again!
        settings = QuotationSettings.query.filter_by(organization_id=self.org1_id).first()
        self.assertGreaterEqual(settings.number_counter, 2)

        g2 = client.get("/quotations/new")
        html2 = g2.get_data(as_text=True)
        num2 = f"GL/{year}/0002"
        self.assertIn(f'value="{num2}"', html2)

        # 2. Simulate stale-tab double submit or concurrent tab still submitting num1 as auto_preview_number:
        # Must auto-allocate num2 instead of failing with "already in use"!
        p2 = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Stale Tab Quote",
                "doc_type": "Quotation",
                "quotation_number": num1,
                "auto_preview_number": num1,
                "issue_date": date.today().isoformat(),
                "customer_id": str(self.cust1_id),
                "status": "Draft",
                "item_name[]": ["Laminated Glass"],
                "description[]": ["Balcony rail"],
                "quantity[]": ["5"],
                "rate[]": ["800"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=True,
        )
        self.assertEqual(p2.status_code, 200)
        q2 = Quotation.query.filter_by(quotation_number=num2, organization_id=self.org1_id).first()
        self.assertIsNotNone(q2)
        self.assertEqual(q2.quotation_title, "Stale Tab Quote")

    def test_02_custom_duplicate_number_shows_flash_on_form_not_leaked_to_dashboard(self):
        client = self._login(self.u1_id)
        year = date.today().strftime("%y")
        existing_num = f"GL/{year}/0001"

        # User explicitly types a custom number that is already used (different from auto_preview_number)
        p_dup = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Custom Conflict",
                "quotation_number": existing_num,
                "auto_preview_number": f"GL/{year}/0003",
                "issue_date": date.today().isoformat(),
                "status": "Draft",
            },
            follow_redirects=True,
        )
        self.assertEqual(p_dup.status_code, 200)
        html_form = p_dup.get_data(as_text=True)
        # Error banner renders directly on quotation_form.html!
        self.assertIn("already in use", html_form)
        self.assertIn('id="quotation-flash-stack"', html_form)

    def test_03_cross_org_number_collision_resolved_automatically(self):
        # Org2 also starts with counter=1 -> preview skips GL/YY/0001 & 0002 already taken in Org1
        client2 = self._login(self.u2_id)
        g_org2 = client2.get("/quotations/new")
        self.assertEqual(g_org2.status_code, 200)
        year = date.today().strftime("%y")
        num3 = f"GL/{year}/0003"
        self.assertIn(f'value="{num3}"', g_org2.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
