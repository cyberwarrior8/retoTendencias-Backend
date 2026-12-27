using Pacc.Api.Auth;
using Pacc.Application.Budget.Commands;
using Pacc.Application.Budget.Contracts;

namespace Pacc.Api.Endpoints;

internal static class PresupuestoEndpoints
{
    internal static void MapPresupuesto(this WebApplication app)
    {
        var grupo = app.MapGroup("/api/v1/presupuesto").RequireAuthorization().WithTags("Presupuesto");
        grupo.MapGet("", (HttpContext http, AdministrarPresupuesto servicio, CancellationToken ct) =>
            servicio.AmbitosAsync(http.Sesion(), ct)).WithName("AmbitosPresupuestarios").Respuestas();

        var fiscal = grupo.MapGroup("/{ejercicioId:long}");
        fiscal.MapGet("/clasificadores", (long ejercicioId, HttpContext http, AdministrarPresupuesto servicio,
            CancellationToken ct) => servicio.CatalogoAsync(http.Sesion(), ejercicioId, ct))
            .WithName("CatalogoPresupuestario").Respuestas();
        fiscal.MapPost("/clasificadores/{tipo}", async (long ejercicioId, string tipo, DatosClasificador datos,
            HttpContext http, AdministrarPresupuesto servicio, CancellationToken ct) =>
            TypedResults.Created((string?)null,
                await servicio.GuardarClasificadorAsync(http.Sesion(), ejercicioId, tipo, null, datos, ct)))
            .WithName("CrearClasificador").Respuestas();
        fiscal.MapPut("/clasificadores/{tipo}/{id:long}", (long ejercicioId, string tipo, long id,
            DatosClasificador datos, HttpContext http, AdministrarPresupuesto servicio, CancellationToken ct) =>
            servicio.GuardarClasificadorAsync(http.Sesion(), ejercicioId, tipo, id, datos, ct))
            .WithName("EditarClasificador").Respuestas();
        fiscal.MapPost("/clasificaciones", async (long ejercicioId, DatosClasificacion datos, HttpContext http,
            AdministrarPresupuesto servicio, CancellationToken ct) => TypedResults.Created((string?)null,
                await servicio.GuardarClasificacionAsync(http.Sesion(), ejercicioId, null, datos, ct)))
            .WithName("CrearClasificacion").Respuestas();
        fiscal.MapPut("/clasificaciones/{id:long}", (long ejercicioId, long id, DatosClasificacion datos,
            HttpContext http, AdministrarPresupuesto servicio, CancellationToken ct) =>
            servicio.GuardarClasificacionAsync(http.Sesion(), ejercicioId, id, datos, ct))
            .WithName("EditarClasificacion").Respuestas();

        fiscal.MapGet("/techos", (long ejercicioId, HttpContext http, AdministrarPresupuesto servicio,
            CancellationToken ct) => servicio.ListarAsync(http.Sesion(), ejercicioId, ct))
            .WithName("ListarTechos").Respuestas();
        fiscal.MapPost("/techos", async (long ejercicioId, NuevoTecho datos, HttpContext http,
            AdministrarPresupuesto servicio, CancellationToken ct) => TypedResults.Created((string?)null,
                await servicio.CrearAsync(http.Sesion(), ejercicioId, datos, ct)))
            .WithName("CrearTecho")
            .WithDescription("INSTITUCIONAL, DEPARTAMENTAL, PROYECTO general o por fuente, o PARTICIPACION con departamento y proyecto. El importe debe respetar la distribución anual.")
            .Respuestas();
        fiscal.MapPut("/techos/{id:long}", (long ejercicioId, long id, CambioTecho datos, HttpContext http,
            AdministrarPresupuesto servicio, CancellationToken ct) =>
            servicio.EditarAsync(http.Sesion(), ejercicioId, id, datos, ct)).WithName("EditarTecho").Respuestas();
        fiscal.MapGet("/disponibilidad", (long ejercicioId, long departamentoId, long? proyectoId, long? fuenteId,
            HttpContext http, AdministrarPresupuesto servicio, CancellationToken ct) =>
            servicio.DisponibilidadAsync(http.Sesion(), ejercicioId, departamentoId, proyectoId, fuenteId, ct))
            .WithName("ConsultarDisponibilidad")
            .WithDescription("Devuelve institución y departamento. Si hay proyecto incluye su techo general, la participación del departamento y, si se indica, el techo por fuente.")
            .Respuestas();
    }

    private static void Respuestas(this RouteHandlerBuilder route)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
            route.Produces<ApiProblem>(status, "application/problem+json");
    }
}
