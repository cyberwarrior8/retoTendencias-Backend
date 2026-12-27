using Pacc.Api.Auth;
using Pacc.Application.Identity.Commands;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Api.Endpoints;

internal static class UsuarioEndpoints
{
    private const string Ruta = "/api/v1/usuarios";

    internal static void MapUsuarios(this WebApplication app)
    {
        app.MapGet("/api/v1/roles", (HttpContext http, AdministrarRoles servicio, CancellationToken ct) =>
            servicio.ListarAsync(http.Sesion(), ct)).RequireAuthorization()
            .WithTags("Usuarios").WithName("ListarRoles").Respuestas();
        var grupo = app.MapGroup(Ruta).RequireAuthorization().WithTags("Usuarios");
        grupo.MapPut("/{id:long}/acceso-inicial", (long id, EdicionAccesoInicial datos, HttpContext http,
            AdministrarRoles servicio, CancellationToken ct) =>
            servicio.EditarAccesoInicialAsync(http.Sesion(), id, datos, ct))
            .WithName("EditarAccesoInicial")
            .WithSummary("Asignar, cambiar o retirar el acceso de una cuenta pendiente sin emitir otra credencial")
            .Respuestas();
        grupo.MapPut("/{id:long}/permisos", (long id, AsignacionRol datos, HttpContext http,
            AdministrarRoles servicio, CancellationToken ct) =>
            servicio.AsignarAsync(http.Sesion(), id, datos, ct)).WithName("AsignarPermisos").Respuestas();
        grupo.MapGet("", (HttpContext http, AdministrarUsuarios servicio, CancellationToken ct) =>
            servicio.ListarAsync(http.Sesion(), ct)).WithName("ListarUsuarios").Respuestas();
        grupo.MapGet("/{id:long}", (long id, HttpContext http, AdministrarUsuarios servicio, CancellationToken ct) =>
            servicio.ConsultarAsync(http.Sesion(), id, ct)).WithName("ConsultarUsuario").Respuestas();
        grupo.MapPost("/clave", (AltaUsuario datos, HttpContext http, AdministrarUsuarios servicio, CancellationToken ct) =>
        {
            http.Response.Headers.CacheControl = "no-store";
            return servicio.PrepararAsync(http.Sesion(), datos, ct);
        }).WithName("PrepararUsuario").WithSummary("Preparar una cuenta y su contraseña de uso inicial").Respuestas();
        grupo.MapPost("", async (ConfirmacionClave datos, HttpContext http, AdministrarUsuarios servicio, CancellationToken ct) =>
        {
            var cuenta = await servicio.CrearAsync(http.Sesion(), datos, ct);
            var ruta = $"{Ruta}/{cuenta.Id}";
            return cuenta.Pendiente is null ? Results.Created(ruta, cuenta) : Results.Accepted(ruta, cuenta);
        }).WithName("CrearUsuario")
          .WithSummary("Confirmar la creación sin enviar una invitación")
          .Produces<Usuario>(201).Produces<Usuario>(202).Respuestas();
        grupo.MapPost("/{id:long}/clave", (long id, RevisionClave datos, HttpContext http,
            AdministrarUsuarios servicio, CancellationToken ct) =>
        {
            http.Response.Headers.CacheControl = "no-store";
            return servicio.PrepararCambioAsync(http.Sesion(), id, datos, ct);
        }).WithName("PrepararRestablecimientoTemporal").Respuestas();
        grupo.MapPost("/{id:long}/restablecer", async (long id, ConfirmacionClave datos, HttpContext http,
            AdministrarUsuarios servicio, CancellationToken ct) =>
        {
            var cuenta = await servicio.RestablecerAsync(http.Sesion(), id, datos, ct);
            return cuenta.Pendiente is null ? Results.Ok(cuenta) : Results.Accepted($"{Ruta}/{id}", cuenta);
        }).WithName("RestablecerClaveTemporal").Produces<Usuario>().Produces<Usuario>(202).Respuestas();
        grupo.MapPut("/{id:long}", (long id, EdicionUsuario datos, HttpContext http, AdministrarUsuarios servicio, CancellationToken ct) =>
            servicio.EditarAsync(http.Sesion(), id, datos, ct)).WithName("EditarUsuario").Respuestas();
        grupo.MapPost("/{id:long}/acciones", async (long id, AccionUsuario datos, HttpContext http,
            AdministrarUsuarios servicio, CancellationToken ct) =>
        {
            var cuenta = await servicio.EjecutarAsync(http.Sesion(), id, datos, ct);
            return cuenta.Pendiente is null ? Results.Ok(cuenta) : Results.Accepted($"{Ruta}/{id}", cuenta);
        }).WithName("CambiarAccesoUsuario").Produces<Usuario>().Produces<Usuario>(202).Respuestas();
    }

    private static void Respuestas(this RouteHandlerBuilder route)
    {
        foreach (var status in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
            route.Produces<ApiProblem>(status, "application/problem+json");
    }
}
