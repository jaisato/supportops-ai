import hmac
import io
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Literal
from uuid import UUID

import structlog
from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from opentelemetry import trace
from pydantic import BaseModel, Field
from pypdf import PdfReader
from redis.exceptions import RedisError
from sqlalchemy import func, select, text

from supportops.domain.cases import ResolutionPolicy, sla_evaluation
from supportops.domain.model import Action, DomainError, Forbidden, Principal, Role, utcnow
from supportops.infrastructure.auth import Auth, csrf_token
from supportops.infrastructure.container import Container, container
from supportops.infrastructure.models import AuditRow, JobRow, MetricRow, TicketRow
from supportops.infrastructure.telemetry import configure

COOKIE = "supportops_session"


class LoginInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class CreateTicketInput(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=10000)
    export_id: UUID | None = None


class DecisionInput(BaseModel):
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: Literal["approve", "reject"]


class DocumentInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    source: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=100000)


class SearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=1000)


class MessageInput(BaseModel):
    body: str = Field(min_length=1, max_length=12000)
    visibility: Literal["public", "internal"] = "public"
    idempotency_key: UUID


class AssignmentInput(BaseModel):
    assignee: UUID
    team: Literal["support", "operations", "engineering"] = "support"
    priority: Literal["low", "normal", "high"] = "normal"


class RevisionInput(BaseModel):
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    answer: str = Field(min_length=1, max_length=12000)
    action: Action


class ExportInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class PolicyInput(BaseModel):
    max_export_rows: int = Field(ge=1, le=10000)
    operator_retries: int = Field(ge=0, le=3)
    webhook_enabled: bool


class RoleInput(BaseModel):
    role: Role


def serialize_ticket(ticket):
    data = asdict(ticket)
    data["proposal_digest"] = ticket.proposal.digest if ticket.proposal else None
    return data


def create_app(dependencies: Container | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        resources = application.state.container or container()
        application.state.container = resources
        configure(resources.config, "supportops-api")
        yield

    app = FastAPI(
        title="SupportOps AI",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.container = dependencies

    def deps() -> Container:
        return app.state.container or container()

    def actor(request: Request, resources: Container = Depends(deps)) -> Principal:
        token = request.cookies.get(COOKIE, "")
        principal = Auth(resources.db).authenticate(token)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if not hmac.compare_digest(request.headers.get("x-csrf-token", ""), csrf_token(token)):
                raise Forbidden("Token CSRF inválido")
        return principal

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(RedisError)
    async def redis_error(request: Request, exc: RedisError):
        return JSONResponse({"detail": "Servicio temporalmente no disponible"}, status_code=503)

    @app.middleware("http")
    async def security(request: Request, call_next):
        resources = deps()
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if origin and origin.rstrip("/") != resources.config.public_origin.rstrip("/"):
                return JSONResponse({"detail": "Origen no permitido"}, status_code=403)
        length = request.headers.get("content-length", "0")
        if not length.isdigit() or int(length) > 2_000_000:
            return JSONResponse({"detail": "Cuerpo demasiado grande"}, status_code=413)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 2_000_000:
                    return JSONResponse({"detail": "Cuerpo demasiado grande"}, status_code=413)
            request._body = bytes(body)
        with trace.get_tracer("supportops-api").start_as_current_span(
            "http.request", record_exception=False
        ) as span:
            span.set_attribute("http.request.method", request.method)
            try:
                response = await call_next(request)
            except Exception as exc:
                # SQL/provider exceptions may contain payloads or bound parameters.
                # Log the class, never the message, traceback or request body.
                error = type(exc).__name__
                structlog.get_logger().error("http_request_failed", error=error)
                span.set_attribute("error.type", error)
                response = JSONResponse({"detail": "Error interno del servidor"}, status_code=500)
            span.set_attribute("http.response.status_code", response.status_code)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/api/health/ready")
    def ready(resources: Container = Depends(deps)):
        try:
            with resources.db.engine.connect() as conn:
                conn.execute(text("SELECT 1 FROM alembic_version"))
            Auth(resources.db).redis.ping()
        except Exception:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {
            "status": "ok",
            "provider": resources.config.provider,
            "embedding": resources.config.embedding_backend,
        }

    @app.post("/api/auth/login")
    def login(data: LoginInput, response: Response, resources: Container = Depends(deps)):
        token, principal = Auth(resources.db).login(data.email, data.password)
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            secure=resources.config.environment == "production",
            samesite="strict",
            max_age=resources.config.session_hours * 3600,
        )
        return {**asdict(principal), "csrf_token": csrf_token(token)}

    @app.get("/api/auth/me")
    def me(
        request: Request,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        return {
            **asdict(principal),
            "csrf_token": csrf_token(request.cookies[COOKIE]),
            "provider": resources.config.provider,
            "embedding": resources.config.embedding_backend,
        }

    @app.post("/api/auth/logout", status_code=204)
    def logout(
        request: Request,
        response: Response,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        Auth(resources.db).logout(request.cookies[COOKIE])
        response.delete_cookie(COOKIE)

    @app.get("/api/tickets")
    def tickets(principal: Principal = Depends(actor), resources: Container = Depends(deps)):
        with resources.db(principal.tenant_id) as work:
            results = []
            for t in work.tickets.list(
                requester_id=principal.id if principal.role == Role.CUSTOMER else None
            ):
                if principal.role == Role.CUSTOMER and t.requester_id != principal.id:
                    continue
                data = serialize_ticket(t)
                if principal.role == Role.CUSTOMER:
                    for key in ("proposal", "proposal_digest", "investigation", "approved_by"):
                        data.pop(key, None)
                results.append(data)
            return results

    @app.post("/api/tickets", status_code=201)
    def create_ticket(
        data: CreateTicketInput,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        created = resources.support.create(
            principal, data.subject, data.body, str(data.export_id) if data.export_id else None
        )
        return resources.cases.detail(principal, created.id)

    @app.get("/api/tickets/sla")
    def tickets_sla(
        status: Literal["breached", "at_risk", "ok", "completed"] | None = None,
        limit: int = 100,
        offset: int = 0,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        principal.require_staff()
        now = utcnow()
        order_rank = {"breached": 0, "at_risk": 1, "ok": 2, "completed": 3}
        with resources.db(principal.tenant_id) as work:
            evaluated = [sla_evaluation(t, now=now) for t in work.tickets.list(limit=None)]
        summary = {"breached": 0, "at_risk": 0, "ok": 0, "completed": 0}
        for item in evaluated:
            key = str(item["sla_status"])
            if key in summary:
                summary[key] += 1
        items = [item for item in evaluated if status is None or item["sla_status"] == status]
        items.sort(
            key=lambda x: (
                order_rank.get(str(x["sla_status"]), 99),
                int(x["remaining_seconds"]),  # type: ignore[arg-type]
            )
        )
        start = max(0, offset)
        bounded_limit = max(1, min(limit, 500))
        return {"summary": summary, "items": items[start : start + bounded_limit]}

    @app.get("/api/tickets/{ticket_id}")
    def ticket(
        ticket_id: UUID, principal: Principal = Depends(actor), resources: Container = Depends(deps)
    ):
        with resources.db(principal.tenant_id) as work:
            result = resources.cases.detail(principal, str(ticket_id))
            if principal.role == Role.CUSTOMER:
                return result
            jobs = work.session.scalars(
                select(JobRow).where(
                    JobRow.tenant_id == principal.tenant_id, JobRow.ticket_id == str(ticket_id)
                )
            )
            result["jobs"] = [
                {
                    "id": j.id,
                    "kind": j.kind,
                    "status": j.status,
                    "attempts": j.attempts,
                    "error": j.error,
                }
                for j in jobs
            ]
            return result

    @app.post("/api/tickets/{ticket_id}/messages", status_code=201)
    def message(
        ticket_id: UUID,
        data: MessageInput,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        return {
            "id": resources.cases.message(
                principal, str(ticket_id), data.body, data.visibility, str(data.idempotency_key)
            )
        }

    @app.post("/api/tickets/{ticket_id}/assignment")
    def assignment(
        ticket_id: UUID,
        data: AssignmentInput,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        resources.cases.assign(
            principal, str(ticket_id), str(data.assignee), data.team, data.priority
        )
        return resources.cases.detail(principal, str(ticket_id))

    @app.patch("/api/tickets/{ticket_id}/proposal")
    def revise(
        ticket_id: UUID,
        data: RevisionInput,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        resources.cases.revise(principal, str(ticket_id), data.digest, data.answer, data.action)
        return resources.cases.detail(principal, str(ticket_id))

    @app.post("/api/tickets/{ticket_id}/reopen")
    def reopen(
        ticket_id: UUID, principal: Principal = Depends(actor), resources: Container = Depends(deps)
    ):
        resources.cases.reopen(principal, str(ticket_id))
        return resources.cases.detail(principal, str(ticket_id))

    @app.put("/api/tickets/{ticket_id}/export/{export_id}")
    def link_export(
        ticket_id: UUID,
        export_id: UUID,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        resources.cases.link_export(principal, str(ticket_id), str(export_id))
        return resources.cases.detail(principal, str(ticket_id))

    @app.post("/api/tickets/{ticket_id}/confirm")
    def confirm(
        ticket_id: UUID, principal: Principal = Depends(actor), resources: Container = Depends(deps)
    ):
        resources.cases.confirm(principal, str(ticket_id))
        return resources.cases.detail(principal, str(ticket_id))

    @app.post("/api/tickets/{ticket_id}/decision")
    def decide(
        ticket_id: UUID,
        data: DecisionInput,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        return serialize_ticket(
            resources.support.decide(
                principal, str(ticket_id), data.digest, data.decision == "approve"
            )
        )

    @app.post("/api/tickets/{ticket_id}/retry", status_code=202)
    def retry(
        ticket_id: UUID, principal: Principal = Depends(actor), resources: Container = Depends(deps)
    ):
        principal.require_supervisor()
        with resources.db(principal.tenant_id) as work:
            work.tickets.get(str(ticket_id), lock=True)
            jobs = work.session.scalars(
                select(JobRow)
                .where(
                    JobRow.tenant_id == principal.tenant_id,
                    JobRow.ticket_id == str(ticket_id),
                    JobRow.status == "failed",
                )
                .with_for_update()
            )
            count = 0
            for job in jobs:
                job.status, job.attempts, job.error, job.available_at = "pending", 0, None, utcnow()
                count += 1
            work.audit(str(ticket_id), "job.retried", principal.id, {"count": count})
            work.commit()
        return {"retried": count}

    @app.get("/api/knowledge")
    def documents(principal: Principal = Depends(actor), resources: Container = Depends(deps)):
        principal.require_staff()
        with resources.db(principal.tenant_id) as work:
            return work.knowledge.documents()

    @app.post("/api/knowledge", status_code=201)
    def ingest(
        data: DocumentInput,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        return {"id": resources.support.ingest(principal, data.title, data.source, data.content)}

    @app.post("/api/knowledge/pdf", status_code=201)
    async def ingest_pdf(
        request: Request,
        title: str,
        source: str,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        principal.require_supervisor()
        raw = await request.body()
        if len(raw) > 2_000_000:
            raise DomainError("El PDF supera el límite de 2 MB")
        try:
            reader = PdfReader(io.BytesIO(raw))
            if len(reader.pages) > 50:
                raise DomainError("El PDF supera el límite de 50 páginas")
            content = "\n".join(page.extract_text() or "" for page in reader.pages)
        except DomainError:
            raise
        except Exception as exc:
            raise DomainError("PDF ilegible") from exc
        return {"id": resources.support.ingest(principal, title, source, content)}

    @app.post("/api/knowledge/search")
    def search(
        data: SearchInput,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        principal.require_staff()
        return resources.support.search(principal, data.query)

    @app.get("/api/exports")
    def exports(principal: Principal = Depends(actor), resources: Container = Depends(deps)):
        return resources.cases.exports(principal)

    @app.post("/api/exports", status_code=201)
    def request_export(
        data: ExportInput,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        return {"id": resources.cases.create_export(principal, data.title)}

    @app.get("/api/exports/{export_id}/download")
    def download(
        export_id: UUID, principal: Principal = Depends(actor), resources: Container = Depends(deps)
    ):
        artifact, checksum = resources.cases.download(principal, str(export_id))
        return Response(
            artifact,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="informe-{export_id}.csv"',
                "X-Artifact-SHA256": checksum,
            },
        )

    @app.get("/api/team")
    def team(principal: Principal = Depends(actor), resources: Container = Depends(deps)):
        principal.require_staff()
        with resources.db(principal.tenant_id) as work:
            return work.cases.members()

    @app.get("/api/settings")
    def organization_settings(
        principal: Principal = Depends(actor), resources: Container = Depends(deps)
    ):
        principal.require_admin()
        with resources.db(principal.tenant_id) as work:
            return {
                "policy": asdict(work.cases.policy()),
                "integration": "Receptor privado de informes",
            }

    @app.put("/api/settings")
    def update_settings(
        data: PolicyInput,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        resources.cases.configure(principal, ResolutionPolicy(**data.model_dump()))
        return {"saved": True}

    @app.put("/api/team/{user_id}/role")
    def change_role(
        user_id: UUID,
        data: RoleInput,
        principal: Principal = Depends(actor),
        resources: Container = Depends(deps),
    ):
        resources.cases.role(principal, str(user_id), data.role)
        return {"saved": True}

    @app.get("/api/audit")
    def audit(principal: Principal = Depends(actor), resources: Container = Depends(deps)):
        principal.require_staff()
        with resources.db(principal.tenant_id) as work:
            return [
                {
                    "id": r.id,
                    "ticket_id": r.ticket_id,
                    "event": r.event,
                    "actor": r.actor,
                    "details": r.details,
                    "created_at": r.created_at,
                }
                for r in work.session.scalars(
                    select(AuditRow)
                    .where(AuditRow.tenant_id == principal.tenant_id)
                    .order_by(AuditRow.created_at.desc())
                    .limit(100)
                )
            ]

    @app.get("/api/metrics")
    def metrics(principal: Principal = Depends(actor), resources: Container = Depends(deps)):
        principal.require_staff()
        with resources.db(principal.tenant_id) as work:
            rows = list(
                work.session.scalars(
                    select(MetricRow).where(MetricRow.tenant_id == principal.tenant_id)
                )
            )
            counts = dict(
                work.session.execute(
                    select(TicketRow.status, func.count())
                    .where(TicketRow.tenant_id == principal.tenant_id)
                    .group_by(TicketRow.status)
                ).all()
            )
            latencies = sorted(r.elapsed_ms for r in rows)
            return {
                "tickets": counts,
                "runs": len(rows),
                "input_tokens": sum(r.input_tokens for r in rows),
                "output_tokens": sum(r.output_tokens for r in rows),
                "cost_usd": sum(r.cost_usd for r in rows if r.cost_usd is not None)
                if any(r.cost_usd is not None for r in rows)
                else None,
                "p50_ms": latencies[len(latencies) // 2] if latencies else None,
                "p95_ms": latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]
                if latencies
                else None,
                "provider": resources.config.provider,
                "embedding": resources.config.embedding_backend,
            }

    return app


app = create_app()
