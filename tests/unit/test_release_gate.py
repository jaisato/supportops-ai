import json
import runpy
import subprocess
from copy import deepcopy
from types import SimpleNamespace

import pytest

SHA = "a" * 40
BRANCH = "codex/initial-implementation"
REPO = "example/supportops-ai"


def run(number=10, **changes):
    return {
        "id": number,
        "run_number": number,
        "run_attempt": 2,
        "head_sha": SHA,
        "head_branch": BRANCH,
        "event": "push",
        "status": "completed",
        "conclusion": "success",
        **changes,
    }


def job(name, **changes):
    return {"name": name, "status": "completed", "conclusion": "success", **changes}


@pytest.fixture
def gate(monkeypatch):
    module = runpy.run_path("scripts/release-gate.py")
    state = SimpleNamespace(
        verify=module["verify"],
        error=module["GateError"],
        ci=[run()],
        publications=[run(20, event="workflow_dispatch")],
        jobs={10: [job(name) for name in sorted(module["CI_JOBS"])], 20: [job("publish-base")]},
        comparison="identical",
        requests=[],
    )

    def api(endpoint, *, paginate=False):
        state.requests.append(endpoint)
        if endpoint == f"repos/{REPO}":
            return {"default_branch": BRANCH}
        if "/compare/" in endpoint:
            assert endpoint.endswith(f"{SHA}...codex%2Finitial-implementation")
            return {"status": state.comparison}
        assert paginate
        if "/workflows/" in endpoint:
            assert f"head_sha={SHA}" in endpoint
            assert "branch=codex%2Finitial-implementation" in endpoint
            values = state.ci if "/ci.yml/" in endpoint else state.publications
            # Important evidence may arrive on another page.
            return [{"workflow_runs": []}, {"workflow_runs": deepcopy(values)}]
        number = int(endpoint.split("/runs/")[1].split("/")[0])
        assert "/attempts/2/jobs" in endpoint
        return [{"jobs": []}, {"jobs": deepcopy(state.jobs[number])}]

    monkeypatch.setitem(state.verify.__globals__, "api", api)
    return state


def test_release_accepts_complete_ci_for_main_commit(gate):
    evidence = gate.verify(REPO, SHA, dispatch_ref=f"refs/heads/{BRANCH}")
    assert evidence == {"sha": SHA, "default_branch": BRANCH, "ci_run": 10}
    assert not any("images.yml" in path for path in gate.requests)


@pytest.mark.parametrize("comparison", ["behind", "diverged"])
def test_release_rejects_unmerged_revision(gate, comparison):
    gate.comparison = comparison
    with pytest.raises(gate.error, match="historial"):
        gate.verify(REPO, SHA)


def test_release_accepts_older_commit_still_in_main(gate):
    gate.comparison = "ahead"
    assert gate.verify(REPO, SHA)["ci_run"] == 10


@pytest.mark.parametrize("ref", ["refs/heads/feature", "refs/tags/release"])
def test_release_must_be_dispatched_from_default_branch(gate, ref):
    with pytest.raises(gate.error, match="rama principal"):
        gate.verify(REPO, SHA, dispatch_ref=ref)


@pytest.mark.parametrize(
    "change", [{"event": "pull_request"}, {"head_sha": "b" * 40}, {"head_branch": "feature"}]
)
def test_other_commits_branches_or_pr_only_ci_cannot_authorize_release(gate, change):
    gate.ci[0].update(change)
    with pytest.raises(gate.error, match="Falta una CI completa"):
        gate.verify(REPO, SHA)


@pytest.mark.parametrize("conclusion", ["skipped", "cancelled", "failure", None])
def test_each_required_job_must_have_succeeded(gate, conclusion):
    gate.jobs[10][0]["conclusion"] = conclusion
    with pytest.raises(gate.error, match="job obligatorio"):
        gate.verify(REPO, SHA)


@pytest.mark.parametrize("change", ["missing", "duplicate", "running"])
def test_incomplete_or_ambiguous_attempt_cannot_authorize_release(gate, change):
    if change == "missing":
        gate.jobs[10].pop()
    elif change == "duplicate":
        gate.jobs[10].append(gate.jobs[10][0])
    else:
        gate.jobs[10][0]["status"] = "in_progress"
    with pytest.raises(gate.error, match="job obligatorio"):
        gate.verify(REPO, SHA)


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", None])
def test_old_green_ci_cannot_hide_newer_failed_or_unfinished_run(gate, conclusion):
    gate.ci.append(run(11, conclusion=conclusion))
    gate.jobs[11] = gate.jobs[10]
    with pytest.raises(gate.error, match="11 no ha terminado"):
        gate.verify(REPO, SHA)


def test_deployment_checks_both_ci_and_requested_publication_variant(gate):
    assert gate.verify(REPO, SHA, published=True)["publication_run"] == 20
    with pytest.raises(gate.error, match="publish-ml"):
        gate.verify(REPO, SHA, published=True, install_ml=True)
    gate.publications.append(run(21, event="workflow_dispatch"))
    gate.jobs[21] = [job("publish-ml")]
    assert gate.verify(REPO, SHA, published=True, install_ml=True)["publication_run"] == 21
    # A newer publication of another variant does not invalidate the base image.
    assert gate.verify(REPO, SHA, published=True)["publication_run"] == 20


def test_failed_republication_is_not_hidden_by_old_green_run(gate):
    gate.publications.append(run(21, event="workflow_dispatch", conclusion="failure"))
    gate.jobs[21] = [job("publish-base", conclusion="failure")]
    with pytest.raises(gate.error, match="21 no ha terminado"):
        gate.verify(REPO, SHA, published=True)


def test_legacy_publication_without_variant_evidence_is_rejected(gate):
    gate.jobs[20] = [job("publish")]
    with pytest.raises(gate.error, match="publish-base"):
        gate.verify(REPO, SHA, published=True)


@pytest.mark.parametrize("repository,sha", [(REPO, "main"), ("../example", SHA)])
def test_invalid_input_is_rejected_before_network(gate, repository, sha):
    with pytest.raises(gate.error):
        gate.verify(repository, sha)
    assert not gate.requests


@pytest.mark.parametrize("failure", ["permission", "timeout", "invalid_json"])
def test_github_errors_fail_closed_without_printing_response(monkeypatch, failure):
    module = runpy.run_path("scripts/release-gate.py")

    def execute(*args, **kwargs):
        if failure == "permission":
            raise subprocess.CalledProcessError(1, "gh", stderr="private response")
        if failure == "timeout":
            raise subprocess.TimeoutExpired("gh", 60)
        return SimpleNamespace(stdout="not JSON: private response")

    monkeypatch.setattr(subprocess, "run", execute)
    with pytest.raises(module["GateError"], match="No se pudo consultar GitHub") as error:
        module["api"]("repos/example/supportops-ai")
    assert "private response" not in str(error.value)


def test_paginated_api_uses_argument_list_without_shell(monkeypatch):
    module = runpy.run_path("scripts/release-gate.py")
    expected = [{"jobs": []}, {"jobs": [job("quality")]}]

    def execute(command, **kwargs):
        assert command == [
            "gh",
            "api",
            "repos/example/jobs?per_page=100",
            "--paginate",
            "--jq",
            "@json",
        ]
        assert "shell" not in kwargs
        return SimpleNamespace(stdout="\n".join(json.dumps(page) for page in expected))

    monkeypatch.setattr(subprocess, "run", execute)
    assert module["records"]("repos/example/jobs?per_page=100", "jobs") == [job("quality")]
