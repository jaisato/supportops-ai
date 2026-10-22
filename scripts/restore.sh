#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
archive=${1:?Uso: bash scripts/restore.sh backups/copia.dump CONFIRM_RESTORE}
test "${2:-}" = CONFIRM_RESTORE || { echo 'La restauración reemplaza la base de datos; añade CONFIRM_RESTORE.' >&2; exit 1; }
test -f "$archive"
compose=(docker compose --env-file .env.production -f compose.production.yml)
"${compose[@]}" stop api worker scheduler receiver web caddy
"${compose[@]}" exec -T postgres pg_restore -U supportops -d supportops --clean --if-exists --exit-on-error < "$archive"
"${compose[@]}" up -d --wait api worker scheduler receiver web caddy
echo 'Restauración terminada. Valida login, tickets y trabajos pendientes.'
