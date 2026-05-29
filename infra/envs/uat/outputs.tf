output "public_ip" {
  description = "Public IP of the UAT EC2. Streamlit at http://<ip>:8501, ingest at :8000, query at :8001."
  value       = module.compute.public_ip
}

output "instance_id" {
  value = module.compute.instance_id
}

output "vpc_id" {
  value = module.network.vpc_id
}

output "backups_bucket" {
  value = module.backups.bucket_name
}

output "ghcr_pat_secret_arn" {
  description = "Populate this secret before the EC2 boots, otherwise the user-data will fail at the docker login step."
  value       = module.secrets.ghcr_pat_arn
}

output "app_env_secret_arn" {
  description = "Populate with the contents of the production .env file."
  value       = module.secrets.app_env_arn
}

output "alerts_topic_arn" {
  description = "SNS topic for CloudWatch alarms. Subscribe more endpoints (PagerDuty, Slack) by hand if needed."
  value       = module.alarms.topic_arn
}
