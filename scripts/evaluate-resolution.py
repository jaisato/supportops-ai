"""Evaluate an existing case without creating cases or executing business actions."""

import argparse
import json
from contextlib import ExitStack
from pathlib import Path
from uuid import UUID

from supportops.domain.model import Action
from supportops.infrastructure.config import settings
from supportops.infrastructure.persistence import Database
from supportops.infrastructure.resolution_evaluation import evaluate_case


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--organization", required=True, type=UUID)
    parser.add_argument("--case", required=True, type=UUID)
    expectations = parser.add_mutually_exclusive_group(required=True)
    expectations.add_argument("--expected-action", choices=list(Action))
    expectations.add_argument(
        "--expectations", type=Path, help="JSON con una lista ordenada de {name, args}"
    )
    parser.add_argument("--expected-export", type=UUID)
    parser.add_argument("--reference", default="")
    parser.add_argument("--reference-answer", default="")
    parser.add_argument("--ragas-judge", action="store_true")
    parser.add_argument("--allow-live-provider", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("reports/resolution-evaluation.json"))
    args = parser.parse_args(argv)
    config = settings()
    if config.environment == "production":
        raise SystemExit("Evalúa casos locales con datos de prueba")
    if args.ragas_judge and (not args.allow_live_provider or not args.reference.strip()):
        raise SystemExit("El juez requiere --allow-live-provider y --reference")
    if not args.expectations and (
        args.expected_action in {Action.RETRY_EXPORT, Action.RETRY_WEBHOOK}
    ) != bool(args.expected_export):
        raise SystemExit("Indica --expected-export solo para retry_export o retry_webhook")
    expected_calls = None
    if args.expectations:
        if args.expectations.stat().st_size > 50000:
            raise SystemExit("El fichero de expectativas supera 50 KB")
        expected_calls = json.loads(args.expectations.read_text())
        if not isinstance(expected_calls, list) or not 1 <= len(expected_calls) <= 20:
            raise SystemExit("Se requieren entre 1 y 20 operaciones esperadas")
        for call in expected_calls:
            action = Action(call["name"])
            arguments = call["args"]
            if action in {Action.RETRY_EXPORT, Action.RETRY_WEBHOOK}:
                UUID(arguments["export_id"])
                if set(arguments) != {"export_id"}:
                    raise SystemExit("Argumentos de exportación inválidos")
            elif arguments:
                raise SystemExit("Esta acción no admite argumentos")
    with ExitStack() as stack:
        db = Database(config)
        stack.callback(db.engine.dispose)
        judge = None
        if args.ragas_judge:
            from supportops.infrastructure.evaluation import RagasEvaluator

            judge = stack.enter_context(RagasEvaluator(config))
        report = evaluate_case(
            db,
            str(args.organization),
            str(args.case),
            args.expected_action,
            str(args.expected_export) if args.expected_export else None,
            judge,
            args.reference,
            args.reference_answer,
            expected_calls,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["business_goal_verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
