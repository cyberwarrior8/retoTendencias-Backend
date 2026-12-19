using System.Diagnostics;
using Pacc.Api.Auth;
using Pacc.Application;
using Pacc.Application.Planning.Commands;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Api.Endpoints;

internal sealed record ProblemaImportacion(int Status, string Code, string Title, string CorrelationId,
    string Estado, int Confirmadas, string Nivel, int[] FilasValidadas, ErrorImportacion[] Errores);

internal static class ImportacionEndpoints
{
    internal const string Ruta = CabeceraEndpoints.Path + "/{id}/importaciones";
    private const string Problema = "application/problem+json";

    internal static void MapImportaciones(this WebApplication app)
    {
        var group = app.MapGroup(Ruta).RequireAuthorization().WithTags("Requerimientos");
        group.MapPost("/prevalidar", (string id, long revisionEsperada, Guid referenciaOperacion, string formato,
            HttpContext http, ImportarLineas servicio, CancellationToken ct) =>
            Procesar(http, servicio, id, revisionEsperada, referenciaOperacion, formato, null, null, ct))
            .WithName("PrevalidarRequerimiento")
            .WithSummary("Comprobar el archivo y mostrar el reemplazo propuesto sin guardar").Archivo();
        group.MapPost("", (string id, long revisionEsperada, Guid referenciaOperacion, string formato,
            string huellaValidacion, bool confirmarReemplazo, HttpContext http, ImportarLineas servicio, CancellationToken ct) =>
            Procesar(http, servicio, id, revisionEsperada, referenciaOperacion, formato, huellaValidacion, confirmarReemplazo, ct))
            .WithName("ImportarRequerimiento")
            .WithSummary("Confirmar el reemplazo atómico con la misma referencia, revisión, huella y archivo").Archivo();
        group.MapGet("/{referencia:guid}", (string id, Guid referencia, HttpContext http, ImportarLineas servicio,
            CancellationToken ct) => servicio.ConsultarAsync(http.Sesion(), id, referencia, ct))
            .WithName("ConsultarImportacionRequerimiento")
            .WithSummary("Recuperar el lote confirmado por el mismo usuario en el departamento autorizado").Respuestas();
    }

    private static async Task<IResult> Procesar(HttpContext http, ImportarLineas servicio, string id,
        long revision, Guid referencia, string formato, string? huella, bool? confirmar, CancellationToken ct)
    {
        try
        {
            return Results.Ok(await servicio.ProcesarAsync(http.Sesion(), id, revision, referencia, formato,
                http.Request.Body, http.Request.ContentLength, huella, confirmar, ct));
        }
        catch (ImportacionInvalida ex)
        {
            var archivo = ex.Nivel == "archivo";
            return Rechazo(http, archivo ? ex.Errores[0].Codigo : "FILAS_INVALIDAS",
                archivo ? "Use PACC-REQ-V1 en CSV o XLSX con hasta 5 000 000 bytes y 5 000 filas de datos."
                    : "Revise las filas indicadas. Ninguna se aplicó.", ex.Nivel, ex.FilasValidadas, ex.Errores);
        }
        catch (FalloOperacion ex) when (ex.Status == 422)
        {
            var codigo = ex.Codigo ?? "ENTRADA_INVALIDA";
            return Rechazo(http, codigo, ex.Detalle ?? "Revise la solicitud.", "solicitud", [],
                [new(0, ex.Campo ?? "solicitud", codigo)]);
        }
    }

    private static IResult Rechazo(HttpContext http, string codigo, string mensaje, string nivel,
        int[] validadas, ErrorImportacion[] errores) =>
        Results.Json(new ProblemaImportacion(422, codigo, mensaje, Activity.Current?.TraceId.ToString() ?? http.TraceIdentifier,
            "RECHAZADO", 0, nivel, validadas, errores), statusCode: 422, contentType: Problema);

    private static void Archivo(this RouteHandlerBuilder route) =>
        route.WithDescription("Cuerpo binario PACC-REQ-V1. Formato csv o xlsx, hasta 5 000 000 bytes y 5 000 filas. " +
                "La hoja Lineas declara la versión por fila o en Control. El ejercicio pertenece al borrador. " +
                "Revisar lineasAnteriores antes de enviar confirmarReemplazo=true. Se sustituyen todas las líneas.")
            .Accepts<string>("text/csv", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "application/octet-stream")
            .Produces<ResultadoImportacion>().Produces<ProblemaImportacion>(422, Problema).Respuestas();

    private static void Respuestas(this RouteHandlerBuilder route)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 500, 503 })
            route.Produces<ApiProblem>(status, Problema);
    }
}
