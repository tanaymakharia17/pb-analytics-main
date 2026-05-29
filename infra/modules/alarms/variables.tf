variable "name_prefix" {
  description = "Resource name prefix, e.g., 'pb-analytics-uat'."
  type        = string
}

variable "instance_id" {
  description = "EC2 instance ID to monitor."
  type        = string
}

variable "alert_emails" {
  description = "Email addresses to subscribe to the SNS topic. Each subscriber gets a confirmation email — they must click the link before they receive alerts."
  type        = list(string)
  default     = []
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}
