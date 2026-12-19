using Pacc.Application.Planning.Contracts;

namespace Pacc.Application.Planning.Ports;

public interface IConsolidaciones
{
    Task<ElegibilidadPlan> ElegibilidadAsync(long tenant, long periodo, CancellationToken ct);
    Task<ResultadoConsolidacion> GenerarAsync(long tenant, string sujeto, long periodo, GenerarConsolidacion datos,
        CancellationToken ct);
    Task<ResultadoConsolidacion> ConsultarAsync(long tenant, string sujeto, long periodo, Guid referencia,
        CancellationToken ct);
    Task<VersionPlan> VersionAsync(long tenant, long periodo, long version, CancellationToken ct);
}
