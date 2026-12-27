using Pacc.Api.Auth;
using Pacc.Application.Notifications.Queries;

namespace Pacc.Api.Endpoints;

internal static class AvisoEndpoints
{
    internal static void MapAvisos(this WebApplication app)
    {
        var group = app.MapGroup("/api/v1/avisos").RequireAuthorization().WithTags("Avisos");
        group.MapGet("/gestion", (ConsultarAvisos servicio, HttpContext http, CancellationToken ct) =>
            servicio.GestionAsync(http.Sesion(), ct))
            .WithName("GestionAvisos").WithSummary("Consultar solicitudes sin asignación y entregas de la institución")
            .Respuestas();
        group.MapGet("", (long? antesDe, int? limite, ConsultarAvisos servicio, HttpContext http, CancellationToken ct) =>
            servicio.ListarAsync(http.Sesion(), antesDe, limite, ct))
            .WithName("ListarAvisos").WithSummary("Consultar avisos propios, del más reciente al más antiguo")
            .WithDescription("El valor siguiente se usa como antesDe. El límite predeterminado es 25 y el máximo 100.")
            .Respuestas();
        group.MapGet("/{id:long}", (long id, ConsultarAvisos servicio, HttpContext http, CancellationToken ct) =>
            servicio.LeerAsync(http.Sesion(), id, false, ct))
            .WithName("ConsultarAviso").WithSummary("Ver el aviso y el enlace autorizado sin marcarlo").Respuestas();
        group.MapPut("/{id:long}/lectura", (long id, ConsultarAvisos servicio, HttpContext http, CancellationToken ct) =>
            servicio.LeerAsync(http.Sesion(), id, true, ct))
            .WithName("MarcarAviso").WithSummary("Confirmar la lectura y conservar su primera fecha").Respuestas();
    }

    private static void Respuestas(this RouteHandlerBuilder route)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
            route.Produces<ApiProblem>(status, "application/problem+json");
    }
}
