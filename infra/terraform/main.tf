# Client deployment: Neon Postgres (Frankfurt) + Vercel project linked to GitHub.
# The functions' region is set in vercel.json ("regions": ["fra1"]), so it travels
# with the code; it is not duplicated here.

locals {
  env_targets = ["production", "preview"]
}

# ----------------------------------------------------------------------------- Neon

resource "neon_project" "this" {
  name       = var.project_name
  region_id  = var.neon_region
  pg_version = var.neon_pg_version
}

resource "neon_role" "app" {
  project_id = neon_project.this.id
  branch_id  = neon_project.this.default_branch_id
  name       = var.database_role
}

resource "neon_database" "app" {
  project_id = neon_project.this.id
  branch_id  = neon_project.this.default_branch_id
  name       = var.database_name
  owner_name = neon_role.app.name
}

locals {
  # Neon hosts look like ep-xxx-123.eu-central-1.aws.neon.tech; the PgBouncer pooler
  # is the same host with "-pooler" appended to the endpoint id.
  neon_direct_host = neon_project.this.database_host
  neon_pooler_host = replace(local.neon_direct_host, "/^([^.]+)\\./", "$1-pooler.")

  db_userinfo = "${neon_role.app.name}:${urlencode(neon_role.app.password)}"

  # Runtime (serverless functions): pooled connection.
  database_url_pooled = "postgresql://${local.db_userinfo}@${local.neon_pooler_host}/${neon_database.app.name}?sslmode=require"
  # Migrations (Alembic): direct connection.
  database_url_direct = "postgresql://${local.db_userinfo}@${local.neon_direct_host}/${neon_database.app.name}?sslmode=require"
}

# ----------------------------------------------------------------------------- generated secrets

resource "random_password" "ip_hash_salt" {
  length  = 48
  special = false
}

resource "random_password" "internal_api_secret" {
  length  = 64
  special = false
}

resource "random_password" "auth_secret" {
  length  = 48
  special = false
}

# ----------------------------------------------------------------------------- Vercel

resource "vercel_project" "this" {
  name      = var.project_name
  framework = "nextjs"

  git_repository = {
    type              = "github"
    repo              = var.github_repo
    production_branch = var.production_branch
  }
}

locals {
  plain_env = merge({
    OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
    AGENT_MODEL         = var.agent_model
    AI_GATEWAY_BASE_URL = "https://ai-gateway.vercel.sh/v1"
    JUDGE_MODEL         = var.judge_model
    RATE_LIMIT_PER_HOUR = tostring(var.rate_limit_per_hour)
    DAILY_BUDGET_USD    = tostring(var.daily_budget_usd)
    AUTH_ENABLED        = var.auth_enabled ? "true" : "false"
    }, var.auth_allowed_emails != "" ? { AUTH_ALLOWED_EMAILS = var.auth_allowed_emails } : {}
  )

  # Keys are a static list so for_each never depends on sensitive values.
  secret_env_values = {
    OPENROUTER_API_KEY             = var.openrouter_api_key
    AI_GATEWAY_API_KEY             = var.ai_gateway_api_key
    DATABASE_URL                   = local.database_url_pooled
    IP_HASH_SALT                   = random_password.ip_hash_salt.result
    INTERNAL_API_SECRET            = random_password.internal_api_secret.result
    AUTH_SECRET                    = random_password.auth_secret.result
    AUTH_MICROSOFT_ENTRA_ID_ID     = var.auth_microsoft_entra_id_id
    AUTH_MICROSOFT_ENTRA_ID_SECRET = var.auth_microsoft_entra_id_secret
    AUTH_MICROSOFT_ENTRA_ID_ISSUER = var.auth_microsoft_entra_id_issuer
    AUTH_GITHUB_ID                 = var.auth_github_id
    AUTH_GITHUB_SECRET             = var.auth_github_secret
  }

  secret_env_keys = concat(
    ["OPENROUTER_API_KEY", "DATABASE_URL", "IP_HASH_SALT", "INTERNAL_API_SECRET"],
    nonsensitive(var.ai_gateway_api_key != "") ? ["AI_GATEWAY_API_KEY"] : [],
    var.auth_enabled ? ["AUTH_SECRET"] : [],
    var.auth_enabled && var.auth_microsoft_entra_id_id != "" ? [
      "AUTH_MICROSOFT_ENTRA_ID_ID", "AUTH_MICROSOFT_ENTRA_ID_SECRET", "AUTH_MICROSOFT_ENTRA_ID_ISSUER",
    ] : [],
    var.auth_enabled && var.auth_github_id != "" ? ["AUTH_GITHUB_ID", "AUTH_GITHUB_SECRET"] : [],
  )
}

resource "vercel_project_environment_variable" "plain" {
  for_each = local.plain_env

  project_id = vercel_project.this.id
  key        = each.key
  value      = each.value
  target     = local.env_targets
}

resource "vercel_project_environment_variable" "secret" {
  for_each = toset(local.secret_env_keys)

  project_id = vercel_project.this.id
  key        = each.key
  value      = local.secret_env_values[each.key]
  target     = local.env_targets
  sensitive  = true # write-only in the dashboard; verify the attribute in your provider version
}
