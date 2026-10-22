#!/usr/bin/env bash
# Isolated acceptance environment for the production topology and real backup/restore.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
scratch=$(mktemp -d -t supportops-prod-XXXXXX)
export COMPOSE_PROJECT_NAME="supportops-smoke-$$"
cleanup() {
  result=$?
  if [ "$result" -ne 0 ]; then (cd "$scratch" && docker compose --env-file .env.production -f compose.production.yml logs --tail=40 caddy) >&2 || true; fi
  (cd "$scratch" && docker compose --env-file .env.production -f compose.production.yml down -v --remove-orphans) >/dev/null 2>&1 || true
  rm -rf "$scratch"
}
trap cleanup EXIT
mkdir -p "$scratch/deploy/postgres" "$scratch/scripts" "$root/reports"
cp "$root/compose.production.yml" "$scratch/"
cp "$root/deploy/postgres/init.sh" "$scratch/deploy/postgres/"
cp "$root/scripts/backup.sh" "$root/scripts/restore.sh" "$scratch/scripts/"
python3 - "$root" "$scratch" <<'PY'
import os
import secrets
import sys
from pathlib import Path
root, scratch = map(Path, sys.argv[1:])
content=(root/'.env.production.example').read_text()
for marker in ['GENERATE_A_LONG_RANDOM_HEX_SECRET','GENERATE_A_DIFFERENT_LONG_RANDOM_HEX_SECRET','GENERATE_ANOTHER_LONG_RANDOM_HEX_SECRET','GENERATE_AN_INDEPENDENT_LONG_RANDOM_HEX_SECRET']:
    content=content.replace(marker,secrets.token_hex(24))
content=content.replace('DOMAIN=jasato.com','DOMAIN=localhost:8447').replace('https://jasato.com','https://localhost:8447').replace('DOMAIN=supportops-ai.jasato.com','DOMAIN=localhost:8447').replace('https://supportops-ai.jasato.com','https://localhost:8447')
content=content.replace('ghcr.io/jaisato/supportops-ai-api:REPLACE_WITH_COMMIT_SHA','supportops-api:local').replace('ghcr.io/jaisato/supportops-ai-web:REPLACE_WITH_COMMIT_SHA','supportops-web:local')
(scratch/'.env.production').write_text(content)
os.chmod(scratch/'.env.production',0o600)
p=scratch/'compose.production.yml'
p.write_text(p.read_text().replace('["80:80", "443:443", "443:443/udp"]','["127.0.0.1:8447:8447"]'))
(scratch/'deploy/Caddyfile').write_text('localhost:8447 {\n tls internal\n handle /api/* {\n  reverse_proxy api:8000\n }\n handle {\n  reverse_proxy web:3000\n }\n}\n:8080 {\n respond /healthz \"ok\" 200\n}\n')
PY
cd "$scratch"
compose=(docker compose --env-file .env.production -f compose.production.yml)
"${compose[@]}" up -d --wait postgres redis
"${compose[@]}" run --rm migrate
"${compose[@]}" up -d --wait --wait-timeout 180 api worker scheduler receiver web caddy
for _ in $(seq 1 30); do
  if "${compose[@]}" cp caddy:/data/caddy/pki/authorities/local/root.crt ./root.crt >/dev/null 2>&1; then break; fi
  sleep 1
done
curl --cacert root.crt --retry 5 --retry-connrefused --fail --silent --show-error https://localhost:8447/api/health/ready
# Data marker proves that the dump is readable and a later mutation is actually reverted.
"${compose[@]}" exec -T postgres psql -U supportops -d supportops -v ON_ERROR_STOP=1 -c "INSERT INTO tenants (id,name,plan) VALUES ('00000000-0000-4000-8000-000000000099','Before backup','Pro');"
bash scripts/backup.sh
archive=$(find backups -name '*.dump' -print -quit)
"${compose[@]}" exec -T postgres psql -U supportops -d supportops -v ON_ERROR_STOP=1 -c "UPDATE tenants SET name='After backup' WHERE id='00000000-0000-4000-8000-000000000099';"
bash scripts/restore.sh "$archive" CONFIRM_RESTORE
restored=$("${compose[@]}" exec -T postgres psql -U supportops -d supportops -Atc "SELECT name FROM tenants WHERE id='00000000-0000-4000-8000-000000000099';")
test "$restored" = 'Before backup'
curl --cacert root.crt --retry 5 --retry-connrefused --fail --silent --show-error https://localhost:8447/api/health/ready
python3 - "$root/reports/production-smoke.json" <<'PY'
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
Path(sys.argv[1]).write_text(json.dumps({'timestamp_utc':datetime.now(UTC).isoformat(),'topology':'compose.production.yml','tls':'Caddy local CA; not public ACME','database_restore':'verified marker before/after','public_hetzner_deployment':False},indent=2)+'\n')
PY
echo 'Topología de producción, HTTPS local y restauración verificados. Entorno temporal eliminado al salir.'
