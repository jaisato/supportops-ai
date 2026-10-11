#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p backups
destination="backups/supportops-$(date -u +%Y%m%dT%H%M%SZ)-$$.dump"
docker compose --env-file .env.production -f compose.production.yml exec -T postgres \
  pg_dump -U supportops -d supportops --format=custom > "$destination.partial"
test -s "$destination.partial"
mv "$destination.partial" "$destination"
echo "Copia creada: $destination"
