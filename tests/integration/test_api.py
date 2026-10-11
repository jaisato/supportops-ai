from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from supportops.domain.model import utcnow
from supportops.infrastructure.auth import Auth, csrf_token, token_hash
from supportops.infrastructure.models import AuditRow, SessionRow

pytestmark = pytest.mark.integration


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
