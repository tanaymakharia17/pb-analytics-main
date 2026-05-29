# Secrets Manager entries used by the EC2 user-data on first boot.
#
# Secrets are CREATED EMPTY by Terraform. You must populate them by hand
# (via the AWS console or `aws secretsmanager put-secret-value`) before
# the EC2 can come up. Terraform never holds the actual secret values —
# that would mean committing them to state.

terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

# GHCR pull token — a GitHub PAT with `read:packages`. The user-data uses
# this to `docker login ghcr.io` so it can pull the private pb-analytics images.
resource "aws_secretsmanager_secret" "ghcr_pat" {
  name                    = "${var.name_prefix}/ghcr-pat"
  description             = "GitHub PAT with read:packages for pulling pb-analytics images from GHCR."
  recovery_window_in_days = 7

  tags = var.tags
}

# Application secrets — the docker-compose .env contents. One blob so the
# user-data can fetch and write it atomically.
resource "aws_secretsmanager_secret" "app_env" {
  name                    = "${var.name_prefix}/app-env"
  description             = "docker-compose .env contents (DB passwords, Django SECRET_KEY, etc.) for pb-analytics."
  recovery_window_in_days = 7

  tags = var.tags
}

# IAM policy that lets the EC2 read these specific secrets and nothing else.
data "aws_iam_policy_document" "secrets_read" {
  statement {
    actions = [
      "secretsmanager:GetSecretValue",
      "secretsmanager:DescribeSecret",
    ]
    resources = [
      aws_secretsmanager_secret.ghcr_pat.arn,
      aws_secretsmanager_secret.app_env.arn,
    ]
  }
}

resource "aws_iam_policy" "secrets_read" {
  name        = "${var.name_prefix}-secrets-read"
  description = "Read pb-analytics secrets from Secrets Manager."
  policy      = data.aws_iam_policy_document.secrets_read.json
}
