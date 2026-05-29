# bootstrap

Provisions the Terraform state backend: an S3 bucket for `.tfstate` and a
DynamoDB table for state locking. Run this **first** in a brand-new AWS
account. Once it exists, every other directory (`envs/uat`, future
`envs/prod`) uses an S3 backend pointing at this bucket.

## How to run

```bash
cd infra/bootstrap

# Edit terraform.tfvars (or pass -var) — minimally:
#   state_bucket_name = "pb-analytics-tfstate-sandbox"

# Local state for bootstrap only (chicken-and-egg: we're creating the
# remote backend, so it can't be used yet)
terraform init -backend=false

terraform plan
terraform apply
```

Outputs the bucket and table names. Drop those into every env's `backend.tf`.

## State of THIS bootstrap directory

Local `terraform.tfstate` lives next to `main.tf`. It only tracks the bucket
and lock table — small, low-churn. Commit it to git? No: it's a sandboxed
account artefact. Tag it instead and keep a backup in a secure share.

Once bootstrap is done, this directory is rarely touched again.
