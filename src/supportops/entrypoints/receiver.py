"""Private, durable sample integration. It deliberately has no public host port."""

import hashlib
import hmac
import json
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from supportops.infrastructure.config import settings
from supportops.infrastructure.models import WebhookReceiptRow
from supportops.infrastructure.persistence import Database


class Payload(BaseModel):
    event: Literal["report.ready"]
    export_id: UUID
    artifact_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Delivery(BaseModel):
    tenant_id: UUID
    key: str = Field(pattern=r"^[a-f0-9]{64}$")
    payload: Payload


def create_receiver(database=None):
    db = database or Database(settings())
    application = FastAPI(title="SupportOps sample integration", docs_url=None, openapi_url=None)

    def authorize(token):
        # Bytes on both sides: compare_digest raises TypeError on a non-ASCII str,
        # which turned a bad token into a 500 instead of a 403.
        if len(db.config.webhook_secret) < 24 or not hmac.compare_digest(
            token.encode(), db.config.webhook_secret.encode()
        ):
            raise HTTPException(403, "Integración no autorizada")

    @application.get("/health")
    def health():
        return {"status": "ok"}

    @application.post("/deliveries")
    def deliver(data: Delivery, x_webhook_token: str = Header(default="")):
        authorize(x_webhook_token)
        payload = data.payload.model_dump(mode="json")
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        key = f"{data.tenant_id}:{data.key}"
        with db(str(data.tenant_id)) as work:
            work.session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key}
            )
            row = work.session.scalar(select(WebhookReceiptRow).where(WebhookReceiptRow.key == key))
            if row is None:
                row = WebhookReceiptRow(
                    key=key,
                    tenant_id=str(data.tenant_id),
                    payload_sha256=digest,
                    receipt=hashlib.sha256(key.encode() + digest.encode()).hexdigest(),
                    payload=payload,
                )
                work.session.add(row)
                work.commit()
            if row.payload_sha256 != digest:
                raise HTTPException(409, "La clave ya tiene otro contenido")
            return {"receipt": row.receipt, "payload_sha256": row.payload_sha256}

    @application.get("/deliveries/{tenant_id}/{key}")
    def receipt(tenant_id: UUID, key: str, x_webhook_token: str = Header(default="")):
        authorize(x_webhook_token)
        with db(str(tenant_id)) as work:
            row = work.session.scalar(
                select(WebhookReceiptRow).where(WebhookReceiptRow.key == f"{tenant_id}:{key}")
            )
            if row is None:
                raise HTTPException(404, "Recibo no encontrado")
            return {"receipt": row.receipt, "payload_sha256": row.payload_sha256}

    return application
