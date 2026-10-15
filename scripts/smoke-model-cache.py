"""Check concurrent Docker volume initialization using disposable non-root containers."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

PROBE = """
import os
from pathlib import Path
assert os.getuid() == 10001
cache = Path(os.environ['HF_HOME'])
cache.mkdir(parents=True, exist_ok=True)
probe = cache / f'probe-{os.environ["HOSTNAME"]}'
probe.write_text('ok')
assert probe.read_text() == 'ok'
probe.unlink()
"""


def docker(*arguments: str):
    result = subprocess.run(["docker", *arguments], capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError(f"docker {arguments[0]} failed: {result.stderr}")
    return result.stdout.strip()


def main(image: str):
    for _ in range(3):
        volume = f"supportops-cache-test-{uuid4().hex}"
        names = [f"{volume}-{index}" for index in range(4)]

        def create(name: str, cache_volume: str = volume):
            docker(
                "create",
                "--name",
                name,
                "--network",
                "none",
                "--read-only",
                "--tmpfs",
                "/tmp",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges:true",
                "--mount",
                f"type=volume,src={cache_volume},dst=/home/app/.cache",
                image,
                "python",
                "-c",
                PROBE,
            )

        docker("volume", "create", volume)
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(create, names))
                list(pool.map(lambda name: docker("start", "--attach", name), names))
            for name in names:
                assert docker("inspect", "--format", "{{.State.ExitCode}}", name) == "0", name
        finally:
            subprocess.run(["docker", "rm", "--force", *names], capture_output=True, check=False)
            docker("volume", "rm", volume)
    print(json.dumps({"fresh_volumes": 3, "concurrent_containers_per_volume": 4, "uid": 10001}))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "supportops-api:local")
