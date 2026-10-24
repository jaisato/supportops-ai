"""Read-only GitHub release checks. A skipped CI job is not release evidence."""

import argparse
import json
import re
import subprocess
from urllib.parse import quote, urlencode

CI_JOBS = {"quality", "integration", "optional-ml"}


class GateError(RuntimeError):
    pass


def api(endpoint, *, paginate=False):
    command = ["gh", "api", endpoint]
    if paginate:
        # JSONL also works with Ubuntu 24.04's gh 2.45, which lacks --slurp.
        command.extend(["--paginate", "--jq", "@json"])
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=60)
        if paginate:
            return [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        return json.loads(result.stdout)
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        raise GateError(
            "No se pudo consultar GitHub; no se autoriza la publicación/despliegue."
        ) from exc


def records(endpoint, key):
    return [record for page in api(endpoint, paginate=True) for record in page[key]]


def runs(repository, workflow, sha, branch):
    query = urlencode({"head_sha": sha, "branch": branch, "per_page": 100})
    values = records(
        f"repos/{repository}/actions/workflows/{workflow}/runs?{query}", "workflow_runs"
    )
    return sorted(
        (
            run
            for run in values
            if run["head_sha"] == sha
            and run["head_branch"] == branch
            and run["event"] in {"push", "workflow_dispatch"}
        ),
        key=lambda run: (run["run_number"], run["run_attempt"]),
        reverse=True,
    )


def jobs(repository, run):
    return records(
        f"repos/{repository}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100",
        "jobs",
    )


def require_success(run, job_list, required):
    if run["status"] != "completed" or run["conclusion"] != "success":
        raise GateError(f"La ejecución {run['id']} no ha terminado satisfactoriamente.")
    for name in sorted(required):
        matching = [job for job in job_list if job["name"] == name]
        if len(matching) != 1 or any(
            job["status"] != "completed" or job["conclusion"] != "success" for job in matching
        ):
            raise GateError(f"La ejecución {run['id']} no acredita el job obligatorio {name}.")


def verify(repository, sha, *, published=False, install_ml=False, dispatch_ref=None):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*/[a-zA-Z0-9][a-zA-Z0-9_.-]*", repository):
        raise GateError("Se requiere un repositorio owner/name válido.")
    if not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise GateError("Se requiere un SHA completo de 40 caracteres hexadecimales.")
    branch = api(f"repos/{repository}")["default_branch"]
    if dispatch_ref is not None and dispatch_ref != f"refs/heads/{branch}":
        raise GateError(f"Lanza este workflow desde la rama principal {branch}.")
    comparison = api(f"repos/{repository}/compare/{sha}...{quote(branch, safe='')}")
    if comparison["status"] not in {"identical", "ahead"}:
        raise GateError("El commit no pertenece al historial de la rama principal.")

    candidates = runs(repository, "ci.yml", sha, branch)
    if not candidates:
        raise GateError("Falta una CI completa del mismo SHA en la rama principal.")
    ci = candidates[0]
    require_success(ci, jobs(repository, ci), CI_JOBS)
    evidence = {"sha": sha, "default_branch": branch, "ci_run": ci["id"]}
    if published:
        required = "publish-ml" if install_ml else "publish-base"
        for run in runs(repository, "images.yml", sha, branch):
            job_list = jobs(repository, run)
            if run["event"] == "workflow_dispatch" and any(
                job["name"] == required for job in job_list
            ):
                # Do not reuse an old green result if the latest attempt for this variant failed.
                require_success(run, job_list, {required})
                evidence.update(publication_run=run["id"], variant=required)
                break
        else:
            raise GateError(f"Falta una publicación satisfactoria con el job {required}.")
    return evidence


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--published", action="store_true")
    parser.add_argument("--install-ml", choices=["true", "false"], default="false")
    parser.add_argument("--dispatch-ref")
    args = parser.parse_args(argv)
    try:
        evidence = verify(
            args.repository,
            args.sha,
            published=args.published,
            install_ml=args.install_ml == "true",
            dispatch_ref=args.dispatch_ref,
        )
    except GateError as exc:
        parser.exit(1, f"Release bloqueada: {exc}\n")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
