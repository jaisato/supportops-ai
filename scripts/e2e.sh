#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# La imagen oficial incluye Chromium de esa versión. Si npm sube @playwright/test
# y este tag se queda atrás, Chromium no arranca (pasó en master tras la #66).
playwright_version="$(
  python3 - <<'PY'
import json
from pathlib import Path

package = json.loads(Path("web/package.json").read_text())
version = package["devDependencies"]["@playwright/test"]
parts = version.split(".") if isinstance(version, str) else []
if len(parts) != 3 or not all(part.isdigit() for part in parts):
    raise SystemExit(
        "web/package.json debe fijar @playwright/test a una versión exacta "
        f"(ahora: {version!r})"
    )
print(version)
PY
)"
image="mcr.microsoft.com/playwright:v${playwright_version}-noble"

if [[ "${1:-}" == "--print-image" ]]; then
  printf '%s\n' "$image"
  exit 0
fi

docker run --rm --network host --ipc=host --env-file .env \
  -e BASE_URL="${BASE_URL:-http://localhost:3010}" -e CI=true \
  -v "$PWD/web:/work" -w /work --user "$(id -u):$(id -g)" \
  "$image" npm run test:e2e
