variable "name_prefix" {
  description = "Prefix for all resource names, e.g., 'pb-analytics-uat'."
  type        = string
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
  description = "AZ for the public subnet. Single AZ is fine for UAT."
  type        = string
}

variable "allowed_ssh_cidrs" {
  description = "CIDR blocks allowed SSH access. Use VPN range in prod; sandbox can use a personal IP /32."
  type        = list(string)
  default     = []
}

variable "allowed_http_cidrs" {
  description = "CIDR blocks allowed to reach Streamlit UI + Django APIs. Use VPN range for internal-only, or 0.0.0.0/0 for public."
  type        = list(string)
  default     = []
}

variable "tags" {
  description = "Tags applied to every resource in the module."
  type        = map(string)
  default     = {}
}
