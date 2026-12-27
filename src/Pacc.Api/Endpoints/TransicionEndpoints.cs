using Pacc.Api.Auth;
using Pacc.Application.Approval.Commands;
using Pacc.Application.Approval.Contracts;

namespace Pacc.Api.Endpoints;

internal static class TransicionEndpoints
{
    internal static void MapTransiciones(this WebApplication app)
    {
        var group = app.MapGroup(CabeceraEndpoints.Path).RequireAuthorization().WithTags("Aprobaciones");
        group.MapPost("/{id}/acciones", (string id, AccionRequerimiento datos, HttpContext http,
            DecidirRequerimiento servicio, CancellationToken ct) =>
            servicio.EjecutarAsync(http.Sesion(), id, datos, ct))
            .WithName("DecidirRequerimiento").WithSummary("Enviar, aprobar en área o presupuesto, solicitar cambios, corregir o rechazar")
            .WithDescription("EnviarRevision y Corregir son acciones del planificador. AprobarArea requiere el director " +
                "asignado. AprobarPresupuesto requiere aprobaciones.aprobar_presupuesto de ámbito institucional y reserva " +
                "en todos los techos aplicables. Observar y Rechazar exigen motivo y el actor de la etapa. " +
                "Solo Observar exige ubicacion con seccion cabecera, linea o cantidad. Una cantidad requiere línea " +
                "y trimestre. Corregir requiere una explicación " +
                "si los datos no cambiaron. Utilice la revisión vigente y un UUID por operación.")
            .Respuestas();
        group.MapGet("/correcciones", (long? periodoId, HttpContext http, ConsultarSeguimiento servicio, CancellationToken ct) =>
            servicio.CorreccionesAsync(http.Sesion(), periodoId, ct))
            .WithName("ListarCorrecciones").WithSummary("Consultar devoluciones y rechazos del departamento").Respuestas();
        group.MapGet("/{id}/cronologia", (string id, HttpContext http, ConsultarSeguimiento servicio, CancellationToken ct) =>
            servicio.CronologiaAsync(http.Sesion(), id, ct))
            .WithName("CronologiaRequerimiento").WithSummary("Consultar las revisiones y sus motivos").Respuestas();
        group.MapGet("/{id}/detalle-revision", (string id, HttpContext http, ConsultarSeguimiento servicio, CancellationToken ct) =>
            servicio.DetalleAsync(http.Sesion(), id, ct))
            .WithName("DetalleRevision").WithSummary("Consultar el detalle vigente del requerimiento enviado").Respuestas();
        group.MapGet("/{id}/acciones/{referencia:guid}", (string id, Guid referencia, HttpContext http,
            DecidirRequerimiento servicio, CancellationToken ct) =>
            servicio.ConfirmacionAsync(http.Sesion(), id, referencia, ct))
            .WithName("ConfirmacionAccion").WithSummary("Recuperar la decisión confirmada del mismo actor").Respuestas();
        group.MapGet("/en-revision", (long? periodoId, HttpContext http, DecidirRequerimiento servicio, CancellationToken ct) =>
            servicio.BandejaAsync(http.Sesion(), "en_revision", periodoId, ct))
            .WithName("ListarEnRevision").WithSummary("Consultar envíos pendientes por ámbito y periodo").Respuestas();
        group.MapGet("/aprobados-area", (long? periodoId, HttpContext http, DecidirRequerimiento servicio, CancellationToken ct) =>
            servicio.BandejaAsync(http.Sesion(), "aprobado_area", periodoId, ct))
            .WithName("ListarAprobadosArea").WithSummary("Consultar aprobaciones de área pendientes de presupuesto").Respuestas();
    }

    private static void Respuestas(this RouteHandlerBuilder route)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
            route.Produces<ApiProblem>(status, "application/problem+json");
    }
}
