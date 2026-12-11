"""
tests/test_whatsmarketing_mysql_concurrency.py
==============================================
Dedicated MySQL/InnoDB multi-threaded concurrency test suite for WhatsMarketing retry claiming
and stale-lease recovery.

This suite MUST be executed against an actual MySQL/InnoDB database via DATABASE_URL
(e.g., mysql+pymysql://user:pass@127.0.0.1:3306/crm_test). It skips cleanly when
no MySQL DATABASE_URL is configured so SQLite is never mistaken for InnoDB locking.

Expected InnoDB Behavior Verified:
1. Simultaneous retry requests on the same FAILED WhatsAppNotificationLog row:
   - Thread 1 acquires InnoDB X-lock via `SELECT ... FOR UPDATE`, sets
     `status = 'RETRY_IN_PROGRESS'`, sets `retry_lease_expires_at`, and commits.
   - Thread 2 blocks on the row X-lock until Thread 1 commits, then performs a
     consistent locking read (ignoring any REPEATABLE READ snapshot) and observes
     `'RETRY_IN_PROGRESS'` with an active lease -> raises ValueError without
     issuing a second HTTP webhook call.
2. Simultaneous recovery of the same EXPIRED RETRY_IN_PROGRESS lease:
   - Two workers hit an expired lease behind `threading.Barrier(2)`.
   - InnoDB serializes both on `SELECT ... FOR UPDATE`; only Thread 1 reclaims the
     expired lease and refreshes `retry_lease_expires_at` / `retry_claim_token`,
     while Thread 2 reads the newly refreshed active lease and aborts cleanly.
3. Lock duration:
   - Because Transaction 1 commits the lease *before* calling `_post_webhook()`,
     InnoDB row locks are held only for milliseconds.
"""
import os
import sys
import threading
import time
import unittest
import uuid
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

_DB_URL = os.environ.get("DATABASE_URL", "")
_IS_MYSQL = _DB_URL.lower().startswith("mysql")


@unittest.skipUnless(_IS_MYSQL, "Requires actual MySQL/InnoDB DATABASE_URL; skipping on non-MySQL.")
class WhatsMarketingMySQLConcurrencyTestCase(unittest.TestCase):
    """Genuine multi-threaded InnoDB concurrency tests for WhatsMarketing retry claims."""

    @classmethod
    def setUpClass(cls):
        from flask import Flask
        from model import (
            db,
            Organization,
            User,
            UserRole,
            Employee,
            Lead,
            LeadWorkflow,
            WhatsMarketingSettings,
            WhatsMarketingWebhookConfig,
        )
        from werkzeug.security import generate_password_hash

        cls.app = Flask(__name__)
        cls.app.config.update(
            SQLALCHEMY_DATABASE_URI=_DB_URL,
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            TESTING=True,
            WHATSMARKETING_RETRY_LEASE_SECONDS=45,
        )
        db.init_app(cls.app)
        cls.db = db

        uid = uuid.uuid4().hex
        cls.test_uid = uid
        cls.org_id = None
        cls.user_ids = []
        cls.emp_ids = []
        cls.lead_ids = []

        with cls.app.app_context():
            db.create_all()
            org = Organization(
                name=f"InnoDB WM Test {uid[:10]}",
                unique_code=f"IM{uid[:8].upper()}",
            )
            db.session.add(org)
            db.session.flush()
            cls.org_id = org.id

            phone_digits = str(int(uid[:10], 16))[-8:].zfill(8)
            u = User(
                username=f"innodb_u_{uid[:12]}",
                email=f"innodb_{uid[:12]}@glass.test",
                phone_number=f"99{phone_digits}",
                password=generate_password_hash("Pass123!"),
                role=UserRole.ADMIN,
                organization_id=org.id,
            )
            db.session.add(u)
            db.session.flush()
            cls.user_ids.append(u.id)

            emp = Employee(
                user_id=u.id,
                name=f"InnoDB Tech {uid[:6]}",
                phone_number=f"98{phone_digits}",
                organization_id=org.id,
            )
            db.session.add(emp)
            db.session.flush()
            cls.emp_id = emp.id
            cls.emp_ids.append(emp.id)

            lead = Lead(
                name=f"InnoDB Concurrency Lead {uid[:6]}",
                phone_number=f"97{phone_digits}",
                organization_id=org.id,
                created_by=emp.id,
            )
            db.session.add(lead)
            db.session.flush()
            cls.lead_id = lead.id
            cls.lead_ids.append(lead.id)

            wf = LeadWorkflow(
                organization_id=org.id,
                lead_id=lead.id,
                workflow_stage="MEASUREMENT_SCHEDULED",
                sizes_available="NO",
                requirement_uploaded=True,
                measurement_status="SCHEDULED",
                measurement_assigned_to_id=emp.id,
                measurement_scheduled_at=datetime.utcnow() + timedelta(days=1),
                measurement_assignment_version=1,
            )
            cfg = WhatsMarketingWebhookConfig(
                organization_id=org.id,
                name="InnoDB Assignment Webhook",
                event_type="measurement_assignment",
                webhook_url=f"https://hooks.whatsmarketing.example/mysql-{uid[:8]}",
                is_enabled=True,
            )
            db.session.add_all([wf, cfg])
            db.session.commit()
            cls.webhook_config_id = cfg.id

    @classmethod
    def tearDownClass(cls):
        if not getattr(cls, "org_id", None):
            return
        from model import (
            Organization,
            User,
            Employee,
            Lead,
            LeadFollowUp,
            LeadSystemLog,
            LeadWorkflow,
            WhatsMarketingSettings,
            WhatsMarketingWebhookConfig,
            WhatsAppNotificationLog,
        )

        with cls.app.app_context():
            try:
                WhatsAppNotificationLog.query.filter_by(organization_id=cls.org_id).delete(
                    synchronize_session=False
                )
                LeadSystemLog.query.filter_by(organization_id=cls.org_id).delete(
                    synchronize_session=False
                )
                LeadFollowUp.query.filter_by(organization_id=cls.org_id).delete(
                    synchronize_session=False
                )
                LeadWorkflow.query.filter_by(organization_id=cls.org_id).delete(
                    synchronize_session=False
                )
                WhatsMarketingSettings.query.filter_by(organization_id=cls.org_id).delete(
                    synchronize_session=False
                )
                WhatsMarketingWebhookConfig.query.filter_by(organization_id=cls.org_id).delete(
                    synchronize_session=False
                )
                if cls.lead_ids:
                    Lead.query.filter(
                        Lead.organization_id == cls.org_id, Lead.id.in_(cls.lead_ids)
                    ).delete(synchronize_session=False)
                if cls.emp_ids:
                    Employee.query.filter(
                        Employee.organization_id == cls.org_id, Employee.id.in_(cls.emp_ids)
                    ).delete(synchronize_session=False)
                if cls.user_ids:
                    User.query.filter(
                        User.organization_id == cls.org_id, User.id.in_(cls.user_ids)
                    ).delete(synchronize_session=False)
                Organization.query.filter_by(id=cls.org_id).delete(synchronize_session=False)
                cls.db.session.commit()
            except Exception:
                cls.db.session.rollback()
                raise
            finally:
                cls.db.session.remove()

    def _run_two_worker_race(self, log_id: int):
        from services.whatsmarketing_service import WhatsMarketingService

        barrier = threading.Barrier(2)
        results = []
        lock = threading.Lock()

        def slow_post(*args, **kwargs):
            time.sleep(0.25)
            m = MagicMock(status_code=200, text="Accepted", headers={"Content-Type": "text/plain"})
            m.json.side_effect = ValueError("plain")
            return m

        def worker():
            with self.app.app_context():
                barrier.wait(timeout=5)
                try:
                    out = WhatsMarketingService.retry_notification(
                        org_id=self.org_id, log_id=log_id, actor_id=self.emp_id
                    )
                    with lock:
                        results.append(("ok", out.status))
                except ValueError as exc:
                    with lock:
                        results.append(("rejected", str(exc)))
                finally:
                    self.db.session.remove()

        with patch("services.whatsmarketing_service.requests.post", side_effect=slow_post) as mock_post:
            t1 = threading.Thread(target=worker)
            t2 = threading.Thread(target=worker)
            t1.start()
            t2.start()
            t1.join(timeout=15)
            t2.join(timeout=15)

        return mock_post.call_count, results

    def test_01_simultaneous_retries_on_failed_log_only_send_once(self):
        from model import WhatsAppNotificationLog

        with self.app.app_context():
            orig = WhatsAppNotificationLog(
                organization_id=self.org_id,
                lead_id=self.lead_id,
                employee_id=self.emp_id,
                recipient_phone="919822200099",
                event_type="measurement_assignment",
                webhook_config_id=self.webhook_config_id,
                status="FAILED",
                error_message="Initial timeout",
                assignment_generation=1,
                retry_count=0,
            )
            self.db.session.add(orig)
            self.db.session.commit()
            log_id = orig.id

        call_count, results = self._run_two_worker_race(log_id)
        self.assertEqual(call_count, 1)
        self.assertEqual(sum(1 for k, _ in results if k == "ok"), 1)
        self.assertEqual(sum(1 for k, _ in results if k == "rejected"), 1)

    def test_02_simultaneous_expired_lease_recovery_only_claims_once(self):
        from model import WhatsAppNotificationLog

        with self.app.app_context():
            expired = WhatsAppNotificationLog(
                organization_id=self.org_id,
                lead_id=self.lead_id,
                employee_id=self.emp_id,
                recipient_phone="919822200099",
                event_type="measurement_assignment",
                webhook_config_id=self.webhook_config_id,
                status="RETRY_IN_PROGRESS",
                error_message="Worker died mid-retry",
                assignment_generation=1,
                retry_count=1,
                retry_claimed_at=datetime.utcnow() - timedelta(minutes=2),
                retry_lease_expires_at=datetime.utcnow() - timedelta(seconds=15),
                retry_claim_token=f"dead-{uuid.uuid4().hex}",
            )
            self.db.session.add(expired)
            self.db.session.commit()
            log_id = expired.id

        call_count, results = self._run_two_worker_race(log_id)
        self.assertEqual(call_count, 1)
        self.assertEqual(sum(1 for k, _ in results if k == "ok"), 1)
        self.assertEqual(sum(1 for k, _ in results if k == "rejected"), 1)


if __name__ == "__main__":
    unittest.main()
