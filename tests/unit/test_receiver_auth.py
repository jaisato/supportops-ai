"""The receiver rejects a bad token with 403, whatever bytes it carries."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from supportops.entrypoints.receiver import create_receiver


def receiver(secret: str) -> TestClient:
    database = SimpleNamespace(config=SimpleNamespace(webhook_secret=secret))
    return TestClient(create_receiver(database=database))


@pytest.mark.parametrize("token", ["", "wrong-token", "clave-ñ".encode(), "x" * 32])
def test_bad_token_is_403_not_500(token):
    client = receiver("0123456789abcdef0123456789abcdef")
    response = client.get(f"/deliveries/{uuid4()}/{'a' * 64}", headers={"X-Webhook-Token": token})
    assert response.status_code == 403


def test_short_secret_fails_closed():
    client = receiver("short")
    response = client.get(f"/deliveries/{uuid4()}/{'a' * 64}", headers={"X-Webhook-Token": "short"})
    assert response.status_code == 403
