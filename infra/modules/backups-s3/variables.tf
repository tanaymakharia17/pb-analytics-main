variable "bucket_name" {
  description = "Globally unique S3 bucket name for backups."
  type        = string
}

variable "expiration_days" {
  description = "Days before backups are deleted. 180 by default — enough to recover from anything in the last 6 months."
  type        = number
  default     = 180
}

variable "tags" {
  description = "Tags applied to every resource in the module."
  type        = map(string)
  default     = {}
}
