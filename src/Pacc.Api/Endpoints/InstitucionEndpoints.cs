using Pacc.Api.Auth;
using Pacc.Application.Identity.Commands;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Api.Endpoints;

internal static class InstitucionEndpoints
{
    private const string Path = "/api/v1/instituciones";

    internal static void MapInstituciones(this WebApplication app)
    {
        var group = app.MapGroup(Path).RequireAuthorization().WithTags("Instituciones");
        group.MapGet("", (HttpContext http, AdministrarInstituciones servicio, CancellationToken ct) =>
            servicio.ListarAsync(http.Sesion(), ct)).WithName("ListarInstituciones").Respuestas();
        group.MapGet("/{id:long}", (long id, HttpContext http, AdministrarInstituciones servicio, CancellationToken ct) =>
            servicio.ConsultarAsync(http.Sesion(), id, ct)).WithName("ConsultarInstitucion").Respuestas();
        group.MapPost("", async (DatosInstitucion datos, HttpContext http, AdministrarInstituciones servicio, CancellationToken ct) =>
        {
            var created = await servicio.GuardarAsync(http.Sesion(), null, datos, ct);
            return TypedResults.Created($"{Path}/{created.TenantId}", created);
        }).WithName("RegistrarInstitucion").Respuestas();
        group.MapPut("/{id:long}", (long id, DatosInstitucion datos, HttpContext http, AdministrarInstituciones servicio,
            CancellationToken ct) => servicio.GuardarAsync(http.Sesion(), id, datos, ct))
            .WithName("EditarInstitucion").Respuestas();
        group.MapPost("/{id:long}/ejercicios", (long id, PreparacionEjercicio datos, HttpContext http,
            AdministrarInstituciones servicio, CancellationToken ct) => servicio.PrepararAsync(http.Sesion(), id, datos, ct))
            .WithName("PrepararEjercicio").Respuestas();
        group.MapPut("/{id:long}/ejercicio-vigente", (long id, VigenciaEjercicio datos, HttpContext http,
            AdministrarInstituciones servicio, CancellationToken ct) => servicio.ActivarAsync(http.Sesion(), id, datos, ct))
            .WithName("EstablecerEjercicioVigente").Respuestas();
        group.MapPost("/{id:long}/administrador/clave", (long id, SolicitudAdministrador datos, HttpContext http,
            PrimerAdministrador servicio, CancellationToken ct) =>
        {
            http.Response.Headers.CacheControl = "no-store";
            return servicio.PrepararAsync(http.Sesion(), id, datos, ct);
        }).WithName("PrepararPrimerAdministrador").Respuestas();
        group.MapPost("/{id:long}/administrador", (long id, ConfirmacionClave datos, HttpContext http,
            PrimerAdministrador servicio, CancellationToken ct) =>
            servicio.ConfirmarAsync(http.Sesion(), id, datos, ct)).WithName("ConfirmarPrimerAdministrador").Respuestas();
        group.MapPut("/{id:long}/estado", (long id, EstadoInstitucion estado, HttpContext http, AdministrarInstituciones servicio,
            CancellationToken ct) => servicio.EstadoAsync(http.Sesion(), id, estado, ct))
            .WithName("CambiarEstadoInstitucion").Respuestas();
    }

    private static void Respuestas(this RouteHandlerBuilder route)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
            route.Produces<ApiProblem>(status, "application/problem+json");
    }
}
