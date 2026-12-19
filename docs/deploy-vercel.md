# Despliegue en Vercel

Guía paso a paso con la Vercel CLI. Al final: cómo montarlo en las cuentas del cliente y la alternativa con Terraform.

Lo marcado como **verificar** son flags, nombres o comportamientos que no se han podido comprobar desde este repositorio; compruébalos con `vercel <comando> --help` o la documentación de Vercel antes de usarlos con un cliente.

## 0. Qué se despliega

Un único proyecto Vercel con:

- **Next.js** (raíz del repo): UI y, con login activado, Auth.js y el proxy `/api/proxy/*`.
- **Vercel Python Function** `api/index.py` (FastAPI). `vercel.json` reescribe `/api/py/*` hacia ella.
- **Neon Postgres** como almacén de resultados.

`vercel.json` fija:

| Clave | Por qué |
|---|---|
| `"regions": ["fra1"]` | Las funciones se ejecutan en Frankfurt (residencia de datos en la UE, junto a Neon `aws-eu-central-1`). |
| `functions."api/index.py".maxDuration: 60` | Una ejecución hace varias llamadas al LLM más el juez; es síncrona. |
| `includeFiles: "src/**"` | La función importa `trajectory_eval` desde `src/` (shim de `sys.path` en `api/index.py`, porque `requirements.txt` no instala el propio proyecto) y lee `src/trajectory_eval/judge_questions.json` en runtime. El empaquetador de Python de Vercel suele incluir los ficheros del proyecto, pero no hay garantía de que detecte imports añadidos por `sys.path` ni ficheros de datos; `includeFiles` lo hace explícito. |
| `excludeFiles` | Saca del bundle lo que la función no necesita (Next.js, tests, docs, migraciones, infra) para no acercarse al límite de tamaño. |

Python instalado en la función: **verificar** que la versión de Python del runtime de Vercel es compatible (el proyecto exige `>=3.12`, CI usa 3.13). Vercel instala dependencias desde `requirements.txt`, que CI mantiene sincronizado con `uv.lock`.

## 1. Requisitos

- Vercel CLI instalada y sesión iniciada: `vercel login`, `vercel whoami`.
- Repositorio en GitHub (opcional pero recomendado: despliegues de preview por PR).
- Claves: OpenRouter (agente) y, si no se usa OIDC, AI Gateway (juez).

## 2. Vincular el proyecto

```bash
vercel link                    # crea o elige el proyecto; pregunta el team (scope)
vercel git connect             # opcional: conecta el repo de GitHub (verificar si ya lo hizo link)
```

Framework: Next.js (autodetectado). No hace falta configurar build command.

## 3. Base de datos: Neon desde el Marketplace de Vercel

Opción CLI (**verificar** que tu versión de la CLI tiene el subcomando):

```bash
vercel integration add neon
```

Si no existe: Dashboard > proyecto > **Storage** > Create Database > Neon. Elige región **Frankfurt (aws-eu-central-1)** y conecta la base de datos al proyecto para Production y Preview.

La integración inyecta variables en el proyecto. **Verificar los nombres exactos** en Settings > Environment Variables; con la integración nativa de Neon suelen ser `DATABASE_URL` (con pooler, host `...-pooler...`) y `DATABASE_URL_UNPOOLED` (directa), además de variantes `POSTGRES_*`. La API usa `DATABASE_URL`: debe ser la **pooled**. Acepta `postgres://` y `postgresql://` (se normaliza a psycopg 3) y conserva `?sslmode=require`.

Neon ofrece branching: puedes activar en la integración una rama de BD por cada preview deployment. Si lo haces, las migraciones también tienen que aplicarse en esas ramas.

## 4. Migraciones (Alembic)

Contra la URL **directa** (no pooled): PgBouncer en modo transacción no es adecuado para DDL.

```bash
vercel env pull .env.vercel --environment=production    # descarga variables (no la subas a git)
DATABASE_URL="$(grep '^DATABASE_URL_UNPOOLED=' .env.vercel | cut -d= -f2- | tr -d '"')" \
  uv run alembic upgrade head
rm .env.vercel
```

O copia la URL directa desde la consola de Neon. Alternativa sin máquina local: workflow manual `.github/workflows/migrate.yml` (Actions > *Migrate database*), con el secreto `DATABASE_URL_DIRECT` en un GitHub Environment `production` (permite exigir aprobación antes de migrar).

Orden recomendado en cada cambio de esquema: migrar primero (las migraciones son aditivas), desplegar después.

## 5. Variables de entorno

Referencia completa y comentada: [`.env.example`](../.env.example). Mínimo para producción:

```bash
vercel env add OPENROUTER_API_KEY production      # pide el valor por stdin
vercel env add AGENT_MODEL production
vercel env add IP_HASH_SALT production            # openssl rand -hex 32
vercel env add RATE_LIMIT_PER_HOUR production     # p. ej. 20
vercel env add DAILY_BUDGET_USD production        # p. ej. 5 (0 = sin tope)
vercel env add AI_GATEWAY_API_KEY production      # ver punto 6
```

Repite con `preview` si quieres previews funcionales (idealmente con otra clave de OpenRouter de límite bajo). Marca como **Sensitive** las claves (en el dashboard o con el flag correspondiente; **verificar** `vercel env add --help`): no se pueden volver a leer desde el dashboard.

Cambiar una variable no afecta a despliegues existentes: hay que redesplegar.

## 6. Autenticación del juez en AI Gateway: OIDC o API key

- **API key** (`AI_GATEWAY_API_KEY`): funciona igual en local, en CI y en Vercel. Es la opción **recomendada para la función Python**.
- **OIDC** (`VERCEL_OIDC_TOKEN`): Vercel emite un token de corta duración por proyecto y el Gateway lo acepta sin clave. El código lo usa si no hay `AI_GATEWAY_API_KEY`. **Verificar** que el token está disponible como variable de entorno *en runtime* para funciones Python (en funciones Node se obtiene también vía cabecera `x-vercel-oidc-token`, que nuestro código Python no lee). Prueba: despliega sin `AI_GATEWAY_API_KEY`, lanza una ejecución y mira si la evaluación falla con `AI_GATEWAY_API_KEY (or VERCEL_OIDC_TOKEN) is not set`. En local, `vercel env pull` descarga un token OIDC que caduca en horas.

Raven 1 es gratuito hasta el 31-12-2026; el resto de modelos del Gateway consume crédito del team.

## 7. Desplegar

```bash
vercel deploy                  # preview: URL única, protegida por Deployment Protection si está activa
vercel deploy --prod           # producción
vercel logs <url-del-deploy>   # logs (verificar flags de tu versión de la CLI)
```

Con GitHub conectado: cada push a `main` despliega a producción y cada PR genera un preview.

Comprobaciones tras el primer deploy:

```bash
curl https://<dominio>/api/py/health            # {"status":"ok"}
curl https://<dominio>/api/py/agents
```

Después, una ejecución desde la UI y revisar que la evaluación tiene criterios y no `unknown` (si es `unknown`, el formato de Raven difiere: ver el spike en el README).

## 8. Activar login

1. Registra la aplicación:
   - **Microsoft Entra ID** (lo habitual en clientes corporativos): App registration en el tenant del cliente, redirect URI `https://<dominio>/api/auth/callback/microsoft-entra-id`. Variables `AUTH_MICROSOFT_ENTRA_ID_ID`, `AUTH_MICROSOFT_ENTRA_ID_SECRET`, `AUTH_MICROSOFT_ENTRA_ID_ISSUER=https://login.microsoftonline.com/<tenant-id>/v2.0` (sin issuer se acepta cualquier tenant).
   - **GitHub**: OAuth App con callback `https://<dominio>/api/auth/callback/github`. Variables `AUTH_GITHUB_ID`, `AUTH_GITHUB_SECRET`.
2. `AUTH_SECRET` (`openssl rand -base64 32`), `INTERNAL_API_SECRET` (`openssl rand -hex 32`), opcional `AUTH_ALLOWED_EMAILS=@cliente.com`.
3. `AUTH_ENABLED=true` y redesplegar.

Con login, el navegador llama a `/api/proxy/*`; Next.js firma la petición (HMAC con `INTERNAL_API_SECRET`, ver [internal-auth.md](internal-auth.md)) y la API Python rechaza con 401 todo lo que no venga firmado (salvo `/api/py/health`). El límite por hora y el presupuesto pasan a contarse por usuario y las ejecuciones guardan `user_id`. La documentación OpenAPI se oculta.

Los previews tienen otra URL: los callbacks OAuth solo funcionan en los dominios registrados. Para previews, deja Deployment Protection (Vercel Authentication) y `AUTH_ENABLED=false`, o registra el dominio de preview.

## 9. Controles en el dashboard (no están en el código)

Detalle y razones en [seguridad-y-costes.md](seguridad-y-costes.md).

- **Spend Management** (Team > Settings > Billing): presupuesto mensual con alertas y, si se desea, pausa de proyectos al alcanzarlo.
- **Firewall** (proyecto > Firewall): regla de rate limit sobre `POST /api/py/runs` y `/api/proxy/runs` (p. ej. N peticiones/min por IP), Attack Challenge Mode si hay un pico, bloqueo por país si el cliente lo pide. Disponibilidad y límites de reglas según plan: **verificar**.
- **Deployment Protection**: Vercel Authentication para previews (por defecto en Pro) y, si la demo es privada, también para producción, o Password Protection (**verificar** si es de pago en tu plan).
- **Log drains / observabilidad**: la API escribe logs JSON con `X-Request-Id`; Next.js instrumenta con `@vercel/otel`. Se pueden enviar a Datadog, Axiom, etc. desde Team > Settings > Drains (Pro o superior; **verificar** coste).
- **OpenRouter**: clave por despliegue con límite de crédito.

## 10. Montarlo en las cuentas del cliente

Para una demo en tu cuenta personal basta Hobby, pero **Hobby es solo para uso no comercial**: una demo para un cliente o un piloto requiere **Pro** (u Enterprise).

Configuración recomendada para un piloto:

| Recurso | Propietario | Tú |
|---|---|---|
| Organización y repo de GitHub | cliente | colaborador con write (o fork desde tu repo plantilla) |
| Team de Vercel (Pro) | cliente (paga) | miembro con rol Developer o Member |
| Neon (vía Marketplace del team del cliente) | cliente | acceso por el team de Vercel |
| Claves OpenRouter / AI Gateway | cliente, con límites | nunca en tu máquina más allá de lo imprescindible |
| App registration Entra ID | TI del cliente | les das las redirect URIs |

Pasos:

1. El cliente crea (o te da acceso a) su org de GitHub y su team de Vercel Pro. Rol de miembro adicional = asiento de pago en Pro (**verificar** el precio vigente por asiento).
2. Importas el repo en su org (template o push a un repo nuevo), sin historial si contiene trabajo de otros clientes.
3. `vercel link --scope <team-del-cliente>` y sigues los pasos 3 a 9 en su team.
4. Activas los controles de GitHub de [seguridad-y-costes.md](seguridad-y-costes.md#seguridad-del-cicd-y-secretos).
5. Al terminar el proyecto, el cliente te quita del team y rota las claves.

Ventajas: el cliente es dueño de los datos, la factura y los secretos desde el primer día; si el piloto pasa a producción no hay migración de cuentas.

## 11. Alternativa: Terraform

[`infra/terraform/`](../infra/terraform/README.md) crea el proyecto Neon (Frankfurt), la base de datos y el rol, el proyecto de Vercel enlazado a GitHub y todas las variables (las sensibles marcadas como tales; `IP_HASH_SALT`, `INTERNAL_API_SECRET` y `AUTH_SECRET` se generan). Útil cuando hay que repetir el despliegue para varios clientes o el cliente exige IaC.

Diferencia importante: Terraform usa una **cuenta de Neon directa** (API key de Neon), no la integración del Marketplace de Vercel; la facturación de Neon va aparte.

## Fluid compute

`vercel.json` activa `"fluid": true` de forma explícita (los proyectos nuevos ya lo traen por defecto desde abril de 2025). Con Fluid se cobra la CPU solo mientras trabaja y la memoria a una tarifa por GB-hora mucho menor que la del modelo clásico; una instancia atiende varias peticiones a la vez.

Este agente pasa ~99,9 % del tiempo esperando al LLM y al juez, así que el ahorro viene casi entero de la tarifa de memoria. Estimación y forma de medirlo en tu cuenta: `benchmarks/fluid_cost/README.md`. Ojo: con Fluid activo no se puede fijar `memory` en `vercel.json` (se configura en el panel).
