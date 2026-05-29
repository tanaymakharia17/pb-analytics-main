#!/usr/bin/env bash
# Nightly backup script for pb-analytics.
#
# Postgres → pg_dump → gzip → backups/postgres/ (+ optional S3 upload)
# ClickHouse → clickhouse-backup create → BACKUP_DIR (+ optional upload)
#
# S3 upload happens only when:
#   - For Postgres: $BACKUPS_BUCKET (or $S3_BUCKET) is set in this env
#   - For ClickHouse: REMOTE_STORAGE=s3 is set in the clickhouse-backup
#     sidecar (configured in docker-compose.prod.yml).
#
# Cron line on the EC2 (set up by user-data):
#   0 2 * * * cd /opt/pb-analytics && ops/backup.sh >> /var/log/pb-analytics-backup.log 2>&1
set -euo pipefail

cd "$(dirname "$0")/.."

RETENTION_DAYS="${RETENTION_DAYS:-14}"
TS="$(date -u +%Y%m%d_%H%M%S)"
PG_OUT="backups/postgres/pg_${TS}.sql.gz"
CH_TAG="daily_${TS}"

# Allow either of two variable names; prefer the Terraform-output one.
S3_BUCKET="${BACKUPS_BUCKET:-${S3_BUCKET:-}}"
AWS_REGION_VAL="${AWS_REGION:-ap-south-1}"

mkdir -p backups/postgres backups/clickhouse

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] backup starting"

# ── Postgres ────────────────────────────────────────────────────────────
echo "[pg] dumping to ${PG_OUT}"
docker compose exec -T postgres \
    pg_dump -U "${POSTGRES_USER:-pb_user}" -d "${POSTGRES_DB:-pb_analytics}" \
    | gzip -9 > "${PG_OUT}"
echo "[pg] wrote $(du -h "${PG_OUT}" | cut -f1)"

if [[ -n "$S3_BUCKET" ]]; then
    echo "[pg] uploading to s3://${S3_BUCKET}/postgres/${TS}/"
    if command -v aws >/dev/null 2>&1; then
        aws s3 cp "${PG_OUT}" "s3://${S3_BUCKET}/postgres/${TS}/" \
            --region "${AWS_REGION_VAL}" --no-progress
    else
        echo "[pg] WARNING: aws CLI not installed; skipping S3 upload"
    fi
fi

# ── ClickHouse ──────────────────────────────────────────────────────────
echo "[ch] creating snapshot ${CH_TAG}"
docker compose exec -T clickhouse-backup clickhouse-backup create "${CH_TAG}"

# Upload only when the sidecar has REMOTE_STORAGE configured.
if docker compose exec -T clickhouse-backup printenv REMOTE_STORAGE 2>/dev/null | grep -qi s3; then
    echo "[ch] uploading ${CH_TAG} to S3"
    docker compose exec -T clickhouse-backup clickhouse-backup upload "${CH_TAG}"
fi

# ── Retention ──────────────────────────────────────────────────────────
# Postgres: filename-sorted; delete everything older than the most-recent N.
PG_TO_KEEP="$((RETENTION_DAYS))"
echo "[pg] retention: keeping ${PG_TO_KEEP} most recent local dumps"
# shellcheck disable=SC2012
ls -1t backups/postgres/pg_*.sql.gz 2>/dev/null \
    | tail -n +"$((PG_TO_KEEP + 1))" \
    | xargs -r rm -- || true

echo "[ch] retention: keeping ${RETENTION_DAYS} most recent local snapshots"
docker compose exec -T clickhouse-backup sh -c "
    clickhouse-backup list local 2>/dev/null \
        | awk '{print \$1}' \
        | sort -r \
        | tail -n +$((RETENTION_DAYS + 1)) \
        | xargs -r -n1 clickhouse-backup delete local
" || true

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] backup complete"
