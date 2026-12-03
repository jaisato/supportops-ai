import json
import runpy
from pathlib import Path

import pytest

from supportops.infrastructure.config import Settings


@pytest.mark.parametrize("flag", ["--ragas", "--judge"])
def test_ragas_cli_requires_explicit_live_calls_and_a_key(monkeypatch, flag):
    main = runpy.run_path("scripts/evaluate.py")["main"]
    monkeypatch.setitem(
        main.__globals__, "settings", lambda: Settings(_env_file=None, gemini_api_key="")
    )
    with pytest.raises(SystemExit, match="--allow-live-provider"):
        main([flag])
    with pytest.raises(SystemExit, match="SUPPORTOPS_GEMINI_API_KEY"):
        main([flag, "--allow-live-provider"])


def test_ragas_cli_rejects_production_before_creating_clients(monkeypatch):
    main = runpy.run_path("scripts/evaluate.py")["main"]
    config = Settings(
        _env_file=None, environment="production", public_origin="https://example.test"
    )
    monkeypatch.setitem(main.__globals__, "settings", lambda: config)
    with pytest.raises(SystemExit, match="base de datos de pruebas"):
        main(["--ragas", "--allow-live-provider"])


@pytest.mark.parametrize(
    "change", ["unknown_advisory", "other_package", "other_version", "fix_available"]
)
def test_eval_audit_exceptions_cannot_hide_new_or_fixable_findings(change):
    review = runpy.run_path("scripts/audit-evals.py")["review_findings"]
    exceptions = json.loads(Path("config/evals-audit-exceptions.json").read_text())["exceptions"]
    vuln = {"id": "PYSEC-2026-2447", "aliases": [], "fix_versions": []}
    dependency = {"name": "diskcache", "version": "5.6.3", "vulns": [vuln, vuln.copy()]}
    report = {"dependencies": [dependency]}
    accepted, unexpected = review(report, exceptions)
    assert len(accepted) == 1 and not unexpected
    if change == "unknown_advisory":
        vuln["id"] = "NEW-ADVISORY"
    elif change == "other_package":
        dependency["name"] = "other-package"
    elif change == "other_version":
        dependency["version"] = "5.6.4"
    else:
        vuln["fix_versions"] = ["5.6.4"]
    assert review(report, exceptions)[1]
