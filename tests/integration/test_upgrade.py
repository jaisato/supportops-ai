from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.integration


def test_upgrade_preserves_historical_cases_audit_and_simulated_exports(resources, monkeypatch):
    from supportops.infrastructure import config as module

    name = "supportops_upgrade_" + uuid4().hex[:12]
    admin = create_engine(resources.config.admin_database_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = (
        make_url(resources.config.admin_database_url)
        .set(database=name)
        .render_as_string(hide_password=False)
    )
    config = resources.config.model_copy(update={"admin_database_url": url, "database_url": url})
    monkeypatch.setattr(module, "settings", lambda: config)
    database = create_engine(url)
    try:
        command.upgrade(Config("alembic.ini"), "0001")
        with database.begin() as conn:
            conn.execute(
                text("INSERT INTO tenants (id,name,plan) VALUES ('legacy','Legacy','Pro')")
            )
            conn.execute(
                text(
                    "INSERT INTO tickets (id,tenant_id,subject,body,status,revision,created_at) VALUES ('case','legacy','Historical subject','Original body','resolved',7,now())"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO exports (id,tenant_id,status,executions) VALUES ('export','legacy','completed',1)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO audit_events (id,tenant_id,event,actor,details,created_at) VALUES ('audit','legacy','action.executed','original-user','{}',now())"
                )
            )
        command.upgrade(Config("alembic.ini"), "head")
        with database.connect() as conn:
            ticket = conn.execute(
                text("SELECT body,status,revision,cycle,requester_id FROM tickets WHERE id='case'")
            ).one()
            assert tuple(ticket) == ("Original body", "resolved", 7, 1, None)
            report = conn.execute(
                text("SELECT status,executions,artifact FROM exports WHERE id='export'")
            ).one()
            assert tuple(report) == ("completed", 1, None)
            assert (
                conn.execute(text("SELECT actor FROM audit_events WHERE id='audit'")).scalar_one()
                == "original-user"
            )
    finally:
        database.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()
