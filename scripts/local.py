"""Run a command against only this project's local Docker dependencies."""

import os
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

root = Path(__file__).resolve().parents[1]
values = {k: v for k, v in dotenv_values(root / ".env").items() if v is not None}
environment = {**os.environ, **values}
port = values.get("POSTGRES_PORT", "55439")
redis_port = values.get("REDIS_PORT", "56389")
environment.update(
    {
        "SUPPORTOPS_DATABASE_URL": f"postgresql+psycopg://supportops_app:{values['APP_DB_PASSWORD']}@127.0.0.1:{port}/supportops",
        "SUPPORTOPS_ADMIN_DATABASE_URL": f"postgresql+psycopg://supportops:{values['POSTGRES_PASSWORD']}@127.0.0.1:{port}/supportops",
        "SUPPORTOPS_REDIS_URL": f"redis://:{values['REDIS_PASSWORD']}@127.0.0.1:{redis_port}/0",
    }
)
if "pytest" in sys.argv[1:]:
    environment["TEST_ADMIN_DATABASE_URL"] = environment["SUPPORTOPS_ADMIN_DATABASE_URL"]
    environment["TEST_DATABASE_URL"] = environment["SUPPORTOPS_DATABASE_URL"]
    environment["TEST_REDIS_URL"] = environment["SUPPORTOPS_REDIS_URL"].rsplit("/", 1)[0] + "/15"
sys.exit(subprocess.call(sys.argv[1:], env=environment, cwd=root))
