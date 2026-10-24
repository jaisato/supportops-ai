.PHONY: configure up down seed check test e2e logs backup test-docker check-docker web-check workflows-check test-ml evaluate evaluate-ragas evaluate-baseline evaluate-docker audit-evals
EVAL_LIMIT ?= 5
configure:
	python3 scripts/configure.py
up: configure
	python3 scripts/stack.py up -d --build --wait
down:
	docker compose down
seed:
	docker compose exec -T api python -m supportops.entrypoints.cli seed
check:
	uv sync --frozen --extra evals
	uv run --no-sync ruff check src tests scripts migrations
	uv run --no-sync ruff format --check src tests scripts migrations
	uv run --no-sync mypy
	uv run --no-sync lint-imports
	docker compose config --quiet
test:
	uv run --frozen --extra evals python scripts/local.py pytest --cov --cov-report=term-missing --cov-report=xml:reports/coverage.xml --cov-report=html:reports/htmlcov
e2e:
	bash scripts/e2e.sh
logs:
	docker compose logs -f --tail=100 api worker scheduler
backup:
	bash scripts/backup.sh

# Fully containerized alternative; no host Python packages or Node required.
test-docker:
	mkdir -p reports
	LOCAL_UID=$$(id -u) LOCAL_GID=$$(id -g) docker compose -f compose.yml -f compose.test.yml run --build --rm test
check-docker:
	LOCAL_UID=$$(id -u) LOCAL_GID=$$(id -g) docker compose -f compose.yml -f compose.test.yml run --build --rm test sh -c 'ruff check src tests scripts migrations && ruff format --check src tests scripts migrations && mypy --cache-dir=/tmp/mypy && lint-imports --no-cache'
	docker compose config --quiet
web-check:
	docker run --rm --user $$(id -u):$$(id -g) -e npm_config_cache=/tmp/npm -v "$(CURDIR)/web:/work" -w /work node:24-bookworm-slim sh -c 'npm ci && npm run typecheck && npm run format:check && npm audit --audit-level=high'
workflows-check:
	docker run --rm --network none --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
		-v "$(CURDIR):/repo:ro" -w /repo rhysd/actionlint:1.7.12 -color .github/workflows/*.yml
test-ml:
	docker build --build-arg INSTALL_ML=true --target base -t supportops-ml:local .
	docker run --rm --network none --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
		-e HF_HOME=/tmp/huggingface -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 \
		--mount type=bind,src="$(CURDIR)/scripts/smoke-ml.py",dst=/smoke-ml.py,readonly \
		supportops-ml:local python /smoke-ml.py
evaluate:
	uv run --frozen --extra evals python scripts/local.py python scripts/evaluate.py --ragas --allow-live-provider --split test --limit $(EVAL_LIMIT) --output reports/ragas.json
evaluate-ragas: evaluate
evaluate-baseline:
	uv run python scripts/local.py python scripts/evaluate.py --split test --output reports/evaluation.json
evaluate-docker:
	mkdir -p reports
	LOCAL_UID=$$(id -u) LOCAL_GID=$$(id -g) docker compose -f compose.yml -f compose.eval.yml run --build --rm evaluation python scripts/evaluate.py --ragas --allow-live-provider --limit $(EVAL_LIMIT) --output /app/reports/ragas.json
audit-evals:
	uv run --frozen --extra evals python scripts/audit-evals.py
