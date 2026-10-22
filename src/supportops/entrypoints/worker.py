from datetime import timedelta

import httpx
import psycopg
import structlog
from celery import Celery
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from opentelemetry import trace
from sqlalchemy import or_, select, text

from supportops.domain.model import DomainError, Status, utcnow
from supportops.infrastructure.config import settings
from supportops.infrastructure.container import container
from supportops.infrastructure.models import JobRow, TenantRow
from supportops.infrastructure.telemetry import configure
from supportops.infrastructure.workflow import build_workflow

config = settings()
celery = Celery("supportops", broker=config.redis_url)
celery.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_reject_on_worker_lost=True,
    task_soft_time_limit=180,
    task_time_limit=210,
    broker_connection_retry_on_startup=True,
    beat_schedule={"outbox": {"task": "supportops.dispatch", "schedule": 5.0}},
)
logger = structlog.get_logger()
configure(config, "supportops-worker")

# A job gives up after this many failed attempts; a transient scheduling condition
# (the ticket's workflow lock is held by another job, or a resume arrived before the
# analysis created its checkpoint) gets a longer budget so that a slow analysis does
# not exhaust a resume, mark it failed and trigger a recovery nobody needed.
MAX_ATTEMPTS = 5
MAX_TRANSIENT_ATTEMPTS = 20
TRANSIENT = {"WorkflowBusy", "WorkflowNotReady"}


def describe(exc: BaseException) -> str:
    """What gets persisted and logged about a failure: never provider payloads or credentials."""
    if isinstance(exc, RuntimeError) and str(exc) in TRANSIENT:
        return str(exc)
    if isinstance(exc, DomainError):
        return f"{type(exc).__name__}: {exc}"[:200]
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTPStatusError: {exc.response.status_code}"
    return type(exc).__name__


def due_jobs(app):
    with app.db.sessions() as session:
        tenants = list(session.scalars(select(TenantRow.id)))
    due = []
    for tenant_id in tenants:
        with app.db(tenant_id) as work:
            jobs = work.session.scalars(
                select(JobRow)
                .where(
                    JobRow.tenant_id == tenant_id,
                    or_(
                        (JobRow.status == "pending") & (JobRow.available_at <= utcnow()),
                        (JobRow.status == "running") & (JobRow.lease_until < utcnow()),
                    ),
                )
                .limit(100)
            )
            due.extend((tenant_id, job.id) for job in jobs)
    return due


@celery.task(name="supportops.dispatch")
def dispatch():
    for tenant_id, job_id in due_jobs(container()):
        process.delay(tenant_id, job_id)


def run_job(app, tenant_id: str, job_id: str):
    with app.db(tenant_id) as work:
        job = work.session.scalar(
            select(JobRow)
            .where(JobRow.id == job_id, JobRow.tenant_id == tenant_id)
            .with_for_update()
        )
        if job is None or job.status in {"done", "failed"}:
            return
        if job.status == "running" and job.lease_until and job.lease_until > utcnow():
            return
        if job.status == "pending" and job.available_at > utcnow():
            return
        job.attempts += 1
        attempt, ticket_id, kind = job.attempts, job.ticket_id, job.kind
        job.status, job.lease_until = "running", utcnow() + timedelta(seconds=240)
        work.commit()
    try:
        # A session advisory lock serializes ALL workflow runs for a ticket, across jobs.
        with app.db.engine.connect() as lock:
            key = tenant_id + ":" + ticket_id
            locked = lock.execute(
                text("SELECT pg_try_advisory_lock(hashtextextended(:key, 0))"), {"key": key}
            ).scalar()
            if not locked:
                raise RuntimeError("WorkflowBusy")
            try:
                dsn = app.config.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
                with psycopg.connect(dsn, autocommit=True, prepare_threshold=0) as connection:
                    graph = build_workflow(app.support, PostgresSaver(connection))
                    cycle = int(kind.split(":")[1]) if ":" in kind else 1
                    with app.db(tenant_id) as work:
                        current_cycle = work.tickets.get(ticket_id).cycle
                    thread = key if cycle == 1 else f"{key}:{cycle}"
                    graph_config = {"configurable": {"thread_id": thread}, "recursion_limit": 12}
                    state = graph.get_state(graph_config)
                    if cycle != current_cycle:
                        pass  # A delayed delivery from an earlier case cycle is obsolete.
                    elif kind.startswith("recover"):
                        app.support.recover_failure(tenant_id, ticket_id, cycle)
                    elif kind.startswith("analyse"):
                        if not state.values:
                            graph.invoke(
                                {"tenant_id": tenant_id, "ticket_id": ticket_id}, graph_config
                            )
                        elif state.next and not state.interrupts:
                            graph.invoke(None, graph_config)
                    else:
                        if not state.values:
                            raise RuntimeError("WorkflowNotReady")
                        with app.db(tenant_id) as work:
                            ticket = work.tickets.get(ticket_id)
                        if state.next and not state.interrupts:
                            # Recover a crash after propose() committed but before interrupt().
                            graph.invoke(None, graph_config)
                            state = graph.get_state(graph_config)
                        if state.interrupts:
                            graph.invoke(
                                Command(resume=ticket.status == Status.APPROVED), graph_config
                            )
            finally:
                lock.execute(
                    text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"), {"key": key}
                )
    except Exception as exc:
        transient = isinstance(exc, RuntimeError) and str(exc) in TRANSIENT
        limit = MAX_TRANSIENT_ATTEMPTS if transient else MAX_ATTEMPTS
        with app.db(tenant_id) as work:
            job = work.session.scalar(select(JobRow).where(JobRow.id == job_id).with_for_update())
            if job and job.attempts == attempt:
                job.status = "failed" if attempt >= limit else "pending"
                job.available_at = utcnow() + timedelta(seconds=min(60, 2**attempt))
                job.error = describe(exc)
                if job.status == "failed":
                    work.audit(
                        ticket_id, "job.failed", "system", {"job_id": job_id, "error": job.error}
                    )
                    if not kind.startswith("recover"):
                        cycle = int(kind.split(":")[1]) if ":" in kind else 1
                        work.enqueue(ticket_id, "recover" if cycle == 1 else f"recover:{cycle}")
                work.commit()
        logger.warning(
            "job_failed",
            job_id=job_id,
            tenant_id=tenant_id,
            ticket_id=ticket_id,
            kind=kind,
            attempt=attempt,
            transient=transient,
            error=describe(exc),
        )
        return
    with app.db(tenant_id) as work:
        job = work.session.scalar(select(JobRow).where(JobRow.id == job_id).with_for_update())
        if job and job.attempts == attempt:
            job.status, job.error = "done", None
            work.commit()


@celery.task(name="supportops.process")
def process(tenant_id: str, job_id: str):
    with trace.get_tracer("supportops-worker").start_as_current_span("supportops.job") as span:
        span.set_attribute("supportops.job_id", job_id)
        run_job(container(), tenant_id, job_id)
