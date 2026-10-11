import os
import subprocess
import sys
from pathlib import Path

import pytest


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


def deployment_environment(tmp_path):
    environment = {k: v for k, v in os.environ.items() if not k.startswith("SUPPORTOPS_")}
    environment["SUPPORTOPS_DEPLOY_ENV_FILE"] = str(tmp_path / ".env.deploy")
    environment["PATH"] = f"{tmp_path}:{environment['PATH']}"
    for command in ("ssh", "scp"):
        executable = tmp_path / command
        executable.write_text('#!/bin/sh\ntouch "$DEPLOYMENT_NETWORK_MARKER"\nexit 99\n')
        executable.chmod(0o700)
    environment["DEPLOYMENT_NETWORK_MARKER"] = str(tmp_path / "network-attempted")
    return environment


@pytest.mark.parametrize("source", ["file", "environment", "arguments"])
def test_deployment_check_resolves_precedence_without_connecting(tmp_path, source):
    environment = deployment_environment(tmp_path)
    file_revision, env_revision, arg_revision = "a" * 40, "b" * 40, "c" * 40
    (tmp_path / ".env.deploy").write_text(
        "SUPPORTOPS_SSH_TARGET=file-host\n"
        "SUPPORTOPS_DEPLOY_PATH=/opt/file-app\n"
        f"SUPPORTOPS_IMAGE_SHA={file_revision}\n"
        "SUPPORTOPS_INSTALL_ML=false\n"
    )
    expected = ("file-host", "/opt/file-app", file_revision, "false")
    arguments = []
    if source in {"environment", "arguments"}:
        environment.update(
            SUPPORTOPS_SSH_TARGET="deploy@env-host",
            SUPPORTOPS_DEPLOY_PATH="/opt/env-app",
            SUPPORTOPS_IMAGE_SHA=env_revision,
            SUPPORTOPS_INSTALL_ML="true",
        )
        expected = ("deploy@env-host", "/opt/env-app", env_revision, "true")
    if source == "arguments":
        arguments = ["arg-host", "/opt/arg-app", arg_revision, "false"]
        expected = tuple(arguments)
    result = subprocess.run(
        ["bash", str(Path("scripts/remote-deploy.sh").resolve()), "--check", *arguments],
        env=environment,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert all(value in result.stdout for value in expected)
    assert "No se ha conectado por SSH" in result.stdout
    assert not (tmp_path / "network-attempted").exists()


def test_deployment_config_is_data_and_rejects_shell_expressions(tmp_path):
    environment = deployment_environment(tmp_path)
    marker = tmp_path / "injected"
    (tmp_path / ".env.deploy").write_text(
        f"touch {marker}\n"
        f"SUPPORTOPS_SSH_TARGET=$(touch {marker})\n"
        f"SUPPORTOPS_IMAGE_SHA={'a' * 40}\n"
    )
    result = subprocess.run(
        ["bash", str(Path("scripts/remote-deploy.sh").resolve()), "--check"],
        env=environment,
        capture_output=True,
    )
    assert result.returncode != 0
    assert not marker.exists()
    assert not (tmp_path / "network-attempted").exists()


def test_deployment_without_target_stops_before_network_access(tmp_path):
    environment = deployment_environment(tmp_path)
    environment["SUPPORTOPS_IMAGE_SHA"] = "a" * 40
    result = subprocess.run(
        ["bash", str(Path("scripts/remote-deploy.sh").resolve())],
        env=environment,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "SUPPORTOPS_SSH_TARGET" in result.stderr
    assert not (tmp_path / "network-attempted").exists()
