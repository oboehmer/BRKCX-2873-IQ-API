output "netbox_url" {
  value = "https://${local.netbox_host}"
}

output "instance_id" {
  description = "Use with: aws ssm start-session --target <id>"
  value       = aws_instance.netbox.id
}

output "pipeline_role_arn" {
  description = "Set as the AWS_ROLE_ARN variable in the GitHub repository"
  value       = aws_iam_role.pipeline.arn
}

output "secret_names" {
  value = { for k, s in aws_secretsmanager_secret.demo : k => s.name }
}
