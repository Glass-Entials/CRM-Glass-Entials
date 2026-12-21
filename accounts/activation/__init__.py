"""CRM organization activation (Path A & Path B) & CRM identity lifecycle blueprint."""

from flask import Blueprint

acc_activation_bp = Blueprint("acc_activation", __name__)

__all__ = ["acc_activation_bp"]
