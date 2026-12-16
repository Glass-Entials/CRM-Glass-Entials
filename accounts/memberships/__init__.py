"""Team invitations, explicit acceptance, & membership lifecycle blueprint."""

from flask import Blueprint

acc_member_bp = Blueprint("acc_member", __name__)

__all__ = ["acc_member_bp"]
