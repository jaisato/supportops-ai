import hashlib
import json
from types import SimpleNamespace

import httpx
import pytest

from supportops.domain.model import DomainError
from supportops.infrastructure.operations import HttpDelivery

PAYLOAD = {"event": "report.ready", "export_id": "example", "artifact_sha256": "a" * 64}
DIGEST = hashlib.sha256(json.dumps(PAYLOAD, sort_keys=True).encode()).hexdigest()
RECEIPT = {"receipt": "persisted-receipt", "payload_sha256": DIGEST}


def delivery(monkeypatch, post, get):
    client_class = httpx.Client
    requests = []

    def handler(request):
        requests.append(request)
        value = post if request.method == "POST" else get
        if isinstance(value, bytes):
            return httpx.Response(200, content=value)
        return httpx.Response(200, json=value)

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: client_class(transport=httpx.MockTransport(handler), **kwargs),
    )
    config = SimpleNamespace(webhook_url="https://receiver.test", webhook_secret="s" * 24)
    return HttpDelivery(config), requests


def test_delivery_verifies_content_and_keeps_stable_key(monkeypatch):
    adapter, requests = delivery(monkeypatch, RECEIPT, RECEIPT)
    assert adapter.deliver("tenant", "operation-key", PAYLOAD) == "persisted-receipt"
    key = hashlib.sha256(b"operation-key").hexdigest()
    assert json.loads(requests[0].content) == {
        "tenant_id": "tenant",
        "key": key,
        "payload": PAYLOAD,
    }
    assert requests[1].url.path == f"/deliveries/tenant/{key}"
    assert all(request.headers["X-Webhook-Token"] == "s" * 24 for request in requests)


@pytest.mark.parametrize(
    "receipt",
    [
        {**RECEIPT, "payload_sha256": "b" * 64},
        {"receipt": "persisted-receipt"},
        {**RECEIPT, "receipt": ""},
        {**RECEIPT, "receipt": None},
        {**RECEIPT, "receipt": 1},
        [],
        None,
        b"<html>proxy error</html>",
    ],
)
def test_delivery_rejects_identical_but_invalid_receipts(monkeypatch, receipt):
    adapter, _ = delivery(monkeypatch, receipt, receipt)
    with pytest.raises(DomainError):
        adapter.deliver("tenant", "operation-key", PAYLOAD)


@pytest.mark.parametrize("stored", [{**RECEIPT, "receipt": "different"}, b"not json"])
def test_delivery_rejects_invalid_verification_response(monkeypatch, stored):
    adapter, _ = delivery(monkeypatch, RECEIPT, stored)
    with pytest.raises(DomainError):
        adapter.deliver("tenant", "operation-key", PAYLOAD)
