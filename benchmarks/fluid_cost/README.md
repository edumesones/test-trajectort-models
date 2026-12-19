# Fluid compute vs serverless "legacy": ¿cuánto cuesta una ejecución agente + juez?

Experimento pequeño y honesto para estimar cuánto más barato sale **Vercel Fluid compute**
(precio por *Active CPU*) frente al modelo serverless clásico (se paga **GB × segundos de
reloj**) para *esta* carga: una función que pasa casi todo su tiempo esperando respuestas HTTP
del LLM (OpenRouter) y del juez (Raven 1 vía Vercel AI Gateway).

> **Esto es una estimación, no una medición de la factura de Vercel.** Medimos en local cuánto
> tiempo de reloj y cuánta CPU consume una ejecución, y lo pasamos por un modelo de costes con
> precios de lista. La validación de verdad es desplegar y mirar *Usage* (ver más abajo).
> Los precios de Vercel que hemos encontrado no coinciden entre docs y blog y varían por región:
> **verifícalos en <https://vercel.com/docs/fluid-compute/pricing>**. Todos son parámetros.

## Qué se mide

`measure.py` ejecuta **en el mismo proceso** el código real: `ReactDemoAgent.run()` y
`RavenJudge.evaluate()`, N veces seguidas (más una ejecución de calentamiento que se descarta y
se reporta aparte: imports e inicializaciones). Por ejecución guarda:

- `wall_s`: tiempo de reloj (`time.perf_counter()`).
- `cpu_process_s`: CPU consumida por el proceso, `time.process_time()` = user + sys de **todos
  los hilos**. Es lo más parecido en local a lo que el contador de *Active CPU* vería en una
  instancia (incluiría trabajo de hilos en segundo plano). Es la que usa el modelo de costes.
- `cpu_thread_s`: `time.thread_time()`, sólo el hilo que llama. Sirve de control: si difiere
  mucho de la anterior, otro hilo está gastando CPU.
- `cpu_active_fraction = cpu / wall`, latencias de agente y juez, nº de llamadas al LLM, veredicto.

Ninguno de los dos relojes de CPU cuenta el tiempo bloqueado en `sleep()` o leyendo un socket:
justo lo que Fluid no cobra como CPU.

No entra en la medición: las escrituras en Postgres de `execute_run` (más espera de I/O, que
favorece a Fluid), el overhead de FastAPI/ASGI, los cold starts y, en modo simulado, el coste de
TLS/sockets/parseo HTTP.

## Por qué simular primero

- **Reproducible y gratis**: sin claves, sin gastar tokens, mismo resultado en cualquier máquina.
- **Aísla la variable que importa**: la latencia del upstream es un parámetro
  (`--llm-latency`, `--judge-latency`), así que se ve cómo escala el coste con la espera.
- **Ejecuta el código real**: el agente y el juez reales hablan con un upstream falso
  (`httpx.MockTransport`) inyectado por constructor (`ReactDemoAgent(client=OpenAI(...))`,
  `RavenJudge(client=httpx.Client(...))`). El LLM falso hace *tool call → tool call →
  respuesta final* y `/decisions` devuelve puntuaciones; cada respuesta duerme la latencia
  configurada (por defecto 1,2 s por llamada al LLM y 2,0 s el juez → ~5,6 s por ejecución).

Limitación: en simulado la CPU está algo infraestimada (sin TLS ni red reales y con payloads
pequeños). Por eso existe `--real`.

## Cómo ejecutarlo

Desde la raíz del repo:

```bash
# Medición simulada + modelo de costes + tabla; escribe measurements.json y results.md
uv run python -m benchmarks.fluid_cost.report

# Con un precio legacy que hayas verificado (no se asume ninguno por defecto)
uv run python -m benchmarks.fluid_cost.report --legacy-price-per-gb-hour <precio_verificado>

# Otros parámetros útiles
uv run python -m benchmarks.fluid_cost.report --runs 20 --llm-latency 2.5 --judge-latency 3 \
    --runs-per-day 2000 --window-hours 8 --preset blog --max-concurrency 30

# Reutilizar mediciones sin volver a medir
uv run python -m benchmarks.fluid_cost.report --from-json benchmarks/fluid_cost/measurements.json

# Sólo medir (JSON + CSV por ejecución)
uv run python -m benchmarks.fluid_cost.measure --runs 10 --csv benchmarks/fluid_cost/m.csv

# Tests
uv run pytest benchmarks/fluid_cost
```

Parámetros de precio (todos con `--help`):

| parámetro | por defecto | origen |
|---|---|---|
| `--preset docs` | CPU 0,221 $/h, memoria 0,0183 $/GB-h | ejemplo de las docs de Fluid (verificar) |
| `--preset blog` | memoria 0,0106 $/GB-h, CPU 0,1278 $/h | blog de Vercel; la CPU está **deducida** de "Standard 1 vCPU/2 GB al 100 % ≈ 0,149 $/h" suponiendo que incluye los 2 GB |
| `--cpu-price-per-hour`, `--memory-price-per-gb-hour` | — | sobrescriben el preset |
| `--legacy-price-per-gb-hour` | **sin valor** | a propósito: búscalo y verifícalo |
| `--legacy-memory-gb` / `--fluid-memory-gb` | 2 / 2 | máquina Standard |
| `--cpu-scale` | 1 | factor CPU local → vCPU de Vercel (una suposición) |
| `--idle-tail-s` | 0 | tiempo que una instancia sigue viva (y facturando memoria) tras su última petición; no confirmado |

### Modelo de costes (`cost_model.py`, funciones puras y testeadas)

- **Legacy**: `memoria_GB × horas_de_reloj × precio_GB_h`. (Comprobado contra el ejemplo de las
  docs: 1M invocaciones × 1 s ≈ 479,87 GB-h, que sale exacto con 1769 MB.)
- **Fluid**: `horas_CPU_activa × precio_CPU + memoria_GB × horas_instancia_viva × precio_memoria`.
- Horas de instancia viva, dos cotas:
  - *sin compartir* (peor caso): cada ejecución mantiene una instancia viva todo su tiempo de
    reloj → horas-memoria de Fluid = GB-h de legacy.
  - *compartiendo* (mejor caso): llegadas Poisson repartidas en `--window-hours` al día y una
    instancia absorbe todas las ejecuciones solapadas. Para un M/G/∞ el nº de ejecuciones en
    vuelo es Poisson(λ·W), así que la instancia está viva una fracción `1 − e^(−λW)` del tiempo
    (con tope de concurrencia `c`: `E[⌈L/c⌉]` instancias).
- **Precio de equilibrio**: el $/GB-h legacy por encima del cual Fluid sale más barato.

**Lectura clave**: sin solapamiento, Fluid es más barato si y sólo si
`p_legacy > p_memoria + p_CPU × (CPU/wall) / GB`. Con ~0,1 % de CPU activa el segundo término es
despreciable, así que el ahorro a poco tráfico ≈ `p_legacy / p_memoria_fluid`: se debe a que la
espera pasa a pagarse a la tarifa (barata) de memoria en vez de a la tarifa GB-h legacy, no a que
la espera salga gratis. El solapamiento (compartir instancia) sólo pesa con mucho tráfico.

## Ejecutarlo con claves reales

```bash
export OPENROUTER_API_KEY=...      # o en .env
export AI_GATEWAY_API_KEY=...
uv run python -m benchmarks.fluid_cost.report --real --runs 10
```

Usa latencias, TLS y payloads reales y **gasta tokens** (agente + juez por ejecución). Los
clientes se reutilizan entre ejecuciones, como en una instancia caliente.

## Validarlo en Vercel de verdad

1. **Dos despliegues** del mismo commit, uno con Fluid y otro sin él:
   - Dashboard: *Project Settings → Functions → Fluid Compute* (activar/desactivar y
     redesplegar), o
   - `vercel.json` con `"fluid": true` / `"fluid": false` en la raíz (**verificar** que la clave
     existe con ese nombre en la versión actual de la docs). En proyectos nuevos Fluid suele
     venir activado por defecto (verificar).
   - Mantén la misma memoria en ambos (en legacy, `memory` en `functions` de `vercel.json` o en
     Settings; en Fluid la da el tipo de máquina, Standard = 2 GB).
2. **Sube el rate limit** de la API en ambos (`RATE_LIMIT_PER_HOUR`, por defecto 20/h por IP)
   o el test de carga devolverá 429. Si la API exige la autenticación interna HMAC
   (`INTERNAL_API_SECRET`, ver `docs/internal-auth.md`), desactívala en estos despliegues de
   prueba o pasa las cabeceras con `--header NOMBRE:VALOR` (también puede haber un límite
   diario; revísalo en `api/index.py`).
3. **La misma carga** contra cada uno:

   ```bash
   uv run python -m benchmarks.fluid_cost.load https://<deploy-fluid>.vercel.app \
       --requests 50 --concurrency 5 --out load_fluid.json
   uv run python -m benchmarks.fluid_cost.load https://<deploy-legacy>.vercel.app \
       --requests 50 --concurrency 5 --out load_legacy.json
   ```

   (`--protection-bypass <token>` si tienes Deployment Protection.) Cada petición ejecuta agente
   y juez reales: gasta tokens. Prueba varias concurrencias (1, 5, 20) para ver el efecto de
   compartir instancia.
4. **Lee la factura**: *Usage → Functions* en el dashboard, para el intervalo de cada prueba.
   En Fluid: *Active CPU* y *Provisioned Memory*; en legacy: *Function Duration* (GB-h).
   Multiplica por los precios de tu plan/región y compáralo con `results.md`
   (con `--runs-per-day` escalado a tu prueba). Ten en cuenta que el dashboard agrega con
   retraso y que en el mismo proyecto puede haber más tráfico.

## Archivos

- `measure.py`: medición por ejecución (simulada o `--real`), JSON/CSV.
- `cost_model.py`: modelo de costes puro.
- `report.py`: mide → modelo → tabla en consola y `results.md`.
- `load.py`: cliente de carga async contra un despliegue.
- `test_cost_model.py`, `test_measure.py`: tests (`uv run pytest benchmarks/fluid_cost`).
