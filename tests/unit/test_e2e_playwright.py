import json
import subprocess
from pathlib import Path


def test_e2e_script_uses_playwright_image_matching_locked_npm_version():
    package = json.loads(Path("web/package.json").read_text())
    version = package["devDependencies"]["@playwright/test"]
    lock = json.loads(Path("web/package-lock.json").read_text())
    locked = lock["packages"]["node_modules/@playwright/test"]["version"]
    assert version == locked

    result = subprocess.run(
        ["bash", "scripts/e2e.sh", "--print-image"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == f"mcr.microsoft.com/playwright:v{version}-noble"
