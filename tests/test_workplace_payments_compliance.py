import os
import sys
import unittest
from datetime import datetime, date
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
    Customer,
    Vendor,
    VendorStatus,
    VendorCategory,
    Payment,
    PaymentStatus,
    PaymentMode,
    OrderMaster,
    MasterOrderStatus,
    OrderItem,
    OrderVendorProcurement,
    OrderItemVendorAllocation,
    OrderProcurementItem,
    OrderProcurementStatus,
    OrderConsignment,
    ConsignmentItem,
    OrderConsignmentStatus,
    OrderFittingVisit,
    OrderFittingVisitStatus,
    OrderFittingStatus,
    OrderDocument,
    OrderDocumentType,
)


class WorkplacePaymentsAndComplianceTestCase(unittest.TestCase):
    """End-to-end integration tests for Order Workplace Payments and Feedback & Compliance modules."""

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

        org1 = Organization(name="GlassEntials PayComp Org1", unique_code="PC001")
        org2 = Organization(name="Foreign PayComp Org2", unique_code="PC002")
        db.session.add_all([org1, org2])
        db.session.flush()
        cls.org1_id = org1.id
        cls.org2_id = org2.id

        u1 = User(
            username="pc_admin1",
            email="pc_admin1@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org1.id,
        )
        u2 = User(
            username="pc_admin2",
            email="pc_admin2@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org2.id,
        )
        db.session.add_all([u1, u2])
        db.session.flush()
        cls.u1_id = u1.id
        cls.u2_id = u2.id

        emp1 = Employee(user_id=u1.id, name="Rohan Mehta", organization_id=org1.id)
        emp2 = Employee(user_id=u2.id, name="Foreign Emp", organization_id=org2.id)
        db.session.add_all([emp1, emp2])
        db.session.flush()
        cls.emp1_id = emp1.id

        cust1 = Customer(
            name="Aarav Builders",
            email="aarav@builders.test",
            phone_number="9876543210",
            city="Mumbai",
            organization_id=org1.id,
            created_by=emp1.id,
        )
        cust2 = Customer(
            name="Foreign Client",
            email="foreign@client.test",
            phone_number="9111122222",
            city="Delhi",
            organization_id=org2.id,
            created_by=emp2.id,
        )
        db.session.add_all([cust1, cust2])
        db.session.flush()
        cls.cust1_id = cust1.id

        vcat = VendorCategory(name="Tempered Glass", organization_id=org1.id)
        vcat2 = VendorCategory(name="Tempered Glass", organization_id=org2.id)
        db.session.add_all([vcat, vcat2])
        db.session.flush()

        v1 = Vendor(
            code="VEN-PC01",
            company_name="Crystal Float Mills",
            category_id=vcat.id,
            contact_person="Vikram",
            phone="9988776655",
            city="Pune",
            status=VendorStatus.ACTIVE,
            organization_id=org1.id,
        )
        v2 = Vendor(
            code="VEN-PC02",
            company_name="Foreign Glass Co",
            category_id=vcat2.id,
            contact_person="Other",
            phone="9000011111",
            city="Noida",
            status=VendorStatus.ACTIVE,
            organization_id=org2.id,
        )
        db.session.add_all([v1, v2])
        db.session.flush()
        cls.v1_id = v1.id
        cls.v2_id = v2.id

        ord1 = OrderMaster(
            master_order_number="GLS-PC-001",
            organization_id=org1.id,
            customer_id=cust1.id,
            status=MasterOrderStatus.IN_PROCUREMENT.value,
            fitting_status=OrderFittingStatus.SCHEDULED.value,
            net_order_amount=Decimal("50000.00"),
            total_ordered_amount=Decimal("50000.00"),
            total_procurement_cost=Decimal("30000.00"),
            customer_po_number="CPO-2026-09",
            notes="[Skyline Facade] Glass facade supply & fit",
            created_by_id=emp1.id,
            assigned_to_id=emp1.id,
        )
        ord2 = OrderMaster(
            master_order_number="GLS-PC-002",
            organization_id=org2.id,
            customer_id=cust2.id,
            status=MasterOrderStatus.CONFIRMED.value,
            net_order_amount=Decimal("20000.00"),
            notes="[Foreign Order] Cross tenant",
            created_by_id=emp2.id,
        )
        db.session.add_all([ord1, ord2])
        db.session.flush()
        cls.ord1_id = ord1.id
        cls.ord2_id = ord2.id

        o_item = OrderItem(
            order_id=ord1.id,
            organization_id=org1.id,
            item_description="12mm Toughened Clear Glass",
            quantity=Decimal("100.000"),
            unit_price=Decimal("500.00"),
            total_price=Decimal("50000.00"),
        )
        db.session.add(o_item)
        db.session.flush()

        po1 = OrderVendorProcurement(
            po_number="PO-PC-001",
            order_id=ord1.id,
            vendor_id=v1.id,
            organization_id=org1.id,
            status=OrderProcurementStatus.PO_ISSUED.value,
            total_procurement_amount=Decimal("30000.00"),
            net_procurement_amount=Decimal("30000.00"),
            created_by_id=emp1.id,
        )
        db.session.add(po1)
        db.session.flush()
        cls.po1_id = po1.id

        alloc1 = OrderItemVendorAllocation(
            order_id=ord1.id,
            order_item_id=o_item.id,
            vendor_id=v1.id,
            organization_id=org1.id,
            procurement_id=po1.id,
            allocated_quantity=Decimal("100.000"),
            expected_rate=Decimal("300.00"),
            estimated_cost=Decimal("30000.00"),
            created_by_id=emp1.id,
        )
        db.session.add(alloc1)
        db.session.flush()

        po_item = OrderProcurementItem(
            procurement_id=po1.id,
            allocation_id=alloc1.id,
            vendor_id=v1.id,
            order_id=ord1.id,
            organization_id=org1.id,
            quantity=Decimal("100.000"),
            unit_rate=Decimal("300.00"),
            total_rate=Decimal("30000.00"),
            line_total=Decimal("30000.00"),
            accepted_quantity=Decimal("100.000"),
        )
        db.session.add(po_item)
        db.session.flush()
        cls.po_item_id = po_item.id

        cons = OrderConsignment(
            consignment_number="CON-PC-001",
            order_id=ord1.id,
            procurement_id=po1.id,
            organization_id=org1.id,
            transporter_name="BlueDart Cargo",
            status=OrderConsignmentStatus.DELIVERED.value,
            pod_signed=True,
        )
        db.session.add(cons)
        db.session.flush()

        c_item = ConsignmentItem(
            consignment_id=cons.id,
            procurement_item_id=po_item.id,
            order_id=ord1.id,
            organization_id=org1.id,
            shipped_quantity=Decimal("100.000"),
            accepted_quantity=Decimal("100.000"),
            qc_status="PASSED",
        )
        db.session.add(c_item)

        fit = OrderFittingVisit(
            visit_number="FIT-PC-001",
            order_id=ord1.id,
            organization_id=org1.id,
            technician_id=emp1.id,
            scheduled_date=datetime.utcnow(),
            status=OrderFittingVisitStatus.COMPLETED.value,
            client_signoff=False,
        )
        db.session.add(fit)

        doc = OrderDocument(
            order_id=ord1.id,
            organization_id=org1.id,
            document_type=OrderDocumentType.DELIVERY_CHALLAN.value,
            title="Signed POD Challan #1",
            file_path="/tmp/pod_1.pdf",
            file_size=2048,
            mime_type="application/pdf",
            uploaded_by_id=emp1.id,
        )
        db.session.add(doc)

        pay_existing = Payment(
            payment_number="PAY-90001",
            customer_name="Aarav Builders",
            mobile="9876543210",
            amount=Decimal("20000.00"),
            due_date=date.today(),
            status=PaymentStatus.RECEIVED,
            payment_mode=PaymentMode.UPI,
            transaction_reference="UPI-990011",
            organization_id=org1.id,
            assigned_to=emp1.id,
            created_by=u1.id,
        )
        db.session.add(pay_existing)
        db.session.commit()
        cls.pay_existing_id = pay_existing.id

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

    def test_01_workplace_renders_enhanced_payments_and_compliance_sections(self):
        client = self._login(self.u1_id)
        resp = client.get(f"/orders/workplace?order_id={self.ord1_id}")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn("Feedback &amp; Compliance", html)
        for marker in (
            'id="owBtnPayOrderwise"',
            'id="owBtnPayCustomerwise"',
            'id="owBtnPayVendorwise"',
            'id="owPanePayOrderwise"',
            'id="owPanePayCustomerwise"',
            'id="owPanePayVendorwise"',
            'id="owBtnFbOrderwise"',
            'id="owBtnFbIssues"',
            'id="owBtnFbAudit"',
            'id="owPaneFbOrderwise"',
            'id="owPaneFbIssues"',
            'id="owPaneFbAudit"',
            'id="wpPayQuickDrawer"',
            'id="wpFbLogDrawer"',
            'id="secComplianceGates"',
        ):
            self.assertIn(marker, html)

        self.assertIn("GLS-PC-001", html)
        self.assertNotIn("GLS-PC-002", html)
        self.assertNotIn("Foreign Client", html)
        self.assertNotIn("Foreign Glass Co", html)

    def test_02_workplace_payments_quick_receive_allocate_bill_payout_and_breakdowns(self):
        client = self._login(self.u1_id)

        r_alloc = client.post(
            f"/orders/{self.ord1_id}/payments/allocate",
            json={
                "payment_id": self.pay_existing_id,
                "allocated_amount": 15000,
                "allocation_type": "DIRECT_PAYMENT",
                "notes": "Initial booking advance",
            },
        )
        self.assertEqual(r_alloc.status_code, 200)
        d_alloc = r_alloc.get_json()
        self.assertTrue(d_alloc["success"])
        self.assertEqual(d_alloc["payload"]["financials"]["total_customer_paid"], 15000.0)
        self.assertEqual(len(d_alloc["payload"]["available_customer_payments"]), 1)
        self.assertEqual(d_alloc["payload"]["available_customer_payments"][0]["remaining_amount"], 5000.0)

        r_quick = client.post(
            f"/orders/{self.ord1_id}/payments/quick-receive",
            json={
                "amount": 10000,
                "payment_mode": "NEFT/RTGS",
                "allocation_type": "INVOICE_SETTLEMENT",
                "transaction_reference": "UTR-554433",
                "notes": "Dispatch stage payment",
            },
        )
        self.assertEqual(r_quick.status_code, 200)
        d_quick = r_quick.get_json()
        self.assertTrue(d_quick["success"])
        self.assertEqual(d_quick["payload"]["financials"]["total_customer_paid"], 25000.0)

        r_bill = client.post(
            f"/orders/{self.ord1_id}/vendor-bills",
            json={
                "procurement_id": self.po1_id,
                "bill_number": "CFM-BILL-001",
                "bill_date": "2026-12-05",
                "items": [{
                    "procurement_item_id": self.po_item_id,
                    "billed_quantity": 50,
                    "unit_rate": 300,
                    "tax_amount": 2700,
                }],
            },
        )
        self.assertEqual(r_bill.status_code, 200)
        bill_id = r_bill.get_json()["bill_id"]

        r_vpay = client.post(
            f"/orders/{self.ord1_id}/vendor-payments",
            json={
                "bill_id": bill_id,
                "amount": 10000,
                "payment_mode": "NEFT/RTGS",
                "transaction_reference": "VPAY-UTR-881",
            },
        )
        self.assertEqual(r_vpay.status_code, 200)
        d_vpay = r_vpay.get_json()
        self.assertTrue(d_vpay["success"])
        self.assertEqual(d_vpay["payload"]["financials"]["total_vendor_billed"], 17700.0)
        self.assertEqual(d_vpay["payload"]["financials"]["total_vendor_paid"], 10000.0)
        self.assertEqual(len(d_vpay["payload"]["vendor_payments"]), 1)

        r_po = client.get(f"/orders/api/workplace/payment-order/{self.ord1_id}")
        self.assertEqual(r_po.status_code, 200)
        po_pay = r_po.get_json()["payload"]
        self.assertEqual(len(po_pay["allocations"]), 2)
        self.assertEqual(len(po_pay["vendor_bills"]), 1)
        self.assertEqual(len(po_pay["vendor_payments"]), 1)

        r_pc = client.get(f"/orders/api/workplace/payment-client?key=cust_{self.cust1_id}")
        self.assertEqual(r_pc.status_code, 200)
        pc_pay = r_pc.get_json()["payload"]
        self.assertEqual(pc_pay["client"]["total_paid"], 25000.0)
        self.assertEqual(pc_pay["client"]["total_due"], 25000.0)

        r_pv = client.get(f"/orders/api/workplace/payment-vendor/{self.v1_id}")
        self.assertEqual(r_pv.status_code, 200)
        pv_pay = r_pv.get_json()["payload"]
        self.assertEqual(pv_pay["vendor"]["total_billed"], 17700.0)
        self.assertEqual(pv_pay["vendor"]["total_paid"], 10000.0)
        self.assertEqual(pv_pay["vendor"]["total_due"], 7700.0)

        self.assertEqual(client.get(f"/orders/api/workplace/payment-order/{self.ord2_id}").status_code, 404)
        self.assertEqual(client.get(f"/orders/api/workplace/payment-vendor/{self.v2_id}").status_code, 404)
        self.assertEqual(
            client.post(f"/orders/{self.ord2_id}/payments/quick-receive", json={"amount": 100}).status_code,
            404,
        )

    def test_03_workplace_feedback_compliance_gates_crud_resolution_and_isolation(self):
        client = self._login(self.u1_id)

        r_comp = client.post(
            f"/orders/{self.ord1_id}/feedback-compliance",
            json={
                "entry_type": "COMPLAINT",
                "category": "INSTALLATION",
                "severity": "HIGH",
                "subject": "Minor sealant gap on north bay window",
                "details": "Site supervisor requested silicone touch-up before handover sign-off.",
                "reported_by_name": "Aarav Site Engg",
            },
        )
        self.assertEqual(r_comp.status_code, 200)
        comp_data = r_comp.get_json()
        self.assertTrue(comp_data["success"])
        entry_id = comp_data["entry"]["id"]
        self.assertEqual(comp_data["entry"]["compliance_status"], "OPEN")

        r_fb = client.post(
            f"/orders/{self.ord1_id}/feedback-compliance",
            json={
                "entry_type": "CUSTOMER_FEEDBACK",
                "category": "QUALITY",
                "rating": 5,
                "subject": "Excellent clarity and polish on 12mm toughened glass",
                "details": "All panes arrived on schedule without edge chips.",
            },
        )
        self.assertEqual(r_fb.status_code, 200)
        self.assertEqual(r_fb.get_json()["entry"]["rating"], 5)

        r_bad = client.post(
            f"/orders/{self.ord1_id}/feedback-compliance",
            json={
                "entry_type": "CUSTOMER_FEEDBACK",
                "rating": 8,
                "subject": "Invalid",
                "details": "Out of range rating",
            },
        )
        self.assertEqual(r_bad.status_code, 400)

        r_get = client.get(f"/orders/api/workplace/compliance-order/{self.ord1_id}")
        self.assertEqual(r_get.status_code, 200)
        comp_payload = r_get.get_json()["payload"]
        self.assertEqual(len(comp_payload["compliance"]["gates"]), 6)
        self.assertEqual(comp_payload["compliance"]["open_issues_count"], 1)
        self.assertEqual(comp_payload["compliance"]["avg_rating"], 5.0)
        self.assertEqual(len(comp_payload["documents"]), 1)

        r_res = client.post(
            f"/orders/api/workplace/feedback/{entry_id}/status",
            json={
                "compliance_status": "RESOLVED",
                "resolution_notes": "Technician applied weatherproof silicone and re-checked.",
            },
        )
        self.assertEqual(r_res.status_code, 200)
        res_data = r_res.get_json()
        self.assertEqual(res_data["entry"]["compliance_status"], "RESOLVED")
        self.assertEqual(res_data["payload"]["compliance_summary"]["open_issues_count"], 0)

        self.assertEqual(client.get(f"/orders/api/workplace/compliance-order/{self.ord2_id}").status_code, 404)
        self.assertEqual(
            client.post(
                f"/orders/{self.ord2_id}/feedback-compliance",
                json={"entry_type": "COMPLAINT", "subject": "X", "details": "Y"},
            ).status_code,
            404,
        )
        client2 = self._login(self.u2_id)
        self.assertEqual(
            client2.post(
                f"/orders/api/workplace/feedback/{entry_id}/status",
                json={"compliance_status": "WAIVED"},
            ).status_code,
            404,
        )

    def test_04_workplace_timeline_multi_stream_and_orderwise_api(self):
        client = self._login(self.u1_id)

        resp_wp = client.get(f"/orders/workplace?order_id={self.ord1_id}")
        self.assertEqual(resp_wp.status_code, 200)
        html = resp_wp.get_data(as_text=True)

        for marker in (
            'id="overall-timeline"',
            'id="owBtnTlStream"',
            'id="owBtnTlOrderwise"',
            'id="owPaneTlStream"',
            'id="owPaneTlOrderwise"',
            'id="owTlStreamFeedWrap"',
            'id="owTimelineOrderBox"',
            'id="secTimelineKpis"',
            'id="secTlStreamPills"',
            'id="secTimelineBody"',
        ):
            self.assertIn(marker, html)

        # Preview API includes timeline_events & timeline_summary
        prev_r = client.get(f"/orders/api/{self.ord1_id}/workplace-preview")
        self.assertEqual(prev_r.status_code, 200)
        prev_p = prev_r.get_json()["payload"]
        streams = {ev["stream"] for ev in prev_p["timeline_events"]}
        self.assertIn("LIFECYCLE", streams)
        self.assertIn("PROCUREMENT", streams)
        self.assertIn("LOGISTICS", streams)
        self.assertIn("FITTING", streams)
        self.assertIn("COMPLIANCE", streams)
        self.assertGreaterEqual(prev_p["timeline_summary"]["total_events"], 5)

        # Orderwise Timeline Breakdown API + tenant isolation
        tl_r = client.get(f"/orders/api/workplace/timeline-order/{self.ord1_id}")
        self.assertEqual(tl_r.status_code, 200)
        tl_p = tl_r.get_json()["payload"]
        self.assertEqual(tl_p["order"]["master_order_number"], "GLS-PC-001")
        self.assertEqual(tl_p["summary"]["total_events"], len(tl_p["events"]))
        self.assertEqual(client.get(f"/orders/api/workplace/timeline-order/{self.ord2_id}").status_code, 404)


if __name__ == "__main__":
    unittest.main()
