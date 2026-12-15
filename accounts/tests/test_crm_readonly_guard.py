import ast
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

from flask import Flask
from sqlalchemy import delete, insert, text, update

from accounts.repositories.crm_reader import CRMReaderRepository
from accounts.security.db_guard import CRMWriteForbiddenError
from accounts.tests.conftest import make_test_accounts_app
from model import (
    AccUser,
    Customer,
    Employee,
    Invoice,
    OrderMaster,
    Organization,
    OrganizationMember,
    OrgMemberRole,
    User,
    UserRole,
    Vendor,
    db,
)


class CRMReadOnlySecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_uri = f"sqlite:///{(Path(self.tmpdir.name) / 'guard.db').as_posix()}"

        # Build a separate CRM Flask app on the same shared DB to prove CRM writes stay unblocked.
        self.crm_app = Flask("crm_test_peer")
        self.crm_app.config.update(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": self.db_uri,
                "SQLALCHEMY_TRACK_MODIFICATIONS": False,
                "SECRET_KEY": "crm-test-secret",
            }
        )
        db.init_app(self.crm_app)

        # Build Accounts app with CRM read-only guard active.
        self.acc_app = make_test_accounts_app(self.db_uri)

        with self.crm_app.app_context():
            db.create_all()
            org = Organization(name="Glass Org", unique_code="GLS001", slug="glass-org")
            db.session.add(org)
            db.session.flush()
            u = User(
                username="crmadmin",
                password="x",
                email="crmadmin@example.com",
                role=UserRole.ADMIN,
                organization_id=org.id,
            )
            db.session.add(u)
            db.session.flush()
            emp = Employee(
                user_id=u.id,
                name="CRM Admin",
                organization_id=org.id,
                email="crmadmin@example.com",
            )
            db.session.add(emp)
            db.session.flush()
            db.session.add(
                OrganizationMember(
                    organization_id=org.id,
                    user_id=u.id,
                    role=OrgMemberRole.OWNER,
                    status="active",
                )
            )
            db.session.add(
                Customer(
                    name="Buyer One",
                    email="buyer@example.com",
                    phone_number="9876543210",
                    organization_id=org.id,
                    created_by=emp.id,
                )
            )
            db.session.add(
                Vendor(
                    code="VEN-0001",
                    company_name="Supplier Co",
                    organization_id=org.id,
                )
            )
            db.session.commit()
            self.org_id = org.id
            self.user_id = u.id
            self.emp_id = emp.id

    def tearDown(self):
        with self.acc_app.app_context():
            db.session.remove()
            db.engine.dispose()
        with self.crm_app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmpdir.cleanup()

    def test_layer1_repository_returns_frozen_dtos_and_enforces_org_scope(self):
        with self.acc_app.app_context():
            org_dto = CRMReaderRepository.get_organization_by_exact_code(" gls001 ")
            self.assertIsNotNone(org_dto)
            self.assertEqual(org_dto.id, self.org_id)
            self.assertTrue(org_dto.has_crm_access)
            with self.assertRaises(FrozenInstanceError):
                org_dto.name = "Mutated"

            self.assertEqual(len(CRMReaderRepository.list_customers(self.org_id)), 1)
            self.assertEqual(len(CRMReaderRepository.list_vendors(self.org_id)), 1)
            self.assertEqual(CRMReaderRepository.list_customers(None), [])
            self.assertEqual(CRMReaderRepository.list_customers(99999), [])

    def test_layer2_orm_insert_update_delete_to_crm_blocked(self):
        with self.acc_app.app_context():
            # ORM INSERT on CRM User
            db.session.add(
                User(username="bad", password="x", email="bad@example.com", role=UserRole.EMPLOYEE)
            )
            with self.assertRaises(CRMWriteForbiddenError):
                db.session.flush()
            db.session.rollback()

            # ORM UPDATE on CRM Organization
            org = db.session.get(Organization, self.org_id)
            org.name = "Tampered Name"
            with self.assertRaises(CRMWriteForbiddenError):
                db.session.flush()
            db.session.rollback()

            # ORM DELETE on CRM OrganizationMember
            member = OrganizationMember.query.first()
            db.session.delete(member)
            with self.assertRaises(CRMWriteForbiddenError):
                db.session.flush()
            db.session.rollback()

    def test_layer3_core_ast_and_bulk_orm_writes_to_crm_blocked(self):
        with self.acc_app.app_context():
            with self.assertRaises(CRMWriteForbiddenError):
                db.session.execute(
                    insert(Organization).values(name="Bad Org", unique_code="BAD999")
                )
            db.session.rollback()

            with self.assertRaises(CRMWriteForbiddenError):
                db.session.execute(
                    update(Organization).where(Organization.id == self.org_id).values(name="X")
                )
            db.session.rollback()

            with self.assertRaises(CRMWriteForbiddenError):
                db.session.execute(delete(Customer).where(Customer.organization_id == self.org_id))
            db.session.rollback()

            with self.assertRaises(CRMWriteForbiddenError):
                db.session.query(Customer).delete()
            db.session.rollback()

    def test_layer4_raw_sql_and_ambiguous_or_unsupported_writes_fail_closed(self):
        dangerous_statements = [
            "UPDATE organization SET name = 'pwned' WHERE id = 1",
            "INSERT INTO user (username, password, email, role) VALUES ('x','x','x','employee')",
            "DELETE FROM customer",
            "DROP TABLE organization",
            "ALTER TABLE invoice ADD COLUMN evil INT",
            "CREATE TABLE evil_table (id INT)",
            "WITH x AS (SELECT 1) DELETE FROM user",
            "SELECT 1; DELETE FROM user;",
            "CALL some_stored_proc()",
            "MERGE INTO user USING (SELECT 1) s ON (1=1) WHEN MATCHED THEN DELETE",
        ]
        with self.acc_app.app_context():
            for sql in dangerous_statements:
                with self.subTest(sql=sql):
                    with self.assertRaises(CRMWriteForbiddenError):
                        db.session.execute(text(sql))
                    db.session.rollback()

            # Even without app_context, direct usage of Accounts engine stays guarded.
            acc_engine = db.engine

        with acc_engine.begin() as conn:
            with self.assertRaises(CRMWriteForbiddenError):
                conn.execute(text("UPDATE user SET is_active = 0"))
        acc_engine.dispose()

    def test_accounts_owned_writes_still_succeed_while_crm_is_protected(self):
        with self.acc_app.app_context():
            acc_user = AccUser(full_name="Allowed Acc User", email="acc@example.com")
            db.session.add(acc_user)
            db.session.commit()
            self.assertIsNotNone(acc_user.id)

    def test_coexisting_crm_app_writes_remain_unblocked(self):
        with self.crm_app.app_context():
            c2 = Customer(
                name="Legit CRM Buyer",
                email="legit@example.com",
                phone_number="9123456789",
                organization_id=self.org_id,
                created_by=self.emp_id,
            )
            db.session.add(c2)
            db.session.commit()
            self.assertIsNotNone(c2.id)

            db.session.execute(
                update(Customer).where(Customer.id == c2.id).values(company="Updated by CRM")
            )
            db.session.commit()

    def test_static_boundary_no_raw_dbapi_or_pymysql_in_accounts_runtime(self):
        accounts_root = Path(__file__).resolve().parents[1]
        for py_file in accounts_root.rglob("*.py"):
            if "tests" in py_file.parts or "migrations" in py_file.parts:
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn("pymysql", alias.name)
                elif isinstance(node, ast.ImportFrom):
                    self.assertNotIn("pymysql", node.module or "")
                elif isinstance(node, ast.Attribute):
                    self.assertNotEqual(node.attr, "raw_connection")


if __name__ == "__main__":
    unittest.main()
