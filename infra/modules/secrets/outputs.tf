output "ghcr_pat_arn" {
  value = aws_secretsmanager_secret.ghcr_pat.arn
}

output "app_env_arn" {
  value = aws_secretsmanager_secret.app_env.arn
}

output "read_policy_arn" {
  description = "ARN of the policy granting read access to both secrets. Attach to EC2 instance profile."
  value       = aws_iam_policy.secrets_read.arn
}
