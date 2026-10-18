import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from supportops.domain.model import Action, DomainError, Evidence, Ticket
from supportops.infrastructure.ai import (
    DemoAnalyst,
    GeminiAnalyst,
    HashEmbedder,
    PassthroughReranker,
)
from supportops.infrastructure.config import Settings


def test_hash_embedding_is_deterministic_normalized_and_handles_empty():
    model = HashEmbedder()
    a, b, empty = model.embed(["Exportación E-104", "exportacion e-104", ""])
    assert a == b
    assert len(a) == 384 and sum(x * x for x in a) == pytest.approx(1)
    assert empty == [0] * 384
    assert PassthroughReranker().rank("x", []) == []


@pytest.mark.parametrize(
    "subject,export_id,facts,category,action",
    [
        ("Exportación E-104", "id", {"export_status": "failed"}, "export", Action.RETRY_EXPORT),
        ("Exportación E-104", None, {}, "export", Action.ASK_CUSTOMER),
        ("Permisos de acceso", None, {}, "permissions", Action.ESCALATE),
        ("Límite del plan", None, {"plan": "Pro"}, "plan", Action.REPLY),
        (
            "Cuota del plan Pro para exportar documentos",
            None,
            {"plan": "Pro"},
            "plan",
            Action.REPLY,
        ),
        ("Permisos para exportar", None, {}, "permissions", Action.ESCALATE),
        ("Tema desconocido", None, {}, "other", Action.ESCALATE),
    ],
)
def test_demo_is_an_explicit_baseline(subject, export_id, facts, category, action):
    evidence = [Evidence("id", category, "Contenido")]
    result = DemoAnalyst().analyse(Ticket("tenant", subject, "Detalle", export_id), evidence, facts)
    assert result.category == category and result.action == action and result.provider == "demo"


def test_demo_abstains_without_evidence():
    result = DemoAnalyst().analyse(Ticket("tenant", "Plan", "Cuota"), [], {})
    assert result.action == Action.ESCALATE


def mock_gemini(answer, usage=True):
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text=json.dumps(answer),
        usage_metadata=SimpleNamespace(prompt_token_count=20, candidates_token_count=10)
        if usage
        else None,
    )
    return GeminiAnalyst(Settings(_env_file=None), client), client


def test_gemini_enforces_schema_and_exact_source_ids():
    analyst, client = mock_gemini(
        {
            "category": "export",
            "answer": "Reintentar tras revisión",
            "action": "retry_export",
            "citation_ids": ["doc", "doc"],
        }
    )
    result = analyst.analyse(
        Ticket("tenant", "E-104", "Detalle", "export"),
        [Evidence("doc", "export", "Regla")],
        {"export_status": "failed"},
    )
    assert result.arguments == {"export_id": "export"} and len(result.evidence) == 1
    assert result.input_tokens == 20 and result.output_tokens == 10
    request = client.models.generate_content.call_args.kwargs
    assert "DATOS NO CONFIABLES" in request["config"].system_instruction
    assert "tenant" not in json.loads(request["contents"])


@pytest.mark.parametrize(
    "answer",
    [
        {"category": "other", "answer": "x", "action": "shell", "citation_ids": []},
        {"category": "other", "answer": "x", "action": "reply", "citation_ids": ["invented"]},
        {"category": "export", "answer": "x", "action": "retry_export", "citation_ids": []},
    ],
)
def test_gemini_rejects_unknown_tool_unknown_citation_or_export(answer):
    analyst, _ = mock_gemini(answer)
    with pytest.raises((DomainError, ValidationError)):
        analyst.analyse(Ticket("tenant", "Asunto", "Texto"), [], {})


def test_gemini_handles_missing_usage():
    analyst, _ = mock_gemini(
        {
            "category": "other",
            "answer": "Necesita revisión",
            "action": "create_escalation",
            "citation_ids": [],
        },
        False,
    )
    assert analyst.analyse(Ticket("tenant", "Asunto", "Texto"), [], {}).input_tokens == 0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"provider": "gemini"},
        {"environment": "production"},
        {"session_hours": 0},
        {"model_input_usd_per_million": -1},
    ],
)
def test_configuration_fails_closed(kwargs):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kwargs)


def test_gemini_usage_includes_billed_reasoning_tokens():
    analyst, client = mock_gemini(
        {
            "category": "other",
            "answer": "Escalar",
            "action": "create_escalation",
            "citation_ids": [],
        }
    )
    client.models.generate_content.return_value.usage_metadata.thoughts_token_count = 6
    assert analyst.analyse(Ticket("tenant", "Tema", "Detalle"), [], {}).output_tokens == 16
