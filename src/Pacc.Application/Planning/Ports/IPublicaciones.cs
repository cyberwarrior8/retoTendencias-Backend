using Pacc.Application.Planning.Contracts;

namespace Pacc.Application.Planning.Ports;

public interface IPublicaciones
{
    Task<DecisionVersion> DecidirAsync(long tenant, string sujeto, long periodo, long version,
        AccionVersion datos, CancellationToken ct);
    Task<DecisionVersion[]> HistorialAsync(long tenant, long periodo, long version, CancellationToken ct);
    Task<DecisionVersion> ReciboAsync(long tenant, string sujeto, long periodo, long version,
        Guid referencia, CancellationToken ct);
    Task<PublicacionPlan> VigenteAsync(long tenant, long periodo, CancellationToken ct);
}
