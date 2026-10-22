import argparse
import json
import os
from pathlib import Path
from uuid import UUID, uuid5

import psycopg
from alembic import command
from alembic.config import Config
from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from supportops.domain.model import Principal, Role
from supportops.infrastructure.auth import passwords
from supportops.infrastructure.config import settings
from supportops.infrastructure.container import container
from supportops.infrastructure.models import ExportRow, TenantRow, UserRow

TENANTS = ("00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002")


def migrate():
    config = settings()
    command.upgrade(Config("alembic.ini"), "head")
    dsn = (config.admin_database_url or config.database_url).replace(
        "postgresql+psycopg://", "postgresql://", 1
    )
    with psycopg.connect(dsn, autocommit=True, prepare_threshold=0) as connection:
        PostgresSaver(connection).setup()
        connection.execute(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO supportops_app"
        )
        connection.execute(
            "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO supportops_app"
        )
        connection.execute("REVOKE UPDATE, DELETE ON audit_events FROM supportops_app")


def seed():
    app = container()
    if app.config.environment == "production":
        raise SystemExit(
            "La carga de demo está desactivada en producción; utiliza create-user e ingesta explícita"
        )
    password = app.config.demo_password
    if len(password) < 16:
        raise SystemExit("Define SUPPORTOPS_DEMO_PASSWORD con al menos 16 caracteres")
    with app.db.sessions() as session:
        for number, tenant in enumerate(TENANTS, 1):
            if session.get(TenantRow, tenant) is None:
                session.add(
                    TenantRow(
                        id=tenant,
                        name=f"Empresa Demo {number}",
                        plan="Pro" if number == 1 else "Basic",
                    )
                )
                session.flush()
            for role in Role:
                email = f"{role}@demo{number}.test"
                if session.scalar(select(UserRow).where(UserRow.email == email)) is None:
                    session.add(
                        UserRow(
                            tenant_id=tenant,
                            email=email,
                            role=str(role),
                            password_hash=passwords.hash(password),
                        )
                    )
        session.commit()
    docs = json.loads(Path("data/knowledge.json").read_text())
    for tenant in TENANTS:
        with app.db.sessions() as session:
            user = session.scalar(
                select(UserRow).where(UserRow.tenant_id == tenant, UserRow.role == "supervisor")
            )
            actor = Principal(user.id, tenant, user.email, Role.SUPERVISOR)
        with app.db(tenant) as work:
            for number in range(1, 4):
                export_id = str(uuid5(UUID(tenant), f"export-{number}"))
                if work.session.get(ExportRow, export_id) is None:
                    work.session.add(ExportRow(id=export_id, tenant_id=tenant, status="failed"))
            work.commit()
        app.support.ingest(
            actor,
            "webhook: entrega de informes",
            "manual/webhook",
            "Una notificación webhook de informe generado se reintenta con clave idempotente. Verifica el recibo del receptor antes de marcarla como entregada. El informe debe estar completed y disponer de un archivo válido.",
        )
        for document in docs:
            app.support.ingest(actor, document["title"], document["source"], document["content"])
    print(
        "Demo cargada: dos organizaciones, ocho usuarios, 37 documentos por organización y seis exportaciones. Contraseña: la configurada en .env."
    )


def create_user(email: str, organization: str, name: str, role: str):
    config = settings()
    password = os.environ.get("SUPPORTOPS_BOOTSTRAP_PASSWORD", "")
    if len(password) < 16:
        raise SystemExit("SUPPORTOPS_BOOTSTRAP_PASSWORD debe contener al menos 16 caracteres")
    engine = create_engine(config.database_url)
    with Session(engine) as session:
        tenant_id = str(UUID(organization))
        if session.get(TenantRow, tenant_id) is None:
            session.add(TenantRow(id=tenant_id, name=name, plan="Pro"))
            session.flush()
        if session.scalar(select(UserRow).where(UserRow.email == email.lower())):
            raise SystemExit("El usuario ya existe; no se cambia su contraseña")
        session.add(
            UserRow(
                tenant_id=tenant_id,
                email=email.lower(),
                role=role,
                password_hash=passwords.hash(password),
            )
        )
        session.commit()
    print("Usuario creado.")


def main():
    parser = argparse.ArgumentParser(description="Administración de SupportOps AI")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate")
    commands.add_parser("seed")
    user = commands.add_parser("create-user")
    user.add_argument("--email", required=True)
    user.add_argument("--organization", required=True)
    user.add_argument("--name", required=True)
    user.add_argument("--role", choices=list(Role), default="supervisor")
    args = parser.parse_args()
    if args.command == "migrate":
        migrate()
    elif args.command == "seed":
        seed()
    else:
        create_user(args.email, args.organization, args.name, args.role)


if __name__ == "__main__":
    main()
