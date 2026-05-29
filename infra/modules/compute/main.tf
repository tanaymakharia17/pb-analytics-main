# EC2 instance running the full pb-analytics stack as docker compose.
#
# User-data bootstraps everything on first boot: installs docker, fetches
# secrets, pulls images from GHCR, and starts the compose stack. A small
# refresher cron (every 60s) pulls newer image tags and re-applies the
# compose so deploys are as simple as pushing a branch.

terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

# Pick the latest Amazon Linux 2023 AMI for the region.
data "aws_ami" "al2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023*-x86_64"]
  }
}

# Instance profile — attaches the secrets-read and backup-rw policies to
# the EC2 so the user-data and clickhouse-backup can use them without
# any static credentials.
resource "aws_iam_role" "instance" {
  name = "${var.name_prefix}-ec2"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action = "sts:AssumeRole"
    }]
  })

  tags = var.tags
}

resource "aws_iam_role_policy_attachment" "secrets_read" {
  role       = aws_iam_role.instance.name
  policy_arn = var.secrets_read_policy_arn
}

resource "aws_iam_role_policy_attachment" "backup_rw" {
  role       = aws_iam_role.instance.name
  policy_arn = var.backup_rw_policy_arn
}

# CloudWatch agent permissions — for sending logs and basic metrics.
resource "aws_iam_role_policy_attachment" "cloudwatch" {
  role       = aws_iam_role.instance.name
  policy_arn = "arn:aws:iam::aws:policy/CloudWatchAgentServerPolicy"
}

# SSM permissions — for getting into the box without managing SSH keys.
resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.instance.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "instance" {
  name = "${var.name_prefix}-ec2"
  role = aws_iam_role.instance.name
}

# Separate EBS volume for docker data — so we can resize / snapshot the
# data drive independently of the root volume.
resource "aws_ebs_volume" "data" {
  availability_zone = var.availability_zone
  size              = var.data_volume_gb
  type              = "gp3"
  encrypted         = true

  tags = merge(var.tags, { Name = "${var.name_prefix}-data" })
}

resource "aws_instance" "this" {
  ami                    = data.aws_ami.al2023.id
  instance_type          = var.instance_type
  subnet_id              = var.subnet_id
  vpc_security_group_ids = [var.security_group_id]
  iam_instance_profile   = aws_iam_instance_profile.instance.name
  availability_zone      = var.availability_zone
  key_name               = var.key_name

  root_block_device {
    volume_type = "gp3"
    volume_size = 30
    encrypted   = true
  }

  user_data = templatefile("${path.module}/user-data.sh.tpl", {
    aws_region        = var.aws_region
    env_name          = var.env_name
    image_tag         = var.image_tag
    ghcr_pat_arn      = var.ghcr_pat_arn
    app_env_arn       = var.app_env_arn
    backups_bucket    = var.backups_bucket
    data_device       = "/dev/sdf"
  })

  tags = merge(var.tags, { Name = "${var.name_prefix}-app" })

  lifecycle {
    ignore_changes = [
      # Don't recreate just because the AMI got a new patch version. To
      # roll forward, run `terraform taint aws_instance.this` deliberately.
      ami,
      user_data,
    ]
  }
}

resource "aws_volume_attachment" "data" {
  device_name = "/dev/sdf"
  volume_id   = aws_ebs_volume.data.id
  instance_id = aws_instance.this.id
}

# Stable public IP — so DNS records don't break on every reboot.
resource "aws_eip" "this" {
  instance = aws_instance.this.id
  domain   = "vpc"
  tags     = merge(var.tags, { Name = "${var.name_prefix}-eip" })
}
