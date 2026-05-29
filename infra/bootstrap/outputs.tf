output "state_bucket" {
  description = "Name of the S3 bucket holding Terraform state. Reference this from every other env's backend.tf."
  value       = aws_s3_bucket.tfstate.id
}

output "lock_table" {
  description = "DynamoDB table for state locking. Reference this from every env's backend.tf."
  value       = aws_dynamodb_table.tflock.id
}
