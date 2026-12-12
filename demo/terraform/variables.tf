variable "region" {
  description = "AWS region for the demo stack"
  type        = string
  default     = "eu-central-1"
}

variable "project" {
  description = "Name used for tags and resource names"
  type        = string
  default     = "brkcx-2873"
}

variable "ttl" {
  description = "Informational time-to-live tag (nothing destroys the stack automatically)"
  type        = string
  default     = "7d"
}

variable "instance_type" {
  description = "EC2 instance type for NetBox (netbox-docker needs about 4 GiB)"
  type        = string
  default     = "t3.medium"
}

variable "allowed_cidrs" {
  description = "CIDR blocks that may reach NetBox on 80/443. GitHub-hosted runners have no fixed range, so the default is open; the API needs a token."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "github_repo" {
  description = "GitHub repository (owner/name) whose Actions workflows may assume the pipeline role"
  type        = string
}

variable "budget_email" {
  description = "Address that receives the AWS Budget alert"
  type        = string
}

variable "budget_usd" {
  description = "Monthly cost threshold for the budget alert"
  type        = number
  default     = 5
}

variable "netbox_docker_ref" {
  description = "netbox-docker git tag (this pins the NetBox version)"
  type        = string
  default     = "5.1.2"
}

variable "compose_version" {
  description = "Docker Compose plugin version installed on the VM"
  type        = string
  default     = "v5.8.1"
}
