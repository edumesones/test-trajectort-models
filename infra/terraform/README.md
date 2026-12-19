# Terraform: Vercel + Neon para un despliegue de cliente

Crea en las cuentas del cliente:

- Proyecto **Neon** en `aws-eu-central-1` (Frankfurt), base de datos `trajectory_eval` y rol propietario.
- Proyecto **Vercel** (framework Next.js) enlazado al repo de GitHub, con todas las variables de entorno para Production y Preview. Las sensibles se crean como *sensitive*.
- Secretos generados: `IP_HASH_SALT`, `INTERNAL_API_SECRET`, `AUTH_SECRET` (`hashicorp/random`).
- `DATABASE_URL` en Vercel = URL **pooled** de Neon. La URL directa sale como output para las migraciones.

La región de las funciones (`fra1`) está en `vercel.json`, no aquí.

## Uso

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars     # valores no secretos
export TF_VAR_vercel_api_token=...               # secretos por entorno, no en ficheros
export TF_VAR_neon_api_key=...
export TF_VAR_openrouter_api_key=...
terraform init
terraform plan
terraform apply

# Migraciones contra la URL directa
DIRECT_URL="$(terraform output -raw database_url_direct)"
(cd ../.. && DATABASE_URL="$DIRECT_URL" uv run alembic upgrade head)
```

Después, el primer despliegue lo hace el push a la rama de producción (o `vercel deploy --prod`).

## Avisos

- **El estado contiene secretos** (contraseña de Neon, claves, secretos generados). No uses estado local para un cliente real: backend remoto cifrado y con acceso restringido (Terraform Cloud/HCP, S3 + DynamoDB, Azure Storage, GCS). Añade un bloque `backend` según lo que use el cliente.
- **Proveedor de Neon**: `kislerdm/neon` es un proveedor de la comunidad, no de Neon. Comprueba si Neon publica uno oficial y revisa los nombres de atributos (`database_host`, `default_branch_id`, `neon_role.password`) en la versión que instales.
- **Versiones**: las restricciones `~> 3.0` (vercel) y `~> 0.6` (neon) no se han podido comprobar contra el registry desde el entorno donde se escribió esto. Ajusta tras `terraform init` y versiona `.terraform.lock.hcl`.
- **Neon vía Marketplace de Vercel vs. Neon directo**: esto usa una cuenta Neon directa (facturación aparte). Si el cliente prefiere la integración del Marketplace (facturación en Vercel), crea la BD desde el dashboard y quita los recursos `neon_*`, pasando `DATABASE_URL` como variable.
- **Host del pooler**: se deriva añadiendo `-pooler` al id del endpoint (convención actual de Neon). Si cambia, usa el atributo del proveedor que exponga la URL pooled, si existe.
- **GitHub**: la app de Vercel debe estar instalada en la org del cliente con acceso al repo antes del `apply`.
- **AI Gateway**: si `ai_gateway_api_key` queda vacío, el juez dependerá del token OIDC de Vercel; ver la advertencia en [docs/deploy-vercel.md](../../docs/deploy-vercel.md#6-autenticación-del-juez-en-ai-gateway-oidc-o-api-key).

## Verificado

`terraform fmt -check` (Terraform 1.17.3). **No** se ha ejecutado `terraform validate` ni `plan`: los proveedores no se pudieron descargar en el entorno de desarrollo. Haz `terraform init && terraform validate` antes de usarlo.
