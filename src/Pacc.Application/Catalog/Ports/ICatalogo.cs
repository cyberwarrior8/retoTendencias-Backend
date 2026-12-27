using Pacc.Application.Catalog.Contracts;

namespace Pacc.Application.Catalog.Ports;

public interface ICatalogo
{
    Task<PaginaCatalogo> ConsultarAsync(long tenant, ConsultaCatalogo consulta, DateOnly fecha, string vista,
        int pagina, int tamano, CancellationToken ct);
    Task<ReferenciaAdministrada[]> DirectorioAsync(long tenant, CancellationToken ct);
    Task<ReferenciaAdministrada> GuardarReferenciaAsync(long tenant, string sujeto, CambioReferencia cambio, CancellationToken ct);
    Task<ReferenciasCatalogo> ReferenciasAsync(long tenant, CancellationToken ct);
    Task<ResultadoCatalogo?> BuscarAsync(long tenant, Guid? id, string? referencia, CancellationToken ct);
}
