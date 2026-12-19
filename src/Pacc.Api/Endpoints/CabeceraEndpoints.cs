using Pacc.Api.Auth;
using Pacc.Application.Planning.Commands;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Api.Endpoints;

internal static class CabeceraEndpoints
{
    internal const string Path = "/api/v1/requerimientos";

    internal static void MapCabeceras(this WebApplication app)
    {
        app.MapImportaciones();
        var group = app.MapGroup(Path).RequireAuthorization().WithTags("Requerimientos");
        group.MapGet("/{id}/lineas", (string id, HttpContext http, AdministrarLineas servicio, CancellationToken ct) =>
            servicio.ConsultarAsync(http.Sesion(), id, null, ct))
            .WithName("ConsultarLineas").WithSummary("Consultar el detalle de la última revisión del borrador").Respuestas();
        group.MapGet("/{id}/lineas/operaciones/{referencia:guid}", (string id, Guid referencia, HttpContext http,
            AdministrarLineas servicio, CancellationToken ct) =>
            servicio.ConsultarAsync(http.Sesion(), id, referencia, ct))
            .WithName("RecuperarLineas").WithSummary("Recuperar el detalle confirmado por el mismo sujeto").Respuestas();
        group.MapPut("/{id}/lineas", (string id, GuardarLineas datos, HttpContext http,
            AdministrarLineas servicio, CancellationToken ct) =>
            servicio.GuardarAsync(http.Sesion(), id, datos, ct))
            .WithName("GuardarLineas").WithSummary("Reemplazar las líneas de un borrador con una nueva revisión")
            .WithDescription("Incluir todas las líneas. Omitir lineaId solo en altas. Una lista vacía retira todas. " +
                "Precio y cantidades son texto decimal con máximo dos y cuatro posiciones respectivamente. " +
                "La revisión de insumo debe corresponder a la vigente hoy en Santo Domingo.")
            .Respuestas();

        group.MapGet("/opciones", (HttpContext http, AdministrarCabeceras servicio, CancellationToken ct) =>
            servicio.OpcionesAsync(http.Sesion(), ct))
            .WithName("OpcionesCabecera").WithSummary("Obtener periodos abiertos y referencias del planificador").Respuestas();

        group.MapGet("", (long? periodoId, HttpContext http, AdministrarCabeceras servicio, CancellationToken ct) =>
            servicio.ListarAsync(http.Sesion(), periodoId, ct))
            .WithName("ListarBorradores").WithSummary("Listar borradores del ámbito autorizado, por última modificación")
            .Respuestas();

        group.MapGet("/{id}", (string id, HttpContext http, AdministrarCabeceras servicio, CancellationToken ct) =>
            servicio.ConsultarAsync(http.Sesion(), id, null, ct))
            .WithName("ConsultarBorrador").WithSummary("Reabrir la última revisión de una cabecera en borrador").Respuestas();

        group.MapGet("/operaciones/{referencia:guid}", (Guid referencia, HttpContext http,
            AdministrarCabeceras servicio, CancellationToken ct) =>
            servicio.ConsultarAsync(http.Sesion(), null, referencia, ct))
            .WithName("RecuperarCabecera").WithSummary("Recuperar la confirmación del mismo usuario antes de reintentar")
            .Respuestas();

        group.MapPost("", async (DatosCabecera datos, HttpContext http, AdministrarCabeceras servicio, CancellationToken ct) =>
        {
            var guardada = await servicio.GuardarAsync(http.Sesion(), null, datos, ct);
            return TypedResults.Created($"{Path}/{guardada.RequerimientoId}", guardada);
        }).WithName("CrearBorrador").WithSummary("Crear un borrador con requerimientos.editar en el departamento asignado")
            .WithDescription("Enviar una referencia UUID nueva. Proyecto, fuente, área y responsable pueden quedar pendientes en borrador.")
            .Respuestas();

        group.MapPut("/{id}/cabecera", (string id, DatosCabecera datos, HttpContext http, AdministrarCabeceras servicio,
            CancellationToken ct) => servicio.GuardarAsync(http.Sesion(), id, datos, ct))
            .WithName("EditarCabecera").WithSummary("Sustituir los datos de cabecera conservando las líneas y el historial")
            .WithDescription("Conservar ejercicio, año, periodo y departamento. Incluir revisionEsperada y una nueva referencia UUID.")
            .Respuestas();
    }

    private static void Respuestas(this RouteHandlerBuilder route)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
            route.Produces<ApiProblem>(status, "application/problem+json");
    }
}
