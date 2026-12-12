"""
services/whatsmarketing_service.py
Multi-tenant, event-based WhatsMarketing webhook integration service.
Supports independent per-event webhook configurations, SSRF/DNS-rebinding defense,
delivery audit logging, atomic retry leases, and Admin/Manager UNKNOWN reconciliation.
"""
import ipaddress
import json
import logging
import os
import re
import socket
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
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
    WhatsMarketingWebhookConfig,
    WhatsAppNotificationLog,
)
from utils.lead_log import log_lead_event

logger = logging.getLogger(__name__)


class WhatsMarketingService:
    """Manages multi-event WhatsMarketing webhook configs, SSRF validation, dispatch, and retries."""

    CONNECT_TIMEOUT_SECONDS = 5.0
    READ_TIMEOUT_SECONDS = 12.0
    DUPLICATE_COOLDOWN_MINUTES = 5
    LEASE_SAFETY_MARGIN_SECONDS = 10
    DEFAULT_RETRY_LEASE_SECONDS = 45
    MAX_WEBHOOK_URL_LENGTH = 2048
    REDACTED_PORTAL_URL = "[REDACTED_PORTAL_URL]"

    # Extensible event catalog — adding new events requires only adding an entry here.
    EVENT_REGISTRY: Dict[str, Dict[str, str]] = {
        "measurement_assignment": {
            "label": "Measurement Assignment",
            "description": "Triggered when a technician is assigned or reassigned to a site measurement.",
        },
        "measurement_rescheduled": {
            "label": "Measurement Rescheduled",
            "description": "Triggered when an existing scheduled measurement appointment is rescheduled.",
        },
        "measurement_cancelled": {
            "label": "Measurement Cancelled",
            "description": "Triggered when an existing scheduled measurement appointment is cancelled.",
        },
        "measurement_completed": {
            "label": "Measurement Completed",
            "description": "Triggered when a scheduled site measurement is successfully completed.",
        },
        "measurement_photos_submitted": {
            "label": "Measurement Photo Submission (Assigner Alert)",
            "description": "Notifies the CRM user who assigned the measurement when site photos are uploaded via the portal.",
        },
    }

    LEGACY_EVENT_ALIASES: Dict[str, str] = {
        "INITIAL_ASSIGNMENT": "measurement_assignment",
        "REASSIGNMENT": "measurement_assignment",
        "RESCHEDULED": "measurement_rescheduled",
    }

    _BLOCKED_HOSTNAMES = {
        "localhost",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.google.internal",
        "169.254.169.254",
        "100.100.100.200",
    }
    _BLOCKED_HOST_SUFFIXES = (
        ".localhost",
        ".local",
        ".internal",
        ".localdomain",
        ".home.arpa",
    )
    _ALLOWED_PORTS = {None, 80, 443, 8080, 8443}
    _CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")

    @classmethod
    def event_choices(cls) -> List[Dict[str, str]]:
        return [
            {
                "value": key,
                "label": meta["label"],
                "description": meta["description"],
            }
            for key, meta in cls.EVENT_REGISTRY.items()
        ]

    @classmethod
    def event_label(cls, event_type: str) -> str:
        canonical = cls.canonical_event_type(event_type)
        meta = cls.EVENT_REGISTRY.get(canonical)
        if meta:
            return meta["label"]
        return (event_type or "").replace("_", " ").title()

    @classmethod
    def canonical_event_type(cls, event_type: str) -> str:
        raw = (event_type or "").strip()
        if raw in cls.EVENT_REGISTRY:
            return raw
        if raw in cls.LEGACY_EVENT_ALIASES:
            return cls.LEGACY_EVENT_ALIASES[raw]
        low = raw.lower()
        if low in cls.EVENT_REGISTRY:
            return low
        return raw

    @classmethod
    def validate_event_type(cls, event_type: str) -> str:
        canonical = (event_type or "").strip().lower()
        if canonical not in cls.EVENT_REGISTRY:
            raise ValueError("Please select a valid WhatsMarketing event type.")
        return canonical

    @classmethod
    def _aliases_for_canonical(cls, canonical_event: str) -> Tuple[str, ...]:
        aliases = [canonical_event]
        for legacy, mapped in cls.LEGACY_EVENT_ALIASES.items():
            if mapped == canonical_event:
                aliases.append(legacy)
        return tuple(aliases)

    @classmethod
    def min_safe_retry_lease_seconds(cls) -> int:
        """
        Minimum safe lease = max bounded HTTP timeout (connect + read = 17s) + 10s safety margin = 27s.
        Because requests.post enforces finite connect & read timeouts, a normally functioning HTTP request
        completes well before min_safe_retry_lease_seconds, avoiding premature lease expiry.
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
    def _is_disallowed_ip(cls, ip_obj: Any) -> bool:
        mapped = getattr(ip_obj, "ipv4_mapped", None)
        if mapped is not None:
            return cls._is_disallowed_ip(mapped)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
            or not ip_obj.is_global
        ):
            return True
        if ip_obj.version == 4 and ip_obj in cls._CGNAT_NET:
            return True
        return False

    @staticmethod
    def _is_obfuscated_ip_host(host: str) -> bool:
        """Detect decimal, hex, or octal IPv4 obfuscation formats (e.g. 2130706433, 0x7f000001, 0177.0.0.1)."""
        if not host:
            return False
        if host.isdigit() or re.fullmatch(r"0x[0-9a-f]+", host):
            return True
        parts = host.split(".")
        if len(parts) == 4 and all(re.fullmatch(r"[0-9]+|0x[0-9a-f]+", p) for p in parts):
            for p in parts:
                if (len(p) > 1 and p.startswith("0")) or p.startswith("0x"):
                    return True
        return False

    @classmethod
    def validate_webhook_url(cls, url: str, *, check_dns: bool = True) -> str:
        """
        Validate webhook URL syntax and enforce strict SSRF protections.
        Never echoes the submitted URL in error messages.
        """
        clean = (url or "").strip()
        if not clean or len(clean) > cls.MAX_WEBHOOK_URL_LENGTH:
            raise ValueError("Webhook URL must be a valid http:// or https:// URL.")

        parsed = urlparse(clean)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Webhook URL must be a valid http:// or https:// URL.")

        if parsed.username or parsed.password:
            raise ValueError("Webhook URL must not contain embedded authentication credentials.")

        try:
            port = parsed.port
        except ValueError:
            raise ValueError("Webhook URL contains an invalid port.")

        if port not in cls._ALLOWED_PORTS:
            raise ValueError("Webhook URL port is not permitted (allowed: 80, 443, 8080, 8443).")

        host = (parsed.hostname or "").strip().rstrip(".").lower()
        if not host:
            raise ValueError("Webhook URL must specify a valid public hostname.")

        if host in cls._BLOCKED_HOSTNAMES or any(host.endswith(suf) for suf in cls._BLOCKED_HOST_SUFFIXES):
            raise ValueError("Webhook URL cannot target localhost or internal hostnames.")

        if cls._is_obfuscated_ip_host(host):
            raise ValueError("Webhook URL cannot use obfuscated IP notation.")

        # Literal IP address check
        try:
            ip_literal = ipaddress.ip_address(host.split("%")[0])
            if cls._is_disallowed_ip(ip_literal):
                raise ValueError("Webhook URL cannot target private, loopback, or internal IP ranges.")
            return clean
        except ValueError as exc:
            if "cannot target" in str(exc):
                raise
            # Host is a domain name — proceed to DNS resolution check

        if check_dns:
            target_port = port or (443 if parsed.scheme == "https" else 80)
            try:
                infos = socket.getaddrinfo(host, target_port, type=socket.SOCK_STREAM)
            except OSError:
                infos = []

            for info in infos:
                sockaddr = info[4]
                if not sockaddr:
                    continue
                resolved_ip_raw = str(sockaddr[0]).split("%")[0]
                try:
                    resolved_ip = ipaddress.ip_address(resolved_ip_raw)
                except ValueError:
                    continue
                if cls._is_disallowed_ip(resolved_ip):
                    raise ValueError(
                        "Webhook destination resolves to a disallowed private, loopback, or internal IP address."
                    )

        return clean

    @classmethod
    def get_event_webhook(
        cls,
        org_id: int,
        event_type: str,
        *,
        only_enabled: bool = True,
    ) -> Optional[WhatsMarketingWebhookConfig]:
        """Look up the single event-specific webhook config strictly within tenant scope."""
        if not org_id or not event_type:
            return None
        canonical = cls.canonical_event_type(event_type)
        if canonical not in cls.EVENT_REGISTRY:
            return None
        try:
            q = WhatsMarketingWebhookConfig.query.filter_by(
                organization_id=org_id, event_type=canonical
            )
            if only_enabled:
                q = q.filter_by(is_enabled=True)
            cfg = q.first()
            if only_enabled and (not cfg or not cfg.has_webhook_url):
                return None
            return cfg
        except (OperationalError, ProgrammingError):
            return None

    @classmethod
    def get_settings(cls, org_id: int) -> Optional[WhatsMarketingSettings]:
        """Legacy helper preserved for backward-compatible inspection & migration."""
        if not org_id:
            return None
        try:
            return WhatsMarketingSettings.query.filter_by(organization_id=org_id).first()
        except (OperationalError, ProgrammingError):
            return None

    @classmethod
    def get_safe_settings_view(cls, org_id: int) -> Dict[str, Any]:
        """Return safe non-sensitive multi-webhook summary without exposing any raw URLs."""
        if not org_id:
            return {
                "is_enabled": False,
                "has_webhook_url": False,
                "enabled_count": 0,
                "total_count": 0,
                "masked_hint": "",
                "updated_at_display": None,
            }
        try:
            configs = WhatsMarketingWebhookConfig.query.filter_by(organization_id=org_id).all()
        except (OperationalError, ProgrammingError):
            configs = []

        enabled_cfgs = [c for c in configs if c.is_enabled and c.has_webhook_url]
        latest_upd = max((c.updated_at for c in configs if c.updated_at), default=None)
        return {
            "is_enabled": bool(enabled_cfgs),
            "has_webhook_url": any(c.has_webhook_url for c in configs),
            "enabled_count": len(enabled_cfgs),
            "total_count": len(configs),
            "masked_hint": enabled_cfgs[0].masked_webhook_hint() if enabled_cfgs else "",
            "updated_at_display": latest_upd.strftime("%d %b %Y, %I:%M %p") if latest_upd else None,
        }

    @classmethod
    def list_webhook_configs_view(cls, org_id: int) -> List[Dict[str, Any]]:
        """Return safe UI list of all configured event webhooks with delivery telemetry (zero raw URLs)."""
        if not org_id:
            return []
        try:
            configs = (
                WhatsMarketingWebhookConfig.query.filter_by(organization_id=org_id)
                .order_by(WhatsMarketingWebhookConfig.id.asc())
                .all()
            )
        except (OperationalError, ProgrammingError):
            return []

        views: List[Dict[str, Any]] = []
        now_utc = datetime.utcnow()
        for cfg in configs:
            aliases = cls._aliases_for_canonical(cfg.event_type)
            log_scope = WhatsAppNotificationLog.query.filter(
                WhatsAppNotificationLog.organization_id == org_id,
                db.or_(
                    WhatsAppNotificationLog.webhook_config_id == cfg.id,
                    db.and_(
                        WhatsAppNotificationLog.webhook_config_id.is_(None),
                        WhatsAppNotificationLog.event_type.in_(aliases),
                    ),
                ),
            )
            last_log = log_scope.order_by(WhatsAppNotificationLog.id.desc()).first()
            last_ok = (
                log_scope.filter(WhatsAppNotificationLog.status == "SENT")
                .order_by(WhatsAppNotificationLog.sent_at.desc(), WhatsAppNotificationLog.id.desc())
                .first()
            )

            last_status = None
            last_status_display = "No Deliveries Yet"
            if last_log:
                is_expired = (
                    last_log.status == "RETRY_IN_PROGRESS"
                    and (last_log.retry_lease_expires_at is None or last_log.retry_lease_expires_at <= now_utc)
                )
                last_status = "RECOVERY_REQUIRED" if is_expired else last_log.status
                last_status_display = last_status.replace("_", " ").title()

            last_success_dt = (last_ok.sent_at or last_ok.created_at) if last_ok else None
            last_attempt_dt = (last_log.sent_at or last_log.created_at) if last_log else None

            views.append({
                "id": cfg.id,
                "name": cfg.name,
                "event_type": cfg.event_type,
                "event_label": cls.event_label(cfg.event_type),
                "event_description": cls.EVENT_REGISTRY.get(cfg.event_type, {}).get("description", ""),
                "is_enabled": bool(cfg.is_enabled),
                "has_webhook_url": cfg.has_webhook_url,
                "masked_hint": cfg.masked_webhook_hint(),
                "last_delivery_status": last_status,
                "last_delivery_status_display": last_status_display,
                "last_delivery_at_display": (
                    last_attempt_dt.strftime("%d %b %Y, %I:%M %p") if last_attempt_dt else "—"
                ),
                "last_successful_delivery_display": (
                    last_success_dt.strftime("%d %b %Y, %I:%M %p") if last_success_dt else "Never"
                ),
                "created_by_name": cfg.created_by.name if cfg.created_by else "System",
                "updated_by_name": cfg.updated_by.name if cfg.updated_by else "System",
                "created_at_display": (
                    cfg.created_at.strftime("%d %b %Y, %I:%M %p") if cfg.created_at else "—"
                ),
                "updated_at_display": (
                    cfg.updated_at.strftime("%d %b %Y, %I:%M %p") if cfg.updated_at else "—"
                ),
            })
        return views

    @classmethod
    def get_legacy_migration_view(cls, org_id: int) -> Optional[Dict[str, Any]]:
        """
        Return safe metadata if a legacy Phase 1 webhook URL still awaits explicit Admin confirmation.
        Never exposes the raw webhook URL.
        """
        legacy = cls.get_settings(org_id)
        if not legacy or not legacy.has_webhook_url:
            return None
        if legacy.migration_status in ("MIGRATED", "RESOLVED", "DISMISSED"):
            return None

        # Only show pending banner if this URL hasn't been mapped yet
        return {
            "id": legacy.id,
            "masked_hint": legacy.masked_webhook_hint(),
            "was_enabled": bool(legacy.is_enabled),
            "migration_status": legacy.migration_status or "PENDING_CONFIRMATION",
            "updated_at_display": (
                legacy.updated_at.strftime("%d %b %Y, %I:%M %p") if legacy.updated_at else None
            ),
        }

    @classmethod
    def create_webhook_config(
        cls,
        org_id: int,
        name: str,
        event_type: str,
        webhook_url: str,
        is_enabled: bool = True,
        actor_id: Optional[int] = None,
    ) -> WhatsMarketingWebhookConfig:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Webhook name is required.")
        if len(clean_name) > 120:
            raise ValueError("Webhook name must be 120 characters or fewer.")

        canonical_event = cls.validate_event_type(event_type)
        existing = WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=org_id, event_type=canonical_event
        ).first()
        if existing:
            raise ValueError(
                f"A webhook configuration already exists for '{cls.event_label(canonical_event)}'. Edit the existing entry instead."
            )

        clean_url = cls.validate_webhook_url(webhook_url)
        now_utc = datetime.utcnow()
        cfg = WhatsMarketingWebhookConfig(
            organization_id=org_id,
            name=clean_name,
            event_type=canonical_event,
            webhook_url=clean_url,
            is_enabled=bool(is_enabled),
            created_by_id=actor_id,
            updated_by_id=actor_id,
            created_at=now_utc,
            updated_at=now_utc,
        )
        db.session.add(cfg)
        db.session.flush()
        return cfg

    @classmethod
    def update_webhook_config(
        cls,
        org_id: int,
        config_id: int,
        name: str,
        event_type: str,
        webhook_url_input: Optional[str],
        is_enabled: bool,
        actor_id: Optional[int] = None,
    ) -> WhatsMarketingWebhookConfig:
        cfg = WhatsMarketingWebhookConfig.query.filter_by(
            id=config_id, organization_id=org_id
        ).first()
        if not cfg:
            raise ValueError("Webhook configuration not found.")

        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Webhook name is required.")
        if len(clean_name) > 120:
            raise ValueError("Webhook name must be 120 characters or fewer.")

        canonical_event = cls.validate_event_type(event_type)
        if canonical_event != cfg.event_type:
            conflict = WhatsMarketingWebhookConfig.query.filter_by(
                organization_id=org_id, event_type=canonical_event
            ).first()
            if conflict and conflict.id != cfg.id:
                raise ValueError(
                    f"Another webhook configuration already exists for '{cls.event_label(canonical_event)}'."
                )

        raw_url = (webhook_url_input or "").strip()
        if raw_url:
            cfg.webhook_url = cls.validate_webhook_url(raw_url)
        elif not cfg.has_webhook_url:
            raise ValueError("Webhook callback URL is required.")

        cfg.name = clean_name
        cfg.event_type = canonical_event
        cfg.is_enabled = bool(is_enabled)
        cfg.updated_by_id = actor_id
        cfg.updated_at = datetime.utcnow()
        db.session.flush()
        return cfg

    @classmethod
    def toggle_webhook_config(
        cls,
        org_id: int,
        config_id: int,
        is_enabled: Optional[bool] = None,
        actor_id: Optional[int] = None,
    ) -> WhatsMarketingWebhookConfig:
        cfg = WhatsMarketingWebhookConfig.query.filter_by(
            id=config_id, organization_id=org_id
        ).first()
        if not cfg:
            raise ValueError("Webhook configuration not found.")
        next_state = (not cfg.is_enabled) if is_enabled is None else bool(is_enabled)
        if next_state and not cfg.has_webhook_url:
            raise ValueError("Cannot enable a webhook configuration without a valid callback URL.")
        cfg.is_enabled = next_state
        cfg.updated_by_id = actor_id
        cfg.updated_at = datetime.utcnow()
        db.session.flush()
        return cfg

    @classmethod
    def delete_webhook_config(cls, org_id: int, config_id: int) -> str:
        """Delete webhook config cleanly while preserving all historical delivery logs."""
        cfg = WhatsMarketingWebhookConfig.query.filter_by(
            id=config_id, organization_id=org_id
        ).first()
        if not cfg:
            raise ValueError("Webhook configuration not found.")
        deleted_name = cfg.name
        WhatsAppNotificationLog.query.filter_by(
            organization_id=org_id, webhook_config_id=cfg.id
        ).update({"webhook_config_id": None}, synchronize_session=False)
        db.session.delete(cfg)
        db.session.flush()
        return deleted_name

    @classmethod
    def verify_webhook_config(cls, org_id: int, config_id: int) -> Dict[str, Any]:
        """
        Safely verify webhook configuration readiness (syntax, SSRF policy, DNS resolution, enabled state)
        without transmitting any live WhatsApp message or exposing the raw URL.
        """
        cfg = WhatsMarketingWebhookConfig.query.filter_by(
            id=config_id, organization_id=org_id
        ).first()
        if not cfg:
            raise ValueError("Webhook configuration not found.")

        cls.validate_webhook_url(cfg.webhook_url, check_dns=True)
        return {
            "id": cfg.id,
            "name": cfg.name,
            "event_type": cfg.event_type,
            "event_label": cls.event_label(cfg.event_type),
            "is_enabled": bool(cfg.is_enabled),
            "masked_hint": cfg.masked_webhook_hint(),
        }

    @classmethod
    def migrate_legacy_settings(
        cls,
        org_id: int,
        action: str,
        target_event_type: Optional[str] = None,
        webhook_name: Optional[str] = None,
        is_enabled: Optional[bool] = None,
        actor_id: Optional[int] = None,
    ) -> Optional[WhatsMarketingWebhookConfig]:
        """Confirm or dismiss migration of an ambiguous Phase 1 legacy webhook URL."""
        legacy = cls.get_settings(org_id)
        if not legacy or not legacy.has_webhook_url:
            raise ValueError("No legacy WhatsMarketing configuration found to migrate.")

        act = (action or "").strip().upper()
        now_utc = datetime.utcnow()
        if act == "DISMISS":
            legacy.migration_status = "DISMISSED"
            legacy.updated_by_id = actor_id
            legacy.updated_at = now_utc
            db.session.flush()
            return None

        if act != "MIGRATE":
            raise ValueError("Unsupported migration action.")

        canonical_event = cls.validate_event_type(target_event_type or "")
        existing = WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=org_id, event_type=canonical_event
        ).first()
        if existing:
            raise ValueError(
                f"Cannot overwrite existing '{cls.event_label(canonical_event)}' webhook configuration."
            )

        clean_name = (webhook_name or "").strip() or f"{cls.event_label(canonical_event)} Webhook"
        enable_flag = bool(legacy.is_enabled) if is_enabled is None else bool(is_enabled)
        cfg = cls.create_webhook_config(
            org_id=org_id,
            name=clean_name,
            event_type=canonical_event,
            webhook_url=legacy.webhook_url,
            is_enabled=enable_flag,
            actor_id=actor_id,
        )

        # Backfill unlinked logs matching that canonical event
        aliases = cls._aliases_for_canonical(canonical_event)
        WhatsAppNotificationLog.query.filter(
            WhatsAppNotificationLog.organization_id == org_id,
            WhatsAppNotificationLog.webhook_config_id.is_(None),
            WhatsAppNotificationLog.event_type.in_(aliases),
        ).update({"webhook_config_id": cfg.id}, synchronize_session=False)

        legacy.migration_status = "MIGRATED"
        legacy.migrated_event_type = canonical_event
        legacy.migrated_at = now_utc
        legacy.updated_by_id = actor_id
        legacy.updated_at = now_utc
        db.session.flush()
        return cfg

    @classmethod
    def save_settings(
        cls,
        org_id: int,
        webhook_url_input: Optional[str],
        is_enabled: bool,
        actor_id: Optional[int] = None,
        event_type: str = "measurement_assignment",
    ) -> WhatsMarketingWebhookConfig:
        """
        Backward-compatible wrapper mapping explicitly to an event-scoped WhatsMarketingWebhookConfig.
        Updates existing config for event_type or creates it without overwriting unrelated events.
        """
        canonical_event = cls.validate_event_type(event_type)
        existing = WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=org_id, event_type=canonical_event
        ).first()
        if existing:
            return cls.update_webhook_config(
                org_id=org_id,
                config_id=existing.id,
                name=existing.name,
                event_type=canonical_event,
                webhook_url_input=webhook_url_input,
                is_enabled=is_enabled,
                actor_id=actor_id,
            )

        raw_input = (webhook_url_input or "").strip()
        if not raw_input:
            raise ValueError("Please enter a valid WhatsMarketing webhook URL before enabling.")
        return cls.create_webhook_config(
            org_id=org_id,
            name=f"{cls.event_label(canonical_event)} Webhook",
            event_type=canonical_event,
            webhook_url=raw_input,
            is_enabled=is_enabled,
            actor_id=actor_id,
        )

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
        context_notes: Optional[str] = None,
        portal_url: Optional[str] = None,
        include_portal_url: bool = False,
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

        sched_dt = wf.measurement_scheduled_at if wf else None
        meas_date = sched_dt.strftime("%d %b %Y") if sched_dt else "TBD"
        meas_time = sched_dt.strftime("%I:%M %p") if sched_dt else "TBD"

        fallback_addr = ", ".join(
            [p.strip() for p in (lead.address, lead.city, lead.state, lead.pincode) if p and p.strip()]
        )
        site_address = ((wf.measurement_site_address or "") if wf else "").strip() or fallback_addr or "-"
        requirements = (((wf.requirement_summary or "") if wf else "") or lead.notes or "").strip() or "-"
        instructions_val = (context_notes or "").strip() or ((wf.measurement_remarks or "") if wf else "").strip() or "-"

        payload = {
            "technicianphone": cls.normalize_phone(tech_raw_phone),
            "technicianname": tech_name or "Technician",
            "leadid": lead_code,
            "customername": (lead.name or "").strip() or "-",
            "customerphone": cls.normalize_phone(lead.phone_number) or (lead.phone_number or "").strip(),
            "measurementdate": meas_date,
            "measurementtime": meas_time,
            "siteaddress": site_address,
            "requirements": requirements,
            "instructions": instructions_val,
            "coordinatorphone": cls.normalize_phone(coord_raw_phone) or (coord_raw_phone or "").strip(),
        }
        if include_portal_url:
            payload["portalurl"] = (portal_url or "").strip()
        return payload

    @classmethod
    def resolve_measurement_assigner(
        cls,
        org_id: int,
        lead: Lead,
        wf: Optional[LeadWorkflow],
        technician_id: Optional[int],
        portal_token: Optional[Any] = None,
        submission: Optional[Any] = None,
    ) -> Optional[Employee]:
        """
        Identify the CRM employee who originally assigned/scheduled the technician for this measurement.
        Checks token issuance, assignment notification logs, scheduling activity logs, and lead ownership
        within organization scope, while guaranteeing the assigned technician is never selected.
        """
        if not org_id or not lead:
            return None

        from model import LeadSystemLog, MeasurementPortalToken

        gen = (
            (getattr(submission, "assignment_generation", None) if submission else None)
            or (getattr(wf, "measurement_assignment_version", None) if wf else None)
            or 1
        )
        candidate_ids: List[int] = []

        # 1. Earliest portal token for this assignment generation preserves the original scheduler even after retry rotations
        try:
            orig_tok = (
                MeasurementPortalToken.query.filter_by(
                    organization_id=org_id,
                    lead_id=lead.id,
                    assignment_generation=gen,
                )
                .filter(MeasurementPortalToken.created_by_id.isnot(None))
                .order_by(MeasurementPortalToken.id.asc())
                .first()
            )
            if orig_tok and orig_tok.created_by_id:
                candidate_ids.append(orig_tok.created_by_id)
        except (OperationalError, ProgrammingError):
            pass

        if portal_token and getattr(portal_token, "created_by_id", None):
            candidate_ids.append(portal_token.created_by_id)

        # 2. Assignment/rescheduling WhatsApp notification log creator for this generation
        try:
            assign_log = (
                WhatsAppNotificationLog.query.filter_by(
                    organization_id=org_id,
                    lead_id=lead.id,
                    assignment_generation=gen,
                )
                .filter(
                    WhatsAppNotificationLog.event_type.in_(
                        ("measurement_assignment", "measurement_rescheduled", "INITIAL_ASSIGNMENT", "REASSIGNMENT")
                    ),
                    WhatsAppNotificationLog.created_by_id.isnot(None),
                )
                .order_by(WhatsAppNotificationLog.id.asc())
                .first()
            )
            if assign_log and assign_log.created_by_id:
                candidate_ids.append(assign_log.created_by_id)
        except (OperationalError, ProgrammingError):
            pass

        # 3. Latest LeadSystemLog scheduling event actor
        try:
            sched_act = (
                LeadSystemLog.query.filter_by(
                    organization_id=org_id,
                    lead_id=lead.id,
                    event_type="measurement_scheduled",
                )
                .filter(LeadSystemLog.actor_id.isnot(None))
                .order_by(LeadSystemLog.id.desc())
                .first()
            )
            if sched_act and sched_act.actor_id:
                candidate_ids.append(sched_act.actor_id)
        except (OperationalError, ProgrammingError):
            pass

        # 4. Safe lead-owner / creator fallbacks (never technician)
        if getattr(lead, "assigned_to", None):
            candidate_ids.append(lead.assigned_to)
        if getattr(lead, "created_by", None):
            candidate_ids.append(lead.created_by)

        seen = set()
        for cand_id in candidate_ids:
            if not cand_id or cand_id in seen or (technician_id and cand_id == technician_id):
                continue
            seen.add(cand_id)
            emp = Employee.query.filter_by(
                id=cand_id, organization_id=org_id, is_deleted=False
            ).first()
            if emp and (not technician_id or emp.id != technician_id):
                return emp
        return None

    @classmethod
    def build_photo_submission_payload(
        cls,
        lead: Lead,
        wf: Optional[LeadWorkflow],
        submission: Any,
        assigner: Optional[Employee],
        technician: Optional[Employee],
    ) -> Dict[str, str]:
        """Build flat WhatsMarketing custom-variable payload for measurement_photos_submitted alerts."""
        from services.measurement_portal_service import MeasurementPortalService

        year = lead.created_at.year if lead.created_at else datetime.utcnow().year
        lead_code = f"GLS-LEAD-{year}-{lead.id:05d}"

        assigner_raw_phone = ""
        assigner_name = "Coordinator"
        if assigner:
            assigner_name = (assigner.name or "").strip() or "Coordinator"
            assigner_raw_phone = assigner.phone_number or (
                assigner.user.phone_number if assigner.user else ""
            )

        tech_name = ((technician.name or "").strip() if technician else "") or "Technician"
        submitted_dt = getattr(submission, "submitted_at", None) or datetime.utcnow()
        submitted_at_display = submitted_dt.strftime("%d %b %Y, %I:%M %p")
        photo_count = getattr(submission, "photo_count", 0) or 0
        remarks_val = ((getattr(submission, "remarks", None) or "").strip()) or "-"

        try:
            base_url = MeasurementPortalService.get_public_base_url()
            crm_lead_url = f"{base_url}/leads/{lead.id}/workflow"
        except Exception:
            crm_lead_url = f"/leads/{lead.id}/workflow"

        return {
            "event": "measurement_photos_submitted",
            "assignerphone": cls.normalize_phone(assigner_raw_phone),
            "assignername": assigner_name,
            "technicianname": tech_name,
            "customername": (lead.name or "").strip() or "-",
            "referencenumber": lead_code,
            "leadid": lead_code,
            "photocount": str(photo_count),
            "submittedat": submitted_at_display,
            "leadurl": crm_lead_url,
            "remarks": remarks_val,
        }

    @classmethod
    def _redact_payload_for_storage(cls, payload: Dict[str, str]) -> Dict[str, str]:
        """Return a shallow copy safe to store in notification logs without raw portal tokens."""
        redacted = dict(payload or {})
        if "portalurl" in redacted and (redacted["portalurl"] or "").strip():
            redacted["portalurl"] = cls.REDACTED_PORTAL_URL
        return redacted

    @classmethod
    def _has_recent_duplicate(
        cls,
        org_id: int,
        lead_id: int,
        employee_id: Optional[int],
        payload_serialized: str,
        assignment_generation: Optional[int] = None,
        event_type: Optional[str] = None,
        webhook_config_id: Optional[int] = None,
    ) -> bool:
        """
        Suppress duplicate sends only when the latest notification for this lead + event
        matches the same assignment generation, employee, webhook config, SENT status, and payload.
        """
        cutoff = datetime.utcnow() - timedelta(minutes=cls.DUPLICATE_COOLDOWN_MINUTES)
        try:
            q = WhatsAppNotificationLog.query.filter_by(
                organization_id=org_id,
                lead_id=lead_id,
            )
            if event_type:
                canonical = cls.canonical_event_type(event_type)
                aliases = cls._aliases_for_canonical(canonical)
                q = q.filter(WhatsAppNotificationLog.event_type.in_(aliases))
            latest = q.order_by(WhatsAppNotificationLog.id.desc()).first()
            if not latest:
                return False
            gen_matches = (
                assignment_generation is None
                or (latest.assignment_generation or 0) == assignment_generation
            )
            cfg_matches = (
                webhook_config_id is None
                or latest.webhook_config_id is None
                or latest.webhook_config_id == webhook_config_id
            )
            return (
                gen_matches
                and cfg_matches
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
        """
        Execute POST webhook call with SSRF/DNS-rebinding revalidation, strict timeouts,
        disabled redirects, and sanitized response inspection (never leaks URL).
        """
        try:
            validated_url = cls.validate_webhook_url(webhook_url, check_dns=True)
        except ValueError as ssrf_exc:
            return {
                "ok": False,
                "http_status": None,
                "response_body": None,
                "error_message": str(ssrf_exc)[:500],
            }

        try:
            resp = requests.post(
                validated_url,
                json=payload,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=(cls.CONNECT_TIMEOUT_SECONDS, cls.READ_TIMEOUT_SECONDS),
                allow_redirects=False,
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

        raw_text = cls._sanitize_text((getattr(resp, "text", "") or "").strip()[:2000])
        status_code = getattr(resp, "status_code", None)

        if status_code is not None and 300 <= status_code < 400:
            return {
                "ok": False,
                "http_status": status_code,
                "response_body": raw_text,
                "error_message": f"WhatsMarketing returned redirect HTTP {status_code}; redirects are blocked for security.",
            }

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
                        "error_message": cls._sanitize_text(str(err_detail)[:500]),
                    }

        return {
            "ok": True,
            "http_status": status_code,
            "response_body": raw_text or "OK",
            "error_message": None,
        }

    @staticmethod
    def _sanitize_text(value: str) -> str:
        """Redact any accidental bearer/secret tokens, portal URLs, or webhook URLs echoed by remote responses."""
        if not value:
            return value
        cleaned = re.sub(r"https?://[^\s\"'<>]+", "[REDACTED_URL]", value)
        return re.sub(r"/measurement-portal/[A-Za-z0-9_-]{20,}", "/measurement-portal/[REDACTED_TOKEN]", cleaned)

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
        override_assignee_id: Optional[int] = None,
        override_assignment_generation: Optional[int] = None,
        context_notes: Optional[str] = None,
    ) -> Optional[WhatsAppNotificationLog]:
        """
        Dispatch event-specific WhatsMarketing notification AFTER transaction commit.
        Routes strictly to the enabled webhook configured for canonical_event.
        Never falls back to another event's webhook and never raises to disrupt CRM workflow.
        """
        canonical_event = cls.canonical_event_type(event_type)
        if canonical_event not in cls.EVENT_REGISTRY:
            logger.warning("Ignoring unknown WhatsMarketing event_type=%r for lead=%s", event_type, getattr(lead, "id", None))
            return None

        target_assignee_id = override_assignee_id or (wf.measurement_assigned_to_id if wf else None)
        if not wf or not target_assignee_id:
            return None

        webhook_cfg = cls.get_event_webhook(org_id, canonical_event, only_enabled=True)
        if not webhook_cfg:
            # Event not configured or disabled -> skip cleanly, never fall back to another event
            return None

        assignee = Employee.query.filter_by(
            id=target_assignee_id, organization_id=org_id, is_deleted=False
        ).first()
        if not assignee:
            return None

        coordinator = (
            Employee.query.filter_by(id=actor_id, organization_id=org_id, is_deleted=False).first()
            if actor_id
            else None
        )
        is_assignment_event = canonical_event == "measurement_assignment"
        stored_payload = cls._redact_payload_for_storage(
            cls.build_measurement_payload(
                lead,
                wf,
                assignee,
                coordinator=coordinator,
                context_notes=context_notes,
                portal_url=(cls.REDACTED_PORTAL_URL if is_assignment_event else None),
                include_portal_url=is_assignment_event,
            )
        )
        payload_serialized = json.dumps(stored_payload, ensure_ascii=False, sort_keys=True)

        current_gen = override_assignment_generation or (getattr(wf, "measurement_assignment_version", None) or 1)
        if not skip_duplicate_check and cls._has_recent_duplicate(
            org_id,
            lead.id,
            assignee.id,
            payload_serialized,
            assignment_generation=current_gen,
            event_type=canonical_event,
            webhook_config_id=webhook_cfg.id,
        ):
            logger.info(
                "Skipping duplicate WhatsMarketing dispatch for lead=%s emp=%s event=%s gen=%s",
                lead.id,
                assignee.id,
                canonical_event,
                current_gen,
            )
            return None

        recipient_phone = stored_payload["technicianphone"]
        event_lbl = cls.event_label(canonical_event)
        result = None
        if not recipient_phone:
            log_entry = WhatsAppNotificationLog(
                organization_id=org_id,
                lead_id=lead.id,
                employee_id=assignee.id,
                webhook_config_id=webhook_cfg.id,
                recipient_phone="",
                event_type=canonical_event,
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
            outbound_payload = dict(stored_payload)
            if is_assignment_event:
                from services.measurement_portal_service import MeasurementPortalService

                raw_tok = (getattr(wf, "_portal_raw_token", None) or "").strip() or None
                if not raw_tok:
                    _tok_row, raw_tok = MeasurementPortalService.issue_token_for_assignment(
                        org_id=org_id,
                        lead=lead,
                        wf=wf,
                        expected_employee_id=assignee.id,
                        expected_generation=current_gen,
                        actor_id=actor_id,
                        rotate=True,
                    )
                    if raw_tok:
                        wf._portal_raw_token = raw_tok
                        try:
                            db.session.commit()
                        except Exception:
                            db.session.rollback()
                            raw_tok = None
                if raw_tok:
                    outbound_payload["portalurl"] = raw_tok
                else:
                    outbound_payload["portalurl"] = ""

            result = cls._post_webhook(webhook_cfg.webhook_url.strip(), outbound_payload)
            now_dt = datetime.utcnow()
            log_entry = WhatsAppNotificationLog(
                organization_id=org_id,
                lead_id=lead.id,
                employee_id=assignee.id,
                webhook_config_id=webhook_cfg.id,
                recipient_phone=recipient_phone,
                event_type=canonical_event,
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
                    f"WhatsApp alert ({event_lbl}) sent to {assignee.name}.",
                    "📱",
                    actor_id,
                    org_id,
                )
            else:
                log_lead_event(
                    lead.id,
                    "whatsapp_measurement_failed",
                    f"WhatsApp alert ({event_lbl}) failed for {assignee.name}: {log_entry.error_message}",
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
                    "CRITICAL AUDIT: External WhatsMarketing call for lead=%s emp=%s event=%s gen=%s completed (ok=%s http=%s) before log commit failure: %s",
                    lead.id,
                    assignee.id,
                    canonical_event,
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
                        webhook_config_id=webhook_cfg.id,
                        recipient_phone=recipient_phone,
                        event_type=canonical_event,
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
    def send_measurement_photos_submitted_notification(
        cls,
        org_id: int,
        lead: Lead,
        wf: Optional[LeadWorkflow],
        submission: Any,
        portal_token: Optional[Any] = None,
        skip_duplicate_check: bool = False,
        retried_from_id: Optional[int] = None,
        previous_retry_count: int = 0,
    ) -> Optional[WhatsAppNotificationLog]:
        """
        Dispatch WhatsMarketing alert to the assigning CRM user after measurement photos
        are successfully committed via MeasurementPortalService.submit_portal_measurement().
        Never sends to the assigned technician, never exposes webhook URLs/tokens in logs,
        and never raises to interrupt or roll back the measurement submission.
        """
        if not org_id or not lead or not submission:
            return None

        canonical_event = "measurement_photos_submitted"
        webhook_cfg = cls.get_event_webhook(org_id, canonical_event, only_enabled=True)
        if not webhook_cfg:
            # Event not configured or disabled -> skip silently without fallback
            return None

        tech_id = getattr(submission, "employee_id", None) or (
            wf.measurement_assigned_to_id if wf else None
        )
        technician = (
            Employee.query.filter_by(id=tech_id, organization_id=org_id).first()
            if tech_id
            else None
        )
        current_gen = (
            getattr(submission, "assignment_generation", None)
            or (getattr(wf, "measurement_assignment_version", None) if wf else None)
            or 1
        )

        # Idempotent suppression: never send twice for the same submission/generation unless retried explicitly
        if not skip_duplicate_check:
            try:
                existing_terminal = (
                    WhatsAppNotificationLog.query.filter_by(
                        organization_id=org_id,
                        lead_id=lead.id,
                        event_type=canonical_event,
                        assignment_generation=current_gen,
                    )
                    .filter(
                        WhatsAppNotificationLog.status.in_(("SENT", "UNKNOWN", "RETRY_IN_PROGRESS"))
                    )
                    .first()
                )
                if existing_terminal:
                    logger.info(
                        "Skipping duplicate measurement_photos_submitted alert for lead=%s sub=%s gen=%s",
                        lead.id,
                        getattr(submission, "id", None),
                        current_gen,
                    )
                    return None
            except (OperationalError, ProgrammingError):
                pass

        assigner = cls.resolve_measurement_assigner(
            org_id=org_id,
            lead=lead,
            wf=wf,
            technician_id=tech_id,
            portal_token=portal_token,
            submission=submission,
        )
        payload = cls.build_photo_submission_payload(
            lead=lead,
            wf=wf,
            submission=submission,
            assigner=assigner,
            technician=technician,
        )
        payload_serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        recipient_phone = payload["assignerphone"]
        tech_raw_phone = (
            (technician.phone_number or (technician.user.phone_number if technician.user else ""))
            if technician
            else ""
        )
        normalized_tech_phone = cls.normalize_phone(tech_raw_phone)

        result = None
        if not assigner or (tech_id and assigner.id == tech_id):
            err_msg = "Assigning CRM user could not be identified (cannot route assigner alert to technician)."
            logger.warning(
                "Skipping measurement_photos_submitted dispatch for lead=%s sub=%s: missing non-technician assigner",
                lead.id,
                getattr(submission, "id", None),
            )
            log_entry = WhatsAppNotificationLog(
                organization_id=org_id,
                lead_id=lead.id,
                employee_id=None,
                webhook_config_id=webhook_cfg.id,
                recipient_phone="",
                event_type=canonical_event,
                payload_json=payload_serialized,
                status="FAILED",
                http_status=None,
                response_body=None,
                error_message=err_msg,
                assignment_generation=current_gen,
                retry_count=previous_retry_count,
                retried_from_id=retried_from_id,
                created_by_id=None,
                created_at=datetime.utcnow(),
                sent_at=None,
            )
        elif not recipient_phone:
            err_msg = "Assigning CRM user has no valid registered mobile number for WhatsApp."
            logger.warning(
                "Skipping measurement_photos_submitted dispatch for lead=%s assigner=%s: invalid or missing phone",
                lead.id,
                assigner.id,
            )
            log_entry = WhatsAppNotificationLog(
                organization_id=org_id,
                lead_id=lead.id,
                employee_id=assigner.id,
                webhook_config_id=webhook_cfg.id,
                recipient_phone="",
                event_type=canonical_event,
                payload_json=payload_serialized,
                status="FAILED",
                http_status=None,
                response_body=None,
                error_message=err_msg,
                assignment_generation=current_gen,
                retry_count=previous_retry_count,
                retried_from_id=retried_from_id,
                created_by_id=assigner.id,
                created_at=datetime.utcnow(),
                sent_at=None,
            )
        elif normalized_tech_phone and recipient_phone == normalized_tech_phone:
            err_msg = "Assigner mobile number matches the assigned technician; notification skipped to prevent notifying technician."
            logger.warning(
                "Skipping measurement_photos_submitted dispatch for lead=%s assigner=%s: matches technician phone",
                lead.id,
                assigner.id,
            )
            log_entry = WhatsAppNotificationLog(
                organization_id=org_id,
                lead_id=lead.id,
                employee_id=assigner.id,
                webhook_config_id=webhook_cfg.id,
                recipient_phone="",
                event_type=canonical_event,
                payload_json=payload_serialized,
                status="FAILED",
                http_status=None,
                response_body=None,
                error_message=err_msg,
                assignment_generation=current_gen,
                retry_count=previous_retry_count,
                retried_from_id=retried_from_id,
                created_by_id=assigner.id,
                created_at=datetime.utcnow(),
                sent_at=None,
            )
        else:
            result = cls._post_webhook(webhook_cfg.webhook_url.strip(), payload)
            now_dt = datetime.utcnow()
            logger.info(
                "Dispatched measurement_photos_submitted alert lead=%s sub=%s assigner=%s ok=%s http=%s",
                lead.id,
                getattr(submission, "id", None),
                assigner.id,
                result.get("ok"),
                result.get("http_status"),
            )
            log_entry = WhatsAppNotificationLog(
                organization_id=org_id,
                lead_id=lead.id,
                employee_id=assigner.id,
                webhook_config_id=webhook_cfg.id,
                recipient_phone=recipient_phone,
                event_type=canonical_event,
                payload_json=payload_serialized,
                status="SENT" if result["ok"] else "FAILED",
                http_status=result["http_status"],
                response_body=result["response_body"],
                error_message=result["error_message"],
                assignment_generation=current_gen,
                retry_count=previous_retry_count,
                retried_from_id=retried_from_id,
                created_by_id=assigner.id,
                created_at=now_dt,
                sent_at=now_dt if result["ok"] else None,
            )

        target_label = assigner.name if assigner else "assigning user"
        try:
            db.session.add(log_entry)
            if log_entry.status == "SENT":
                log_lead_event(
                    lead.id,
                    "whatsapp_measurement_photos_sent",
                    f"WhatsApp photo submission alert sent to {target_label}.",
                    "📸",
                    assigner.id if assigner else None,
                    org_id,
                )
            else:
                log_lead_event(
                    lead.id,
                    "whatsapp_measurement_photos_failed",
                    f"WhatsApp photo submission alert failed for {target_label}: {log_entry.error_message}",
                    "⚠️",
                    assigner.id if assigner else None,
                    org_id,
                )
            db.session.commit()
        except Exception as commit_exc:
            db.session.rollback()
            logger.exception("Failed persisting measurement_photos_submitted log for lead=%s", lead.id)
            if result and (result.get("ok") or result.get("timed_out")):
                try:
                    fallback_unknown = WhatsAppNotificationLog(
                        organization_id=org_id,
                        lead_id=lead.id,
                        employee_id=assigner.id if assigner else None,
                        webhook_config_id=webhook_cfg.id,
                        recipient_phone=recipient_phone,
                        event_type=canonical_event,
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
                        created_by_id=assigner.id if assigner else None,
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
    def resolve_log_canonical_event(cls, log_row: WhatsAppNotificationLog) -> str:
        """Resolve the underlying canonical event type even for legacy MANUAL_RETRY chains."""
        cur = log_row
        visited = set()
        while cur and cur.id not in visited:
            visited.add(cur.id)
            if cur.event_type != "MANUAL_RETRY":
                canonical = cls.canonical_event_type(cur.event_type)
                if canonical in cls.EVENT_REGISTRY:
                    return canonical
            if cur.webhook_config_id:
                cfg = WhatsMarketingWebhookConfig.query.filter_by(
                    id=cur.webhook_config_id, organization_id=cur.organization_id
                ).first()
                if cfg and cfg.event_type in cls.EVENT_REGISTRY:
                    return cfg.event_type
            if not cur.retried_from_id:
                break
            cur = WhatsAppNotificationLog.query.filter_by(
                id=cur.retried_from_id, organization_id=cur.organization_id
            ).first()
        return "measurement_assignment"

    @classmethod
    def retry_notification(
        cls, org_id: int, log_id: int, actor_id: Optional[int] = None
    ) -> WhatsAppNotificationLog:
        """
        Manually retry a FAILED or expired RETRY_IN_PROGRESS notification within tenant scope.
        Dispatches strictly to the webhook configured for the log's original event type.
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
        elif orig.status != "FAILED":
            raise ValueError("Only failed or expired retry notifications can be retried.")

        existing_child_terminal = WhatsAppNotificationLog.query.filter(
            WhatsAppNotificationLog.organization_id == org_id,
            WhatsAppNotificationLog.retried_from_id == orig.id,
            WhatsAppNotificationLog.status.in_(("SENT", "UNKNOWN")),
        ).first()
        if existing_child_terminal:
            raise ValueError("A retry for this notification already completed or requires reconciliation.")

        canonical_event = cls.resolve_log_canonical_event(orig)
        event_aliases = cls._aliases_for_canonical(canonical_event)
        superseding_terminal = WhatsAppNotificationLog.query.filter(
            WhatsAppNotificationLog.organization_id == org_id,
            WhatsAppNotificationLog.lead_id == orig.lead_id,
            WhatsAppNotificationLog.event_type.in_(event_aliases),
            WhatsAppNotificationLog.id > orig.id,
            WhatsAppNotificationLog.status.in_(("SENT", "UNKNOWN")),
        ).first()
        if superseding_terminal:
            raise ValueError("A newer WhatsApp notification already succeeded or is pending reconciliation.")

        webhook_cfg = cls.get_event_webhook(org_id, canonical_event, only_enabled=True)
        if not webhook_cfg:
            raise ValueError(
                f"WhatsMarketing webhook for '{cls.event_label(canonical_event)}' is currently disabled or missing."
            )

        lead = Lead.query.filter_by(id=orig.lead_id, organization_id=org_id, is_deleted=False).first()
        wf = LeadWorkflow.query.filter_by(lead_id=orig.lead_id, organization_id=org_id).first()
        if not lead or not wf:
            raise ValueError("Associated lead workflow not found.")

        is_assignment_event = canonical_event == "measurement_assignment"
        is_photo_submit_event = canonical_event == "measurement_photos_submitted"
        assignee_id = orig.employee_id if is_photo_submit_event else (orig.employee_id or wf.measurement_assigned_to_id)
        assignee = (
            Employee.query.filter_by(id=assignee_id, organization_id=org_id, is_deleted=False).first()
            if assignee_id
            else None
        )
        if not assignee:
            raise ValueError(
                "No valid assigning CRM user found to retry WhatsApp delivery."
                if is_photo_submit_event
                else "No valid technician assigned to retry WhatsApp delivery."
            )
        current_gen = orig.assignment_generation or wf.measurement_assignment_version or 1
        if is_assignment_event:
            wf_gen = wf.measurement_assignment_version or 1
            if (
                wf.measurement_status != "SCHEDULED"
                or wf.measurement_assigned_to_id != assignee.id
                or wf_gen != current_gen
            ):
                raise ValueError(
                    "Cannot retry measurement assignment alert: assignment is no longer active or has been superseded."
                )

        # Atomically claim this record with an expiring lease (and rotate active portal token if needed)
        claim_token = uuid.uuid4().hex
        lease_secs = cls.get_retry_lease_seconds()
        orig.status = "RETRY_IN_PROGRESS"
        orig.retry_claimed_at = now_utc
        orig.retry_lease_expires_at = now_utc + timedelta(seconds=lease_secs)
        orig.retry_claim_token = claim_token
        orig.updated_at = now_utc

        target_raw_phone = assignee.phone_number or (assignee.user.phone_number if assignee.user else "")
        normalized_target_phone = cls.normalize_phone(target_raw_phone)
        fresh_portal_token = ""
        if is_assignment_event and normalized_target_phone:
            from services.measurement_portal_service import MeasurementPortalService

            _tok_row, fresh_raw_tok = MeasurementPortalService.issue_token_for_assignment(
                org_id=org_id,
                lead=lead,
                wf=wf,
                expected_employee_id=assignee.id,
                expected_generation=current_gen,
                actor_id=actor_id,
                rotate=True,
            )
            if not _tok_row or not fresh_raw_tok:
                db.session.rollback()
                raise ValueError(
                    "Cannot retry measurement assignment alert: portal submission already completed or assignment is inactive."
                )
            fresh_portal_token = fresh_raw_tok

        db.session.commit()

        coordinator = (
            Employee.query.filter_by(id=actor_id, organization_id=org_id, is_deleted=False).first()
            if actor_id
            else None
        )

        # Preserve historical event snapshot if stored (e.g. cancellation reason); NEVER reuse logged tokens
        payload = None
        if orig.payload_json:
            try:
                loaded = json.loads(orig.payload_json)
                if isinstance(loaded, dict):
                    payload = loaded
                    if is_photo_submit_event:
                        payload["assignerphone"] = normalized_target_phone
                        payload["assignername"] = (assignee.name or "").strip() or "Coordinator"
                    else:
                        payload["technicianphone"] = normalized_target_phone
                        payload["technicianname"] = (assignee.name or "").strip() or "Technician"
                    if is_assignment_event:
                        payload["portalurl"] = cls.REDACTED_PORTAL_URL
                    else:
                        payload.pop("portalurl", None)
            except (ValueError, TypeError):
                payload = None
        if payload is None:
            if is_photo_submit_event:
                from model import MeasurementSubmission

                sub = (
                    MeasurementSubmission.query.filter_by(
                        organization_id=org_id,
                        lead_id=lead.id,
                        assignment_generation=current_gen,
                    )
                    .order_by(MeasurementSubmission.id.desc())
                    .first()
                )
                tech_emp = (
                    Employee.query.filter_by(id=wf.measurement_assigned_to_id, organization_id=org_id).first()
                    if wf.measurement_assigned_to_id
                    else None
                )
                payload = cls.build_photo_submission_payload(lead, wf, sub, assignee, tech_emp)
            else:
                payload = cls.build_measurement_payload(
                    lead,
                    wf,
                    assignee,
                    coordinator=coordinator,
                    portal_url=(cls.REDACTED_PORTAL_URL if is_assignment_event else None),
                    include_portal_url=is_assignment_event,
                )

        stored_payload = cls._redact_payload_for_storage(payload)
        payload_serialized = json.dumps(stored_payload, ensure_ascii=False, sort_keys=True)
        recipient_phone = (
            stored_payload.get("assignerphone", "")
            if is_photo_submit_event
            else stored_payload.get("technicianphone", "")
        )
        event_lbl = cls.event_label(canonical_event)

        result = None
        if not recipient_phone:
            retry_log = WhatsAppNotificationLog(
                organization_id=org_id,
                lead_id=lead.id,
                employee_id=assignee.id,
                webhook_config_id=webhook_cfg.id,
                recipient_phone="",
                event_type=canonical_event,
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
            outbound_payload = dict(stored_payload)
            if is_assignment_event:
                outbound_payload["portalurl"] = fresh_portal_token
            else:
                outbound_payload.pop("portalurl", None)

            result = cls._post_webhook(webhook_cfg.webhook_url.strip(), outbound_payload)
            done_dt = datetime.utcnow()
            retry_log = WhatsAppNotificationLog(
                organization_id=org_id,
                lead_id=lead.id,
                employee_id=assignee.id,
                webhook_config_id=webhook_cfg.id,
                recipient_phone=recipient_phone,
                event_type=canonical_event,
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
                    f"WhatsApp alert ({event_lbl}) resent to {assignee.name}.",
                    "📱",
                    actor_id,
                    org_id,
                )
            else:
                log_lead_event(
                    lead.id,
                    "whatsapp_measurement_failed",
                    f"WhatsApp retry ({event_lbl}) failed for {assignee.name}: {retry_log.error_message}",
                    "⚠️",
                    actor_id,
                    org_id,
                )
            db.session.commit()
            return retry_log
        except LookupError:
            db.session.rollback()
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
                    claimed.webhook_config_id = claimed.webhook_config_id or webhook_cfg.id
                    claimed.retry_lease_expires_at = None
                    claimed.retry_claim_token = None
                    claimed.updated_at = datetime.utcnow()
                    claimed.payload_json = payload_serialized
                    claimed.retry_count = (claimed.retry_count or 0) + 1
                    if outcome_uncertain:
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
        canonical_ev = cls.resolve_log_canonical_event(row)

        return {
            "id": row.id,
            "status": row.status,
            "display_status": display_status,
            "is_lease_expired": is_lease_expired,
            "event_type": row.event_type,
            "canonical_event_type": canonical_ev,
            "event_label": cls.event_label(canonical_ev),
            "webhook_config_id": row.webhook_config_id,
            "webhook_name": row.webhook_config.name if row.webhook_config else None,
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
