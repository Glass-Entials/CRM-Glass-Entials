"""
routes/drivers.py
Driver & Vehicle Management blueprint — centralized Driver Master,
Vehicle Type Master with normalized duplicate prevention, RBAC, and JSON APIs.
"""
from functools import wraps
from flask import Blueprint, current_app, jsonify, render_template, request
from flask_login import current_user, login_required

from model import db
from services.oms import (
    DriverService,
    OMSError,
    OMSInvariantError,
    OMSTenantIsolationError,
    OMSValidationError,
)
from utils.security import require_roles, role_value

drivers_bp = Blueprint("drivers", __name__)


def _get_org_id():
    return current_user.organization_id


def _get_actor_id():
    emp = getattr(current_user, "employee", None)
    return emp.id if emp else None


def _require_api_roles(*roles):
    allowed = {str(r).lower() for r in roles}

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                return jsonify({"success": False, "error": "Authentication required."}), 401
            u_role = role_value(current_user)
            if u_role not in allowed:
                return jsonify({"success": False, "error": "You do not have permission for this action."}), 403
            return view(*args, **kwargs)

        return wrapped

    return decorator


# ── UI Dashboard View ─────────────────────────────────────────────────────────

@drivers_bp.route("/drivers", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def drivers_dashboard():
    """Render centralized Driver & Vehicle Management console."""
    org_id = _get_org_id()
    q = (request.args.get("q") or "").strip()
    vehicle_type_id = request.args.get("vehicle_type_id", type=int)
    status_filter = (request.args.get("status") or "").strip().upper() or None
    city_filter = (request.args.get("city") or "").strip() or None
    page = request.args.get("page", 1, type=int)

    initial_data = DriverService.list_drivers(
        org_id=org_id,
        q=q or None,
        vehicle_type_id=vehicle_type_id,
        status=status_filter,
        city=city_filter,
        page=page,
        per_page=15,
    )
    vehicle_types = DriverService.list_vehicle_types(org_id=org_id)
    active_vehicle_types = [vt for vt in vehicle_types if vt["is_active"]]

    u_role = role_value(current_user)
    can_manage = u_role in ("admin", "manager")

    return render_template(
        "drivers/index.html",
        initial_data=initial_data,
        vehicle_types=vehicle_types,
        active_vehicle_types=active_vehicle_types,
        cities=initial_data.get("cities", []),
        can_manage=can_manage,
        search_query=q,
        vehicle_type_filter=vehicle_type_id or "",
        status_filter=status_filter or "",
        city_filter=city_filter or "",
    )


# ── Driver Master APIs ────────────────────────────────────────────────────────

@drivers_bp.route("/api/drivers/cities", methods=["GET"])
@login_required
@_require_api_roles("admin", "manager", "employee")
def api_suggest_driver_cities():
    """Autosuggest Indian cities merged with existing organization cities (case-insensitively deduplicated)."""
    org_id = _get_org_id()
    q = (request.args.get("q") or "").strip() or None
    limit = request.args.get("limit", 25, type=int)
    results = DriverService.suggest_cities(org_id=org_id, q=q, limit=limit)
    return jsonify({"success": True, "cities": results})


@drivers_bp.route("/api/drivers", methods=["GET"])
@login_required
@_require_api_roles("admin", "manager", "employee")
def api_list_drivers():
    """List, search, filter, and paginate drivers (or return active OMS dropdown list)."""
    org_id = _get_org_id()
    q = (request.args.get("q") or "").strip() or None
    vehicle_type_id = request.args.get("vehicle_type_id", type=int)
    status_filter = (request.args.get("status") or "").strip().upper() or None
    city_filter = (request.args.get("city") or "").strip() or None
    active_only = (request.args.get("active_only") or "").strip().lower() in ("1", "true", "yes")
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 100 if active_only else 15, type=int)

    try:
        payload = DriverService.list_drivers(
            org_id=org_id,
            q=q,
            vehicle_type_id=vehicle_type_id,
            status=status_filter,
            city=city_filter,
            active_only=active_only,
            page=page,
            per_page=per_page,
        )
        return jsonify({"success": True, **payload})
    except OMSValidationError as e:
        return jsonify({"success": False, "error": str(e)}), 400


@drivers_bp.route("/api/drivers", methods=["POST"])
@login_required
@_require_api_roles("admin", "manager")
def api_create_driver():
    """Register a new company driver and assigned vehicle."""
    org_id = _get_org_id()
    actor_id = _get_actor_id()
    data = request.get_json(silent=True) if request.is_json else request.form

    try:
        drv = DriverService.create_driver(
            org_id=org_id,
            driver_name=data.get("driver_name"),
            phone_number=data.get("phone_number"),
            city=data.get("city"),
            vehicle_type_id=data.get("vehicle_type_id"),
            vehicle_number=data.get("vehicle_number"),
            vehicles=data.get("vehicles") if request.is_json else None,
            status=data.get("status") or "ACTIVE",
            actor_id=actor_id,
        )
        db.session.commit()
        return jsonify({
            "success": True,
            "message": f"Driver '{drv.driver_name}' ({drv.driver_code}) registered successfully.",
            "driver": DriverService.serialize_driver(drv),
            "cities": DriverService.list_driver_cities(org_id),
            "summary": DriverService.get_summary_counts(org_id),
        }), 201
    except OMSValidationError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except OMSError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unexpected error creating driver")
        return jsonify({"success": False, "error": "Failed to create driver."}), 500


@drivers_bp.route("/api/drivers/<int:driver_id>", methods=["GET"])
@login_required
@_require_api_roles("admin", "manager", "employee")
def api_get_driver(driver_id: int):
    """Fetch driver details along with OMS assignment history."""
    org_id = _get_org_id()
    try:
        detail = DriverService.get_driver_detail(org_id, driver_id)
        return jsonify({"success": True, "driver": detail})
    except OMSTenantIsolationError as e:
        return jsonify({"success": False, "error": str(e)}), 404


@drivers_bp.route("/api/drivers/<int:driver_id>", methods=["PUT"])
@login_required
@_require_api_roles("admin", "manager")
def api_update_driver(driver_id: int):
    """Update an existing driver's details and vehicle assignment."""
    org_id = _get_org_id()
    actor_id = _get_actor_id()
    data = request.get_json(silent=True) or {}

    try:
        drv = DriverService.update_driver(
            org_id=org_id,
            driver_id=driver_id,
            driver_name=data.get("driver_name"),
            phone_number=data.get("phone_number"),
            city=data.get("city"),
            vehicle_type_id=data.get("vehicle_type_id"),
            vehicle_number=data.get("vehicle_number"),
            vehicles=data.get("vehicles"),
            status=data.get("status"),
            actor_id=actor_id,
        )
        db.session.commit()
        return jsonify({
            "success": True,
            "message": f"Driver '{drv.driver_name}' updated successfully.",
            "driver": DriverService.serialize_driver(drv),
            "cities": DriverService.list_driver_cities(org_id),
            "summary": DriverService.get_summary_counts(org_id),
        })
    except OMSTenantIsolationError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 404
    except OMSError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unexpected error updating driver")
        return jsonify({"success": False, "error": "Failed to update driver."}), 500


@drivers_bp.route("/api/drivers/<int:driver_id>/status", methods=["PATCH"])
@login_required
@_require_api_roles("admin", "manager")
def api_toggle_driver_status(driver_id: int):
    """Activate or deactivate a driver."""
    org_id = _get_org_id()
    actor_id = _get_actor_id()
    data = request.get_json(silent=True) or {}

    try:
        drv = DriverService.set_driver_status(
            org_id=org_id,
            driver_id=driver_id,
            status=data.get("status"),
            actor_id=actor_id,
        )
        db.session.commit()
        state_word = "activated" if drv.status == "ACTIVE" else "deactivated"
        return jsonify({
            "success": True,
            "message": f"Driver '{drv.driver_name}' {state_word}.",
            "driver": DriverService.serialize_driver(drv),
            "summary": DriverService.get_summary_counts(org_id),
        })
    except OMSTenantIsolationError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 404
    except OMSError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unexpected error changing driver status")
        return jsonify({"success": False, "error": "Failed to update driver status."}), 500


# ── Vehicle Type Master APIs ──────────────────────────────────────────────────

@drivers_bp.route("/api/vehicle-types", methods=["GET"])
@login_required
@_require_api_roles("admin", "manager", "employee")
def api_list_vehicle_types():
    """List, search, and filter dynamically configured vehicle types."""
    org_id = _get_org_id()
    q = (request.args.get("q") or "").strip() or None
    status_filter = (request.args.get("status") or "").strip().upper() or None
    active_only = (request.args.get("active_only") or "").strip().lower() in ("1", "true", "yes")

    try:
        vtypes = DriverService.list_vehicle_types(
            org_id=org_id,
            q=q,
            status=status_filter,
            active_only=active_only,
        )
        return jsonify({
            "success": True,
            "vehicle_types": vtypes,
            "summary": DriverService.get_summary_counts(org_id),
        })
    except OMSValidationError as e:
        return jsonify({"success": False, "error": str(e)}), 400


@drivers_bp.route("/api/vehicle-types", methods=["POST"])
@login_required
@_require_api_roles("admin", "manager")
def api_create_vehicle_type():
    """Create a new vehicle type with normalized uniqueness check."""
    org_id = _get_org_id()
    actor_id = _get_actor_id()
    data = request.get_json(silent=True) if request.is_json else request.form

    try:
        vt = DriverService.create_vehicle_type(
            org_id=org_id,
            display_name=data.get("display_name") or data.get("name"),
            description=data.get("description"),
            status=data.get("status") or "ACTIVE",
            actor_id=actor_id,
        )
        db.session.commit()
        return jsonify({
            "success": True,
            "message": f"Vehicle type '{vt.display_name}' created.",
            "vehicle_type": DriverService.serialize_vehicle_type(vt, driver_count=0),
            "summary": DriverService.get_summary_counts(org_id),
        }), 201
    except OMSValidationError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except OMSError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unexpected error creating vehicle type")
        return jsonify({"success": False, "error": "Failed to create vehicle type."}), 500


@drivers_bp.route("/api/vehicle-types/<int:vt_id>", methods=["PUT"])
@login_required
@_require_api_roles("admin", "manager")
def api_update_vehicle_type(vt_id: int):
    """Update vehicle type display name, description, or status."""
    org_id = _get_org_id()
    actor_id = _get_actor_id()
    data = request.get_json(silent=True) or {}

    try:
        vt = DriverService.update_vehicle_type(
            org_id=org_id,
            vt_id=vt_id,
            display_name=data.get("display_name") if "display_name" in data else data.get("name"),
            description=data.get("description"),
            status=data.get("status"),
            actor_id=actor_id,
        )
        db.session.commit()
        return jsonify({
            "success": True,
            "message": f"Vehicle type '{vt.display_name}' updated.",
            "vehicle_type": DriverService.serialize_vehicle_type(vt),
            "summary": DriverService.get_summary_counts(org_id),
        })
    except OMSTenantIsolationError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 404
    except OMSError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unexpected error updating vehicle type")
        return jsonify({"success": False, "error": "Failed to update vehicle type."}), 500


@drivers_bp.route("/api/vehicle-types/<int:vt_id>/status", methods=["PATCH"])
@login_required
@_require_api_roles("admin", "manager")
def api_toggle_vehicle_type_status(vt_id: int):
    """Activate or deactivate a vehicle type."""
    org_id = _get_org_id()
    actor_id = _get_actor_id()
    data = request.get_json(silent=True) or {}

    try:
        vt = DriverService.set_vehicle_type_status(
            org_id=org_id,
            vt_id=vt_id,
            status=data.get("status"),
            actor_id=actor_id,
        )
        db.session.commit()
        state_word = "activated" if vt.status == "ACTIVE" else "deactivated"
        return jsonify({
            "success": True,
            "message": f"Vehicle type '{vt.display_name}' {state_word}.",
            "vehicle_type": DriverService.serialize_vehicle_type(vt),
            "summary": DriverService.get_summary_counts(org_id),
        })
    except OMSTenantIsolationError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 404
    except OMSError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unexpected error changing vehicle type status")
        return jsonify({"success": False, "error": "Failed to update vehicle type status."}), 500


@drivers_bp.route("/api/vehicle-types/<int:vt_id>", methods=["DELETE"])
@login_required
@_require_api_roles("admin", "manager")
def api_delete_vehicle_type(vt_id: int):
    """Delete a vehicle type only if unreferenced; otherwise reject cleanly."""
    org_id = _get_org_id()
    try:
        DriverService.delete_vehicle_type(org_id=org_id, vt_id=vt_id)
        db.session.commit()
        return jsonify({
            "success": True,
            "message": "Vehicle type deleted.",
            "summary": DriverService.get_summary_counts(org_id),
        })
    except OMSTenantIsolationError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 404
    except OMSInvariantError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 409
    except OMSError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unexpected error deleting vehicle type")
        return jsonify({"success": False, "error": "Failed to delete vehicle type."}), 500
