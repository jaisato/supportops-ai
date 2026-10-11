#!/usr/bin/env bash
# Only invoked explicitly. Reads deployment values as data, never as shell code.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
check_only=false
if [ "${1:-}" = --check ]; then check_only=true; shift; fi
file_target='' file_directory='' file_revision='' file_ml=''
config_file=${SUPPORTOPS_DEPLOY_ENV_FILE:-"$root/.env.deploy"}
if [ -f "$config_file" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      SUPPORTOPS_SSH_TARGET=*) file_target=${line#*=} ;;
      SUPPORTOPS_DEPLOY_PATH=*) file_directory=${line#*=} ;;
      SUPPORTOPS_IMAGE_SHA=*) file_revision=${line#*=} ;;
      SUPPORTOPS_INSTALL_ML=*) file_ml=${line#*=} ;;
    esac
  done < "$config_file"
fi
target=${1:-${SUPPORTOPS_SSH_TARGET:-$file_target}}
directory=${2:-${SUPPORTOPS_DEPLOY_PATH:-${file_directory:-/opt/supportops-ai}}}
revision=${3:-${SUPPORTOPS_IMAGE_SHA:-$file_revision}}
ml=${4:-${SUPPORTOPS_INSTALL_ML:-${file_ml:-false}}}
[[ "$target" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.@-]*$ ]] || { echo 'Define SUPPORTOPS_SSH_TARGET con un alias SSH o usuario@host válido.' >&2; exit 1; }
[[ "$directory" =~ ^/[a-zA-Z0-9/_-]+$ ]] || { echo 'SUPPORTOPS_DEPLOY_PATH no es una ruta válida.' >&2; exit 1; }
[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || { echo 'SUPPORTOPS_IMAGE_SHA debe contener el SHA completo de las imágenes publicadas.' >&2; exit 1; }
[[ "$ml" = true || "$ml" = false ]] || { echo 'SUPPORTOPS_INSTALL_ML debe ser true o false.' >&2; exit 1; }
if [ "$check_only" = true ]; then
  printf 'Configuración válida: destino=%s directorio=%s revisión=%s ML=%s. No se ha conectado por SSH.\n' "$target" "$directory" "$revision" "$ml"
  exit 0
fi
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes "$target" "mkdir -p '$directory/deploy/postgres' '$directory/scripts'"
scp -o BatchMode=yes -o StrictHostKeyChecking=yes "$root/compose.production.yml" "$target:$directory/"
scp -o BatchMode=yes -o StrictHostKeyChecking=yes "$root/deploy/Caddyfile" "$target:$directory/deploy/"
scp -o BatchMode=yes -o StrictHostKeyChecking=yes "$root/deploy/postgres/init.sh" "$target:$directory/deploy/postgres/"
scp -o BatchMode=yes -o StrictHostKeyChecking=yes "$root/scripts/production.sh" "$root/scripts/set-images.py" "$root/scripts/backup.sh" "$root/scripts/restore.sh" "$target:$directory/scripts/"
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes "$target" "cd '$directory' && bash scripts/production.sh '$revision' '$ml'"
