"""add multi-event whatsmarketing webhook config table and safe legacy migration

Revision ID: k6a7b8c9d0e1
Revises: j5f6a7b8c9d0
Create Date: 2026-12-11 11:30:00.000000
"""
from datetime import datetime
from urllib.parse import urlparse
from alembic import op
import sqlalchemy as sa


revision = "k6a7b8c9d0e1"
down_revision = "j5f6a7b8c9d0"
branch_labels = None
depends_on = None


_ASSIGNMENT_LEGACY_EVENTS = ("INITIAL_ASSIGNMENT", "REASSIGNMENT", "measurement_assignment")


def _is_basic_http_url(raw_url: str) -> bool:
    clean = (raw_url or "").strip()
    if not clean:
        return False
    parsed = urlparse(clean)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc) and bool(parsed.hostname)


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "whatsmarketing_webhook_config" not in tables:
        op.create_table(
            "whatsmarketing_webhook_config",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("organization_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("event_type", sa.String(length=64), nullable=False),
            sa.Column("webhook_url", sa.Text(), nullable=False),
            sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("created_by_id", sa.Integer(), nullable=True),
            sa.Column("updated_by_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["created_by_id"], ["employee.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["updated_by_id"], ["employee.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("organization_id", "event_type", name="uq_wm_webhook_cfg_org_event"),
        )
        op.create_index(
            op.f("ix_whatsmarketing_webhook_config_organization_id"),
            "whatsmarketing_webhook_config",
            ["organization_id"],
            unique=False,
        )
        op.create_index(
            op.f("ix_whatsmarketing_webhook_config_event_type"),
            "whatsmarketing_webhook_config",
            ["event_type"],
            unique=False,
        )
        op.create_index(
            op.f("ix_whatsmarketing_webhook_config_is_enabled"),
            "whatsmarketing_webhook_config",
            ["is_enabled"],
            unique=False,
        )
        op.create_index(
            "ix_wm_webhook_cfg_org_event_enabled",
            "whatsmarketing_webhook_config",
            ["organization_id", "event_type", "is_enabled"],
            unique=False,
        )

    if "whatsapp_notification_log" in tables:
        log_cols = {c["name"] for c in inspector.get_columns("whatsapp_notification_log")}
        if "webhook_config_id" not in log_cols:
            with op.batch_alter_table("whatsapp_notification_log") as batch_op:
                batch_op.add_column(sa.Column("webhook_config_id", sa.Integer(), nullable=True))
                batch_op.create_index(
                    op.f("ix_whatsapp_notification_log_webhook_config_id"),
                    ["webhook_config_id"],
                    unique=False,
                )
                batch_op.create_foreign_key(
                    "fk_wa_log_webhook_config_id",
                    "whatsmarketing_webhook_config",
                    ["webhook_config_id"],
                    ["id"],
                    ondelete="SET NULL",
                )

    if "whatsmarketing_settings" in tables:
        ws_cols = {c["name"] for c in inspector.get_columns("whatsmarketing_settings")}
        with op.batch_alter_table("whatsmarketing_settings") as batch_op:
            if "migration_status" not in ws_cols:
                batch_op.add_column(sa.Column("migration_status", sa.String(length=32), nullable=True))
            if "migrated_event_type" not in ws_cols:
                batch_op.add_column(sa.Column("migrated_event_type", sa.String(length=64), nullable=True))
            if "migrated_at" not in ws_cols:
                batch_op.add_column(sa.Column("migrated_at", sa.DateTime(), nullable=True))

        # Safely migrate unambiguous legacy single-webhook configurations without overwriting existing data.
        now_utc = datetime.utcnow()
        legacy_rows = conn.execute(
            sa.text(
                "SELECT id, organization_id, webhook_url, is_enabled, updated_by_id, "
                "created_at, updated_at, migration_status "
                "FROM whatsmarketing_settings "
                "WHERE webhook_url IS NOT NULL AND TRIM(webhook_url) != ''"
            )
        ).fetchall()

        for row in legacy_rows:
            settings_id = row[0]
            org_id = row[1]
            webhook_url = (row[2] or "").strip()
            is_enabled = bool(row[3])
            updated_by_id = row[4]
            created_at = row[5] or now_utc
            updated_at = row[6] or now_utc
            migration_status = row[7]

            if migration_status in ("MIGRATED", "RESOLVED", "DISMISSED"):
                continue

            existing_cfgs = conn.execute(
                sa.text(
                    "SELECT id, event_type FROM whatsmarketing_webhook_config "
                    "WHERE organization_id = :org_id"
                ),
                {"org_id": org_id},
            ).fetchall()

            if existing_cfgs:
                has_assignment_cfg = any(r[1] == "measurement_assignment" for r in existing_cfgs)
                conn.execute(
                    sa.text(
                        "UPDATE whatsmarketing_settings SET migration_status = :st WHERE id = :sid"
                    ),
                    {
                        "st": "RESOLVED" if has_assignment_cfg else "PENDING_CONFIRMATION",
                        "sid": settings_id,
                    },
                )
                continue

            distinct_events = set()
            if "whatsapp_notification_log" in tables:
                ev_rows = conn.execute(
                    sa.text(
                        "SELECT DISTINCT event_type FROM whatsapp_notification_log "
                        "WHERE organization_id = :org_id AND event_type != 'MANUAL_RETRY'"
                    ),
                    {"org_id": org_id},
                ).fetchall()
                distinct_events = {r[0] for r in ev_rows if r[0]}

            is_unambiguous_assignment = (
                bool(distinct_events)
                and distinct_events.issubset(set(_ASSIGNMENT_LEGACY_EVENTS))
                and _is_basic_http_url(webhook_url)
            )

            if is_unambiguous_assignment:
                conn.execute(
                    sa.text(
                        "INSERT INTO whatsmarketing_webhook_config "
                        "(organization_id, name, event_type, webhook_url, is_enabled, "
                        "created_by_id, updated_by_id, created_at, updated_at) "
                        "VALUES (:org_id, :name, :event_type, :webhook_url, :is_enabled, "
                        ":created_by_id, :updated_by_id, :created_at, :updated_at)"
                    ),
                    {
                        "org_id": org_id,
                        "name": "Measurement Assignment Webhook",
                        "event_type": "measurement_assignment",
                        "webhook_url": webhook_url,
                        "is_enabled": 1 if is_enabled else 0,
                        "created_by_id": updated_by_id,
                        "updated_by_id": updated_by_id,
                        "created_at": created_at,
                        "updated_at": updated_at,
                    },
                )
                inserted = conn.execute(
                    sa.text(
                        "SELECT id FROM whatsmarketing_webhook_config "
                        "WHERE organization_id = :org_id AND event_type = 'measurement_assignment'"
                    ),
                    {"org_id": org_id},
                ).fetchone()
                if inserted and "whatsapp_notification_log" in tables:
                    conn.execute(
                        sa.text(
                            "UPDATE whatsapp_notification_log "
                            "SET webhook_config_id = :cfg_id "
                            "WHERE organization_id = :org_id AND webhook_config_id IS NULL "
                            "AND event_type IN ('INITIAL_ASSIGNMENT', 'REASSIGNMENT', 'measurement_assignment', 'MANUAL_RETRY')"
                        ),
                        {"cfg_id": inserted[0], "org_id": org_id},
                    )
                conn.execute(
                    sa.text(
                        "UPDATE whatsmarketing_settings "
                        "SET migration_status = 'MIGRATED', migrated_event_type = 'measurement_assignment', migrated_at = :ts "
                        "WHERE id = :sid"
                    ),
                    {"ts": now_utc, "sid": settings_id},
                )
            else:
                # Ambiguous mapping (zero historical logs or mixed assignment/reschedule logs) -> require Admin confirmation
                conn.execute(
                    sa.text(
                        "UPDATE whatsmarketing_settings SET migration_status = 'PENDING_CONFIRMATION' WHERE id = :sid"
                    ),
                    {"sid": settings_id},
                )


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "whatsapp_notification_log" in tables:
        log_cols = {c["name"] for c in inspector.get_columns("whatsapp_notification_log")}
        log_fks = {fk["name"] for fk in inspector.get_foreign_keys("whatsapp_notification_log") if fk.get("name")}
        log_idxs = {idx["name"] for idx in inspector.get_indexes("whatsapp_notification_log") if idx.get("name")}
        with op.batch_alter_table("whatsapp_notification_log") as batch_op:
            if "fk_wa_log_webhook_config_id" in log_fks:
                batch_op.drop_constraint("fk_wa_log_webhook_config_id", type_="foreignkey")
            idx_name = op.f("ix_whatsapp_notification_log_webhook_config_id")
            if idx_name in log_idxs:
                batch_op.drop_index(idx_name)
            if "webhook_config_id" in log_cols:
                batch_op.drop_column("webhook_config_id")

    if "whatsmarketing_settings" in tables:
        ws_cols = {c["name"] for c in inspector.get_columns("whatsmarketing_settings")}
        with op.batch_alter_table("whatsmarketing_settings") as batch_op:
            for col in ("migrated_at", "migrated_event_type", "migration_status"):
                if col in ws_cols:
                    batch_op.drop_column(col)

    if "whatsmarketing_webhook_config" in tables:
        op.drop_table("whatsmarketing_webhook_config")
