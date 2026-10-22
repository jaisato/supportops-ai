import runpy
from pathlib import Path

import pytest

from supportops.infrastructure.config import Settings


@pytest.mark.parametrize(
    "reranker,embedding,ml",
    [("", "hash", False), ("model", "hash", True), ("", "sentence-transformers", True)],
)
def test_compose_uses_ml_when_the_configured_adapters_need_it(
    tmp_path, monkeypatch, reranker, embedding, ml
):
    monkeypatch.delenv("SUPPORTOPS_RERANKER_MODEL", raising=False)
    monkeypatch.delenv("SUPPORTOPS_EMBEDDING_BACKEND", raising=False)
    (tmp_path / ".env").write_text(
        f"SUPPORTOPS_RERANKER_MODEL={reranker}\nSUPPORTOPS_EMBEDDING_BACKEND={embedding}\nIGNORED=$(touch nope)\n"
    )
    command = runpy.run_path("scripts/stack.py")["command"]
    result = command(tmp_path, ["up", "--wait"])
    assert ("compose.ai.yml" in result) is ml
    assert result[-2:] == ["up", "--wait"]
    assert not Path("nope").exists()


def test_resolution_cli_guards_live_calls_production_and_resource_binding(monkeypatch):
    main = runpy.run_path("scripts/evaluate-resolution.py")["main"]
    config = Settings(_env_file=None, gemini_api_key="")
    monkeypatch.setitem(main.__globals__, "settings", lambda: config)
    args = [
        "--organization",
        "00000000-0000-4000-8000-000000000001",
        "--case",
        "00000000-0000-4000-8000-000000000002",
        "--expected-action",
        "reply",
    ]
    with pytest.raises(SystemExit, match="--allow-live-provider"):
        main([*args, "--ragas-judge"])
    with pytest.raises(SystemExit, match="--expected-export"):
        main([*args[:-1], "retry_export"])
    config.environment = "production"
    with pytest.raises(SystemExit, match="casos locales"):
        main(args)
