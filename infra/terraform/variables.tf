# ----------------------------------------------------------------------------- accounts

variable "vercel_api_token" {
  description = "Vercel API token with access to the client's team."
  type        = string
  sensitive   = true
}

variable "vercel_team" {
  description = "Vercel team slug or id (the client's team). null = personal account."
  type        = string
  default     = null
}

variable "neon_api_key" {
  description = "Neon API key (the client's Neon organization)."
  type        = string
  sensitive   = true
}

# ----------------------------------------------------------------------------- project

variable "project_name" {
  description = "Name of the Vercel project and the Neon project."
  type        = string
  default     = "trajectory-eval"
}

variable "github_repo" {
  description = "GitHub repository as \"owner/name\" (the Vercel GitHub app must have access)."
  type        = string
}

variable "production_branch" {
  description = "Branch deployed to production."
  type        = string
  default     = "main"
}

variable "neon_region" {
  description = "Neon region. aws-eu-central-1 = Frankfurt, next to Vercel's fra1."
  type        = string
  default     = "aws-eu-central-1"
}

variable "neon_pg_version" {
  description = "Postgres major version for the Neon project."
  type        = number
  default     = 17
}

variable "database_name" {
  type    = string
  default = "trajectory_eval"
}

variable "database_role" {
  type    = string
  default = "trajectory_eval_app"
}

# ----------------------------------------------------------------------------- app config

variable "agent_model" {
  description = "OpenRouter model id for the agent."
  type        = string
  default     = "openai/gpt-4o-mini"
}

variable "judge_model" {
  type    = string
  default = "langchain/raven-1"
}

variable "rate_limit_per_hour" {
  type    = number
  default = 20
}

variable "daily_budget_usd" {
  description = "Daily spend cap enforced by the API (0 = off)."
  type        = number
  default     = 5
}

variable "auth_enabled" {
  description = "Turn on login (Auth.js) and the signed Next.js -> Python proxy."
  type        = bool
  default     = false
}

variable "auth_allowed_emails" {
  description = "Comma-separated emails or @domains allowed to sign in (empty = anyone who can sign in)."
  type        = string
  default     = ""
}

# ----------------------------------------------------------------------------- secrets

variable "openrouter_api_key" {
  description = "OpenRouter key for this deployment (set a credit limit on it)."
  type        = string
  sensitive   = true
}

variable "ai_gateway_api_key" {
  description = "Vercel AI Gateway key. Leave empty to rely on the project's OIDC token (verify it reaches the Python function first)."
  type        = string
  sensitive   = true
  default     = ""
}

variable "auth_microsoft_entra_id_id" {
  type    = string
  default = ""
}

variable "auth_microsoft_entra_id_secret" {
  type      = string
  sensitive = true
  default   = ""
}

variable "auth_microsoft_entra_id_issuer" {
  description = "https://login.microsoftonline.com/<tenant-id>/v2.0"
  type        = string
  default     = ""
}

variable "auth_github_id" {
  type    = string
  default = ""
}

variable "auth_github_secret" {
  type      = string
  sensitive = true
  default   = ""
}
