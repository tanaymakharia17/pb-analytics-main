output "instance_id" {
  value = aws_instance.this.id
}

output "public_ip" {
  description = "Elastic IP — stable across reboots."
  value       = aws_eip.this.public_ip
}

output "iam_role_name" {
  value = aws_iam_role.instance.name
}
