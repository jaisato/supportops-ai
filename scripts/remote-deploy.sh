#!/usr/bin/env bash
# No secret is read from this repository. SSH trust must be provisioned beforehand.
set -euo pipefail
target=${1:?Uso: bash scripts/remote-deploy.sh usuario@host /opt/supportops-ai}
directory=${2:-/opt/supportops-ai}
revision=${3:?Indica el SHA completo de las imágenes publicadas}
ml=${4:-false}
[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || exit 1
[[ "$ml" = true || "$ml" = false ]] || exit 1
[[ "$directory" =~ ^/[a-zA-Z0-9/_-]+$ ]] || { echo 'Ruta remota inválida' >&2; exit 1; }
[[ "$target" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.@-]*$ ]] || { echo 'Destino SSH inválido' >&2; exit 1; }
root=$(cd "$(dirname "$0")/.." && pwd)
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes "$target" "mkdir -p '$directory/deploy/postgres' '$directory/scripts'"
scp -o BatchMode=yes -o StrictHostKeyChecking=yes "$root/compose.production.yml" "$target:$directory/"
scp -o BatchMode=yes -o StrictHostKeyChecking=yes "$root/deploy/Caddyfile" "$target:$directory/deploy/"
scp -o BatchMode=yes -o StrictHostKeyChecking=yes "$root/deploy/postgres/init.sh" "$target:$directory/deploy/postgres/"
scp -o BatchMode=yes -o StrictHostKeyChecking=yes "$root/scripts/production.sh" "$root/scripts/set-images.py" "$root/scripts/backup.sh" "$root/scripts/restore.sh" "$target:$directory/scripts/"
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes "$target" "cd '$directory' && bash scripts/production.sh '$revision' '$ml'"
