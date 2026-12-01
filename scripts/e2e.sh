#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
docker run --rm --network host --ipc=host --env-file .env \
  -e BASE_URL="${BASE_URL:-http://localhost:3010}" -e CI=true \
  -v "$PWD/web:/work" -w /work --user "$(id -u):$(id -g)" \
  mcr.microsoft.com/playwright:v1.65.1-noble npm run test:e2e
