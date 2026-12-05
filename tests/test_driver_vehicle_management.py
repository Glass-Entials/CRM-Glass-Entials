"""
tests/test_driver_vehicle_management.py
End-to-end tests for Driver & Vehicle Management Module and OMS Integration:
  1. Vehicle Type Master CRUD, normalization, duplicate prevention, safe deactivation vs referenced deletion
  2. Driver Master CRUD, auto-generated driver_code, phone & vehicle number normalization/validation
  3. Active-driver duplicate phone prevention
  4. Search, vehicle type & status filters, pagination
  5. Inactive drivers & inactive vehicle types excluded from OMS dropdowns
  6. OMS order driver assignment, reassignment, and immutable historical snapshot preservation
  7. Historical order retention after driver deactivation
  8. RBAC enforcement (Admin / Manager manage; Employee view & OMS assign only)
  9. Strict multi-tenant isolation & existing OMS consignment compatibility
"""
import os
import sys
import unittest
from decimal import Decimal

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from flask import g
from sqlalchemy import text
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
    OrderConsignment,
    OrderDriverAssignmentHistory,
    ImmutableModelError,
    VehicleTypeMaster,
    DriverMaster,
)
from services.oms import DriverService, OrderMasterService


class DriverVehicleManagementTestCase(unittest.TestCase):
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

        # Enable FK constraints on SQLite when testing
        db.session.execute(text("PRAGMA foreign_keys = ON;"))

        org1 = Organization(name="GlassEntials Fleet Org", unique_code="DRVORG1")
        org2 = Organization(name="Competitor Fleet Org", unique_code="DRVORG2")
        db.session.add_all([org1, org2])
        db.session.flush()
        cls.org1_id = org1.id
        cls.org2_id = org2.id

        # Admin, Manager, Employee in Org 1 + Admin in Org 2
        admin1 = User(
            username="drv_admin1",
            email="drv_admin1@drv.test",
            password=generate_password_hash("Pass@1234"),
            role=UserRole.ADMIN,
            organization_id=org1.id,
        )
        mgr1 = User(
            username="drv_mgr1",
            email="drv_mgr1@drv.test",
            password=generate_password_hash("Pass@1234"),
            role=UserRole.MANAGER,
            organization_id=org1.id,
        )
        emp1_user = User(
            username="drv_emp1",
            email="drv_emp1@drv.test",
            password=generate_password_hash("Pass@1234"),
            role=UserRole.EMPLOYEE,
            organization_id=org1.id,
        )
        admin2 = User(
            username="drv_admin2",
            email="drv_admin2@drv.test",
            password=generate_password_hash("Pass@1234"),
            role=UserRole.ADMIN,
            organization_id=org2.id,
        )
        db.session.add_all([admin1, mgr1, emp1_user, admin2])
        db.session.flush()

        cls.admin1_id = admin1.id
        cls.mgr1_id = mgr1.id
        cls.emp1_user_id = emp1_user.id
        cls.admin2_id = admin2.id

        e_admin1 = Employee(name="Admin One", user_id=admin1.id, organization_id=org1.id)
        e_mgr1 = Employee(name="Manager One", user_id=mgr1.id, organization_id=org1.id)
        e_emp1 = Employee(name="Staff One", user_id=emp1_user.id, organization_id=org1.id)
        e_admin2 = Employee(name="Admin Two", user_id=admin2.id, organization_id=org2.id)
        db.session.add_all([e_admin1, e_mgr1, e_emp1, e_admin2])
        db.session.flush()
        cls.emp1_id = e_admin1.id

        c1 = Customer(
            name="Chirag Mehta", phone_number="9811111111", email="chirag@drv.test",
            organization_id=org1.id, created_by=e_admin1.id,
        )
        c2 = Customer(
            name="Other Org Client", phone_number="9822222222", email="other@drv.test",
            organization_id=org2.id, created_by=e_admin2.id,
        )
        db.session.add_all([c1, c2])
        db.session.flush()

        ord1 = OrderMasterService.create_order(
            org_id=org1.id,
            customer_id=c1.id,
            order_title="Villa 202 Toughened Glass",
            items_data=[{
                "item_description": "12mm Toughened Clear Glass",
                "quantity": Decimal("25.000"),
                "unit_price": Decimal("1200.00"),
                "tax_rate": Decimal("18.00"),
            }],
            action_type="confirm_order",
            actor_id=e_admin1.id,
        )
        ord2 = OrderMasterService.create_order(
            org_id=org1.id,
            customer_id=c1.id,
            order_title="Tower B Spider Facade",
            items_data=[{
                "item_description": "SS 304 Spider Fitting",
                "quantity": Decimal("10.000"),
                "unit_price": Decimal("900.00"),
                "tax_rate": Decimal("18.00"),
            }],
            action_type="confirm_order",
            actor_id=e_admin1.id,
        )
        ord_org2 = OrderMasterService.create_order(
            org_id=org2.id,
            customer_id=c2.id,
            order_title="Foreign Org Order",
            items_data=[],
            action_type="confirm_order",
            actor_id=e_admin2.id,
        )
        db.session.commit()
        cls.ord1_id = ord1.id
        cls.ord2_id = ord2.id
        cls.ord_org2_id = ord_org2.id

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.session.execute(text("PRAGMA foreign_keys = OFF;"))
        db.drop_all()
        cls.ctx.pop()

    def _login(self, user_id):
        g.pop("_login_user", None)
        client = self.flask_app.test_client()
        with client.session_transaction() as sess:
            sess["_user_id"] = str(user_id)
            sess["_fresh"] = True
        return client

    def test_01_vehicle_type_normalization_duplicates_and_delete_protection(self):
        admin_client = self._login(self.admin1_id)

        # Create "Pickup"
        r1 = admin_client.post("/api/vehicle-types", json={
            "display_name": "Pickup",
            "description": "Light open-bed pickup",
        })
        self.assertEqual(r1.status_code, 201)
        vt_pickup = r1.get_json()["vehicle_type"]
        self.assertEqual(vt_pickup["display_name"], "Pickup")
        self.assertEqual(vt_pickup["normalized_name"], "pickup")

        # Duplicate variants must all be rejected cleanly
        for variant in (" pickup ", "PICKUP", "PickUp", "  PiCkUp  "):
            dup = admin_client.post("/api/vehicle-types", json={"display_name": variant})
            self.assertEqual(dup.status_code, 400, f"Variant '{variant}' should be rejected")
            self.assertFalse(dup.get_json()["success"])

        # Create another vehicle type with extra spacing
        r2 = admin_client.post("/api/vehicle-types", json={
            "display_name": "  A-Frame   Tempo ",
            "description": "Glass A-Frame carrier",
        })
        self.assertEqual(r2.status_code, 201)
        vt_tempo = r2.get_json()["vehicle_type"]
        self.assertEqual(vt_tempo["display_name"], "A-Frame Tempo")
        self.assertEqual(vt_tempo["normalized_name"], "a-frame tempo")

        # Create an unreferenced vehicle type and verify delete succeeds cleanly
        r3 = admin_client.post("/api/vehicle-types", json={"display_name": "Flatbed Van"})
        self.assertEqual(r3.status_code, 201)
        vt_van_id = r3.get_json()["vehicle_type"]["id"]
        d_ok = admin_client.delete(f"/api/vehicle-types/{vt_van_id}")
        self.assertEqual(d_ok.status_code, 200)

        # Test page renders and navbar link exists
        page = admin_client.get("/drivers")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Driver &amp; Vehicle Management", html)
        self.assertIn('href="/drivers"', html)

    def test_02_driver_crud_phone_uniqueness_vehicle_normalization_and_search(self):
        mgr_client = self._login(self.mgr1_id)
        vts = mgr_client.get("/api/vehicle-types").get_json()["vehicle_types"]
        pickup = next(v for v in vts if v["normalized_name"] == "pickup")
        tempo = next(v for v in vts if v["normalized_name"] == "a-frame tempo")

        # Create Driver 1
        r1 = mgr_client.post("/api/drivers", json={
            "driver_name": "  Rajesh   Kumar ",
            "phone_number": "9876543210",
            "vehicle_type_id": pickup["id"],
            "vehicle_number": "gj-01 ab 1234",
        })
        self.assertEqual(r1.status_code, 201)
        d1 = r1.get_json()["driver"]
        self.assertTrue(d1["driver_code"].startswith("DRV-"))
        self.assertEqual(d1["driver_name"], "Rajesh Kumar")
        self.assertEqual(d1["vehicle_number"], "GJ01AB1234")
        self.assertEqual(d1["display_label"], "Rajesh Kumar | 9876543210 | Pickup | GJ01AB1234")

        # Duplicate active phone number (even with +91 / spaces) rejected
        dup_phone = mgr_client.post("/api/drivers", json={
            "driver_name": "Duplicate Rajesh",
            "phone_number": "+91 98765 43210",
            "vehicle_type_id": pickup["id"],
            "vehicle_number": "GJ01ZZ9999",
        })
        self.assertEqual(dup_phone.status_code, 400)

        # Invalid non-empty vehicle number still rejected
        bad_veh = mgr_client.post("/api/drivers", json={
            "driver_name": "Bad Vehicle",
            "phone_number": "9876500001",
            "vehicle_type_id": pickup["id"],
            "vehicle_number": "12345",
        })
        self.assertEqual(bad_veh.status_code, 400)

        # Creating a driver WITHOUT vehicle_number is allowed (optional)
        no_veh = mgr_client.post("/api/drivers", json={
            "driver_name": "Mahesh Verma",
            "phone_number": "9876500002",
            "vehicle_type_id": pickup["id"],
            "vehicle_number": "",
        })
        self.assertEqual(no_veh.status_code, 201)
        d_noveh = no_veh.get_json()["driver"]
        self.assertEqual(d_noveh["vehicle_number"], "")
        self.assertEqual(d_noveh["display_label"], "Mahesh Verma | 9876500002 | Pickup")

        # Vehicle type currently referenced by Driver 1 cannot be deleted
        del_vt = mgr_client.delete(f"/api/vehicle-types/{pickup['id']}")
        self.assertEqual(del_vt.status_code, 409)

        # Create Driver 2 for pagination/search/reassignment tests
        r2 = mgr_client.post("/api/drivers", json={
            "driver_name": "Suresh Patel",
            "phone_number": "9898989898",
            "vehicle_type_id": tempo["id"],
            "vehicle_number": "MH04AZ8812",
        })
        self.assertEqual(r2.status_code, 201)
        d2 = r2.get_json()["driver"]

        # Edit Driver 2 & change vehicle type
        upd = mgr_client.put(f"/api/drivers/{d2['id']}", json={
            "driver_name": "Suresh K Patel",
            "vehicle_type_id": pickup["id"],
            "vehicle_number": "mh 04 az 9001",
        })
        self.assertEqual(upd.status_code, 200)
        d2_upd = upd.get_json()["driver"]
        self.assertEqual(d2_upd["driver_name"], "Suresh K Patel")
        self.assertEqual(d2_upd["vehicle_type_id"], pickup["id"])
        self.assertEqual(d2_upd["vehicle_number"], "MH04AZ9001")

        # Search by vehicle number, filter by status & pagination
        srch = mgr_client.get("/api/drivers?q=MH04AZ9001&per_page=1&page=1").get_json()
        self.assertEqual(srch["total"], 1)
        self.assertEqual(srch["drivers"][0]["id"], d2["id"])

        pag = mgr_client.get("/api/drivers?per_page=1&page=2").get_json()
        self.assertEqual(pag["page"], 2)
        self.assertEqual(len(pag["drivers"]), 1)

    def test_03_rbac_restrictions_enforced_on_backend(self):
        emp_client = self._login(self.emp1_user_id)
        vts = emp_client.get("/api/vehicle-types").get_json()["vehicle_types"]
        pickup = next(v for v in vts if v["normalized_name"] == "pickup")

        # Employee CAN view /drivers, /api/drivers, /api/vehicle-types
        self.assertEqual(emp_client.get("/drivers").status_code, 200)
        self.assertEqual(emp_client.get("/api/drivers").status_code, 200)
        self.assertEqual(emp_client.get("/api/vehicle-types").status_code, 200)

        # Employee CANNOT create/edit/toggle drivers or vehicle types
        self.assertEqual(
            emp_client.post("/api/drivers", json={
                "driver_name": "Blocked Driver",
                "phone_number": "9111111111",
                "vehicle_type_id": pickup["id"],
                "vehicle_number": "GJ05CC1111",
            }).status_code,
            403,
        )
        self.assertEqual(
            emp_client.post("/api/vehicle-types", json={"display_name": "Crane"}).status_code,
            403,
        )
        self.assertEqual(
            emp_client.patch(f"/api/vehicle-types/{pickup['id']}/status", json={"status": "INACTIVE"}).status_code,
            403,
        )

    def test_04_oms_assignment_reassignment_deactivation_and_historical_integrity(self):
        admin_client = self._login(self.admin1_id)
        emp_client = self._login(self.emp1_user_id)

        drivers = admin_client.get("/api/drivers?active_only=1").get_json()["drivers"]
        rajesh = next(d for d in drivers if d["driver_name"] == "Rajesh Kumar")
        suresh = next(d for d in drivers if d["driver_name"] == "Suresh K Patel")

        # 1. Assign Rajesh to Order 1 (Employee operational permission)
        a1 = emp_client.post(f"/orders/{self.ord1_id}/assign-driver", json={
            "driver_id": rajesh["id"],
            "remarks": "First dispatch pickup",
        })
        self.assertEqual(a1.status_code, 200)
        res1 = a1.get_json()
        self.assertTrue(res1["success"])
        self.assertEqual(res1["action"], "ASSIGNED")
        self.assertEqual(res1["payload"]["consignments"][0]["driver_id"], rajesh["id"])
        self.assertEqual(res1["payload"]["consignments"][0]["driver_name"], "Rajesh Kumar")
        self.assertEqual(res1["payload"]["consignments"][0]["vehicle_number"], "GJ01AB1234")
        self.assertEqual(len(res1["payload"]["driver_assignments"]), 1)

        # 2. Reassign Order 1 to Suresh and verify history preserves BOTH events
        a2 = admin_client.post(f"/orders/{self.ord1_id}/assign-driver", json={
            "driver_id": suresh["id"],
            "remarks": "Truck maintenance swap",
        })
        self.assertEqual(a2.status_code, 200)
        res2 = a2.get_json()
        self.assertEqual(res2["action"], "REASSIGNED")
        self.assertEqual(res2["payload"]["consignments"][0]["driver_id"], suresh["id"])
        self.assertEqual(res2["payload"]["consignments"][0]["driver_name"], "Suresh K Patel")
        hist = res2["payload"]["driver_assignments"]
        self.assertEqual(len(hist), 2)
        self.assertEqual(hist[0]["assignment_action"], "REASSIGNED")
        self.assertEqual(hist[1]["assignment_action"], "ASSIGNED")
        self.assertEqual(hist[1]["driver_name"], "Rajesh Kumar")

        # Verify immutability of OrderDriverAssignmentHistory
        h_rec = db.session.get(OrderDriverAssignmentHistory, hist[0]["id"])
        with self.assertRaises(ImmutableModelError):
            h_rec.remarks = "Tampered"
            db.session.commit()
        db.session.rollback()

        # Verify driver detail endpoint includes OMS assignment history
        drv_detail = admin_client.get(f"/api/drivers/{rajesh['id']}").get_json()["driver"]
        self.assertGreaterEqual(len(drv_detail["assignment_history"]), 1)

        # 3. Deactivate Suresh
        deact = admin_client.patch(f"/api/drivers/{suresh['id']}/status", json={"status": "INACTIVE"})
        self.assertEqual(deact.status_code, 200)

        # Inactive driver must NOT appear in active OMS dropdown endpoint
        active_list = admin_client.get("/api/drivers?active_only=1").get_json()["drivers"]
        active_ids = {d["id"] for d in active_list}
        self.assertNotIn(suresh["id"], active_ids)
        self.assertIn(rajesh["id"], active_ids)

        # Inactive driver cannot be newly assigned to Order 2
        fail_assign = admin_client.post(f"/orders/{self.ord2_id}/assign-driver", json={
            "driver_id": suresh["id"],
        })
        self.assertEqual(fail_assign.status_code, 400)

        # Historical Order 1 STILL displays Suresh's snapshot details intact!
        wp_prev = admin_client.get(f"/orders/api/{self.ord1_id}/workplace-preview").get_json()["payload"]
        self.assertEqual(wp_prev["consignments"][0]["driver_name"], "Suresh K Patel")
        self.assertEqual(wp_prev["consignments"][0]["vehicle_number"], "MH04AZ9001")
        self.assertEqual(len(wp_prev["driver_assignments"]), 2)

        # OMS Workplace HTML renders searchable driver UI & active-only list (no Suresh)
        wp_html = admin_client.get(f"/orders/workplace?order_id={self.ord1_id}").get_data(as_text=True)
        self.assertIn("Driver &amp; Logistics Assignment", wp_html)
        self.assertIn("wpDriverSearch", wp_html)

    def test_05_inactive_vehicle_type_blocks_new_drivers_and_cross_tenant_isolation(self):
        admin_client = self._login(self.admin1_id)
        vts = admin_client.get("/api/vehicle-types").get_json()["vehicle_types"]
        tempo = next(v for v in vts if v["normalized_name"] == "a-frame tempo")

        # Deactivate A-Frame Tempo
        t_resp = admin_client.patch(f"/api/vehicle-types/{tempo['id']}/status", json={"status": "INACTIVE"})
        self.assertEqual(t_resp.status_code, 200)

        # Creating a driver with an inactive vehicle type must be rejected
        bad_drv = admin_client.post("/api/drivers", json={
            "driver_name": "Inactive Type Driver",
            "phone_number": "9777777777",
            "vehicle_type_id": tempo["id"],
            "vehicle_number": "GJ01XX7777",
        })
        self.assertEqual(bad_drv.status_code, 400)

        # Cross-tenant isolation: Org 2 cannot see or assign Org 1 drivers or orders
        org1_drivers = admin_client.get("/api/drivers").get_json()["drivers"]
        org1_drv_id = org1_drivers[0]["id"]

        org2_client = self._login(self.admin2_id)
        self.assertEqual(org2_client.get("/api/drivers").get_json()["total"], 0)
        self.assertEqual(org2_client.get("/api/vehicle-types").get_json()["vehicle_types"], [])

        self.assertEqual(org2_client.get(f"/api/drivers/{org1_drv_id}").status_code, 404)
        self.assertEqual(
            org2_client.post(f"/orders/{self.ord_org2_id}/assign-driver", json={"driver_id": org1_drv_id}).status_code,
            404,
        )

    def test_06_create_order_assigns_driver_and_transport_separately(self):
        admin_client = self._login(self.admin1_id)

        # GET /orders/new includes separate Transport & Driver fields and active drivers only
        new_page = admin_client.get("/orders/new")
        self.assertEqual(new_page.status_code, 200)
        new_html = new_page.get_data(as_text=True)
        self.assertIn("transporter_name", new_html)
        self.assertIn("createDriverSearch", new_html)
        self.assertIn("Mahesh Verma", new_html)
        self.assertNotIn("Suresh K Patel", new_html)  # deactivated in test_04

        drivers = admin_client.get("/api/drivers?active_only=1").get_json()["drivers"]
        mahesh = next(d for d in drivers if d["driver_name"] == "Mahesh Verma")
        cust1 = Customer.query.filter_by(organization_id=self.org1_id).first()

        # POST /orders/ with separate transport + registered driver without vehicle number
        resp = admin_client.post("/orders/", json={
            "entity_mode": "customer",
            "customer_id": cust1.id,
            "order_title": "Create Order Driver Integration",
            "action_type": "confirm_order",
            "transporter_name": "SafeGlass Express",
            "pickup_location": "Main Factory Gate",
            "driver_id": mahesh["id"],
            "items": [{
                "item_description": "10mm Clear Glass",
                "quantity": "15",
                "unit_price": "800",
                "tax_rate": "18",
            }],
        }, headers={"Accept": "application/json"})
        self.assertEqual(resp.status_code, 201)
        order_id = resp.get_json()["order_id"]

        cockpit = OrderMasterService.get_order_cockpit_details(self.org1_id, order_id)
        self.assertEqual(len(cockpit["consignments"]), 1)
        cons = cockpit["consignments"][0]
        self.assertEqual(cons["transporter_name"], "SafeGlass Express")
        self.assertEqual(cons["pickup_location"], "Main Factory Gate")
        self.assertEqual(cons["driver_id"], mahesh["id"])
        self.assertEqual(cons["driver_name"], "Mahesh Verma")
        self.assertEqual(cons["vehicle_type_name"], "Pickup")
        self.assertIsNone(cons["vehicle_number"])

        self.assertEqual(len(cockpit["driver_assignments"]), 1)
        self.assertEqual(cockpit["driver_assignments"][0]["assignment_action"], "ASSIGNED")

    def test_07_workplace_transport_orderwise_and_driverwise(self):
        admin_client = self._login(self.admin1_id)

        wp_html = admin_client.get("/orders/workplace").get_data(as_text=True)
        for marker in (
            'id="owBtnTransOrderwise"',
            'id="owBtnTransDriverwise"',
            'id="owPaneTransOrderwise"',
            'id="owPaneTransDriverwise"',
            'id="owTransOrderTable"',
            'id="owTransDriverTable"',
            "Rajesh Kumar",
            "Mahesh Verma",
            "Suresh K Patel",
        ):
            self.assertIn(marker, wp_html)

        # Orderwise transport API
        o_resp = admin_client.get(f"/orders/api/workplace/transport-order/{self.ord1_id}")
        self.assertEqual(o_resp.status_code, 200)
        o_data = o_resp.get_json()
        self.assertTrue(o_data["success"])
        o_payload = o_data["payload"]
        drv_names = {d["driver_name"] for d in o_payload["drivers"]}
        self.assertEqual(drv_names, {"Rajesh Kumar", "Suresh K Patel"})
        self.assertEqual(len(o_payload["consignments"]), 1)
        self.assertEqual(len(o_payload["assignments"]), 2)

        # Driverwise transport API (works for currently assigned & historical deactivated driver)
        all_drivers = admin_client.get("/api/drivers").get_json()["drivers"]
        rajesh = next(d for d in all_drivers if d["driver_name"] == "Rajesh Kumar")
        suresh = next(d for d in all_drivers if d["driver_name"] == "Suresh K Patel")

        d_resp = admin_client.get(f"/orders/api/workplace/transport-driver/{suresh['id']}")
        self.assertEqual(d_resp.status_code, 200)
        d_payload = d_resp.get_json()["payload"]
        self.assertEqual(d_payload["driver"]["driver_name"], "Suresh K Patel")
        self.assertEqual(len(d_payload["orders"]), 1)
        self.assertEqual(d_payload["orders"][0]["assignment_role"], "Currently Assigned")

        r_resp = admin_client.get(f"/orders/api/workplace/transport-driver/{rajesh['id']}")
        self.assertEqual(r_resp.status_code, 200)
        r_payload = r_resp.get_json()["payload"]
        self.assertEqual(r_payload["orders"][0]["assignment_role"], "Historical")

        # Cross-tenant isolation on new transport workplace APIs
        org2_client = self._login(self.admin2_id)
        self.assertEqual(
            org2_client.get(f"/orders/api/workplace/transport-order/{self.ord1_id}").status_code,
            404,
        )
        self.assertEqual(
            org2_client.get(f"/orders/api/workplace/transport-driver/{rajesh['id']}").status_code,
            404,
        )

    def test_08_driver_city_filter_and_multiple_vehicles(self):
        admin_client = self._login(self.admin1_id)

        # Ensure dashboard renders City filter & multi-vehicle builder markers
        dash_html = admin_client.get("/drivers").get_data(as_text=True)
        for marker in ('id="drvCityFilter"', 'id="df_city"', 'id="df_vehicles_list"', '+ Add Vehicle'):
            self.assertIn(marker, dash_html)

        # Fetch active vehicle types (Pickup and Tempo should exist from earlier tests)
        vts = admin_client.get("/api/vehicle-types?active_only=1").get_json()["vehicle_types"]
        pickup = next(v for v in vts if v["display_name"] == "Pickup")
        tempo = next((v for v in vts if v["display_name"] == "Tempo"), pickup)

        # Duplicate vehicle number in the same driver should be rejected
        dup_resp = admin_client.post(
            "/api/drivers",
            json={
                "driver_name": "Kiran Patel",
                "phone_number": "9811122233",
                "city": "Surat",
                "vehicles": [
                    {"vehicle_type_id": pickup["id"], "vehicle_number": "GJ05AB1111", "is_primary": True},
                    {"vehicle_type_id": tempo["id"], "vehicle_number": "gj 05 ab 1111", "is_primary": False},
                ],
            },
        )
        self.assertEqual(dup_resp.status_code, 400)
        self.assertIn("Duplicate vehicle number", dup_resp.get_json()["error"])

        # Create multi-vehicle driver with City and mixed optional/numbered vehicles
        create_resp = admin_client.post(
            "/api/drivers",
            json={
                "driver_name": "Kiran Patel",
                "phone_number": "9811122233",
                "city": "  ahmedabad  ",
                "vehicles": [
                    {"vehicle_type_id": pickup["id"], "vehicle_number": "GJ01KP4455", "is_primary": False},
                    {"vehicle_type_id": tempo["id"], "vehicle_number": "GJ01KP9988", "is_primary": True},
                    {"vehicle_type_id": pickup["id"], "vehicle_number": "", "is_primary": False},
                ],
            },
        )
        self.assertEqual(create_resp.status_code, 201)
        cdata = create_resp.get_json()
        drv = cdata["driver"]
        # Lowercase '  ahmedabad  ' is canonicalized to 'Ahmedabad' to prevent case duplicates
        self.assertEqual(drv["city"], "Ahmedabad")
        self.assertEqual(drv["vehicle_count"], 3)
        self.assertEqual(len(drv["vehicles"]), 3)
        # Primary vehicle synced onto DriverMaster
        self.assertEqual(drv["vehicle_type_id"], tempo["id"])
        self.assertEqual(drv["vehicle_number"], "GJ01KP9988")
        self.assertIn("Ahmedabad", cdata["cities"])

        # Filter by City (case-insensitive) & secondary vehicle number search & secondary vehicle type filter
        by_city = admin_client.get("/api/drivers?city=ahmedabad").get_json()
        self.assertEqual([d["driver_name"] for d in by_city["drivers"]], ["Kiran Patel"])
        self.assertIn("Ahmedabad", by_city["cities"])

        by_sec_vnum = admin_client.get("/api/drivers?q=GJ01KP4455").get_json()
        self.assertEqual([d["driver_name"] for d in by_sec_vnum["drivers"]], ["Kiran Patel"])

        by_sec_vtype = admin_client.get(f"/api/drivers?vehicle_type_id={pickup['id']}&city=ahmedabad").get_json()
        self.assertEqual([d["driver_name"] for d in by_sec_vtype["drivers"]], ["Kiran Patel"])

        # Update city & switch primary vehicle + edit vehicles list
        upd_resp = admin_client.put(
            f"/api/drivers/{drv['id']}",
            json={
                "city": "Vadodara",
                "vehicles": [
                    {"vehicle_type_id": pickup["id"], "vehicle_number": "GJ06VP2233", "is_primary": True},
                    {"vehicle_type_id": tempo["id"], "vehicle_number": "GJ01KP9988", "is_primary": False},
                ],
            },
        )
        self.assertEqual(upd_resp.status_code, 200)
        u_drv = upd_resp.get_json()["driver"]
        self.assertEqual(u_drv["city"], "Vadodara")
        self.assertEqual(u_drv["vehicle_count"], 2)
        self.assertEqual(u_drv["vehicle_type_id"], pickup["id"])
        self.assertEqual(u_drv["vehicle_number"], "GJ06VP2233")

        # Old city without other drivers disappears from cities list, new city present
        vad_list = admin_client.get("/api/drivers?city=Vadodara").get_json()
        self.assertEqual(len(vad_list["drivers"]), 1)
        self.assertIn("Vadodara", vad_list["cities"])
        self.assertNotIn("ahmedabad", [c.lower() for c in vad_list["cities"]])

        # Assign the secondary vehicle (GJ01KP9988 / Tempo) specifically to an OMS order
        secondary_veh = next(v for v in u_drv["vehicles"] if not v["is_primary"])
        assign_resp = admin_client.post(
            f"/orders/{self.ord1_id}/assign-driver",
            json={
                "driver_id": u_drv["id"],
                "driver_vehicle_id": secondary_veh["id"],
                "remarks": "Dispatched using secondary Tempo vehicle",
            },
            headers={"Accept": "application/json"},
        )
        self.assertEqual(assign_resp.status_code, 200)
        a_data = assign_resp.get_json()
        self.assertTrue(a_data["success"])
        cons = a_data["payload"]["consignments"][0]
        self.assertEqual(cons["driver_id"], u_drv["id"])
        self.assertEqual(cons["vehicle_type_id"], tempo["id"])
        self.assertEqual(cons["vehicle_type_name"], tempo["display_name"])
        self.assertEqual(cons["vehicle_number"], "GJ01KP9988")

    def test_09_india_cities_autosuggest_and_deduplication(self):
        admin_client = self._login(self.admin1_id)

        # Dashboard renders custom city autosuggest UI
        dash_html = admin_client.get("/drivers").get_data(as_text=True)
        self.assertIn('id="dfCityDropdown"', dash_html)
        self.assertIn("fetchCitySuggestions", dash_html)

        # Search Indian cities via autosuggest API
        ahm_res = admin_client.get("/api/drivers/cities?q=ahm").get_json()
        self.assertTrue(ahm_res["success"])
        ahm_names = [c["city"] for c in ahm_res["cities"]]
        self.assertIn("Ahmedabad", ahm_names)
        # Strictly no case duplicates like 'ahmedabad' & 'Ahmedabad'
        self.assertEqual(len(ahm_names), len({c.lower() for c in ahm_names}))

        # Alias matching (e.g. baroda -> Vadodara) and State matching
        baroda_res = admin_client.get("/api/drivers/cities?q=baroda").get_json()
        self.assertIn("Vadodara", [c["city"] for c in baroda_res["cities"]])

        mh_res = admin_client.get("/api/drivers/cities?q=Maharashtra&limit=50").get_json()
        self.assertTrue(any(c["city"] == "Mumbai" for c in mh_res["cities"]))

        # Create drivers with mixed-case duplicates and custom towns
        vts = admin_client.get("/api/vehicle-types?active_only=1").get_json()["vehicle_types"]
        pickup = next(v for v in vts if v["display_name"] == "Pickup")

        r1 = admin_client.post(
            "/api/drivers",
            json={
                "driver_name": "Nitin Shah",
                "phone_number": "9822233344",
                "city": "ahmedabad",
                "vehicle_type_id": pickup["id"],
            },
        )
        r2 = admin_client.post(
            "/api/drivers",
            json={
                "driver_name": "Rohan Desai",
                "phone_number": "9822233355",
                "city": "AHMEDABAD",
                "vehicle_type_id": pickup["id"],
            },
        )
        r3 = admin_client.post(
            "/api/drivers",
            json={
                "driver_name": "Harish Joshi",
                "phone_number": "9822233366",
                "city": "custom industrial hub",
                "vehicle_type_id": pickup["id"],
            },
        )
        r4 = admin_client.post(
            "/api/drivers",
            json={
                "driver_name": "Dipak Solanki",
                "phone_number": "9822233377",
                "city": "Custom Industrial Hub",
                "vehicle_type_id": pickup["id"],
            },
        )
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(r3.status_code, 201)
        self.assertEqual(r4.status_code, 201)

        self.assertEqual(r1.get_json()["driver"]["city"], "Ahmedabad")
        self.assertEqual(r2.get_json()["driver"]["city"], "Ahmedabad")
        self.assertEqual(r3.get_json()["driver"]["city"], "Custom Industrial Hub")
        self.assertEqual(r4.get_json()["driver"]["city"], "Custom Industrial Hub")

        # Cities filter list must contain strictly 1 'Ahmedabad' and 1 'Custom Industrial Hub'
        drv_list = admin_client.get("/api/drivers").get_json()
        cities_list = drv_list["cities"]
        self.assertEqual(cities_list.count("Ahmedabad"), 1)
        self.assertEqual(cities_list.count("Custom Industrial Hub"), 1)
        self.assertEqual(len(cities_list), len({c.lower() for c in cities_list}))

        # Filtering by city=ahmedabad returns both Ahmedabad drivers cleanly
        ahm_drivers = admin_client.get("/api/drivers?city=ahmedabad").get_json()["drivers"]
        self.assertEqual({d["driver_name"] for d in ahm_drivers}, {"Nitin Shah", "Rohan Desai"})

        # Autosuggest merges org custom cities first cleanly without duplication
        cust_ac = admin_client.get("/api/drivers/cities?q=custom industrial").get_json()["cities"]
        self.assertEqual(len(cust_ac), 1)
        self.assertEqual(cust_ac[0]["city"], "Custom Industrial Hub")
        self.assertTrue(cust_ac[0]["in_org"])

    def test_10_global_crm_city_autosuggest_and_deduplication(self):
        admin_client = self._login(self.admin1_id)

        # Global endpoint /api/cities/suggest works for all authenticated CRM modules
        res = admin_client.get("/api/cities/suggest?q=ahm")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["success"])
        names = [c["city"] for c in data["cities"]]
        self.assertIn("Ahmedabad", names)
        self.assertEqual(len(names), len({n.lower() for n in names}))

        # Inline Customer / Lead / Vendor creation canonicalizes cities
        c_resp = admin_client.post(
            "/orders/api/customers/inline",
            json={
                "name": "City Test Customer",
                "phone_number": "9812340001",
                "email": "citycust1@drv.test",
                "city": "  ahmedabad  ",
            },
        )
        self.assertEqual(c_resp.status_code, 201)
        self.assertEqual(c_resp.get_json()["customer"]["city"], "Ahmedabad")

        l_resp = admin_client.post(
            "/orders/api/leads/inline",
            json={
                "name": "City Test Lead",
                "phone_number": "9812340002",
                "email": "citylead1@drv.test",
                "city": "custom ghatlodia",
            },
        )
        self.assertEqual(l_resp.status_code, 201)

        v_resp = admin_client.post(
            "/orders/api/vendors/inline",
            json={
                "company_name": "City Test Glass Vendor",
                "city": "BARODA",
            },
        )
        self.assertEqual(v_resp.status_code, 201)
        self.assertEqual(v_resp.get_json()["vendor"]["city"], "Vadodara")

        # Global suggest includes custom org cities from Leads/Customers/Vendors without duplicates
        custom_suggest = admin_client.get("/api/cities/suggest?q=custom ghatlodia").get_json()
        self.assertEqual(len(custom_suggest["cities"]), 1)
        self.assertEqual(custom_suggest["cities"][0]["city"], "Custom Ghatlodia")
        self.assertTrue(custom_suggest["cities"][0]["in_org"])

        # Key CRM forms include city_autosuggest.js
        for route_url in (
            "/add-customer",
            "/add-lead",
            "/contacts/add",
            "/vendors/add",
            "/org-customers/add",
            "/orders/new",
            "/quotations/new",
        ):
            html = admin_client.get(route_url).get_data(as_text=True)
            self.assertIn("city_autosuggest.js", html, f"Missing city_autosuggest.js on {route_url}")

        # Customer list filter dropdown deduplicates case variants (legacy lowercase + canonical)
        legacy_cust = Customer(
            name="Legacy Lowercase City",
            email="legacycity@drv.test",
            phone_number="9812340099",
            city="ahmedabad",
            organization_id=self.org1_id,
            created_by=self.emp1_id,
        )
        db.session.add(legacy_cust)
        db.session.commit()
        cust_list_html = admin_client.get("/customers").get_data(as_text=True)
        # Option value should contain canonical Ahmedabad once, not raw lowercase duplicate
        self.assertEqual(cust_list_html.count('value="ahmedabad"'), 0)
        self.assertEqual(cust_list_html.count('value="Ahmedabad"'), 1)


if __name__ == "__main__":
    unittest.main()
