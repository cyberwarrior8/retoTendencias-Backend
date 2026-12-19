using Pacc.Api.Auth;
using Pacc.Application;
using Pacc.Application.Documents.Commands;
using Pacc.Application.Documents.Contracts;

namespace Pacc.Api.Endpoints;

internal static class DocumentoEndpoints
{
    internal static void MapDocumentos(this WebApplication app)
    {
        var grupo = app.MapGroup("/api/v1/expedientes/{id:long}").RequireAuthorization().WithTags("Documentos");
        var abrir = grupo.MapPost("/documentos/{documentoId:guid}/cargas",
            (long id, Guid documentoId, RegistrarCarga datos, GestionarDocumentos servicio, HttpContext http, CancellationToken ct) =>
                servicio.RegistrarAsync(http.Sesion(), id, documentoId, datos, ct))
            .WithName("RegistrarCargaDocumento").WithSummary("Registrar la intención antes de guardar el objeto")
            .WithDescription("UUID estable de documento y otro por intento. Revisión inicial 0. PDF o TXT UTF-8 de 1 a 5 000 000 bytes. SHA-256 hexadecimal.");
        var cargar = grupo.MapPut("/cargas/{referencia:guid}/contenido",
            (long id, Guid referencia, GestionarDocumentos servicio, HttpContext http, CancellationToken ct) =>
            {
                if (!string.Equals(http.Request.ContentType, "application/octet-stream", StringComparison.OrdinalIgnoreCase))
                    throw new FalloOperacion(415, "FORMATO_NO_ADMITIDO");
                return servicio.SubirAsync(http.Sesion(), id, referencia, http.Request.Body, http.Request.ContentLength, ct);
            })
            .WithName("SubirDocumento").WithSummary("Transferir y confirmar una versión tras verificar su contenido")
            .Accepts<byte[]>("application/octet-stream").Produces<Documento>();
        var confirmar = grupo.MapPost("/cargas/{referencia:guid}/confirmar",
            (long id, Guid referencia, GestionarDocumentos servicio, HttpContext http, CancellationToken ct) =>
                servicio.ConfirmarAsync(http.Sesion(), id, referencia, ct))
            .WithName("ConfirmarDocumento").WithSummary("Volver a comprobar la versión exacta sin repetir la transferencia");
        var recibo = grupo.MapGet("/cargas/{referencia:guid}",
            (long id, Guid referencia, GestionarDocumentos servicio, HttpContext http, CancellationToken ct) =>
                servicio.ReciboAsync(http.Sesion(), id, referencia, ct))
            .WithName("ConsultarCargaDocumento").WithSummary("Consultar el intento propio y su estado de confirmación");
        var lista = grupo.MapGet("/documentos",
            (long id, long? antesDe, int? limite, GestionarDocumentos servicio, HttpContext http, CancellationToken ct) =>
                servicio.ListarAsync(http.Sesion(), id, antesDe, limite ?? 10, ct))
            .WithName("ListarDocumentos").WithSummary("Consultar versiones y cargas propias por orden de registro descendente")
            .WithDescription("De 1 a 20 registros. Use siguiente como antesDe. La vigencia se evalúa en Santo Domingo con fechas inclusivas.");
        var descarga = grupo.MapGet("/documentos/{documentoId:guid}/versiones/{version:long}/contenido",
            async (long id, Guid documentoId, long version, GestionarDocumentos servicio, HttpContext http, CancellationToken ct) =>
            {
                var archivo = await servicio.DescargarAsync(http.Sesion(), id, documentoId, version, ct);
                http.Response.Headers.CacheControl = "private, no-store";
                http.Response.Headers.XContentTypeOptions = "nosniff";
                return Results.File(archivo.Contenido, "application/octet-stream", archivo.Nombre);
            })
            .WithName("DescargarDocumento").WithSummary("Descargar como adjunto la versión indicada, incluso histórica o vencida")
            .Produces<byte[]>(200, "application/octet-stream");
        foreach (var ruta in new[] { abrir, cargar, confirmar, recibo, lista, descarga })
            foreach (var status in new[] { 400, 401, 403, 404, 409, 413, 415, 422, 500, 503 })
                ruta.Produces<ApiProblem>(status, "application/problem+json");
    }
}
