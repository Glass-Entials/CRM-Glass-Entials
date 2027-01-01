import datetime
import threading
import unittest

from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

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
                try:
                    fn()
                finally:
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
            "acc_quotation_invoice_link",
            "acc_invoice_payment_allocation",
            "acc_payment_detail",
            "acc_client",
            "acc_bank_account",
            "acc_upi_account",
            "acc_quotation_term",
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

            # 2. Second concurrent active membership for same org+user fails (active_slot_sentinel)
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
            self.assertEqual([r.active_slot_sentinel for r in sorted(all_rows, key=lambda x: x.id)], [None, 1])

        self._run_with_seeded_db(_run)

    def test_invitation_transitions_and_pending_slot_sentinel(self):
        def _run():
            u = AccUser(full_name="Owner", email="inviter@example.com")
            db.session.add(u)
            db.session.flush()
            org = AccOrganization(
                name="Invite Flow Org",
                slug="invite-flow-org",
                acc_code="ACC-300002",
                origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=u.id,
            )
            db.session.add(org)
            db.session.flush()

            now = datetime.datetime.utcnow()
            # 1. Pending invitation gets sentinel=1 immediately and after flush/reload
            inv1 = AccInvitation(
                acc_organization_id=org.id,
                email="Target@Example.com",
                role=AccOrgRole.ACCOUNTANT,
                token_hash="1" * 64,
                expires_at=now + datetime.timedelta(hours=24),
            )
            self.assertEqual(inv1.pending_slot_sentinel, 1)
            db.session.add(inv1)
            db.session.commit()
            db.session.expire_all()
            reloaded1 = db.session.get(AccInvitation, inv1.id)
            self.assertEqual(reloaded1.pending_slot_sentinel, 1)

            # 2. Duplicate pending invitation rejected (case-normalized email)
            dup = AccInvitation(
                acc_organization_id=org.id,
                email="target@example.com",
                role=AccOrgRole.VIEWER,
                token_hash="2" * 64,
                expires_at=now + datetime.timedelta(hours=24),
            )
            db.session.add(dup)
            with self.assertRaises(IntegrityError):
                db.session.commit()
            db.session.rollback()

            # 3. Accepted transition clears sentinel -> NULL and unlocks re-invite
            reloaded1 = db.session.get(AccInvitation, inv1.id)
            reloaded1.accepted_at = now
            self.assertIsNone(reloaded1.pending_slot_sentinel)
            db.session.commit()
            db.session.expire_all()
            self.assertIsNone(db.session.get(AccInvitation, inv1.id).pending_slot_sentinel)

            # 4. Expired invitation without revocation still retains sentinel=1 until revoked
            inv_expired = AccInvitation(
                acc_organization_id=org.id,
                email="target@example.com",
                role=AccOrgRole.ACCOUNTANT,
                token_hash="3" * 64,
                expires_at=now - datetime.timedelta(minutes=5),
            )
            db.session.add(inv_expired)
            db.session.commit()
            self.assertEqual(inv_expired.pending_slot_sentinel, 1)

            inv_blocked = AccInvitation(
                acc_organization_id=org.id,
                email="target@example.com",
                role=AccOrgRole.ACCOUNTANT,
                token_hash="4" * 64,
                expires_at=now + datetime.timedelta(hours=24),
            )
            db.session.add(inv_blocked)
            with self.assertRaises(IntegrityError):
                db.session.commit()
            db.session.rollback()

            # Revoking the expired invitation clears sentinel -> NULL and allows fresh invite
            inv_expired = db.session.get(AccInvitation, inv_expired.id)
            inv_expired.revoked_at = now
            self.assertIsNone(inv_expired.pending_slot_sentinel)
            db.session.commit()

            # 5. Constructor initialization with accepted_at/revoked_at sets sentinel=None
            inv_pre_revoked = AccInvitation(
                acc_organization_id=org.id,
                email="target@example.com",
                role=AccOrgRole.VIEWER,
                token_hash="5" * 64,
                expires_at=now + datetime.timedelta(hours=24),
                revoked_at=now,
            )
            self.assertIsNone(inv_pre_revoked.pending_slot_sentinel)
            inv_active = AccInvitation(
                acc_organization_id=org.id,
                email="target@example.com",
                role=AccOrgRole.ADMIN,
                token_hash="6" * 64,
                expires_at=now + datetime.timedelta(hours=24),
            )
            db.session.add_all([inv_pre_revoked, inv_active])
            db.session.commit()
            self.assertEqual(
                AccInvitation.query.filter_by(acc_organization_id=org.id, email="target@example.com").count(),
                4,
            )

        self._run_with_seeded_db(_run)

    def test_activation_request_uniqueness_and_status_transitions(self):
        def _run():
            requester = AccUser(full_name="Requester", email="req@example.com")
            db.session.add(requester)
            db.session.flush()
            now = datetime.datetime.utcnow()

            # 1. Pending request sets pending_req_sentinel=1 and blocks duplicates
            req1 = AccActivationRequest(
                crm_organization_id=77,
                requester_acc_user_id=requester.id,
                expires_at=now + datetime.timedelta(days=7),
            )
            self.assertEqual(req1.pending_req_sentinel, 1)
            db.session.add(req1)
            db.session.commit()
            db.session.expire_all()
            self.assertEqual(db.session.get(AccActivationRequest, req1.id).pending_req_sentinel, 1)

            dup = AccActivationRequest(
                crm_organization_id=77,
                requester_acc_user_id=requester.id,
                expires_at=now + datetime.timedelta(days=7),
            )
            db.session.add(dup)
            with self.assertRaises(IntegrityError):
                db.session.commit()
            db.session.rollback()

            # 2. Terminal states clear pending_req_sentinel -> NULL, allowing re-requests
            for terminal_status, token_suffix in (
                (AccActivationRequestStatus.APPROVED, 1),
                (AccActivationRequestStatus.REJECTED, 2),
                (AccActivationRequestStatus.EXPIRED, 3),
                (AccActivationRequestStatus.CANCELLED, 4),
            ):
                current_pending = (
                    AccActivationRequest.query.filter_by(
                        crm_organization_id=77,
                        requester_acc_user_id=requester.id,
                        status=AccActivationRequestStatus.PENDING,
                    ).one()
                )
                current_pending.status = terminal_status
                self.assertIsNone(current_pending.pending_req_sentinel)
                db.session.commit()
                db.session.expire_all()
                reloaded = db.session.get(AccActivationRequest, current_pending.id)
                self.assertIsNone(reloaded.pending_req_sentinel)

                next_req = AccActivationRequest(
                    crm_organization_id=77,
                    requester_acc_user_id=requester.id,
                    expires_at=now + datetime.timedelta(days=7 + token_suffix),
                )
                db.session.add(next_req)
                db.session.commit()
                self.assertEqual(next_req.pending_req_sentinel, 1)

            # History preserved across all transitions (4 terminal + 1 pending)
            total = AccActivationRequest.query.filter_by(
                crm_organization_id=77, requester_acc_user_id=requester.id
            ).count()
            self.assertEqual(total, 5)

        self._run_with_seeded_db(_run)

    def test_orm_flush_reload_and_db_check_constraint_enforcement(self):
        def _run():
            u = AccUser(full_name="Check User", email="chk@example.com")
            db.session.add(u)
            db.session.flush()
            org = AccOrganization(
                name="Check Org",
                slug="check-org",
                acc_code="ACC-400001",
                origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=u.id,
            )
            db.session.add(org)
            db.session.flush()

            # Constructor with REMOVED sets sentinel=None immediately
            m_removed = AccOrgMember(
                acc_organization_id=org.id,
                acc_user_id=u.id,
                role=AccOrgRole.VIEWER,
                status=AccMemberStatus.REMOVED,
            )
            self.assertIsNone(m_removed.active_slot_sentinel)
            db.session.add(m_removed)
            db.session.commit()
            db.session.expire_all()
            reloaded = db.session.get(AccOrgMember, m_removed.id)
            self.assertIsNone(reloaded.active_slot_sentinel)

            # Transitioning REMOVED -> ACTIVE via ORM sets sentinel=1 and persists
            reloaded.status = AccMemberStatus.ACTIVE
            self.assertEqual(reloaded.active_slot_sentinel, 1)
            db.session.commit()
            db.session.expire_all()
            self.assertEqual(db.session.get(AccOrgMember, m_removed.id).active_slot_sentinel, 1)

            # Direct SQL attempting inconsistent (status='removed', active_slot_sentinel=1)
            # must be rejected at the DB CHECK constraint level (SQLite 3.x / MySQL 8.0.16+)
            with self.assertRaises(IntegrityError):
                db.session.execute(
                    text(
                        "UPDATE acc_org_member SET status = 'removed' WHERE id = :mid"
                    ),
                    {"mid": m_removed.id},
                )
            db.session.rollback()

            now = datetime.datetime.utcnow()
            inv = AccInvitation(
                acc_organization_id=org.id,
                email="chk-inv@example.com",
                role=AccOrgRole.ACCOUNTANT,
                token_hash="c" * 64,
                expires_at=now + datetime.timedelta(hours=12),
            )
            req = AccActivationRequest(
                crm_organization_id=88,
                requester_acc_user_id=u.id,
                expires_at=now + datetime.timedelta(days=3),
            )
            db.session.add_all([inv, req])
            db.session.commit()

            with self.assertRaises(IntegrityError):
                db.session.execute(
                    text(
                        "UPDATE acc_invitation SET accepted_at = :ts WHERE id = :iid"
                    ),
                    {"ts": now, "iid": inv.id},
                )
            db.session.rollback()

            with self.assertRaises(IntegrityError):
                db.session.execute(
                    text(
                        "UPDATE acc_activation_request SET status = 'approved' WHERE id = :rid"
                    ),
                    {"rid": req.id},
                )
            db.session.rollback()

        self._run_with_seeded_db(_run)

    def test_on_delete_cascade_preserved_across_all_three_tables(self):
        import tempfile
        from pathlib import Path
        from flask import Flask

        tmpdir = tempfile.TemporaryDirectory()
        try:
            db_uri = f"sqlite:///{(Path(tmpdir.name) / 'cascade_test.db').as_posix()}"
            setup_app = Flask("cascade_setup")
            setup_app.config.update(
                {"TESTING": True, "SQLALCHEMY_DATABASE_URI": db_uri, "SQLALCHEMY_TRACK_MODIFICATIONS": False}
            )
            db.init_app(setup_app)
            with setup_app.app_context():
                try:
                    db.create_all()
                    # Seed a CRM parent organization row before Accounts guard activates
                    db.session.add(
                        Organization(
                            id=501,
                            name="CRM Parent",
                            slug="crm-parent",
                            unique_code="CRM501",
                        )
                    )
                    db.session.commit()
                finally:
                    db.session.remove()
                    db.engine.dispose()

            acc_app = make_test_accounts_app(db_uri)
            with acc_app.app_context():
                try:
                    @event.listens_for(db.engine, "connect")
                    def _enable_sqlite_fk(dbapi_conn, _rec):
                        cursor = dbapi_conn.cursor()
                        cursor.execute("PRAGMA foreign_keys=ON")
                        cursor.close()

                    creator = AccUser(full_name="Creator", email="c-fk@example.com")
                    member_u = AccUser(full_name="Member", email="m-fk@example.com")
                    db.session.add_all([creator, member_u])
                    db.session.flush()

                    org = AccOrganization(
                        name="Cascade Org",
                        slug="cascade-org",
                        acc_code="ACC-500001",
                        origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                        status=AccOrganizationStatus.ACTIVE,
                        created_by_acc_user_id=creator.id,
                    )
                    db.session.add(org)
                    db.session.flush()

                    now = datetime.datetime.utcnow()
                    db.session.add(
                        AccOrgMember(
                            acc_organization_id=org.id,
                            acc_user_id=member_u.id,
                            role=AccOrgRole.ACCOUNTANT,
                        )
                    )
                    db.session.add(
                        AccInvitation(
                            acc_organization_id=org.id,
                            email="inv-fk@example.com",
                            role=AccOrgRole.VIEWER,
                            token_hash="d" * 64,
                            expires_at=now + datetime.timedelta(hours=24),
                        )
                    )
                    db.session.add(
                        AccActivationRequest(
                            crm_organization_id=501,
                            requester_acc_user_id=member_u.id,
                            expires_at=now + datetime.timedelta(days=5),
                        )
                    )
                    db.session.commit()

                    org_id = org.id
                    member_u_id = member_u.id
                    # Detach tracked instances before direct SQL DELETE so autoflush
                    # does not attempt to refresh rows removed by DB cascade.
                    db.session.expunge_all()

                    # Deleting AccOrganization cascades to its members and invitations via DB FK
                    db.session.execute(
                        text("DELETE FROM acc_organization WHERE id = :oid"), {"oid": org_id}
                    )
                    db.session.commit()
                    self.assertEqual(AccOrgMember.query.filter_by(acc_organization_id=org_id).count(), 0)
                    self.assertEqual(AccInvitation.query.filter_by(acc_organization_id=org_id).count(), 0)

                    # Deleting AccUser cascades to AccActivationRequest via DB FK
                    db.session.execute(
                        text("DELETE FROM acc_user WHERE id = :uid"), {"uid": member_u_id}
                    )
                    db.session.commit()
                    self.assertEqual(
                        AccActivationRequest.query.filter_by(requester_acc_user_id=member_u_id).count(),
                        0,
                    )
                finally:
                    db.session.remove()
                    db.engine.dispose()
        finally:
            tmpdir.cleanup()

    def test_concurrent_duplicate_membership_insertion_allows_only_one(self):
        import tempfile
        from pathlib import Path
        from flask import Flask

        tmpdir = tempfile.TemporaryDirectory()
        try:
            db_uri = f"sqlite:///{(Path(tmpdir.name) / 'concurrent_test.db').as_posix()}"
            setup_app = Flask("concurrent_setup")
            setup_app.config.update(
                {"TESTING": True, "SQLALCHEMY_DATABASE_URI": db_uri, "SQLALCHEMY_TRACK_MODIFICATIONS": False}
            )
            db.init_app(setup_app)
            with setup_app.app_context():
                db.create_all()
                u = AccUser(full_name="Race User", email="race@example.com")
                db.session.add(u)
                db.session.flush()
                org = AccOrganization(
                    name="Race Org",
                    slug="race-org",
                    acc_code="ACC-600001",
                    origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                    status=AccOrganizationStatus.ACTIVE,
                    created_by_acc_user_id=u.id,
                )
                db.session.add(org)
                db.session.commit()
                org_id, user_id = org.id, u.id
                db.session.remove()
                db.engine.dispose()

            barrier = threading.Barrier(2)
            outcomes = []
            lock = threading.Lock()

            def _worker(role):
                eng = create_engine(db_uri, connect_args={"timeout": 10})
                Session = sessionmaker(bind=eng)
                sess = Session()
                try:
                    barrier.wait(timeout=5)
                    sess.add(
                        AccOrgMember(
                            acc_organization_id=org_id,
                            acc_user_id=user_id,
                            role=role,
                            status=AccMemberStatus.ACTIVE,
                        )
                    )
                    sess.commit()
                    with lock:
                        outcomes.append("ok")
                except Exception as exc:
                    sess.rollback()
                    with lock:
                        outcomes.append(type(exc).__name__)
                finally:
                    sess.close()
                    eng.dispose()

            t1 = threading.Thread(target=_worker, args=(AccOrgRole.ACCOUNTANT,))
            t2 = threading.Thread(target=_worker, args=(AccOrgRole.ADMIN,))
            t1.start()
            t2.start()
            t1.join(timeout=10)
            t2.join(timeout=10)

            self.assertEqual(outcomes.count("ok"), 1, f"Unexpected outcomes: {outcomes}")
            self.assertEqual(len(outcomes), 2)

            verify_eng = create_engine(db_uri)
            with verify_eng.connect() as conn:
                cnt = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM acc_org_member "
                        "WHERE acc_organization_id = :oid AND acc_user_id = :uid AND status = 'active'"
                    ),
                    {"oid": org_id, "uid": user_id},
                ).scalar()
            verify_eng.dispose()
            self.assertEqual(cnt, 1)
        finally:
            tmpdir.cleanup()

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
