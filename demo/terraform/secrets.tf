# Secret containers only. Values are never in Terraform state:
#   iq-api-key:      put by scripts/put_iq_key.sh from your local .env
#   netbox-admin:    written by the VM at first boot (generated password and API token)
#   netbox-readonly: written by the seeding script (read-only token for the pipeline)
locals {
  secret_names = ["iq-api-key", "netbox-admin", "netbox-readonly"]
}

resource "aws_secretsmanager_secret" "demo" {
  for_each = toset(local.secret_names)

  name                    = "${var.project}/${each.key}"
  recovery_window_in_days = 0 # delete immediately on destroy so the stack can be recreated
}
