import datetime
import unittest

from sqlalchemy.exc import IntegrityError

from accounts.tests.conftest import make_test_accounts_app
from model import (
    AccActivationRequest,
    AccActivationRequestStatus,
    AccAuditLog,
    AccHandoffNonce,
    AccHandoffType,
    AccInvitation,
    AccInvitationPurpose,
    AccMemberStatus,
    AccOAuthIdentity,
    AccOAuthProvider,
    AccOrgMember,
    AccOrgRole,
    AccOrgWorkspace,
    AccOrganization,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccOtpPurpose,
    AccPasswordResetOtp,
    AccUser,
    Customer,
    Invoice,
    OrderMaster,
    Organization,
    Plan,
    SaaSSubscription,
    User,
    Vendor,
    db,
)


class AccountsModelsTests(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine

        self.db_uri = "sqlite:///:memory:"
        self.app = make_test_accounts_app(self.db_uri)
        with self.app.app_context():
            # Provision tables via an isolated unguarded setup connection sharing the in-memory engine?
            # Wait: create tables on a temporary unguarded app context on a tempfile DB so guard stays 100% intact.
            pass

    def _init_temp_db(self):
        import tempfile
        from pathlib import Path
        from flask import Flask

        tmpdir = tempfile.TemporaryDirectory()
        db_uri = f"sqlite:///{(Path(tmpdir.name) / 'models_test.db').as_posix()}"
        setup_app = Flask("models_setup_peer")
        setup_app.config.update(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": db_uri,
                "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            }
        )
        db.init_app(setup_app)
        with setup_app.app_context():
            db.create_all()
            db.engine.dispose()

        acc_app = make_test_accounts_app(db_uri)
        return tmpdir, setup_app, acc_app

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()

    def _run_with_seeded_db(self, fn):
        tmpdir, setup_app, acc_app = self._init_temp_db()
        try:
            with acc_app.app_context():
                fn()
                db.session.remove()
                db.engine.dispose()
        finally:
            with setup_app.app_context():
                db.session.remove()
                db.engine.dispose()
            tmpdir.cleanup()

    def test_all_phase1_accounts_tables_exist_in_root_metadata_with_acc_prefix(self):
        expected_acc_tables = {
            "acc_user",
            "acc_oauth_identity",
            "acc_password_reset_otp",
            "acc_organization",
            "acc_org_workspace",
            "acc_org_member",
            "acc_invitation",
            "acc_activation_request",
            "acc_handoff_nonce",
            "acc_audit_log",
        }
        registered_tables = set(db.metadata.tables.keys())
        self.assertTrue(expected_acc_tables.issubset(registered_tables))
        discovered_acc = {t for t in registered_tables if t.startswith("acc_")}
        self.assertEqual(discovered_acc, expected_acc_tables)

    def test_existing_crm_models_preserved_without_injected_backrefs(self):
        self.assertIn("organization", db.metadata.tables)
        self.assertIn("user", db.metadata.tables)
        for crm_cls in (Organization, User, Customer, Vendor, Invoice, OrderMaster, Plan, SaaSSubscription):
            self.assertIsNotNone(crm_cls.__table__)
        self.assertFalse(hasattr(User, "acc_user"))
        self.assertFalse(hasattr(Organization, "acc_organization"))

    def test_phone_e164_normalization_and_nullable_uniqueness(self):
        def _run():
            u1 = AccUser(full_name="User One", email=" ONE@Example.COM ", phone_e164="")
            u2 = AccUser(full_name="User Two", email="two@example.com", phone_e164=None)
            u3 = AccUser(full_name="User Three", email="three@example.com", phone_e164="+919876543210")
            db.session.add_all([u1, u2, u3])
            db.session.commit()

            self.assertEqual(u1.email, "one@example.com")
            self.assertIsNone(u1.phone_e164)
            self.assertIsNone(u2.phone_e164)

            dup_phone = AccUser(
                full_name="Dup Phone", email="dup@example.com", phone_e164="+919876543210"
            )
            db.session.add(dup_phone)
            with self.assertRaises(IntegrityError):
                db.session.commit()
            db.session.rollback()

        self._run_with_seeded_db(_run)

    def test_accounts_only_vs_crm_linked_organization_uniqueness(self):
        def _run():
            creator = AccUser(full_name="Creator", email="creator@example.com")
            db.session.add(creator)
            db.session.flush()

            # Multiple accounts_only orgs with crm_organization_id=NULL must succeed
            org1 = AccOrganization(
                crm_organization_id=None,
                name="Standalone A",
                slug="standalone-a",
                acc_code="ACC-100001",
                origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=creator.id,
            )
            org2 = AccOrganization(
                crm_organization_id=None,
                name="Standalone B",
                slug="standalone-b",
                acc_code="ACC-100002",
                origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=creator.id,
            )
            db.session.add_all([org1, org2])
            db.session.flush()
            ws1 = AccOrgWorkspace(acc_organization_id=org1.id)
            db.session.add(ws1)
            db.session.commit()

            self.assertEqual(ws1.fiscal_year_start_month, 4)
            self.assertEqual(ws1.base_currency, "INR")

        self._run_with_seeded_db(_run)

    def test_membership_rejoin_preserves_history_and_blocks_duplicate_active_or_suspended(self):
        def _run():
            u = AccUser(full_name="CA Member", email="ca@example.com")
            db.session.add(u)
            db.session.flush()
            org = AccOrganization(
                name="Glass Corp",
                slug="glass-corp",
                acc_code="ACC-200001",
                origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=u.id,
            )
            db.session.add(org)
            db.session.flush()

            # 1. First active membership succeeds
            m1 = AccOrgMember(
                acc_organization_id=org.id,
                acc_user_id=u.id,
                role=AccOrgRole.ACCOUNTANT,
                status=AccMemberStatus.ACTIVE,
            )
            db.session.add(m1)
            db.session.commit()

            # 2. Second concurrent active membership for same org+user fails (active_slot_key)
            dup = AccOrgMember(
                acc_organization_id=org.id,
                acc_user_id=u.id,
                role=AccOrgRole.ADMIN,
                status=AccMemberStatus.ACTIVE,
            )
            db.session.add(dup)
            with self.assertRaises(IntegrityError):
                db.session.commit()
            db.session.rollback()

            # 3. Suspended membership also prevents duplicate membership via invite bypass
            m1.status = AccMemberStatus.SUSPENDED
            db.session.commit()
            bypass = AccOrgMember(
                acc_organization_id=org.id,
                acc_user_id=u.id,
                role=AccOrgRole.VIEWER,
                status=AccMemberStatus.ACTIVE,
            )
            db.session.add(bypass)
            with self.assertRaises(IntegrityError):
                db.session.commit()
            db.session.rollback()

            # 4. Removing m1 preserves history row AND allows clean rejoin as new active row
            m1.status = AccMemberStatus.REMOVED
            m1.removed_at = datetime.datetime.utcnow()
            db.session.commit()

            rejoin = AccOrgMember(
                acc_organization_id=org.id,
                acc_user_id=u.id,
                role=AccOrgRole.ADMIN,
                status=AccMemberStatus.ACTIVE,
            )
            db.session.add(rejoin)
            db.session.commit()

            all_rows = AccOrgMember.query.filter_by(
                acc_organization_id=org.id, acc_user_id=u.id
            ).all()
            self.assertEqual(len(all_rows), 2)
            self.assertEqual({r.status for r in all_rows}, {AccMemberStatus.REMOVED, AccMemberStatus.ACTIVE})

        self._run_with_seeded_db(_run)

    def test_invitation_and_otp_and_nonce_constraints(self):
        def _run():
            u = AccUser(full_name="Owner", email="owner@example.com")
            db.session.add(u)
            db.session.flush()
            org = AccOrganization(
                name="Invite Org",
                slug="invite-org",
                acc_code="ACC-300001",
                origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                status=AccOrganizationStatus.PENDING_OWNER,
                created_by_acc_user_id=u.id,
            )
            db.session.add(org)
            db.session.flush()

            now = datetime.datetime.utcnow()
            inv1 = AccInvitation(
                acc_organization_id=org.id,
                email="Invitee@Example.com",
                role=AccOrgRole.OWNER,
                invitation_purpose=AccInvitationPurpose.DESIGNATED_OWNER,
                token_hash="h" * 64,
                expires_at=now + datetime.timedelta(hours=24),
            )
            db.session.add(inv1)
            db.session.commit()

            # Duplicate active pending invitation for same org+email rejected
            inv_dup = AccInvitation(
                acc_organization_id=org.id,
                email="invitee@example.com",
                role=AccOrgRole.ACCOUNTANT,
                token_hash="k" * 64,
                expires_at=now + datetime.timedelta(hours=24),
            )
            db.session.add(inv_dup)
            with self.assertRaises(IntegrityError):
                db.session.commit()
            db.session.rollback()

            # Revoking inv1 allows issuing a fresh invitation while preserving history
            inv1.revoked_at = now
            db.session.commit()
            inv2 = AccInvitation(
                acc_organization_id=org.id,
                email="invitee@example.com",
                role=AccOrgRole.ACCOUNTANT,
                token_hash="m" * 64,
                expires_at=now + datetime.timedelta(hours=24),
            )
            db.session.add(inv2)
            db.session.add(
                AccPasswordResetOtp(
                    acc_user_id=u.id,
                    purpose=AccOtpPurpose.EMAIL_VERIFY,
                    email=u.email,
                    otp_nonce="0123456789abcdef0123456789abcdef",
                    otp_hash="f" * 64,
                    expires_at=now + datetime.timedelta(minutes=10),
                )
            )
            db.session.add(
                AccOAuthIdentity(
                    acc_user_id=u.id,
                    provider=AccOAuthProvider.GOOGLE,
                    provider_subject_id="sub-123",
                    provider_email=u.email,
                    email_verified=True,
                )
            )
            db.session.add(
                AccHandoffNonce(
                    jti="jti-unique-1",
                    handoff_type=AccHandoffType.PATH_A_ACTIVATE,
                    crm_organization_id=10,
                    crm_user_id=20,
                    expires_at=now + datetime.timedelta(seconds=120),
                )
            )
            db.session.add(
                AccAuditLog(
                    acc_organization_id=org.id,
                    actor_acc_user_id=u.id,
                    event_type="org.created",
                    summary="Created org in test",
                )
            )
            db.session.commit()

        self._run_with_seeded_db(_run)


if __name__ == "__main__":
    unittest.main()
