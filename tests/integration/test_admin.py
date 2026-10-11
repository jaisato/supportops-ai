from uuid import uuid4

import pytest
from sqlalchemy import select

from supportops.domain.model import Role
from supportops.infrastructure.auth import Auth
from supportops.infrastructure.models import UserRow

pytestmark = pytest.mark.integration


def test_administration_is_repeatable_and_does_not_reset_passwords(resources, monkeypatch):
    from supportops.entrypoints import cli

    monkeypatch.setattr(cli, "settings", lambda: resources.config)
    monkeypatch.setattr(cli, "container", lambda: resources)
    cli.seed()
    cli.seed()
    with resources.db.sessions() as session:
        users = list(session.scalars(select(UserRow).where(UserRow.email.like("%@demo1.test"))))
    assert len(users) == 2
    assert (
        Auth(resources.db).login("supervisor@demo1.test", resources.config.demo_password)[1].role
        == Role.SUPERVISOR
    )
    tenant = str(uuid4())
    monkeypatch.setenv("SUPPORTOPS_BOOTSTRAP_PASSWORD", resources.config.demo_password)
    email = f"admin-{uuid4().hex}@example.test"
    cli.create_user(email, tenant, "Customer", "supervisor")
    assert Auth(resources.db).login(email, resources.config.demo_password)[1].tenant_id == tenant
    with pytest.raises(SystemExit, match="ya existe"):
        cli.create_user(email, tenant, "Customer", "supervisor")
    monkeypatch.setenv("SUPPORTOPS_BOOTSTRAP_PASSWORD", "short")
    with pytest.raises(SystemExit, match="16 caracteres"):
        cli.create_user("x@example.test", tenant, "Customer", "operator")


def test_production_cannot_seed_demo_and_short_password_is_rejected(resources, monkeypatch):
    from supportops.entrypoints import cli

    monkeypatch.setattr(cli, "container", lambda: resources)
    resources.config.environment = "production"
    with pytest.raises(SystemExit, match="desactivada"):
        cli.seed()
    resources.config.environment = "test"
    original = resources.config.demo_password
    resources.config.demo_password = "short"
    try:
        with pytest.raises(SystemExit, match="16 caracteres"):
            cli.seed()
    finally:
        resources.config.demo_password = original


def test_migrate_is_idempotent_and_command_dispatch(resources, monkeypatch):
    from supportops.entrypoints import cli
    from supportops.infrastructure import config as settings_module

    monkeypatch.setattr(cli, "settings", lambda: resources.config)
    monkeypatch.setattr(settings_module, "settings", lambda: resources.config)
    cli.migrate()
    cli.migrate()
    calls = []
    monkeypatch.setattr(cli, "seed", lambda: calls.append("seed"))
    monkeypatch.setattr(cli, "migrate", lambda: calls.append("migrate"))
    monkeypatch.setattr(cli, "create_user", lambda *args: calls.append("user"))
    for command in ["seed", "migrate"]:
        monkeypatch.setattr("sys.argv", ["supportops", command])
        cli.main()
    monkeypatch.setattr(
        "sys.argv",
        [
            "supportops",
            "create-user",
            "--email",
            "a@example.test",
            "--organization",
            str(uuid4()),
            "--name",
            "Demo",
        ],
    )
    cli.main()
    assert calls == ["seed", "migrate", "user"]
