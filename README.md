# trajectory-eval

Ejecuta un agente LLM sobre una tarea, captura su **trayectoria** completa (mensajes, llamadas a herramientas, resultados, latencias, tokens, coste) y la hace evaluar por **Raven 1** de LangChain, un modelo juez especializado en trayectorias que se sirve en el Vercel AI Gateway (Decisions API, `POST https://ai-gateway.vercel.sh/v1/decisions`, gratuito hasta el 31-12-2026). Los resultados se guardan en Postgres y se muestran en una web Next.js.

El núcleo es un paquete Python (`src/trajectory_eval`) independiente de Vercel: se usa igual desde la CLI, desde tests o detrás de otra API.

## Arquitectura

```mermaid
flowchart LR
    U[Navegador] -->|HTTPS| V[Vercel Edge<br/>Firewall · fra1]
    V --> N[Next.js 16<br/>UI + Auth.js opcional]
    V -->|/api/py/*| F[FastAPI<br/>Vercel Python Function]
    N -->|/api/proxy/* firmado<br/>si AUTH_ENABLED| F
    F --> P[trajectory_eval<br/>agente · juez · repositorio]
    P -->|chat completions| O[OpenRouter<br/>modelo del agente]
    P -->|/v1/decisions| G[Vercel AI Gateway<br/>Raven 1]
    P -->|SQLAlchemy| D[(Neon Postgres<br/>aws-eu-central-1)]
```

Detalle de componentes, flujo, modelo de datos y variante corporativa (AWS/GCP/Azure): [docs/arquitectura.md](docs/arquitectura.md).

## Puesta en marcha local

Requisitos: [uv](https://docs.astral.sh/uv/), Node 22, Python 3.13.

```bash
uv sync                       # entorno Python (incluye dev: pytest, ruff, mypy)
npm ci                        # dependencias web
cp .env.example .env          # Python lee .env; ajusta claves si las tienes
uv tool install pre-commit && pre-commit install   # gitleaks + ruff antes de cada commit
```

**Solo la UI, sin claves ni backend** (datos simulados):

```bash
NEXT_PUBLIC_USE_MOCK=1 npm run dev      # http://localhost:3000
```

**UI + API Python** (sqlite local, las tablas se crean solas):

```bash
npm run dev:all               # Next.js :3000 + uvicorn :8000 (Next reescribe /api/py/* a uvicorn)
```

Documentación OpenAPI en `http://localhost:3000/api/py/docs`.

## Primer paso con claves reales: el spike de Raven

La forma exacta de la petición y la respuesta de la Decisions API de Raven 1 **no está confirmada**. El parser (`src/trajectory_eval/evaluator.py`) es deliberadamente tolerante y siempre se guarda la respuesta cruda, pero antes de enseñar nada hay que validar el contrato:

```bash
uv run python scripts/spike_raven.py --dry-run          # muestra el cuerpo que se enviaría, no llama
AI_GATEWAY_API_KEY=... uv run python scripts/spike_raven.py   # envía una trayectoria BUENA y una MALA
```

Lo esperable: la buena puntúa alto en las tres preguntas (`task_completion`, `tool_use`, `efficiency`) y la mala bajo. Las respuestas crudas (y los cuerpos de error, que suelen nombrar el campo incorrecto) quedan en `scripts/spike_output/`. Si el formato difiere, se ajusta `judge_questions.json` y/o `parse_decisions_response`, no el resto del código.

## CLI

```bash
uv run trajectory-eval agents
uv run trajectory-eval run "Somos 4 en el plan Team, pago anual. ¿Coste anual?"
uv run trajectory-eval run "..." --no-judge --json      # sin juez, salida JSON
```

La CLI no usa base de datos: útil para iterar prompts del agente o preguntas del juez.

## Tests y calidad

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy src api
npm run lint && npm run typecheck && NEXT_PUBLIC_USE_MOCK=1 npm run build
```

CI (`.github/workflows/ci.yml`) ejecuta todo lo anterior y además comprueba que `requirements.txt` (lo que instala Vercel) está sincronizado con `uv.lock`. Tras cambiar dependencias Python:

```bash
uv export --no-dev --no-hashes --no-emit-project --no-annotate --format requirements-txt -o requirements.txt
```

`security.yml` escanea secretos (gitleaks, todo el historial) y vulnerabilidades (pip-audit, npm audit).

## Coste: Fluid compute frente a serverless clásico

> **Estimación, no medición real.** Estos números salen de `benchmarks/fluid_cost/`: el agente y el juez reales del repo, con el LLM y Raven **simulados** (1,2 s por llamada al LLM × 3, 2,0 s el juez) y precios de lista de Vercel que no coinciden entre sus propias páginas. **Pendiente de validar** con claves reales y en un despliegue real (ver abajo).

**Medido (simulado, 10 ejecuciones):** cada ejecución dura ~5,6 s de reloj y consume ~6 ms de CPU → la CPU trabaja un **0,1 %** del tiempo; el resto es esperar al LLM y al juez.

**Qué implica:** Fluid **no** deja de cobrar la espera; deja de cobrar la **CPU** durante la espera. La memoria se sigue pagando todo el tiempo, pero a una tarifa por GB-hora mucho menor. El ahorro sale casi entero de esa diferencia de tarifa; compartir instancia solo pesa con mucho tráfico.

| Ejecuciones/día | Clásico $/mes (2 GB × reloj, 0,18 $/GB-h) | Fluid $/mes, sin compartir | Fluid $/mes, compartiendo instancia | Clásico / Fluid |
|---|---|---|---|---|
| 200 | 3,36 $ | 0,34 $ | 0,34 $ | ~10× |
| 2.000 | 33,64 $ | 3,44 $ | 3,23 $ | ~10× |
| 20.000 | 336,37 $ | 34,41 $ | 19,37 $ | 10–17× |
| 200.000 | 3.363,71 $ | 344,11 $ | 28,49 $ | 10–118× |

Precios usados (todos parámetros del script, **por verificar**): clásico 0,18 $/GB-h (excedente del plan Pro); Fluid 0,221 $/h de CPU y 0,0183 $/GB-h de memoria (ejemplo de la documentación de Vercel; el blog da 0,0106 $/GB-h). El plan Pro incluye 1.000 GB-h al mes: **a 200 ejecuciones/día (~19 GB-h) ambos modelos quedan dentro de lo incluido**, así que la diferencia solo importa con volumen.

Límites de la estimación: la CPU simulada es una cota inferior (sin TLS, sockets, FastAPI ni Postgres); no se modelan arranques en frío, mínimos de facturación ni tiempo facturado tras la última petición.

**Cómo validarlo en real** (detalle en `benchmarks/fluid_cost/README.md`):

```bash
# 1. Latencias y CPU reales (claves en .env)
uv run python -m benchmarks.fluid_cost.measure --real --out benchmarks/fluid_cost/measurements-real.json
uv run python -m benchmarks.fluid_cost.report --from-json benchmarks/fluid_cost/measurements-real.json --legacy-price-per-gb-hour 0.18
# 2. En Vercel: dos despliegues (Fluid activado / desactivado), misma carga con load.py,
#    y comparar Usage → Functions en el panel (Active CPU y Provisioned Memory vs GB-hours).
```

Ajusta los flags exactos con `--help`; sube `RATE_LIMIT_PER_HOUR` en los despliegues de prueba para que no corte la carga.

## Estructura

```
api/index.py                 FastAPI (Vercel Python Function), rutas /api/py/*
src/trajectory_eval/         paquete: agentes, herramientas, juez Raven, BD, servicio, CLI
  judge_questions.json       preguntas del juez (editar aquí, no en código)
migrations/                  Alembic (esquema de Postgres)
scripts/spike_raven.py       validación del contrato de la Decisions API
tests/                       pytest (sqlite; fixtures de trayectorias buena/mala)
app/ components/ lib/        Next.js (UI, Auth.js, proxy firmado)
infra/terraform/             Vercel + Neon como código para el despliegue de un cliente
.github/                     CI, seguridad, migraciones manuales, Dependabot
docs/                        documentación
```

## Documentación

| Documento | Contenido |
|---|---|
| [docs/deploy-vercel.md](docs/deploy-vercel.md) | Despliegue paso a paso con Vercel CLI, en tu cuenta o en la del cliente |
| [docs/arquitectura.md](docs/arquitectura.md) | Componentes, flujo, datos, decisiones, variante corporativa |
| [docs/seguridad-y-costes.md](docs/seguridad-y-costes.md) | Modelo de amenazas, controles, costes, seguridad de CI/CD |
| [docs/sql-server.md](docs/sql-server.md) | SQL Server como almacén de resultados o como fuente de datos del agente |
| [infra/terraform/README.md](infra/terraform/README.md) | Terraform para Vercel + Neon |
| [docs/api-contract.md](docs/api-contract.md), [docs/api-contract-additions.md](docs/api-contract-additions.md) | Contrato HTTP de la API |
| [docs/internal-auth.md](docs/internal-auth.md) | Firma HMAC entre Next.js y la API cuando hay login |
