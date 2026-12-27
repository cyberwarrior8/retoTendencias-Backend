using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;

namespace Pacc.Application.Identity.Commands;

public sealed class AdministrarRoles(IRoles roles)
{
    public Task<RolDelegable[]> ListarAsync(SesionAutorizada actor, CancellationToken ct)
    {
        if (actor.TenantId <= 0 || !actor.Permisos.Any(p =>
            p is "usuarios.consultar" or "usuarios.administrar" or "roles.administrar"))
            throw new FalloOperacion(403);
        return roles.ListarAsync(actor.TenantId, ct);
    }

    public Task<Usuario> AsignarAsync(SesionAutorizada actor, long id, AsignacionRol asignacion, CancellationToken ct)
    {
        ExigirDelegacion(actor);
        ValidarAsignacion(asignacion);
        return roles.AsignarAsync(actor, id, asignacion, ct);
    }

    public Task<Usuario> EditarAccesoInicialAsync(SesionAutorizada actor, long id, EdicionAccesoInicial datos, CancellationToken ct)
    {
        ExigirDelegacion(actor);
        actor.Exigir("usuarios.administrar", actor.TenantId, null);
        var asignacion = new AsignacionRol(datos.Rol, datos.Permisos, datos.RevisionEsperada);
        ValidarAsignacion(asignacion);
        if (datos.Rol == "sin_rol" ? datos.AmbitoEsperado is not null
            : datos.AmbitoEsperado is not ("departamento" or "institucion"))
            throw new FalloOperacion(422, campo: "rol", detalle: "Revise el alcance del rol seleccionado.");
        return roles.EditarAccesoInicialAsync(actor, id, asignacion, datos.AmbitoEsperado, ct);
    }

    private static void ValidarAsignacion(AsignacionRol asignacion)
    {
        if (asignacion.RevisionEsperada <= 0)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Indique la revisión vigente.");
        Validar(asignacion.Rol, asignacion.Permisos);
    }

    internal static void ExigirDelegacion(SesionAutorizada actor)
    {
        if (actor.TenantId <= 0 || actor.Rol != "administrador" || actor.DepartamentoId is not null)
            throw new FalloOperacion(403);
        actor.Exigir("roles.administrar", actor.TenantId, null);
    }

    internal static void Validar(string? rol, string[]? permisos)
    {
        if (string.IsNullOrWhiteSpace(rol) || rol.Any(char.IsControl))
            throw new FalloOperacion(422, campo: "rol", detalle: "Seleccione un rol de la matriz.");
        if (permisos is null || permisos.Length > 64 ||
            permisos.Any(p => string.IsNullOrWhiteSpace(p) || p.Any(char.IsControl)))
            throw new FalloOperacion(422, campo: "permisos", detalle: "Revise los permisos seleccionados.");
    }
}
