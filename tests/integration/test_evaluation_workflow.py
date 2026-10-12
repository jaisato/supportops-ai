import json
import runpy

from sqlalchemy import func, select

from supportops.infrastructure import evaluation
from supportops.infrastructure.models import TicketRow


def test_report_runs_real_ragas_over_postgres_without_creating_tickets(
    resources, identities, ragas_client_factory, monkeypatch, tmp_path
):
    client = ragas_client_factory(
        [
            {"statements": ["A", "B"]},
            {
                "statements": [
                    {"statement": "A", "reason": "Fixture", "verdict": 1},
                    {"statement": "B", "reason": "Fixture", "verdict": 0},
                ]
            },
        ]
        * 2
    )
    evaluator = evaluation.RagasEvaluator(resources.config, client)
    monkeypatch.setattr(evaluation, "RagasEvaluator", lambda config: evaluator)
    main = runpy.run_path("scripts/evaluate.py")["main"]
    config = resources.config.model_copy(update={"gemini_api_key": "contract-test"})
    monkeypatch.setitem(main.__globals__, "settings", lambda: config)
    monkeypatch.setitem(main.__globals__, "Container", lambda config: resources)
    monkeypatch.setitem(main.__globals__, "TENANTS", [identities[0].tenant_id])
    with resources.db(identities[0].tenant_id) as work:
        before = work.session.scalar(select(func.count()).select_from(TicketRow))
    output = tmp_path / "ragas.json"
    main(["--ragas", "--allow-live-provider", "--limit", "2", "--output", str(output)])
    report = json.loads(output.read_text())
    assert report["evaluator"]["framework"] == "ragas"
    assert report["evaluator"]["context_scope"] == "cited_evidence"
    assert report["metrics"]["ragas_faithfulness"] == 0.5
    assert report["metrics"]["ragas_scored_cases"] == 2
    assert report["metrics"]["ragas_unscored_cases"] == 0
    assert all(row["ragas"]["faithfulness"] == 0.5 for row in report["results"])
    assert len(report["dataset_sha256"]) == 64
    with resources.db(identities[0].tenant_id) as work:
        assert work.session.scalar(select(func.count()).select_from(TicketRow)) == before
