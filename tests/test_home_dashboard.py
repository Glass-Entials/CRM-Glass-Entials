import os
import sys
import unittest
from datetime import datetime, date, timedelta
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
    CustomerStatus,
    Lead,
    LeadStatus,
    LeadSource,
    LeadFollowUp,
    FollowUpMethod,
    Project,
    ProjectStatus,
    Task,
    TaskStatus,
    DailyTask,
    Vendor,
    VendorStatus,
    Contact,
    Quotation,
    QuotationStatus,
    Invoice,
    InvoiceStatus,
    Payment,
    PaymentStatus,
    Expense,
    ExpenseStatus,
    OrderMaster,
    MasterOrderStatus,
    OrderCustomerPaymentStatus,
    ActivityLog,
)


class HomeDashboardIntegrationTestCase(unittest.TestCase):
    """Verifies the redesigned monochrome executive CRM dashboard (/home)."""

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

        org = Organization(name="GlassEntials Executive Test", unique_code="EXEC01")
        db.session.add(org)
        db.session.flush()
        cls.org_id = org.id

        user = User(
            username="exec_admin",
            email="exec@glassentials.test",
            password=generate_password_hash("Secret123!"),
            role=UserRole.ADMIN,
            organization_id=org.id,
        )
        db.session.add(user)
        db.session.flush()
        cls.user_id = user.id

        emp = Employee(
            user_id=user.id,
            name="Aarav Mehta",
            position="Operations Director",
            organization_id=org.id,
        )
        db.session.add(emp)
        db.session.flush()
        cls.emp_id = emp.id

        cust = Customer(
            name="Patel Interiors",
            phone_number="9876543210",
            email="patel@interiors.test",
            city="Ahmedabad",
            status=CustomerStatus.ORDER_CONFIRMED,
            organization_id=org.id,
            assigned_to=emp.id,
            created_by=emp.id,
        )
        db.session.add(cust)
        db.session.flush()

        lead = Lead(
            name="Skyview Builders",
            phone_number="9898989898",
            email="skyview@builders.test",
            status=LeadStatus.PROSPECT,
            source=LeadSource.WEBSITE,
            organization_id=org.id,
            assigned_to=emp.id,
            created_by=emp.id,
        )
        db.session.add(lead)
        db.session.flush()

        db.session.add(
            LeadFollowUp(
                lead_id=lead.id,
                method=FollowUpMethod.CALL,
                notes="Confirm tempered glass quotation",
                follow_up_date=datetime.utcnow() - timedelta(hours=2),
                is_done=False,
                organization_id=org.id,
                created_by=emp.id,
            )
        )

        proj = Project(
            name="Riverfront Facade Phase 1",
            status=ProjectStatus.IN_PROGRESS,
            customer_id=cust.id,
            organization_id=org.id,
            assigned_to=emp.id,
            created_by=emp.id,
        )
        db.session.add(proj)
        db.session.flush()

        db.session.add(
            Task(
                title="Finalize dispatch checklist",
                due_date=datetime.utcnow() - timedelta(days=1),
                status=TaskStatus.PENDING,
                organization_id=org.id,
                assigned_to=emp.id,
                created_by=user.id,
                project_id=proj.id,
            )
        )
        db.session.add(
            DailyTask(
                date=date.today(),
                work_category="Site Coordination",
                task_description="Reviewed site glass dimensions",
                hours_spent=3.5,
                organization_id=org.id,
                employee_id=emp.id,
                project_id=proj.id,
            )
        )
        db.session.add(
            Vendor(
                code="VEN-00001",
                company_name="Prime Toughened Glass Co",
                status=VendorStatus.ACTIVE,
                organization_id=org.id,
            )
        )
        db.session.add(
            Contact(
                first_name="Karan",
                last_name="Shah",
                phone_number="9123456780",
                organization_id=org.id,
                created_by=emp.id,
            )
        )
        db.session.add(
            Quotation(
                quotation_number="QT-2026-001",
                customer_id=cust.id,
                organization_id=org.id,
                total_amount=284500.0,
                status=QuotationStatus.ACCEPTED,
                created_by=emp.id,
            )
        )
        db.session.add(
            Invoice(
                invoice_number="INV-2026-001",
                customer_id=cust.id,
                organization_id=org.id,
                total_amount=150000.0,
                status=InvoiceStatus.PAID,
                created_by=emp.id,
            )
        )
        db.session.add(
            Payment(
                payment_number="PAY-2026-001",
                customer_name="Patel Interiors",
                mobile="9876543210",
                amount=Decimal("134500.00"),
                due_date=date.today() + timedelta(days=3),
                status=PaymentStatus.PENDING,
                organization_id=org.id,
                assigned_to=emp.id,
                created_by=user.id,
            )
        )
        db.session.add(
            Expense(
                title="Site transport crane",
                amount=12500.0,
                status=ExpenseStatus.PAID,
                organization_id=org.id,
                employee_id=emp.id,
            )
        )
        db.session.add(
            OrderMaster(
                master_order_number="GLS-ORD-2026-001",
                organization_id=org.id,
                customer_id=cust.id,
                lead_id=lead.id,
                project_id=proj.id,
                status=MasterOrderStatus.CONFIRMED.value,
                customer_payment_status=OrderCustomerPaymentStatus.PARTIALLY_PAID.value,
                total_ordered_amount=Decimal("284500.00"),
                net_order_amount=Decimal("284500.00"),
                total_customer_paid=Decimal("150000.00"),
                notes="[Riverfront Residence Glass Package]",
                created_by_id=emp.id,
                assigned_to_id=emp.id,
            )
        )
        db.session.add(
            ActivityLog(
                organization_id=org.id,
                actor_id=emp.id,
                action="update",
                entity_type="lead",
                entity_id=lead.id,
                entity_name="Skyview Builders",
                meta_data={"changes": [{"label": "Status", "old": "New", "new": "Prospect"}]},
            )
        )
        db.session.commit()

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def _login_client(self):
        client = self.flask_app.test_client()
        with client.session_transaction() as sess:
            sess["_user_id"] = str(self.user_id)
            sess["_fresh"] = True
        return client

    def test_dashboard_renders_monochrome_toggle_and_features(self):
        client = self._login_client()
        resp = client.get("/home")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        # Toggle controls between Overview and My Workspace
        self.assertIn("id=\"toggleOverviewBtn\"", html)
        self.assertIn("id=\"toggleWorkspaceBtn\"", html)
        self.assertIn("id=\"overviewKpiPane\"", html)
        self.assertIn("id=\"workspaceKpiPane\"", html)
        self.assertIn("setDashboardMode('workspace')", html)

        # Luminous multi-hue pastel executive theme tokens and zero gold inside <main class="bw-dash">
        self.assertIn("--bw-black: #0f172a;", html)
        self.assertIn("bw-card-indigo", html)
        self.assertIn("bw-card-emerald", html)
        dash_main = html[html.index('<main class="bw-dash">'):html.index("</main>")]
        self.assertNotIn("#d4af37", dash_main.lower())

        # Rich feature sections wired to real data
        self.assertIn("Order Lifecycle & Fulfillment", html)
        self.assertIn("GLS-ORD-2026-001", html)
        self.assertIn("Sales & Lead Funnel", html)
        self.assertIn("Finance & Cashflow Ledger", html)
        self.assertIn("QT-2026-001", html)
        self.assertIn("PAY-2026-001", html)
        self.assertIn("Finalize dispatch checklist", html)
        self.assertIn("Skyview Builders", html)
        self.assertIn("Team Output Today", html)
        self.assertIn("Aarav Mehta", html)
        self.assertIn("3.5 hrs", html)
        self.assertIn("Global Activity Timeline", html)
        self.assertIn("dashTableSearch", html)

    def test_dashboard_filter_query_params(self):
        client = self._login_client()
        resp = client.get(
            "/home?customer_status=Order+Confirmed&lead_status=Prospect"
            "&project_status=In+Progress&task_status=Pending"
            "&payment_status=Due&expense_status=Paid&vendor_status=Active"
        )
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("134,500", html)
        self.assertIn("12,500", html)


if __name__ == "__main__":
    unittest.main()
