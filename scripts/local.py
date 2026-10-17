"""Run a command against only this project's local Docker dependencies."""

import os
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parents[1]
    values = {k: v for k, v in dotenv_values(root / ".env").items() if v is not None}
    environment = {**os.environ, **values}
    port = values.get("POSTGRES_PORT", "55439")
    redis_port = values.get("REDIS_PORT", "56389")
    connections = {
        "SUPPORTOPS_DATABASE_URL": f"postgresql+psycopg://supportops_app:{values['APP_DB_PASSWORD']}@127.0.0.1:{port}/supportops",
        "SUPPORTOPS_ADMIN_DATABASE_URL": f"postgresql+psycopg://supportops:{values['POSTGRES_PASSWORD']}@127.0.0.1:{port}/supportops",
        "SUPPORTOPS_REDIS_URL": f"redis://:{values['REDIS_PASSWORD']}@127.0.0.1:{redis_port}/0",
    }
    if "pytest" in argv:
        # Tests must not inherit the user's live provider, model downloads or telemetry.
        environment = {k: v for k, v in environment.items() if not k.startswith("SUPPORTOPS_")}
        environment.update(
            {
                "SUPPORTOPS_ENVIRONMENT": "test",
                "SUPPORTOPS_PROVIDER": "demo",
                "SUPPORTOPS_GEMINI_API_KEY": "",
                "SUPPORTOPS_EMBEDDING_BACKEND": "hash",
                "SUPPORTOPS_RERANKER_MODEL": "",
                "SUPPORTOPS_OTLP_ENDPOINT": "",
                "SUPPORTOPS_OTLP_HEADERS": "",
                "TEST_ADMIN_DATABASE_URL": connections["SUPPORTOPS_ADMIN_DATABASE_URL"],
                "TEST_DATABASE_URL": connections["SUPPORTOPS_DATABASE_URL"],
                "TEST_REDIS_URL": connections["SUPPORTOPS_REDIS_URL"].rsplit("/", 1)[0] + "/15",
            }
        )
    environment.update(connections)
    return subprocess.call(argv, env=environment, cwd=root)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
