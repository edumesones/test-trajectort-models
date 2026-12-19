# CLAUDE.md

Guía para Claude Code en este repo. El usuario es data scientist experto en Python: respuestas técnicas, sin rodeos, en español.

## Qué es

Demo para evaluar trayectorias de agentes con **Raven 1** (modelo de LangChain, gratis en Vercel AI Gateway hasta el 31/12/2026).
Flujo: Next.js → FastAPI (Vercel Python Function, `/api/py/*`) → el agente (`react_demo`, LLM barato vía OpenRouter + tools) genera una `Trajectory` → `RavenJudge` la evalúa → todo se guarda en Postgres (Neon).

## Primer paso pendiente (prioritario)

El formato exacto de la **Decisions API** de Raven (`POST https://ai-gateway.vercel.sh/v1/decisions`, campos `model`, `input`, `questions`) **no está verificado**: se escribió sin poder llamar a la API.

1. `uv run python scripts/spike_raven.py --dry-run` → revisar el cuerpo.
2. Con `AI_GATEWAY_API_KEY` en `.env`: `uv run python scripts/spike_raven.py` → respuestas crudas en `scripts/spike_output/`.
3. Si hay 4xx, el cuerpo dice qué campo falla: ajustar `src/trajectory_eval/judge_questions.json` y/o `build_request_body`.
4. Ajustar `parse_decisions_response` (función pura en `evaluator.py`) a la forma real de la respuesta y añadir esa respuesta real como test en `tests/test_evaluator.py`. Revisar la normalización del score (supone índice de nivel 0..n-1).

Docs de referencia: https://docs.langchain.com/langsmith/trajectory-model-vercel

## Comandos

```bash
uv sync                      # deps Python (3.13)
npm ci                       # deps Next.js
npm run dev:all              # Next (3000) + uvicorn (8000); abrir http://localhost:3000
NEXT_PUBLIC_USE_MOCK=1 npm run dev   # solo frontend con datos de ejemplo
uv run trajectory-eval run "¿Cuánto cuesta el plan Team para 4 usuarios al año?"   # CLI sin DB

uv run pytest                # tests (sin red: todo con mocks)
uv run ruff check . && uv run ruff format --check .
uv run mypy src api          # strict
npm run lint && npm run typecheck && npm run build && npm run test:auth
uv run python -m benchmarks.fluid_cost.report --legacy-price-per-gb-hour 0.18   # coste Fluid vs clásico

uv run alembic upgrade head  # migraciones (DATABASE_URL; por defecto sqlite local)
uv run alembic revision --autogenerate -m "..."   # tras cambiar db.py; luego `alembic check`
```

Variables de entorno: ver `.env.example` (copiar a `.env`, nunca commitear). En Vercel: `vercel env pull`.

## Estructura

- `src/trajectory_eval/schemas.py` — **contrato compartido** (Trajectory, Step, Evaluation, CriterionResult, RunRecord…). Cualquier cambio aquí se refleja en `lib/types.ts` (frontend) y, si toca persistencia, en `db.py` + migración.
- `agents/base.py` — protocolo `Agent` + registro (`@register("nombre")`). Nuevos agentes = nuevo módulo en `agents/` importado en `agents/__init__.py`.
- `judge.py` (protocolo) / `evaluator.py` (Raven) — `Evaluation.raw` guarda siempre la respuesta cruda del juez.
- `db.py`, `repository.py`, `service.py` — SQLAlchemy 2 + Alembic (`migrations/`). Un run puede tener varias evaluaciones (re-evaluar sin re-ejecutar el agente).
- `api/index.py` — FastAPI, entrypoint de Vercel. Importa el paquete vía shim de `sys.path` a `src/`. Contrato en `docs/api-contract*.md`.
- `app/`, `components/`, `lib/` — Next.js 16 (App Router, Tailwind v4). Fetch en cliente a `/api/py/*` (rewrite a uvicorn en dev, `vercel.json` en prod).
- `scripts/spike_raven.py` — prueba de la API real de Raven. `benchmarks/fluid_cost/` — coste Fluid compute vs serverless clásico.

## Convenciones y trampas

- La lógica vive en el paquete Python, independiente de Vercel; `api/index.py` es solo un adaptador (así se puede mover a Cloud Run / Lambda / Container Apps).
- Los agentes **no lanzan excepciones** en fallos normales: devuelven `stop_reason="error"` con `Trajectory.error`. Un fallo del juez nunca pierde la trayectoria.
- `requirements.txt` (lo usa Vercel) se genera desde `uv.lock`: tras cambiar dependencias, `uv export --no-dev --no-hashes --no-emit-project --no-annotate --format requirements-txt -o requirements.txt`.
- Next.js 16 tiene cambios incompatibles con versiones anteriores: consultar `node_modules/next/dist/docs/` antes de tocar config, middleware/proxy o routing.
- Tests sin red: OpenAI SDK sobre `httpx.MockTransport`, Raven con `httpx.MockTransport`, DB en sqlite. Postgres real opcional con `TEST_DATABASE_URL`.
- Secretos solo por variables de entorno. Nunca SQL libre generado por el LLM contra bases del cliente: tools con consultas parametrizadas y usuario de solo lectura.
- Login opcional (`AUTH_ENABLED`, desactivado por defecto): Auth.js (Entra ID / GitHub) en Next.js; con login activo el navegador llama a `/api/proxy/*`, que firma con HMAC (`INTERNAL_API_SECRET`) y reenvía a `/api/py/*`. Contrato en `docs/internal-auth.md`; el mismo vector de prueba está fijado en `tests/test_security.py` y `lib/internal-auth.test.mjs` — si cambias la firma, cambia ambos.
- Protecciones en la API: rate limit en DB (por IP o por usuario), tope diario global `DAILY_BUDGET_USD`, cuerpo máx. 64 KB, 500 sin trazas, docs ocultas con login o `EXPOSE_DOCS=false`. Logs JSON con `request_id` (`observability.py`, `middleware.py`); el texto de la tarea solo a nivel DEBUG.
- SQL Server como base de resultados: tipos y migraciones compatibles (`mssql+pyodbc`, extra `mssql`), pero el runtime de Vercel no trae el driver ODBC → con SQL Server la API va en contenedor. Ver `docs/sql-server.md`.
- Next.js 16: el middleware se llama `proxy.ts`. CSP y cabeceras de seguridad en `next.config.ts`; `AUTH_ENABLED` se lee también en build (redesplegar al cambiarlo).
- Secretos: `pre-commit install` (gitleaks + ruff). La CI (`.github/workflows/`) pasa lint, tipos, tests, build, sincronía de `requirements.txt`, gitleaks, pip-audit y npm audit.
- Tras cambiar `db.py`: nueva migración en `migrations/versions/` y `alembic check` sin diferencias; en Neon aplicar con la URL directa (no pooled).

## Siguientes pasos previstos

1. Verificar Raven (arriba).
2. Adaptador de `job-fit-agent` (repo `edumesones/job-fit-agent`) como segundo agente en `agents/`.
3. Desplegar en Vercel siguiendo `docs/deploy-vercel.md` (región `fra1`, Fluid activado, migraciones 0001–0003 en Neon antes del primer deploy). Alternativa: `infra/terraform/` (sin `terraform validate` aún: verificar atributos de los providers con `terraform init && terraform validate`).
4. **Validar en real la estimación de costes Fluid vs clásico** (README, sección "Coste"). Los números actuales son una estimación con LLM y juez simulados y precios sin confirmar (~10× más barato Fluid; CPU activa 0,1 %; a 200 ejecuciones/día ambos modelos caben en las 1.000 GB-h incluidas en Pro). Hay que comprobar si se sostienen:
   - `uv run python -m benchmarks.fluid_cost.measure --real --out benchmarks/fluid_cost/measurements-real.json` con claves reales → ¿CPU activa sigue ~0,1 %? ¿latencias reales del LLM y de Raven?
   - Confirmar precios actuales en vercel.com/pricing y vercel.com/docs/fluid-compute/pricing y re-ejecutar `report` con ellos.
   - Desplegar con `"fluid": true` y con `false`, lanzar la misma carga con `benchmarks/fluid_cost/load.py` y comparar el uso real en el panel de Vercel (Usage → Functions).
   - Actualizar la sección "Coste" del README con los resultados reales, indicando qué cambió respecto a la estimación, y `benchmarks/fluid_cost/results.md`.
5. Puntos sin verificar, marcados en los docs: si `VERCEL_OIDC_TOKEN` llega como variable de entorno a funciones Python (si no, usar `AI_GATEWAY_API_KEY`), nombres de variables que inyecta la integración de Neon y precio de Raven tras el 31/12/2026.

Documentación: `README.md`, `docs/arquitectura.md` (incluye variante corporativa AWS/GCP/Azure), `docs/deploy-vercel.md`, `docs/seguridad-y-costes.md`, `docs/sql-server.md`.
