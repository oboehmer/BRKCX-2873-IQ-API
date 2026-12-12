data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

# Allocated first so its address can go into the TLS host name (<ip>.sslip.io)
resource "aws_eip" "netbox" {
  domain = "vpc"
  tags   = { Name = "${var.project}-netbox" }
}

locals {
  netbox_host = "${replace(aws_eip.netbox.public_ip, ".", "-")}.sslip.io"
}

data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "netbox_vm" {
  name               = "${var.project}-netbox-vm"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
}

resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.netbox_vm.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_iam_policy_document" "vm_secrets" {
  statement {
    actions   = ["secretsmanager:PutSecretValue", "secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.demo["netbox-admin"].arn]
  }
}

resource "aws_iam_role_policy" "vm_secrets" {
  name   = "netbox-admin-secret"
  role   = aws_iam_role.netbox_vm.id
  policy = data.aws_iam_policy_document.vm_secrets.json
}

resource "aws_iam_instance_profile" "netbox_vm" {
  name = "${var.project}-netbox-vm"
  role = aws_iam_role.netbox_vm.name
}

resource "aws_instance" "netbox" {
  ami                    = data.aws_ssm_parameter.al2023.value
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.netbox.id]
  iam_instance_profile   = aws_iam_instance_profile.netbox_vm.name

  metadata_options {
    http_tokens = "required" # IMDSv2 only
  }

  root_block_device {
    volume_size = 30
    volume_type = "gp3"
    encrypted   = true
  }

  user_data = templatefile("${path.module}/user_data.sh.tftpl", {
    region            = var.region
    netbox_host       = local.netbox_host
    netbox_docker_ref = var.netbox_docker_ref
    compose_version   = var.compose_version
    admin_secret_id   = aws_secretsmanager_secret.demo["netbox-admin"].name
  })
  user_data_replace_on_change = true

  tags = { Name = "${var.project}-netbox" }
}

resource "aws_eip_association" "netbox" {
  instance_id   = aws_instance.netbox.id
  allocation_id = aws_eip.netbox.id
}
