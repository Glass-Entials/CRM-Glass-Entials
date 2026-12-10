import os
import sys
import unittest
from datetime import datetime, timedelta
from decimal import Decimal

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
    Lead,
    LeadStatus,
    LeadSource,
    LeadFollowUp,
    FollowUpMethod,
    Quotation,
    QuotationStatus,
    Customer,
    OrderMaster,
    MasterOrderStatus,
)


class LeadLifecycleCanvasTestCase(unittest.TestCase):
    """Integration tests for the Lead Lifecycle & Pipeline Canvas."""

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

        org1 = Organization(name="GlassEntials Canvas Org1", unique_code="LC001")
        org2 = Organization(name="Foreign Canvas Org2", unique_code="LC002")
        db.session.add_all([org1, org2])
        db.session.flush()
        cls.org1_id = org1.id

        u1 = User(
            username="lc_admin1",
            email="lc_admin1@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org1.id,
        )
        u2 = User(
            username="lc_admin2",
            email="lc_admin2@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org2.id,
        )
        db.session.add_all([u1, u2])
        db.session.flush()
        cls.u1_id = u1.id

        emp1 = Employee(user_id=u1.id, name="Pravin Sharma", organization_id=org1.id)
        emp2 = Employee(user_id=u2.id, name="Foreign Rep", organization_id=org2.id)
        db.session.add_all([emp1, emp2])
        db.session.flush()

        # Lead 1: New intake
        l_new = Lead(
            name="Oberoi Sky City Tower B",
            email="oberoi@lc.test",
            phone_number="9876543210",
            company="Borivali East Penthouse",
            city="Mumbai",
            source=LeadSource.WEBSITE,
            status=LeadStatus.NEW,
            organization_id=org1.id,
            assigned_to=emp1.id,
            created_by=emp1.id,
        )
        # Lead 2: Quotation sent + Overdue follow-up
        l_quote = Lead(
            name="Prestige Tech Park Cafe",
            email="prestige@lc.test",
            phone_number="9876543211",
            company="Whitefield Tech Hub",
            city="Bengaluru",
            source=LeadSource.REFERRAL,
            status=LeadStatus.PROSPECT,
            organization_id=org1.id,
            assigned_to=emp1.id,
            created_by=emp1.id,
        )
        # Lead 3: Converted Order
        l_ord = Lead(
            name="DLF CyberCity Boardroom",
            email="dlf@lc.test",
            phone_number="9876543212",
            company="CyberCity Tower 4",
            city="Gurugram",
            source=LeadSource.GOOGLE,
            status=LeadStatus.ACTIVE,
            organization_id=org1.id,
            assigned_to=emp1.id,
            created_by=emp1.id,
        )
        # Foreign org lead
        l_foreign = Lead(
            name="Foreign Secret Lead",
            email="foreign@lc.test",
            phone_number="9876543299",
            city="Delhi",
            organization_id=org2.id,
            assigned_to=emp2.id,
            created_by=emp2.id,
        )
        db.session.add_all([l_new, l_quote, l_ord, l_foreign])
        db.session.flush()
        cls.l_new_id = l_new.id
        cls.l_quote_id = l_quote.id

        # Quotation on l_quote
        q2 = Quotation(
            quotation_number="QTN-LC-2026-001",
            lead_id=l_quote.id,
            organization_id=org1.id,
            application="Fluted / Reeded Glass Partition",
            total_amount=218000.0,
            status=QuotationStatus.SENT,
            created_by=emp1.id,
        )
        db.session.add(q2)

        # Overdue follow-up on l_quote
        fu_overdue = LeadFollowUp(
            lead_id=l_quote.id,
            method=FollowUpMethod.CALL,
            notes="Call for quotation review",
            follow_up_date=datetime.utcnow() - timedelta(days=2),
            is_done=False,
            created_by=emp1.id,
            organization_id=org1.id,
        )
        db.session.add(fu_overdue)
        db.session.flush()
        cls.fu_overdue_id = fu_overdue.id

        # Customer + Order on l_ord
        cust3 = Customer(
            lead_id=l_ord.id,
            name=l_ord.name,
            email=l_ord.email,
            phone_number=l_ord.phone_number,
            city="Gurugram",
            organization_id=org1.id,
            created_by=emp1.id,
        )
        db.session.add(cust3)
        db.session.flush()

        ord3 = OrderMaster(
            master_order_number="GLS-ORD-2026-00042",
            organization_id=org1.id,
            customer_id=cust3.id,
            lead_id=l_ord.id,
            status=MasterOrderStatus.IN_DELIVERY.value,
            net_order_amount=Decimal("525000.00"),
            total_ordered_amount=Decimal("525000.00"),
            total_customer_paid=Decimal("200000.00"),
            created_by_id=emp1.id,
            assigned_to_id=emp1.id,
        )
        db.session.add(ord3)
        db.session.commit()
        cls.ord3_id = ord3.id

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

    def test_01_lead_canvas_renders_live_stages_kpis_cards_and_isolation(self):
        client = self._login(self.u1_id)
        for route_path in ("/leads", "/leads/canvas", "/leads/workplace"):
            resp = client.get(route_path)
            self.assertEqual(resp.status_code, 200)
            html = resp.get_data(as_text=True)

            for token in (
                "Lead Lifecycle &amp; Pipeline Canvas",
                "Active Pipeline",
                "Quotations Linked",
                "Follow-up Escalations",
                "Converted to Orders",
                "Oberoi Sky City Tower B",
                "Prestige Tech Park Cafe",
                "Fluted / Reeded Glass Partition",
                "QTN-LC-2026-001",
                "DLF CyberCity Boardroom",
                "GLS-ORD-2026-00042",
                "OVERDUE",
                "id=\"logFollowupModal\"",
            ):
                self.assertIn(token, html)

            # Tenant isolation
            self.assertNotIn("Foreign Secret Lead", html)
            self.assertNotIn("Foreign Rep", html)

    def test_02_followup_log_and_done_redirects_cleanly_to_canvas(self):
        client = self._login(self.u1_id)
        fu_dt = (datetime.utcnow() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        add_resp = client.post(
            f"/lead/{self.l_new_id}/follow-up/add",
            data={
                "method": "WhatsApp",
                "notes": "Send glass brochure & schedule visit",
                "follow_up_date": fu_dt,
                "next": "/leads",
            },
            follow_redirects=False,
        )
        self.assertEqual(add_resp.status_code, 302)
        self.assertTrue(add_resp.location.endswith("/leads"))

        done_resp = client.post(
            f"/lead/follow-up/{self.fu_overdue_id}/done",
            data={"next": "/leads?tab=followups"},
            follow_redirects=False,
        )
        self.assertEqual(done_resp.status_code, 302)
        self.assertIn("/leads?tab=followups", done_resp.location)

    def test_03_quick_status_api_updates_lead_status(self):
        client = self._login(self.u1_id)
        res = client.post(
            f"/leads/api/{self.l_new_id}/quick-status",
            json={"status": "Prospect"},
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["status"], "Prospect")


if __name__ == "__main__":
    unittest.main()
