import os
import subprocess
import sys
from pathlib import Path


def test_image_selection_is_atomic_private_and_validates_revision(tmp_path):
    script = Path("scripts/set-images.py").resolve()
    original = (
        Path(".env.production.example").read_text()
        if Path(".env.production.example").exists()
        else (
            "API_IMAGE=ghcr.io/jaisato/supportops-ai-api:REPLACE_WITH_COMMIT_SHA\n"
            "WEB_IMAGE=ghcr.io/jaisato/supportops-ai-web:REPLACE_WITH_COMMIT_SHA\n"
        )
    )
    config = tmp_path / ".env.production"
    config.write_text(original)
    revision = "a" * 40
    subprocess.run(
        [sys.executable, str(script), revision, "true"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )
    assert f"API_IMAGE=ghcr.io/jaisato/supportops-ai-api:{revision}-ml" in config.read_text()
    assert f"WEB_IMAGE=ghcr.io/jaisato/supportops-ai-web:{revision}\n" in config.read_text()
    assert (tmp_path / ".env.previous").read_text() == original
    assert os.stat(config).st_mode & 0o777 == 0o600
    before = config.read_text()
    invalid = subprocess.run(
        [sys.executable, str(script), "main; touch injected"], cwd=tmp_path, capture_output=True
    )
    assert invalid.returncode != 0 and config.read_text() == before
    assert not (tmp_path / "injected").exists()
