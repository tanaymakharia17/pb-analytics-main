#!/bin/bash
# pb-analytics EC2 bootstrap.
#
# Runs on first boot AND is re-runnable: every step guards itself with an
# existence check so a manual re-execution (or future re-run after a fix)
# is idempotent. Secrets are read with `set +x` so they never echo to the
# cloud-init log.
#
# Variables interpolated by Terraform's templatefile():
#   aws_region     - region for AWS CLI calls
#   env_name       - "uat" | "prod" etc.
#   image_tag      - GHCR image tag to pull, e.g., "uat"
#   ghcr_pat_arn   - Secrets Manager ARN with GitHub PAT
#   app_env_arn    - Secrets Manager ARN with compose .env contents
#   backups_bucket - S3 bucket for clickhouse-backup
#   data_device    - block device for the data volume, e.g., /dev/sdf

# IMPORTANT: NO `-x` here. We re-enable it selectively for non-secret
# sections. cloud-init-output.log on AL2023 is world-readable, so a
# leaked secret stays leaked.
set -euo pipefail

log() { echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] pb-analytics: $1"; }

log "bootstrap starting"

# ─── Tooling ──────────────────────────────────────────────────────────
log "installing tooling"
dnf -y update
dnf -y install docker git jq awscli amazon-cloudwatch-agent

systemctl enable --now docker
usermod -aG docker ec2-user

if [ ! -x /usr/local/lib/docker/cli-plugins/docker-compose ]; then
    log "installing docker-compose plugin"
    mkdir -p /usr/local/lib/docker/cli-plugins
    curl -fsSL \
      "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64" \
      -o /usr/local/lib/docker/cli-plugins/docker-compose
    chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
fi

# ─── Data volume ──────────────────────────────────────────────────────
# Format the attached EBS data volume on first boot; mount at
# /var/lib/docker so all container state lives on it.
if ! blkid ${data_device} >/dev/null 2>&1; then
    log "formatting ${data_device}"
    mkfs.ext4 -L pb-data ${data_device}
fi
mkdir -p /var/lib/docker

# fstab entry — only append once. Re-runs must not duplicate the line.
if ! grep -q '^LABEL=pb-data ' /etc/fstab; then
    log "adding /var/lib/docker mount to fstab"
    echo "LABEL=pb-data /var/lib/docker ext4 defaults,nofail 0 2" >> /etc/fstab
fi
if ! mountpoint -q /var/lib/docker; then
    mount -a
    systemctl restart docker
fi

# ─── Application directory ────────────────────────────────────────────
mkdir -p /opt/pb-analytics
# The disk-fallback queue lives under /opt/pb-analytics/queue. The
# django-ingest container runs as uid 1001 (see api/Dockerfile), so the
# host dir must be writable by that uid.
mkdir -p /opt/pb-analytics/queue/django-ingest
chown -R 1001:1001 /opt/pb-analytics/queue

# ─── Fetch secrets (NO -x in this block) ──────────────────────────────
log "fetching secrets"
# Subshell with explicit `set +x` so even if the parent ever turns on
# tracing, nothing in here echoes to logs.
(
    set +x
    GHCR_PAT=$(aws secretsmanager get-secret-value \
        --region "${aws_region}" \
        --secret-id "${ghcr_pat_arn}" \
        --query SecretString --output text)

    aws secretsmanager get-secret-value \
        --region "${aws_region}" \
        --secret-id "${app_env_arn}" \
        --query SecretString --output text > /opt/pb-analytics/.env
    chmod 600 /opt/pb-analytics/.env

    # Append values that come from the EC2 environment itself (so the
    # secret in Secrets Manager holds ONLY actual secrets, not infra config).
    {
        echo ""
        echo "# --- Infrastructure-provided values, appended by user-data ---"
        echo "IMAGE_TAG=${image_tag}"
        echo "BACKUPS_BUCKET=${backups_bucket}"
        echo "ENV_NAME=${env_name}"
        echo "AWS_REGION=${aws_region}"
    } >> /opt/pb-analytics/.env

    # docker login — stdin avoids the PAT showing up in `ps`.
    echo "$GHCR_PAT" | docker login ghcr.io \
        -u "pb-analytics-deploy" --password-stdin >/dev/null 2>&1 || true
    unset GHCR_PAT
)

# ─── Application repo ─────────────────────────────────────────────────
# Cloned shallow because we only need the latest main for the compose
# file and clickhouse init.sql. Guard against re-clone if the dir exists.
if [ -d /opt/pb-analytics/repo/.git ]; then
    log "updating existing repo clone"
    (cd /opt/pb-analytics/repo && git fetch --depth 1 origin main && git reset --hard origin/main)
else
    log "cloning repo"
    git clone --depth 1 https://github.com/pagarbook/pb-analytics.git /opt/pb-analytics/repo
fi

cp /opt/pb-analytics/repo/docker-compose.prod.yml /opt/pb-analytics/docker-compose.yml

# ─── First boot up ────────────────────────────────────────────────────
log "starting docker compose"
cd /opt/pb-analytics
docker compose pull
docker compose up -d

# ─── Refresher cron (every 1 min) ─────────────────────────────────────
# This is the deploy loop — `git reset --hard` + `docker compose pull` +
# `up -d`. There is intentionally no automatic rollback. A bad image
# pinned in main will be re-pulled on every cycle until someone reverts.
cat > /usr/local/bin/pb-analytics-refresh.sh <<'REFRESH'
#!/bin/bash
set -euo pipefail
cd /opt/pb-analytics/repo
git fetch --depth 1 origin main && git reset --hard origin/main
cp /opt/pb-analytics/repo/docker-compose.prod.yml /opt/pb-analytics/docker-compose.yml
cd /opt/pb-analytics
docker compose pull --quiet
docker compose up -d --remove-orphans
docker system prune --force --filter "until=24h" >/dev/null 2>&1 || true
REFRESH
chmod +x /usr/local/bin/pb-analytics-refresh.sh

cat > /etc/cron.d/pb-analytics-refresh <<CRON
* * * * * root /usr/local/bin/pb-analytics-refresh.sh >> /var/log/pb-analytics-refresh.log 2>&1
CRON
chmod 644 /etc/cron.d/pb-analytics-refresh

# ─── Backup cron (daily at 02:00 UTC) ─────────────────────────────────
# Calls ops/backup.sh which dumps Postgres + ClickHouse and uploads to S3.
cat > /usr/local/bin/pb-analytics-backup.sh <<'BACKUP'
#!/bin/bash
set -euo pipefail
cd /opt/pb-analytics/repo
# shellcheck disable=SC1091
set -a; . /opt/pb-analytics/.env; set +a
exec ops/backup.sh
BACKUP
chmod +x /usr/local/bin/pb-analytics-backup.sh

cat > /etc/cron.d/pb-analytics-backup <<CRON
0 2 * * * root /usr/local/bin/pb-analytics-backup.sh >> /var/log/pb-analytics-backup.log 2>&1
CRON
chmod 644 /etc/cron.d/pb-analytics-backup

# ─── Log rotation for the cron output ─────────────────────────────────
cat > /etc/logrotate.d/pb-analytics <<'LOGROTATE'
/var/log/pb-analytics-*.log {
    daily
    rotate 14
    compress
    delaycompress
    missingok
    notifempty
    copytruncate
}
LOGROTATE
chmod 644 /etc/logrotate.d/pb-analytics

log "bootstrap complete"
