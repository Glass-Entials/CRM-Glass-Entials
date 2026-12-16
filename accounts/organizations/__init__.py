"""Standalone business creation, onboarding, settings, and switcher blueprint."""

from flask import Blueprint

acc_org_bp = Blueprint("acc_org", __name__)

__all__ = ["acc_org_bp"]
