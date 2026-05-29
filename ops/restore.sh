#!/usr/bin/env bash
# Restore pb-analytics from a backup. Uses the clickhouse-backup CLI for
# ClickHouse (with native S3 download support), and a straight psql pipe
# for Postgres.
#
# Usage:
#   ops/restore.sh postgres   <local-file-or-s3-uri>
#   ops/restore.sh clickhouse <snapshot-name>
#
# Examples:
#   ops/restore.sh postgres backups/postgres/pg_20260418_020000.sql.gz
#   ops/restore.sh postgres s3://pb-analytics-backups-uat-sandbox/postgres/20260418_020000/pg_20260418_020000.sql.gz
#   ops/restore.sh clickhouse daily_20260418_020000
#
# DESTRUCTIVE — overwrites current database contents.
set -euo pipefail

cd "$(dirname "$0")/.."

TARGET="${1:-}"
SRC="${2:-}"

usage() {
    cat <<EOF
Restore pb-analytics from a backup.

Usage:
  $0 postgres   <local-file-or-s3-uri>
  $0 clickhouse <snapshot-name>

For ClickHouse, if the snapshot is not present locally, this script will
attempt to \`clickhouse-backup download\` it first (pulls from S3 when
REMOTE_STORAGE=s3 is configured in the sidecar).
EOF
}

if [[ -z "$TARGET" || -z "$SRC" ]]; then
    usage
    exit 1
fi

case "$TARGET" in
    postgres)
        TMP=""
        if [[ "$SRC" == s3://* ]]; then
            TMP=$(mktemp -t pb_pg_restore_XXXX.sql.gz)
            echo "[pg] downloading $SRC -> $TMP"
            if command -v aws >/dev/null 2>&1; then
                aws s3 cp "$SRC" "$TMP" --no-progress
            else
                echo "aws CLI not installed; cannot download from S3"
                exit 1
            fi
            SRC="$TMP"
        fi
        if [[ ! -f "$SRC" ]]; then
            echo "backup file not found: $SRC"
            exit 1
        fi
        echo "[pg] restoring from $SRC — DROPS and recreates the DB"
        docker compose exec -T postgres \
            psql -U "${POSTGRES_USER:-pb_user}" -d postgres \
            -c "DROP DATABASE IF EXISTS ${POSTGRES_DB:-pb_analytics}; CREATE DATABASE ${POSTGRES_DB:-pb_analytics};"
        gunzip < "$SRC" | docker compose exec -T postgres \
            psql -U "${POSTGRES_USER:-pb_user}" -d "${POSTGRES_DB:-pb_analytics}"
        [[ -n "$TMP" ]] && rm -f "$TMP"
        echo "[pg] restore complete"
        ;;
    clickhouse)
        NAME="$SRC"
        # If the snapshot isn't present locally, try downloading from S3.
        if ! docker compose exec -T clickhouse-backup \
                clickhouse-backup list local 2>/dev/null \
                | awk '{print $1}' | grep -qx "$NAME"; then
            echo "[ch] snapshot $NAME not local — attempting download"
            docker compose exec -T clickhouse-backup clickhouse-backup download "$NAME"
        fi
        echo "[ch] restoring snapshot $NAME"
        docker compose exec -T clickhouse-backup clickhouse-backup restore "$NAME"
        echo "[ch] restore complete"
        ;;
    *)
        usage
        exit 1
        ;;
esac
