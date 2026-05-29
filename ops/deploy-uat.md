# Deploy pb-analytics to UAT

End-to-end runbook for bringing up the UAT environment from scratch. Run
this once per AWS account. After it's live, day-to-day deploys are just
`git push origin uat`.

## Prerequisites

- AWS credentials for the target account in your shell (`aws sts get-caller-identity` works).
- `terraform` ≥ 1.6 installed.
- `gh` CLI authenticated against `pagarbook` org with `read:packages` PAT
  generated (the one we'll store as the GHCR secret).
- One email address ready to receive CloudWatch alarms.

## Phase 1 — State backend (one-time per account)

The state backend stores `terraform.tfstate` in S3 with locking via DynamoDB.
Run this **once** per AWS account. It can't be re-run idempotently if the
bucket name collides (S3 bucket names are global).

```bash
cd infra/bootstrap

# Pick a unique state bucket name. Include the account name so it can't
# collide with other accounts.
cat > terraform.tfvars <<EOF
aws_region        = "ap-south-1"
state_bucket_name = "pb-analytics-tfstate-sandbox"   # or -devops, -prod
lock_table_name   = "pb-analytics-tflock"
EOF

make bootstrap-init
make bootstrap-apply

# Save the outputs — you'll need the bucket name in Phase 2.
terraform output
```

## Phase 2 — UAT infrastructure

```bash
# 1. Point the UAT env at the state bucket from Phase 1.
$EDITOR infra/envs/uat/backend.tf
# Replace pb-analytics-tfstate-CHANGE_ME with the real bucket name.

# 2. Set env-specific values.
cp infra/envs/uat/terraform.tfvars.example infra/envs/uat/terraform.tfvars
$EDITOR infra/envs/uat/terraform.tfvars
# Key things to set:
#   account_short       — short tag for the bucket name suffix
#   allowed_http_cidrs  — your VPN range; empty = no inbound HTTP
#   key_name            — optional EC2 key pair name
#   alert_emails        — list of email addresses

# 3. Provision.
make uat-init
make uat-plan       # review carefully — this is the first real apply
make uat-apply

# 4. Read the outputs.
make uat-output
```

You should now have an EC2 with a public IP, an S3 backups bucket, two
empty Secrets Manager entries, and three CloudWatch alarms wired to an
SNS topic. The EC2 user-data is running but will fail at the "docker
login to GHCR" step because the secrets are empty.

## Phase 3 — Populate the secrets

```bash
# 1. GHCR PAT — a GitHub PAT with read:packages scope.
GHCR_PAT="ghp_..."   # generate at https://github.com/settings/tokens
aws secretsmanager put-secret-value \
  --secret-id pb-analytics-uat/ghcr-pat \
  --secret-string "$GHCR_PAT"

# 2. Application .env — full contents of the compose .env.
#    Use the template at uat_pb_analytics.env.example as a starting point.
cp uat_pb_analytics.env.example /tmp/uat.env
$EDITOR /tmp/uat.env   # generate Django SECRET_KEY, set passwords, etc.

aws secretsmanager put-secret-value \
  --secret-id pb-analytics-uat/app-env \
  --secret-string file:///tmp/uat.env

rm /tmp/uat.env
```

## Phase 4 — Trigger user-data re-run

The EC2 user-data ran once on boot. To re-run it after populating secrets:

```bash
INSTANCE_ID=$(cd infra/envs/uat && terraform output -raw instance_id)
aws ec2 reboot-instances --instance-ids "$INSTANCE_ID"
```

Wait ~2 minutes for the instance to reboot and the user-data to re-run.

## Phase 5 — Verify

```bash
PUBLIC_IP=$(cd infra/envs/uat && terraform output -raw public_ip)

# Health checks (replace the IP)
curl http://$PUBLIC_IP:8000/healthz | jq .
curl http://$PUBLIC_IP:8001/healthz | jq .
curl http://$PUBLIC_IP:8501/_stcore/health
```

If any of those fail, SSM into the box and check container status:

```bash
aws ssm start-session --target "$INSTANCE_ID"

# inside the session:
sudo -i
cd /opt/pb-analytics
docker compose ps
docker compose logs --tail=100 <service>
tail -f /var/log/pb-analytics-refresh.log
```

## Phase 6 — Confirm CloudWatch alarms (email subscription)

The SNS subscription requires email confirmation. Check your inbox for an
"AWS Notification - Subscription Confirmation" email and click the link.
After confirmation, alarms will email you when they fire.

To test the email path: temporarily set a low CPU threshold on the
`-cpu-high` alarm via the AWS console, induce CPU load on the EC2,
confirm an email arrives, then revert the threshold.

## Phase 7 — Backup drill

Once data exists in ClickHouse, run a manual backup and a restore to
confirm the S3 wiring works:

```bash
# Inside an SSM session on the EC2:
docker compose exec clickhouse-backup clickhouse-backup create_remote uat-test-001
docker compose exec clickhouse-backup clickhouse-backup list remote
```

Look for `uat-test-001` in the listing.

For a full restore drill, see `ops/restore.sh` — that script restores
ClickHouse from a local tar. The S3 variant is `clickhouse-backup
restore_remote <backup-name>`.

## Day-to-day deploys (after UAT is live)

```bash
git checkout uat
git merge main              # or whatever you want to ship
git push origin uat
```

GitHub Actions builds and pushes `ghcr.io/pagarbook/pb-analytics-*:uat`.
Within 60 seconds the refresher cron on the EC2 pulls the new images and
re-runs `docker compose up -d`. No terraform involved.

To trigger an image rebuild without a code change: use workflow_dispatch
in the Actions tab and pick the `uat` branch.

## Tearing down

```bash
make uat-destroy
```

This removes the EC2, VPC, EBS, EIP, IAM role, alarms, and SNS topic.
The S3 backups bucket persists if non-empty (`force_destroy = false` in
the module). To fully delete: empty the bucket manually then re-run
destroy.
