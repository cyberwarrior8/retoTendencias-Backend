using Microsoft.AspNetCore.Authorization;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;

namespace Pacc.Api.Auth;

internal sealed class RequiereSesion : IAuthorizationRequirement { }

internal sealed class VerificarSesion(IMembresias membresias, IInstituciones instituciones)
    : AuthorizationHandler<RequiereSesion>
{
    protected override async Task HandleRequirementAsync(AuthorizationHandlerContext context, RequiereSesion requirement)
    {
        if (context.Resource is not HttpContext http || context.User.Identity?.IsAuthenticated != true ||
            context.User.FindFirst("iss")?.Value is not string issuer ||
            context.User.FindFirst("sub")?.Value is not string subject)
            return;

        var session = await membresias.ConsultarAsync(issuer, subject, http.RequestAborted);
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
    internal static SesionAutorizada Sesion(this HttpContext http) =>
        http.Items[typeof(SesionAutorizada)] as SesionAutorizada
        ?? throw new InvalidOperationException("La ruta requiere una sesión institucional.");
}
