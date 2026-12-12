"""
routes/measurement_portal.py
Token-gated, zero-login Technician Mobile Measurement Portal routes.
All POST requests remain CSRF-protected and rate-limited.
"""
from flask import (
    Blueprint,
    current_app,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)

from model import db
from services.measurement_portal_service import (
    MeasurementPortalService,
    PortalAccessError,
)
from utils.extensions import limiter

measurement_portal_bp = Blueprint("measurement_portal", __name__)


def _apply_no_store_headers(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "strict-origin"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _wants_json() -> bool:
    accept = request.headers.get("Accept") or ""
    return (
        "application/json" in accept
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
    )


@measurement_portal_bp.route("/measurement-portal/<string:token>", methods=["GET"])
@limiter.limit("120 per minute")
def view_portal(token):
    try:
        _tok, view_data = MeasurementPortalService.resolve_portal_context(
            token, for_submission=False, touch_open=True
        )
        resp = make_response(
            render_template(
                "portal/measurement_portal.html",
                portal=view_data,
                error=None,
                form_error=None,
                submitted_remarks="",
                token_active=True,
            ),
            200,
        )
        return _apply_no_store_headers(resp)
    except PortalAccessError as err:
        db.session.rollback()
        resp = make_response(
            render_template(
                "portal/measurement_portal.html",
                portal=None,
                error={
                    "code": err.code,
                    "title": err.title,
                    "message": err.message,
                },
                form_error=None,
                submitted_remarks="",
                token_active=False,
            ),
            err.status_code,
        )
        return _apply_no_store_headers(resp)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unexpected error rendering technician measurement portal")
        resp = make_response(
            render_template(
                "portal/measurement_portal.html",
                portal=None,
                error={
                    "code": "error",
                    "title": "Portal Unavailable",
                    "message": "Could not load measurement details right now. Please try again shortly.",
                },
                form_error=None,
                submitted_remarks="",
                token_active=False,
            ),
            500,
        )
        return _apply_no_store_headers(resp)


@measurement_portal_bp.route("/measurement-portal/<string:token>", methods=["POST"])
@limiter.limit("60 per minute")
def submit_portal(token):
    files = request.files.getlist("photos") if "photos" in request.files else []
    remarks = request.form.get("remarks", "")

    try:
        submission, lead, wf = MeasurementPortalService.submit_portal_measurement(
            raw_token=token,
            files=files,
            remarks=remarks,
        )
    except PortalAccessError as err:
        db.session.rollback()
        if _wants_json():
            return _apply_no_store_headers(
                make_response(
                    jsonify({
                        "success": False,
                        "code": err.code,
                        "message": err.message,
                    }),
                    err.status_code,
                )
            )
        resp = make_response(
            render_template(
                "portal/measurement_portal.html",
                portal=None,
                error={
                    "code": err.code,
                    "title": err.title,
                    "message": err.message,
                },
                form_error=None,
                submitted_remarks="",
                token_active=False,
            ),
            err.status_code,
        )
        return _apply_no_store_headers(resp)
    except ValueError as err:
        db.session.rollback()
        if _wants_json():
            return _apply_no_store_headers(
                make_response(
                    jsonify({
                        "success": False,
                        "code": "validation_error",
                        "message": str(err),
                    }),
                    400,
                )
            )
        try:
            _tok, view_data = MeasurementPortalService.resolve_portal_context(
                token, for_submission=False, touch_open=False
            )
        except PortalAccessError as access_err:
            return _apply_no_store_headers(
                make_response(
                    render_template(
                        "portal/measurement_portal.html",
                        portal=None,
                        error={
                            "code": access_err.code,
                            "title": access_err.title,
                            "message": access_err.message,
                        },
                        form_error=None,
                        submitted_remarks="",
                        token_active=False,
                    ),
                    access_err.status_code,
                )
            )
        resp = make_response(
            render_template(
                "portal/measurement_portal.html",
                portal=view_data,
                error=None,
                form_error=str(err),
                submitted_remarks=remarks,
                token_active=True,
            ),
            400,
        )
        return _apply_no_store_headers(resp)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unexpected error during technician portal submission")
        if _wants_json():
            return _apply_no_store_headers(
                make_response(
                    jsonify({
                        "success": False,
                        "code": "server_error",
                        "message": "Could not save your measurement submission. Please retry.",
                    }),
                    500,
                )
            )
        return _apply_no_store_headers(
            make_response(
                render_template(
                    "portal/measurement_portal.html",
                    portal=None,
                    error={
                        "code": "server_error",
                        "title": "Submission Failed",
                        "message": "Could not save your measurement submission. Please try again.",
                    },
                    form_error=None,
                    submitted_remarks="",
                    token_active=False,
                ),
                500,
            )
        )

    # Post-commit WhatsMarketing completion dispatch (best-effort, never rolls back submission)
    if getattr(wf, "_measurement_dispatch_event", None) == "measurement_completed":
        try:
            from services.whatsmarketing_service import WhatsMarketingService

            WhatsMarketingService.send_measurement_notification(
                org_id=lead.organization_id,
                lead=lead,
                wf=wf,
                event_type="measurement_completed",
                actor_id=submission.employee_id,
            )
        except Exception:
            current_app.logger.exception("Post-commit WhatsMarketing dispatch failed on portal submit")

    redirect_url = url_for("measurement_portal.view_portal", token=token)
    if _wants_json():
        return _apply_no_store_headers(
            make_response(
                jsonify({
                    "success": True,
                    "message": "Measurement photos and remarks submitted successfully.",
                    "photo_count": submission.photo_count,
                    "redirect_url": redirect_url,
                }),
                200,
            )
        )
    return redirect(redirect_url)
