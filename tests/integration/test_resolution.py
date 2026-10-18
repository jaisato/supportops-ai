import csv
import hashlib
import io
import secrets
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest
import uvicorn
from sqlalchemy import func, select, text

from supportops.domain.model import (
    Action,
    Conflict,
    DomainError,
    Forbidden,
    Principal,
    Role,
    Status,
)
from supportops.entrypoints.receiver import create_receiver
from supportops.entrypoints.worker import run_job
from supportops.infrastructure.auth import Auth, csrf_token, passwords
from supportops.infrastructure.models import (
    ExportRow,
    JobRow,
    OperationRow,
    UserRow,
    WebhookReceiptRow,
)
from supportops.infrastructure.operations import HttpDelivery

pytestmark = pytest.mark.integration


@pytest.fixture
def actors(resources, identities):
    actors = dict(zip(("supervisor", "operator", "outsider"), identities, strict=True))
    with resources.db(identities[0].tenant_id) as work:
        for name, role in [
            ("customer", Role.CUSTOMER),
            ("other_customer", Role.CUSTOMER),
            ("admin", Role.ADMIN),
        ]:
            user = Principal(
                str(uuid4()), identities[0].tenant_id, f"{name}-{uuid4().hex}@example.test", role
            )
            work.session.add(
                UserRow(
                    id=user.id,
                    tenant_id=user.tenant_id,
                    email=user.email,
                    role=role,
                    password_hash=passwords.hash(resources.config.demo_password),
                )
            )
            actors[name] = user
        work.commit()
    return actors


def login(client, resources, user):
    token, _ = Auth(resources.db).login(user.email, resources.config.demo_password)
    client.cookies.clear()
    client.cookies.set("supportops_session", token)
    client.headers["x-csrf-token"] = csrf_token(token)
    return client


def process(resources, ticket, kind):
    with resources.db(ticket.tenant_id) as work:
        job = work.session.scalar(
            select(JobRow.id).where(JobRow.ticket_id == ticket.id, JobRow.kind == kind)
        )
    assert job
    run_job(resources, ticket.tenant_id, job)


def report_case(resources, actors):
    customer = actors["customer"]
    report = resources.cases.create_export(customer, "Informe mensual")
    ticket = resources.support.create(
        customer, "Exportación E-104", "No puedo descargar el informe", report
    )
    process(resources, ticket, "analyse")
    resources.cases.assign(
        actors["operator"], ticket.id, actors["operator"].id, "support", "normal"
    )
    return ticket, report


def test_customer_agent_csv_confirmation_and_reopen(client, resources, actors):
    customer, operator = actors["customer"], actors["operator"]
    login(client, resources, customer)
    report_response = client.post("/api/exports", json={"title": "Informe de prueba"})
    assert report_response.status_code == 201
    report = report_response.json()["id"]
    response = client.post(
        "/api/tickets",
        json={"subject": "Exportación E-104", "body": "Necesito mi CSV", "export_id": report},
    )
    assert response.status_code == 201
    ticket_id = response.json()["id"]
    with resources.db(customer.tenant_id) as work:
        ticket = work.tickets.get(ticket_id)
    process(resources, ticket, "analyse")
    assert "proposal" not in client.get(f"/api/tickets/{ticket_id}").json()
    assert "proposal" not in client.get("/api/tickets").json()[0]
    assert client.get(f"/api/exports/{report}/download").status_code == 409
    login(client, resources, operator)
    assigned = client.post(f"/api/tickets/{ticket_id}/assignment", json={"assignee": operator.id})
    assert assigned.status_code == 200 and assigned.json()["authorization"]["can_decide"]
    key = str(uuid4())
    note = {"body": "Diagnóstico privado", "visibility": "internal", "idempotency_key": key}
    first = client.post(f"/api/tickets/{ticket_id}/messages", json=note)
    assert first.status_code == 201
    assert client.post(f"/api/tickets/{ticket_id}/messages", json=note).json() == first.json()
    assert (
        client.post(
            f"/api/tickets/{ticket_id}/messages", json={**note, "body": "Otro contenido"}
        ).status_code
        == 409
    )
    digest = assigned.json()["proposal_digest"]
    changed = client.patch(
        f"/api/tickets/{ticket_id}/proposal",
        json={
            "digest": digest,
            "answer": "Voy a regenerar el informe según E-104.",
            "action": "retry_export",
        },
    )
    assert changed.status_code == 200
    assert (
        client.post(
            f"/api/tickets/{ticket_id}/decision", json={"digest": digest, "decision": "approve"}
        ).status_code
        == 409
    )
    digest = changed.json()["proposal_digest"]
    assert (
        client.post(
            f"/api/tickets/{ticket_id}/decision", json={"digest": digest, "decision": "approve"}
        ).status_code
        == 200
    )
    process(resources, ticket, "resume")
    process(resources, ticket, "resume")
    assert (
        client.post(
            f"/api/tickets/{ticket_id}/decision", json={"digest": digest, "decision": "approve"}
        ).status_code
        == 200
    )
    login(client, resources, customer)
    detail = client.get(f"/api/tickets/{ticket_id}").json()
    assert detail["status"] == "resolved"
    assert len(detail["messages"]) == 1
    assert "Diagnóstico privado" not in str(detail)
    download = client.get(f"/api/exports/{report}/download")
    assert download.status_code == 200
    assert hashlib.sha256(download.content).hexdigest() == download.headers["x-artifact-sha256"]
    assert len(list(csv.DictReader(io.StringIO(download.text)))) == 2
    assert "attachment" in download.headers["content-disposition"]
    assert client.post(f"/api/tickets/{ticket_id}/confirm").json()["status"] == "confirmed"
    assert client.post(f"/api/tickets/{ticket_id}/reopen").json()["cycle"] == 2
    process(resources, ticket, "analyse:2")
    with resources.db(customer.tenant_id) as work:
        assert work.tickets.get(ticket_id).status == Status.REVIEW
        assert work.session.get(ExportRow, report).executions == 1
        assert (
            work.session.scalar(
                select(func.count())
                .select_from(OperationRow)
                .where(OperationRow.ticket_id == ticket_id)
            )
            == 1
        )


def test_customer_isolation_internal_data_and_admin_separation(client, resources, actors):
    ticket, report = report_case(resources, actors)
    login(client, resources, actors["other_customer"])
    assert client.get("/api/tickets").json() == []
    assert client.get("/api/exports").json() == []
    assert client.get(f"/api/tickets/{ticket.id}").status_code == 404
    assert client.get(f"/api/exports/{report}/download").status_code == 403
    assert (
        client.post(
            "/api/tickets", json={"subject": "x", "body": "y", "export_id": report}
        ).status_code
        == 403
    )
    for path in ["/api/audit", "/api/metrics", "/api/team", "/api/knowledge", "/api/settings"]:
        assert client.get(path).status_code == 403
    assert client.post("/api/knowledge/search", json={"query": "export"}).status_code == 403
    login(client, resources, actors["customer"])
    assert (
        client.post(
            f"/api/tickets/{ticket.id}/messages",
            json={"body": "x", "visibility": "internal", "idempotency_key": str(uuid4())},
        ).status_code
        == 403
    )
    login(client, resources, actors["admin"])
    detail = client.get(f"/api/tickets/{ticket.id}").json()
    assert not detail["authorization"]["can_decide"]
    assert (
        client.post(
            f"/api/tickets/{ticket.id}/decision",
            json={"digest": detail["proposal_digest"], "decision": "approve"},
        ).status_code
        == 403
    )
    assert client.post("/api/tickets", json={"subject": "x", "body": "y"}).status_code == 403
    assert client.get("/api/settings").status_code == 200
    assert (
        client.put(f"/api/team/{actors['admin'].id}/role", json={"role": "operator"}).status_code
        == 409
    )
    assert (
        client.put(f"/api/team/{actors['outsider'].id}/role", json={"role": "operator"}).status_code
        == 404
    )
    login(client, resources, actors["outsider"])
    assert client.get(f"/api/exports/{report}/download").status_code == 404
    assert client.post(f"/api/tickets/{ticket.id}/reopen").status_code == 404
    with resources.db(actors["outsider"].tenant_id) as work:
        assert work.session.execute(text("SELECT id FROM case_messages")).all() == []


def test_policy_rechecked_at_execution_and_role_changes_revoke_sessions(client, resources, actors):
    ticket, _ = report_case(resources, actors)
    operator = actors["operator"]
    detail = resources.cases.detail(operator, ticket.id)
    resources.support.decide(operator, ticket.id, detail["proposal_digest"], True)
    login(client, resources, actors["admin"])
    assert (
        client.put(
            "/api/settings",
            json={"max_export_rows": 1, "operator_retries": 1, "webhook_enabled": False},
        ).status_code
        == 200
    )
    with pytest.raises(Forbidden, match="contexto"):
        resources.support.execute(operator.tenant_id, ticket.id, detail["proposal_digest"])
    assert (
        client.put(
            "/api/settings",
            json={"max_export_rows": 1000, "operator_retries": 1, "webhook_enabled": True},
        ).status_code
        == 200
    )
    token, _ = Auth(resources.db).login(operator.email, resources.config.demo_password)
    assert client.put(f"/api/team/{operator.id}/role", json={"role": "customer"}).status_code == 200
    with pytest.raises(DomainError):
        Auth(resources.db).authenticate(token)
    with pytest.raises(Forbidden, match="aprobador"):
        resources.support.execute(operator.tenant_id, ticket.id, detail["proposal_digest"])


def test_ask_for_information_link_report_and_resume_new_cycle(client, resources, actors):
    customer, operator = actors["customer"], actors["operator"]
    ticket = resources.support.create(customer, "Exportación E-104", "No funciona", None)
    process(resources, ticket, "analyse")
    resources.cases.assign(operator, ticket.id, operator.id, "support", "high")
    detail = resources.cases.detail(operator, ticket.id)
    assert detail["proposal"]["action"] == "ask_customer"
    resources.support.decide(operator, ticket.id, detail["proposal_digest"], True)
    process(resources, ticket, "resume")
    login(client, resources, customer)
    assert client.get(f"/api/tickets/{ticket.id}").json()["status"] == "waiting_customer"
    report = resources.cases.create_export(customer, "Informe pendiente")
    assert client.put(f"/api/tickets/{ticket.id}/export/{report}").status_code == 200
    assert (
        client.post(
            f"/api/tickets/{ticket.id}/messages",
            json={"body": "He vinculado el informe que falló", "idempotency_key": str(uuid4())},
        ).status_code
        == 201
    )
    assert client.post(f"/api/tickets/{ticket.id}/reopen").status_code == 200
    process(resources, ticket, "analyse:2")
    detail = resources.cases.detail(operator, ticket.id)
    assert detail["proposal"]["action"] == "retry_export"
    assert "mensajes" in detail["investigation"][1]["result"]
    resources.support.decide(operator, ticket.id, detail["proposal_digest"], True)
    process(resources, ticket, "resume:2")
    assert resources.cases.detail(customer, ticket.id)["status"] == "resolved"
    from supportops.infrastructure.resolution_evaluation import evaluate_case

    traces = []

    class CaptureJudge:
        def score_resolution(self, question, answer, evidence, trace, *args):
            traces.append(trace)
            return {}

    evaluation = evaluate_case(
        resources.db,
        customer.tenant_id,
        ticket.id,
        None,
        judge=CaptureJudge(),
        expected_calls=[
            {"name": "ask_customer", "args": {}},
            {"name": "retry_export", "args": {"export_id": report}},
        ],
    )
    assert evaluation["business_goal_verified"] and evaluation["operation_count_matches"]
    trace = traces[0]
    clarification = next(
        i
        for i, message in enumerate(trace)
        if message.content == "He vinculado el informe que falló"
    )
    retry = next(
        i
        for i, message in enumerate(trace)
        if getattr(message, "tool_calls", None) and message.tool_calls[0].name == "retry_export"
    )
    assert clarification < retry


def test_reopening_identical_proposal_executes_once_per_cycle(resources, actors):
    customer, operator = actors["customer"], actors["operator"]
    ticket = resources.support.create(customer, "Plan Pro", "Consulta de cuota", None)
    resources.cases.assign(operator, ticket.id, operator.id, "support", "normal")
    digest = resources.support.investigate(customer.tenant_id, ticket.id)
    resources.support.decide(operator, ticket.id, digest, True)
    first = resources.support.execute(customer.tenant_id, ticket.id, digest)
    with resources.db(customer.tenant_id) as work:
        original = work.tickets.get(ticket.id).proposal
    resources.cases.reopen(customer, ticket.id)
    with resources.db(customer.tenant_id) as work:
        reopened = work.tickets.get(ticket.id, lock=True)
        reopened.propose(original)
        work.tickets.save(reopened)
        work.commit()
    resources.support.decide(operator, ticket.id, digest, True)
    second = resources.support.execute(customer.tenant_id, ticket.id, digest)
    resources.support.execute(customer.tenant_id, ticket.id, digest)
    assert first["message_id"] != second["message_id"]
    detail = resources.cases.detail(customer, ticket.id)
    assert len(detail["messages"]) == 2
    with resources.db(customer.tenant_id) as work:
        assert len(work.cases.results(ticket.id)) == 2


def test_internal_notes_are_not_sent_to_the_answer_model(resources, actors, monkeypatch):
    customer, operator = actors["customer"], actors["operator"]
    ticket = resources.support.create(customer, "Plan", "Consulta de cuota", None)
    resources.cases.assign(operator, ticket.id, operator.id, "support", "normal")
    resources.cases.message(
        operator, ticket.id, "INTERNAL_CONFIDENTIAL_MARKER", "internal", str(uuid4())
    )
    resources.cases.message(customer, ticket.id, "PUBLIC_CUSTOMER_DETAIL", "public", str(uuid4()))
    original = resources.analyst.analyse
    observed = []

    def capture(ticket, evidence, facts):
        observed.append(ticket.body)
        return original(ticket, evidence, facts)

    monkeypatch.setattr(resources.analyst, "analyse", capture)
    resources.support.investigate(customer.tenant_id, ticket.id)
    assert "PUBLIC_CUSTOMER_DETAIL" in observed[0]
    assert "INTERNAL_CONFIDENTIAL_MARKER" not in observed[0]


def test_escalation_assigns_owner_team_and_deadline(resources, actors):
    customer, operator = actors["customer"], actors["operator"]
    ticket = resources.support.create(customer, "Permisos", "Necesito acceso", None)
    resources.cases.assign(operator, ticket.id, operator.id, "support", "low")
    digest = resources.support.investigate(customer.tenant_id, ticket.id)
    resources.support.decide(operator, ticket.id, digest, True)
    result = resources.support.execute(customer.tenant_id, ticket.id, digest)
    assert result["team"] == "engineering" and result["assignee"] == actors["supervisor"].id
    with resources.db(customer.tenant_id) as work:
        current = work.tickets.get(ticket.id)
        assert current.status == Status.ESCALATED and current.due_at is not None
    with pytest.raises(Forbidden):
        resources.cases.message(operator, ticket.id, "No soy responsable", "public", str(uuid4()))


@pytest.fixture
def receiver(resources):
    resources.config.webhook_secret = secrets.token_hex(24)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    resources.config.webhook_url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    server = uvicorn.Server(
        uvicorn.Config(create_receiver(resources.db), log_level="critical", access_log=False)
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.01)
    assert server.started
    yield resources.config.webhook_url
    server.should_exit = True
    thread.join(5)
    sock.close()


def test_http_delivery_recovers_lost_ack_without_duplicate_effect(
    resources, actors, receiver, monkeypatch
):
    ticket, report = report_case(resources, actors)
    operator = actors["operator"]
    digest = resources.cases.detail(operator, ticket.id)["proposal_digest"]
    resources.support.decide(operator, ticket.id, digest, True)
    resources.support.execute(operator.tenant_id, ticket.id, digest)
    resources.support.ingest(
        actors["supervisor"],
        "webhook",
        "manual/webhook",
        "Reintenta el webhook del informe generado y verifica el recibo.",
    )
    delivery = resources.support.create(
        actors["customer"], "Webhook de informe", "Falló la entrega", report
    )
    resources.cases.assign(operator, delivery.id, operator.id, "operations", "normal")
    digest = resources.support.investigate(operator.tenant_id, delivery.id)
    assert resources.cases.detail(operator, delivery.id)["proposal"]["action"] == "retry_webhook"
    resources.support.decide(operator, delivery.id, digest, True)
    original = HttpDelivery.deliver

    def lost_ack(self, *args):
        original(self, *args)
        raise TimeoutError("Simulated connection lost after durable receipt")

    monkeypatch.setattr(HttpDelivery, "deliver", lost_ack)
    with pytest.raises(TimeoutError):
        resources.support.execute(operator.tenant_id, delivery.id, digest)
    monkeypatch.setattr(HttpDelivery, "deliver", original)
    result = resources.support.execute(operator.tenant_id, delivery.id, digest)
    assert len(result["receipt"]) == 64
    with resources.db(operator.tenant_id) as work:
        assert work.session.scalar(select(func.count()).select_from(WebhookReceiptRow)) == 1
        assert work.session.get(ExportRow, report).delivery_attempts == 1
        assert work.operations.verify(work.tickets.get(delivery.id), result)
    assert httpx.get(receiver + "/health").status_code == 200
    assert httpx.get(receiver + f"/deliveries/{operator.tenant_id}/unknown").status_code == 403
    headers = {"X-Webhook-Token": resources.config.webhook_secret}
    assert (
        httpx.get(
            receiver + f"/deliveries/{operator.tenant_id}/unknown", headers=headers
        ).status_code
        == 404
    )
    payload = {
        "tenant_id": operator.tenant_id,
        "key": "a" * 64,
        "payload": {"event": "report.ready", "export_id": report, "artifact_sha256": "b" * 64},
    }
    with ThreadPoolExecutor(max_workers=3) as pool:
        replies = list(
            pool.map(
                lambda _: httpx.post(receiver + "/deliveries", json=payload, headers=headers),
                range(3),
            )
        )
    assert all(r.status_code == 200 and r.json() == replies[0].json() for r in replies)
    payload["payload"]["artifact_sha256"] = "c" * 64
    assert httpx.post(receiver + "/deliveries", json=payload, headers=headers).status_code == 409


def test_invalid_mutations_and_csv_integrity(resources, actors):
    customer, operator, supervisor = actors["customer"], actors["operator"], actors["supervisor"]
    ticket, report = report_case(resources, actors)
    with pytest.raises(DomainError):
        resources.cases.create_export(customer, " ")
    with pytest.raises(Forbidden):
        resources.cases.create_export(operator, "x")
    for assignee, team, priority in [
        (actors["outsider"].id, "support", "normal"),
        (operator.id, "unknown", "normal"),
        (operator.id, "support", "urgent"),
    ]:
        with pytest.raises(DomainError):
            resources.cases.assign(operator, ticket.id, assignee, team, priority)
    with pytest.raises(DomainError):
        resources.cases.message(operator, ticket.id, " ", "public", "empty")
    detail = resources.cases.detail(operator, ticket.id)
    with pytest.raises(DomainError):
        resources.cases.revise(
            operator, ticket.id, detail["proposal_digest"], "x", Action.RETRY_WEBHOOK
        )
    with pytest.raises(Conflict):
        resources.cases.reopen(customer, ticket.id)
    with pytest.raises(Conflict):
        resources.cases.confirm(customer, ticket.id)
    with pytest.raises(Forbidden):
        resources.cases.confirm(operator, ticket.id)
    with pytest.raises(Conflict):
        resources.cases.link_export(customer, ticket.id, report)
    with resources.db(customer.tenant_id) as work:
        row = work.session.get(ExportRow, report)
        row.records = [{"fecha": "2026-10-18", "concepto": "=SUM(1,2)", "importe": "25.00"}]
        work.commit()
    digest = detail["proposal_digest"]
    resources.support.decide(supervisor, ticket.id, digest, True)
    with pytest.raises(Conflict):
        resources.cases.assign(supervisor, ticket.id, supervisor.id, "support", "normal")
    result = resources.support.execute(customer.tenant_id, ticket.id, digest)
    assert "'=SUM" in resources.cases.download(customer, report)[0]
    with resources.db(customer.tenant_id) as work:
        assert not work.operations.verify(work.tickets.get(ticket.id), {"status": "failed"})
        assert not work.operations.verify(work.tickets.get(ticket.id), {"status": "completed"})
        work.session.get(ExportRow, report).artifact = "corrupted"
        work.commit()
    with pytest.raises(Conflict, match="integridad"):
        resources.cases.download(customer, report)
    assert result["artifact_sha256"]


def test_ragas_measures_recorded_operations_and_checks_real_artifact(resources, actors):
    from supportops.infrastructure.resolution_evaluation import evaluate_case

    ticket, report_id = report_case(resources, actors)
    operator = actors["operator"]
    empty = evaluate_case(resources.db, operator.tenant_id, ticket.id, "retry_export", report_id)
    assert not empty["business_goal_verified"]
    digest = resources.cases.detail(operator, ticket.id)["proposal_digest"]
    resources.support.decide(operator, ticket.id, digest, True)
    resources.support.execute(operator.tenant_id, ticket.id, digest)
    report = evaluate_case(resources.db, operator.tenant_id, ticket.id, "retry_export", report_id)
    assert report["ragas_tool_call_accuracy"] == 1 and report["business_goal_verified"]
    assert report["judge"] is None
    wrong = evaluate_case(resources.db, operator.tenant_id, ticket.id, "reply")
    assert wrong["ragas_tool_call_accuracy"] == 0 and not wrong["business_goal_verified"]
    with resources.db(operator.tenant_id) as work:
        work.session.get(ExportRow, report_id).artifact = "tampered"
        work.commit()
    corrupted = evaluate_case(
        resources.db, operator.tenant_id, ticket.id, "retry_export", report_id
    )
    assert corrupted["ragas_tool_call_accuracy"] == 1
    assert not corrupted["business_goal_verified"]


def test_exhausted_job_proposes_a_new_unapproved_escalation(resources, actors, monkeypatch):
    customer, operator = actors["customer"], actors["operator"]
    ticket = resources.support.create(customer, "Informe fallido", "Investiga", None)
    resources.cases.assign(operator, ticket.id, operator.id, "support", "normal")
    with resources.db(customer.tenant_id) as work:
        job = work.session.scalar(select(JobRow).where(JobRow.ticket_id == ticket.id))
        job.attempts = 4
        work.commit()

    def unavailable(*args):
        raise TimeoutError("provider unavailable")

    monkeypatch.setattr(resources.analyst, "analyse", unavailable)
    process(resources, ticket, "analyse")
    process(resources, ticket, "recover")
    process(resources, ticket, "analyse:2")
    detail = resources.cases.detail(operator, ticket.id)
    assert detail["cycle"] == 2 and detail["status"] == "awaiting_approval"
    assert detail["proposal"]["action"] == "create_escalation"
    assert detail["proposal"]["provider"] == "policy"
    assert detail["results"] == []
    resources.support.decide(operator, ticket.id, detail["proposal_digest"], True)
    process(resources, ticket, "resume:2")
    assert resources.cases.detail(operator, ticket.id)["status"] == "escalated"
