# Remote state — references the bucket and lock table created by
# infra/bootstrap. Edit the bucket name to match what bootstrap outputs.

terraform {
  backend "s3" {
    bucket         = "pb-analytics-tfstate-CHANGE_ME"
    key            = "envs/uat/terraform.tfstate"
    region         = "ap-south-1"
    dynamodb_table = "pb-analytics-tflock"
    encrypt        = true
  }
}
