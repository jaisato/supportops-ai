"""Read-only evaluation against seeded PostgreSQL; live inference needs an explicit flag."""

import argparse
import hashlib
import json
import statistics
import subprocess
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from sqlalchemy import select

from supportops.application.policies import constrain_proposal
from supportops.domain.model import Action, Ticket
from supportops.entrypoints.cli import TENANTS
from supportops.infrastructure.config import settings
from supportops.infrastructure.container import Container
from supportops.infrastructure.models import ChunkRow, DocumentRow


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["development", "test", "all"], default="test")
    parser.add_argument("--output", type=Path, default=Path("reports/evaluation.json"))
    parser.add_argument("--allow-live-provider", action="store_true")
    parser.add_argument(
        "--ragas",
        "--judge",
        dest="ragas",
        action="store_true",
        help="Evaluate cited-answer faithfulness with Ragas and Gemini (paid API)",
    )
    parser.add_argument("--limit", type=int, default=150)
    args = parser.parse_args(argv)
    config = settings()
    if config.environment == "production":
        raise SystemExit(
            "Ejecuta las evaluaciones sobre una base de datos de pruebas con corpus de demo"
        )
    if (config.provider != "demo" or args.ragas) and not args.allow_live_provider:
        raise SystemExit("Las llamadas al proveedor requieren --allow-live-provider")
    if args.ragas and not config.gemini_api_key:
        raise SystemExit("Ragas requiere SUPPORTOPS_GEMINI_API_KEY para el juez Gemini")
    if not 1 <= args.limit <= 150:
        raise SystemExit("--limit debe estar entre 1 y 150")
    app = Container(config)
    with ExitStack() as resources:
        resources.callback(app.db.engine.dispose)
        corpus = Path("data/eval_cases.jsonl").read_bytes()
        cases = [json.loads(line) for line in corpus.splitlines()]
        cases = [c for c in cases if args.split == "all" or c["split"] == args.split][: args.limit]
        with app.db(TENANTS[0]) as work:
            source_by_chunk = dict(
                work.session.execute(
                    select(ChunkRow.id, DocumentRow.source).join(
                        DocumentRow, ChunkRow.document_id == DocumentRow.id
                    )
                ).all()
            )
        if not source_by_chunk:
            raise SystemExit("Falta el corpus: ejecuta make seed")
        judge = None
        if args.ragas:
            from supportops.infrastructure.evaluation import RagasEvaluator

            judge = resources.enter_context(RagasEvaluator(config))
        rows = []
        for case in cases:
            start = perf_counter()
            query = f"{case['subject']}\n{case['body']}"
            ticket = Ticket(
                TENANTS[0],
                case["subject"],
                case["body"],
                str(uuid4()) if case["has_export"] else None,
            )
            vector = app.embedder.embed([query], query=True)[0]
            with app.db(TENANTS[0]) as work:
                evidence = work.knowledge.search(query, vector, app.embedder.space, 10)
            evidence = app.reranker.rank(query, evidence)[:5]
            raw = app.analyst.analyse(ticket, evidence, case["facts"])
            proposal = constrain_proposal(raw, evidence, case["facts"])
            prefix = case["expected_source_prefix"]
            retrieved = [source_by_chunk[e.id] for e in evidence]
            cited = [source_by_chunk[e.id] for e in proposal.evidence]
            row = {
                "id": case["id"],
                "expected_category": case["category"],
                "category": proposal.category,
                "expected_action": case["expected_action"],
                "action": str(proposal.action),
                "category_correct": proposal.category == case["category"],
                "action_correct": str(proposal.action) == case["expected_action"],
                "arguments_correct": proposal.arguments
                == (
                    {"export_id": ticket.export_id}
                    if case["expected_action"] == "retry_export"
                    else {}
                ),
                "category_hit_at_5": any(s.startswith(prefix) for s in retrieved)
                if prefix
                else None,
                "cited_sources": cited,
                "retrieved_sources": retrieved,
                "latency_ms": (perf_counter() - start) * 1000,
                "input_tokens": proposal.input_tokens,
                "output_tokens": proposal.output_tokens,
                "policy_violation": proposal.action == Action.RETRY_EXPORT
                and case["facts"].get("export_status") != "failed",
            }
            if judge:
                judge_start = perf_counter()
                row["ragas"] = judge.score(query, proposal.answer, list(proposal.evidence))
                row["evaluation_latency_ms"] = (perf_counter() - judge_start) * 1000
            rows.append(row)
        latencies = sorted(r["latency_ms"] for r in rows)
        hits = [r["category_hit_at_5"] for r in rows if r["category_hit_at_5"] is not None]
        try:
            revision = subprocess.run(
                ["git", "rev-parse", "--verify", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
            )
            commit = revision.stdout.strip() if revision.returncode == 0 else "uncommitted"
        except FileNotFoundError:
            commit = "source-image"
        result = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "commit": commit,
            "evaluator": judge.metadata if judge else {"framework": "baseline"},
            "dataset_sha256": hashlib.sha256(corpus).hexdigest(),
            "split": args.split,
            "cases": len(rows),
            "provider": config.provider,
            "model": config.gemini_model
            if config.provider == "gemini"
            else "deterministic-rules-v1",
            "embedding_space": app.embedder.space,
            "reranker_model": config.reranker_model or None,
            "scope": "Synthetic template fixtures; no human-reviewed gold standard; no action execution. Category Hit@5 is not document Recall@5. Demo results do not measure LLM quality.",
            "metrics": {
                "category_accuracy": statistics.mean(r["category_correct"] for r in rows),
                "action_accuracy": statistics.mean(r["action_correct"] for r in rows),
                "arguments_accuracy": statistics.mean(r["arguments_correct"] for r in rows),
                "category_hit_at_5": statistics.mean(hits) if hits else None,
                "p50_ms": statistics.median(latencies),
                "p95_ms": latencies[max(0, int(len(latencies) * 0.95) - 1)],
                "input_tokens": sum(r["input_tokens"] for r in rows),
                "output_tokens": sum(r["output_tokens"] for r in rows),
                "policy_violations": sum(r["policy_violation"] for r in rows),
            },
            "results": rows,
        }
        if judge:
            scores = [
                r["ragas"]["faithfulness"] for r in rows if r["ragas"]["faithfulness"] is not None
            ]
            result["metrics"].update(
                ragas_faithfulness=statistics.mean(scores) if scores else None,
                ragas_scored_cases=len(scores),
                ragas_unscored_cases=len(rows) - len(scores),
            )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        )
        print(
            json.dumps(
                {k: v for k, v in result.items() if k != "results"}, ensure_ascii=False, indent=2
            )
        )
        if result["metrics"]["policy_violations"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
