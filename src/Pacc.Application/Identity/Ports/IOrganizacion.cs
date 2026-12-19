using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Identity.Ports;

public interface IOrganizacion
{
    Task<NodoOrganizacion[]> LeerAsync(long tenant, long? id, bool incluirInactivos, CancellationToken ct);
    Task<ResponsableDisponible[]> ResponsablesAsync(long tenant, CancellationToken ct);
    Task<NodoOrganizacion> GuardarAsync(SesionAutorizada actor, long? id, long? revision,
        DatosNodo? datos, CancellationToken ct);
}
