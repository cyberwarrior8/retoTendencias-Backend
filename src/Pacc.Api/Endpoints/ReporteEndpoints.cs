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
        var compras = grupo.MapGet("/compras", (long periodoId, long? departamentoId, int? trimestre, string? moneda,
            string? corte, long? proyectoId, string? proveedor, long? partidaId, int? pagina, int? limite,
            HttpContext http, ConsultarCompras servicio, CancellationToken ct) =>
                servicio.EjecutarAsync(http.Sesion(), periodoId, departamentoId, trimestre, moneda, corte,
                    proyectoId, proveedor, partidaId, pagina, limite, ct))
            .WithName("ReporteCompras").WithSummary("Consultar documentos y totales por etapa del período")
            .WithDescription("Una fila por documento en orden de fecha e ID. El proyecto debe estar entre los orígenes. " +
                "Proveedor exacto y partida de la orden. Trimestre de fecha fiscal. Límite 1 a 100, 25 por defecto. " +
                "Conserve filtros y corte ISO con zona para las páginas posteriores a la primera.");
        var archivo = grupo.MapGet("/compras/exportar", async (long periodoId, long? departamentoId, int? trimestre,
            string? moneda, string? corte, long? proyectoId, string? proveedor, long? partidaId, string? formato,
            string? versionPlantilla, HttpContext http, ExportarCompras servicio, CancellationToken ct) =>
            {
                http.Response.Headers.CacheControl = "private, no-store";
                http.Response.Headers.XContentTypeOptions = "nosniff";
                var datos = await servicio.DescargarAsync(http.Sesion(), periodoId, departamentoId, trimestre, moneda,
                    corte, proyectoId, proveedor, partidaId, formato, versionPlantilla, ct);
                return Results.File(datos.Contenido, datos.Medio, datos.Nombre);
            }).WithName("ExportarCompras").WithSummary("Descargar todas las filas del reporte al mismo corte")
            .WithDescription("Corte y formato obligatorios. Use csv, xlsx, pdf o digecog (CSV de ensayo DIGECOG-DEMO-1 solo en desarrollo). " +
                "Conserve los filtros. La paginación no afecta al archivo.")
            .Produces<byte[]>(200, "text/csv", "application/pdf", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
        foreach (var ruta in new[] { opciones, panel, compras, archivo })
            foreach (var estado in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
                ruta.Produces<ApiProblem>(estado, "application/problem+json");
    }
}
