from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import select, text

from supportops.domain.model import DomainError, Status, utcnow
from supportops.entrypoints.worker import due_jobs, run_job
from supportops.infrastructure.models import ExportRow, JobRow, OperationRow
from supportops.infrastructure.workflow import build_workflow

pytestmark = pytest.mark.integration


def job_for(resources, tenant, ticket, kind):
    with resources.db(tenant) as work:
        return work.session.scalar(
            select(JobRow.id).where(JobRow.ticket_id == ticket, JobRow.kind == kind)
        )


def test_persistent_workflow_survives_restart_and_double_delivery(resources, identities, export_id):
    actor = identities[0]
    ticket = resources.support.create(actor, "Exportación E-104", "Falló la exportación", export_id)
    job = job_for(resources, actor.tenant_id, ticket.id, "analyse")
    assert (actor.tenant_id, job) in due_jobs(resources)
    run_job(resources, actor.tenant_id, job)
    with resources.db(actor.tenant_id) as work:
        ticket = work.tickets.get(ticket.id)
        assert ticket.status == Status.REVIEW
    assert ticket.proposal
    resources.support.decide(actor, ticket.id, ticket.proposal.digest, True)
    resume = job_for(resources, actor.tenant_id, ticket.id, "resume")
    # A new container/service object and a new PostgresSaver emulate process replacement.
    from supportops.infrastructure.container import Container

    restarted = Container(resources.config)
    try:
        run_job(restarted, actor.tenant_id, resume)
        run_job(restarted, actor.tenant_id, resume)
    finally:
        restarted.db.engine.dispose()
    with resources.db(actor.tenant_id) as work:
        assert work.tickets.get(ticket.id).status == Status.RESOLVED
        assert work.session.get(ExportRow, export_id).executions == 1
        assert (
            len(
                list(
                    work.session.scalars(
                        select(OperationRow).where(OperationRow.ticket_id == ticket.id)
                    )
                )
            )
            == 1
        )


def test_concurrent_approvals_have_one_job_and_one_effect(resources, identities, export_id):
    actor = identities[0]
    ticket = resources.support.create(actor, "Exportación E-104", "Error", export_id)
    digest = resources.support.investigate(actor.tenant_id, ticket.id)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: resources.support.decide(actor, ticket.id, digest, True), range(4)))
        list(
            pool.map(
                lambda _: resources.support.execute(actor.tenant_id, ticket.id, digest), range(4)
            )
        )
    with resources.db(actor.tenant_id) as work:
        assert work.session.get(ExportRow, export_id).executions == 1
        jobs = list(
            work.session.scalars(
                select(JobRow).where(JobRow.ticket_id == ticket.id, JobRow.kind == "resume")
            )
        )
        assert len(jobs) == 1


def test_resume_input_cannot_bypass_approval(resources, identities):
    actor = identities[0]
    ticket = resources.support.create(actor, "Plan y cuota", "Consulta", None)
    graph = build_workflow(resources.support, InMemorySaver())
    config = {"configurable": {"thread_id": ticket.id}}
    graph.invoke({"tenant_id": actor.tenant_id, "ticket_id": ticket.id}, config)
    with pytest.raises(DomainError, match="autorizada"):
        graph.invoke(Command(resume=True), config)


def test_rejection_ends_workflow_without_mutation(resources, identities, export_id):
    actor = identities[0]
    ticket = resources.support.create(actor, "E-104 exportación", "Error", export_id)
    run_job(resources, actor.tenant_id, job_for(resources, actor.tenant_id, ticket.id, "analyse"))
    with resources.db(actor.tenant_id) as work:
        ticket = work.tickets.get(ticket.id)
    resources.support.decide(actor, ticket.id, ticket.proposal.digest, False)
    run_job(resources, actor.tenant_id, job_for(resources, actor.tenant_id, ticket.id, "resume"))
    with resources.db(actor.tenant_id) as work:
        assert work.tickets.get(ticket.id).status == Status.REJECTED
        assert work.session.get(ExportRow, export_id).executions == 0


def test_outbox_recovers_expired_lease_and_provider_failure(resources, identities, monkeypatch):
    actor = identities[0]
    ticket = resources.support.create(actor, "Plan", "Cuota", None)
    job = job_for(resources, actor.tenant_id, ticket.id, "analyse")
    with resources.db(actor.tenant_id) as work:
        row = work.session.get(JobRow, job)
        row.status = "running"
        row.lease_until = utcnow() - timedelta(seconds=1)
        work.commit()
    assert (actor.tenant_id, job) in due_jobs(resources)

    def failure(*args):
        raise TimeoutError("secret-provider-body")

    original = resources.analyst.analyse
    monkeypatch.setattr(resources.analyst, "analyse", failure)
    run_job(resources, actor.tenant_id, job)
    with resources.db(actor.tenant_id) as work:
        row = work.session.get(JobRow, job)
        assert row.status == "pending" and row.error == "TimeoutError"
        row.available_at = utcnow() - timedelta(seconds=1)
        work.commit()
    monkeypatch.setattr(resources.analyst, "analyse", original)
    run_job(resources, actor.tenant_id, job)
    with resources.db(actor.tenant_id) as work:
        assert work.tickets.get(ticket.id).status == Status.REVIEW


def test_resume_recovers_commit_before_interrupt_checkpoint(resources, identities):
    import psycopg
    from langgraph.checkpoint.postgres import PostgresSaver

    actor = identities[0]
    ticket = resources.support.create(actor, "Plan Pro", "Cuota mensual", None)
    dsn = resources.config.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    config = {"configurable": {"thread_id": f"{actor.tenant_id}:{ticket.id}"}}
    with psycopg.connect(dsn, autocommit=True, prepare_threshold=0) as connection:
        graph = build_workflow(resources.support, PostgresSaver(connection))
        graph.invoke(
            {"tenant_id": actor.tenant_id, "ticket_id": ticket.id},
            config,
            interrupt_after=["investigate"],
        )
        state = graph.get_state(config)
        assert state.next == ("review",) and not state.interrupts
    with resources.db(actor.tenant_id) as work:
        proposal = work.tickets.get(ticket.id).proposal
    resources.support.decide(actor, ticket.id, proposal.digest, True)
    run_job(resources, actor.tenant_id, job_for(resources, actor.tenant_id, ticket.id, "resume"))
    with resources.db(actor.tenant_id) as work:
        assert work.tickets.get(ticket.id).status == Status.RESOLVED


def test_model_cannot_authorize_permission_mutation(resources, identities, export_id, monkeypatch):
    from dataclasses import replace

    from supportops.domain.model import Action

    original = resources.analyst.analyse

    def unsafe(ticket, evidence, facts):
        return replace(
            original(ticket, evidence, facts),
            action=Action.RETRY_EXPORT,
            arguments={"export_id": export_id},
        )

    monkeypatch.setattr(resources.analyst, "analyse", unsafe)
    actor = identities[0]
    ticket = resources.support.create(actor, "Permisos para exportar", "Necesito acceso", export_id)
    resources.support.investigate(actor.tenant_id, ticket.id)
    with resources.db(actor.tenant_id) as work:
        assert work.tickets.get(ticket.id).proposal.action == Action.ESCALATE


def test_busy_workflow_lock_does_not_consume_the_failure_budget(resources, identities):
    """Another job holding the ticket's workflow lock is not a failure of this job.

    It used to count against the five attempts: a slow analysis could exhaust a resume,
    mark it failed and enqueue a recovery that discarded a valid approval.
    """
    actor = identities[0]
    ticket = resources.support.create(actor, "Plan", "Cuota", None)
    job = job_for(resources, actor.tenant_id, ticket.id, "analyse")
    key = actor.tenant_id + ":" + ticket.id
    lock = text("SELECT pg_try_advisory_lock(hashtextextended(:key, 0))")
    unlock = text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))")
    with resources.db.engine.connect() as holder:
        assert holder.execute(lock, {"key": key}).scalar()
        try:
            for attempt in range(1, 7):
                run_job(resources, actor.tenant_id, job)
                with resources.db(actor.tenant_id) as work:
                    row = work.session.get(JobRow, job)
                    assert (row.status, row.error, row.attempts) == (
                        "pending",
                        "WorkflowBusy",
                        attempt,
                    )
                    row.available_at = utcnow() - timedelta(seconds=1)
                    work.commit()
        finally:
            holder.execute(unlock, {"key": key})
    with resources.db(actor.tenant_id) as work:
        assert job_for(resources, actor.tenant_id, ticket.id, "recover") is None
    run_job(resources, actor.tenant_id, job)
    with resources.db(actor.tenant_id) as work:
        assert work.tickets.get(ticket.id).status == Status.REVIEW
        assert work.session.get(JobRow, job).status == "done"
