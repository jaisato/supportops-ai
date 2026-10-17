import runpy

import pytest


@pytest.fixture
def local_runner(monkeypatch):
    main = runpy.run_path("scripts/local.py")["main"]
    values = {
        "APP_DB_PASSWORD": "runtime-fixture",
        "POSTGRES_PASSWORD": "admin-fixture",
        "REDIS_PASSWORD": "redis-fixture",
        "POSTGRES_PORT": "55440",
        "REDIS_PORT": "56390",
        "SUPPORTOPS_PROVIDER": "gemini",
        "SUPPORTOPS_GEMINI_API_KEY": "dotenv-fixture-key",
        "SUPPORTOPS_EMBEDDING_BACKEND": "sentence-transformers",
        "SUPPORTOPS_RERANKER_MODEL": "fixture/reranker",
        "SUPPORTOPS_OTLP_ENDPOINT": "https://telemetry.example.test",
    }
    monkeypatch.setenv("SUPPORTOPS_GEMINI_API_KEY", "shell-fixture-key")
    monkeypatch.setenv("SUPPORTOPS_OTLP_HEADERS", "authorization=fixture")
    monkeypatch.setitem(main.__globals__, "dotenv_values", lambda _: values)
    captured = {}

    def launch(argv, *, env, cwd):
        captured.update(argv=argv, env=env, cwd=cwd)
        return 7

    monkeypatch.setattr(main.__globals__["subprocess"], "call", launch)
    return main, captured


@pytest.mark.parametrize("argv", [["pytest", "-q"], ["python", "-m", "pytest", "-q"]])
def test_pytest_uses_local_databases_without_live_provider_configuration(local_runner, argv):
    main, captured = local_runner
    assert main(argv) == 7
    env = captured["env"]
    assert captured["argv"] == argv
    assert env["SUPPORTOPS_PROVIDER"] == "demo"
    assert env["SUPPORTOPS_GEMINI_API_KEY"] == ""
    assert env["SUPPORTOPS_EMBEDDING_BACKEND"] == "hash"
    assert env["SUPPORTOPS_RERANKER_MODEL"] == ""
    assert env["SUPPORTOPS_OTLP_ENDPOINT"] == env["SUPPORTOPS_OTLP_HEADERS"] == ""
    assert "dotenv-fixture-key" not in env.values() and "shell-fixture-key" not in env.values()
    assert env["TEST_ADMIN_DATABASE_URL"].endswith("@127.0.0.1:55440/supportops")
    assert env["TEST_DATABASE_URL"].startswith("postgresql+psycopg://supportops_app:")
    assert env["TEST_REDIS_URL"].endswith("@127.0.0.1:56390/15")


def test_evaluation_preserves_the_explicit_live_provider_and_reranker(local_runner):
    main, captured = local_runner
    argv = ["python", "scripts/evaluate.py", "--ragas", "--allow-live-provider"]
    assert main(argv) == 7
    env = captured["env"]
    assert env["SUPPORTOPS_PROVIDER"] == "gemini"
    assert env["SUPPORTOPS_GEMINI_API_KEY"] == "dotenv-fixture-key"
    assert env["SUPPORTOPS_RERANKER_MODEL"] == "fixture/reranker"
    assert env["SUPPORTOPS_EMBEDDING_BACKEND"] == "sentence-transformers"
    assert env["SUPPORTOPS_DATABASE_URL"].endswith("@127.0.0.1:55440/supportops")
