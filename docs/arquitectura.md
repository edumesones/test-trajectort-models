# Arquitectura

## Componentes

| Componente | Tecnología | Dónde vive | Responsabilidad |
|---|---|---|---|
| UI | Next.js 16 (App Router), Tailwind | raíz: `app/`, `components/`, `lib/` | Formulario de ejecución, historial, detalle con línea temporal de la trayectoria y criterios del juez. Modo mock (`NEXT_PUBLIC_USE_MOCK=1`). |
| Login (opcional) | Auth.js v5: Microsoft Entra ID, GitHub | `auth.ts`, `app/api/auth/`, `app/api/proxy/` | Sesión de usuario; proxy `/api/proxy/*` que firma las peticiones a la API (HMAC, [internal-auth.md](internal-auth.md)). |
| API | FastAPI | `api/index.py` (Vercel Python Function) | Rutas `/api/py/*`, límite por hora, presupuesto diario, verificación de firma, logs JSON con `X-Request-Id`. |
| Núcleo | paquete `trajectory_eval` | `src/trajectory_eval/` | Agente ReAct (`agents/`), herramientas (`tools.py`), juez Raven (`evaluator.py`), servicio (`service.py`), persistencia (`db.py`, `repository.py`), CLI. |
| Agente LLM | OpenRouter (API compatible con OpenAI) | externo | Modelo barato configurable (`AGENT_MODEL`). |
| Juez | Raven 1 (LangChain) en Vercel AI Gateway | externo | Decisions API: puntúa la trayectoria respecto a preguntas con niveles (`judge_questions.json`). |
| Almacén | Neon Postgres (Frankfurt), sqlite en local | externo | Ejecuciones y evaluaciones. Esquema con Alembic. |

## Flujo de una ejecución

```mermaid
sequenceDiagram
    autonumber
    participant B as Navegador
    participant N as Next.js
    participant A as FastAPI (función Python)
    participant DB as Neon Postgres
    participant OR as OpenRouter
    participant GW as AI Gateway (Raven 1)

    B->>A: POST /api/py/runs {task, agent}
    Note over B,A: con AUTH_ENABLED: B → N /api/proxy/runs → A con X-Auth-User + X-Internal-Auth
    A->>DB: ejecuciones recientes del cliente (límite/hora) y coste del día (presupuesto)
    alt límite o presupuesto superado
        A-->>B: 429
    end
    loop hasta respuesta final o AGENT_MAX_STEPS
        A->>OR: chat completion con herramientas
        OR-->>A: mensaje / tool calls
        A->>A: ejecuta herramienta (calculator, search_docs)
    end
    A->>GW: POST /v1/decisions {model, input: trayectoria, questions}
    GW-->>A: puntuación, confianza y probabilidades por pregunta
    A->>DB: INSERT run + evaluation (incluida la respuesta cruda)
    A-->>B: 201 RunRecord
```

La ejecución es **síncrona** dentro del límite de 60 s de la función (`maxDuration`). Si el agente o el juez fallan, la ejecución se guarda igualmente con `error`; si falla solo el juez, se puede re-evaluar después.

## Modelo de datos

```mermaid
erDiagram
    runs ||--o{ evaluations : "tiene"
    runs {
        uuid id PK
        timestamptz created_at
        text task
        string agent
        string agent_model
        jsonb trajectory "Trajectory serializada; NULL si el agente falló antes"
        string stop_reason
        int n_steps
        float latency_ms
        int prompt_tokens
        int completion_tokens
        float cost_usd
        text error
        string client_ip_hash "sha256(sal + IP)"
        string user_id "con login"
    }
    evaluations {
        uuid id PK
        uuid run_id FK
        timestamptz created_at
        string judge_model
        string verdict "pass / fail / unknown; NULL si falló"
        float score "0..1"
        text reasoning
        jsonb criteria "un CriterionResult por pregunta"
        jsonb raw "respuesta sin tocar del juez"
        float latency_ms
        text error
    }
```

`criteria` es una lista JSON de `{name, score (0..1), raw_score, confidence, probabilities[], evidence}`, una entrada por pregunta de `judge_questions.json` (`task_completion`, `tool_use`, `efficiency`). El veredicto global pasa con `score >= 0.5` (`PASS_THRESHOLD`). La trayectoria va en JSONB porque se lee entera y su forma evoluciona con los agentes; las columnas de métricas se extraen para listar y agregar sin parsear JSON.

## Decisiones de diseño

- **Paquete independiente de Vercel.** Toda la lógica está en `trajectory_eval`; `api/index.py` es una capa fina. El mismo código corre en la CLI, en tests, en uvicorn o en un contenedor. Cambiar de plataforma (ver variante corporativa) no toca el núcleo.
- **Se persiste la salida cruda del juez.** El contrato de la Decisions API no está confirmado y el parser es tolerante. Con `raw` guardado se puede re-parsear o auditar cualquier evaluación sin repetir llamadas.
- **Re-evaluación** (`POST /api/py/runs/{id}/evaluations`, opcionalmente con otro `judge_model`). Una ejecución tiene N evaluaciones: permite cambiar preguntas o juez y comparar sin volver a pagar el agente. La UI muestra la última.
- **Rate limit en base de datos.** Las instancias serverless no comparten memoria; la BD es el único estado compartido. Cuenta ejecuciones por IP con hash (o por usuario) en la última hora, con índice `(client_ip_hash, created_at)`. No es atómico (una ráfaga concurrente puede pasarse un poco), aceptable para una demo; la primera línea de defensa es el Firewall de Vercel.
- **Presupuesto diario** (`DAILY_BUDGET_USD`): suma `cost_usd` del día UTC y corta antes de llamar al LLM. Protege la cartera aunque el límite por IP se esquive rotando IPs.
- **Postgres sin pool en cliente** (`NullPool`) y con pooler de Neon: las funciones se congelan entre invocaciones; un pool local solo guarda sockets muertos.
- **Sin colas** en la demo: simplicidad. Para tareas largas, ver abajo.
- **Preguntas del juez en JSON**, no en código: se ajustan por cliente/caso de uso sin desplegar lógica nueva.

## Variante corporativa

Cuando el cliente exige que datos y modelos se queden en su perímetro, cada pieza tiene equivalente directo. El paquete Python no cambia; cambian el empaquetado (contenedor) y la configuración.

| Pieza (demo) | AWS | GCP | Azure |
|---|---|---|---|
| Next.js en Vercel | Amplify Hosting, o contenedor en ECS/App Runner detrás de CloudFront | Cloud Run (+ Cloud CDN) o Firebase App Hosting | Azure Static Web Apps / App Service / Container Apps |
| Función Python (FastAPI) | Lambda (Mangum / Lambda Web Adapter) o ECS Fargate / App Runner | Cloud Run | Azure Container Apps o App Service (Functions también posible) |
| Neon Postgres | RDS / Aurora PostgreSQL | Cloud SQL for PostgreSQL / AlloyDB | Azure Database for PostgreSQL Flexible Server (o Azure SQL, ver [sql-server.md](sql-server.md)) |
| Variables sensibles de Vercel | Secrets Manager / SSM Parameter Store | Secret Manager | Key Vault |
| Vercel Firewall | AWS WAF (+ Shield) | Cloud Armor | Azure Front Door WAF / Application Gateway WAF |
| Auth.js (Entra ID / GitHub) | Cognito federado con Entra/Okta, o Auth.js igual | Identity Platform / IAP | Entra ID nativo (Easy Auth en App Service/Container Apps) |
| Red pública | VPC privada, PrivateLink, endpoints de VPC | VPC, Private Service Connect, Serverless VPC Access | VNet, Private Endpoints, integración VNet |
| Ejecución síncrona | SQS + worker (Lambda/ECS), o Step Functions | Pub/Sub o Cloud Tasks + Cloud Run Jobs | Service Bus / Storage Queues + Container Apps Jobs |
| OpenRouter (agente) | Amazon Bedrock | Vertex AI | Azure OpenAI / Azure AI Foundry |
| Raven 1 en AI Gateway | **Sin equivalente directo dentro del perímetro**: Raven 1 se sirve en el AI Gateway de Vercel. Opciones: aceptar la llamada externa (solo sale la trayectoria), o sustituir el juez por un LLM-as-judge en Bedrock/Vertex/Azure OpenAI implementando la interfaz `Judge` (`src/trajectory_eval/judge.py`). | | |
| Logs JSON + OTel | CloudWatch / X-Ray / ADOT | Cloud Logging / Cloud Trace | Azure Monitor / Application Insights |
| Terraform (vercel + neon) | provider `aws` | provider `google` | provider `azurerm` |

Notas para la variante corporativa:

- **Ejecuciones largas**: con colas, `POST /runs` devuelve `202` con el id, un worker ejecuta agente y juez, y la UI consulta `GET /runs/{id}`. El modelo de datos ya admite ejecuciones sin evaluación y evaluaciones posteriores.
- **SSO**: Entra ID u Okta vía OIDC. Auth.js soporta ambos; en Azure se puede delegar a Easy Auth y propagar la identidad con la misma cabecera firmada.
- **Modelos en el perímetro**: el agente usa la API compatible con OpenAI, así que Azure OpenAI o un endpoint compatible de Bedrock/Vertex suele bastar con cambiar `OPENROUTER_BASE_URL`, la clave y `AGENT_MODEL` (**verificar** compatibilidad de tool calling del endpoint concreto).
