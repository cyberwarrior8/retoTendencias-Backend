using System.Text.Json;
using Pacc.Application.Interoperability.Contracts;

namespace Pacc.Application.Interoperability.Ports;

public interface IDgcp
{
    Task<ReciboDgcp> GenerarAsync(long tenant, string sujeto, long periodo, long version, SolicitudDgcp datos,
        CancellationToken ct);
    Task<ReciboDgcp> ReciboAsync(long tenant, string sujeto, long periodo, long version, Guid referencia,
        CancellationToken ct);
    Task<byte[]> ArchivoAsync(long tenant, string sujeto, long periodo, long version, Guid referencia,
        CancellationToken ct);
    Task<ValidacionDgcp> ValidarAsync(long tenant, long periodo, long version, JsonElement archivo, CancellationToken ct);
}
