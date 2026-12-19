using Pacc.Application.Planning.Contracts;

namespace Pacc.Application.Planning.Ports;

public interface IVersiones
{
    Task<PeriodoPlan[]> PeriodosAsync(long tenant, CancellationToken ct);
    Task<HistorialPlan> HistorialAsync(long tenant, long periodo, CancellationToken ct);
    Task<VersionPlan> RecuperarAsync(long tenant, string sujeto, long periodo, long origen,
        RecuperarVersion datos, CancellationToken ct);
    Task<VersionPlan> ReciboAsync(long tenant, string sujeto, long periodo, Guid referencia, CancellationToken ct);
}
