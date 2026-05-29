variable "name_prefix" {
  description = "Prefix for resource names, e.g., 'pb-analytics-uat'."
  type        = string
}

variable "env_name" {
  description = "Environment name (uat, prod). Used as the image tag if image_tag is not set, and inside the user-data for logging."
  type        = string
}

variable "aws_region" {
  description = "Region this is deployed in. The user-data passes this to the AWS CLI."
  type        = string
}

variable "instance_type" {
  description = "EC2 instance type."
  type        = string
  default     = "t3.medium"
}

variable "availability_zone" {
  description = "AZ — must match the subnet's AZ."
  type        = string
}

variable "subnet_id" {
  description = "Public subnet ID from the network module."
  type        = string
}

variable "security_group_id" {
  description = "Security group ID from the network module."
  type        = string
}

variable "data_volume_gb" {
  description = "Size of the EBS data volume in GB. ClickHouse + Kafka + Postgres + Redis all share this."
  type        = number
  default     = 50
}

variable "key_name" {
  description = "EC2 key pair name for SSH. Optional — SSM Session Manager works without a key."
  type        = string
  default     = null
}

variable "image_tag" {
  description = "GHCR image tag to pull (e.g., 'uat' or 'main'). The compose file references ghcr.io/pagarbook/pb-analytics-*:<image_tag>."
  type        = string
  default     = "uat"
}

variable "ghcr_pat_arn" {
  description = "ARN of the Secrets Manager secret holding the GitHub PAT for docker login."
  type        = string
}

variable "app_env_arn" {
  description = "ARN of the Secrets Manager secret holding the compose .env contents."
  type        = string
}

variable "secrets_read_policy_arn" {
  description = "ARN of the policy granting read access to both secrets (from secrets module)."
  type        = string
}

variable "backup_rw_policy_arn" {
  description = "ARN of the policy granting read/write to the backups bucket (from backups-s3 module)."
  type        = string
}

variable "backups_bucket" {
  description = "Name of the S3 backups bucket. Passed to clickhouse-backup at runtime."
  type        = string
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}
