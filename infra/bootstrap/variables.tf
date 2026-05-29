variable "aws_region" {
  description = "AWS region the state backend lives in. Should match the region of the actual workload to avoid cross-region calls."
  type        = string
  default     = "ap-south-1"
}

variable "state_bucket_name" {
  description = "Globally unique S3 bucket name for Terraform state. Include the account name to avoid collisions across accounts."
  type        = string
  # Example: "pb-analytics-tfstate-sandbox" or "pb-analytics-tfstate-prod"
}

variable "lock_table_name" {
  description = "DynamoDB table name for state locking."
  type        = string
  default     = "pb-analytics-tflock"
}
