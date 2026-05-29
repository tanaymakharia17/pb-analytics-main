variable "aws_region" {
  description = "AWS region. Should match the bootstrap state bucket's region."
  type        = string
  default     = "ap-south-1"
}

variable "account_short" {
  description = "Short identifier baked into S3 bucket names to avoid global collisions across accounts. e.g., 'sandbox' or 'devops'."
  type        = string
}

variable "env_name" {
  description = "Environment name. Used in all resource names and the image tag default."
  type        = string
  default     = "uat"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC."
  type        = string
  default     = "10.20.0.0/16"
}

variable "public_subnet_cidr" {
  description = "CIDR block for the public subnet."
  type        = string
  default     = "10.20.1.0/24"
}

variable "availability_zone" {
  description = "AZ for the subnet and EC2."
  type        = string
  default     = "ap-south-1a"
}

variable "allowed_ssh_cidrs" {
  description = "CIDR blocks allowed SSH access. Use your VPN range; leave empty if relying on SSM Session Manager only."
  type        = list(string)
  default     = []
}

variable "allowed_http_cidrs" {
  description = "CIDR blocks allowed to reach Streamlit + Django ports. Use VPN range for internal-only."
  type        = list(string)
}

variable "instance_type" {
  description = "EC2 instance type for UAT."
  type        = string
  default     = "t3.medium"
}

variable "data_volume_gb" {
  description = "Size of the EBS data volume in GB."
  type        = number
  default     = 50
}

variable "key_name" {
  description = "EC2 key pair name. Optional — SSM Session Manager works without."
  type        = string
  default     = null
}

variable "image_tag" {
  description = "GHCR image tag. Defaults to the env name so UAT pulls :uat tags built from the uat branch."
  type        = string
  default     = "uat"
}

variable "alert_emails" {
  description = "Email addresses to subscribe to CloudWatch alarm notifications. Each gets a confirmation email — they must click the link before receiving alerts."
  type        = list(string)
  default     = []
}
