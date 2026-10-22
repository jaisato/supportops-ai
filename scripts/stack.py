"""Select the Docker ML overlay from the configured adapters; never execute dotenv."""

import os
import subprocess
import sys
from pathlib import Path


def command(root: Path, arguments: list[str]) -> list[str]:
    values = {}
    for line in (root / ".env").read_text().splitlines():
        key, separator, value = line.partition("=")
        if separator and not key.lstrip().startswith("#"):
            values[key.strip()] = value.strip().strip("\"'")
    values.update(os.environ)
    result = ["docker", "compose", "-f", "compose.yml"]
    if (
        values.get("SUPPORTOPS_RERANKER_MODEL")
        or values.get("SUPPORTOPS_EMBEDDING_BACKEND", "hash") != "hash"
    ):
        result.extend(["-f", "compose.ai.yml"])
    return [*result, *arguments]


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    raise SystemExit(subprocess.call(command(root, sys.argv[1:]), cwd=root))
