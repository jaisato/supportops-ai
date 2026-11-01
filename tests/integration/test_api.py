from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from supportops.domain.cases import sla_evaluation
from supportops.domain.model import Principal, Role, Status, Ticket, utcnow
from supportops.infrastructure.auth import Auth, csrf_token, passwords, token_hash
from supportops.infrastructure.models import AuditRow, SessionRow, UserRow

pytestmark = pytest.mark.integration

SLA_STATES = ("breached", "at_risk", "ok", "completed")


def create(client, **changes):
    response = client.post(
        "/api/tickets",
        json={"subject": "Cuota del plan", "body": "¿Cuál es el límite mensual?", **changes},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_health_and_authentication_lifecycle(client, resources, identities):
    assert client.get("/api/health/live").status_code == 200
    assert client.get("/api/health/ready").status_code == 200
    assert client.get("/api/tickets").status_code == 401
    bad = client.post("/api/auth/login", json={"email": identities[0].email, "password": "wrong"})
    assert bad.status_code == 401
    response = client.post(
        "/api/auth/login",
        json={"email": identities[0].email, "password": resources.config.demo_password},
    )
    assert response.status_code == 200 and "HttpOnly" in response.headers["set-cookie"]
    me = client.get("/api/auth/me").json()
    assert me["tenant_id"] == identities[0].tenant_id
    assert client.post("/api/auth/logout").status_code == 403
    client.headers["x-csrf-token"] = me["csrf_token"]
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_expired_session_is_rejected(resources, identities):
    token, _ = Auth(resources.db).login(identities[0].email, resources.config.demo_password)
    with resources.db.sessions() as session:
        row = session.get(SessionRow, token_hash(token))
        row.expires_at = utcnow() - timedelta(seconds=1)
        session.commit()
    with pytest.raises(Exception, match="caducado"):
        Auth(resources.db).authenticate(token)


def test_login_rate_limit(client, identities):
    for _ in range(10):
        assert (
            client.post(
                "/api/auth/login", json={"email": identities[0].email, "password": "wrong"}
            ).status_code
            == 401
        )
    assert (
        client.post(
            "/api/auth/login", json={"email": identities[0].email, "password": "wrong"}
        ).status_code
        == 429
    )


def test_csrf_origin_and_request_validation(authenticated):
    assert (
        authenticated.post(
            "/api/tickets",
            json={"subject": "x", "body": "y"},
            headers={"Origin": "https://attacker.test"},
        ).status_code
        == 403
    )
    assert (
        authenticated.post(
            "/api/tickets", json={"subject": "x", "body": "y"}, headers={"x-csrf-token": "wrong"}
        ).status_code
        == 403
    )
    assert authenticated.post("/api/tickets", json={"subject": "", "body": "y"}).status_code == 422
    assert (
        authenticated.post(
            "/api/tickets", content=b"{}", headers={"content-length": "3000000"}
        ).status_code
        == 413
    )
    assert authenticated.get("/api/tickets/not-a-uuid").status_code == 422


def test_ticket_review_metrics_and_audit(authenticated, resources, identities):
    ticket = create(authenticated)
    assert authenticated.get("/api/tickets").json()[0]["id"] == ticket["id"]
    digest = resources.support.investigate(identities[0].tenant_id, ticket["id"])
    detail = authenticated.get("/api/tickets/" + ticket["id"]).json()
    assert detail["status"] == "awaiting_approval" and detail["proposal"]["evidence"]
    assert (
        authenticated.post(
            f"/api/tickets/{ticket['id']}/decision",
            json={"digest": "0" * 64, "decision": "approve"},
        ).status_code
        == 409
    )
    response = authenticated.post(
        f"/api/tickets/{ticket['id']}/decision", json={"digest": digest, "decision": "approve"}
    )
    assert response.status_code == 200
    resources.support.execute(identities[0].tenant_id, ticket["id"], digest)
    assert authenticated.get("/api/tickets/" + ticket["id"]).json()["status"] == "resolved"
    assert authenticated.get("/api/metrics").json()["runs"] == 1
    events = authenticated.get("/api/audit").json()
    assert any(e["event"] == "action.executed" for e in events)


def test_cross_tenant_reads_writes_and_knowledge_are_blocked(
    authenticated, resources, identities, export_id
):
    ticket = create(authenticated, export_id=export_id)
    other = identities[2]
    token, _ = Auth(resources.db).login(other.email, resources.config.demo_password)
    authenticated.cookies.set("supportops_session", token)
    authenticated.headers["x-csrf-token"] = csrf_token(token)
    assert authenticated.get("/api/tickets/" + ticket["id"]).status_code == 404
    assert (
        authenticated.post(
            "/api/tickets", json={"subject": "E-104", "body": "Reintentar", "export_id": export_id}
        ).status_code
        == 404
    )
    assert authenticated.get("/api/tickets").json() == []
    assert authenticated.get("/api/exports").json() == []
    results = authenticated.post(
        "/api/knowledge/search", json={"query": "E-104 exportación"}
    ).json()
    assert results
    with resources.db(other.tenant_id) as work:
        # Deliberately omit the ORM filter: PostgreSQL RLS still hides the other tenant.
        assert work.session.execute(text("SELECT id FROM tickets")).all() == []
        with pytest.raises(DBAPIError):
            work.session.execute(
                text(
                    "INSERT INTO exports (id,tenant_id,status,executions) VALUES (:id,:tenant,'failed',0)"
                ),
                {"id": "bad", "tenant": identities[0].tenant_id},
            )


def test_operator_can_create_but_cannot_approve_or_ingest(client, resources, identities):
    token, _ = Auth(resources.db).login(identities[1].email, resources.config.demo_password)
    client.cookies.set("supportops_session", token)
    client.headers["x-csrf-token"] = csrf_token(token)
    ticket = create(client)
    digest = resources.support.investigate(identities[0].tenant_id, ticket["id"])
    assert (
        client.post(
            f"/api/tickets/{ticket['id']}/decision", json={"digest": digest, "decision": "approve"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/knowledge", json={"title": "x", "source": "x", "content": "text"}
        ).status_code
        == 403
    )
    assert client.post(f"/api/tickets/{ticket['id']}/retry").status_code == 403


def test_atomic_reingest_preserves_old_evidence(authenticated, resources, identities):
    ticket = create(authenticated)
    resources.support.investigate(identities[0].tenant_id, ticket["id"])
    original = authenticated.get("/api/tickets/" + ticket["id"]).json()["proposal"]
    doc = {
        "title": "plan",
        "source": "manual/plan",
        "content": "Nueva política de cuotas versionada",
    }
    assert authenticated.post("/api/knowledge", json=doc).status_code == 201
    assert len(authenticated.get("/api/knowledge").json()) == 3
    assert authenticated.get("/api/tickets/" + ticket["id"]).json()["proposal"] == original
    assert authenticated.post("/api/knowledge", json={**doc, "content": " "}).status_code == 400
    assert len(authenticated.get("/api/knowledge").json()) == 3
    assert (
        authenticated.post("/api/knowledge/pdf?title=x&source=x", content=b"broken").status_code
        == 400
    )


def test_runtime_cannot_mutate_audit(resources, identities):
    with resources.db(identities[0].tenant_id) as work:
        event = work.session.scalar(select(AuditRow))
        assert event
        with pytest.raises(DBAPIError):
            work.session.execute(text("DELETE FROM audit_events"))


def test_chunked_request_limit_is_enforced_without_content_length(client):
    def chunks():
        for _ in range(21):
            yield b"x" * 100000

    response = client.post(
        "/api/auth/login", content=chunks(), headers={"content-type": "application/json"}
    )
    assert response.status_code == 413


def test_pdf_ingestion_accepts_text_and_rejects_blank_or_excess_pages(authenticated):
    import io

    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 250 Td (Plan Pro: 1000 exportaciones al mes.) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    data = io.BytesIO()
    writer.write(data)
    path = "/api/knowledge/pdf?title=Manual&source=manual/pdf-test"
    response = authenticated.post(
        path, content=data.getvalue(), headers={"Content-Type": "application/pdf"}
    )
    assert response.status_code == 201
    blank = PdfWriter()
    blank.add_blank_page(width=100, height=100)
    data = io.BytesIO()
    blank.write(data)
    assert authenticated.post(path, content=data.getvalue()).status_code == 400
    for _ in range(50):
        blank.add_blank_page(width=100, height=100)
    data = io.BytesIO()
    blank.write(data)
    assert authenticated.post(path, content=data.getvalue()).status_code == 400


def test_supervisor_can_retry_exhausted_job(authenticated, resources, identities, monkeypatch):
    from datetime import timedelta

    from sqlalchemy import select

    from supportops.domain.model import Status, utcnow
    from supportops.entrypoints.worker import run_job
    from supportops.infrastructure.models import JobRow

    actor = identities[0]
    ticket = resources.support.create(actor, "Cuota del plan", "Consulta de límites", None)
    with resources.db(actor.tenant_id) as work:
        job_id = work.session.scalar(select(JobRow.id).where(JobRow.ticket_id == ticket.id))
    original = resources.analyst.analyse

    def unavailable(*args):
        raise TimeoutError("private-provider-payload")

    monkeypatch.setattr(resources.analyst, "analyse", unavailable)
    for _ in range(5):
        with resources.db(actor.tenant_id) as work:
            work.session.get(JobRow, job_id).available_at = utcnow() - timedelta(seconds=1)
            work.commit()
        run_job(resources, actor.tenant_id, job_id)
    with resources.db(actor.tenant_id) as work:
        assert work.session.get(JobRow, job_id).status == "failed"
    assert authenticated.post(f"/api/tickets/{ticket.id}/retry").status_code == 202
    monkeypatch.setattr(resources.analyst, "analyse", original)
    run_job(resources, actor.tenant_id, job_id)
    with resources.db(actor.tenant_id) as work:
        assert work.tickets.get(ticket.id).status == Status.REVIEW


def test_unexpected_error_does_not_leak_payload_in_response_or_logs(
    authenticated, resources, monkeypatch, capsys
):
    def failure(*args):
        raise RuntimeError("PRIVATE_TICKET_TEXT_AND_PASSWORD")

    monkeypatch.setattr(resources.support, "search", failure)
    response = authenticated.post("/api/knowledge/search", json={"query": "documento"})
    captured = capsys.readouterr()
    assert response.status_code == 500
    assert response.json() == {"detail": "Error interno del servidor"}
    assert "PRIVATE_TICKET_TEXT_AND_PASSWORD" not in response.text + captured.out + captured.err
    assert "RuntimeError" in captured.out


def seed_cases(resources, tenant, specs):
    """Persist cases with controlled clocks and statuses; returns them in the given order."""
    tickets = []
    with resources.db(tenant) as work:
        for spec in specs:
            spec = dict(spec)
            hours_ago = spec.pop("hours_ago", 0)
            created_at = spec.pop("created_at", None) or utcnow() - timedelta(hours=hours_ago)
            ticket = Ticket(tenant, "Caso SLA", "Detalle", created_at=created_at, **spec)
            work.tickets.save(ticket)
            tickets.append(ticket)
        work.commit()
    return tickets


def login_as(client, resources, user):
    token, _ = Auth(resources.db).login(user.email, resources.config.demo_password)
    client.cookies.clear()
    client.cookies.set("supportops_session", token)
    client.headers["x-csrf-token"] = csrf_token(token)
    return client


def sla_report(client, **params):
    response = client.get("/api/tickets/sla", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_sla_queue_is_reserved_to_staff(client, resources, identities):
    assert client.get("/api/tickets/sla").status_code == 401
    customer = Principal(
        str(uuid4()), identities[0].tenant_id, f"customer-{uuid4().hex}@example.test", Role.CUSTOMER
    )
    with resources.db.sessions() as session:
        session.add(
            UserRow(
                id=customer.id,
                tenant_id=customer.tenant_id,
                email=customer.email,
                role=str(customer.role),
                password_hash=passwords.hash(resources.config.demo_password),
            )
        )
        session.commit()
    login_as(client, resources, customer)
    assert client.get("/api/tickets/sla").status_code == 403
    assert client.get("/api/tickets").status_code == 200
    login_as(client, resources, identities[1])
    assert client.get("/api/tickets/sla").status_code == 200


def test_sla_queue_counts_orders_filters_pages_and_isolates_tenants(
    authenticated, resources, identities
):
    tenant, outsider = identities[0].tenant_id, identities[2]
    in_ten_minutes = utcnow() + timedelta(minutes=10)
    (
        breached_waiting,
        breached_high,
        risk_by_due_at,
        risk_low,
        ok_high,
        ok_normal,
        done_resolved,
        done_rejected,
        done_confirmed,
    ) = seed_cases(
        resources,
        tenant,
        [
            # waiting_customer keeps the clock running: 6 h elapsed of a 4 h window.
            dict(status=Status.WAITING, priority="high", hours_ago=6),
            dict(priority="high", hours_ago=5),
            # A persisted due_at wins over created_at plus the 24 h window.
            dict(priority="normal", hours_ago=1, due_at=in_ten_minutes),
            # 12 h left of 72 h: inside the final 25 % (18 h).
            dict(priority="low", hours_ago=60),
            # 3 h left of 4 h is ok although fewer seconds remain than for the low case.
            dict(priority="high", hours_ago=1),
            dict(priority="normal", hours_ago=10),
            dict(status=Status.RESOLVED, priority="high", hours_ago=72),
            dict(status=Status.REJECTED, hours_ago=48),
            dict(status=Status.CONFIRMED, hours_ago=1),
        ],
    )
    (foreign,) = seed_cases(resources, outsider.tenant_id, [dict(priority="high", hours_ago=9)])
    queue = [breached_waiting, breached_high, risk_by_due_at, risk_low, ok_high, ok_normal]

    report = sla_report(authenticated)
    assert report["summary"] == {"breached": 2, "at_risk": 2, "ok": 2, "completed": 3}
    assert (report["total"], report["limit"], report["offset"]) == (6, 100, 0)
    assert [i["ticket_id"] for i in report["items"]] == [t.id for t in queue]
    assert [i["sla_status"] for i in report["items"]] == ["breached"] * 2 + ["at_risk"] * 2 + [
        "ok"
    ] * 2
    assert foreign.id not in {i["ticket_id"] for i in report["items"]}
    first, by_due_at = report["items"][0], report["items"][2]
    assert set(first) == {
        "ticket_id",
        "subject",
        "status",
        "priority",
        "team",
        "assigned_to",
        "deadline",
        "remaining_seconds",
        "sla_status",
    }
    assert first["status"] == "waiting_customer" and -7210 <= first["remaining_seconds"] <= -7200
    assert datetime.fromisoformat(by_due_at["deadline"]) == in_ten_minutes
    assert 590 <= by_due_at["remaining_seconds"] <= 600

    at_risk = sla_report(authenticated, status="at_risk")
    assert [i["ticket_id"] for i in at_risk["items"]] == [risk_by_due_at.id, risk_low.id]
    assert at_risk["total"] == 2 and at_risk["summary"] == report["summary"]
    completed = sla_report(authenticated, status="completed")
    assert {i["ticket_id"] for i in completed["items"]} == {
        done_resolved.id,
        done_rejected.id,
        done_confirmed.id,
    }
    assert completed["total"] == 3
    assert all(i["sla_status"] == "completed" for i in completed["items"])

    page = sla_report(authenticated, limit=2, offset=1)
    assert [i["ticket_id"] for i in page["items"]] == [breached_high.id, risk_by_due_at.id]
    assert (page["total"], page["limit"], page["offset"]) == (6, 2, 1)
    clamped = sla_report(authenticated, limit=0, offset=-5)
    assert [i["ticket_id"] for i in clamped["items"]] == [breached_waiting.id]
    assert (clamped["limit"], clamped["offset"]) == (1, 0)
    assert sla_report(authenticated, limit=1000)["limit"] == 500
    assert sla_report(authenticated, offset=6)["items"] == []
    assert authenticated.get("/api/tickets/sla", params={"status": "late"}).status_code == 422

    login_as(authenticated, resources, outsider)
    foreign_report = sla_report(authenticated)
    assert foreign_report["summary"] == {"breached": 1, "at_risk": 0, "ok": 0, "completed": 0}
    assert [i["ticket_id"] for i in foreign_report["items"]] == [foreign.id]
    assert foreign_report["total"] == 1


def test_sla_sql_matches_domain_evaluation_at_every_boundary(resources, identities):
    tenant = identities[0].tenant_id
    now = utcnow()
    hour, second = timedelta(hours=1), timedelta(seconds=1)
    specs = [
        # Inclusive threshold: exactly 25 % of the priority window left is at_risk.
        (dict(priority="high", due_at=now + hour), "at_risk"),
        (dict(priority="high", due_at=now + hour + second), "ok"),
        (dict(priority="normal", created_at=now - 18 * hour), "at_risk"),
        (dict(priority="normal", created_at=now - 18 * hour + second), "ok"),
        (dict(priority="low", created_at=now - 54 * hour), "at_risk"),
        (dict(priority="low", created_at=now - 54 * hour + second), "ok"),
        # Zero remaining seconds, including a deadline missed by half a second, is at_risk.
        (dict(due_at=now), "at_risk"),
        (dict(due_at=now - timedelta(milliseconds=500)), "at_risk"),
        (dict(due_at=now - second), "breached"),
        # The clock keeps running outside the terminal statuses.
        (dict(status=Status.ESCALATED, priority="high", created_at=now - 5 * hour), "breached"),
        (dict(status=Status.FAILED, created_at=now - 25 * hour), "breached"),
        (dict(status=Status.WAITING, priority="low", created_at=now - 73 * hour), "breached"),
        (dict(status=Status.REVIEW, priority="high", created_at=now - 3 * hour), "at_risk"),
        (dict(status=Status.APPROVED, created_at=now - hour), "ok"),
        # Terminal statuses are completed whatever the deadline says.
        (dict(status=Status.RESOLVED, priority="high", created_at=now - 5 * hour), "completed"),
        (dict(status=Status.CONFIRMED, due_at=now - hour), "completed"),
        (dict(status=Status.REJECTED, due_at=now + 10 * hour), "completed"),
    ]
    tickets = seed_cases(resources, tenant, [spec for spec, _ in specs])
    expected = {t.id: state for t, (_, state) in zip(tickets, specs, strict=True)}
    evaluated = {t.id: sla_evaluation(t, now=now) for t in tickets}
    assert {i: e["sla_status"] for i, e in evaluated.items()} == expected
    assert [evaluated[t.id]["remaining_seconds"] for t in tickets[:2]] == [3600, 3601]
    assert [evaluated[t.id]["remaining_seconds"] for t in tickets[6:9]] == [0, 0, -1]

    with resources.db(tenant) as work:
        counts = {s: list(expected.values()).count(s) for s in SLA_STATES}
        assert work.tickets.sla_summary(now) == counts
        classified = {}
        for state in SLA_STATES:
            for ticket in work.tickets.sla_queue(now, status=state, limit=100, offset=0):
                assert ticket.id not in classified
                classified[ticket.id] = state
        assert classified == expected
        queue = [
            sla_evaluation(t, now=now)
            for t in work.tickets.sla_queue(now, status=None, limit=100, offset=0)
        ]
        assert {e["ticket_id"] for e in queue} == {
            i for i, s in expected.items() if s != "completed"
        }
        keys = [(SLA_STATES.index(str(e["sla_status"])), e["remaining_seconds"]) for e in queue]
        assert keys == sorted(keys)
        # The paged queue is the same ordering the domain produces over every ticket.
        everything = [sla_evaluation(t, now=now) for t in work.tickets.list(limit=None)]
        assert sorted(e["ticket_id"] for e in everything) == sorted(expected)
        assert work.tickets.sla_queue(now, status=None, limit=3, offset=2) == [
            work.tickets.get(e["ticket_id"]) for e in queue[2:5]
        ]
