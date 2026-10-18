from dataclasses import asdict

from sqlalchemy import select

from supportops.domain.cases import ResolutionPolicy
from supportops.domain.model import Conflict, NotFound, Role
from supportops.infrastructure.models import (
    AuditRow,
    MessageRow,
    OperationRow,
    SessionRow,
    TenantRow,
    UserRow,
)


class Cases:
    def __init__(self, session, tenant):
        self.session, self.tenant = session, tenant

    def messages(self, ticket_id, *, public_only=False):
        query = select(MessageRow).where(
            MessageRow.tenant_id == self.tenant, MessageRow.ticket_id == ticket_id
        )
        if public_only:
            query = query.where(MessageRow.visibility == "public")
        return [
            dict(
                id=r.id,
                author_id=r.author_id,
                body=r.body,
                visibility=r.visibility,
                created_at=r.created_at,
            )
            for r in self.session.scalars(query.order_by(MessageRow.created_at, MessageRow.id))
        ]

    def message(self, ticket_id, author, body, visibility, key):
        old = self.session.scalar(
            select(MessageRow).where(
                MessageRow.tenant_id == self.tenant, MessageRow.idempotency_key == key
            )
        )
        if old:
            if (old.ticket_id, old.author_id, old.body, old.visibility) != (
                ticket_id,
                author,
                body,
                visibility,
            ):
                raise Conflict("La clave de mensaje ya corresponde a otro contenido")
            return old.id
        row = MessageRow(
            tenant_id=self.tenant,
            ticket_id=ticket_id,
            author_id=author,
            body=body,
            visibility=visibility,
            idempotency_key=key,
        )
        self.session.add(row)
        self.session.flush()
        return row.id

    def members(self):
        return [
            dict(id=r.id, email=r.email, role=r.role)
            for r in self.session.scalars(
                select(UserRow).where(UserRow.tenant_id == self.tenant).order_by(UserRow.email)
            )
        ]

    def set_role(self, user_id, role):
        # Tenant lock serializes concurrent administrator demotions.
        self.session.scalar(select(TenantRow).where(TenantRow.id == self.tenant).with_for_update())
        user = self.session.scalar(
            select(UserRow)
            .where(UserRow.tenant_id == self.tenant, UserRow.id == user_id)
            .with_for_update()
        )
        if user is None:
            raise NotFound("Miembro no encontrado")
        if user.role == Role.ADMIN and role != Role.ADMIN:
            if len([u for u in self.members() if u["role"] == Role.ADMIN]) <= 1:
                raise Conflict("Debe permanecer al menos un administrador")
        user.role = role
        for row in self.session.scalars(select(SessionRow).where(SessionRow.user_id == user_id)):
            self.session.delete(row)

    def policy(self):
        row = self.session.scalar(select(TenantRow).where(TenantRow.id == self.tenant))
        if row is None:
            raise NotFound("Organización no encontrada")
        return ResolutionPolicy(**row.resolution_policy)

    def set_policy(self, policy):
        row = self.session.scalar(
            select(TenantRow).where(TenantRow.id == self.tenant).with_for_update()
        )
        row.resolution_policy = asdict(policy)

    def timeline(self, ticket_id):
        return [
            dict(id=r.id, event=r.event, actor=r.actor, details=r.details, created_at=r.created_at)
            for r in self.session.scalars(
                select(AuditRow)
                .where(AuditRow.tenant_id == self.tenant, AuditRow.ticket_id == ticket_id)
                .order_by(AuditRow.created_at, AuditRow.id)
            )
        ]

    def results(self, ticket_id):
        return [
            r.result
            for r in self.session.scalars(
                select(OperationRow)
                .where(OperationRow.tenant_id == self.tenant, OperationRow.ticket_id == ticket_id)
                .order_by(OperationRow.created_at, OperationRow.idempotency_key)
            )
        ]
