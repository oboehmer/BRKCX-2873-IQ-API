terraform {
  required_version = ">= 1.6"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = var.region

  # AWS credentials come from the environment (AWS_PROFILE, SSO); nothing is stored in this repo.
  default_tags {
    tags = {
      project = var.project
      ttl     = var.ttl
      managed = "terraform"
    }
  }
}
