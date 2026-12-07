import os
import sys
import unittest
from datetime import datetime
from decimal import Decimal

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from werkzeug.security import generate_password_hash
import app as app_module
from model import (
    db,
    Organization,
    User,
    UserRole,
    Employee,
    Customer,
    OrderMaster,
    MasterOrderStatus,
    OrderItem,
    OrderDeliveryStatus,
    OrderFittingStatus,
    OrderCustomerPaymentStatus,
    OrderVendorPaymentStatus,
    OrderConsignment,
    OrderConsignmentStatus,
    OrderDocument,
    OrderDocumentType,
    OrderFeedbackCompliance,
    OrderClosureChecklist,
)


class WorkplaceClosureChecklistTestCase(unittest.TestCase):
    """Integration tests for Order Workplace 8-point Order Closure Checklist."""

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

        org1 = Organization(name="Closure Test Org1", unique_code="CL001")
        org2 = Organization(name="Foreign Closure Org2", unique_code="CL002")
        db.session.add_all([org1, org2])
        db.session.flush()
        cls.org1_id = org1.id
        cls.org2_id = org2.id

        u1 = User(
            username="cl_admin1",
            email="cl_admin1@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org1.id,
        )
        u2 = User(
            username="cl_admin2",
            email="cl_admin2@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org2.id,
        )
        db.session.add_all([u1, u2])
        db.session.flush()
        cls.u1_id = u1.id
        cls.u2_id = u2.id

        emp1 = Employee(user_id=u1.id, name="Priya Shah", organization_id=org1.id)
        emp2 = Employee(user_id=u2.id, name="Foreign Manager", organization_id=org2.id)
        db.session.add_all([emp1, emp2])
        db.session.flush()
        cls.emp1_id = emp1.id

        cust1 = Customer(
            name="Skyline Facades",
            email="skyline@glass.test",
            phone_number="9898989898",
            city="Ahmedabad",
            organization_id=org1.id,
            created_by=emp1.id,
        )
        db.session.add(cust1)
        db.session.flush()

        # Incomplete order in CONFIRMED state
        ord1 = OrderMaster(
            master_order_number="ORD-CL-2026-001",
            organization_id=org1.id,
            customer_id=cust1.id,
            status=MasterOrderStatus.CONFIRMED.value,
            delivery_status=OrderDeliveryStatus.SCHEDULED.value,
            fitting_status=OrderFittingStatus.NOT_REQUIRED.value,
            customer_payment_status=OrderCustomerPaymentStatus.UNPAID.value,
            vendor_payment_status=OrderVendorPaymentStatus.UNPAID.value,
            net_order_amount=Decimal("25000.00"),
            total_ordered_amount=Decimal("25000.00"),
            created_by_id=emp1.id,
            assigned_to_id=emp1.id,
        )
        # Delivered/Completed order ready for live CRM verification & closure
        ord2 = OrderMaster(
            master_order_number="ORD-CL-2026-002",
            organization_id=org1.id,
            customer_id=cust1.id,
            status=MasterOrderStatus.COMPLETED.value,
            delivery_status=OrderDeliveryStatus.DELIVERED.value,
            fitting_status=OrderFittingStatus.NOT_REQUIRED.value,
            customer_payment_status=OrderCustomerPaymentStatus.PAID.value,
            vendor_payment_status=OrderVendorPaymentStatus.PAID.value,
            net_order_amount=Decimal("40000.00"),
            total_ordered_amount=Decimal("40000.00"),
            total_customer_paid=Decimal("40000.00"),
            created_by_id=emp1.id,
            assigned_to_id=emp1.id,
        )
        # Foreign org order for tenant isolation check
        ord_foreign = OrderMaster(
            master_order_number="ORD-CL-2026-999",
            organization_id=org2.id,
            status=MasterOrderStatus.DELIVERED.value,
            net_order_amount=Decimal("10000.00"),
            total_ordered_amount=Decimal("10000.00"),
            created_by_id=emp2.id,
        )
        db.session.add_all([ord1, ord2, ord_foreign])
        db.session.flush()
        cls.ord1_id = ord1.id
        cls.ord2_id = ord2.id
        cls.ord_foreign_id = ord_foreign.id

        it1 = OrderItem(
            order_id=ord1.id,
            organization_id=org1.id,
            item_description="10mm Clear Tempered Glass",
            quantity=Decimal("100.000"),
            delivered_quantity=Decimal("0.000"),
            unit_price=Decimal("250.00"),
            total_price=Decimal("25000.00"),
        )
        it2 = OrderItem(
            order_id=ord2.id,
            organization_id=org1.id,
            item_description="12mm Toughened Partition Glass",
            quantity=Decimal("100.000"),
            delivered_quantity=Decimal("100.000"),
            unit_price=Decimal("400.00"),
            total_price=Decimal("40000.00"),
        )
        db.session.add_all([it1, it2])

        cons2 = OrderConsignment(
            consignment_number="CONS-CL-002",
            order_id=ord2.id,
            organization_id=org1.id,
            transporter_name="SafeGlass Express",
            status=OrderConsignmentStatus.DELIVERED.value,
            pod_signed=True,
        )
        doc2 = OrderDocument(
            order_id=ord2.id,
            organization_id=org1.id,
            document_type=OrderDocumentType.SITE_PHOTO.value,
            title="Signed Delivery & Unloading Proof",
            file_path="uploads/test_pod.pdf",
            uploaded_by_id=emp1.id,
        )
        fb2 = OrderFeedbackCompliance(
            organization_id=org1.id,
            order_id=ord2.id,
            entry_type="CUSTOMER_FEEDBACK",
            category="INSTALLATION",
            rating=5,
            severity="LOW",
            compliance_status="VERIFIED",
            subject="Clean site delivery",
            details="Verified and appreciated by site supervisor.",
            created_by_id=emp1.id,
        )
        db.session.add_all([cons2, doc2, fb2])
        db.session.commit()

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def _login(self, user_id):
        client = self.flask_app.test_client()
        with client.session_transaction() as sess:
            sess["_user_id"] = str(user_id)
            sess["_fresh"] = True
        return client

    def test_01_workplace_renders_closure_checklist_ui(self):
        client = self._login(self.u1_id)
        resp = client.get(f"/orders/workplace?order_id={self.ord1_id}")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        for token in (
            "Order Closure Checklist",
            'id="wpClosureReadinessPill"',
            'id="wpClosureBanner"',
            'id="secClosureChecklistBody"',
            'id="wpSaveChecklistBtn"',
            'id="wpCloseOrderBtn"',
            "Save Checklist",
            "Close Order",
            "Overall Order Closure Readiness",
            "Open Checklist &rarr;",
        ):
            self.assertIn(token, html)

    def test_02_save_partial_checklist_persists_and_incomplete_close_blocked(self):
        client = self._login(self.u1_id)
        save_resp = client.post(
            f"/orders/{self.ord1_id}/closure-checklist/save",
            json={
                "checks": {
                    "all_items_delivered": True,
                    "delivery_proof_recorded": True,
                    "unloading_complete": False,
                    "fitting_complete": False,
                    "payment_satisfied": False,
                    "complaints_resolved": False,
                    "feedback_recorded": False,
                    "tasks_docs_complete": False,
                },
                "closure_remarks": "Partial unloading verified on site",
            },
        )
        self.assertEqual(save_resp.status_code, 200)
        sdata = save_resp.get_json()
        self.assertTrue(sdata["success"])
        cl = sdata["payload"]["closure_checklist"]
        self.assertEqual(cl["checked_count"], 2)
        self.assertEqual(cl["readiness_state"], "NOT_READY")
        self.assertEqual(cl["closure_remarks"], "Partial unloading verified on site")

        # Persists on fresh GET preview
        prev = client.get(f"/orders/api/{self.ord1_id}/workplace-preview").get_json()
        self.assertEqual(prev["payload"]["closure_checklist"]["checked_count"], 2)

        # Attempting close while incomplete MUST fail with 400
        close_resp = client.post(
            f"/orders/{self.ord1_id}/closure-checklist/close",
            json={
                "checks": {
                    "all_items_delivered": True,
                    "delivery_proof_recorded": True,
                    "unloading_complete": False,
                    "fitting_complete": False,
                    "payment_satisfied": False,
                    "complaints_resolved": False,
                    "feedback_recorded": False,
                    "tasks_docs_complete": False,
                },
            },
        )
        self.assertEqual(close_resp.status_code, 400)
        cdata = close_resp.get_json()
        self.assertFalse(cdata["success"])
        self.assertIn("incomplete", cdata["error"].lower())

        # Cannot close even with 8 manual ticks if order isn't delivered/completed yet
        premature_close = client.post(
            f"/orders/{self.ord1_id}/closure-checklist/close",
            json={
                "checks": {k: True for k in (
                    "all_items_delivered", "delivery_proof_recorded", "unloading_complete",
                    "fitting_complete", "payment_satisfied", "complaints_resolved",
                    "feedback_recorded", "tasks_docs_complete",
                )},
            },
        )
        self.assertEqual(premature_close.status_code, 400)
        self.assertIn("confirmed", premature_close.get_json()["error"].lower())

    def test_03_live_crm_sync_and_completed_to_closed_transition(self):
        client = self._login(self.u1_id)

        # Preview ord2 should automatically evaluate all 8 CRM checks as True
        prev = client.get(f"/orders/api/{self.ord2_id}/workplace-preview").get_json()
        self.assertTrue(prev["success"])
        cl = prev["payload"]["closure_checklist"]
        self.assertEqual(cl["auto_met_count"], 8)
        self.assertEqual(cl["checked_count"], 8)
        self.assertEqual(cl["readiness_state"], "READY")

        # Close order via checklist from COMPLETED -> CLOSED
        close_resp = client.post(
            f"/orders/{self.ord2_id}/closure-checklist/close",
            json={
                "checks": {item["key"]: True for item in cl["items"]},
                "closure_remarks": "Handover & accounts signed off cleanly",
            },
        )
        self.assertEqual(close_resp.status_code, 200)
        cdata = close_resp.get_json()
        self.assertTrue(cdata["success"])
        self.assertEqual(cdata["status"], MasterOrderStatus.CLOSED.value)

        p2 = cdata["payload"]
        self.assertEqual(p2["order"]["status"], MasterOrderStatus.CLOSED.value)
        self.assertTrue(p2["closure_checklist"]["is_closed"])
        self.assertEqual(p2["closure_checklist"]["readiness_state"], "CLOSED")
        self.assertIsNotNone(p2["closure_checklist"]["closed_at"])

        # Timeline includes closure checklist event
        tl_types = [ev["event_type"] for ev in p2["timeline_events"]]
        self.assertIn("Order Closure Checklist", tl_types)

        # Checklist is locked once order is CLOSED
        resave = client.post(
            f"/orders/{self.ord2_id}/closure-checklist/save",
            json={"checks": {"all_items_delivered": False}},
        )
        self.assertEqual(resave.status_code, 400)

    def test_04_tenant_isolation_enforced(self):
        client = self._login(self.u1_id)
        for suffix in ("save", "sync", "close"):
            resp = client.post(
                f"/orders/{self.ord_foreign_id}/closure-checklist/{suffix}",
                json={},
            )
            self.assertEqual(resp.status_code, 404)


if __name__ == "__main__":
    unittest.main()
