"""Keep all advisory findings; permit only reviewed, version-specific eval exceptions."""

import json
import subprocess
import sys
from pathlib import Path


def review_findings(report: dict, exceptions: list[dict]) -> tuple[list[dict], list[dict]]:
    accepted, unexpected = [], []
    seen = set()
    for dependency in report["dependencies"]:
        for vulnerability in dependency.get("vulns", []):
            key = (dependency["name"], dependency["version"], vulnerability["id"])
            if key in seen:
                continue
            seen.add(key)
            finding = {"package": key[0], "version": key[1], "id": key[2]}
            aliases = {vulnerability["id"], *vulnerability.get("aliases", [])}
            allowed = any(
                item["package"] == key[0]
                and item["version"] == key[1]
                and aliases.intersection(item["ids"])
                for item in exceptions
            ) and not vulnerability.get("fix_versions")
            (accepted if allowed else unexpected).append(finding)
    return accepted, unexpected


def main():
    output = Path("reports/evals-audit.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.unlink(missing_ok=True)
    result = subprocess.run(
        [sys.executable, "-m", "pip_audit", "--format=json", "--output", str(output)],
        check=False,
    )
    if result.returncode not in (0, 1):
        raise SystemExit(result.returncode)
    policy = json.loads(Path("config/evals-audit-exceptions.json").read_text())
    accepted, unexpected = review_findings(json.loads(output.read_text()), policy["exceptions"])
    print(json.dumps({"reviewed_exceptions": accepted, "unexpected": unexpected}, indent=2))
    if unexpected:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
