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
    DriverVehicle,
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
from utils.india_cities import (
    canonicalize_city_name,
    deduplicate_city_list,
    search_india_cities,
)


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

    @classmethod
    def clean_city(cls, value: Optional[str], org_id: Optional[int] = None) -> Optional[str]:
        raw = cls.clean_display_text(value)
        if not raw:
            return None
        if len(raw) > 100:
            raise OMSValidationError("City name must be 100 characters or fewer.")
        existing = cls.list_driver_cities(org_id) if org_id else None
        return canonicalize_city_name(raw, existing_cities=existing)

    # ── Serializers ───────────────────────────────────────────────────────────

    @staticmethod
    def serialize_vehicle_type(vt: VehicleTypeMaster, driver_count: Optional[int] = None) -> Dict[str, Any]:
        if driver_count is None:
            drv_ids = {
                r[0]
                for r in db.session.query(DriverMaster.id)
                .filter_by(organization_id=vt.organization_id, vehicle_type_id=vt.id)
                .all()
            }
            dv_ids = {
                r[0]
                for r in db.session.query(DriverVehicle.driver_id)
                .filter_by(organization_id=vt.organization_id, vehicle_type_id=vt.id)
                .all()
            }
            driver_count = len(drv_ids | dv_ids)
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
        veh_rows = list(drv.vehicles or [])
        vehicles_list: List[Dict[str, Any]] = []
        for v in veh_rows:
            cvt = v.vehicle_type
            vehicles_list.append({
                "id": v.id,
                "vehicle_type_id": v.vehicle_type_id,
                "vehicle_type_name": cvt.display_name if cvt else "—",
                "vehicle_type_status": cvt.status if cvt else DriverRecordStatus.INACTIVE.value,
                "vehicle_number": v.vehicle_number or "",
                "is_primary": bool(v.is_primary),
                "status": v.status,
                "is_active": v.status == DriverRecordStatus.ACTIVE.value,
            })

        vt = drv.vehicle_type
        if not vehicles_list and drv.vehicle_type_id:
            vehicles_list.append({
                "id": None,
                "vehicle_type_id": drv.vehicle_type_id,
                "vehicle_type_name": vt.display_name if vt else "—",
                "vehicle_type_status": vt.status if vt else DriverRecordStatus.INACTIVE.value,
                "vehicle_number": drv.vehicle_number or "",
                "is_primary": True,
                "status": drv.status,
                "is_active": drv.status == DriverRecordStatus.ACTIVE.value,
            })

        primary_v = next((v for v in vehicles_list if v["is_primary"]), vehicles_list[0] if vehicles_list else None)
        vtype_id = primary_v["vehicle_type_id"] if primary_v else drv.vehicle_type_id
        vtype_label = primary_v["vehicle_type_name"] if primary_v else (vt.display_name if vt else "—")
        vtype_status = primary_v["vehicle_type_status"] if primary_v else (vt.status if vt else DriverRecordStatus.INACTIVE.value)
        vnum_val = primary_v["vehicle_number"] if primary_v else (drv.vehicle_number or "")

        city_display = canonicalize_city_name(drv.city) or "" if drv.city else ""

        label_parts = [drv.driver_name]
        if city_display:
            label_parts.append(city_display)
        label_parts.append(drv.phone_number)
        label_parts.append(vtype_label)
        if vnum_val:
            label_parts.append(vnum_val)
        if len(vehicles_list) > 1:
            extra = len(vehicles_list) - 1
            label_parts.append(f"+{extra} more")

        return {
            "id": drv.id,
            "driver_code": drv.driver_code,
            "driver_name": drv.driver_name,
            "phone_number": drv.phone_number,
            "city": city_display,
            "vehicle_type_id": vtype_id,
            "vehicle_type_name": vtype_label,
            "vehicle_type_status": vtype_status,
            "vehicle_number": vnum_val,
            "vehicles": vehicles_list,
            "vehicle_count": len(vehicles_list),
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

        counts_map: Dict[int, set] = {}
        vt_ids = [vt.id for vt in vtypes]
        for vt_id, drv_id in (
            db.session.query(DriverMaster.vehicle_type_id, DriverMaster.id)
            .filter(DriverMaster.organization_id == org_id, DriverMaster.vehicle_type_id.in_(vt_ids))
            .all()
        ):
            counts_map.setdefault(vt_id, set()).add(drv_id)
        for vt_id, drv_id in (
            db.session.query(DriverVehicle.vehicle_type_id, DriverVehicle.driver_id)
            .filter(DriverVehicle.organization_id == org_id, DriverVehicle.vehicle_type_id.in_(vt_ids))
            .all()
        ):
            counts_map.setdefault(vt_id, set()).add(drv_id)

        return [cls.serialize_vehicle_type(vt, driver_count=len(counts_map.get(vt.id, set()))) for vt in vtypes]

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
        dv_cnt = DriverVehicle.query.filter_by(organization_id=org_id, vehicle_type_id=vt.id).count()
        cons_cnt = OrderConsignment.query.filter_by(organization_id=org_id, vehicle_type_id=vt.id).count()
        if drv_cnt > 0 or dv_cnt > 0 or cons_cnt > 0:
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
    def list_driver_cities(cls, org_id: int) -> List[str]:
        rows = (
            db.session.query(DriverMaster.city)
            .filter(
                DriverMaster.organization_id == org_id,
                DriverMaster.city.isnot(None),
                DriverMaster.city != "",
            )
            .distinct()
            .all()
        )
        return deduplicate_city_list([r[0] for r in rows if r and r[0]])

    @classmethod
    def suggest_cities(
        cls,
        org_id: int,
        q: Optional[str] = None,
        limit: int = 25,
    ) -> List[Dict[str, Any]]:
        org_cities = cls.list_driver_cities(org_id)
        return search_india_cities(q=q, extra_cities=org_cities, limit=limit)

    @classmethod
    def list_drivers(
        cls,
        org_id: int,
        q: Optional[str] = None,
        vehicle_type_id: Optional[int] = None,
        status: Optional[str] = None,
        city: Optional[str] = None,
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

        if city and cls.clean_display_text(city):
            raw_c = cls.clean_display_text(city)
            canon_c = canonicalize_city_name(raw_c) or raw_c
            query = query.filter(
                or_(
                    db.func.lower(DriverMaster.city) == raw_c.lower(),
                    db.func.lower(DriverMaster.city) == canon_c.lower(),
                )
            )

        if vehicle_type_id:
            vt_id_int = int(vehicle_type_id)
            query = query.filter(
                or_(
                    DriverMaster.vehicle_type_id == vt_id_int,
                    DriverMaster.vehicles.any(
                        (DriverVehicle.organization_id == org_id)
                        & (DriverVehicle.vehicle_type_id == vt_id_int)
                    ),
                )
            )

        if q and q.strip():
            like = f"%{q.strip()}%"
            query = query.filter(
                or_(
                    DriverMaster.driver_name.ilike(like),
                    DriverMaster.driver_code.ilike(like),
                    DriverMaster.phone_number.ilike(like),
                    DriverMaster.city.ilike(like),
                    DriverMaster.vehicle_number.ilike(like),
                    VehicleTypeMaster.display_name.ilike(like),
                    DriverMaster.vehicles.any(
                        (DriverVehicle.organization_id == org_id)
                        & (
                            DriverVehicle.vehicle_number.ilike(like)
                            | DriverVehicle.vehicle_type.has(VehicleTypeMaster.display_name.ilike(like))
                        )
                    ),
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
            "cities": cls.list_driver_cities(org_id),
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
    def _validate_and_prepare_vehicles(
        cls,
        org_id: int,
        vehicles: Optional[List[Dict[str, Any]]] = None,
        vehicle_type_id: Any = None,
        vehicle_number: Optional[str] = None,
        existing_driver: Optional[DriverMaster] = None,
    ) -> List[Dict[str, Any]]:
        allowed_inactive_vt_ids = set()
        if existing_driver:
            if existing_driver.vehicle_type_id:
                allowed_inactive_vt_ids.add(int(existing_driver.vehicle_type_id))
            for ev in (existing_driver.vehicles or []):
                if ev.vehicle_type_id:
                    allowed_inactive_vt_ids.add(int(ev.vehicle_type_id))

        prepared: List[Dict[str, Any]] = []
        if vehicles is not None:
            if not isinstance(vehicles, list) or len(vehicles) == 0:
                raise OMSValidationError("At least one vehicle is required for a driver.")
            seen_vnums = set()
            for idx, item in enumerate(vehicles):
                if not isinstance(item, dict):
                    raise OMSValidationError(f"Vehicle row #{idx + 1} is invalid.")
                raw_vt_id = item.get("vehicle_type_id")
                try:
                    vt_id_int = int(raw_vt_id)
                except (TypeError, ValueError) as exc:
                    raise OMSValidationError(
                        f"Valid vehicle type selection is required for vehicle #{idx + 1}."
                    ) from exc

                vt = VehicleTypeMaster.query.filter_by(id=vt_id_int, organization_id=org_id).first()
                if not vt:
                    raise OMSValidationError(f"Selected vehicle type on row #{idx + 1} does not exist.")
                if vt_id_int not in allowed_inactive_vt_ids and vt.status != DriverRecordStatus.ACTIVE.value:
                    raise OMSValidationError(
                        f"Vehicle type '{vt.display_name}' is inactive and cannot be newly selected."
                    )

                norm_vnum = cls.validate_and_normalize_vehicle_number(item.get("vehicle_number"))
                if norm_vnum:
                    if norm_vnum in seen_vnums:
                        raise OMSValidationError(
                            f"Duplicate vehicle number '{norm_vnum}' on the same driver."
                        )
                    seen_vnums.add(norm_vnum)

                v_status = cls._validate_status(item.get("status"), default=DriverRecordStatus.ACTIVE.value)
                prepared.append({
                    "vehicle_type": vt,
                    "vehicle_type_id": vt.id,
                    "vehicle_number": norm_vnum,
                    "is_primary": bool(item.get("is_primary")),
                    "status": v_status,
                })

            # Ensure primary vehicle is active if possible, and strictly 1 primary
            active_idxs = [i for i, v in enumerate(prepared) if v["status"] == DriverRecordStatus.ACTIVE.value]
            if not active_idxs:
                raise OMSValidationError("Driver must have at least one active vehicle.")
            primary_idx = next(
                (i for i, v in enumerate(prepared) if v["is_primary"] and v["status"] == DriverRecordStatus.ACTIVE.value),
                None,
            )
            if primary_idx is None:
                primary_idx = active_idxs[0]
            for i, v in enumerate(prepared):
                v["is_primary"] = (i == primary_idx)
            return prepared

        # Single-vehicle fallback payload (backwards compatibility)
        try:
            vt_id_int = int(vehicle_type_id)
        except (TypeError, ValueError) as exc:
            raise OMSValidationError("Valid vehicle type selection is required.") from exc
        vt = VehicleTypeMaster.query.filter_by(id=vt_id_int, organization_id=org_id).first()
        if not vt:
            raise OMSValidationError("Selected vehicle type does not exist.")
        if vt_id_int not in allowed_inactive_vt_ids and vt.status != DriverRecordStatus.ACTIVE.value:
            raise OMSValidationError(
                f"Vehicle type '{vt.display_name}' is inactive and cannot be selected."
            )
        norm_vnum = cls.validate_and_normalize_vehicle_number(vehicle_number)
        return [{
            "vehicle_type": vt,
            "vehicle_type_id": vt.id,
            "vehicle_number": norm_vnum,
            "is_primary": True,
            "status": DriverRecordStatus.ACTIVE.value,
        }]

    @classmethod
    def _sync_driver_vehicles(
        cls,
        org_id: int,
        drv: DriverMaster,
        prepared_vehicles: List[Dict[str, Any]],
        actor_id: Optional[int] = None,
    ) -> None:
        primary = next((v for v in prepared_vehicles if v["is_primary"]), prepared_vehicles[0])
        drv.vehicle_type_id = primary["vehicle_type_id"]
        drv.vehicle_number = primary["vehicle_number"]

        drv.vehicles.clear()
        db.session.flush()
        for v in prepared_vehicles:
            drv.vehicles.append(
                DriverVehicle(
                    organization_id=org_id,
                    driver_id=drv.id,
                    vehicle_type_id=v["vehicle_type_id"],
                    vehicle_number=v["vehicle_number"],
                    is_primary=bool(v["is_primary"]),
                    status=v["status"],
                    created_by=actor_id,
                )
            )
        db.session.flush()

    @classmethod
    def create_driver(
        cls,
        org_id: int,
        driver_name: Optional[str],
        phone_number: Optional[str],
        vehicle_type_id: Any = None,
        vehicle_number: Optional[str] = None,
        status: Optional[str] = DriverRecordStatus.ACTIVE.value,
        actor_id: Optional[int] = None,
        city: Optional[str] = None,
        vehicles: Optional[List[Dict[str, Any]]] = None,
    ) -> DriverMaster:
        clean_name = cls.clean_display_text(driver_name)
        if not clean_name:
            raise OMSValidationError("Driver name is required.")
        if len(clean_name) > 120:
            raise OMSValidationError("Driver name must be 120 characters or fewer.")

        display_phone, canonical_phone = cls.validate_and_normalize_phone(phone_number)
        clean_city_val = cls.clean_city(city, org_id=org_id)
        st = cls._validate_status(status)
        prepared_vehicles = cls._validate_and_prepare_vehicles(
            org_id=org_id,
            vehicles=vehicles,
            vehicle_type_id=vehicle_type_id,
            vehicle_number=vehicle_number,
        )
        primary = next((v for v in prepared_vehicles if v["is_primary"]), prepared_vehicles[0])

        if st == DriverRecordStatus.ACTIVE.value:
            cls._ensure_no_active_phone_duplicate(org_id, canonical_phone)

        drv = DriverMaster(
            driver_code=cls.generate_driver_code(org_id),
            organization_id=org_id,
            driver_name=clean_name,
            phone_number=display_phone,
            normalized_phone=canonical_phone,
            city=clean_city_val,
            vehicle_type_id=primary["vehicle_type_id"],
            vehicle_number=primary["vehicle_number"],
            status=st,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.session.add(drv)
        db.session.flush()
        cls._sync_driver_vehicles(org_id, drv, prepared_vehicles, actor_id=actor_id)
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
        city: Optional[str] = None,
        vehicles: Optional[List[Dict[str, Any]]] = None,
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

        if city is not None:
            drv.city = cls.clean_city(city, org_id=org_id)

        if vehicles is not None:
            prepared_vehicles = cls._validate_and_prepare_vehicles(
                org_id=org_id,
                vehicles=vehicles,
                existing_driver=drv,
            )
            cls._sync_driver_vehicles(org_id, drv, prepared_vehicles, actor_id=actor_id)
        else:
            changed_legacy_vehicle = False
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
                changed_legacy_vehicle = True

            if vehicle_number is not None:
                drv.vehicle_number = cls.validate_and_normalize_vehicle_number(vehicle_number)
                changed_legacy_vehicle = True

            if changed_legacy_vehicle or not drv.vehicles:
                primary_row = next((v for v in (drv.vehicles or []) if v.is_primary), None)
                if primary_row:
                    primary_row.vehicle_type_id = drv.vehicle_type_id
                    primary_row.vehicle_number = drv.vehicle_number
                elif drv.vehicle_type_id:
                    drv.vehicles.append(
                        DriverVehicle(
                            organization_id=org_id,
                            driver_id=drv.id,
                            vehicle_type_id=drv.vehicle_type_id,
                            vehicle_number=drv.vehicle_number,
                            is_primary=True,
                            status=DriverRecordStatus.ACTIVE.value,
                            created_by=actor_id,
                        )
                    )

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
        driver_vehicle_id: Optional[Any] = None,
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

        selected_vnum = driver.vehicle_number or None
        vt = driver.vehicle_type
        if driver_vehicle_id is not None and str(driver_vehicle_id).strip() != "":
            try:
                dv_id_int = int(driver_vehicle_id)
            except (TypeError, ValueError) as exc:
                raise OMSValidationError("Invalid driver vehicle selection.") from exc
            dv = DriverVehicle.query.filter_by(
                id=dv_id_int, driver_id=driver.id, organization_id=org_id
            ).first()
            if not dv:
                raise OMSValidationError("Selected vehicle does not belong to this driver.")
            if dv.status != DriverRecordStatus.ACTIVE.value:
                raise OMSValidationError("Selected vehicle is inactive and cannot be assigned.")
            vt = dv.vehicle_type
            selected_vnum = dv.vehicle_number or None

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
        cons.vehicle_number = selected_vnum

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
            vehicle_number=selected_vnum,
            assignment_action=action,
            remarks=clean_remarks,
            assigned_by_id=actor_id,
            assigned_at=datetime.utcnow(),
        )
        db.session.add(hist)

        veh_suffix = f" · {selected_vnum}" if selected_vnum else ""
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
