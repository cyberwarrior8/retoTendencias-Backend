# Puerta de enlace y servicios de PACC

## Alcance de la decisión

RNF-001 y RNF-011. La SPA conserva una entrada HTTP en `http://127.0.0.1:15080/api/v1`. [Pacc.Gateway](../src/Pacc.Gateway/Program.cs) usa YARP para enviar la solicitud al servicio dueño del prefijo. Solo reenvía a destinos de configuración y transmite los cuerpos y las respuestas de descarga sin convertirlos a JSON. No reintenta operaciones de escritura. [Referencia del adaptador HTTP de YARP](https://learn.microsoft.com/aspnet/core/fundamentals/servers/yarp/direct-forwarding?view=aspnetcore-10.0).

| Proceso ASP.NET | Rutas relativas a la entrada | Responsabilidad |
|---|---|---|
| [Identity](../src/Services/Pacc.Identity/Program.cs) | acceso, sesion, instituciones, organizacion, usuarios, roles | Directorio, membresía y administración |
| [Planning](../src/Services/Pacc.Planning/Program.cs) | periodos, planes, catalogo, presupuesto, requerimientos | Captura, techos, aprobación, consolidación y versiones. DGCP en desarrollo |
| [Purchasing](../src/Services/Pacc.Purchasing/Program.cs) | compras, expedientes | Procesos, solicitudes, ejecución y documentos de MinIO |
| [Reporting](../src/Services/Pacc.Reporting/Program.cs) | reportes, auditoria, avisos | Panel, exportación, lectura auditora y entrega de avisos |

Cada proyecto compila sus propios endpoints y se puede publicar con `dotnet publish`. El [host compartido](../src/Services/ServiceHost.cs) exige una clave interna distinta por proceso. El gateway reemplaza los encabezados internos y comunica la IP observada. Cada servicio valida el token OIDC, la membresía y el ámbito de las operaciones protegidas. La cuenta de plataforma conserva el registro de instituciones sin acceso a los módulos de una institución. El gateway carece de referencias a los proyectos de negocio y de configuración de PostgreSQL.

La instalación de ensayo comparte PostgreSQL y los adaptadores de persistencia. Cada institución dispone de [tablas físicas en su propio esquema](DB-01-03.md) desde la migración 040. La escritura de la bitácora conserva la transacción del cambio. Los cálculos, las reservas y los vínculos con el plan mantienen sus restricciones actuales. La separación es de servicios y procesos. No se migraron los datos a bases independientes. El proyecto combinado `Pacc.Api` permite exportar el contrato completo y ejecutar pruebas de compatibilidad. El arranque normal usa el gateway.

## Acceso al portal

El formulario de Keycloak admite el parámetro opcional `pacc_tema` del portal. Solo acepta `light`, `dark` y `system`. Sin valor o con un valor desconocido se usa el tema claro. El modo `system` responde a los cambios del dispositivo. El tema viaja en el contexto de la pestaña para conservarlo si se corrige el formulario. No interviene en la autenticación, la selección de institución ni los permisos. La instalación actualiza juntos `login.ftl`, `access.js` y `access.css` del tema `pacc` y renueva la caché de temas, sin migraciones de datos.

1. La SPA abre directamente el formulario PACC de Keycloak. En la entrada institucional, el tema envía `POST /api/v1/acceso/institucion` con `{"institucion":"Institución A"}`. La [función de base de datos](../src/Pacc.Infrastructure/Persistence/Migrations/039_acceso.sql) compara la sigla (código registrado) o el nombre completo, sin distinguir mayúsculas y quitando espacios exteriores. Requiere una sola coincidencia activa con configuración vigente. En alta, edición y reactivación, la API serializa las escrituras del directorio y comprueba dentro de la transacción que el código y el nombre resuelven a la propia institución. Un conflicto revierte el cambio con 409 `ACCESO_AMBIGUO` en el campo afectado. El operador debe corregir el dato antes de repetir. Solo son públicas las entradas activas. Al dar de alta o reactivar un código permanente también se reservan los nombres actuales de instituciones inactivas, porque estos no se pueden editar antes de la reactivación. La desactivación permite resolver conflictos históricos. El directorio público sigue devolviendo el mismo resultado para una entrada desconocida o ambigua. [Regresión QA-ACC-01](../tests/Pacc.IntegrationTests/test_instituciones.py).
2. El resultado se limita a `{"codigo":"A"}` o `{"codigo":null}`. Una entrada inexistente, ambigua o inactiva impide continuar. La consulta pública no devuelve usuarios, nombre, dominio, parámetros ni ID interno. La API limita el directorio por IP a 60 solicitudes por minuto. Una consulta inválida da 400, el límite da 429 y una indisponibilidad da 503.
3. El tema consulta de nuevo al enviar, con la referencia de la pestaña y el código esperado. Keycloak recibe las credenciales y gestiona el segundo factor cuando proceda. Al volver, la SPA confirma la referencia con el token de acceso en `POST /api/v1/acceso/seleccion`. Identidad valida la membresía antes de entregar la sigla. La entrada de plataforma omite ambos pasos.
4. El portal envía `X-Pacc-Entrada` en `GET /api/v1/sesion`. El valor es `institucion.A` para el ejemplo o `plataforma` para el registro global. El servicio de identidad publicado por el gateway rechaza con 403 la ausencia de selección y los cruces entre cuentas y entradas. El encabezado limita el acceso. La identidad y los permisos surgen de la sesión verificada. El host de compatibilidad sin gateway admite clientes antiguos sin encabezado.

El documento de desarrollo en `/openapi/v1.json` del gateway exige `X-Pacc-Entrada` y excluye la ruta de ejemplo del host de compatibilidad. Si el nombre de una institución coincide con la sigla de otra, la consulta ambigua no permite continuar. Una vez identificado un nombre completo único, la sesión coteja el código resuelto con la institución activa del usuario.

## Entorno local y recuperación

El arranque admite los ajustes locales `Planes__PublicacionInterna` para Planning y `Avisos__Puerto` y `Reportes__Fuente` para Reporting. Los cambios requieren reiniciar los servicios.

Desde la raíz con las dependencias del [arranque local](../README.md), ejecute `python infra/dev.py up`. Se aplican las migraciones pendientes y se reservan puertos internos de loopback. [El supervisor](../infra/services.py) genera claves efímeras, limita las variables por servicio y vuelve a iniciar los procesos detenidos en el mismo puerto. Solo Purchasing recibe la configuración de objetos y solo Identity la credencial de gestión de usuarios. Para los adjuntos se requiere el [aprovisionamiento de MinIO](INF-02-01.md).

- `python infra/dev.py check` consulta cinco veces la disponibilidad. `/health` indica que el gateway responde. `/health/ready` agrega las comprobaciones y enumera las dependencias caídas con 503. El resto de los servicios puede seguir respondiendo.
- Para detener los cinco procesos use Ctrl+C en el supervisor o `python infra/dev.py stop` desde otra terminal. Tras el cierre, `python infra/dev.py serve` usa los binarios y contenedores ya preparados. `python infra/dev.py down` retira los contenedores y conserva los volúmenes.
- Para revertir, detener primero el portal actualizado y el gateway. Reponer las versiones compatibles. Si se desea regresar a una versión anterior a 039, revertir primero [la migración 040](DB-01-03.md#actualización-y-recuperación-de-040). En bases administradas manualmente, aplicar a continuación [039_acceso.down.sql](../src/Pacc.Infrastructure/Persistence/Migrations/039_acceso.down.sql) con el rol de migración en una transacción. En la base sintética gestionada por dev.py registrar también la reversión en `pacc_dev.migracion`. El descenso de 039 elimina únicamente la función de búsqueda.
- Para despliegues fuera de loopback se requieren destinos HTTPS, red privada y claves internas administradas. La configuración de cada destino corresponde a `Services__Identity__Address` y `Services__Identity__Key`, sustituyendo Identity por el servicio. En cada servicio se configura su `GatewayKey`. El gateway y los servicios requieren `Oidc__Issuer` para identificar el origen de Keycloak. En Keycloak configure `PACC_API` con la URL pública del gateway hasta `/api/v1` y `PACC_REALM` con el nombre del realm del portal (por defecto `pacc`). Vea [la guía del tema](SEC-01-01.md). Este ensayo local no certifica un despliegue de producción.

## Comprobación

Con Docker, .NET 10 y los [requisitos de integración](QA-01-02.md), ejecutar desde la raíz.

```powershell
dotnet build Pacc.sln -warnaserror
python -B tests/Pacc.ArchitectureTests/test_layers.py -v
python -B tests/Pacc.ContractTests/test_contract.py
python -B tests/Gateway/test_gateway.py -v
$env:PACC_GATEWAY = "1"
python -B tests/Pacc.IntegrationTests/test_oidc.py -v
```

Con `PACC_GATEWAY=1` solo Reporting recibe la ruta `Reportes__Fuente`. En modo directo la recibe la API de ensayo. Tiene prioridad la configuración del caso y después el valor del entorno. Cuando ambos faltan, incluso al medir cobertura en macOS, el ensayo usa `/System/Library/Fonts/Supplemental/Arial.ttf`. En Windows y Linux se aplican los [valores del servicio](BE-09-04.md). Si la fuente no está instalada, defina una ruta absoluta a un archivo TrueType disponible y apto para incrustar antes de ejecutar `python -B tests/Pacc.IntegrationTests/test_exportaciones.py -v`.

Si se compiló con `-c Release`, usar `$env:PACC_TEST_RELEASE = "1"` en la terminal de pruebas. El ensayo del gateway utiliza PostgreSQL desechable, prueba códigos, nombres, duplicados, bajas y el rechazo de rutas protegidas, interrumpe Reporting y lo reinicia sin sustituir Identity. La prueba OIDC comprueba ámbito, acceso sin selección, origen, expiración y revocación. La suite de entrada del frontend añade el proveedor real, los cruces de cuenta y la validación de accesibilidad.
