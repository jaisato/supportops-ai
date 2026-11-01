from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    Interval,
    bindparam,
    case,
    cast,
    create_engine,
    delete,
    extract,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from supportops.domain.cases import (
    SLA_DEFAULT_PRIORITY,
    SLA_HOURS_BY_PRIORITY,
    TERMINAL_STATUSES,
    sla_at_risk_seconds,
    sla_window_hours,
)
from supportops.domain.model import (
    Action,
    Conflict,
    Evidence,
    NotFound,
    Proposal,
    Status,
    Ticket,
    utcnow,
)
from supportops.infrastructure.cases import Cases
from supportops.infrastructure.config import Settings
from supportops.infrastructure.models import (
    AuditRow,
    ChunkRow,
    DocumentRow,
    JobRow,
    MetricRow,
    TicketRow,
)
from supportops.infrastructure.operations import ReportOperations


def proposal_from_dict(value: dict[str, Any] | None) -> Proposal | None:
    if value is None:
        return None
    return Proposal(
        **{
            **value,
            "action": Action(value["action"]),
            "evidence": tuple(Evidence(**e) for e in value["evidence"]),
        }
    )


def ticket_from_row(row: TicketRow) -> Ticket:
    return Ticket(
        tenant_id=row.tenant_id,
        subject=row.subject,
        body=row.body,
        export_id=row.export_id,
        id=row.id,
        status=Status(row.status),
        proposal=proposal_from_dict(row.proposal),
        approved_by=row.approved_by,
        revision=row.revision,
        created_at=row.created_at,
        requester_id=row.requester_id,
        assigned_to=row.assigned_to,
        team=row.team,
        priority=row.priority,
        due_at=row.due_at,
        cycle=row.cycle,
        investigation=row.investigation,
    )


SLA_STATES = ("breached", "at_risk", "ok", "completed")
SLA_RANK = {state: rank for rank, state in enumerate(SLA_STATES)}


class SlaColumns:
    """SQL expressions that mirror ``supportops.domain.cases.sla_evaluation`` exactly.

    ``now`` is bound once from the application clock, the same instant the domain uses to
    evaluate the returned page, so counts, filters and items never disagree.
    """

    def __init__(self, now: datetime):
        self.now = bindparam("sla_now", now, type_=DateTime(timezone=True))
        priorities = list(SLA_HOURS_BY_PRIORITY)
        hours = case(
            *[(TicketRow.priority == p, sla_window_hours(p)) for p in priorities],
            else_=sla_window_hours(SLA_DEFAULT_PRIORITY),
        )
        threshold = case(
            *[(TicketRow.priority == p, sla_at_risk_seconds(p)) for p in priorities],
            else_=sla_at_risk_seconds(SLA_DEFAULT_PRIORITY),
        )
        self.deadline = func.coalesce(
            TicketRow.due_at,
            TicketRow.created_at + func.make_interval(0, 0, 0, 0, hours, type_=Interval),
        )
        # Python's int() truncates toward zero; trunc() does the same with the epoch.
        self.remaining = cast(func.trunc(extract("epoch", self.deadline - self.now)), BigInteger)
        self.completed = TicketRow.status.in_(sorted(str(s) for s in TERMINAL_STATUSES))
        branches = [
            (self.completed, "completed"),
            (self.remaining < 0, "breached"),
            (self.remaining <= threshold, "at_risk"),
        ]
        self.state = case(*branches, else_="ok")
        self.rank = case(
            *[(condition, SLA_RANK[state]) for condition, state in branches],
            else_=SLA_RANK["ok"],
        )


class Tickets:
    def __init__(self, session: Session, tenant: str):
        self.session, self.tenant = session, tenant

    def sla_summary(self, now: datetime) -> dict[str, int]:
        """Count the tenant's cases per SLA state with a single aggregate query."""
        per_ticket = (
            select(SlaColumns(now).state.label("sla_status"))
            .where(TicketRow.tenant_id == self.tenant)
            .subquery()
        )
        counted = self.session.execute(
            select(per_ticket.c.sla_status, func.count()).group_by(per_ticket.c.sla_status)
        )
        summary = dict.fromkeys(SLA_STATES, 0)
        summary.update({str(state): int(count) for state, count in counted})
        return summary

    def sla_queue(
        self, now: datetime, *, status: str | None, limit: int, offset: int
    ) -> list[Ticket]:
        """Open cases by urgency; ``status="completed"`` pages the terminal history instead.

        Filtering, ordering and pagination run in PostgreSQL so the ever-growing terminal
        history is never loaded to rank the open queue.
        """
        sla = SlaColumns(now)
        query = select(TicketRow).where(TicketRow.tenant_id == self.tenant)
        if status == "completed":
            query = query.where(sla.completed)
        else:
            query = query.where(~sla.completed)
            if status is not None:
                query = query.where(sla.state == status)
        ordered = query.order_by(sla.rank, sla.remaining, TicketRow.created_at, TicketRow.id)
        page = self.session.scalars(ordered.offset(offset).limit(limit))
        return [ticket_from_row(r) for r in page]

    def get(self, ticket_id: str, *, lock: bool = False) -> Ticket:
        query = select(TicketRow).where(
            TicketRow.id == ticket_id, TicketRow.tenant_id == self.tenant
        )
        if lock:
            query = query.with_for_update()
        row = self.session.scalar(query)
        if row is None:
            raise NotFound("Ticket no encontrado")
        return ticket_from_row(row)

    def list(self, limit: int | None = 100, requester_id: str | None = None) -> list[Ticket]:
        query = select(TicketRow).where(TicketRow.tenant_id == self.tenant)
        if requester_id is not None:
            query = query.where(TicketRow.requester_id == requester_id)
        ordered = query.order_by(TicketRow.created_at.desc())
        if limit is not None:
            ordered = ordered.limit(limit)
        return [ticket_from_row(r) for r in self.session.scalars(ordered)]

    def save(self, ticket: Ticket) -> None:
        if ticket.tenant_id != self.tenant:
            raise Conflict("Organización incorrecta")
        row = self.session.scalar(
            select(TicketRow).where(TicketRow.id == ticket.id, TicketRow.tenant_id == self.tenant)
        )
        values = asdict(ticket)
        values["status"] = str(ticket.status)
        if row is None:
            self.session.add(TicketRow(**values))
        else:
            for key, value in values.items():
                setattr(row, key, value)
        self.session.flush()


class Knowledge:
    def __init__(self, session: Session, tenant: str):
        self.session, self.tenant = session, tenant

    def search(self, query: str, vector: list[float], space: str, limit: int) -> list[Evidence]:
        # Exact vector scan is intentional for the bounded corpus. Tenant filtering happens
        # before ranking. RRF combines independently ranked semantic and lexical candidates.
        sql = text("""
            WITH eligible AS (
                SELECT c.id, c.content, c.embedding, d.title
                FROM chunks c JOIN documents d ON d.id = c.document_id
                WHERE c.tenant_id = :tenant AND d.tenant_id = :tenant AND c.space = :space
            ), semantic AS (
                SELECT id, row_number() OVER (ORDER BY embedding <=> CAST(:vector AS vector), id) AS rank
                FROM eligible ORDER BY embedding <=> CAST(:vector AS vector), id LIMIT 30
            ), lexical AS (
                SELECT id, row_number() OVER (ORDER BY ts_rank_cd(to_tsvector('spanish', content), websearch_to_tsquery('spanish', :query)) DESC, id) AS rank
                FROM eligible WHERE to_tsvector('spanish', content) @@ websearch_to_tsquery('spanish', :query)
                ORDER BY ts_rank_cd(to_tsvector('spanish', content), websearch_to_tsquery('spanish', :query)) DESC, id LIMIT 30
            )
            SELECT e.id, e.title, e.content,
                   COALESCE(1.0 / (60 + s.rank), 0) + COALESCE(1.0 / (60 + l.rank), 0) AS score
            FROM eligible e LEFT JOIN semantic s ON s.id = e.id LEFT JOIN lexical l ON l.id = e.id
            WHERE s.id IS NOT NULL OR l.id IS NOT NULL ORDER BY score DESC, e.id LIMIT :limit
        """)
        rows = self.session.execute(
            sql,
            {
                "tenant": self.tenant,
                "query": query,
                "vector": str(vector),
                "space": space,
                "limit": limit,
            },
        )
        return [Evidence(r.id, r.title, r.content, float(r.score)) for r in rows]

    def replace(
        self, title: str, source: str, chunks: list[str], vectors: list[list[float]], space: str
    ) -> str:
        if not chunks or len(chunks) != len(vectors):
            raise Conflict("Ingesta vacía o vectores incompletos")
        # Serialize re-ingestion of the same source, including the first insert.
        self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": self.tenant + ":" + source},
        )
        row = self.session.scalar(
            select(DocumentRow)
            .where(DocumentRow.tenant_id == self.tenant, DocumentRow.source == source)
            .with_for_update()
        )
        if row is None:
            row = DocumentRow(tenant_id=self.tenant, title=title, source=source)
            self.session.add(row)
            self.session.flush()
        row.title, row.updated_at = title, utcnow()
        self.session.execute(
            delete(ChunkRow).where(
                ChunkRow.tenant_id == self.tenant, ChunkRow.document_id == row.id
            )
        )
        self.session.add_all(
            [
                ChunkRow(
                    tenant_id=self.tenant, document_id=row.id, content=c, embedding=v, space=space
                )
                for c, v in zip(chunks, vectors, strict=True)
            ]
        )
        return row.id

    def documents(self) -> list[dict[str, Any]]:
        rows = self.session.scalars(
            select(DocumentRow)
            .where(DocumentRow.tenant_id == self.tenant)
            .order_by(DocumentRow.title)
        )
        return [
            {
                "id": r.id,
                "title": r.title,
                "source": r.source,
                "updated_at": r.updated_at.isoformat(),
            }
            for r in rows
        ]


class SqlWork:
    def __init__(self, session: Session, tenant: str, config: Settings):
        self.session, self.tenant, self.config = session, tenant, config
        self.tickets = Tickets(session, tenant)
        self.knowledge = Knowledge(session, tenant)
        self.operations = ReportOperations(session, tenant, config)
        self.cases = Cases(session, tenant)

    def enqueue(self, ticket_id: str, kind: str) -> None:
        self.session.execute(
            insert(JobRow)
            .values(tenant_id=self.tenant, ticket_id=ticket_id, kind=kind)
            .on_conflict_do_nothing(index_elements=["tenant_id", "ticket_id", "kind"])
        )

    def audit(self, ticket_id: str | None, event: str, actor: str, details: dict[str, Any]) -> None:
        self.session.add(
            AuditRow(
                tenant_id=self.tenant,
                ticket_id=ticket_id,
                event=event,
                actor=actor,
                details=details,
            )
        )

    def metric(self, ticket_id: str, proposal: Proposal, elapsed_ms: float) -> None:
        cost = None
        if self.config.model_input_usd_per_million or self.config.model_output_usd_per_million:
            cost = (
                proposal.input_tokens * self.config.model_input_usd_per_million
                + proposal.output_tokens * self.config.model_output_usd_per_million
            ) / 1_000_000
        row = self.session.scalar(select(MetricRow).where(MetricRow.ticket_id == ticket_id))
        if row is not None:
            row.input_tokens += proposal.input_tokens
            row.output_tokens += proposal.output_tokens
            row.elapsed_ms += elapsed_ms
            if cost is not None:
                row.cost_usd = (row.cost_usd or 0) + cost
            return
        self.session.add(
            MetricRow(
                tenant_id=self.tenant,
                ticket_id=ticket_id,
                provider=proposal.provider,
                model=proposal.model,
                input_tokens=proposal.input_tokens,
                output_tokens=proposal.output_tokens,
                elapsed_ms=elapsed_ms,
                cost_usd=cost,
            )
        )

    def commit(self) -> None:
        self.session.commit()


class Database:
    def __init__(self, config: Settings):
        self.config = config
        self.engine = create_engine(
            config.database_url, pool_pre_ping=True, pool_size=5, max_overflow=5
        )
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def __call__(self, tenant_id: str):
        with self.sessions() as session:
            session.execute(
                text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": tenant_id}
            )
            try:
                yield SqlWork(session, tenant_id, self.config)
            finally:
                session.rollback()
