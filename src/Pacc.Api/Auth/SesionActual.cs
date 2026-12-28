using System.Security.Claims;
using Microsoft.AspNetCore.Authorization;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;
using Pacc.Infrastructure.Identity;

namespace Pacc.Api.Auth;

internal sealed class RequiereSesion : IAuthorizationRequirement { }

internal sealed class VerificarSesion(IMembresias membresias, IInstituciones instituciones, Cierres cierres)
    : AuthorizationHandler<RequiereSesion>
{
    protected override async Task HandleRequirementAsync(AuthorizationHandlerContext context, RequiereSesion requirement)
    {
        if (context.Resource is not HttpContext http || context.User.Identity?.IsAuthenticated != true ||
            context.User.FindFirst("iss")?.Value is not string issuer ||
            context.User.FindFirst("sub")?.Value is not string subject ||
            !long.TryParse(context.User.FindFirst("iat")?.Value, out var emitido) ||
            context.User.IdSesion() is not string sid || await cierres.BloqueadaAsync(issuer, sid, http.RequestAborted))
            return;

        var session = await membresias.ConsultarAsync(issuer, subject, emitido, http.RequestAborted);
        if (session is null || !session.Permisos.Contains("sesion.consultar", StringComparer.Ordinal))
            return;
        if (!session.EsPlataforma())
        {
            var nombre = await instituciones.NombreActivoAsync(session.TenantId, http.RequestAborted);
            if (nombre is null)
                return;
            session = session with { Institucion = nombre };
        }
        http.Items[typeof(SesionAutorizada)] = session;
        context.Succeed(requirement);
    }
}

internal static class SesionActual
{
    internal static string? IdSesion(this ClaimsPrincipal usuario) =>
        usuario.FindAll("sid").ToArray() is [var claim] && claim.Value is { Length: > 0 and <= 255 } sid
            && sid.All(c => char.IsAsciiLetterOrDigit(c) || c is '-' or '_') ? sid : null;

    internal static SesionAutorizada Sesion(this HttpContext http) =>
        http.Items[typeof(SesionAutorizada)] as SesionAutorizada
        ?? throw new InvalidOperationException("La ruta requiere una sesión institucional.");
}
