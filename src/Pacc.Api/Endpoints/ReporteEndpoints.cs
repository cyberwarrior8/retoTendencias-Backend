using Pacc.Api.Auth;
using Pacc.Application.Reporting.Queries;

namespace Pacc.Api.Endpoints;

internal static class ReporteEndpoints
{
    internal static void MapReportes(this WebApplication app)
    {
        var grupo = app.MapGroup("/api/v1/reportes").RequireAuthorization().WithTags("Reportes");
        var opciones = grupo.MapGet("/opciones", (HttpContext http, ConsultarPanel servicio, CancellationToken ct) =>
            servicio.OpcionesAsync(http.Sesion(), ct)).WithName("OpcionesReporte")
            .WithSummary("Listar períodos y departamentos visibles para el usuario");
        var panel = grupo.MapGet("/panel", (long periodoId, long? departamentoId, int? trimestre, string? moneda,
            string? corte, HttpContext http, ConsultarPanel servicio, CancellationToken ct) =>
                servicio.EjecutarAsync(http.Sesion(), periodoId, departamentoId, trimestre, moneda, corte, ct))
            .WithName("PanelEjecucion").WithSummary("Conciliar el plan publicado y la ejecución registrada al corte")
            .WithDescription("Corte inclusivo ISO 8601 con zona. Trimestre del plan o fecha del pago. " +
                "Cumplimiento y días de primera recepción por trimestre de orden. Saldo por trimestre de factura. " +
                "Los porcentajes sin denominador y los indicadores sin datos se devuelven como null.");
        foreach (var ruta in new[] { opciones, panel })
            foreach (var estado in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
                ruta.Produces<ApiProblem>(estado, "application/problem+json");
    }
}
