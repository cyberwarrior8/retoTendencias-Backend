using Pacc.Api.Auth;
using Pacc.Application.Audit.Queries;

namespace Pacc.Api.Endpoints;

internal static class AuditoriaEndpoints
{
    internal static void MapAuditoria(this WebApplication app)
    {
        var ruta = app.MapGet("/api/v1/auditoria", (string? actor, string? accion, string? desde, string? hasta,
            string? cursor, int? limite, HttpContext http, ConsultarAuditoria servicio, CancellationToken ct) =>
            servicio.EjecutarAsync(http.Sesion(), actor, accion, desde, hasta, cursor, limite, ct))
            .RequireAuthorization().WithTags("Auditoría").WithName("ConsultarAuditoria")
            .WithSummary("Consultar eventos confirmados de la institución como auditor")
            .WithDescription("Actor y acción exactos. Desde inclusivo y hasta exclusivo en ISO 8601 con zona. " +
                "Orden descendente por instante e identificador. Conserve los filtros y pase siguiente como cursor. " +
                "Límite de 1 a 100, predeterminado 25. Los campos restringidos no se incluyen en los valores.");
        foreach (var estado in new[] { 400, 401, 403, 422, 500, 503 })
            ruta.Produces<ApiProblem>(estado, "application/problem+json");
    }
}
