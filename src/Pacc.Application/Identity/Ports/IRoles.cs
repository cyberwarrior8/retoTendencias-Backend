using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Identity.Ports;

public interface IRoles
{
    Task<RolDelegable[]> ListarAsync(long tenantId, CancellationToken ct);
    Task<Usuario> EditarAccesoInicialAsync(SesionAutorizada actor, long id, AsignacionRol asignacion,
        string? ambitoEsperado, CancellationToken ct);
    Task<Usuario> AsignarAsync(SesionAutorizada actor, long id, AsignacionRol asignacion, CancellationToken ct);
}
