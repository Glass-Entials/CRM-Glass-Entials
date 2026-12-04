import os
import sys
import unittest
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
    Product,
    Vendor,
    VendorStatus,
    VendorCategory,
    OrderMaster,
    MasterOrderStatus,
    OrderItem,
    OrderItemVendorAllocation,
    OrderVendorProcurement,
    OrderProcurementStatus,
)


class VendorWorkspaceIntegrationTestCase(unittest.TestCase):
    """Tests Orderwise & Vendorwise toggle tables and detail breakdown APIs under /vendors."""

    @classmethod
    def setUpClass(cls):
        cls.flask_app = app_module.app
        cls.flask_app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            WTF_CSRF_ENABLED=False,
        )
        cls.ctx = cls.flask_app.app_context()
        cls.ctx.push()
        db.create_all()

        org1 = Organization(name="GlassEntials Org1", unique_code="VND001")
        org2 = Organization(name="Other Org2", unique_code="VND002")
        db.session.add_all([org1, org2])
        db.session.flush()
        cls.org1_id = org1.id
        cls.org2_id = org2.id

        user1 = User(
            username="vnd_admin",
            email="vnd_admin@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org1.id,
        )
        user2 = User(
            username="vnd_other",
            email="vnd_other@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org2.id,
        )
        db.session.add_all([user1, user2])
        db.session.flush()
        cls.user1_id = user1.id

        emp1 = Employee(user_id=user1.id, name="Priya Sharma", organization_id=org1.id)
        emp2 = Employee(user_id=user2.id, name="Other Emp", organization_id=org2.id)
        db.session.add_all([emp1, emp2])
        db.session.flush()

        cust1 = Customer(
            name="Mehta Buildcon",
            phone_number="9811112222",
            email="mehta@buildcon.test",
            organization_id=org1.id,
            created_by=emp1.id,
        )
        db.session.add(cust1)
        db.session.flush()

        cat1 = VendorCategory(name="Toughened Glass", organization_id=org1.id)
        db.session.add(cat1)
        db.session.flush()

        v1 = Vendor(
            code="VEN-00001",
            company_name="Saint Glass Mills",
            contact_person="Rakesh Patel",
            phone="9900011122",
            city="Ahmedabad",
            gstin="24AAAAA0000A1Z5",
            category_id=cat1.id,
            status=VendorStatus.ACTIVE,
            organization_id=org1.id,
        )
        v2 = Vendor(
            code="VEN-00002",
            company_name="Apex Hardware Fittings",
            contact_person="Suresh Jain",
            phone="9900033344",
            city="Surat",
            status=VendorStatus.ACTIVE,
            organization_id=org1.id,
        )
        v_other = Vendor(
            code="VEN-99999",
            company_name="Foreign Org Vendor",
            status=VendorStatus.ACTIVE,
            organization_id=org2.id,
        )
        db.session.add_all([v1, v2, v_other])
        db.session.flush()
        cls.v1_id = v1.id
        cls.v2_id = v2.id
        cls.v_other_id = v_other.id

        p1 = Product(name="12mm Toughened Clear Glass", sku="GLS-12T", unit="Sq.Ft", organization_id=org1.id)
        p2 = Product(name="SS 304 Spider Fitting", sku="HW-SP304", unit="Pcs", organization_id=org1.id)
        db.session.add_all([p1, p2])
        db.session.flush()

        ord1 = OrderMaster(
            master_order_number="GLS-ORD-V01",
            organization_id=org1.id,
            customer_id=cust1.id,
            status=MasterOrderStatus.IN_PROCUREMENT.value,
            total_ordered_amount=Decimal("180000.00"),
            net_order_amount=Decimal("180000.00"),
            total_procurement_cost=Decimal("110000.00"),
            notes="[Skyview Facade Package]",
            created_by_id=emp1.id,
        )
        ord_deleted = OrderMaster(
            master_order_number="GLS-ORD-DEL",
            organization_id=org1.id,
            customer_id=cust1.id,
            status=MasterOrderStatus.DRAFT.value,
            is_deleted=True,
            created_by_id=emp1.id,
        )
        ord_other = OrderMaster(
            master_order_number="GLS-ORD-ORG2",
            organization_id=org2.id,
            status=MasterOrderStatus.CONFIRMED.value,
            created_by_id=emp2.id,
        )
        db.session.add_all([ord1, ord_deleted, ord_other])
        db.session.flush()
        cls.ord1_id = ord1.id
        cls.ord_deleted_id = ord_deleted.id
        cls.ord_other_id = ord_other.id

        item1 = OrderItem(
            order_id=ord1.id,
            organization_id=org1.id,
            product_id=p1.id,
            item_description="12mm Toughened Clear Glass Panels",
            specifications="2400 x 1200 mm",
            quantity=Decimal("120.000"),
            unit_price=Decimal("1000.00"),
            total_price=Decimal("120000.00"),
            allocated_quantity=Decimal("120.000"),
        )
        item2 = OrderItem(
            order_id=ord1.id,
            organization_id=org1.id,
            product_id=p2.id,
            item_description="SS 304 Patch & Spider Fittings",
            specifications="Heavy Duty",
            quantity=Decimal("40.000"),
            unit_price=Decimal("1500.00"),
            total_price=Decimal("60000.00"),
            allocated_quantity=Decimal("40.000"),
        )
        db.session.add_all([item1, item2])
        db.session.flush()

        po1 = OrderVendorProcurement(
            po_number="PO-2026-001",
            order_id=ord1.id,
            vendor_id=v1.id,
            organization_id=org1.id,
            status=OrderProcurementStatus.PO_ISSUED.value,
            total_procurement_amount=Decimal("72000.00"),
            net_procurement_amount=Decimal("72000.00"),
            created_by_id=emp1.id,
        )
        db.session.add(po1)
        db.session.flush()

        al1 = OrderItemVendorAllocation(
            order_id=ord1.id,
            order_item_id=item1.id,
            vendor_id=v1.id,
            organization_id=org1.id,
            procurement_id=po1.id,
            allocated_quantity=Decimal("120.000"),
            expected_rate=Decimal("600.00"),
            estimated_cost=Decimal("72000.00"),
            created_by_id=emp1.id,
        )
        al2 = OrderItemVendorAllocation(
            order_id=ord1.id,
            order_item_id=item2.id,
            vendor_id=v2.id,
            organization_id=org1.id,
            allocated_quantity=Decimal("40.000"),
            expected_rate=Decimal("950.00"),
            estimated_cost=Decimal("38000.00"),
            created_by_id=emp1.id,
        )
        db.session.add_all([al1, al2])
        db.session.commit()

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def _login_org1(self):
        client = self.flask_app.test_client()
        with client.session_transaction() as sess:
            sess["_user_id"] = str(self.user1_id)
            sess["_fresh"] = True
        return client

    def test_vendors_module_restored_directory_renders(self):
        client = self._login_org1()
        resp = client.get("/vendors")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        # Vendor module is back to the standard directory view without the Orderwise toggle
        self.assertNotIn("btnModeOrderwise", html)
        self.assertNotIn("paneOrderwise", html)
        self.assertIn("Saint Glass Mills", html)
        self.assertIn("Apex Hardware Fittings", html)
        self.assertNotIn("Foreign Org Vendor", html)

    def test_order_workplace_overall_rail_and_vendor_toggle(self):
        client = self._login_org1()
        resp = client.get("/orders/workplace")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        # Left sidebar controls overall multi-order views; inline bar controls individual order
        self.assertIn("switchOverallSection('vendors'", html)
        self.assertIn("switchOrderTab('vendors'", html)
        for pane_id in (
            'id="overall-overview"',
            'id="overall-vendors"',
            'id="overall-delivery"',
            'id="overall-fitting"',
            'id="overall-payments"',
            'id="overall-feedback"',
            'id="overall-timeline"',
            'id="overall-closure"',
        ):
            self.assertIn(pane_id, html)

        # Overall Vendor Orders pane has Orderwise + Vendor wise toggle & both master tables
        self.assertIn('id="owBtnModeOrderwise"', html)
        self.assertIn('id="owBtnModeVendorwise"', html)
        self.assertIn('id="owPaneOrderwise"', html)
        self.assertIn('id="owPaneVendorwise"', html)
        self.assertIn("GLS-ORD-V01", html)
        self.assertIn("Saint Glass Mills", html)
        self.assertIn("Apex Hardware Fittings", html)

        # Deleted / cross-tenant data must not leak into Order Workplace
        self.assertNotIn("GLS-ORD-DEL", html)
        self.assertNotIn("GLS-ORD-ORG2", html)
        self.assertNotIn("Foreign Org Vendor", html)

    def test_order_workplace_vendor_breakdown_apis(self):
        client = self._login_org1()
        o_resp = client.get(f"/orders/api/workplace/vendor-order/{self.ord1_id}")
        self.assertEqual(o_resp.status_code, 200)
        o_data = o_resp.get_json()
        self.assertTrue(o_data["success"])
        o_payload = o_data["payload"]
        self.assertEqual(
            {v["company_name"] for v in o_payload["vendors"]},
            {"Saint Glass Mills", "Apex Hardware Fittings"},
        )
        self.assertEqual(
            {p["product_name"] for p in o_payload["products"]},
            {"12mm Toughened Clear Glass", "SS 304 Spider Fitting"},
        )
        self.assertEqual(client.get(f"/orders/api/workplace/vendor-order/{self.ord_deleted_id}").status_code, 404)
        self.assertEqual(client.get(f"/orders/api/workplace/vendor-order/{self.ord_other_id}").status_code, 404)

        v_resp = client.get(f"/orders/api/workplace/vendor/{self.v1_id}")
        self.assertEqual(v_resp.status_code, 200)
        v_data = v_resp.get_json()
        self.assertTrue(v_data["success"])
        v_payload = v_data["payload"]
        self.assertEqual(v_payload["orders"][0]["master_order_number"], "GLS-ORD-V01")
        self.assertEqual(v_payload["orders"][0]["pos"][0]["po_number"], "PO-2026-001")
        self.assertEqual(v_payload["products"][0]["product_name"], "12mm Toughened Clear Glass")
        self.assertEqual(client.get(f"/orders/api/workplace/vendor/{self.v_other_id}").status_code, 404)


if __name__ == "__main__":
    unittest.main()
