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
        if (actor.Rol != "administrador" || actor.DepartamentoId is not null)
            throw new FalloOperacion(403);
        actor.Exigir("roles.administrar", actor.TenantId, null);
        if (asignacion.RevisionEsperada <= 0)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Indique la revisión vigente.");
        if (string.IsNullOrWhiteSpace(asignacion.Rol) || asignacion.Rol.Any(char.IsControl))
            throw new FalloOperacion(422, campo: "rol", detalle: "Seleccione un rol de la matriz.");
        if (asignacion.Permisos is null || asignacion.Permisos.Length > 64 ||
            asignacion.Permisos.Any(p => string.IsNullOrWhiteSpace(p) || p.Any(char.IsControl)))
            throw new FalloOperacion(422, campo: "permisos", detalle: "Revise los permisos seleccionados.");
        return roles.AsignarAsync(actor, id, asignacion, ct);
    }
}
