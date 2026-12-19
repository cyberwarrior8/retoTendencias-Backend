using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Application.Planning.Ports;

public interface ICabeceras
{
    Task<OpcionesCabecera> OpcionesAsync(long tenant, long departamento, CancellationToken ct);
    Task<CabeceraBorrador[]> LeerAsync(SesionAutorizada actor, long? periodo, string? id, Guid? referencia,
        CancellationToken ct);
    Task<CabeceraBorrador> GuardarAsync(SesionAutorizada actor, string? id, DatosCabecera datos, CancellationToken ct);
}
