import os
import secrets
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from supportops.domain.model import Principal, Role
from supportops.infrastructure.auth import passwords
from supportops.infrastructure.config import Settings
from supportops.infrastructure.container import Container
from supportops.infrastructure.models import ExportRow, TenantRow, UserRow


@pytest.fixture(scope="session")
def database_settings():
    admin_url = os.environ.get("TEST_ADMIN_DATABASE_URL")
    if not admin_url:
        pytest.skip("Set TEST_ADMIN_DATABASE_URL to run real PostgreSQL tests")
    name = "supportops_test_" + uuid4().hex[:12]
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    admin = make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    runtime = (
        make_url(os.environ["TEST_DATABASE_URL"])
        .set(database=name)
        .render_as_string(hide_password=False)
    )
    config = Settings(
        _env_file=None,
        environment="test",
        database_url=runtime,
        admin_database_url=admin,
        redis_url=os.environ["TEST_REDIS_URL"],
        demo_password=secrets.token_hex(24),
    )
    from supportops.infrastructure import config as module

    old = module.settings
    module.settings = lambda: config
    try:
        command.upgrade(Config("alembic.ini"), "head")
    finally:
        module.settings = old
    dsn = admin.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(dsn, autocommit=True) as conn:
        PostgresSaver(conn).setup()
        conn.execute(
            "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO supportops_app"
        )
        conn.execute("REVOKE UPDATE,DELETE ON audit_events FROM supportops_app")
    yield config
    with admin_engine.connect() as conn:
        conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    admin_engine.dispose()


@pytest.fixture
def resources(database_settings):
    app = Container(database_settings)
    yield app
    app.db.engine.dispose()


@pytest.fixture
def identities(resources):
    suffix = uuid4().hex[:8]
    tenant, other = str(uuid4()), str(uuid4())
    supervisor = Principal(
        str(uuid4()), tenant, f"supervisor-{suffix}@example.test", Role.SUPERVISOR
    )
    operator = Principal(str(uuid4()), tenant, f"operator-{suffix}@example.test", Role.OPERATOR)
    outsider = Principal(str(uuid4()), other, f"outsider-{suffix}@example.test", Role.SUPERVISOR)
    with resources.db.sessions() as session:
        session.add_all(
            [
                TenantRow(id=tenant, name="Alpha", plan="Pro"),
                TenantRow(id=other, name="Beta", plan="Basic"),
            ]
        )
        session.flush()
        for user in [supervisor, operator, outsider]:
            session.add(
                UserRow(
                    id=user.id,
                    tenant_id=user.tenant_id,
                    email=user.email,
                    role=str(user.role),
                    password_hash=passwords.hash(resources.config.demo_password),
                )
            )
        session.commit()
    for user in [supervisor, outsider]:
        for category, content in [
            (
                "export",
                "Error E-104: la exportación fallida permite reintento aprobado y verificación completed.",
            ),
            (
                "permissions",
                "Los permisos requieren escalar a un administrador. No cambiar roles automáticamente.",
            ),
            (
                "plan",
                "El plan Pro permite 1000 exportaciones y Basic 100. Consultar la cuota del plan.",
            ),
        ]:
            resources.support.ingest(user, category, f"manual/{category}", content)
    return supervisor, operator, outsider


@pytest.fixture
def export_id(resources, identities):
    value = str(uuid4())
    with resources.db(identities[0].tenant_id) as work:
        work.session.add(ExportRow(id=value, tenant_id=identities[0].tenant_id, status="failed"))
        work.commit()
    return value


@pytest.fixture
def client(resources):
    from supportops.entrypoints.api import create_app

    with TestClient(create_app(resources)) as value:
        yield value


@pytest.fixture
def authenticated(client, identities, resources):
    user = identities[0]
    result = client.post(
        "/api/auth/login", json={"email": user.email, "password": resources.config.demo_password}
    )
    assert result.status_code == 200, result.text
    client.headers["x-csrf-token"] = result.json()["csrf_token"]
    return client


@pytest.fixture
def ragas_client_factory(monkeypatch):
    """Real GenAI/Instructor/Ragas stack, replacing only the external SDK call."""
    import asyncio
    import json
    from unittest.mock import create_autospec

    from google import genai
    from google.genai import types

    def build(payloads):
        client = genai.Client(api_key="contract-test-not-a-real-key")
        remaining = iter(payloads)
        client.test_loop_ids = []

        async def generate(**kwargs):
            client.test_loop_ids.append(id(asyncio.get_running_loop()))
            return types.GenerateContentResponse(
                candidates=[
                    types.Candidate(
                        content=types.Content(
                            role="model", parts=[types.Part(text=json.dumps(next(remaining)))]
                        ),
                        finish_reason="STOP",
                    )
                ]
            )

        monkeypatch.setattr(
            client.aio.models,
            "generate_content",
            create_autospec(client.aio.models.generate_content, side_effect=generate),
        )
        return client

    return build
