"""
services/measurement_portal_service.py
Secure token-based zero-login Technician Mobile Measurement Portal service.
Handles CSPRNG token issuance & SHA-256 hashing, strict assignment/expiry/revocation/tenant checks,
magic-byte verified private image uploads, atomic workflow completion, and CRM-side submission summaries.
"""
import hashlib
import logging
import os
import re
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from flask import current_app, has_app_context, url_for
from PIL import Image, UnidentifiedImageError
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError
from werkzeug.utils import secure_filename

from model import (
    db,
    CRMDocument,
    Employee,
    Lead,
    LeadWorkflow,
    MeasurementPortalToken,
    MeasurementSubmission,
    Organization,
)
from services.org_limits import reserve_storage_usage
from utils.lead_log import log_lead_event
from utils.notifications import create_notification

_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{24,128}$")


class PortalAccessError(Exception):
    """Structured access/validation error for public technician portal routes (never leaks internals)."""

    def __init__(
        self,
        code: str,
        status_code: int,
        title: str,
        message: str,
    ):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.title = title
        self.message = message


class MeasurementPortalService:
    """Manages expiring technician measurement portal tokens, uploads, and CRM status summaries."""

    DEFAULT_TOKEN_TTL_HOURS = 168  # 7 days
    MAX_UPLOAD_PHOTOS = 12
    MAX_PHOTO_BYTES = 50 * 1024 * 1024  # 50 MB per photo
    MAX_REQUEST_OVERHEAD_BYTES = 4 * 1024 * 1024  # 4 MB for multipart headers, CSRF, remarks
    MAX_PORTAL_REQUEST_BYTES = (MAX_UPLOAD_PHOTOS * MAX_PHOTO_BYTES) + MAX_REQUEST_OVERHEAD_BYTES  # 604 MB
    MAX_IMAGE_PIXELS = 64_000_000  # 64 MP: covers 12MP-50MP smartphone photos while bounding decode RAM against bombs

    ALLOWED_IMAGE_EXTENSIONS = {
        "jpg",
        "jpeg",
        "png",
        "webp",
        "gif",
        "heic",
        "heif",
        "avif",
    }
    ALLOWED_IMAGE_MIMES = {
        "image/jpeg",
        "image/jpg",
        "image/pjpeg",
        "image/png",
        "image/x-png",
        "image/webp",
        "image/gif",
        "image/heic",
        "image/heif",
        "image/heic-sequence",
        "image/heif-sequence",
        "image/x-heic",
        "image/x-heif",
        "image/avif",
        "image/avif-sequence",
        "image/x-avif",
    }
    GENERIC_UPLOAD_MIMES = {
        "",
        "application/octet-stream",
        "binary/octet-stream",
        "image/*",
    }
    CANONICAL_EXT_MAP = {
        "jpeg": "jpg",
        "jpg": "jpg",
        "png": "png",
        "webp": "webp",
        "gif": "gif",
        "heic": "heic",
        "heif": "heif",
        "avif": "avif",
    }
    PIL_FORMAT_TO_EXT = {
        "JPEG": "jpg",
        "PNG": "png",
        "WEBP": "webp",
        "GIF": "gif",
        "AVIF": "avif",
        "HEIF": "heic",
    }

    @classmethod
    def _get_positive_int_setting(cls, key: str, default: int, *, min_val: int = 1) -> int:
        raw = None
        if has_app_context():
            raw = current_app.config.get(key)
        if raw is None:
            raw = os.environ.get(key)
        if raw is None:
            return default
        try:
            return max(min_val, int(raw))
        except (TypeError, ValueError):
            return default

    @classmethod
    def get_max_upload_photos(cls) -> int:
        return cls._get_positive_int_setting("PORTAL_MAX_UPLOAD_PHOTOS", cls.MAX_UPLOAD_PHOTOS, min_val=1)

    @classmethod
    def get_max_photo_bytes(cls) -> int:
        return cls._get_positive_int_setting("PORTAL_MAX_PHOTO_BYTES", cls.MAX_PHOTO_BYTES, min_val=1024)

    @classmethod
    def get_max_request_overhead_bytes(cls) -> int:
        return cls._get_positive_int_setting(
            "PORTAL_MAX_REQUEST_OVERHEAD_BYTES", cls.MAX_REQUEST_OVERHEAD_BYTES, min_val=1024
        )

    @classmethod
    def get_max_portal_request_bytes(cls) -> int:
        raw = None
        if has_app_context():
            raw = current_app.config.get("PORTAL_MAX_CONTENT_LENGTH")
        if raw is None:
            raw = os.environ.get("PORTAL_MAX_CONTENT_LENGTH")
        if raw is not None:
            try:
                return max(1024, int(raw))
            except (TypeError, ValueError):
                pass
        return (cls.get_max_upload_photos() * cls.get_max_photo_bytes()) + cls.get_max_request_overhead_bytes()

    @classmethod
    def get_max_image_pixels(cls) -> int:
        return cls._get_positive_int_setting("PORTAL_MAX_IMAGE_PIXELS", cls.MAX_IMAGE_PIXELS, min_val=1_000_000)

    @staticmethod
    def hash_token(raw_token: str) -> str:
        return hashlib.sha256((raw_token or "").encode("utf-8")).hexdigest()

    @classmethod
    def get_public_base_url(cls) -> str:
        """Return validated, normalized public CRM origin from config/environment."""
        from config import Config

        raw = None
        if has_app_context():
            raw = current_app.config.get("PUBLIC_BASE_URL")
        if not raw:
            raw = os.environ.get("PUBLIC_BASE_URL") or getattr(Config, "PUBLIC_BASE_URL", None)
        cleaned = str(raw or "").strip().rstrip("/")
        parsed = urlparse(cleaned)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Invalid PUBLIC_BASE_URL configuration.")
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")

    @classmethod
    def build_portal_url(cls, raw_token: str) -> str:
        """Build complete absolute technician portal URL without exposing tokens in logs."""
        clean_tok = (raw_token or "").strip()
        if not _TOKEN_PATTERN.match(clean_tok):
            raise ValueError("Invalid measurement portal token for URL generation.")
        if has_app_context():
            try:
                rel_path = url_for("measurement_portal.view_portal", token=clean_tok, _external=False)
            except Exception:
                rel_path = f"/measurement-portal/{clean_tok}"
        else:
            rel_path = f"/measurement-portal/{clean_tok}"
        if not rel_path.startswith("/"):
            rel_path = "/" + rel_path
        return f"{cls.get_public_base_url()}{rel_path}"

    @classmethod
    def issue_token_for_assignment(
        cls,
        org_id: int,
        lead: Lead,
        wf: LeadWorkflow,
        *,
        expected_employee_id: int,
        expected_generation: int,
        actor_id: Optional[int] = None,
        rotate: bool = True,
    ) -> Tuple[Optional[MeasurementPortalToken], Optional[str]]:
        """
        Issue or rotate a portal token only if wf still matches the active expected assignment
        and no submission has already been recorded for this assignment generation.
        """
        if not wf or wf.measurement_status != "SCHEDULED":
            return None, None
        wf_gen = wf.measurement_assignment_version or 1
        if wf.measurement_assigned_to_id != expected_employee_id or wf_gen != expected_generation:
            return None, None

        try:
            submitted = (
                MeasurementPortalToken.query.filter(
                    MeasurementPortalToken.organization_id == org_id,
                    MeasurementPortalToken.lead_id == lead.id,
                    MeasurementPortalToken.assignment_generation == expected_generation,
                    MeasurementPortalToken.submitted_at.isnot(None),
                )
                .first()
            )
            if submitted:
                return None, None
        except (OperationalError, ProgrammingError):
            return None, None

        return cls.issue_token_for_workflow(
            org_id, lead, wf, actor_id=actor_id, rotate=rotate
        )

    @classmethod
    def get_token_ttl_hours(cls) -> int:
        raw = None
        if has_app_context():
            raw = current_app.config.get("MEASUREMENT_PORTAL_TOKEN_TTL_HOURS")
        if raw is None:
            raw = os.environ.get("MEASUREMENT_PORTAL_TOKEN_TTL_HOURS")
        try:
            val = int(raw) if raw is not None else cls.DEFAULT_TOKEN_TTL_HOURS
            return max(1, val)
        except (TypeError, ValueError):
            return cls.DEFAULT_TOKEN_TTL_HOURS

    @classmethod
    def revoke_active_tokens(
        cls,
        org_id: int,
        lead_id: int,
        *,
        reason: str,
        exclude_token_id: Optional[int] = None,
    ) -> int:
        """Revoke any open, unsubmitted portal tokens for a lead within organization scope."""
        try:
            q = MeasurementPortalToken.query.filter(
                MeasurementPortalToken.organization_id == org_id,
                MeasurementPortalToken.lead_id == lead_id,
                MeasurementPortalToken.is_revoked.is_(False),
                MeasurementPortalToken.submitted_at.is_(None),
            )
            if exclude_token_id is not None:
                q = q.filter(MeasurementPortalToken.id != exclude_token_id)
            now_utc = datetime.utcnow()
            count = 0
            for tok in q.all():
                tok.is_revoked = True
                tok.revoked_at = now_utc
                tok.revoked_reason = (reason or "Revoked")[:200]
                count += 1
            return count
        except (OperationalError, ProgrammingError):
            return 0

    @classmethod
    def issue_token_for_workflow(
        cls,
        org_id: int,
        lead: Lead,
        wf: LeadWorkflow,
        actor_id: Optional[int] = None,
        *,
        rotate: bool = False,
    ) -> Tuple[Optional[MeasurementPortalToken], Optional[str]]:
        """
        Issue (or refresh expiry on) an unguessable technician portal token bound to the current assignment.
        Only the SHA-256 hash is persisted. Returns (token_row, raw_token_or_None).
        """
        if not wf or not wf.measurement_assigned_to_id or wf.measurement_status != "SCHEDULED":
            return None, None

        emp_id = wf.measurement_assigned_to_id
        gen = wf.measurement_assignment_version or 1
        now_utc = datetime.utcnow()
        ttl_delta = timedelta(hours=cls.get_token_ttl_hours())
        base_anchor = wf.measurement_scheduled_at if (wf.measurement_scheduled_at and wf.measurement_scheduled_at > now_utc) else now_utc
        new_expiry = base_anchor + ttl_delta

        # Always revoke any stale unsubmitted tokens from prior technicians or earlier assignment versions
        try:
            stale = MeasurementPortalToken.query.filter(
                MeasurementPortalToken.organization_id == org_id,
                MeasurementPortalToken.lead_id == lead.id,
                MeasurementPortalToken.is_revoked.is_(False),
                MeasurementPortalToken.submitted_at.is_(None),
                db.or_(
                    MeasurementPortalToken.employee_id != emp_id,
                    MeasurementPortalToken.assignment_generation != gen,
                ),
            ).all()
            for row in stale:
                row.is_revoked = True
                row.revoked_at = now_utc
                row.revoked_reason = "Assignment updated or reassigned"

            if not rotate:
                existing_active = MeasurementPortalToken.query.filter(
                    MeasurementPortalToken.organization_id == org_id,
                    MeasurementPortalToken.lead_id == lead.id,
                    MeasurementPortalToken.workflow_id == wf.id,
                    MeasurementPortalToken.employee_id == emp_id,
                    MeasurementPortalToken.assignment_generation == gen,
                    MeasurementPortalToken.is_revoked.is_(False),
                    MeasurementPortalToken.submitted_at.is_(None),
                    MeasurementPortalToken.expires_at > now_utc,
                ).order_by(MeasurementPortalToken.id.desc()).first()
                if existing_active:
                    if existing_active.expires_at < new_expiry:
                        existing_active.expires_at = new_expiry
                    return existing_active, None

            # Revoke older active token for this same assignment before issuing a rotated replacement
            if rotate:
                cls.revoke_active_tokens(org_id, lead.id, reason="Token rotated on assignment update")

            raw_token = secrets.token_urlsafe(32)
            tok_row = MeasurementPortalToken(
                organization_id=org_id,
                lead_id=lead.id,
                workflow_id=wf.id,
                employee_id=emp_id,
                assignment_generation=gen,
                token_hash=cls.hash_token(raw_token),
                expires_at=new_expiry,
                is_revoked=False,
                created_by_id=actor_id,
                created_at=now_utc,
            )
            db.session.add(tok_row)
            db.session.flush()
            return tok_row, raw_token
        except (OperationalError, ProgrammingError):
            return None, None

    @classmethod
    def _build_portal_view_data(
        cls,
        lead: Lead,
        wf: LeadWorkflow,
        emp: Employee,
        tok: MeasurementPortalToken,
        submission: Optional[MeasurementSubmission] = None,
    ) -> Dict[str, Any]:
        year = lead.created_at.year if lead.created_at else datetime.utcnow().year
        lead_code = f"GLS-LEAD-{year}-{lead.id:05d}"

        sched_dt = wf.measurement_scheduled_at
        fallback_addr = ", ".join(
            [p.strip() for p in (lead.address, lead.city, lead.state, lead.pincode) if p and p.strip()]
        )
        site_address = (wf.measurement_site_address or "").strip() or fallback_addr or "Site address pending"
        requirements = (wf.requirement_summary or lead.notes or "").strip() or "No additional specifications provided."
        instructions = (wf.measurement_remarks or "").strip() or "No special instructions noted."

        sub_photos = []
        if submission:
            for d in submission.documents:
                sub_photos.append({
                    "name": d.original_name,
                    "file_type": (d.file_type or "").upper(),
                    "file_size_kb": round((d.file_size or 0) / 1024, 1),
                })

        max_photos = cls.get_max_upload_photos()
        max_photo_bytes = cls.get_max_photo_bytes()
        max_request_bytes = cls.get_max_portal_request_bytes()
        max_photo_mb_raw = max_photo_bytes / (1024 * 1024)
        max_photo_mb = int(max_photo_mb_raw) if max_photo_mb_raw.is_integer() else round(max_photo_mb_raw, 1)

        return {
            "lead_code": lead_code,
            "customer_name": (lead.name or "").strip() or "Customer",
            "customer_phone": (lead.phone_number or "").strip() or "Not provided",
            "site_address": site_address,
            "measurement_date": sched_dt.strftime("%d %b %Y") if sched_dt else "TBD",
            "measurement_time": sched_dt.strftime("%I:%M %p") if sched_dt else "TBD",
            "technician_name": (emp.name or "").strip() or "Technician",
            "instructions": instructions,
            "requirements": requirements,
            "expires_display": tok.expires_at.strftime("%d %b %Y, %I:%M %p") if tok.expires_at else "—",
            "already_submitted": submission is not None,
            "max_photos": max_photos,
            "max_photo_bytes": max_photo_bytes,
            "max_photo_mb": max_photo_mb,
            "max_request_bytes": max_request_bytes,
            "upload_config": {
                "maxPhotos": max_photos,
                "maxPhotoBytes": max_photo_bytes,
                "maxPhotoMb": max_photo_mb,
                "maxRequestBytes": max_request_bytes,
                "allowedExts": sorted(cls.ALLOWED_IMAGE_EXTENSIONS),
                "allowedMimes": sorted(cls.ALLOWED_IMAGE_MIMES),
            },
            "submission": (
                {
                    "submitted_at_display": (
                        submission.submitted_at.strftime("%d %b %Y, %I:%M %p")
                        if submission.submitted_at
                        else "—"
                    ),
                    "remarks": (submission.remarks or "").strip(),
                    "photo_count": submission.photo_count or len(sub_photos),
                    "photos": sub_photos,
                }
                if submission
                else None
            ),
        }

    @classmethod
    def resolve_portal_context(
        cls,
        raw_token: str,
        *,
        for_submission: bool = False,
        touch_open: bool = False,
    ) -> Tuple[MeasurementPortalToken, Dict[str, Any]]:
        """
        Validate portal token strictly across expiry, revocation, org active status,
        lead existence, and technician ownership.
        Never exposes internal sequential IDs or token hashes in errors.
        """
        clean_tok = (raw_token or "").strip()
        if not _TOKEN_PATTERN.match(clean_tok):
            raise PortalAccessError(
                "invalid",
                404,
                "Invalid Measurement Link",
                "This measurement portal link is invalid or malformed.",
            )

        tok_hash = cls.hash_token(clean_tok)
        query = MeasurementPortalToken.query.filter_by(token_hash=tok_hash)
        if for_submission:
            query = query.with_for_update()
        tok = query.first()
        if not tok:
            raise PortalAccessError(
                "invalid",
                404,
                "Measurement Link Not Found",
                "This measurement link is invalid or no longer available.",
            )

        org = db.session.get(Organization, tok.organization_id)
        if not org or org.is_suspended:
            raise PortalAccessError(
                "suspended",
                403,
                "Workspace Unavailable",
                "This workspace is currently unavailable. Please contact your coordinator.",
            )

        now_utc = datetime.utcnow()
        if tok.is_revoked:
            raise PortalAccessError(
                "revoked",
                410,
                "Measurement Link Revoked",
                "This assignment link is no longer active because the schedule was updated, reassigned, or cancelled.",
            )

        if tok.expires_at <= now_utc:
            raise PortalAccessError(
                "expired",
                410,
                "Measurement Link Expired",
                "This measurement link has expired. Please request a fresh link from your coordinator.",
            )

        lead = Lead.query.filter_by(
            id=tok.lead_id, organization_id=tok.organization_id, is_deleted=False
        ).first()
        if not lead:
            raise PortalAccessError(
                "unavailable",
                404,
                "Lead Unavailable",
                "The requested measurement record is no longer active.",
            )

        wf = LeadWorkflow.query.filter_by(
            id=tok.workflow_id, lead_id=lead.id, organization_id=tok.organization_id
        ).first()
        if not wf:
            raise PortalAccessError(
                "invalid",
                404,
                "Assignment Not Found",
                "The associated measurement schedule could not be found.",
            )

        emp = Employee.query.filter_by(
            id=tok.employee_id, organization_id=tok.organization_id, is_deleted=False
        ).first()
        if not emp:
            raise PortalAccessError(
                "unauthorized",
                403,
                "Technician Access Disabled",
                "This technician profile is inactive or removed from the workspace.",
            )

        if (
            wf.measurement_assigned_to_id != tok.employee_id
            or (wf.measurement_assignment_version or 1) != tok.assignment_generation
        ):
            raise PortalAccessError(
                "reassigned",
                403,
                "Assignment Reassigned",
                "This measurement assignment has changed and is no longer assigned to this link.",
            )

        if wf.sizes_available != "NO" or wf.measurement_status in ("CANCELLED", "NOT_REQUIRED"):
            raise PortalAccessError(
                "cancelled",
                410,
                "Measurement Cancelled",
                "This site measurement appointment was cancelled or marked not required.",
            )

        existing_sub = (
            MeasurementSubmission.query.filter(
                MeasurementSubmission.organization_id == tok.organization_id,
                MeasurementSubmission.lead_id == lead.id,
                db.or_(
                    MeasurementSubmission.portal_token_id == tok.id,
                    db.and_(
                        MeasurementSubmission.workflow_id == wf.id,
                        MeasurementSubmission.assignment_generation == tok.assignment_generation,
                    ),
                ),
            )
            .order_by(MeasurementSubmission.id.desc())
            .first()
        )
        already_completed = bool(
            tok.submitted_at is not None
            or existing_sub is not None
            or wf.measurement_status == "COMPLETED"
        )

        if already_completed:
            if for_submission:
                raise PortalAccessError(
                    "already_submitted",
                    409,
                    "Measurement Already Submitted",
                    "This site measurement has already been submitted and cannot be submitted twice.",
                )
            if existing_sub is None:
                # Coordinator manually completed in CRM before portal submit -> safe read-only confirmation view
                view_data = cls._build_portal_view_data(lead, wf, emp, tok, submission=None)
                view_data["already_submitted"] = True
                view_data["submission"] = {
                    "submitted_at_display": (
                        wf.measurement_completed_at.strftime("%d %b %Y, %I:%M %p")
                        if wf.measurement_completed_at
                        else "Completed"
                    ),
                    "remarks": (wf.measurement_remarks or "").strip(),
                    "photo_count": 0,
                    "photos": [],
                }
                return tok, view_data
            return tok, cls._build_portal_view_data(lead, wf, emp, tok, submission=existing_sub)

        if touch_open:
            tok.first_opened_at = tok.first_opened_at or now_utc
            tok.last_opened_at = now_utc
            db.session.commit()

        return tok, cls._build_portal_view_data(lead, wf, emp, tok, submission=None)

    @classmethod
    def _ensure_image_decoders(cls) -> set[str]:
        """Initialize Pillow and register optional pillow-heif opener when available."""
        Image.init()
        if "HEIF" not in Image.OPEN:
            try:
                import pillow_heif

                pillow_heif.register_heif_opener()
                Image.init()
            except ImportError:
                pass
        return set(Image.OPEN.keys())

    @staticmethod
    def _sniff_image_signature(header: bytes) -> Optional[str]:
        """Detect expected raster image format from initial file bytes before full decoding."""
        if not header or len(header) < 8:
            return None
        if header[:3] == b"\xff\xd8\xff":
            return "JPEG"
        if header[:8] == b"\x89PNG\r\n\x1a\n":
            return "PNG"
        if header[:6] in (b"GIF87a", b"GIF89a"):
            return "GIF"
        if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
            return "WEBP"
        if len(header) >= 12 and header[4:8] == b"ftyp":
            box_size = int.from_bytes(header[0:4], "big")
            end = min(len(header), box_size) if box_size >= 12 else len(header)
            major = header[8:12].lower()
            brands = {major}
            for off in range(16, end - 3, 4):
                brands.add(header[off:off + 4].lower())
            if b"avif" in brands or b"avis" in brands:
                return "AVIF"
            if brands & {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"hevm", b"hevs", b"msf1"}:
                return "HEIF"
            if b"mif1" in brands:
                return "AVIF" if b"av01" in brands else "HEIF"
        return None

    @classmethod
    def _matches_image_magic_bytes(cls, header: bytes, canonical_ext: str) -> bool:
        sniffed = cls._sniff_image_signature(header)
        if not sniffed:
            return False
        ext = (canonical_ext or "").lower()
        if ext in ("jpg", "jpeg"):
            return sniffed == "JPEG"
        if ext in ("heic", "heif"):
            return sniffed in ("HEIF", "AVIF")
        return sniffed == ext.upper()

    @classmethod
    def _decode_and_verify_image(cls, stream: Any, declared_ext: str, safe_name: str) -> str:
        """
        Validate actual image bytes via magic pre-screen plus Pillow structural verify() and pixel load().
        Returns canonical lowercase storage extension derived strictly from the verified image format.
        """
        stream.seek(0)
        header = stream.read(64)
        sniffed_fmt = cls._sniff_image_signature(header)
        if not sniffed_fmt:
            raise ValueError(
                f"File '{safe_name}' failed binary image signature validation and was rejected."
            )

        available_openers = cls._ensure_image_decoders()
        if sniffed_fmt == "HEIF" and "HEIF" not in available_openers:
            raise ValueError(
                f"HEIC/HEIF photo '{safe_name}' could not be verified because the server HEIF decoder "
                "(pillow-heif) is not installed. Please upload JPG, PNG, WEBP, or AVIF, or enable "
                "Most Compatible (JPEG) in iPhone Camera settings."
            )
        if sniffed_fmt == "AVIF" and "AVIF" not in available_openers:
            raise ValueError(
                f"AVIF photo '{safe_name}' could not be verified because AVIF decoding is unavailable on this server."
            )

        allowed_pil_formats = [fmt for fmt in cls.PIL_FORMAT_TO_EXT if fmt in available_openers]
        max_pixels = cls.get_max_image_pixels()
        try:
            stream.seek(0)
            # Single-pass header dimension check before decode without mutating global Pillow state
            with Image.open(stream, formats=allowed_pil_formats) as img:
                detected_format = (img.format or "").upper()
                width, height = img.size
                if width <= 0 or height <= 0 or (width * height) > max_pixels:
                    raise ValueError(
                        f"Image '{safe_name}' exceeds safe pixel resolution limits and was rejected."
                    )
                img.load()
        except Image.DecompressionBombError:
            raise ValueError(
                f"Image '{safe_name}' exceeds safe pixel resolution limits and was rejected."
            )
        except ValueError:
            raise
        except (UnidentifiedImageError, OSError, SyntaxError):
            raise ValueError(
                f"File '{safe_name}' is corrupted or not a valid decodable image and was rejected."
            )
        finally:
            stream.seek(0)

        if detected_format not in cls.PIL_FORMAT_TO_EXT:
            raise ValueError(
                f"Image '{safe_name}' decoded to unsupported format '{detected_format}' and was rejected."
            )
        if detected_format == "HEIF" and declared_ext == "heif":
            return "heif"
        return cls.PIL_FORMAT_TO_EXT[detected_format]

    @classmethod
    def _validate_photo_files(cls, files: List[Any]) -> Tuple[List[Tuple[Any, str, str, int]], int]:
        """Validate uploaded photos by filename safety, MIME screen, size bounds, and full image decoding."""
        candidates = [f for f in (files or []) if f and getattr(f, "filename", "").strip()]
        max_photos = cls.get_max_upload_photos()
        max_photo_bytes = cls.get_max_photo_bytes()
        max_request_bytes = cls.get_max_portal_request_bytes()

        if not candidates:
            raise ValueError("Please attach at least one site measurement photograph before submitting.")
        if len(candidates) > max_photos:
            raise ValueError(f"You can upload at most {max_photos} photos per submission.")

        validated: List[Tuple[Any, str, str, int]] = []
        total_bytes = 0

        for idx, file_obj in enumerate(candidates, start=1):
            raw_name = (getattr(file_obj, "filename", "") or "").strip()
            if "\x00" in raw_name or ".." in raw_name:
                raise ValueError("Invalid filename rejected for security.")
            base_name = os.path.basename(raw_name.replace("\\", "/"))
            safe_name = secure_filename(base_name)
            if not safe_name:
                raise ValueError(
                    f"File #{idx} must have a valid image filename (.jpg, .png, .webp, .gif, .heic, .heif, .avif)."
                )

            ext = ""
            if "." in safe_name:
                ext = safe_name.rsplit(".", 1)[1].lower()
                if ext not in cls.ALLOWED_IMAGE_EXTENSIONS:
                    raise ValueError(
                        f"Unsupported image type '.{ext}'. Allowed formats: JPG, JPEG, PNG, WEBP, GIF, HEIC, HEIF, AVIF."
                    )

            mime = (getattr(file_obj, "mimetype", "") or "").split(";")[0].strip().lower()
            if mime not in cls.GENERIC_UPLOAD_MIMES and mime not in cls.ALLOWED_IMAGE_MIMES:
                raise ValueError("Uploaded file MIME type is not a permitted image format.")

            stream = file_obj.stream
            pos = stream.tell()
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(pos)

            if size <= 0:
                raise ValueError(f"Uploaded file '{safe_name}' is empty.")
            if size > max_photo_bytes:
                max_mb = max_photo_bytes // (1024 * 1024)
                raise ValueError(f"Image '{safe_name}' exceeds the {max_mb} MB per-photo limit.")

            canonical_ext = cls._decode_and_verify_image(stream, ext, safe_name)
            display_name = safe_name if "." in safe_name else f"{safe_name}.{canonical_ext}"

            validated.append((file_obj, display_name, canonical_ext, size))
            total_bytes += size
            if total_bytes > max_request_bytes:
                max_req_mb = max_request_bytes // (1024 * 1024)
                raise ValueError(
                    f"Combined photo size exceeds the {max_req_mb} MB total submission limit."
                )

        return validated, total_bytes

    @classmethod
    def _private_crm_docs_dir(cls) -> str:
        upload_root = (
            (current_app.config.get("PRIVATE_UPLOAD_FOLDER") if has_app_context() else None)
            or (current_app.config.get("UPLOAD_FOLDER") if has_app_context() else None)
            or os.path.join(current_app.root_path if has_app_context() else os.getcwd(), "var", "uploads")
        )
        target_dir = os.path.join(upload_root, "crm_docs")
        os.makedirs(target_dir, exist_ok=True)
        return target_dir

    @classmethod
    def submit_portal_measurement(
        cls,
        raw_token: str,
        files: List[Any],
        remarks: str,
    ) -> Tuple[MeasurementSubmission, Lead, LeadWorkflow]:
        """
        Atomically validate token & photos, store private CRMDocument photos,
        persist MeasurementSubmission, complete LeadWorkflow measurement state,
        and mark token submitted to block replays.
        """
        tok, _ = cls.resolve_portal_context(raw_token, for_submission=True, touch_open=False)
        validated_files, total_bytes = cls._validate_photo_files(files)

        clean_remarks = (remarks or "").strip()
        if len(clean_remarks) > 4000:
            raise ValueError("Technician remarks must be 4000 characters or fewer.")

        lead = Lead.query.filter_by(id=tok.lead_id, organization_id=tok.organization_id).first()
        wf = LeadWorkflow.query.filter_by(id=tok.workflow_id, organization_id=tok.organization_id).first()
        emp = Employee.query.filter_by(id=tok.employee_id, organization_id=tok.organization_id).first()

        now_utc = datetime.utcnow()
        docs_dir = cls._private_crm_docs_dir()
        written_paths: List[str] = []

        try:
            # Atomically verify quota and reserve bytes in the DB transaction before touching disk
            allowed, reason = reserve_storage_usage(
                tok.organization_id, total_bytes, commit=False
            )
            if not allowed:
                raise ValueError(reason or "Organization storage quota exceeded.")

            submission = MeasurementSubmission(
                organization_id=tok.organization_id,
                lead_id=lead.id,
                workflow_id=wf.id,
                employee_id=emp.id,
                portal_token_id=tok.id,
                assignment_generation=tok.assignment_generation,
                remarks=clean_remarks or None,
                photo_count=len(validated_files),
                source="MOBILE_PORTAL",
                submitted_at=now_utc,
            )
            db.session.add(submission)
            db.session.flush()

            for file_obj, safe_orig_name, canonical_ext, size in validated_files:
                server_filename = f"{uuid.uuid4().hex}.{canonical_ext}"
                dest_path = os.path.normpath(os.path.join(docs_dir, server_filename))
                real_dir = os.path.realpath(docs_dir)
                real_dest = os.path.realpath(dest_path)
                if os.path.commonpath([real_dest, real_dir]) != real_dir:
                    raise ValueError("Invalid destination storage path.")

                file_obj.stream.seek(0)
                file_obj.save(dest_path)
                written_paths.append(dest_path)

                doc = CRMDocument(
                    lead_id=lead.id,
                    filename=server_filename,
                    original_name=safe_orig_name[:240],
                    file_type=canonical_ext,
                    file_size=size,
                    description=f"[MEASUREMENT_PHOTO] Portal upload by {emp.name}: {safe_orig_name[:120]}",
                    workflow_category="MEASUREMENT_PHOTO",
                    measurement_submission_id=submission.id,
                    uploaded_by=emp.id,
                    organization_id=tok.organization_id,
                    uploaded_at=now_utc,
                )
                db.session.add(doc)

            tok.submitted_at = now_utc
            tok.last_opened_at = tok.last_opened_at or now_utc

            # Reuse LeadWorkflowService completion semantics without breaking existing CRM completion rules
            from services.lead_workflow_service import LeadWorkflowService

            wf = LeadWorkflowService.complete_measurement(
                org_id=tok.organization_id,
                lead=lead,
                remarks=clean_remarks,
                files=[],
                actor_id=emp.id,
            )

            log_lead_event(
                lead.id,
                "measurement_portal_submitted",
                f"{emp.name} submitted {len(validated_files)} site measurement photo(s) via Mobile Portal.",
                "📸",
                emp.id,
                tok.organization_id,
            )

            notify_recipient = lead.assigned_to or tok.created_by_id or lead.created_by
            if notify_recipient and notify_recipient != emp.id:
                create_notification(
                    recipient_id=notify_recipient,
                    title="Technician Measurement Submitted",
                    message=f"{emp.name} uploaded {len(validated_files)} site photo(s) for lead '{lead.name}'.",
                    link=f"/leads/{lead.id}/workflow",
                    sender_id=emp.id,
                    organization_id=tok.organization_id,
                )

            db.session.commit()

            # Post-commit WhatsMarketing notification to the assigning CRM user (best-effort; never affects submission)
            try:
                from services.whatsmarketing_service import WhatsMarketingService

                WhatsMarketingService.send_measurement_photos_submitted_notification(
                    org_id=tok.organization_id,
                    lead=lead,
                    wf=wf,
                    submission=submission,
                    portal_token=tok,
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "Post-commit WhatsMarketing assigner alert failed for lead=%s",
                    getattr(lead, "id", None),
                )

            return submission, lead, wf
        except IntegrityError:
            db.session.rollback()
            for p in written_paths:
                try:
                    if os.path.exists(p):
                        os.remove(p)
                except OSError:
                    pass
            raise PortalAccessError(
                "already_submitted",
                409,
                "Measurement Already Submitted",
                "This site measurement has already been submitted and cannot be submitted twice.",
            )
        except Exception:
            db.session.rollback()
            for p in written_paths:
                try:
                    if os.path.exists(p):
                        os.remove(p)
                except OSError:
                    pass
            raise

    @classmethod
    def get_crm_portal_summary(
        cls,
        org_id: int,
        lead_id: int,
        wf: Optional[LeadWorkflow],
    ) -> Dict[str, Any]:
        """
        Build safe CRM-side summary of technician portal status & submitted photo albums.
        NEVER exposes raw tokens, token hashes, or portal URLs in CRM responses or HTML.
        """
        empty = {
            "portal_status": {
                "state": "NOT_ISSUED",
                "label": "No Portal Link Issued",
                "expires_display": None,
                "opened_display": None,
                "submitted_display": None,
            },
            "submissions": [],
        }
        if not org_id or not lead_id:
            return empty

        try:
            tok_query = MeasurementPortalToken.query.filter_by(
                organization_id=org_id, lead_id=lead_id
            )
            if wf and wf.measurement_assignment_version:
                gen_tok = (
                    tok_query.filter_by(assignment_generation=wf.measurement_assignment_version)
                    .order_by(MeasurementPortalToken.id.desc())
                    .first()
                )
            else:
                gen_tok = None
            latest_tok = gen_tok or tok_query.order_by(MeasurementPortalToken.id.desc()).first()

            subs = (
                MeasurementSubmission.query.filter_by(organization_id=org_id, lead_id=lead_id)
                .order_by(MeasurementSubmission.submitted_at.desc(), MeasurementSubmission.id.desc())
                .all()
            )
        except (OperationalError, ProgrammingError):
            return empty

        now_utc = datetime.utcnow()
        p_state = "NOT_ISSUED"
        p_label = "Not Issued"
        if latest_tok:
            if latest_tok.submitted_at:
                p_state = "SUBMITTED"
                p_label = "Submitted by Technician"
            elif latest_tok.is_revoked:
                p_state = "REVOKED"
                p_label = "Link Revoked"
            elif latest_tok.expires_at <= now_utc:
                p_state = "EXPIRED"
                p_label = "Link Expired"
            elif latest_tok.first_opened_at:
                p_state = "OPENED"
                p_label = "Opened by Technician"
            else:
                p_state = "ACTIVE"
                p_label = "Portal Link Ready"

        portal_status = {
            "state": p_state,
            "label": p_label,
            "expires_display": (
                latest_tok.expires_at.strftime("%d %b %Y, %I:%M %p")
                if (latest_tok and latest_tok.expires_at)
                else None
            ),
            "opened_display": (
                latest_tok.last_opened_at.strftime("%d %b %Y, %I:%M %p")
                if (latest_tok and latest_tok.last_opened_at)
                else None
            ),
            "submitted_display": (
                latest_tok.submitted_at.strftime("%d %b %Y, %I:%M %p")
                if (latest_tok and latest_tok.submitted_at)
                else None
            ),
        }

        sub_items = []
        for s in subs:
            photos = []
            for d in s.documents:
                photos.append({
                    "id": d.id,
                    "name": d.original_name,
                    "file_type": (d.file_type or "").upper(),
                    "file_size_kb": round((d.file_size or 0) / 1024, 1),
                    "uploaded_at_display": (
                        d.uploaded_at.strftime("%d %b %Y, %I:%M %p") if d.uploaded_at else "—"
                    ),
                })
            sub_items.append({
                "id": s.id,
                "technician_name": s.employee.name if s.employee else "Technician",
                "remarks": (s.remarks or "").strip(),
                "photo_count": len(photos) if photos else (s.photo_count or 0),
                "source": s.source,
                "assignment_generation": s.assignment_generation,
                "submitted_at_display": (
                    s.submitted_at.strftime("%d %b %Y, %I:%M %p") if s.submitted_at else "—"
                ),
                "photos": photos,
            })

        return {
            "portal_status": portal_status,
            "submissions": sub_items,
        }
