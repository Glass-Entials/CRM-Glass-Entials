import os
import uuid
from typing import Optional
from flask import (
    Blueprint,
    request,
    flash,
    redirect,
    url_for,
    send_file,
    send_from_directory,
    current_app,
    abort,
)
from flask_login import login_required, current_user
from model import db, CRMDocument, Lead, Project, Task, DailyTask, TaskActivity
from werkzeug.utils import secure_filename
from utils.security import tenant_record_id, safe_redirect_target

documents_bp = Blueprint("documents", __name__)
ENTITY_MODELS = {
    "lead": Lead,
    "project": Project,
    "task": Task,
    "daily_task": DailyTask,
    "task_activity": TaskActivity,
}

ALLOWED_EXTENSIONS = {
    "pdf",
    "png",
    "jpg",
    "jpeg",
    "gif",
    "doc",
    "docx",
    "xls",
    "xlsx",
    "txt",
}


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


@documents_bp.route("/upload-document", methods=["POST"])
@login_required
def upload_document():
    entity_type = request.form.get("entity_type")
    entity_id = request.form.get("entity_id")
    description = request.form.get("description", "")

    if not entity_type or not entity_id:
        flash("Missing entity information.", "error")
        return redirect(safe_redirect_target(request.referrer, url_for("home_page")))

    model = ENTITY_MODELS.get(entity_type)
    if not model:
        flash("Invalid document target.", "error")
        return redirect(safe_redirect_target(request.referrer, url_for("home_page")))

    entity_id = tenant_record_id(
        model, entity_id, current_user.organization_id, allow_none=False
    )

    if "file" not in request.files:
        flash("No file part.", "error")
        return redirect(safe_redirect_target(request.referrer, url_for("home_page")))

    file = request.files["file"]
    if file.filename == "":
        flash("No selected file.", "error")
        return redirect(safe_redirect_target(request.referrer, url_for("home_page")))

    from utils.documents import handle_file_upload

    success = handle_file_upload(
        file=file,
        entity_type=entity_type,
        entity_id=entity_id,
        organization_id=current_user.organization_id,
        uploader_id=current_user.employee.id if current_user.employee else None,
        description=description,
    )

    if success:
        if entity_type == "lead":
            from utils.lead_log import log_lead_event
            log_lead_event(
                entity_id, 
                "document_uploaded", 
                f"{current_user.employee.name if current_user.employee else 'System'} uploaded a document: {file.filename}", 
                "📄", 
                current_user.employee.id if current_user.employee else None, 
                current_user.organization_id
            )
        db.session.commit()
        flash("Document uploaded successfully!", "success")
    else:
        flash("File type not allowed or upload failed.", "error")

    return redirect(safe_redirect_target(request.referrer, url_for("home_page")))


from flask import send_file


def _resolve_document_file_path(filename: str) -> Optional[str]:
    """
    Resolve document path with path traversal protection and backward-compatible fallback.
    Checks private storage outside web root first; falls back to legacy static/uploads.
    """
    if not filename or ".." in filename:
        return None

    safe_name = secure_filename(filename)
    if not safe_name:
        return None

    private_root = (
        current_app.config.get("PRIVATE_UPLOAD_FOLDER")
        or current_app.config.get("UPLOAD_FOLDER")
        or os.path.join(current_app.root_path, "var", "uploads")
    )
    legacy_root = (
        current_app.config.get("LEGACY_UPLOAD_FOLDER")
        or os.path.join(current_app.root_path, "static", "uploads")
    )

    candidate = os.path.normpath(os.path.join(private_root, "crm_docs", safe_name))
    if os.path.isfile(candidate):
        real_path = os.path.realpath(candidate)
        real_private = os.path.realpath(private_root)
        try:
            if os.path.commonpath([real_path, real_private]) == real_private:
                return real_path
        except (ValueError, Exception):
            pass

    legacy_candidate = os.path.normpath(os.path.join(legacy_root, "crm_docs", safe_name))
    if os.path.isfile(legacy_candidate):
        real_legacy = os.path.realpath(legacy_candidate)
        real_legacy_root = os.path.realpath(legacy_root)
        try:
            if os.path.commonpath([real_legacy, real_legacy_root]) == real_legacy_root:
                return real_legacy
        except (ValueError, Exception):
            pass

    return None


_DOCUMENT_MIME_MAP = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "gif": "image/gif",
    "avif": "image/avif",
    "heic": "image/heic",
    "heif": "image/heif",
}


def _resolve_document_mime(doc: CRMDocument) -> str:
    import mimetypes

    for candidate in (
        (doc.file_type or "").lower(),
        doc.filename.lower().rsplit(".", 1)[-1] if "." in (doc.filename or "") else "",
        doc.original_name.lower().rsplit(".", 1)[-1] if "." in (doc.original_name or "") else "",
    ):
        if candidate in _DOCUMENT_MIME_MAP:
            return _DOCUMENT_MIME_MAP[candidate]
    guessed, _ = mimetypes.guess_type(doc.original_name or "")
    # Never serve SVG/HTML/JS/active content with an executable MIME
    if guessed and not any(tok in guessed.lower() for tok in ("svg", "html", "javascript", "ecmascript", "xml")):
        return guessed
    return "application/octet-stream"


@documents_bp.route("/download-document/<int:doc_id>")
@login_required
def download_document(doc_id):
    try:
        # Enforce organization isolation inline
        doc = CRMDocument.query.filter_by(
            id=doc_id, organization_id=current_user.organization_id
        ).first_or_404()

        file_path = _resolve_document_file_path(doc.filename)
        if not file_path or not os.path.exists(file_path):
            current_app.logger.warning(f"File missing on disk: doc_id={doc_id}")
            flash("File not found on server storage.", "error")
            return redirect(safe_redirect_target(request.referrer, url_for("tasks.daily_tasks_list")))

        mime_type = _resolve_document_mime(doc)
        response = send_file(
            file_path,
            mimetype=mime_type,
            as_attachment=True,
            download_name=doc.original_name,
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    except Exception as e:
        current_app.logger.exception(f"System Error in Download: {str(e)}")
        flash("Could not process your download request due to a server error.", "error")
        return redirect(safe_redirect_target(request.referrer, url_for("tasks.daily_tasks_list")))

@documents_bp.route("/view-document/<int:doc_id>/<filename>")
@login_required
def view_document(doc_id, filename):
    try:
        doc = CRMDocument.query.filter_by(
            id=doc_id, organization_id=current_user.organization_id
        ).first_or_404()
        
        file_path = _resolve_document_file_path(doc.filename)
        if not file_path or not os.path.exists(file_path):
            abort(404)

        mime_type = _resolve_document_mime(doc)
        response = send_file(
            file_path,
            mimetype=mime_type,
            as_attachment=False,
            conditional=False,
        )
        response.headers["Content-Disposition"] = "inline"
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if mime_type == "application/pdf":
            response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'self'"
        else:
            response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        # Security headers to allow embedding
        response.headers.pop("X-Frame-Options", None)
        return response
    except Exception as e:
        return str(e), 500


view_document.talisman_view_options = {"content_security_policy": None}


@documents_bp.route("/delete-document/<int:doc_id>", methods=["POST"])
@login_required
def delete_document(doc_id):
    doc = CRMDocument.query.filter_by(
        id=doc_id, organization_id=current_user.organization_id
    ).first_or_404()

    # Optional: Check permissions (e.g. uploader or admin)

    try:
        # Delete from filesystem (supports both PRIVATE_UPLOAD_FOLDER and legacy UPLOAD_FOLDER)
        file_path = _resolve_document_file_path(doc.filename) or os.path.join(
            current_app.config["UPLOAD_FOLDER"], "crm_docs", doc.filename
        )
        if file_path and os.path.exists(file_path):
            file_size = os.path.getsize(file_path)
            os.remove(file_path)
            
            from services.org_limits import subtract_storage_usage
            from model import Organization
            org = db.session.get(Organization, current_user.organization_id)
            if org:
                subtract_storage_usage(org, file_size, commit=False)

        # Determine entity type and ID for logging if needed
        is_lead_doc = doc.lead_id is not None
        lead_entity_id = doc.lead_id
        original_name = doc.original_name

        db.session.delete(doc)

        if is_lead_doc:
            from utils.lead_log import log_lead_event
            log_lead_event(
                lead_entity_id, 
                "document_deleted", 
                f"{current_user.employee.name if current_user.employee else 'System'} deleted a document: {original_name}", 
                "🗑️", 
                current_user.employee.id if current_user.employee else None, 
                current_user.organization_id
            )

        db.session.commit()
        flash("Document deleted successfully.", "success")
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error deleting document: {str(e)}", exc_info=True)
        flash("An error occurred while deleting the document. Please try again.", "error")

    next_url = request.form.get("next") or request.referrer
    return redirect(safe_redirect_target(next_url, url_for("home_page")))
