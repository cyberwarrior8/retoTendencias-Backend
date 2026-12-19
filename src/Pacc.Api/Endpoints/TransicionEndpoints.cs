using Pacc.Api.Auth;
using Pacc.Application.Approval.Commands;
using Pacc.Application.Approval.Contracts;

namespace Pacc.Api.Endpoints;

internal static class TransicionEndpoints
{
    internal static void MapTransiciones(this WebApplication app)
    {
        var group = app.MapGroup(CabeceraEndpoints.Path).RequireAuthorization().WithTags("Aprobaciones");
        group.MapPost("/{id}/acciones", (string id, AccionRequerimiento datos, HttpContext http,
            DecidirRequerimiento servicio, CancellationToken ct) =>
            servicio.EjecutarAsync(http.Sesion(), id, datos, ct))
            .WithName("DecidirRequerimiento").WithSummary("Enviar a revisión o aprobar en el área sin reservar saldo")
            .WithDescription("EnviarRevision requiere requerimientos.enviar. AprobarArea requiere el director asignado " +
                "al área y aprobaciones.aprobar_area. Ambas usan la revisión vigente, un UUID por operación y motivo opcional.")
            .Respuestas();
        group.MapGet("/{id}/acciones/{referencia:guid}", (string id, Guid referencia, HttpContext http,
            DecidirRequerimiento servicio, CancellationToken ct) =>
            servicio.ConfirmacionAsync(http.Sesion(), id, referencia, ct))
            .WithName("ConfirmacionAccion").WithSummary("Recuperar la decisión confirmada del mismo actor").Respuestas();
        group.MapGet("/en-revision", (long? periodoId, HttpContext http, DecidirRequerimiento servicio, CancellationToken ct) =>
            servicio.BandejaAsync(http.Sesion(), "en_revision", periodoId, ct))
            .WithName("ListarEnRevision").WithSummary("Consultar envíos pendientes por ámbito y periodo").Respuestas();
        group.MapGet("/aprobados-area", (long? periodoId, HttpContext http, DecidirRequerimiento servicio, CancellationToken ct) =>
            servicio.BandejaAsync(http.Sesion(), "aprobado_area", periodoId, ct))
            .WithName("ListarAprobadosArea").WithSummary("Consultar aprobaciones de área pendientes de presupuesto").Respuestas();
    }

    private static void Respuestas(this RouteHandlerBuilder route)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
            route.Produces<ApiProblem>(status, "application/problem+json");
    }
}
