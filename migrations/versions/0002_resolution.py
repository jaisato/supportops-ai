"""Conversation, assignment, real report artifacts and durable delivery receipts."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE operations ADD COLUMN created_at TIMESTAMPTZ NOT NULL DEFAULT now()")
    op.execute(
        "ALTER TABLE tenants ADD COLUMN resolution_policy JSONB NOT NULL DEFAULT '{}'::jsonb"
    )
    op.execute("""ALTER TABLE tickets
        ADD COLUMN requester_id VARCHAR(36), ADD COLUMN assigned_to VARCHAR(36),
        ADD COLUMN team VARCHAR(30) NOT NULL DEFAULT 'support',
        ADD COLUMN priority VARCHAR(20) NOT NULL DEFAULT 'normal',
        ADD COLUMN due_at TIMESTAMPTZ, ADD COLUMN cycle INTEGER NOT NULL DEFAULT 1,
        ADD COLUMN investigation JSONB NOT NULL DEFAULT '[]'::jsonb""")
    op.execute("CREATE INDEX ix_tickets_requester_id ON tickets(requester_id)")
    op.execute("CREATE INDEX ix_tickets_assigned_to ON tickets(assigned_to)")
    op.execute("""ALTER TABLE exports
        ADD COLUMN owner_id VARCHAR(36),
        ADD COLUMN title VARCHAR(200) NOT NULL DEFAULT 'Informe de actividad',
        ADD COLUMN records JSONB NOT NULL DEFAULT '[{"fecha":"2026-01-01","concepto":"Dato de ejemplo","importe":"29.00"}]'::jsonb,
        ADD COLUMN error_code VARCHAR(50) DEFAULT 'E-104',
        ADD COLUMN artifact TEXT, ADD COLUMN artifact_sha256 VARCHAR(64),
        ADD COLUMN delivery_status VARCHAR(20) NOT NULL DEFAULT 'failed',
        ADD COLUMN delivery_attempts INTEGER NOT NULL DEFAULT 0,
        ADD COLUMN delivery_receipt VARCHAR(64)""")
    op.execute("CREATE INDEX ix_exports_owner_id ON exports(owner_id)")
    # Historical simulated completions remain unchanged: no fabricated artifact or delivery.
    op.execute("""CREATE TABLE case_messages (
        id VARCHAR(36) PRIMARY KEY, tenant_id VARCHAR(36) NOT NULL REFERENCES tenants(id),
        ticket_id VARCHAR(36) NOT NULL REFERENCES tickets(id), author_id VARCHAR(36) NOT NULL,
        visibility VARCHAR(20) NOT NULL, body TEXT NOT NULL,
        idempotency_key VARCHAR(200) NOT NULL UNIQUE, created_at TIMESTAMPTZ NOT NULL)""")
    op.execute("CREATE INDEX ix_case_messages_ticket_id ON case_messages(ticket_id)")
    op.execute("""CREATE TABLE webhook_receipts (
        key VARCHAR(200) PRIMARY KEY, tenant_id VARCHAR(36) NOT NULL REFERENCES tenants(id),
        payload_sha256 VARCHAR(64) NOT NULL, receipt VARCHAR(64) NOT NULL,
        payload JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL)""")
    for table in ("case_messages", "webhook_receipts"):
        op.execute(f"CREATE INDEX ix_{table}_tenant_id ON {table}(tenant_id)")
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_scope ON {table} USING (tenant_id = current_setting('app.tenant_id', true)) WITH CHECK (tenant_id = current_setting('app.tenant_id', true))"
        )


def downgrade():
    op.drop_column("operations", "created_at")
    op.drop_table("webhook_receipts")
    op.drop_table("case_messages")
    for column in (
        "owner_id",
        "title",
        "records",
        "error_code",
        "artifact",
        "artifact_sha256",
        "delivery_status",
        "delivery_attempts",
        "delivery_receipt",
    ):
        op.drop_column("exports", column)
    for column in (
        "requester_id",
        "assigned_to",
        "team",
        "priority",
        "due_at",
        "cycle",
        "investigation",
    ):
        op.drop_column("tickets", column)
    op.drop_column("tenants", "resolution_policy")
