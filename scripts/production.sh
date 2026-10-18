#!/usr/bin/env bash
# Execute from the project root ON THE VPS. Never source dotenv as shell code.
set -euo pipefail
cd "$(dirname "$0")/.."
exec 9>.deploy.lock
flock -n 9 || { echo 'Otro despliegue está en curso.' >&2; exit 1; }
test -f .env.production || { echo 'Falta .env.production' >&2; exit 1; }
chmod 600 .env.production
if [ -n "${1:-}" ]; then python3 scripts/set-images.py "$1" "${2:-false}"; fi
if grep -Eq 'GENERATE_|REPLACE_WITH_' .env.production; then
  echo 'Sustituye los marcadores de .env.production antes de desplegar.' >&2
  exit 1
fi
compose=(docker compose --env-file .env.production -f compose.production.yml)
"${compose[@]}" config --quiet
"${compose[@]}" pull
"${compose[@]}" up -d --wait postgres redis
# Backup must succeed before schema or image changes.
bash scripts/backup.sh
"${compose[@]}" run --rm migrate
"${compose[@]}" up -d --wait --wait-timeout 180 api worker scheduler receiver web caddy
"${compose[@]}" exec -T api python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health/ready')"
origin=$(python3 -c "from pathlib import Path; print(next(line.split('=', 1)[1].strip() for line in Path('.env.production').read_text().splitlines() if line.startswith('SUPPORTOPS_PUBLIC_ORIGIN=')))")
curl --proto '=https' --fail --silent --show-error --max-time 10 --retry 12 --retry-delay 5 --retry-all-errors "$origin/api/health/ready"
echo 'Contenedores actualizados. API interna y HTTPS público verificados.'
