using Pacc.Api.Auth;
using Pacc.Application.Planning.Commands;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Api.Endpoints;

internal static class ConsolidacionEndpoints
{
    internal static void MapConsolidaciones(this WebApplication app)
    {
        var grupo = app.MapGroup("/api/v1/periodos/{id:long}").RequireAuthorization().WithTags("Planes");
        grupo.MapGet("/consolidaciones/elegibilidad", (long id, HttpContext http, ConsolidarPlan servicio,
            CancellationToken ct) => servicio.ElegibilidadAsync(http.Sesion(), id, ct))
            .WithName("ConsultarElegibilidadPlan")
            .WithSummary("Revisar solicitudes elegibles y exclusiones antes del corte")
            .WithDescription("Consulta informativa. El servidor vuelve a determinar las revisiones al consolidar.")
            .Respuestas();
        grupo.MapPost("/consolidaciones", (long id, GenerarConsolidacion datos, HttpContext http,
            ConsolidarPlan servicio, CancellationToken ct) => servicio.GenerarAsync(http.Sesion(), id, datos, ct))
            .WithName("GenerarConsolidacion")
            .WithSummary("Consolidar las aprobaciones de Presupuesto al corte del periodo")
            .WithDescription("Administrador institucional. Enviar la revisión del periodo y un UUID por operación. " +
                "Un reintento idéntico devuelve la misma versión. Importes en texto con dos decimales.")
            .Respuestas();
        grupo.MapGet("/consolidaciones/{referencia:guid}", (long id, Guid referencia, HttpContext http,
            ConsolidarPlan servicio, CancellationToken ct) => servicio.ConsultarAsync(http.Sesion(), id, referencia, ct))
            .WithName("ConsultarConsolidacion")
            .WithSummary("Recuperar el intento propio y su resultado por UUID")
            .WithDescription("Estados posibles: consolidado, fallido, en_proceso, sin_confirmar. " +
                "Solo consolidado tiene una versión confirmada.")
            .Respuestas();
        grupo.MapGet("/versiones/{versionId:long}", (long id, long versionId, HttpContext http,
            ConsolidarPlan servicio, CancellationToken ct) => servicio.VersionAsync(http.Sesion(), id, versionId, ct))
            .WithName("ConsultarVersionPlan")
            .WithSummary("Consultar el contenido inmutable de una versión con planes.consultar")
            .Respuestas();
    }

    private static void Respuestas(this RouteHandlerBuilder ruta)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
            ruta.Produces<ApiProblem>(status, "application/problem+json");
    }
}
