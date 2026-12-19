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
npm run lint && npm run typecheck && npm run build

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
- Login opcional (`AUTH_ENABLED`, desactivado por defecto): contrato Next.js → Python en `docs/internal-auth.md`.

## Siguientes pasos previstos

1. Verificar Raven (arriba).
2. Adaptador de `job-fit-agent` (repo `edumesones/job-fit-agent`) como segundo agente en `agents/`.
3. Desplegar en Vercel siguiendo `docs/deploy-vercel.md`.
