using System.Text.Json;
using Pacc.Api.Auth;
using Pacc.Application.Interoperability.Commands;
using Pacc.Application.Interoperability.Contracts;

namespace Pacc.Api.Endpoints;

internal static class DgcpEndpoints
{
    internal static void MapDgcp(this WebApplication app)
    {
        var grupo = app.MapGroup("/api/v1/periodos/{id:long}/versiones/{versionId:long}/dgcp")
            .RequireAuthorization().WithTags("DGCP · simulador local");
        grupo.MapPost("", (long id, long versionId, SolicitudDgcp datos, HttpContext http, ExportarDgcp servicio,
            CancellationToken ct) => servicio.GenerarAsync(http.Sesion(), id, versionId, datos, ct))
            .WithName("GenerarMuestraDgcp").WithSummary("Preparar el archivo local de la publicación vigente")
            .WithDescription("PACC-DGCP-ENSAYO-V1, revisión 3. Repetir el mismo UUID conserva el resultado original. Sin envío externo.")
            .RespuestasDgcp();
        grupo.MapGet("/{referencia:guid}", (long id, long versionId, Guid referencia, HttpContext http,
            ExportarDgcp servicio, CancellationToken ct) =>
            servicio.ReciboAsync(http.Sesion(), id, versionId, referencia, ct))
            .WithName("ConsultarGeneracionDgcp").WithSummary("Consultar el intento propio y su diagnóstico")
            .RespuestasDgcp();
        grupo.MapGet("/{referencia:guid}/archivo", async (long id, long versionId, Guid referencia, HttpContext http,
            ExportarDgcp servicio, CancellationToken ct) =>
        {
            var archivo = await servicio.ArchivoAsync(http.Sesion(), id, versionId, referencia, ct);
            http.Response.Headers.CacheControl = "no-store";
            return Results.File(archivo, "application/json", $"dgcp-ensayo-{versionId}-{referencia}.json");
        }).WithName("DescargarMuestraDgcp").WithSummary("Descargar el JSON de ensayo preparado en un intento propio")
            .WithDescription("Archivo UTF-8 de ensayo con cabecera y orígenes trimestrales según PACC-DGCP-ENSAYO-V1.")
            .Produces<JsonElement>(200, "application/json").RespuestasDgcp();
        grupo.MapPost("/validar", (long id, long versionId, JsonElement archivo, HttpContext http,
            ExportarDgcp servicio, CancellationToken ct) => servicio.ValidarAsync(http.Sesion(), id, versionId, archivo, ct))
            .WithName("ValidarMuestraDgcp").WithSummary("Contrastar el JSON local con el corte publicado sin guardar la entrada")
            .WithDescription("El cuerpo es el archivo completo. Devuelve valido y, si corresponde, el primer código y la ruta del campo.")
            .RespuestasDgcp();
    }

    private static void RespuestasDgcp(this RouteHandlerBuilder ruta)
    {
        foreach (var estado in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
            ruta.Produces<ApiProblem>(estado, "application/problem+json");
    }
}
