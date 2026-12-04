"""
services/oms/driver_service.py
Centralized service for Vehicle Type Master, Driver Master, and
OMS order/consignment driver assignment & immutable assignment history.
"""
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from model import (
    db,
    VehicleTypeMaster,
    DriverMaster,
    DriverRecordStatus,
    OrderMaster,
    OrderConsignment,
    OrderDriverAssignmentHistory,
    OrderStatusHistory,
    MasterOrderStatus,
)
from .exceptions import (
    OMSValidationError,
    OMSTransitionError,
    OMSInvariantError,
    OMSTenantIsolationError,
)
from .order_master_service import OrderMasterService


class DriverService:
    """Service managing Vehicle Types, Drivers, and OMS Logistics Assignments."""

    # ── Normalization & Validation Helpers ────────────────────────────────────

    @staticmethod
    def clean_display_text(value: Optional[str]) -> str:
        """Trim outer whitespace and collapse repeated internal spaces."""
        return re.sub(r"\s+", " ", (value or "").strip())

    @classmethod
    def normalize_vehicle_type_name(cls, value: Optional[str]) -> str:
        """Trim, collapse repeated whitespace, and lowercase for uniqueness checks."""
        return cls.clean_display_text(value).lower()

    @classmethod
    def validate_and_normalize_phone(cls, raw_phone: Optional[str]) -> Tuple[str, str]:
        """Validate phone number and return (formatted_display, canonical_digits)."""
        display = cls.clean_display_text(raw_phone)
        if not display:
            raise OMSValidationError("Phone number is required.")
        if re.search(r"[A-Za-z]", display):
            raise OMSValidationError("Phone number must not contain alphabetic characters.")
        digits = re.sub(r"\D", "", display)
        if len(digits) < 7 or len(digits) > 15:
            raise OMSValidationError("Phone number must contain between 7 and 15 digits.")
        canonical = digits[-10:] if len(digits) > 10 else digits
        return display, canonical

    @classmethod
    def validate_and_normalize_vehicle_number(cls, raw_number: Optional[str]) -> Optional[str]:
        """Validate (when provided) and normalize vehicle registration number; blank returns None."""
        cleaned = re.sub(r"[\s\-]+", "", (raw_number or "").strip()).upper()
        if not cleaned:
            return None
        if not re.fullmatch(r"[A-Z0-9]{4,20}", cleaned):
            raise OMSValidationError("Vehicle number must be 4-20 alphanumeric characters (e.g., GJ01AB1234).")
        if not (re.search(r"[A-Z]", cleaned) and re.search(r"\d", cleaned)):
            raise OMSValidationError("Vehicle number must contain both letters and digits (e.g., GJ01AB1234).")
        return cleaned

    @staticmethod
    def _validate_status(status: Optional[str], default: str = DriverRecordStatus.ACTIVE.value) -> str:
        val = (status or default).strip().upper()
        if val not in (DriverRecordStatus.ACTIVE.value, DriverRecordStatus.INACTIVE.value):
            raise OMSValidationError(f"Invalid status '{status}'. Allowed values: ACTIVE, INACTIVE.")
        return val

    # ── Serializers ───────────────────────────────────────────────────────────

    @staticmethod
    def serialize_vehicle_type(vt: VehicleTypeMaster, driver_count: Optional[int] = None) -> Dict[str, Any]:
        if driver_count is None:
            driver_count = DriverMaster.query.filter_by(
                organization_id=vt.organization_id, vehicle_type_id=vt.id
            ).count()
        return {
            "id": vt.id,
            "display_name": vt.display_name,
            "normalized_name": vt.normalized_name,
            "description": vt.description or "",
            "status": vt.status,
            "is_active": vt.status == DriverRecordStatus.ACTIVE.value,
            "driver_count": int(driver_count),
            "created_at": vt.created_at.strftime("%d %b %Y, %I:%M %p") if vt.created_at else None,
            "updated_at": vt.updated_at.strftime("%d %b %Y, %I:%M %p") if vt.updated_at else None,
        }

    @staticmethod
    def serialize_driver(drv: DriverMaster) -> Dict[str, Any]:
        vt = drv.vehicle_type
        vtype_label = vt.display_name if vt else "—"
        label_parts = [drv.driver_name, drv.phone_number, vtype_label]
        if drv.vehicle_number:
            label_parts.append(drv.vehicle_number)
        return {
            "id": drv.id,
            "driver_code": drv.driver_code,
            "driver_name": drv.driver_name,
            "phone_number": drv.phone_number,
            "vehicle_type_id": drv.vehicle_type_id,
            "vehicle_type_name": vtype_label,
            "vehicle_type_status": vt.status if vt else DriverRecordStatus.INACTIVE.value,
            "vehicle_number": drv.vehicle_number or "",
            "status": drv.status,
            "is_active": drv.status == DriverRecordStatus.ACTIVE.value,
            "display_label": " | ".join(label_parts),
            "created_at": drv.created_at.strftime("%d %b %Y, %I:%M %p") if drv.created_at else None,
            "updated_at": drv.updated_at.strftime("%d %b %Y, %I:%M %p") if drv.updated_at else None,
        }

    # ── Vehicle Type Master CRUD ──────────────────────────────────────────────

    @classmethod
    def list_vehicle_types(
        cls,
        org_id: int,
        q: Optional[str] = None,
        status: Optional[str] = None,
        active_only: bool = False,
    ) -> List[Dict[str, Any]]:
        query = VehicleTypeMaster.query.filter_by(organization_id=org_id)
        if active_only:
            query = query.filter(VehicleTypeMaster.status == DriverRecordStatus.ACTIVE.value)
        elif status:
            query = query.filter(VehicleTypeMaster.status == cls._validate_status(status))

        if q and q.strip():
            like = f"%{q.strip()}%"
            query = query.filter(
                or_(
                    VehicleTypeMaster.display_name.ilike(like),
                    VehicleTypeMaster.normalized_name.ilike(like),
                    VehicleTypeMaster.description.ilike(like),
                )
            )

        vtypes = query.order_by(VehicleTypeMaster.display_name.asc()).all()
        if not vtypes:
            return []

        counts = {}
        vt_ids = [vt.id for vt in vtypes]
        rows = (
            db.session.query(DriverMaster.vehicle_type_id, db.func.count(DriverMaster.id))
            .filter(DriverMaster.organization_id == org_id, DriverMaster.vehicle_type_id.in_(vt_ids))
            .group_by(DriverMaster.vehicle_type_id)
            .all()
        )
        for vt_id, cnt in rows:
            counts[vt_id] = cnt

        return [cls.serialize_vehicle_type(vt, driver_count=counts.get(vt.id, 0)) for vt in vtypes]

    @classmethod
    def create_vehicle_type(
        cls,
        org_id: int,
        display_name: Optional[str],
        description: Optional[str] = None,
        status: Optional[str] = DriverRecordStatus.ACTIVE.value,
        actor_id: Optional[int] = None,
    ) -> VehicleTypeMaster:
        clean_name = cls.clean_display_text(display_name)
        if not clean_name:
            raise OMSValidationError("Vehicle type name is required.")
        if len(clean_name) > 100:
            raise OMSValidationError("Vehicle type name must be 100 characters or fewer.")

        norm_name = cls.normalize_vehicle_type_name(clean_name)
        existing = VehicleTypeMaster.query.filter_by(
            organization_id=org_id, normalized_name=norm_name
        ).first()
        if existing:
            raise OMSValidationError(
                f"Vehicle type '{existing.display_name}' already exists (normalized: '{norm_name}')."
            )

        clean_desc = cls.clean_display_text(description) or None
        st = cls._validate_status(status)

        vt = VehicleTypeMaster(
            organization_id=org_id,
            display_name=clean_name,
            normalized_name=norm_name,
            description=clean_desc,
            status=st,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.session.add(vt)
        try:
            db.session.flush()
        except IntegrityError as exc:
            db.session.rollback()
            raise OMSValidationError(f"Vehicle type '{clean_name}' already exists.") from exc
        return vt

    @classmethod
    def update_vehicle_type(
        cls,
        org_id: int,
        vt_id: int,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        status: Optional[str] = None,
        actor_id: Optional[int] = None,
    ) -> VehicleTypeMaster:
        vt = VehicleTypeMaster.query.filter_by(id=vt_id, organization_id=org_id).first()
        if not vt:
            raise OMSTenantIsolationError("Vehicle type not found.")

        if display_name is not None:
            clean_name = cls.clean_display_text(display_name)
            if not clean_name:
                raise OMSValidationError("Vehicle type name is required.")
            if len(clean_name) > 100:
                raise OMSValidationError("Vehicle type name must be 100 characters or fewer.")
            norm_name = cls.normalize_vehicle_type_name(clean_name)
            dup = (
                VehicleTypeMaster.query
                .filter(
                    VehicleTypeMaster.organization_id == org_id,
                    VehicleTypeMaster.normalized_name == norm_name,
                    VehicleTypeMaster.id != vt.id,
                )
                .first()
            )
            if dup:
                raise OMSValidationError(
                    f"Another vehicle type '{dup.display_name}' already uses normalized value '{norm_name}'."
                )
            vt.display_name = clean_name
            vt.normalized_name = norm_name

        if description is not None:
            vt.description = cls.clean_display_text(description) or None
        if status is not None:
            vt.status = cls._validate_status(status)

        vt.updated_by = actor_id
        vt.updated_at = datetime.utcnow()
        db.session.flush()
        return vt

    @classmethod
    def set_vehicle_type_status(
        cls,
        org_id: int,
        vt_id: int,
        status: Optional[str],
        actor_id: Optional[int] = None,
    ) -> VehicleTypeMaster:
        vt = VehicleTypeMaster.query.filter_by(id=vt_id, organization_id=org_id).first()
        if not vt:
            raise OMSTenantIsolationError("Vehicle type not found.")
        vt.status = cls._validate_status(status)
        vt.updated_by = actor_id
        vt.updated_at = datetime.utcnow()
        db.session.flush()
        return vt

    @classmethod
    def delete_vehicle_type(cls, org_id: int, vt_id: int) -> None:
        vt = VehicleTypeMaster.query.filter_by(id=vt_id, organization_id=org_id).first()
        if not vt:
            raise OMSTenantIsolationError("Vehicle type not found.")
        drv_cnt = DriverMaster.query.filter_by(organization_id=org_id, vehicle_type_id=vt.id).count()
        cons_cnt = OrderConsignment.query.filter_by(organization_id=org_id, vehicle_type_id=vt.id).count()
        if drv_cnt > 0 or cons_cnt > 0:
            raise OMSInvariantError(
                f"Cannot delete vehicle type '{vt.display_name}' because it is referenced by existing driver or logistics records. Deactivate it instead."
            )
        db.session.delete(vt)
        db.session.flush()

    # ── Driver Master CRUD ────────────────────────────────────────────────────

    @staticmethod
    def generate_driver_code(org_id: int) -> str:
        last = (
            DriverMaster.query
            .filter_by(organization_id=org_id)
            .order_by(DriverMaster.id.desc())
            .first()
        )
        next_seq = 1
        if last and last.driver_code and "-" in last.driver_code:
            try:
                next_seq = int(last.driver_code.split("-")[-1]) + 1
            except (TypeError, ValueError):
                next_seq = (last.id or 0) + 1
        elif last:
            next_seq = last.id + 1
        return f"DRV-{next_seq:05d}"

    @classmethod
    def _ensure_no_active_phone_duplicate(
        cls, org_id: int, canonical_phone: str, exclude_driver_id: Optional[int] = None
    ) -> None:
        q = DriverMaster.query.filter_by(
            organization_id=org_id,
            normalized_phone=canonical_phone,
            status=DriverRecordStatus.ACTIVE.value,
        )
        if exclude_driver_id:
            q = q.filter(DriverMaster.id != exclude_driver_id)
        existing = q.first()
        if existing:
            raise OMSValidationError(
                f"An active driver ({existing.driver_name}, {existing.driver_code}) already uses this phone number."
            )

    @classmethod
    def get_summary_counts(cls, org_id: int) -> Dict[str, int]:
        total_drivers = DriverMaster.query.filter_by(organization_id=org_id).count()
        active_drivers = DriverMaster.query.filter_by(
            organization_id=org_id, status=DriverRecordStatus.ACTIVE.value
        ).count()
        inactive_drivers = total_drivers - active_drivers
        total_vehicle_types = VehicleTypeMaster.query.filter_by(organization_id=org_id).count()
        return {
            "total_drivers": total_drivers,
            "active_drivers": active_drivers,
            "inactive_drivers": inactive_drivers,
            "total_vehicle_types": total_vehicle_types,
        }

    @classmethod
    def list_drivers(
        cls,
        org_id: int,
        q: Optional[str] = None,
        vehicle_type_id: Optional[int] = None,
        status: Optional[str] = None,
        active_only: bool = False,
        page: int = 1,
        per_page: int = 15,
    ) -> Dict[str, Any]:
        query = DriverMaster.query.join(
            VehicleTypeMaster,
            (DriverMaster.vehicle_type_id == VehicleTypeMaster.id)
            & (DriverMaster.organization_id == VehicleTypeMaster.organization_id),
        ).filter(DriverMaster.organization_id == org_id)

        if active_only:
            query = query.filter(
                DriverMaster.status == DriverRecordStatus.ACTIVE.value,
                VehicleTypeMaster.status == DriverRecordStatus.ACTIVE.value,
            )
        elif status:
            query = query.filter(DriverMaster.status == cls._validate_status(status))

        if vehicle_type_id:
            query = query.filter(DriverMaster.vehicle_type_id == int(vehicle_type_id))

        if q and q.strip():
            like = f"%{q.strip()}%"
            query = query.filter(
                or_(
                    DriverMaster.driver_name.ilike(like),
                    DriverMaster.driver_code.ilike(like),
                    DriverMaster.phone_number.ilike(like),
                    DriverMaster.vehicle_number.ilike(like),
                    VehicleTypeMaster.display_name.ilike(like),
                )
            )

        total = query.count()
        per_page = max(1, min(int(per_page or 15), 200))
        pages = max(1, (total + per_page - 1) // per_page)
        page = max(1, min(int(page or 1), pages))

        rows = (
            query.order_by(DriverMaster.driver_name.asc(), DriverMaster.id.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
            .all()
        )

        return {
            "drivers": [cls.serialize_driver(d) for d in rows],
            "total": total,
            "page": page,
            "per_page": per_page,
            "pages": pages,
            "summary": cls.get_summary_counts(org_id),
        }

    @classmethod
    def get_driver_detail(cls, org_id: int, driver_id: int) -> Dict[str, Any]:
        drv = DriverMaster.query.filter_by(id=driver_id, organization_id=org_id).first()
        if not drv:
            raise OMSTenantIsolationError("Driver not found.")

        history_rows = (
            OrderDriverAssignmentHistory.query
            .filter(
                OrderDriverAssignmentHistory.organization_id == org_id,
                or_(
                    OrderDriverAssignmentHistory.driver_id == drv.id,
                    OrderDriverAssignmentHistory.previous_driver_id == drv.id,
                ),
            )
            .order_by(OrderDriverAssignmentHistory.assigned_at.desc(), OrderDriverAssignmentHistory.id.desc())
            .limit(50)
            .all()
        )

        history = []
        for h in history_rows:
            ord_obj = h.order
            history.append({
                "id": h.id,
                "order_id": h.order_id,
                "master_order_number": ord_obj.master_order_number if ord_obj else f"ORD-{h.order_id}",
                "client_name": ord_obj.client_name if ord_obj else "—",
                "assignment_action": h.assignment_action,
                "role_in_event": "Assigned" if h.driver_id == drv.id else "Replaced",
                "driver_name": h.driver_name,
                "vehicle_type_name": h.vehicle_type_name,
                "vehicle_number": h.vehicle_number,
                "remarks": h.remarks or "—",
                "assigned_by": h.assigned_by.name if h.assigned_by else "System",
                "assigned_at": h.assigned_at.strftime("%d %b %Y, %I:%M %p") if h.assigned_at else "—",
            })

        data = cls.serialize_driver(drv)
        data["assignment_history"] = history
        return data

    @classmethod
    def create_driver(
        cls,
        org_id: int,
        driver_name: Optional[str],
        phone_number: Optional[str],
        vehicle_type_id: Any,
        vehicle_number: Optional[str] = None,
        status: Optional[str] = DriverRecordStatus.ACTIVE.value,
        actor_id: Optional[int] = None,
    ) -> DriverMaster:
        clean_name = cls.clean_display_text(driver_name)
        if not clean_name:
            raise OMSValidationError("Driver name is required.")
        if len(clean_name) > 120:
            raise OMSValidationError("Driver name must be 120 characters or fewer.")

        display_phone, canonical_phone = cls.validate_and_normalize_phone(phone_number)
        norm_vehicle_no = cls.validate_and_normalize_vehicle_number(vehicle_number)
        st = cls._validate_status(status)

        try:
            vt_id_int = int(vehicle_type_id)
        except (TypeError, ValueError) as exc:
            raise OMSValidationError("Valid vehicle type selection is required.") from exc

        vt = VehicleTypeMaster.query.filter_by(id=vt_id_int, organization_id=org_id).first()
        if not vt:
            raise OMSValidationError("Selected vehicle type does not exist.")
        if vt.status != DriverRecordStatus.ACTIVE.value:
            raise OMSValidationError(f"Vehicle type '{vt.display_name}' is inactive and cannot be assigned to new drivers.")

        if st == DriverRecordStatus.ACTIVE.value:
            cls._ensure_no_active_phone_duplicate(org_id, canonical_phone)

        drv = DriverMaster(
            driver_code=cls.generate_driver_code(org_id),
            organization_id=org_id,
            driver_name=clean_name,
            phone_number=display_phone,
            normalized_phone=canonical_phone,
            vehicle_type_id=vt.id,
            vehicle_number=norm_vehicle_no,
            status=st,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.session.add(drv)
        db.session.flush()
        return drv

    @classmethod
    def update_driver(
        cls,
        org_id: int,
        driver_id: int,
        driver_name: Optional[str] = None,
        phone_number: Optional[str] = None,
        vehicle_type_id: Any = None,
        vehicle_number: Optional[str] = None,
        status: Optional[str] = None,
        actor_id: Optional[int] = None,
    ) -> DriverMaster:
        drv = DriverMaster.query.filter_by(id=driver_id, organization_id=org_id).first()
        if not drv:
            raise OMSTenantIsolationError("Driver not found.")

        if driver_name is not None:
            clean_name = cls.clean_display_text(driver_name)
            if not clean_name:
                raise OMSValidationError("Driver name is required.")
            if len(clean_name) > 120:
                raise OMSValidationError("Driver name must be 120 characters or fewer.")
            drv.driver_name = clean_name

        if phone_number is not None:
            display_phone, canonical_phone = cls.validate_and_normalize_phone(phone_number)
            drv.phone_number = display_phone
            drv.normalized_phone = canonical_phone

        if vehicle_type_id is not None and str(vehicle_type_id).strip() != "":
            try:
                vt_id_int = int(vehicle_type_id)
            except (TypeError, ValueError) as exc:
                raise OMSValidationError("Valid vehicle type selection is required.") from exc
            vt = VehicleTypeMaster.query.filter_by(id=vt_id_int, organization_id=org_id).first()
            if not vt:
                raise OMSValidationError("Selected vehicle type does not exist.")
            if vt_id_int != drv.vehicle_type_id and vt.status != DriverRecordStatus.ACTIVE.value:
                raise OMSValidationError(
                    f"Vehicle type '{vt.display_name}' is inactive and cannot be selected."
                )
            drv.vehicle_type_id = vt.id

        if vehicle_number is not None:
            drv.vehicle_number = cls.validate_and_normalize_vehicle_number(vehicle_number)

        if status is not None:
            drv.status = cls._validate_status(status)

        if drv.status == DriverRecordStatus.ACTIVE.value:
            cls._ensure_no_active_phone_duplicate(org_id, drv.normalized_phone, exclude_driver_id=drv.id)

        drv.updated_by = actor_id
        drv.updated_at = datetime.utcnow()
        db.session.flush()
        return drv

    @classmethod
    def set_driver_status(
        cls,
        org_id: int,
        driver_id: int,
        status: Optional[str],
        actor_id: Optional[int] = None,
    ) -> DriverMaster:
        drv = DriverMaster.query.filter_by(id=driver_id, organization_id=org_id).first()
        if not drv:
            raise OMSTenantIsolationError("Driver not found.")
        st = cls._validate_status(status)
        if st == DriverRecordStatus.ACTIVE.value:
            cls._ensure_no_active_phone_duplicate(org_id, drv.normalized_phone, exclude_driver_id=drv.id)
        drv.status = st
        drv.updated_by = actor_id
        drv.updated_at = datetime.utcnow()
        db.session.flush()
        return drv

    # ── OMS Order / Logistics Driver Assignment ───────────────────────────────

    @classmethod
    def assign_driver_to_order(
        cls,
        org_id: int,
        order_id: int,
        driver_id: Any,
        consignment_id: Optional[int] = None,
        remarks: Optional[str] = None,
        transporter_name: Optional[str] = None,
        pickup_location: Optional[str] = None,
        actor_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Assign or reassign a registered active driver to an OMS Order's transport/consignment
        while preserving immutable assignment history snapshots.
        """
        order = OrderMasterService.lock_order(org_id, order_id)
        if order.status == MasterOrderStatus.CANCELLED.value:
            raise OMSTransitionError("Cannot assign a driver to a cancelled order.")

        try:
            drv_id_int = int(driver_id)
        except (TypeError, ValueError) as exc:
            raise OMSValidationError("Please select a valid driver.") from exc

        driver = DriverMaster.query.filter_by(id=drv_id_int, organization_id=org_id).first()
        if not driver:
            raise OMSTenantIsolationError("Selected driver does not exist in your organization.")
        if driver.status != DriverRecordStatus.ACTIVE.value:
            raise OMSValidationError(
                f"Driver '{driver.driver_name}' is inactive and cannot be newly assigned."
            )
        vt = driver.vehicle_type
        if not vt or vt.status != DriverRecordStatus.ACTIVE.value:
            raise OMSValidationError(
                f"Driver '{driver.driver_name}' has an inactive vehicle type and cannot be newly assigned."
            )

        cons = None
        if consignment_id:
            cons = OrderConsignment.query.filter_by(
                id=int(consignment_id), order_id=order.id, organization_id=org_id, is_deleted=False
            ).first()
            if not cons:
                raise OMSTenantIsolationError("Selected consignment not found on this order.")
        else:
            cons = next((c for c in order.consignments if not c.is_deleted), None)

        if not cons:
            now_str = datetime.utcnow().strftime("%Y%m%d%H%M%S")
            cons = OrderConsignment(
                order_id=order.id,
                organization_id=org_id,
                consignment_number=f"GLS-TRP-{now_str}-{order.id}",
                transporter_name=cls.clean_display_text(transporter_name) or "Company Fleet",
                pickup_location=cls.clean_display_text(pickup_location) or None,
                status="SCHEDULED",
            )
            db.session.add(cons)
            db.session.flush()
        else:
            if transporter_name and cls.clean_display_text(transporter_name):
                cons.transporter_name = cls.clean_display_text(transporter_name)
            elif not cons.transporter_name:
                cons.transporter_name = "Company Fleet"
            if pickup_location and cls.clean_display_text(pickup_location):
                cons.pickup_location = cls.clean_display_text(pickup_location)

        previous_driver_id = cons.driver_id
        action = "REASSIGNED" if (previous_driver_id and previous_driver_id != driver.id) else "ASSIGNED"

        # Update active consignment snapshot & FK references
        cons.driver_id = driver.id
        cons.vehicle_type_id = vt.id
        cons.vehicle_type_name = vt.display_name
        cons.driver_name = driver.driver_name
        cons.driver_contact = driver.phone_number
        cons.vehicle_number = driver.vehicle_number or None

        clean_remarks = cls.clean_display_text(remarks) or None
        hist = OrderDriverAssignmentHistory(
            organization_id=org_id,
            order_id=order.id,
            consignment_id=cons.id,
            driver_id=driver.id,
            previous_driver_id=previous_driver_id,
            driver_code=driver.driver_code,
            driver_name=driver.driver_name,
            driver_phone=driver.phone_number,
            vehicle_type_name=vt.display_name,
            vehicle_number=driver.vehicle_number or None,
            assignment_action=action,
            remarks=clean_remarks,
            assigned_by_id=actor_id,
            assigned_at=datetime.utcnow(),
        )
        db.session.add(hist)

        veh_suffix = f" · {driver.vehicle_number}" if driver.vehicle_number else ""
        timeline_msg = (
            f"Driver {action.lower()}: {driver.driver_name} ({driver.phone_number}) · "
            f"{vt.display_name}{veh_suffix}"
        )
        if clean_remarks:
            timeline_msg += f" — {clean_remarks}"
        db.session.add(
            OrderStatusHistory(
                order_id=order.id,
                organization_id=org_id,
                status_type="LOGISTICS",
                from_status=cons.status,
                to_status=cons.status,
                remarks=timeline_msg,
                changed_by_id=actor_id,
            )
        )
        db.session.flush()

        return {
            "consignment": cons,
            "history": hist,
            "driver": cls.serialize_driver(driver),
            "action": action,
        }
