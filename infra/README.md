# infra

Terraform for pb_analytics. **Skeleton — no `terraform apply` yet.** Account
access is still being arranged with devops.

## Why Terraform

The pb_analytics service is intended to live for a while. Encoding the
infrastructure as code lets us rebuild from scratch, version every change
in git, and move between AWS accounts (sandbox → devops) with a one-line
variable swap.

## Layout

```
infra/
├── bootstrap/              One-time setup: S3 bucket + DynamoDB lock table
│                           for Terraform state. Apply this FIRST, in its own
│                           directory, before anything else.
│
├── modules/
│   ├── network/            VPC + public subnet + Internet Gateway + base
│   │                       security groups.
│   │
│   ├── compute/            EC2 instance + EBS volume + user-data script
│   │                       that installs docker, fetches secrets, and
│   │                       runs docker compose against GHCR images.
│   │
│   ├── backups-s3/         S3 bucket + lifecycle for ClickHouse backups,
│   │                       plus an IAM role the EC2 can assume.
│   │
│   └── secrets/            Secrets Manager entries (GHCR PAT, app secrets,
│                           database passwords). Generated, never committed.
│
└── envs/
    └── uat/                Wires the modules together for the UAT env.
                            Other environments (prod, qa later) will follow
                            the same shape.
```

## Sequence for first-time apply

```
1. Bootstrap state backend
   cd infra/bootstrap
   terraform init -backend=false      # local state for bootstrap only
   terraform apply

   → Creates the S3 bucket and DynamoDB table used by everything else.

2. Provision UAT
   cd infra/envs/uat
   cp terraform.tfvars.example terraform.tfvars
   # edit terraform.tfvars with real values
   terraform init                     # uses S3 backend from step 1
   terraform apply

   → Creates VPC, EC2, EBS, backup S3 bucket, secrets, and outputs the
     public IP. The EC2 user-data brings up docker compose from GHCR
     images.
```

## Account-agnostic by design

Every account-specific value is a variable. To move from the sandbox account
to the devops AWS account, you change `terraform.tfvars` and re-run
`terraform apply`. No `.tf` file edits required.

## What lives outside Terraform

- **Docker images**: built by `.github/workflows/docker-build.yml` and pushed
  to `ghcr.io/pagarbook/pb-analytics-*`. Terraform never touches images.
- **Application code**: this repo, deployed via image tags.
- **DNS records on bookmypagar.com**: managed by devops in their Route53
  hosted zone (until we get delegation).
- **GHCR PAT for image pulls**: created by hand, stored in Secrets Manager.

## Budget

UAT-only target: **~$40-60/mo** on a single `t3.medium` EC2 with a 50GB
EBS gp3 volume, plus negligible S3 + Secrets Manager costs.
