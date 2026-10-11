"""Ports are contracts owned by use cases, never by infrastructure."""

from contextlib import AbstractContextManager
from typing import Any, Protocol

from supportops.domain.model import Evidence, Proposal, Ticket


class TicketRepository(Protocol):
    def get(self, ticket_id: str, *, lock: bool = False) -> Ticket: ...
    def list(self, limit: int = 100) -> list[Ticket]: ...
    def save(self, ticket: Ticket) -> None: ...


class KnowledgeRepository(Protocol):
    def search(self, query: str, vector: list[float], space: str, limit: int) -> list[Evidence]: ...
    def replace(
        self, title: str, source: str, chunks: list[str], vectors: list[list[float]], space: str
    ) -> str: ...
    def documents(self) -> list[dict[str, Any]]: ...


class Operations(Protocol):
    def facts(self, export_id: str | None) -> dict[str, str]: ...
    def execute(self, ticket: Ticket, idempotency_key: str) -> dict[str, str]: ...
    def verify(self, ticket: Ticket, result: dict[str, str]) -> bool: ...


class Work(Protocol):
    tickets: TicketRepository
    knowledge: KnowledgeRepository
    operations: Operations

    def enqueue(self, ticket_id: str, kind: str) -> None: ...
    def audit(
        self, ticket_id: str | None, event: str, actor: str, details: dict[str, Any]
    ) -> None: ...
    def metric(self, ticket_id: str, proposal: Proposal, elapsed_ms: float) -> None: ...
    def commit(self) -> None: ...


class UnitOfWorkFactory(Protocol):
    def __call__(self, tenant_id: str) -> AbstractContextManager[Work]: ...


class Analyst(Protocol):
    def analyse(
        self, ticket: Ticket, evidence: list[Evidence], facts: dict[str, str]
    ) -> Proposal: ...


class Embedder(Protocol):
    space: str

    def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]: ...


class Reranker(Protocol):
    def rank(self, query: str, evidence: list[Evidence]) -> list[Evidence]: ...
