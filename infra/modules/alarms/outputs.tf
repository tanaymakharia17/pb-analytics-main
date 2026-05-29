output "topic_arn" {
  description = "SNS topic ARN. Future modules can publish to this for more alerts."
  value       = aws_sns_topic.alerts.arn
}
