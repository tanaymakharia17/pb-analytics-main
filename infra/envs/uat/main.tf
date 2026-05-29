# UAT environment for pb-analytics.
#
# Single-EC2 appliance: VPC + public subnet + one EC2 running the full
# docker compose stack. State lives in the S3 bucket created by
# infra/bootstrap.

terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project   = "pb-analytics"
      ManagedBy = "Terraform"
      Env       = "uat"
    }
  }
}

locals {
  name_prefix = "pb-analytics-${var.env_name}"

  tags = {
    Project   = "pb-analytics"
    Env       = var.env_name
    ManagedBy = "Terraform"
  }
}

module "network" {
  source = "../../modules/network"

  name_prefix        = local.name_prefix
  vpc_cidr           = var.vpc_cidr
  public_subnet_cidr = var.public_subnet_cidr
  availability_zone  = var.availability_zone
  allowed_ssh_cidrs  = var.allowed_ssh_cidrs
  allowed_http_cidrs = var.allowed_http_cidrs
  tags               = local.tags
}

module "backups" {
  source = "../../modules/backups-s3"

  bucket_name     = "pb-analytics-backups-${var.env_name}-${var.account_short}"
  expiration_days = 180
  tags            = local.tags
}

module "secrets" {
  source = "../../modules/secrets"

  name_prefix = local.name_prefix
  tags        = local.tags
}

module "compute" {
  source = "../../modules/compute"

  name_prefix             = local.name_prefix
  env_name                = var.env_name
  aws_region              = var.aws_region
  instance_type           = var.instance_type
  availability_zone       = var.availability_zone
  subnet_id               = module.network.public_subnet_id
  security_group_id       = module.network.app_security_group_id
  data_volume_gb          = var.data_volume_gb
  key_name                = var.key_name
  image_tag               = var.image_tag
  ghcr_pat_arn            = module.secrets.ghcr_pat_arn
  app_env_arn             = module.secrets.app_env_arn
  secrets_read_policy_arn = module.secrets.read_policy_arn
  backup_rw_policy_arn    = module.backups.rw_policy_arn
  backups_bucket          = module.backups.bucket_name
  tags                    = local.tags
}

module "alarms" {
  source = "../../modules/alarms"

  name_prefix  = local.name_prefix
  instance_id  = module.compute.instance_id
  alert_emails = var.alert_emails
  tags         = local.tags
}
