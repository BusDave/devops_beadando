terraform {
  required_version = ">= 1.13.0" # OpenTofu
  required_providers {
    kind = {
      source  = "tehcyx/kind"
      version = "= 0.13.0"
    }
  }
  # Local state: one developer machine, one local cluster (state is gitignored).
  backend "local" {}
}

provider "kind" {}
