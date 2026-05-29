output "bucket_name" {
  value = aws_s3_bucket.backups.id
}

output "bucket_arn" {
  value = aws_s3_bucket.backups.arn
}

output "rw_policy_arn" {
  description = "ARN of the IAM policy granting read/write to this bucket. Attach to EC2 instance profile."
  value       = aws_iam_policy.backup_access.arn
}
