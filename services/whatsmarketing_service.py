"""
services/whatsmarketing_service.py
Multi-tenant WhatsMarketing webhook integration service for technician measurement dispatch.
"""
import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import requests
from flask import current_app, has_app_context
from sqlalchemy.exc import OperationalError, ProgrammingError

from model import (
    db,
    Employee,
    Lead,
    LeadWorkflow,
    WhatsMarketingSettings,
    WhatsAppNotificationLog,
)
from utils.lead_log import log_lead_event

logger = logging.getLogger(__name__)


class WhatsMarketingService:
    """Manages per-organization WhatsMarketing webhook config, payload formatting, dispatch, and retries."""

    CONNECT_TIMEOUT_SECONDS = 5.0
    READ_TIMEOUT_SECONDS = 12.0
    DUPLICATE_COOLDOWN_MINUTES = 5
    LEASE_SAFETY_MARGIN_SECONDS = 10
    DEFAULT_RETRY_LEASE_SECONDS = 45

    @classmethod
    def min_safe_retry_lease_seconds(cls) -> int:
        """
        Minimum safe lease = max bounded HTTP timeout (connect + read = 17s) + 10s safety margin = 27s.
        Because requests.post enforces finite connect & read timeouts, a normally functioning HTTP request
        completes well before min_safe_retry_lease_seconds, making background lease renewal unnecessary
        (and avoiding keeping truly dead workers alive).
        """
        return int(cls.CONNECT_TIMEOUT_SECONDS + cls.READ_TIMEOUT_SECONDS) + cls.LEASE_SAFETY_MARGIN_SECONDS

    @classmethod
    def get_retry_lease_seconds(cls) -> int:
        """Return validated retry lease timeout in seconds (enforces >= min_safe_retry_lease_seconds)."""
        min_safe = cls.min_safe_retry_lease_seconds()
        raw = None
        if has_app_context():
            raw = current_app.config.get("WHATSMARKETING_RETRY_LEASE_SECONDS")
        if raw is None:
            raw = os.environ.get("WHATSMARKETING_RETRY_LEASE_SECONDS")
        if raw is not None:
            try:
                parsed = int(raw)
                if parsed < min_safe:
                    logger.warning(
                        "WHATSMARKETING_RETRY_LEASE_SECONDS=%s is below safe minimum (%ss); clamping to %ss.",
                        parsed,
                        min_safe,
                        min_safe,
                    )
                    return min_safe
                return parsed
            except (TypeError, ValueError):
                logger.warning(
                    "Invalid WHATSMARKETING_RETRY_LEASE_SECONDS=%r; using default %ss.",
                    raw,
                    cls.DEFAULT_RETRY_LEASE_SECONDS,
                )
        return max(cls.DEFAULT_RETRY_LEASE_SECONDS, min_safe)

    @classmethod
    def get_settings(cls, org_id: int) -> Optional[WhatsMarketingSettings]:
        if not org_id:
            return None
        try:
            return WhatsMarketingSettings.query.filter_by(organization_id=org_id).first()
        except (OperationalError, ProgrammingError):
            return None

    @classmethod
    def get_safe_settings_view(cls, org_id: int) -> Dict[str, Any]:
        """Return safe non-sensitive settings metadata for UI rendering without exposing raw webhook URL."""
        cfg = cls.get_settings(org_id)
        if not cfg:
            return {
                "is_enabled": False,
                "has_webhook_url": False,
                "masked_hint": "",
                "updated_at_display": None,
            }
        return {
            "is_enabled": bool(cfg.is_enabled),
            "has_webhook_url": cfg.has_webhook_url,
            "masked_hint": cfg.masked_webhook_hint(),
            "updated_at_display": (
                cfg.updated_at.strftime("%d %b %Y, %I:%M %p") if cfg.updated_at else None
            ),
        }

    @classmethod
    def validate_webhook_url(cls, url: str) -> str:
        clean = (url or "").strip()
        parsed = urlparse(clean)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Webhook URL must be a valid http:// or https:// URL.")
        return clean

    @classmethod
    def save_settings(
        cls,
        org_id: int,
        webhook_url_input: Optional[str],
        is_enabled: bool,
        actor_id: Optional[int] = None,
    ) -> WhatsMarketingSettings:
        cfg = WhatsMarketingSettings.query.filter_by(organization_id=org_id).first()
        if cfg is None:
            cfg = WhatsMarketingSettings(organization_id=org_id, is_enabled=False)
            db.session.add(cfg)

        raw_input = (webhook_url_input or "").strip()
        if raw_input:
            cfg.webhook_url = cls.validate_webhook_url(raw_input)

        if is_enabled and not (cfg.webhook_url or "").strip():
            raise ValueError("Please enter a valid WhatsMarketing webhook URL before enabling.")

        cfg.is_enabled = bool(is_enabled)
        cfg.updated_by_id = actor_id
        cfg.updated_at = datetime.utcnow()
        return cfg

    @staticmethod
    def normalize_phone(raw_phone: Optional[str], default_country_code: str = "91") -> str:
        """Normalize phone number into digits suitable for WhatsApp (prefixes 91 for 10-digit numbers)."""
        digits = re.sub(r"\D", "", raw_phone or "")
        if not digits:
            return ""
        if len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        if len(digits) == 10:
            return f"{default_country_code}{digits}"
        if len(digits) < 10:
            return ""
        return digits

    @classmethod
    def build_measurement_payload(
        cls,
        lead: Lead,
        wf: LeadWorkflow,
        assignee: Optional[Employee],
        coordinator: Optional[Employee] = None,
    ) -> Dict[str, str]:
        """Build exact flat JSON payload required by WhatsMarketing custom variables."""
        year = lead.created_at.year if lead.created_at else datetime.utcnow().year
        lead_code = f"GLS-LEAD-{year}-{lead.id:05d}"

        tech_raw_phone = ""
        tech_name = ""
        if assignee:
            tech_name = (assignee.name or "").strip()
            tech_raw_phone = assignee.phone_number or (assignee.user.phone_number if assignee.user else "")

        coord = coordinator or lead.assignee
        coord_raw_phone = ""
        if coord:
            coord_raw_phone = coord.phone_number or (coord.user.phone_number if coord.user else "")

        sched_dt = wf.measurement_scheduled_at
        meas_date = sched_dt.strftime("%d %b %Y") if sched_dt else "TBD"
        meas_time = sched_dt.strftime("%I:%M %p") if sched_dt else "TBD"

        fallback_addr = ", ".join(
            [p.strip() for p in (lead.address, lead.city, lead.state, lead.pincode) if p and p.strip()]
        )
        site_address = (wf.measurement_site_address or "").strip() or fallback_addr or "-"
        requirements = (wf.requirement_summary or lead.notes or "").strip() or "-"
        instructions = (wf.measurement_remarks or "").strip() or "-"

        return {
            "technicianphone": cls.normalize_phone(tech_raw_phone),
            "technicianname": tech_name or "Technician",
            "leadid": lead_code,
            "customername": (lead.name or "").strip() or "-",
            "customerphone": cls.normalize_phone(lead.phone_number) or (lead.phone_number or "").strip(),
            "measurementdate": meas_date,
            "measurementtime": meas_time,
            "siteaddress": site_address,
            "requirements": requirements,
            "instructions": instructions,
            "coordinatorphone": cls.normalize_phone(coord_raw_phone) or (coord_raw_phone or "").strip(),
        }

    @classmethod
    def _has_recent_duplicate(
        cls,
        org_id: int,
        lead_id: int,
        employee_id: Optional[int],
        payload_serialized: str,
        assignment_generation: Optional[int] = None,
    ) -> bool:
        """
        Suppress duplicate sends only when the latest notification for this lead
        matches the same assignment generation, employee, SENT status, and payload.
        """
        cutoff = datetime.utcnow() - timedelta(minutes=cls.DUPLICATE_COOLDOWN_MINUTES)
        try:
            latest = (
                WhatsAppNotificationLog.query.filter_by(
                    organization_id=org_id,
                    lead_id=lead_id,
                )
                .order_by(WhatsAppNotificationLog.id.desc())
                .first()
            )
            if not latest:
                return False
            gen_matches = (
                assignment_generation is None
                or (latest.assignment_generation or 0) == assignment_generation
            )
            return (
                gen_matches
                and latest.employee_id == employee_id
                and latest.status == "SENT"
                and latest.payload_json == payload_serialized
                and latest.created_at is not None
                and latest.created_at >= cutoff
            )
        except (OperationalError, ProgrammingError):
            return False

    @classmethod
    def _post_webhook(cls, webhook_url: str, payload: Dict[str, str]) -> Dict[str, Any]:
        """Execute POST webhook call with strict timeouts and response inspection."""
        try:
            resp = requests.post(
                webhook_url,
                json=payload,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=(cls.CONNECT_TIMEOUT_SECONDS, cls.READ_TIMEOUT_SECONDS),
            )
        except requests.exceptions.Timeout:
            return {
                "ok": False,
                "timed_out": True,
                "http_status": None,
                "response_body": None,
                "error_message": "WhatsMarketing webhook timed out while waiting for response.",
            }
        except requests.exceptions.ConnectionError:
            return {
                "ok": False,
                "http_status": None,
                "response_body": None,
                "error_message": "Connection error while contacting WhatsMarketing webhook.",
            }
        except requests.exceptions.RequestException as exc:
            return {
                "ok": False,
                "http_status": None,
                "response_body": None,
                "error_message": f"HTTP request error: {type(exc).__name__}",
            }
        except Exception as exc:
            return {
                "ok": False,
                "http_status": None,
                "response_body": None,
                "error_message": f"Unexpected transport error: {type(exc).__name__}",
            }

        raw_text = (getattr(resp, "text", "") or "").strip()[:2000]
        status_code = getattr(resp, "status_code", None)

        if status_code is None or not (200 <= status_code < 300):
            return {
                "ok": False,
                "http_status": status_code,
                "response_body": raw_text,
                "error_message": f"WhatsMarketing returned HTTP {status_code}.",
            }

        headers = getattr(resp, "headers", None) or {}
        content_type = str(headers.get("Content-Type") or headers.get("content-type") or "").lower()
        claims_json = "application/json" in content_type or raw_text.startswith("{") or raw_text.startswith("[")

        if raw_text:
            try:
                parsed = resp.json()
            except (ValueError, TypeError, AttributeError):
                if claims_json:
                    return {
                        "ok": False,
                        "http_status": status_code,
                        "response_body": raw_text,
                        "error_message": "WhatsMarketing returned malformed JSON response.",
                    }
                parsed = None

            if isinstance(parsed, dict):
                status_val = str(parsed.get("status") or "").strip().lower()
                err_val = parsed.get("error") or parsed.get("errors")
                explicit_false = (
                    parsed.get("success") is False
                    or str(parsed.get("success") or "").strip().lower() == "false"
                    or parsed.get("ok") is False
                    or str(parsed.get("ok") or "").strip().lower() == "false"
                    or status_val in ("error", "fail", "failed")
                    or bool(err_val)
                )
                if explicit_false:
                    err_detail = (
                        parsed.get("message")
                        or (err_val if isinstance(err_val, str) else None)
                        or "Webhook returned an error response."
                    )
                    return {
                        "ok": False,
                        "http_status": status_code,
                        "response_body": raw_text,
                        "error_message": str(err_detail)[:500],
                    }

        return {
            "ok": True,
            "http_status": status_code,
            "response_body": raw_text or "OK",
            "error_message": None,
        }

    @classmethod
    def send_measurement_notification(
        cls,
        org_id: int,
        lead: Lead,
        wf: LeadWorkflow,
        event_type: str,
        actor_id: Optional[int] = None,
        retried_from_id: Optional[int] = None,
        previous_retry_count: int = 0,
        skip_duplicate_check: bool = False,
    ) -> Optional[WhatsAppNotificationLog]:
        """
        Dispatch WhatsMarketing measurement notification AFTER transaction commit.
        Never raises exceptions that could disrupt CRM workflow responses.
        """
        if not wf or not wf.measurement_assigned_to_id:
            return None

        settings = cls.get_settings(org_id)
        if not settings or not settings.is_enabled or not settings.has_webhook_url:
            return None

        assignee = Employee.query.filter_by(
            id=wf.measurement_assigned_to_id, organization_id=org_id, is_deleted=False
        ).first()
        if not assignee:
            return None

        coordinator = (
            Employee.query.filter_by(id=actor_id, organization_id=org_id, is_deleted=False).first()
            if actor_id
            else None
        )
        payload = cls.build_measurement_payload(lead, wf, assignee, coordinator=coordinator)
        payload_serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)

        current_gen = getattr(wf, "measurement_assignment_version", None) or 1
        if not skip_duplicate_check and cls._has_recent_duplicate(
            org_id,
            lead.id,
            assignee.id,
            payload_serialized,
            assignment_generation=current_gen,
        ):
            logger.info(
                "Skipping duplicate WhatsMarketing dispatch for lead=%s employee=%s gen=%s",
                lead.id,
                assignee.id,
                current_gen,
            )
            return None

        recipient_phone = payload["technicianphone"]
        result = None
        if not recipient_phone:
            log_entry = WhatsAppNotificationLog(
                organization_id=org_id,
                lead_id=lead.id,
                employee_id=assignee.id,
                recipient_phone="",
                event_type=event_type,
                payload_json=payload_serialized,
                status="FAILED",
                http_status=None,
                response_body=None,
                error_message="Assigned technician has no valid phone number for WhatsApp.",
                assignment_generation=current_gen,
                retry_count=previous_retry_count,
                retried_from_id=retried_from_id,
                created_by_id=actor_id,
                created_at=datetime.utcnow(),
                sent_at=None,
            )
        else:
            result = cls._post_webhook(settings.webhook_url.strip(), payload)
            now_dt = datetime.utcnow()
            log_entry = WhatsAppNotificationLog(
                organization_id=org_id,
                lead_id=lead.id,
                employee_id=assignee.id,
                recipient_phone=recipient_phone,
                event_type=event_type,
                payload_json=payload_serialized,
                status="SENT" if result["ok"] else "FAILED",
                http_status=result["http_status"],
                response_body=result["response_body"],
                error_message=result["error_message"],
                assignment_generation=current_gen,
                retry_count=previous_retry_count,
                retried_from_id=retried_from_id,
                created_by_id=actor_id,
                created_at=now_dt,
                sent_at=now_dt if result["ok"] else None,
            )

        try:
            db.session.add(log_entry)
            if log_entry.status == "SENT":
                log_lead_event(
                    lead.id,
                    "whatsapp_measurement_sent",
                    f"WhatsApp measurement alert sent to {assignee.name}.",
                    "📱",
                    actor_id,
                    org_id,
                )
            else:
                log_lead_event(
                    lead.id,
                    "whatsapp_measurement_failed",
                    f"WhatsApp alert failed for {assignee.name}: {log_entry.error_message}",
                    "⚠️",
                    actor_id,
                    org_id,
                )
            db.session.commit()
        except Exception as commit_exc:
            db.session.rollback()
            logger.exception("Failed persisting WhatsAppNotificationLog for lead=%s", lead.id)
            if result and (result.get("ok") or result.get("timed_out")):
                logger.error(
                    "CRITICAL AUDIT: External WhatsMarketing call for lead=%s emp=%s gen=%s completed (ok=%s http=%s) before log commit failure: %s",
                    lead.id,
                    assignee.id,
                    current_gen,
                    result.get("ok"),
                    result.get("http_status"),
                    type(commit_exc).__name__,
                )
                try:
                    fallback_unknown = WhatsAppNotificationLog(
                        organization_id=org_id,
                        lead_id=lead.id,
                        employee_id=assignee.id,
                        recipient_phone=recipient_phone,
                        event_type=event_type,
                        payload_json=payload_serialized,
                        status="UNKNOWN",
                        http_status=result.get("http_status"),
                        response_body=result.get("response_body"),
                        error_message=(
                            f"External delivery unconfirmed after DB log commit failure ({type(commit_exc).__name__}). "
                            "Verify in WhatsMarketing before resending."
                        ),
                        assignment_generation=current_gen,
                        retry_count=previous_retry_count,
                        retried_from_id=retried_from_id,
                        created_by_id=actor_id,
                        created_at=datetime.utcnow(),
                    )
                    db.session.add(fallback_unknown)
                    db.session.commit()
                    return fallback_unknown
                except Exception:
                    db.session.rollback()
            return None

        return log_entry

    @classmethod
    def retry_notification(
        cls, org_id: int, log_id: int, actor_id: Optional[int] = None
    ) -> WhatsAppNotificationLog:
        """
        Manually retry a FAILED or expired RETRY_IN_PROGRESS notification within tenant scope.
        Uses transaction-safe row locking + lease expiry + UNKNOWN recovery for external commit failures.
        """
        orig = (
            WhatsAppNotificationLog.query.filter_by(id=log_id, organization_id=org_id)
            .with_for_update()
            .first()
        )
        now_utc = datetime.utcnow()
        if not orig:
            raise ValueError("Notification log record not found.")

        if orig.status == "UNKNOWN":
            raise ValueError(
                "Delivery outcome is unconfirmed (UNKNOWN). Verify in WhatsMarketing and use manual reconciliation before resending."
            )
        if orig.status == "RETRY_IN_PROGRESS":
            if orig.retry_lease_expires_at is not None and orig.retry_lease_expires_at > now_utc:
                raise ValueError(
                    "A retry is already in progress. Please wait for the active attempt to finish."
                )
            # Lease expired -> abandoned claim eligible for recovery
        elif orig.status != "FAILED":
            raise ValueError("Only failed or expired retry notifications can be retried.")

        existing_child_terminal = WhatsAppNotificationLog.query.filter(
            WhatsAppNotificationLog.organization_id == org_id,
            WhatsAppNotificationLog.retried_from_id == orig.id,
            WhatsAppNotificationLog.status.in_(("SENT", "UNKNOWN")),
        ).first()
        if existing_child_terminal:
            raise ValueError("A retry for this notification already completed or requires reconciliation.")

        superseding_terminal = WhatsAppNotificationLog.query.filter(
            WhatsAppNotificationLog.organization_id == org_id,
            WhatsAppNotificationLog.lead_id == orig.lead_id,
            WhatsAppNotificationLog.id > orig.id,
            WhatsAppNotificationLog.status.in_(("SENT", "UNKNOWN")),
        ).first()
        if superseding_terminal:
            raise ValueError("A newer WhatsApp notification already succeeded or is pending reconciliation.")

        settings = cls.get_settings(org_id)
        if not settings or not settings.is_enabled or not settings.has_webhook_url:
            raise ValueError("WhatsMarketing integration is currently disabled or missing webhook URL.")

        lead = Lead.query.filter_by(id=orig.lead_id, organization_id=org_id, is_deleted=False).first()
        wf = LeadWorkflow.query.filter_by(lead_id=orig.lead_id, organization_id=org_id).first()
        if not lead or not wf:
            raise ValueError("Associated lead workflow not found.")

        assignee_id = wf.measurement_assigned_to_id or orig.employee_id
        assignee = (
            Employee.query.filter_by(id=assignee_id, organization_id=org_id, is_deleted=False).first()
            if assignee_id
            else None
        )
        if not assignee:
            raise ValueError("No valid technician assigned to retry WhatsApp delivery.")

        # Atomically claim this record with an expiring lease before calling the external webhook
        claim_token = uuid.uuid4().hex
        lease_secs = cls.get_retry_lease_seconds()
        orig.status = "RETRY_IN_PROGRESS"
        orig.retry_claimed_at = now_utc
        orig.retry_lease_expires_at = now_utc + timedelta(seconds=lease_secs)
        orig.retry_claim_token = claim_token
        orig.updated_at = now_utc
        db.session.commit()

        coordinator = (
            Employee.query.filter_by(id=actor_id, organization_id=org_id, is_deleted=False).first()
            if actor_id
            else None
        )
        payload = cls.build_measurement_payload(lead, wf, assignee, coordinator=coordinator)
        payload_serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        recipient_phone = payload["technicianphone"]
        current_gen = wf.measurement_assignment_version or orig.assignment_generation or 1

        result = None
        if not recipient_phone:
            retry_log = WhatsAppNotificationLog(
                organization_id=org_id,
                lead_id=lead.id,
                employee_id=assignee.id,
                recipient_phone="",
                event_type="MANUAL_RETRY",
                payload_json=payload_serialized,
                status="FAILED",
                error_message="Assigned technician has no valid phone number for WhatsApp.",
                assignment_generation=current_gen,
                retry_count=(orig.retry_count or 0) + 1,
                retried_from_id=orig.id,
                created_by_id=actor_id,
                created_at=datetime.utcnow(),
            )
        else:
            result = cls._post_webhook(settings.webhook_url.strip(), payload)
            done_dt = datetime.utcnow()
            retry_log = WhatsAppNotificationLog(
                organization_id=org_id,
                lead_id=lead.id,
                employee_id=assignee.id,
                recipient_phone=recipient_phone,
                event_type="MANUAL_RETRY",
                payload_json=payload_serialized,
                status="SENT" if result["ok"] else "FAILED",
                http_status=result["http_status"],
                response_body=result["response_body"],
                error_message=result["error_message"],
                assignment_generation=current_gen,
                retry_count=(orig.retry_count or 0) + 1,
                retried_from_id=orig.id,
                created_by_id=actor_id,
                created_at=done_dt,
                sent_at=done_dt if result["ok"] else None,
            )

        try:
            claimed_orig = (
                WhatsAppNotificationLog.query.filter_by(
                    id=log_id, organization_id=org_id, retry_claim_token=claim_token
                )
                .with_for_update()
                .first()
            )
            if not claimed_orig:
                raise LookupError("Retry claim ownership lost before final persistence.")

            claimed_orig.status = "RETRIED"
            claimed_orig.retry_lease_expires_at = None
            claimed_orig.retry_claim_token = None
            claimed_orig.updated_at = datetime.utcnow()

            db.session.add(retry_log)
            if retry_log.status == "SENT":
                log_lead_event(
                    lead.id,
                    "whatsapp_measurement_sent",
                    f"WhatsApp measurement alert resent to {assignee.name}.",
                    "📱",
                    actor_id,
                    org_id,
                )
            else:
                log_lead_event(
                    lead.id,
                    "whatsapp_measurement_failed",
                    f"WhatsApp retry failed for {assignee.name}: {retry_log.error_message}",
                    "⚠️",
                    actor_id,
                    org_id,
                )
            db.session.commit()
            return retry_log
        except LookupError:
            db.session.rollback()
            # Late/superseded worker: never touch newer state; record safe timeline audit note
            try:
                http_info = f"HTTP {result.get('http_status')}" if (result and result.get("http_status")) else "no HTTP response"
                log_lead_event(
                    lead.id,
                    "whatsapp_retry_superseded",
                    f"Late WhatsApp retry worker completed ({http_info}) after claim ownership was superseded; latest status preserved.",
                    "ℹ️",
                    actor_id,
                    org_id,
                )
                db.session.commit()
            except Exception:
                db.session.rollback()
            raise RuntimeError("Retry claim ownership lost before final persistence.")
        except Exception as commit_exc:
            db.session.rollback()
            outcome_uncertain = bool(result and (result.get("ok") or result.get("timed_out")))
            logger.error(
                "Retry log persistence failed for orig_log=%s lead=%s uncertain=%s err=%s",
                log_id,
                lead.id,
                outcome_uncertain,
                type(commit_exc).__name__,
            )
            try:
                claimed = (
                    WhatsAppNotificationLog.query.filter_by(
                        id=log_id, organization_id=org_id, retry_claim_token=claim_token
                    )
                    .with_for_update()
                    .first()
                )
                if claimed:
                    prior_err = (claimed.error_message or "").strip()
                    claimed.retry_lease_expires_at = None
                    claimed.retry_claim_token = None
                    claimed.updated_at = datetime.utcnow()
                    claimed.payload_json = payload_serialized
                    claimed.retry_count = (claimed.retry_count or 0) + 1
                    if outcome_uncertain:
                        # External webhook may have succeeded -> NEVER revert blindly to FAILED
                        claimed.status = "UNKNOWN"
                        claimed.http_status = result.get("http_status") if result else None
                        claimed.response_body = result.get("response_body") if result else None
                        new_msg = (
                            f"External webhook returned HTTP {result.get('http_status') or 'Timeout'} "
                            f"(delivery unconfirmed after DB failure: {type(commit_exc).__name__}). "
                            "Confirm status in WhatsMarketing before retrying."
                        )
                        claimed.error_message = (
                            f"{new_msg} | Prior: {prior_err}"[:1800] if prior_err else new_msg
                        )
                        log_lead_event(
                            lead.id,
                            "whatsapp_measurement_unknown",
                            "WhatsApp retry delivery outcome unconfirmed (UNKNOWN) due to DB commit failure.",
                            "⚠️",
                            actor_id,
                            org_id,
                        )
                        db.session.commit()
                        return claimed
                    else:
                        claimed.status = "FAILED"
                        claimed.http_status = result.get("http_status") if result else None
                        claimed.response_body = result.get("response_body") if result else None
                        new_msg = (
                            (result.get("error_message") if result else None)
                            or f"Retry failed before external confirmation ({type(commit_exc).__name__})."
                        )
                        claimed.error_message = (
                            f"{new_msg} | Prior: {prior_err}"[:1800] if prior_err else new_msg
                        )
                        db.session.commit()
            except Exception:
                db.session.rollback()
            raise

    @classmethod
    def reconcile_notification(
        cls,
        org_id: int,
        log_id: int,
        resolution: str,
        note: str = "",
        actor_id: Optional[int] = None,
    ) -> WhatsAppNotificationLog:
        """
        Safely reconcile an UNKNOWN (or abandoned RETRY_IN_PROGRESS) notification
        after operator verification in the WhatsMarketing dashboard.
        Requires a non-empty audit note and preserves prior error history.
        """
        action = (resolution or "").strip().upper()
        if action not in ("CONFIRM_SENT", "CONFIRM_FAILED"):
            raise ValueError("Invalid reconciliation resolution. Must be CONFIRM_SENT or CONFIRM_FAILED.")

        clean_note = (note or "").strip()
        if not clean_note:
            raise ValueError("An operator audit note is required to reconcile this notification.")

        row = (
            WhatsAppNotificationLog.query.filter_by(id=log_id, organization_id=org_id)
            .with_for_update()
            .first()
        )
        now_utc = datetime.utcnow()
        if not row:
            raise ValueError("Notification log record not found.")

        is_expired_claim = (
            row.status == "RETRY_IN_PROGRESS"
            and (row.retry_lease_expires_at is None or row.retry_lease_expires_at <= now_utc)
        )
        if row.status != "UNKNOWN" and not is_expired_claim:
            raise ValueError(
                "Only unconfirmed (UNKNOWN) or expired retry claims can be manually reconciled."
            )

        actor_emp = (
            Employee.query.filter_by(id=actor_id, organization_id=org_id, is_deleted=False).first()
            if actor_id
            else None
        )
        actor_label = (
            f"{actor_emp.name} (Emp#{actor_id})" if actor_emp else f"Emp#{actor_id or 'System'}"
        )
        ts_str = now_utc.strftime("%Y-%m-%d %H:%M:%S UTC")
        prior_err = (row.error_message or "").strip()
        audit_summary = f"[Reconciled {action} by {actor_label} at {ts_str}]: {clean_note}"

        row.retry_lease_expires_at = None
        row.retry_claim_token = None
        row.updated_at = now_utc
        row.error_message = (
            f"{audit_summary} | Prior: {prior_err}"[:1800] if prior_err else audit_summary[:1800]
        )

        if action == "CONFIRM_SENT":
            row.status = "SENT"
            row.sent_at = row.sent_at or now_utc
            log_lead_event(
                row.lead_id,
                "whatsapp_measurement_sent",
                f"WhatsApp alert manually confirmed delivered by {actor_label}: {clean_note}",
                "📱",
                actor_id,
                org_id,
            )
        else:
            row.status = "FAILED"
            log_lead_event(
                row.lead_id,
                "whatsapp_measurement_failed",
                f"WhatsApp alert manually marked not received by {actor_label}: {clean_note}",
                "⚠️",
                actor_id,
                org_id,
            )

        db.session.commit()
        return row

    @classmethod
    def get_latest_measurement_log(
        cls,
        org_id: int,
        lead_id: int,
        current_assignee_id: Optional[int] = None,
        enforce_current_assignee: bool = False,
        current_assignment_version: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Fetch latest WhatsApp delivery state for display inside #box-measurement.
        Scopes strictly to current assignee and current assignment generation so stale logs never leak.
        """
        if enforce_current_assignee and not current_assignee_id:
            return None

        try:
            query = WhatsAppNotificationLog.query.filter_by(
                organization_id=org_id, lead_id=lead_id
            )
            if enforce_current_assignee and current_assignee_id:
                query = query.filter_by(employee_id=current_assignee_id)
                if current_assignment_version and current_assignment_version > 0:
                    query = query.filter(
                        WhatsAppNotificationLog.assignment_generation == current_assignment_version
                    )
            row = query.order_by(
                WhatsAppNotificationLog.created_at.desc(), WhatsAppNotificationLog.id.desc()
            ).first()
        except (OperationalError, ProgrammingError):
            return None

        if not row:
            return None

        now_utc = datetime.utcnow()
        is_lease_expired = bool(
            row.status == "RETRY_IN_PROGRESS"
            and (row.retry_lease_expires_at is None or row.retry_lease_expires_at <= now_utc)
        )
        display_status = (
            "RECOVERY_REQUIRED"
            if (row.status == "RETRY_IN_PROGRESS" and is_lease_expired)
            else row.status
        )

        return {
            "id": row.id,
            "status": row.status,
            "display_status": display_status,
            "is_lease_expired": is_lease_expired,
            "event_type": row.event_type,
            "recipient_phone": row.recipient_phone,
            "recipient_name": row.employee.name if row.employee else "Technician",
            "http_status": row.http_status,
            "error_message": row.error_message,
            "retry_count": row.retry_count,
            "assignment_generation": row.assignment_generation,
            "lease_expires_display": (
                row.retry_lease_expires_at.strftime("%d %b %Y, %I:%M:%S %p")
                if row.retry_lease_expires_at
                else None
            ),
            "timestamp_display": (
                (row.sent_at or row.created_at).strftime("%d %b %Y, %I:%M %p")
                if (row.sent_at or row.created_at)
                else "—"
            ),
        }
