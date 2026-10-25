"""Operational adapters: persisted CSV artifacts and verified HTTP delivery."""

import csv
import hashlib
import io
import json
from datetime import timedelta

import httpx
from sqlalchemy import select

from supportops.domain.model import Action, Conflict, DomainError, NotFound, utcnow
from supportops.infrastructure.cases import Cases
from supportops.infrastructure.models import ExportRow, OperationRow, TenantRow


class HttpDelivery:
    def __init__(self, config):
        self.config = config

    def deliver(self, tenant, key, payload):
        if len(self.config.webhook_secret) < 24:
            raise DomainError("Configura el secreto de la integración antes de entregar")
        key = hashlib.sha256(key.encode()).hexdigest()
        with httpx.Client(
            base_url=self.config.webhook_url, timeout=10, follow_redirects=False, trust_env=False
        ) as client:
            headers = {"X-Webhook-Token": self.config.webhook_secret}
            response = client.post(
                "/deliveries",
                json={"tenant_id": tenant, "key": key, "payload": payload},
                headers=headers,
            )
            response.raise_for_status()
            expected_digest = hashlib.sha256(
                json.dumps(payload, sort_keys=True).encode()
            ).hexdigest()
            try:
                received = response.json()
            except ValueError as exc:
                raise DomainError("La integración devolvió un recibo no válido") from exc
            if (
                not isinstance(received, dict)
                or not isinstance(received.get("receipt"), str)
                or not received["receipt"].strip()
                or received.get("payload_sha256") != expected_digest
            ):
                raise DomainError("El recibo no corresponde al contenido enviado")
            verified = client.get(f"/deliveries/{tenant}/{key}", headers=headers)
            verified.raise_for_status()
            try:
                stored = verified.json()
            except ValueError as exc:
                raise DomainError("La integración devolvió una verificación no válida") from exc
            if stored != received:
                raise DomainError("La entrega no coincide con el recibo del receptor")
            return received["receipt"]


class ReportOperations:
    def __init__(self, session, tenant, config):
        self.session, self.tenant = session, tenant
        self.delivery = HttpDelivery(config)

    def row(self, export_id, *, lock=False):
        query = select(ExportRow).where(
            ExportRow.id == export_id, ExportRow.tenant_id == self.tenant
        )
        if lock:
            query = query.with_for_update()
        row = self.session.scalar(query)
        if row is None:
            raise NotFound("Exportación no encontrada")
        return row

    @staticmethod
    def serialize(row):
        return dict(
            id=row.id,
            owner_id=row.owner_id,
            title=row.title,
            status=row.status,
            executions=row.executions,
            error_code=row.error_code,
            rows=len(row.records),
            downloadable=bool(row.artifact),
            artifact_sha256=row.artifact_sha256,
            delivery_status=row.delivery_status,
            delivery_attempts=row.delivery_attempts,
            delivery_receipt=row.delivery_receipt,
        )

    def export(self, export_id, *, lock=False):
        return self.serialize(self.row(export_id, lock=lock))

    def exports(self, owner_id=None):
        query = select(ExportRow).where(ExportRow.tenant_id == self.tenant)
        if owner_id is not None:
            query = query.where(ExportRow.owner_id == owner_id)
        return [self.serialize(row) for row in self.session.scalars(query.order_by(ExportRow.id))]

    def create_export(self, owner_id, title):
        row = ExportRow(tenant_id=self.tenant, owner_id=owner_id, title=title)
        self.session.add(row)
        self.session.flush()
        return row.id

    def artifact(self, export_id):
        row = self.row(export_id)
        if not row.artifact or not row.artifact_sha256:
            raise Conflict("El informe todavía no tiene un archivo generado")
        if hashlib.sha256(row.artifact.encode()).hexdigest() != row.artifact_sha256:
            raise Conflict("La integridad del archivo no es válida")
        return row.artifact, row.artifact_sha256

    def facts(self, export_id):
        tenant = self.session.scalar(select(TenantRow).where(TenantRow.id == self.tenant))
        if tenant is None:
            raise NotFound("Organización no encontrada")
        facts = {"plan": tenant.plan, "export_status": "unknown"}
        if export_id:
            row = self.row(export_id)
            facts.update(
                export_id=row.id,
                export_status=row.status,
                export_error=row.error_code or "none",
                export_rows=str(len(row.records)),
                export_executions=str(row.executions),
                delivery_status=row.delivery_status,
                delivery_attempts=str(row.delivery_attempts),
            )
        return facts

    def execute(self, ticket, idempotency_key):
        old = self.session.scalar(
            select(OperationRow).where(
                OperationRow.idempotency_key == idempotency_key,
                OperationRow.tenant_id == self.tenant,
            )
        )
        if old:
            return old.result
        proposal = ticket.proposal
        assert proposal is not None
        result = {"status": "completed", "action": str(proposal.action)}
        cases = Cases(self.session, self.tenant)
        if proposal.action == Action.RETRY_EXPORT:
            row = self.row(ticket.export_id, lock=True)
            if row.status not in {"failed", "completed"}:
                raise Conflict("La exportación no admite un reintento")
            if not row.artifact:
                if not row.records or len(row.records) > 10000:
                    raise DomainError("El informe debe contener entre 1 y 10000 registros")
                stream = io.StringIO(newline="")
                writer = csv.DictWriter(
                    stream, fieldnames=["fecha", "concepto", "importe"], extrasaction="ignore"
                )
                writer.writeheader()
                # Spreadsheet formula injection is neutralized before creating the artifact.
                for record in row.records:
                    writer.writerow(
                        {
                            k: "'" + str(v)
                            if str(v).startswith(("=", "+", "-", "@", "\t", "\r"))
                            else str(v)
                            for k, v in record.items()
                        }
                    )
                row.artifact = stream.getvalue()
                row.artifact_sha256 = hashlib.sha256(row.artifact.encode()).hexdigest()
                row.executions += 1
            row.status, row.error_code = "completed", None
            result.update(
                export_id=row.id, artifact_sha256=row.artifact_sha256, rows=str(len(row.records))
            )
        elif proposal.action == Action.RETRY_WEBHOOK:
            if not cases.policy().webhook_enabled:
                raise DomainError("La integración está desactivada")
            row = self.row(ticket.export_id, lock=True)
            self.artifact(row.id)
            if row.status != "completed":
                raise Conflict("Genera el informe antes de entregarlo")
            if row.delivery_status != "delivered":
                payload = {
                    "event": "report.ready",
                    "export_id": row.id,
                    "artifact_sha256": row.artifact_sha256,
                }
                row.delivery_receipt = self.delivery.deliver(
                    self.tenant, f"{self.tenant}:{row.id}:{row.artifact_sha256}", payload
                )
                row.delivery_status = "delivered"
                row.delivery_attempts += 1
            result.update(export_id=row.id, receipt=row.delivery_receipt)
        elif proposal.action == Action.ESCALATE:
            staff = [m for m in cases.members() if m["role"] == "supervisor"]
            if not staff:
                raise DomainError("Configura un supervisor para recibir escalados")
            ticket.team, ticket.assigned_to, ticket.priority = "engineering", staff[0]["id"], "high"
            ticket.due_at = utcnow() + timedelta(hours=4)
            result.update(
                assignee=ticket.assigned_to, team=ticket.team, due_at=ticket.due_at.isoformat()
            )
        message = proposal.answer
        if result.get("artifact_sha256"):
            message += f"\nInforme generado: {result['rows']} filas. Disponible en Mis informes."
        if result.get("receipt"):
            message += "\nEntrega confirmada por la integración."
        result["message_id"] = cases.message(
            ticket.id, ticket.approved_by, message, "public", idempotency_key + ":reply"
        )
        self.session.add(
            OperationRow(
                tenant_id=self.tenant,
                idempotency_key=idempotency_key,
                ticket_id=ticket.id,
                action=str(proposal.action),
                result=result,
            )
        )
        self.session.flush()
        return result

    def verify(self, ticket, result):
        if result.get("status") != "completed":
            return False
        if not any(
            m["id"] == result.get("message_id")
            for m in Cases(self.session, self.tenant).messages(ticket.id, public_only=True)
        ):
            return False
        if ticket.proposal.action == Action.RETRY_EXPORT:
            _, checksum = self.artifact(ticket.export_id)
            return checksum == result.get("artifact_sha256")
        if ticket.proposal.action == Action.RETRY_WEBHOOK:
            row = self.row(ticket.export_id)
            return (
                row.delivery_status == "delivered"
                and bool(row.delivery_receipt)
                and row.delivery_receipt == result.get("receipt")
            )
        if ticket.proposal.action == Action.ESCALATE:
            return (
                ticket.assigned_to == result.get("assignee")
                and ticket.team == "engineering"
                and ticket.due_at is not None
            )
        return True
