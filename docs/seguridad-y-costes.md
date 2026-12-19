# Seguridad y costes

## Modelo de amenazas de la demo pública

La demo sin login es un endpoint público que, en cada petición, **gasta dinero** (LLM del agente) y **escribe en la base de datos**. Activos: claves de API, presupuesto, la base de datos y la reputación del cliente.

| Amenaza | Impacto | Mitigación |
|---|---|---|
| Abuso de coste: bucle de peticiones a `POST /runs` | factura de OpenRouter / Vercel | Límite por hora por IP/usuario (código), presupuesto diario (código), límite de crédito de la clave de OpenRouter (dashboard), regla de rate limit en el Firewall (dashboard), Spend Management (dashboard) |
| Rotación de IPs para saltarse el límite por IP | igual que arriba | Presupuesto diario global (no depende de la IP); login con `AUTH_ENABLED=true` |
| Prompt injection en la tarea (que el agente haga otra cosa, filtre su system prompt) | bajo: las herramientas de la demo (calculadora, búsqueda en una KB fija) no tienen efectos laterales ni datos sensibles | Herramientas sin efectos; calculadora con evaluador AST propio (sin `eval`). Con datos reales: ver [sql-server.md](sql-server.md#b-sql-server-como-fuente-de-datos-del-agente) |
| Peticiones enormes | coste y memoria | Límite de 64 KB de cuerpo (middleware) y de longitud de la tarea (esquema) |
| Fuga de claves | uso fraudulento | Claves solo en variables de Vercel marcadas Sensitive; gitleaks en CI y pre-commit; ver [CI/CD](#seguridad-del-cicd-y-secretos) |
| Datos personales en tareas / trayectorias | RGPD | Solo se guarda `sha256(IP_HASH_SALT + IP)`, nunca la IP; región UE (`fra1` + Neon Frankfurt). La tarea y la trayectoria **sí** se guardan y se envían a OpenRouter y al AI Gateway: avisar al usuario de no introducir datos personales; con datos reales, revisar DPA de cada proveedor |
| Historial visible para cualquiera | otros usuarios ven las tareas de todos | Aceptado en la demo. Con login, restringir con `AUTH_ALLOWED_EMAILS` |
| Llamadas directas a la API saltándose el login | acceso sin sesión | Con `AUTH_ENABLED=true` la API exige firma HMAC con marca de tiempo (±300 s) de Next.js en todo salvo `/health` ([internal-auth.md](internal-auth.md)) |
| Errores que revelan internals | reconocimiento | 500 genéricos en JSON; el detalle solo en logs con `X-Request-Id`. Con login se ocultan `/api/py/docs` y OpenAPI (`EXPOSE_DOCS`) |
| Clickjacking, XSS | sesión | Cabeceras de seguridad en Next.js; React escapa por defecto |

### Qué está en el código y qué se configura en dashboards

| Control | Dónde | Configuración |
|---|---|---|
| Límite de ejecuciones por hora (IP o usuario) | código (API, contado en BD) | `RATE_LIMIT_PER_HOUR` |
| Presupuesto diario global | código (suma `cost_usd` del día UTC) | `DAILY_BUDGET_USD`. Ojo: solo cuenta el coste del agente reportado por OpenRouter; las llamadas al juez no se costean y una ejecución sin coste reportado cuenta 0 |
| Login + firma interna | código (Auth.js + FastAPI) | `AUTH_ENABLED`, `INTERNAL_API_SECRET`, `AUTH_*` |
| Límite de tamaño de petición, cabeceras de seguridad, logs JSON con request id | código | — |
| **Spend Management** | Vercel: Team > Settings > Billing | Presupuesto mensual, alertas, y opcionalmente pausar proyectos al alcanzarlo |
| **Límite de crédito de la clave** | OpenRouter: Keys | Una clave por despliegue con límite de crédito. Es el tope duro real del gasto en LLM |
| **Firewall / rate limiting** | Vercel: proyecto > Firewall | Regla de rate limit en `/api/py/runs` y `/api/proxy/runs`; Attack Challenge Mode ante picos. Reglas y límites según plan: **verificar** |
| **Deployment Protection** | Vercel: proyecto > Settings > Deployment Protection | Vercel Authentication en previews (y en producción si la demo es privada) |
| Presupuesto del AI Gateway | Vercel: AI Gateway | Raven 1 es gratuito hasta el 31-12-2026; si se usan otros modelos de juez, revisar crédito/alertas del Gateway |
| Neon | consola de Neon | Límites de cómputo (autosuspend, tamaño máximo de compute) |

Los controles del código son la segunda línea; los de dashboard (sobre todo el límite de crédito de OpenRouter y Spend Management) son los que ponen un techo duro a la factura.

## Costes para ~200 evaluaciones al día

~200/día ≈ **6.000 ejecuciones/mes**. Precios a fecha de redacción; **verificar** siempre la página de precios de cada proveedor antes de presupuestar a un cliente.

| Concepto | Coste |
|---|---|
| **Vercel Pro** | 20 USD/mes con 1 asiento incluido y 20 USD de crédito de uso incluido. Asientos adicionales de pago. Hobby no sirve: es solo para uso no comercial |
| **Funciones (Fluid compute)** | Se factura CPU activa + memoria aprovisionada; el tiempo de espera de E/S (esperar al LLM) no consume CPU. A este volumen es previsible que quepa en el crédito incluido, pero **verificar** en Usage tras una semana. Modelo de coste en `benchmarks/fluid_cost/` |
| **Neon** | Plan gratuito o plan de pago por uso (Launch) sin mínimo mensual. Almacenamiento estimado: una trayectoria de la demo ocupa ~3–4 KB de JSON (fixtures del repo); con evaluación e índices, del orden de decenas de MB al mes. Límites exactos del plan gratuito (almacenamiento, horas de cómputo): **verificar** |
| **OpenRouter (agente)** | Depende del modelo: ver fórmula |
| **Raven 1 (juez)** | 0 USD hasta el 31-12-2026. Precio posterior **desconocido** |
| Dominio propio | opcional |

### Fórmula del coste del agente

Para un agente ReAct el contexto se reenvía en cada paso, así que los tokens de entrada crecen con el número de pasos:

```
coste_ejecución ≈ Σ_pasos ( tokens_entrada_paso × precio_entrada + tokens_salida_paso × precio_salida )
coste_mes       ≈ ejecuciones_mes × coste_medio_ejecución
```

con precios en USD por token del modelo elegido en OpenRouter (página del modelo). No hace falta estimarlo a mano: cada ejecución guarda `prompt_tokens`, `completion_tokens` y `cost_usd` (el que reporta OpenRouter). Tras unas decenas de ejecuciones reales:

```sql
SELECT count(*), avg(cost_usd), avg(prompt_tokens), avg(completion_tokens), avg(n_steps)
FROM runs WHERE created_at > now() - interval '7 days';
```

y `coste_mes ≈ 6000 × avg(cost_usd)`. Fija `DAILY_BUDGET_USD` en ~1,5 × `200 × avg(cost_usd)` y el límite de crédito de la clave de OpenRouter en el presupuesto mensual acordado con el cliente.

A partir de 2027 hay que sumar el coste del juez: `6000 × precio_por_decisión_de_Raven` (desconocido hoy), o sustituir el juez por otro (interfaz `Judge`).

## Seguridad del CI/CD y secretos

### Qué está automatizado en el repo

| Pieza | Qué hace |
|---|---|
| `.github/workflows/ci.yml` | Lint, formato, tipos, tests, build y sincronía `requirements.txt` ↔ `uv.lock` en cada PR y push a `main` |
| `.github/workflows/security.yml` | En cada PR, push a `main`, semanalmente y a mano: **gitleaks** sobre todo el historial git (CLI descargada de GitHub Releases con verificación de checksum; la GitHub Action de gitleaks requiere licencia para cuentas de organización), **pip-audit** sobre `requirements.txt` (lo que se instala en Vercel) y **npm audit** de dependencias de producción (falla con severidad `high` o superior) |
| `.github/workflows/migrate.yml` | Migraciones manuales con el secreto `DATABASE_URL_DIRECT` de un GitHub Environment |
| `.github/dependabot.yml` | Actualizaciones semanales agrupadas (minor/patch) para uv, npm y GitHub Actions |
| `.gitleaks.toml` | Reglas por defecto de gitleaks + lista blanca para `.env.example`, fixtures de tests y valores de prueba obvios (`test-secret`, `test-salt`...) |
| `.pre-commit-config.yaml` | gitleaks, ruff (check + format) e higiene básica (ficheros grandes, claves privadas, conflictos, YAML/TOML/JSON válidos) antes de cada commit: `pre-commit install` |
| Workflows | `permissions: contents: read` (mínimo privilegio); acciones de terceros fijadas a SHA de commit con comentario de versión (Dependabot las actualiza); `persist-credentials: false` en checkout |

Tras una actualización de Dependabot de Python, CI fallará hasta regenerar `requirements.txt` en esa rama (comando en el README).

### Qué hay que activar en GitHub (Settings)

Por repositorio (o a nivel de organización del cliente):

1. **Code security > Secret scanning** y **Push protection**: GitHub bloquea el push si detecta un secreto conocido (complementa a gitleaks, que no bloquea el push, solo falla el CI). Disponibilidad en repos privados según plan (GitHub Secret Protection): **verificar**.
2. **Dependabot alerts** y **Dependabot security updates**.
3. **Branch protection / ruleset en `main`**: PR obligatoria, checks requeridos (`Python (lint, types, tests)`, `Web (lint, types, build)`, `Secret scan (gitleaks, full history)`), sin force-push, sin borrado.
4. **Environments**: `production` con revisores requeridos para `migrate.yml`; el secreto `DATABASE_URL_DIRECT` solo en ese environment.
5. **Actions > General**: permisos del `GITHUB_TOKEN` por defecto en solo lectura; restringir acciones a las verificadas/permitidas si la organización lo exige.

### Reglas para secretos

- Los secretos viven **solo** en las variables cifradas de Vercel (marcadas Sensitive) y en los secretos de GitHub Actions/Environments. Nunca en el repo, ni en `.env.example`, ni en issues/PRs, ni en `terraform.tfvars` versionado (está en `.gitignore`).
- `.env` y `.env.local` están en `.gitignore`. `vercel env pull` escribe ficheros con secretos: no los dejes en carpetas sincronizadas.
- Una clave por entorno (local, preview, producción) y por cliente, con límite de crédito.
- El estado de Terraform contiene secretos: backend remoto cifrado.

### Si se filtra una clave

1. **Revocar primero**, investigar después: borra la clave en el proveedor (OpenRouter Keys, Vercel AI Gateway API Keys, Neon > Roles > reset password, proveedor OAuth) y crea una nueva.
2. Actualiza la variable en Vercel (`vercel env rm` + `vercel env add`, o dashboard) y en GitHub Secrets si aplica; **redespliega** (las variables no cambian en despliegues existentes).
3. Para `INTERNAL_API_SECRET` / `AUTH_SECRET`: rotar invalida las sesiones y firmas en curso; los usuarios vuelven a iniciar sesión. `IP_HASH_SALT`: rotar rompe la continuidad del límite por IP durante una hora, nada más.
4. Revisa el uso en el panel del proveedor (OpenRouter Activity, Vercel Usage, logs) desde la fecha de la filtración.
5. Limpiar el historial git (`git filter-repo`) solo es estético una vez la clave está revocada: el commit ya pudo copiarse. Cierra la alerta de secret scanning indicando que se revocó.
