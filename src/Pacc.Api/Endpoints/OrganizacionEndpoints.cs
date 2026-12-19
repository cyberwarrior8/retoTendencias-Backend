using Pacc.Api.Auth;
using Pacc.Application.Identity.Commands;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Api.Endpoints;

internal static class OrganizacionEndpoints
{
    private const string Path = "/api/v1/organizacion";

    internal static void MapOrganizacion(this WebApplication app)
    {
        var group = app.MapGroup(Path).RequireAuthorization().WithTags("Organizacion");
        group.MapGet("", (HttpContext http, bool? incluirInactivos, AdministrarOrganizacion servicio, CancellationToken ct) =>
            servicio.ListarAsync(http.Sesion(), incluirInactivos ?? false, ct)).WithName("ListarOrganizacion").Respuestas();
        group.MapGet("/{id:long}", (long id, HttpContext http, AdministrarOrganizacion servicio, CancellationToken ct) =>
            servicio.ConsultarAsync(http.Sesion(), id, ct)).WithName("ConsultarNodo").Respuestas();
        group.MapGet("/responsables", (HttpContext http, AdministrarOrganizacion servicio, CancellationToken ct) =>
            servicio.ResponsablesAsync(http.Sesion(), ct)).WithName("ListarResponsables").Respuestas();
        group.MapPost("", async (DatosNodo datos, HttpContext http, AdministrarOrganizacion servicio, CancellationToken ct) =>
        {
            var created = await servicio.GuardarAsync(http.Sesion(), null, datos, ct);
            return TypedResults.Created($"{Path}/{created.NodoId}", created);
        }).WithName("CrearNodo").Respuestas();
        group.MapPut("/{id:long}", (long id, DatosNodo datos, HttpContext http, AdministrarOrganizacion servicio,
            CancellationToken ct) => servicio.GuardarAsync(http.Sesion(), id, datos, ct))
            .WithName("EditarNodo").Respuestas();
        group.MapPut("/{id:long}/estado", (long id, EstadoNodo estado, HttpContext http, AdministrarOrganizacion servicio,
            CancellationToken ct) => servicio.CerrarAsync(http.Sesion(), id, estado, ct))
            .WithName("CerrarNodo").Respuestas();
    }

    private static void Respuestas(this RouteHandlerBuilder route)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
            route.Produces<ApiProblem>(status, "application/problem+json");
    }
}
