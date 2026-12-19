using Pacc.Api.Auth;
using Pacc.Application.Planning.Commands;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Api.Endpoints;

internal static class VersionEndpoints
{
    internal static void MapVersiones(this WebApplication app)
    {
        app.MapGet("/api/v1/planes/periodos", (HttpContext http, GestionarVersiones servicio, CancellationToken ct) =>
            servicio.PeriodosAsync(http.Sesion(), ct)).RequireAuthorization().WithTags("Planes")
            .WithName("ListarPeriodosConPlan")
            .WithSummary("Listar los periodos que tienen versiones de plan en la institución")
            .Respuestas();
        var grupo = app.MapGroup("/api/v1/periodos/{id:long}/versiones").RequireAuthorization().WithTags("Planes");
        grupo.MapGet("", (long id, HttpContext http, GestionarVersiones servicio, CancellationToken ct) =>
            servicio.HistorialAsync(http.Sesion(), id, ct))
            .WithName("HistorialVersionesPlan")
            .WithSummary("Consultar las versiones por creación descendente, incluida la última y la publicada vigente")
            .Respuestas();
        grupo.MapGet("/{versionId:long}/comparar/{otraId:long}", (long id, long versionId, long otraId,
            HttpContext http, GestionarVersiones servicio, CancellationToken ct) =>
            servicio.CompararAsync(http.Sesion(), id, versionId, otraId, ct))
            .WithName("CompararVersionesPlan")
            .WithSummary("Comparar grupos y orígenes del mismo periodo desde versionId hasta otraId")
            .WithDescription("Devuelve altas, bajas y cambios por identidad de línea y trimestre con sus revisiones.")
            .Respuestas();
        grupo.MapPost("/{versionId:long}/recuperar", (long id, long versionId, RecuperarVersion datos,
            HttpContext http, GestionarVersiones servicio, CancellationToken ct) =>
            servicio.RecuperarAsync(http.Sesion(), id, versionId, datos, ct))
            .WithName("RecuperarVersionPlan")
            .WithSummary("Crear una candidata con el contenido de versionId y motivo obligatorio")
            .WithDescription("Indique la última versión del periodo y su revisión, la revisión del periodo y " +
                "un UUID por intención. La candidata conserva el corte y requiere aprobación y publicación propias.")
            .Respuestas();
        grupo.MapGet("/recuperaciones/{referencia:guid}", (long id, Guid referencia,
            HttpContext http, GestionarVersiones servicio, CancellationToken ct) =>
            servicio.ReciboAsync(http.Sesion(), id, referencia, ct))
            .WithName("ConsultarRecuperacionPlan")
            .WithSummary("Recuperar por UUID el contenido de la candidata creada por el propio administrador")
            .Respuestas();
        grupo.MapGet("/publicada", (long id, HttpContext http, DecidirVersion servicio, CancellationToken ct) =>
            servicio.VigenteAsync(http.Sesion(), id, ct))
            .WithName("ConsultarPublicacionPlan")
            .WithSummary("Consultar la publicación interna vigente del periodo, con su versión y su corte")
            .WithDescription("Devuelve 404 si aún no se publicó. El versionId enlaza el contenido y los orígenes sellados.")
            .Respuestas();
        var acciones = grupo.MapGroup("/{versionId:long}/acciones");
        acciones.MapPost("", (long id, long versionId, AccionVersion datos, HttpContext http,
            DecidirVersion servicio, CancellationToken ct) =>
            servicio.EjecutarAsync(http.Sesion(), id, versionId, datos, ct))
            .WithName("DecidirVersionPlan")
            .WithSummary("AprobarVersion o Publicar la última versión del periodo como autoridad institucional")
            .WithDescription("AprobarVersion requiere revisión 1 y planes.aprobar. Publicar requiere revisión 2, " +
                "planes.publicar y canal interno habilitado. UUID por decisión y comentario opcional. Sin envío externo.")
            .Respuestas();
        acciones.MapGet("", (long id, long versionId, HttpContext http, DecidirVersion servicio, CancellationToken ct) =>
            servicio.HistorialAsync(http.Sesion(), id, versionId, ct))
            .WithName("ListarDecisionesVersion")
            .WithSummary("Consultar las decisiones de autoridad por orden de revisión con planes.consultar")
            .Respuestas();
        acciones.MapGet("/{referencia:guid}", (long id, long versionId, Guid referencia, HttpContext http,
            DecidirVersion servicio, CancellationToken ct) =>
            servicio.ReciboAsync(http.Sesion(), id, versionId, referencia, ct))
            .WithName("ConsultarDecisionVersion")
            .WithSummary("Recuperar el recibo propio con el permiso de la acción original")
            .Respuestas();
    }

    private static void Respuestas(this RouteHandlerBuilder ruta)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
            ruta.Produces<ApiProblem>(status, "application/problem+json");
    }
}
