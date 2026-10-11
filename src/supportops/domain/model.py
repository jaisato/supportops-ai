"""Business vocabulary and invariants. Standard library only."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4


def utcnow() -> datetime:
    return datetime.now(UTC)


def identity() -> str:
    return str(uuid4())


class DomainError(Exception):
    status = 400


class NotFound(DomainError):
    status = 404


class Forbidden(DomainError):
    status = 403


class Conflict(DomainError):
    status = 409


class Role(StrEnum):
    OPERATOR = "operator"
    SUPERVISOR = "supervisor"


class Status(StrEnum):
    NEW = "new"
    REVIEW = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    RESOLVED = "resolved"
    ESCALATED = "escalated"
    FAILED = "failed"


class Action(StrEnum):
    REPLY = "reply"
    RETRY_EXPORT = "retry_export"
    ESCALATE = "create_escalation"


@dataclass(frozen=True)
class Principal:
    id: str
    tenant_id: str
    email: str
    role: Role

    def require_supervisor(self) -> None:
        if self.role != Role.SUPERVISOR:
            raise Forbidden("Se requiere el rol supervisor")


@dataclass(frozen=True)
class Evidence:
    id: str
    title: str
    text: str
    score: float = 0.0


@dataclass(frozen=True)
class Proposal:
    category: str
    answer: str
    action: Action
    arguments: dict[str, str]
    evidence: tuple[Evidence, ...]
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0

    def __post_init__(self) -> None:
        if not self.answer.strip() or len(self.answer) > 12000:
            raise DomainError("La respuesta debe contener entre 1 y 12000 caracteres")
        if self.input_tokens < 0 or self.output_tokens < 0:
            raise DomainError("Consumo de tokens inválido")
        if self.action == Action.RETRY_EXPORT:
            if set(self.arguments) != {"export_id"} or not self.arguments["export_id"]:
                raise DomainError("La exportación debe estar identificada")
        elif self.arguments:
            raise DomainError("Esta acción no admite argumentos")

    @property
    def digest(self) -> str:
        payload = json.dumps(
            asdict(self), sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        return hashlib.sha256(payload.encode()).hexdigest()


@dataclass
class Ticket:
    tenant_id: str
    subject: str
    body: str
    export_id: str | None = None
    id: str = field(default_factory=identity)
    status: Status = Status.NEW
    proposal: Proposal | None = None
    approved_by: str | None = None
    revision: int = 1
    created_at: datetime = field(default_factory=utcnow)

    def __post_init__(self) -> None:
        if not self.subject.strip() or len(self.subject) > 200:
            raise DomainError("El asunto debe contener entre 1 y 200 caracteres")
        if not self.body.strip() or len(self.body) > 10000:
            raise DomainError("El texto debe contener entre 1 y 10000 caracteres")

    def propose(self, proposal: Proposal) -> None:
        if self.status not in {Status.NEW, Status.FAILED}:
            raise Conflict("El ticket ya tiene una propuesta")
        if (
            proposal.action == Action.RETRY_EXPORT
            and proposal.arguments["export_id"] != self.export_id
        ):
            raise DomainError("La acción no corresponde a la exportación del ticket")
        self.proposal = proposal
        self.status = Status.REVIEW
        self.revision += 1

    def decide(self, actor: Principal, digest: str, approve: bool) -> bool:
        actor.require_supervisor()
        if actor.tenant_id != self.tenant_id:
            raise Forbidden("Organización incorrecta")
        if self.proposal is None or digest != self.proposal.digest:
            raise Conflict("La propuesta ha cambiado; vuelve a revisarla")
        if approve and self.status in {Status.APPROVED, Status.RESOLVED, Status.ESCALATED}:
            return False
        if not approve and self.status == Status.REJECTED:
            return False
        if self.status != Status.REVIEW:
            raise Conflict("El ticket no está pendiente de aprobación")
        self.status = Status.APPROVED if approve else Status.REJECTED
        self.approved_by = actor.id if approve else None
        self.revision += 1
        return True

    def finish(self) -> None:
        if self.status != Status.APPROVED or self.proposal is None or self.approved_by is None:
            raise Conflict("No existe una aprobación válida")
        self.status = (
            Status.ESCALATED if self.proposal.action == Action.ESCALATE else Status.RESOLVED
        )
        self.revision += 1
