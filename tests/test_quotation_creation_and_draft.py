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

    def test_01_crm_legacy_quotation_routes_locked_after_migration(self):
        client = self._login(self.u1_id)

        # GET renders Accounts migration notice cleanly
        g1 = client.get("/quotations/new")
        self.assertEqual(g1.status_code, 200)
        self.assertIn("GlassEntials Accounts", g1.get_data(as_text=True))

        # POST /quotations/new and /quotations/api/* return 403 & perform no DB writes
        p1 = client.post(
            "/quotations/new",
            data={"quotation_title": "Blocked Legacy Quote", "customer_id": str(self.cust1_id)},
        )
        self.assertEqual(p1.status_code, 403)
        self.assertTrue(p1.get_json().get("migrated"))
        self.assertIsNone(Quotation.query.filter_by(quotation_title="Blocked Legacy Quote").first())

        api_resp = client.get("/quotations/api/next-number")
        self.assertEqual(api_resp.status_code, 403)

    def test_02_shared_service_sequential_draft_and_collision_resolution(self):
        from werkzeug.datastructures import MultiDict
        from services.finance import get_or_create_finance_settings
        from services.finance.quotations_service import (
            advance_counter_if_matching,
            generate_quotation_number,
            next_available_quotation_seq,
            save_quotation_from_form,
        )

        year = date.today().strftime("%y")
        s1 = get_or_create_finance_settings(self.org1_id)
        _, _, _, num1 = next_available_quotation_seq(self.org1_id, s1)
        self.assertEqual(num1, f"GL/{year}/0001")

        # 1. Save Draft using auto preview number
        q1 = Quotation(
            quotation_number=num1,
            organization_id=self.org1_id,
            created_by=self.emp1_id,
        )
        db.session.add(q1)
        db.session.flush()
        advance_counter_if_matching(self.org1_id, num1)
        form1 = MultiDict(
            [
                ("quotation_title", "Draft Quote One"),
                ("doc_type", "Quotation"),
                ("quotation_number", num1),
                ("issue_date", date.today().isoformat()),
                ("customer_id", str(self.cust1_id)),
                ("status", "Draft"),
                ("item_name[]", "12mm Toughened Glass"),
                ("description[]", "Clear facade glass"),
                ("quantity[]", "10"),
                ("rate[]", "500"),
                ("gst_rate[]", "18"),
            ]
        )
        save_quotation_from_form(
            q1, form1, MultiDict(), self.org1_id, self.emp1_id, allow_number_change=False
        )
        db.session.commit()
        self.assertEqual(q1.status, QuotationStatus.DRAFT)

        settings = QuotationSettings.query.filter_by(organization_id=self.org1_id).first()
        self.assertGreaterEqual(settings.number_counter, 2)

        _, _, _, num2 = next_available_quotation_seq(self.org1_id, settings)
        self.assertEqual(num2, f"GL/{year}/0002")

        # 2. Stale preview resolved by generate_quotation_number()
        allocated = generate_quotation_number(self.org1_id)
        self.assertEqual(allocated, num2)
        q2 = Quotation(
            quotation_number=allocated,
            organization_id=self.org1_id,
            created_by=self.emp1_id,
        )
        db.session.add(q2)
        db.session.flush()
        form2 = MultiDict(
            [
                ("quotation_title", "Stale Tab Quote"),
                ("doc_type", "Quotation"),
                ("quotation_number", allocated),
                ("issue_date", date.today().isoformat()),
                ("customer_id", str(self.cust1_id)),
                ("status", "Draft"),
                ("item_name[]", "Laminated Glass"),
                ("description[]", "Balcony rail"),
                ("quantity[]", "5"),
                ("rate[]", "800"),
                ("gst_rate[]", "18"),
            ]
        )
        save_quotation_from_form(
            q2, form2, MultiDict(), self.org1_id, self.emp1_id, allow_number_change=False
        )
        db.session.commit()

        # 3. Cross-org global collision skipped automatically for Org2
        s2 = get_or_create_finance_settings(self.org2_id)
        _, _, _, num3 = next_available_quotation_seq(self.org2_id, s2)
        self.assertEqual(num3, f"GL/{year}/0003")


if __name__ == "__main__":
    unittest.main()
