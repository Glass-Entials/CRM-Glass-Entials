"""Authentication blueprint & Phase 3 identity services for GlassEntials Accounts."""

from flask import Blueprint

acc_auth_bp = Blueprint("acc_auth", __name__, url_prefix="/auth")

__all__ = ["acc_auth_bp"]
