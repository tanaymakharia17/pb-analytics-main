# envs/uat

UAT environment for pb-analytics. One EC2, one EBS volume, one public IP,
one S3 backups bucket, two Secrets Manager entries.

## Pre-requisites

1. `infra/bootstrap` has been applied in the target AWS account. You know
   the state bucket name.
2. You have AWS credentials in your shell for that account.

## First-time apply

```bash
cd infra/envs/uat

# 1. Point backend at the right state bucket.
#    Edit backend.tf — change pb-analytics-tfstate-CHANGE_ME to the
#    actual bucket name from bootstrap.

# 2. Set your env-specific values.
cp terraform.tfvars.example terraform.tfvars
$EDITOR terraform.tfvars

# 3. Init + apply.
terraform init
terraform plan
terraform apply
```

`terraform apply` outputs the public IP, instance ID, and Secrets Manager
ARNs. The EC2 user-data will fail until both secrets are populated, so do
that next.

## Populate the secrets (one-time)

```bash
# GHCR PAT — a GitHub personal access token with read:packages.
aws secretsmanager put-secret-value \
  --secret-id pb-analytics-uat/ghcr-pat \
  --secret-string "$GH_PAT"

# Application .env — the full contents of docker-compose .env.
aws secretsmanager put-secret-value \
  --secret-id pb-analytics-uat/app-env \
  --secret-string file://uat.env
```

A sample `uat.env` lives at the repo root as `uat_pb_analytics.env.example`.

If the EC2 is already up and these were missing at boot, just reboot the
instance and the user-data will retry.

## Day-to-day deploys

Once the env is alive:

1. Push to the `uat` branch in `pagarbook/pb-analytics`.
2. GitHub Actions builds and pushes `ghcr.io/pagarbook/pb-analytics-*:uat`.
3. The refresher cron on the EC2 (runs every 60s) pulls the new images
   and re-applies docker compose.

No Terraform involved. Terraform only re-runs when infrastructure changes
(instance type, disk size, security group rules, etc.).

## Tearing down

```bash
terraform destroy
```

Empties Secrets Manager (after their 7-day recovery window) and removes
the EC2, VPC, EBS, EIP, and IAM role. The backups S3 bucket persists if
it has objects, which is intentional — `force_destroy = false`. Empty
the bucket manually if you actually want it gone.
