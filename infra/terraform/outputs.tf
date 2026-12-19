output "vercel_project_id" {
  value = vercel_project.this.id
}

output "neon_project_id" {
  value = neon_project.this.id
}

output "database_url_pooled" {
  description = "Runtime URL (already set as DATABASE_URL in Vercel)."
  value       = local.database_url_pooled
  sensitive   = true
}

output "database_url_direct" {
  description = "Direct (non-pooled) URL for `alembic upgrade head`: terraform output -raw database_url_direct"
  value       = local.database_url_direct
  sensitive   = true
}
