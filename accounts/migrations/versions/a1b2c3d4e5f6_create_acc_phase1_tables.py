"""create acc phase1 tables

Revision ID: a1b2c3d4e5f6
Revises:
Create Date: 2026-12-15 12:15:00.000000
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "a1b2c3d4e5f6"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "acc_user",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("crm_user_id", sa.Integer(), nullable=True),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=150), nullable=False),
        sa.Column("phone_e164", sa.String(length=20), nullable=True),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("email_verified_at", sa.DateTime(), nullable=True),
        sa.Column("phone_verified_at", sa.DateTime(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("two_fa_enabled", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("token_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("last_login_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["crm_user_id"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("crm_user_id", name="uq_acc_user_crm_user_id"),
        sa.UniqueConstraint("email", name="uq_acc_user_email"),
        sa.UniqueConstraint("phone_e164", name="uq_acc_user_phone_e164"),
    )
    op.create_index("ix_acc_user_active", "acc_user", ["is_active"], unique=False)

    op.create_table(
        "acc_oauth_identity",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("acc_user_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.Enum("google", "microsoft", name="accoauthprovider"), nullable=False),
        sa.Column("provider_subject_id", sa.String(length=255), nullable=False),
        sa.Column("provider_email", sa.String(length=150), nullable=False),
        sa.Column("email_verified", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("linked_at", sa.DateTime(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["acc_user_id"], ["acc_user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("acc_user_id", "provider", name="uq_acc_oauth_user_provider"),
        sa.UniqueConstraint("provider", "provider_subject_id", name="uq_acc_oauth_provider_sub"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_row_format="DYNAMIC",
    )
    op.create_index("ix_acc_oauth_user", "acc_oauth_identity", ["acc_user_id"], unique=False)

    op.create_table(
        "acc_password_reset_otp",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("acc_user_id", sa.Integer(), nullable=False),
        sa.Column(
            "purpose",
            sa.Enum("password_reset", "email_verify", "login_2fa", name="accotppurpose"),
            nullable=False,
        ),
        sa.Column("email", sa.String(length=150), nullable=False),
        sa.Column("otp_nonce", sa.String(length=32), nullable=False),
        sa.Column("otp_hash", sa.String(length=64), nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default=sa.text("5"), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("invalidated_at", sa.DateTime(), nullable=True),
        sa.Column("created_ip", sa.String(length=45), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["acc_user_id"], ["acc_user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_acc_otp_email_created", "acc_password_reset_otp", ["email", "created_at"], unique=False
    )
    op.create_index(
        "ix_acc_otp_lookup",
        "acc_password_reset_otp",
        ["acc_user_id", "purpose", "used_at", "invalidated_at"],
        unique=False,
    )

    op.create_table(
        "acc_organization",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("crm_organization_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("legal_name", sa.String(length=200), nullable=True),
        sa.Column("slug", sa.String(length=140), nullable=False),
        sa.Column("acc_code", sa.String(length=16), nullable=False),
        sa.Column(
            "origin",
            sa.Enum("crm_linked", "accounts_only", name="accorganizationorigin"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum("pending_owner", "active", "suspended", "archived", name="accorganizationstatus"),
            server_default=sa.text("'pending_owner'"),
            nullable=False,
        ),
        sa.Column("gstin", sa.String(length=15), nullable=True),
        sa.Column("pan", sa.String(length=10), nullable=True),
        sa.Column("state_name", sa.String(length=100), nullable=True),
        sa.Column("state_code", sa.String(length=5), nullable=True),
        sa.Column("logo_filename", sa.String(length=255), nullable=True),
        sa.Column("created_by_acc_user_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("archived_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["created_by_acc_user_id"], ["acc_user.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["crm_organization_id"], ["organization.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("acc_code", name="uq_acc_org_code"),
        sa.UniqueConstraint("crm_organization_id", name="uq_acc_org_crm_org_id"),
        sa.UniqueConstraint("slug", name="uq_acc_org_slug"),
    )
    op.create_index("ix_acc_org_origin", "acc_organization", ["origin"], unique=False)
    op.create_index("ix_acc_org_status", "acc_organization", ["status"], unique=False)

    op.create_table(
        "acc_org_workspace",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("acc_organization_id", sa.Integer(), nullable=False),
        sa.Column("fiscal_year_start_month", sa.SmallInteger(), server_default=sa.text("4"), nullable=False),
        sa.Column("base_currency", sa.String(length=3), server_default=sa.text("'INR'"), nullable=False),
        sa.Column(
            "accounting_method",
            sa.Enum("accrual", "cash", name="accaccountingmethod"),
            server_default=sa.text("'accrual'"),
            nullable=False,
        ),
        sa.Column("crm_sync_enabled", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("crm_sync_paused_reason", sa.String(length=100), nullable=True),
        sa.Column("last_crm_sync_at", sa.DateTime(), nullable=True),
        sa.Column("activated_at", sa.DateTime(), nullable=True),
        sa.Column("activated_by_acc_user_id", sa.Integer(), nullable=True),
        sa.Column("settings_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("fiscal_year_start_month BETWEEN 1 AND 12", name="ck_acc_ws_fy_start_month"),
        sa.ForeignKeyConstraint(["acc_organization_id"], ["acc_organization.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["activated_by_acc_user_id"], ["acc_user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("acc_organization_id", name="uq_acc_ws_org"),
    )

    op.create_table(
        "acc_org_member",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("acc_organization_id", sa.Integer(), nullable=False),
        sa.Column("acc_user_id", sa.Integer(), nullable=False),
        sa.Column(
            "role",
            sa.Enum("owner", "admin", "accountant", "finance_executive", "viewer", name="accorgrole"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum("active", "suspended", "removed", name="accmemberstatus"),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column(
            "active_slot_sentinel",
            sa.SmallInteger(),
            nullable=True,
        ),
        sa.Column("invited_by_acc_user_id", sa.Integer(), nullable=True),
        sa.Column("removed_by_acc_user_id", sa.Integer(), nullable=True),
        sa.Column("removal_reason", sa.String(length=255), nullable=True),
        sa.Column("joined_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("removed_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "(status IN ('active', 'suspended') AND active_slot_sentinel = 1) "
            "OR (status = 'removed' AND active_slot_sentinel IS NULL)",
            name="ck_acc_member_active_sentinel",
        ),
        sa.ForeignKeyConstraint(["acc_organization_id"], ["acc_organization.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["acc_user_id"], ["acc_user.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invited_by_acc_user_id"], ["acc_user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["removed_by_acc_user_id"], ["acc_user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "acc_organization_id",
            "acc_user_id",
            "active_slot_sentinel",
            name="uq_acc_member_active_slot",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_row_format="DYNAMIC",
    )
    op.create_index("ix_acc_member_org_role_status", "acc_org_member", ["acc_organization_id", "role", "status"], unique=False)
    op.create_index("ix_acc_member_org_user", "acc_org_member", ["acc_organization_id", "acc_user_id"], unique=False)
    op.create_index("ix_acc_member_user_status", "acc_org_member", ["acc_user_id", "status"], unique=False)

    op.create_table(
        "acc_invitation",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("acc_organization_id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=150), nullable=False),
        sa.Column(
            "role",
            sa.Enum("owner", "admin", "accountant", "finance_executive", "viewer", name="accorgrole"),
            nullable=False,
        ),
        sa.Column(
            "invitation_purpose",
            sa.Enum("member_join", "designated_owner", name="accinvitationpurpose"),
            server_default=sa.text("'member_join'"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "pending_slot_sentinel",
            sa.SmallInteger(),
            nullable=True,
        ),
        sa.Column("invited_by_acc_user_id", sa.Integer(), nullable=True),
        sa.Column("invited_by_crm_user_id", sa.Integer(), nullable=True),
        sa.Column("accepted_by_acc_user_id", sa.Integer(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "(accepted_at IS NULL AND revoked_at IS NULL AND pending_slot_sentinel = 1) "
            "OR ((accepted_at IS NOT NULL OR revoked_at IS NOT NULL) AND pending_slot_sentinel IS NULL)",
            name="ck_acc_invite_pending_sentinel",
        ),
        sa.ForeignKeyConstraint(["acc_organization_id"], ["acc_organization.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["accepted_by_acc_user_id"], ["acc_user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["invited_by_acc_user_id"], ["acc_user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["invited_by_crm_user_id"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "acc_organization_id",
            "email",
            "pending_slot_sentinel",
            name="uq_acc_invite_pending_slot",
        ),
        sa.UniqueConstraint("token_hash", name="uq_acc_invite_token_hash"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_row_format="DYNAMIC",
    )
    op.create_index("ix_acc_invite_expires", "acc_invitation", ["expires_at"], unique=False)
    op.create_index("ix_acc_invite_org_email", "acc_invitation", ["acc_organization_id", "email"], unique=False)

    op.create_table(
        "acc_activation_request",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("crm_organization_id", sa.Integer(), nullable=False),
        sa.Column("requester_acc_user_id", sa.Integer(), nullable=False),
        sa.Column(
            "requested_role",
            sa.Enum("admin", "accountant", "finance_executive", "viewer", name="accrequestedrole"),
            server_default=sa.text("'accountant'"),
            nullable=False,
        ),
        sa.Column("requester_note", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("pending", "approved", "rejected", "expired", "cancelled", name="accactivationrequeststatus"),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column(
            "pending_req_sentinel",
            sa.SmallInteger(),
            nullable=True,
        ),
        sa.Column("reviewed_by_crm_user_id", sa.Integer(), nullable=True),
        sa.Column("designated_owner_email", sa.String(length=150), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "(status = 'pending' AND pending_req_sentinel = 1) "
            "OR (status <> 'pending' AND pending_req_sentinel IS NULL)",
            name="ck_acc_act_req_pending_sentinel",
        ),
        sa.ForeignKeyConstraint(["crm_organization_id"], ["organization.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["requester_acc_user_id"], ["acc_user.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewed_by_crm_user_id"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "crm_organization_id",
            "requester_acc_user_id",
            "pending_req_sentinel",
            name="uq_acc_act_req_pending",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_row_format="DYNAMIC",
    )
    op.create_index("ix_acc_act_req_crm_org_status", "acc_activation_request", ["crm_organization_id", "status"], unique=False)
    op.create_index("ix_acc_act_req_requester", "acc_activation_request", ["requester_acc_user_id", "status"], unique=False)

    op.create_table(
        "acc_handoff_nonce",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column(
            "handoff_type",
            sa.Enum("path_a_activate", "path_b_approve", "sso_launch", name="acchandofftype"),
            nullable=False,
        ),
        sa.Column("crm_organization_id", sa.Integer(), nullable=False),
        sa.Column("crm_user_id", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("consumed_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("jti", name="uq_acc_handoff_jti"),
    )
    op.create_index("ix_acc_handoff_expires", "acc_handoff_nonce", ["expires_at"], unique=False)

    op.create_table(
        "acc_audit_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("acc_organization_id", sa.Integer(), nullable=True),
        sa.Column("actor_acc_user_id", sa.Integer(), nullable=True),
        sa.Column("actor_crm_user_id", sa.Integer(), nullable=True),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("entity_type", sa.String(length=80), nullable=True),
        sa.Column("entity_id", sa.String(length=64), nullable=True),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("meta_json", sa.JSON(), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_acc_audit_event", "acc_audit_log", ["event_type", "created_at"], unique=False)
    op.create_index("ix_acc_audit_org_created", "acc_audit_log", ["acc_organization_id", "created_at"], unique=False)


def downgrade():
    op.drop_index("ix_acc_audit_org_created", table_name="acc_audit_log")
    op.drop_index("ix_acc_audit_event", table_name="acc_audit_log")
    op.drop_table("acc_audit_log")

    op.drop_index("ix_acc_handoff_expires", table_name="acc_handoff_nonce")
    op.drop_table("acc_handoff_nonce")

    op.drop_index("ix_acc_act_req_requester", table_name="acc_activation_request")
    op.drop_index("ix_acc_act_req_crm_org_status", table_name="acc_activation_request")
    op.drop_table("acc_activation_request")

    op.drop_index("ix_acc_invite_org_email", table_name="acc_invitation")
    op.drop_index("ix_acc_invite_expires", table_name="acc_invitation")
    op.drop_table("acc_invitation")

    op.drop_index("ix_acc_member_user_status", table_name="acc_org_member")
    op.drop_index("ix_acc_member_org_user", table_name="acc_org_member")
    op.drop_index("ix_acc_member_org_role_status", table_name="acc_org_member")
    op.drop_table("acc_org_member")

    op.drop_table("acc_org_workspace")

    op.drop_index("ix_acc_org_status", table_name="acc_organization")
    op.drop_index("ix_acc_org_origin", table_name="acc_organization")
    op.drop_table("acc_organization")

    op.drop_index("ix_acc_otp_lookup", table_name="acc_password_reset_otp")
    op.drop_index("ix_acc_otp_email_created", table_name="acc_password_reset_otp")
    op.drop_table("acc_password_reset_otp")

    op.drop_index("ix_acc_oauth_user", table_name="acc_oauth_identity")
    op.drop_table("acc_oauth_identity")

    op.drop_index("ix_acc_user_active", table_name="acc_user")
    op.drop_table("acc_user")
