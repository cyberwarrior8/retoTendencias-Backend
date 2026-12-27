using System.Diagnostics;
using Pacc.Api.Auth;
using Pacc.Application;
using Pacc.Application.Catalog.Commands;
using Pacc.Application.Catalog.Contracts;

namespace Pacc.Api.Endpoints;

internal sealed record ProblemaCatalogo(int Status, string Code, string Title, string CorrelationId,
    string Estado, int Confirmadas, string Nivel, ErrorCatalogo[] Errores);

internal static class CatalogoEndpoints
{
    internal const string Path = "/api/v1/catalogo";
    private const string Problem = "application/problem+json";

    internal static void MapCatalogo(this WebApplication app)
    {
        var group = app.MapGroup(Path).RequireAuthorization().WithTags("Catalogo");
        group.MapGet("/insumos", (string? texto, string? codigo, DateOnly? fecha, string? vista, string? estado,
            int? pagina, int? tamano, HttpContext http, AdministrarCatalogo servicio, CancellationToken ct) =>
            servicio.ConsultarAsync(http.Sesion(), new(texto, codigo, fecha, vista, estado, pagina, tamano), ct))
            .WithName("ConsultarCatalogo")
            .WithSummary("Consultar insumos de la institución con catalogo.consultar")
            .WithDescription("Vista vigentes a la fecha indicada (por defecto hoy en Santo Domingo) o historial completo. " +
                "Texto busca en código y nombre. Código exacto y estado ACTIVO o INACTIVO. Página desde 1, tamaño 25, máximo 100.")
            .Respuestas();

        group.MapGet("/referencias", (HttpContext http, AdministrarCatalogo servicio, CancellationToken ct) =>
            servicio.ReferenciasAsync(http.Sesion(), ct))
            .WithName("ReferenciasCatalogo").WithSummary("Obtener códigos activos de la institución").Respuestas();

        group.MapGet("/referencias/gestion", (HttpContext http, AdministrarCatalogo servicio, CancellationToken ct) =>
            servicio.DirectorioAsync(http.Sesion(), ct))
            .WithName("GestionReferencias").WithSummary("Referencias activas e inactivas para administración").Respuestas();

        group.MapPut("/referencias/gestion", (CambioReferencia datos, HttpContext http,
            AdministrarCatalogo servicio, CancellationToken ct) => servicio.GuardarReferenciaAsync(http.Sesion(), datos, ct))
            .WithName("GuardarReferencia").WithSummary("Crear con revisión cero o actualizar por revisión").Respuestas();

        group.MapPost("/insumos", (DatosInsumo datos, HttpContext http, AdministrarCatalogo servicio, CancellationToken ct) =>
            Escribir(http, () => servicio.GuardarAsync(http.Sesion(), null, datos, ct), true))
            .WithName("CrearInsumo").WithSummary("Dar de alta un insumo sin revisión previa")
            .Produces<ResultadoCatalogo>(201).Respuestas(true);

        group.MapPut("/insumos/{codigo}", (string codigo, DatosInsumo datos, HttpContext http,
            AdministrarCatalogo servicio, CancellationToken ct) =>
            Escribir(http, () => servicio.GuardarAsync(http.Sesion(), codigo, datos, ct)))
            .WithName("EditarInsumo").WithSummary("Agregar una versión con revisionEsperada igual a revisionActual")
            .Produces<ResultadoCatalogo>().Respuestas(true);

        group.MapPost("/importaciones", (string referenciaOperacion, string formato, HttpContext http,
            AdministrarCatalogo servicio, CancellationToken ct) =>
            Escribir(http, () => servicio.ImportarAsync(http.Sesion(), referenciaOperacion, formato,
                http.Request.Body, http.Request.ContentLength, ct)))
            .WithName("ImportarCatalogo").WithSummary("Importar PACC-CAT-V1 con catalogo.administrar institucional")
            .WithDescription("Cuerpo binario sin multipart. Formato csv o xlsx. Hasta 5 000 000 bytes y 5 000 filas " +
                "de datos. Lote atómico. Repetir una referencia con el mismo contenido devuelve la confirmación original.")
            .Accepts<string>("text/csv", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "application/octet-stream")
            .Produces<ResultadoCatalogo>().Respuestas(true);

        group.MapGet("/importaciones/{id:guid}", (Guid id, HttpContext http, AdministrarCatalogo servicio,
            CancellationToken ct) => servicio.BuscarAsync(http.Sesion(), id, null, ct))
            .WithName("ConsultarImportacion").WithSummary("Consultar un lote confirmado con permiso de carga").Respuestas();

        group.MapGet("/importaciones", (string referenciaOperacion, HttpContext http, AdministrarCatalogo servicio,
            CancellationToken ct) => servicio.BuscarAsync(http.Sesion(), null, referenciaOperacion, ct))
            .WithName("RecuperarImportacion").WithSummary("Recuperar una operación confirmada antes de reintentar").Respuestas();
    }

    private static async Task<IResult> Escribir(HttpContext http, Func<Task<ResultadoCatalogo>> guardar, bool crear = false)
    {
        try
        {
            var lote = await guardar();
            return crear ? Results.Created($"{Path}/importaciones/{lote.ImportacionId}", lote) : Results.Ok(lote);
        }
        catch (ConflictoImportacion)
        {
            throw new FalloOperacion(409, "CONFLICTO_IDEMPOTENCIA", detalle:
                "La referencia ya identifica otra operación. Consulte la confirmación antes de reintentar.");
        }
        catch (FalloOperacion ex) when (ex.Status == 422)
        {
            return Rechazo(http, "ENTRADA_INVALIDA", "solicitud", ex.Detalle!, [new(0, ex.Campo!, "CAMPO_INVALIDO")]);
        }
        catch (CargaInvalida ex)
        {
            var error = ex.Errores[0];
            if (error.Campo == "archivo" || error.Codigo.StartsWith("PLANTILLA_VERSION_", StringComparison.Ordinal))
                return Rechazo(http, error.Codigo, "archivo",
                    "Use PACC-CAT-V1 en CSV o XLSX con hasta 5 000 000 bytes y 5 000 filas de datos.", ex.Errores);
            return Rechazo(http, "FILAS_INVALIDAS", "fila", "Corrija los valores indicados.", ex.Errores);
        }
    }

    private static IResult Rechazo(HttpContext http, string code, string nivel, string title,
        ErrorCatalogo[] errors) =>
        Results.Json(new ProblemaCatalogo(422, code, title, Activity.Current?.TraceId.ToString() ?? http.TraceIdentifier,
            "RECHAZADO", 0, nivel, errors), statusCode: 422, contentType: Problem);

    private static void Respuestas(this RouteHandlerBuilder route, bool escritura = false)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 500, 503 })
            route.Produces<ApiProblem>(status, Problem);
        if (escritura)
            route.Produces<ProblemaCatalogo>(422, Problem);
        else
            route.Produces<ApiProblem>(422, Problem);
    }
}
