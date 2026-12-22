# PACC · retoTendencias-Backend

El [API Gateway y los cuatro microservicios](docs/GATEWAY.md) atienden al portal. Se conservan la URL pública, el proveedor OIDC, el contexto por institución y las transacciones de negocio. El directorio de acceso requiere la migración 039. La migración 040 crea un [esquema físico por institución](docs/DB-01-03.md) y traslada las filas existentes sin cambiar la URL de la API.

La [matriz de roles y permisos](docs/BE-01-04.md) describe la delegación, el alcance por departamento o institución y cómo comprobar la revocación con una sesión abierta.

La [guía de administración institucional](docs/BE-01-02.md) explica el alta, el ejercicio, la baja y la recuperación. El arranque local aplica las migraciones y prepara las instituciones sintéticas en la base de Compose. Una copia gestionada manualmente debe mantener su propio ciclo de migraciones.

La [guía de identidad de SEC-01-01](docs/SEC-01-01.md) explica la sesión OIDC y las cuentas de arranque. La [guía de usuarios de BE-01-03](docs/BE-01-03.md) cubre invitaciones, cambios de departamento, bloqueos y recuperación. Al actualizar desde una versión sin volumen de Keycloak, ejecute `python infra/dev.py down` antes de ejecutar `up`. El primer arranque importa el realm y los siguientes conservan las cuentas.

## Arranque local de INF-01-01

Desde la raíz del repositorio, con Git, Python 3.10+, SDK .NET 10 estable y Docker con Compose v2 o posterior en modo de contenedores Linux. Compruebe `docker info`, `docker compose version`, `python --version` y `dotnet --version`. El primer arranque necesita acceso a NuGet, Docker Hub, Quay y módulos de Go. Compilar MinIO puede tardar varios minutos.

```sh
python infra/dev.py verify
python infra/dev.py up
```

`verify` compila la solución, inicia la infraestructura, el gateway y cuatro procesos de negocio, prueba la API, detiene y recupera el Mailpit de este proyecto y comprueba cinco veces la disponibilidad. Deja los contenedores activos y termina su proceso de API. Ejecútelo con el puerto 15080 libre y sin otras pruebas de correo en curso. `up` también funciona directamente desde un clon nuevo y mantiene la API en primer plano. Espere el mensaje `{'status': 'ready'}`.

En otra terminal ejecute `python infra/dev.py check` para repetir el muestreo o `python infra/dev.py ps` para ver los contenedores. Detenga la API con Ctrl+C y ejecute `python infra/dev.py down` para retirar los contenedores conservando los volúmenes de PostgreSQL, Keycloak y MinIO.

| Servicio local | Acceso desde el host | Prueba de disponibilidad |
|---|---|---|
| API | [Proceso](http://127.0.0.1:15080/health) y [dependencias](http://127.0.0.1:15080/health/ready) | 200 con `alive` y 200 con `ready` |
| PostgreSQL 18.7 | 127.0.0.1:15432, base `pacc` | Inicio de sesión como `pacc_app` y lectura de A y B |
| Keycloak 26.8.2-3 | [Descubrimiento OIDC](http://127.0.0.1:18080/realms/pacc/.well-known/openid-configuration) | Emisor del realm `pacc` |
| MinIO | API 19000 y [consola](http://127.0.0.1:19001) | Respuesta de `/minio/health/ready` |
| Mailpit 1.35.1 | SMTP 11025 y [bandeja](http://127.0.0.1:18025) | Saludo SMTP 220 |

## Datos locales y diagnóstico

- `init`, `up` y `verify` generan un nombre de proyecto Compose y claves aleatorias en `.local/dev.env` y el realm en `.local/pacc-realm.json`. Conserve la carpeta privada e ignorada por Git. [El ejemplo](infra/.env.example) enumera las claves. No comparta archivos generados, volcados de variables ni la salida completa de Compose config.
- Las cuentas `planificador-a` y `planificador-b` usan `USER_A` y `USER_B` en el primer arranque. Cliente público `pacc-spa`, PKCE S256, retorno local en `http://localhost:5173/*`. El secreto `OIDC_USERS` corresponde al cliente confidencial de la API. La consola local de objetos usa `pacc-local` y `S3_PASSWORD`.
- PostgreSQL inicializa roles y [datos ficticios](tests/Fixtures/local.sql) solo con un volumen vacío. `postgres` administra, `pacc_migration` puede crear esquemas y `pacc_app` solo lee la tabla de demostración. Las claves son `PG_ADMIN`, `PG_MIGRATION` y `PG_APP`. Si pierde el archivo, recupérelo o use un nuevo proyecto Compose con volúmenes vacíos. Cambiar variables deja las credenciales anteriores en el volumen existente.
- Para revisar las dos instituciones ejecute `docker compose --env-file .local/dev.env -f infra/compose.yaml exec postgres psql -U pacc_app -d pacc -c "TABLE demo.instituciones"`. La tabla de ensayo contiene solo referencias ficticias a expedientes y destinatarios. Las migraciones funcionales comienzan en DB-01-01.
- Durante el inicio de Keycloak se espera un 503 transitorio. Si persiste, consulte `services` en la respuesta de disponibilidad y ejecute `docker compose --env-file .local/dev.env -f infra/compose.yaml logs --tail 30 keycloak` sustituyendo el nombre según corresponda. Si falla el arranque de Docker, revise el motor Linux, los puertos de la tabla y el acceso a registros. Si falla MinIO, repita `up` tras recuperar la conexión. Nunca use claves institucionales.

## Recuperación local

Cada copia nueva recibe sus propios volúmenes de PostgreSQL y MinIO. Al repetir el arranque, la misma copia conserva el nombre y las claves. Las configuraciones anteriores sin `COMPOSE_PROJECT_NAME` siguen usando `pacc-local`. Una variable de entorno del mismo nombre en la terminal tiene prioridad. Los puertos siguen siendo fijos, así que detenga la copia anterior con `python infra/dev.py down` antes de arrancar otra.

Si falla el acceso de `pacc_app`, revise el error de PostgreSQL. Para recuperar los datos anteriores, restaure el archivo de claves correspondiente y el nombre de proyecto que usaba ese volumen. Para empezar con datos nuevos, desde la copia afectada y con su proyecto identificado, ejecute en PowerShell lo siguiente.

```powershell
python infra/dev.py down
Remove-Item Env:COMPOSE_PROJECT_NAME -ErrorAction SilentlyContinue
Rename-Item .local/dev.env "dev-$([guid]::NewGuid()).env"
python infra/dev.py verify
```

Esto conserva las claves antiguas en la carpeta privada y deja intactos los volúmenes. No use `down -v` para resolver una discrepancia de claves.

## Estructura del código

[Pauta del equipo, revisión 9f7e80a](https://github.com/Camelliafara/reto-skill/blob/9f7e80a/orchestration/referencia/ARQUITECTURA_CODIGO_BACKEND.md). Abra [Pacc.sln](Pacc.sln). Las carpetas con `.gitkeep` reservan espacio para el primer archivo de cada módulo.

- `src/Pacc.SharedKernel` contiene los tipos compartidos. `Pacc.Domain` agrupa las reglas por contexto.
- `Pacc.Application` separa comandos, consultas, contratos y puertos. Los módulos consumen contratos públicos de otros contextos.
- `Pacc.Infrastructure` aloja persistencia y adaptadores. `Pacc.Api/Bootstrap` registra las implementaciones por servicio. Los proyectos en `src/Services` exponen sus propias rutas y `Pacc.Gateway` publica la entrada en 15080.
- `tests` separa arquitectura, integración, contratos, unitarias y fixtures. [BE-01-01](docs/BE-01-01.md) publica el [contrato OpenAPI v1](contracts/openapi.v1.json) y una consulta de ensayo en desarrollo.
- [Evidencia y límites de INF-01-01](docs/INF-01-01.md) incluye ESC-016 y las comprobaciones de revisión.
