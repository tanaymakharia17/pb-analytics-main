.PHONY: help up down restart rebuild logs ps smoke clean load load-quick load-invalid load-spread seed-http-smoke seed-bulk seed-real seed-history seed-history-reset migrate ch-count backup backup-pg backup-ch uat-init uat-plan uat-apply uat-output uat-destroy bootstrap-init bootstrap-apply

# Default target — show help
help:
	@echo "PagarBook Analytics"
	@echo ""
	@echo "Lifecycle:"
	@echo "  make up           Start all services"
	@echo "  make down         Stop all services"
	@echo "  make restart      Restart all services"
	@echo "  make rebuild      Rebuild images and start"
	@echo "  make clean        Stop and remove volumes (DANGER: deletes data)"
	@echo ""
	@echo "Inspection:"
	@echo "  make ps           Show service status"
	@echo "  make logs         Tail logs from all services"
	@echo "  make smoke        Curl /healthz on both Django services"
	@echo "  make ch-count     Count rows in ClickHouse events table"
	@echo ""
	@echo "Load testing:"
	@echo "  make load             3.5k req/s for 30s (default test)"
	@echo "  make load-quick       1k req/s for 10s (smoke)"
	@echo "  make load-spread      1k req/s for 50s, scattered over 30 days"
	@echo ""
	@echo "Realistic seeding (160M events over 200 days):"
	@echo "  make seed-http-smoke  10 min, ~2M events via HTTP pipeline"
	@echo "  make seed-bulk        Direct CH insert, remaining ~158M (~20 min)"
	@echo "  make seed-real        seed-http-smoke then seed-bulk (~30 min)"
	@echo ""
	@echo "Backups:"
	@echo "  make backup           Postgres + ClickHouse snapshot -> backups/"
	@echo "  make backup-pg        Just Postgres"
	@echo "  make backup-ch        Just ClickHouse"
	@echo ""
	@echo "Terraform (UAT):"
	@echo "  make bootstrap-init   First-time setup of state backend (S3 + DynamoDB)"
	@echo "  make bootstrap-apply  Apply the bootstrap"
	@echo "  make uat-init         terraform init for the UAT env"
	@echo "  make uat-plan         Show planned changes for UAT"
	@echo "  make uat-apply        Apply planned changes to UAT"
	@echo "  make uat-output       Show UAT outputs (public IP, secrets ARNs)"
	@echo "  make uat-destroy      Tear down the UAT env (asks for confirmation)"

backup:
	@./ops/backup.sh

backup-pg:
	@mkdir -p backups/postgres
	@TS=$$(date -u +%Y%m%d_%H%M%S); \
	 docker compose exec -T postgres pg_dump -U $${POSTGRES_USER:-pb_user} -d $${POSTGRES_DB:-pb_analytics} \
	   | gzip -9 > backups/postgres/pg_$$TS.sql.gz; \
	 echo "wrote backups/postgres/pg_$$TS.sql.gz"

backup-ch:
	@mkdir -p backups/clickhouse
	@TS=$$(date -u +%Y%m%d_%H%M%S); \
	 NAME=daily_$$TS; \
	 docker compose exec -T clickhouse-backup clickhouse-backup create $$NAME > /dev/null; \
	 docker compose exec -T clickhouse-backup \
	   tar czf - -C /var/lib/clickhouse/backup $$NAME \
	   > backups/clickhouse/$$NAME.tar.gz; \
	 SIZE=$$(du -h backups/clickhouse/$$NAME.tar.gz | cut -f1); \
	 echo "wrote backups/clickhouse/$$NAME.tar.gz ($$SIZE)"

up:
	docker compose up -d
	@echo ""
	@echo "Services starting. Use 'make ps' to check status."
	@echo "Streamlit will be at http://localhost:8501 once healthy (~30-60s)."

down:
	docker compose down

restart:
	docker compose restart

rebuild:
	docker compose up -d --build

logs:
	docker compose logs -f --tail=50

ps:
	docker compose ps

smoke:
	@echo "==> django-ingest /healthz"
	@curl -s -o /tmp/pb-ingest-healthz.json -w "HTTP %{http_code}\n" http://localhost:8000/healthz || echo "unreachable"
	@cat /tmp/pb-ingest-healthz.json 2>/dev/null | python3 -m json.tool 2>/dev/null || true
	@echo ""
	@echo "==> django-query /healthz"
	@curl -s -o /tmp/pb-query-healthz.json -w "HTTP %{http_code}\n" http://localhost:8001/healthz || echo "unreachable"
	@cat /tmp/pb-query-healthz.json 2>/dev/null | python3 -m json.tool 2>/dev/null || true

clean:
	docker compose down -v
	@echo "Volumes removed. Next 'make up' will start with fresh state."

# Bootstrap a local venv with aiohttp for load_gen
.venv/bin/python:
	@command -v python3 >/dev/null 2>&1 || { echo "python3 required"; exit 1; }
	python3 -m venv .venv
	.venv/bin/pip install --quiet --upgrade pip
	.venv/bin/pip install --quiet aiohttp

load: .venv/bin/python
	.venv/bin/python tools/load_gen.py --rate 3500 --duration 30 --concurrency 300

load-quick: .venv/bin/python
	.venv/bin/python tools/load_gen.py --rate 1000 --duration 10 --concurrency 50

load-spread: .venv/bin/python
	.venv/bin/python tools/load_gen.py --rate 1000 --duration 50 --concurrency 50 --spread-days 30

# ── Realistic seeding ──────────────────────────────────────────────────
#
# seed-http-smoke : 10-minute HTTP run through django-ingest → kafka → writer
#                   → clickhouse. Proves the full pipeline end-to-end at
#                   ~3.5k req/s (~2M events).
# seed-bulk       : direct ClickHouse insert for the remaining 158M events
#                   across 200 days. Skips HTTP/Kafka for speed (~20 min).
# seed-real       : both in sequence. Full 160M dataset in ~30 min.
# seed-history-reset : bulk only, with ClickHouse TRUNCATE first.
#
# Override target size: EVENTS=40000000 make seed-bulk
seed-http-smoke: .venv/bin/python
	.venv/bin/python tools/load_gen.py --rate 3500 --duration 600 --concurrency 400 --spread-days 200

seed-bulk: .venv/bin/python
	@.venv/bin/python -c "import clickhouse_connect" 2>/dev/null || .venv/bin/pip install --quiet clickhouse-connect psycopg[binary]
	.venv/bin/python tools/bulk_seed.py --events $${EVENTS:-158000000} --days $${DAYS:-200}

seed-real: seed-http-smoke seed-bulk

seed-history: .venv/bin/python
	@.venv/bin/python -c "import clickhouse_connect" 2>/dev/null || .venv/bin/pip install --quiet clickhouse-connect psycopg[binary]
	.venv/bin/python tools/bulk_seed.py --events $${EVENTS:-40000000} --days $${DAYS:-200}

seed-history-reset: .venv/bin/python
	@.venv/bin/python -c "import clickhouse_connect" 2>/dev/null || .venv/bin/pip install --quiet clickhouse-connect psycopg[binary]
	.venv/bin/python tools/bulk_seed.py --events $${EVENTS:-40000000} --days $${DAYS:-200} --reset

migrate:
	docker compose exec django-query python manage.py migrate --noinput

ch-count:
	@docker compose exec clickhouse clickhouse-client \
		--user $${CLICKHOUSE_USER:-default} \
		--password $${CLICKHOUSE_PASSWORD:-ch_dev_password} \
		--database pb_analytics \
		--query "SELECT count(*) FROM events"

# ── Terraform (UAT) ────────────────────────────────────────────────────
#
# Wrappers around `terraform` so you don't have to remember which
# directory to cd into. Each target prints which command it's running
# so it's still obvious what's being executed.

INFRA_BOOTSTRAP := infra/bootstrap
INFRA_UAT       := infra/envs/uat

bootstrap-init:
	@echo "=> terraform init (bootstrap, local state)"
	cd $(INFRA_BOOTSTRAP) && terraform init -backend=false

bootstrap-apply:
	@echo "=> terraform apply (bootstrap)"
	cd $(INFRA_BOOTSTRAP) && terraform apply

uat-init:
	@echo "=> terraform init (uat)"
	cd $(INFRA_UAT) && terraform init

uat-plan:
	@echo "=> terraform plan (uat)"
	cd $(INFRA_UAT) && terraform plan

uat-apply:
	@echo "=> terraform apply (uat)"
	cd $(INFRA_UAT) && terraform apply

uat-output:
	cd $(INFRA_UAT) && terraform output

uat-destroy:
	@echo "=> terraform destroy (uat) — this will tear down ALL UAT infra"
	cd $(INFRA_UAT) && terraform destroy
