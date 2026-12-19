terraform {
  required_version = ">= 1.6"

  required_providers {
    # Official Vercel provider: https://registry.terraform.io/providers/vercel/vercel
    vercel = {
      source  = "vercel/vercel"
      version = "~> 3.0" # verify the current major before the first `terraform init`
    }
    # Community Neon provider (not published by Neon itself):
    # https://registry.terraform.io/providers/kislerdm/neon
    # Check whether Neon ships an official provider by the time you use this.
    neon = {
      source  = "kislerdm/neon"
      version = "~> 0.6" # verify; attribute names below follow the 0.x docs
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "vercel" {
  # Token from Vercel > Account Settings > Tokens, scoped to the client's team.
  api_token = var.vercel_api_token
  team      = var.vercel_team
}

provider "neon" {
  # Neon > Account/Organization settings > API keys.
  api_key = var.neon_api_key
}
