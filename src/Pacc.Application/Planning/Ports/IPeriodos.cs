using Pacc.Application.Planning.Contracts;

namespace Pacc.Application.Planning.Ports;

public interface IPeriodos
{
    Task<int> MilisegundosHastaMedianocheAsync(long tenant, CancellationToken ct);
    Task<EjercicioFiscal[]> EjerciciosAsync(long tenant, CancellationToken ct);
    Task<Periodo[]> ConsultarAsync(long tenant, long? ejercicio, long? id, bool administra, CancellationToken ct);
    Task<Periodo> GuardarAsync(long tenant, string sujeto, NuevoPeriodo nuevo, CancellationToken ct);
    Task<Periodo> CambiarAsync(long tenant, string sujeto, long id, CambioPeriodo cambio, CancellationToken ct);
}
