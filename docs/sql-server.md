# SQL Server

Dos casos distintos que conviene no mezclar:

- **(a)** SQL Server como **almacén de resultados** de esta aplicación (en lugar de Postgres).
- **(b)** SQL Server como **fuente de datos del cliente** que el agente consulta mediante una herramienta.

## (a) SQL Server como almacén de resultados

### Configuración

```bash
uv sync --extra mssql            # instala pyodbc (extra opcional `mssql`)
```

```dotenv
DATABASE_URL=mssql+pyodbc://usuario:contraseña@servidor.database.windows.net:1433/trajectory_eval?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=yes&TrustServerCertificate=no
```

- Caracteres especiales en la contraseña: codificados en URL (`@` → `%40`, etc.).
- Migraciones igual que con Postgres: `DATABASE_URL=... uv run alembic upgrade head`.
- Los tipos JSON se guardan como texto (`NVARCHAR(MAX)`) en SQL Server; no hay consultas dentro del JSON en la aplicación, así que no afecta.

### Requisito: Microsoft ODBC Driver 18

`pyodbc` es un wrapper: necesita el **driver ODBC nativo** (`msodbcsql18` + `unixODBC`) instalado en el sistema operativo. En Linux:

```bash
# Debian/Ubuntu (resumen; ver la guía oficial de Microsoft para el repo de paquetes)
ACCEPT_EULA=Y apt-get install -y msodbcsql18 unixodbc
```

### Consecuencia: no es una Vercel Function

El runtime Python de Vercel instala paquetes de `requirements.txt` pero **no permite instalar paquetes del sistema** como el driver ODBC, y `requirements.txt` no incluye el extra `mssql` a propósito. Por tanto, **con SQL Server como almacén, la API se ejecuta como contenedor**, no como función de Vercel:

| Opción | Cuándo |
|---|---|
| **Azure Container Apps** | Por defecto: escala a cero, integra VNet, Key Vault y Entra ID. |
| **Azure App Service (Linux, contenedor)** | Si el cliente ya estandariza en App Service. |
| ECS/Fargate, Cloud Run | Si el SQL Server está en otra nube u on-prem con VPN. |

El frontend puede seguir en Vercel apuntando a la API del contenedor (con `AUTH_ENABLED=true`, el proxy de Next.js firma las llamadas) o desplegarse también en Azure. Dockerfile de referencia (no incluido en el repo; adaptar):

```dockerfile
FROM python:3.13-slim
RUN apt-get update && apt-get install -y curl gnupg \
 && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc | gpg --dearmor -o /usr/share/keyrings/microsoft.gpg \
 && echo "deb [signed-by=/usr/share/keyrings/microsoft.gpg] https://packages.microsoft.com/debian/12/prod bookworm main" > /etc/apt/sources.list.d/mssql.list \
 && apt-get update && ACCEPT_EULA=Y apt-get install -y msodbcsql18 unixodbc \
 && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY api ./api
COPY migrations ./migrations
COPY alembic.ini ./
RUN uv sync --locked --no-dev --extra mssql
CMD ["uv", "run", "--no-dev", "uvicorn", "api.index:app", "--host", "0.0.0.0", "--port", "8000"]
```

(Verificar la URL del repositorio de Microsoft para la versión de Debian de la imagen.)

En Azure, preferible autenticación con **Managed Identity** frente a usuario/contraseña (`Authentication=ActiveDirectoryMsi` en la cadena ODBC; **verificar** con la versión del driver).

## (b) SQL Server como fuente de datos del agente

El caso habitual en clientes: "que el agente responda con nuestros datos". El agente recibe una **herramienta** (como `search_docs` en `tools.py`) que consulta SQL Server. El juez Raven evalúa entonces si usó bien esa herramienta.

### Reglas

1. **Usuario de solo lectura** dedicado, con `GRANT SELECT` únicamente sobre vistas o esquemas autorizados. Nada de `db_datareader` sobre toda la base, nunca `db_owner`.
2. **Consultas parametrizadas o vistas autorizadas.** La herramienta expone operaciones de negocio con parámetros tipados (`get_invoices(customer_id: int, year: int)`), no SQL. Internamente: `text("SELECT ... FROM dbo.v_invoices WHERE customer_id = :cid AND year = :y")` con parámetros enlazados.
3. **Nunca SQL libre generado por el LLM contra producción.** Un text-to-SQL abierto es una inyección por diseño (prompt injection → consultas arbitrarias, exfiltración, consultas que tumban el servidor). Si el cliente lo pide, solo contra una réplica de lectura, sobre vistas, con un usuario sin permisos fuera de ellas, validación del SQL (solo `SELECT`, lista de objetos permitidos) y revisión humana.
4. **Límites**: `TOP (N)` / `OFFSET ... FETCH` en todas las consultas, timeout de consulta (p. ej. `cursor.timeout` en pyodbc, o `Resource Governor` del lado del servidor), tamaño máximo de la respuesta que se devuelve al LLM (truncar y decirlo).
5. **Datos personales**: devolver al LLM solo las columnas necesarias; enmascarar (Dynamic Data Masking o en la vista) lo que no deba salir hacia el proveedor del modelo. Recordar que **la trayectoria completa se envía al juez** y se guarda en `runs.trajectory`.
6. **Auditoría**: registrar en logs cada llamada de la herramienta (parámetros, filas devueltas, latencia) con el `X-Request-Id`.

### Conectividad

| Escenario | Opción |
|---|---|
| **Azure SQL Database** | Firewall de Azure SQL. Las IPs de salida de Vercel no son fijas en planes estándar (Secure Compute, de Enterprise, da IPs dedicadas: **verificar** condiciones). En la práctica: API en Azure Container Apps con Private Endpoint hacia Azure SQL. |
| **SQL Server on-prem** | La API (o al menos la herramienta) corre **dentro de la red del cliente** o en una VNet conectada por VPN/ExpressRoute. No abrir el 1433 a Internet. |
| **Pasarela de datos** | Un servicio pequeño dentro de la red del cliente expone solo las operaciones de negocio por HTTPS (mTLS o token), y la herramienta del agente lo llama. Permite que el resto siga en Vercel: lo único que sale de la red del cliente son los resultados ya filtrados. |

```mermaid
sequenceDiagram
    autonumber
    participant A as Agente (API, Vercel o contenedor)
    participant L as LLM
    participant G as Pasarela de datos (red del cliente)
    participant S as SQL Server (usuario solo lectura)

    A->>L: tarea + esquema de herramientas
    L-->>A: tool call get_invoices(customer_id=42, year=2026)
    A->>A: valida tipos y rangos de los argumentos
    A->>G: HTTPS + token: get_invoices(42, 2026)
    G->>S: SELECT TOP (50) ... FROM dbo.v_invoices WHERE customer_id = ? AND year = ?  (timeout 5 s)
    S-->>G: filas
    G-->>A: JSON (columnas permitidas, truncado si excede)
    A->>L: resultado de la herramienta
    L-->>A: respuesta final
    Note over A: trayectoria → juez Raven → BD de resultados
```

Implementación: una nueva herramienta en `src/trajectory_eval/tools.py` (o en un módulo del cliente) registrada en el `ToolRegistry` del agente; la conexión a SQL Server se configura con su propia variable de entorno (no reutilizar `DATABASE_URL`, que es el almacén de resultados).
