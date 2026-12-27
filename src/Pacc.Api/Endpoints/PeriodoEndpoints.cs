using Pacc.Api.Auth;
using Pacc.Application.Planning.Commands;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Api.Endpoints;

internal static class PeriodoEndpoints
{
    private const string Ruta = "/api/v1/periodos";

    internal static void MapPeriodos(this WebApplication app)
    {
        var grupo = app.MapGroup(Ruta).RequireAuthorization().WithTags("Periodos");
        grupo.MapGet("/reloj", (HttpContext http, AdministrarPeriodos servicio, CancellationToken ct) =>
            servicio.MilisegundosHastaMedianocheAsync(http.Sesion(), ct)).WithName("RelojFiscal")
            .WithSummary("Milisegundos hasta la próxima medianoche de Santo Domingo").Respuestas();
        grupo.MapGet("/ejercicios", (HttpContext http, AdministrarPeriodos servicio, CancellationToken ct) =>
            servicio.EjerciciosAsync(http.Sesion(), ct)).WithName("ListarEjercicios").Respuestas();
        grupo.MapGet("", (long? ejercicioId, HttpContext http, AdministrarPeriodos servicio, CancellationToken ct) =>
            servicio.ListarAsync(http.Sesion(), ejercicioId, ct)).WithName("ListarPeriodos").Respuestas();
        grupo.MapGet("/{id:long}", (long id, HttpContext http, AdministrarPeriodos servicio, CancellationToken ct) =>
            servicio.ConsultarAsync(http.Sesion(), id, ct)).WithName("ConsultarPeriodo").Respuestas();
        grupo.MapPost("", async (NuevoPeriodo datos, HttpContext http, AdministrarPeriodos servicio, CancellationToken ct) =>
        {
            var periodo = await servicio.CrearAsync(http.Sesion(), datos, ct);
            return TypedResults.Created($"{Ruta}/{periodo.PeriodoId}", periodo);
        }).WithName("CrearPeriodo").Respuestas();
        grupo.MapPut("/{id:long}/estado", (long id, CambioPeriodo datos, HttpContext http,
            AdministrarPeriodos servicio, CancellationToken ct) =>
            servicio.CambiarAsync(http.Sesion(), id, datos, ct)).WithName("CambiarEstadoPeriodo").Respuestas();
    }

    private static void Respuestas(this RouteHandlerBuilder route)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
            route.Produces<ApiProblem>(status, "application/problem+json");
    }
}
