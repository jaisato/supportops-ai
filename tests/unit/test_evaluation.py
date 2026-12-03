import builtins
import json
import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from supportops.domain.model import DomainError, Evidence
from supportops.infrastructure.config import Settings
from supportops.infrastructure.evaluation import RagasEvaluator


@pytest.mark.parametrize("verdicts, expected", [([1, 1], 1.0), ([1, 0], 0.5), ([0, 0], 0.0)])
def test_real_ragas_scores_claims_and_reuses_the_async_loop(
    ragas_client_factory, verdicts, expected
):
    statements = ["El plan es Pro.", "La cuota es ilimitada."]
    payloads = [
        {"statements": statements},
        {
            "statements": [
                {"statement": statement, "reason": "Fixture", "verdict": verdict}
                for statement, verdict in zip(statements, verdicts, strict=True)
            ]
        },
    ]
    client = ragas_client_factory(payloads * 2)
    with RagasEvaluator(Settings(_env_file=None), client) as evaluator:
        for _ in range(2):
            result = evaluator.score(
                "¿Qué plan tengo?",
                " ".join(statements),
                [Evidence("doc", "Plan", "Plan Pro con cuota 1000")],
            )
            assert result == {"faithfulness": expected, "status": "scored"}
        assert type(evaluator.metric).__module__ == "ragas.metrics.collections.faithfulness.metric"
        assert evaluator.metric.llm.cache is None
        assert evaluator.metadata["framework"] == "ragas"
        assert evaluator.metadata["version"] == "0.4.4"
        assert len(set(client.test_loop_ids)) == 1
        calls = client.aio.models.generate_content.call_args_list
        assert len(calls) == 4
        assert calls[0].kwargs["model"] == evaluator.metadata["judge_model"]
        assert calls[0].kwargs["config"].response_mime_type == "application/json"


def test_ragas_missing_evidence_and_no_claims_are_not_success_scores(ragas_client_factory):
    client = ragas_client_factory([{"statements": []}])
    with RagasEvaluator(Settings(_env_file=None), client) as evaluator:
        assert evaluator.score("Pregunta", "Hola", []) == {
            "faithfulness": None,
            "status": "no_evidence",
        }
        client.aio.models.generate_content.assert_not_called()
        empty = evaluator.score("Pregunta", "Hola", [Evidence("doc", "Plan", "Texto")])
        assert empty == {"faithfulness": None, "status": "undefined_score"}
        assert "null" in json.dumps(empty, allow_nan=False)


def test_ragas_treats_urls_and_file_paths_as_text_without_cache_or_network(
    monkeypatch, ragas_client_factory, tmp_path
):
    client = ragas_client_factory(
        [
            {"statements": ["Existe una cuota."]},
            {
                "statements": [
                    {"statement": "Existe una cuota.", "reason": "Sin soporte", "verdict": 0}
                ]
            },
        ]
    )
    with RagasEvaluator(Settings(_env_file=None), client) as evaluator:
        import ragas.cache
        from ragas._analytics import do_not_track

        def forbidden(*args, **kwargs):
            raise AssertionError("Text evaluation must not fetch resources or open a disk cache")

        monkeypatch.setattr(socket.socket, "connect", forbidden)
        monkeypatch.setattr(ragas.cache.DiskCacheBackend, "__init__", forbidden)
        text = f"https://example.invalid/private file://{tmp_path}/private.txt"
        result = evaluator.score("Pregunta", "Existe una cuota.", [Evidence("doc", "Fuente", text)])
        assert result["faithfulness"] == 0
        assert do_not_track() is True
        second_call = client.aio.models.generate_content.call_args_list[1]
        serialized = str(second_call.kwargs["contents"])
        assert "https://example.invalid/private" in serialized
        assert "private.txt" in serialized


@pytest.mark.parametrize("value", [-0.1, 1.1, float("inf")])
def test_invalid_metric_scores_fail_instead_of_entering_reports(ragas_client_factory, value):
    with RagasEvaluator(Settings(_env_file=None), ragas_client_factory([])) as evaluator:
        evaluator.metric.ascore = AsyncMock(return_value=SimpleNamespace(value=value))
        with pytest.raises(DomainError, match="fuera de rango"):
            evaluator.score("Pregunta", "Respuesta", [Evidence("doc", "Fuente", "Texto")])


def test_ragas_errors_propagate_and_client_resources_close(ragas_client_factory):
    client = ragas_client_factory([])
    with pytest.raises(TimeoutError), RagasEvaluator(Settings(_env_file=None), client) as evaluator:
        evaluator.metric.ascore = AsyncMock(side_effect=TimeoutError)
        evaluator.score("Pregunta", "Respuesta", [Evidence("doc", "Fuente", "Texto")])
    with pytest.raises(RuntimeError, match="closed"):
        evaluator.runner.get_loop()


def test_missing_ragas_extra_has_an_installation_hint(monkeypatch):
    original = builtins.__import__

    def missing(name, *args, **kwargs):
        if name == "ragas.llms":
            raise ImportError("optional dependency not installed")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", missing)
    with pytest.raises(RuntimeError, match="--extra evals"):
        RagasEvaluator(Settings(_env_file=None))


def test_ragas_requires_a_key_without_an_injected_client():
    with pytest.raises(DomainError, match="SUPPORTOPS_GEMINI_API_KEY"):
        RagasEvaluator(Settings(_env_file=None, gemini_api_key=""))


def test_resolution_metrics_use_real_ragas_with_mocked_provider(ragas_client_factory):
    from ragas.messages import AIMessage, HumanMessage

    client = ragas_client_factory(
        [
            {"statements": ["Se ha generado un informe."]},
            {
                "statements": [
                    {"statement": "Se ha generado un informe.", "reason": "Fixture", "verdict": 1}
                ]
            },
            {"user_goal": "Obtener CSV", "end_state": "CSV disponible"},
            {"reason": "El resultado coincide", "verdict": "1"},
            {"reason": "Contexto relevante", "verdict": 1},
            {
                "classifications": [
                    {"statement": "CSV disponible", "reason": "Soportado", "attributed": 1}
                ]
            },
        ]
    )
    with RagasEvaluator(Settings(_env_file=None), client) as evaluator:
        result = evaluator.score_resolution(
            "Necesito el CSV",
            "Se ha generado un informe.",
            [Evidence("d", "Informe", "CSV disponible")],
            [HumanMessage(content="Necesito CSV"), AIMessage(content="CSV disponible")],
            "CSV disponible",
            "CSV disponible",
        )
    assert result == {
        "faithfulness": 1,
        "status": "scored",
        "agent_goal_accuracy": 1,
        "context_precision": pytest.approx(1),
        "context_recall": 1,
    }
