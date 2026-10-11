"""Initial schema, frozen at creation time; tenant RLS is enforced for the application role."""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        "\nCREATE TABLE tenants (\n\tid VARCHAR(36) NOT NULL, \n\tname VARCHAR(200) NOT NULL, \n\tplan VARCHAR(40) NOT NULL, \n\tPRIMARY KEY (id)\n)\n\n"
    )
    op.execute(
        "\nCREATE TABLE audit_events (\n\tid VARCHAR(36) NOT NULL, \n\tticket_id VARCHAR(36), \n\tevent VARCHAR(80) NOT NULL, \n\tactor VARCHAR(100) NOT NULL, \n\tdetails JSONB NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\ttenant_id VARCHAR(36) NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(tenant_id) REFERENCES tenants (id)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_audit_events_ticket_id ON audit_events (ticket_id)")
    op.execute("CREATE INDEX ix_audit_events_tenant_id ON audit_events (tenant_id)")
    op.execute(
        "\nCREATE TABLE documents (\n\tid VARCHAR(36) NOT NULL, \n\ttitle VARCHAR(200) NOT NULL, \n\tsource VARCHAR(200) NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\ttenant_id VARCHAR(36) NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (tenant_id, source), \n\tFOREIGN KEY(tenant_id) REFERENCES tenants (id)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_documents_tenant_id ON documents (tenant_id)")
    op.execute(
        "\nCREATE TABLE exports (\n\tid VARCHAR(36) NOT NULL, \n\tstatus VARCHAR(30) NOT NULL, \n\texecutions INTEGER NOT NULL, \n\ttenant_id VARCHAR(36) NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(tenant_id) REFERENCES tenants (id)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_exports_tenant_id ON exports (tenant_id)")
    op.execute(
        "\nCREATE TABLE tickets (\n\tid VARCHAR(36) NOT NULL, \n\tsubject VARCHAR(200) NOT NULL, \n\tbody TEXT NOT NULL, \n\texport_id VARCHAR(36), \n\tstatus VARCHAR(30) NOT NULL, \n\tproposal JSONB, \n\tapproved_by VARCHAR(36), \n\trevision INTEGER NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\ttenant_id VARCHAR(36) NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(tenant_id) REFERENCES tenants (id)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_tickets_tenant_id ON tickets (tenant_id)")
    op.execute(
        "\nCREATE TABLE users (\n\tid VARCHAR(36) NOT NULL, \n\ttenant_id VARCHAR(36) NOT NULL, \n\temail VARCHAR(254) NOT NULL, \n\tpassword_hash TEXT NOT NULL, \n\trole VARCHAR(20) NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(tenant_id) REFERENCES tenants (id), \n\tUNIQUE (email)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_users_tenant_id ON users (tenant_id)")
    op.execute(
        "\nCREATE TABLE chunks (\n\tid VARCHAR(36) NOT NULL, \n\tdocument_id VARCHAR(36) NOT NULL, \n\tcontent TEXT NOT NULL, \n\tembedding VECTOR(384) NOT NULL, \n\tspace VARCHAR(200) NOT NULL, \n\ttenant_id VARCHAR(36) NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(document_id) REFERENCES documents (id) ON DELETE CASCADE, \n\tFOREIGN KEY(tenant_id) REFERENCES tenants (id)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_chunks_space ON chunks (space)")
    op.execute("CREATE INDEX ix_chunks_document_id ON chunks (document_id)")
    op.execute("CREATE INDEX ix_chunks_tenant_id ON chunks (tenant_id)")
    op.execute(
        "\nCREATE TABLE jobs (\n\tid VARCHAR(36) NOT NULL, \n\tticket_id VARCHAR(36) NOT NULL, \n\tkind VARCHAR(20) NOT NULL, \n\tstatus VARCHAR(20) NOT NULL, \n\tattempts INTEGER NOT NULL, \n\tavailable_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tlease_until TIMESTAMP WITH TIME ZONE, \n\terror VARCHAR(200), \n\ttenant_id VARCHAR(36) NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (tenant_id, ticket_id, kind), \n\tFOREIGN KEY(ticket_id) REFERENCES tickets (id), \n\tFOREIGN KEY(tenant_id) REFERENCES tenants (id)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_jobs_tenant_id ON jobs (tenant_id)")
    op.execute("CREATE INDEX jobs_due ON jobs (status, available_at)")
    op.execute(
        "\nCREATE TABLE operations (\n\tidempotency_key VARCHAR(200) NOT NULL, \n\tticket_id VARCHAR(36) NOT NULL, \n\taction VARCHAR(50) NOT NULL, \n\tresult JSONB NOT NULL, \n\ttenant_id VARCHAR(36) NOT NULL, \n\tPRIMARY KEY (idempotency_key), \n\tFOREIGN KEY(ticket_id) REFERENCES tickets (id), \n\tFOREIGN KEY(tenant_id) REFERENCES tenants (id)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_operations_tenant_id ON operations (tenant_id)")
    op.execute(
        "\nCREATE TABLE run_metrics (\n\tid VARCHAR(36) NOT NULL, \n\tticket_id VARCHAR(36) NOT NULL, \n\tprovider VARCHAR(30) NOT NULL, \n\tmodel VARCHAR(100) NOT NULL, \n\tinput_tokens INTEGER NOT NULL, \n\toutput_tokens INTEGER NOT NULL, \n\telapsed_ms DOUBLE PRECISION NOT NULL, \n\tcost_usd DOUBLE PRECISION, \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\ttenant_id VARCHAR(36) NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (ticket_id), \n\tFOREIGN KEY(ticket_id) REFERENCES tickets (id), \n\tFOREIGN KEY(tenant_id) REFERENCES tenants (id)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_run_metrics_tenant_id ON run_metrics (tenant_id)")
    op.execute(
        "\nCREATE TABLE sessions (\n\ttoken_hash VARCHAR(64) NOT NULL, \n\tuser_id VARCHAR(36) NOT NULL, \n\texpires_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (token_hash), \n\tFOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE\n)\n\n"
    )
    op.execute("CREATE INDEX ix_sessions_expires_at ON sessions (expires_at)")
    op.execute("ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE audit_events FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_scope ON audit_events USING (tenant_id = current_setting('app.tenant_id', true)) WITH CHECK (tenant_id = current_setting('app.tenant_id', true))"
    )
    op.execute("ALTER TABLE documents ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE documents FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_scope ON documents USING (tenant_id = current_setting('app.tenant_id', true)) WITH CHECK (tenant_id = current_setting('app.tenant_id', true))"
    )
    op.execute("ALTER TABLE exports ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE exports FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_scope ON exports USING (tenant_id = current_setting('app.tenant_id', true)) WITH CHECK (tenant_id = current_setting('app.tenant_id', true))"
    )
    op.execute("ALTER TABLE tickets ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tickets FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_scope ON tickets USING (tenant_id = current_setting('app.tenant_id', true)) WITH CHECK (tenant_id = current_setting('app.tenant_id', true))"
    )
    op.execute("ALTER TABLE chunks ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE chunks FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_scope ON chunks USING (tenant_id = current_setting('app.tenant_id', true)) WITH CHECK (tenant_id = current_setting('app.tenant_id', true))"
    )
    op.execute("ALTER TABLE jobs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE jobs FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_scope ON jobs USING (tenant_id = current_setting('app.tenant_id', true)) WITH CHECK (tenant_id = current_setting('app.tenant_id', true))"
    )
    op.execute("ALTER TABLE operations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE operations FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_scope ON operations USING (tenant_id = current_setting('app.tenant_id', true)) WITH CHECK (tenant_id = current_setting('app.tenant_id', true))"
    )
    op.execute("ALTER TABLE run_metrics ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE run_metrics FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_scope ON run_metrics USING (tenant_id = current_setting('app.tenant_id', true)) WITH CHECK (tenant_id = current_setting('app.tenant_id', true))"
    )
    op.execute("CREATE INDEX chunks_fts ON chunks USING gin(to_tsvector('spanish', content))")


def downgrade():
    op.drop_table("sessions")
    op.drop_table("run_metrics")
    op.drop_table("operations")
    op.drop_table("jobs")
    op.drop_table("chunks")
    op.drop_table("users")
    op.drop_table("tickets")
    op.drop_table("exports")
    op.drop_table("documents")
    op.drop_table("audit_events")
    op.drop_table("tenants")
