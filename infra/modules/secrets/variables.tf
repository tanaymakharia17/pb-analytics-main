variable "name_prefix" {
  description = "Prefix for secret names, e.g., 'pb-analytics-uat'. Used as the Secrets Manager namespace."
  type        = string
}

variable "tags" {
  description = "Tags applied to every resource in the module."
  type        = map(string)
  default     = {}
}
