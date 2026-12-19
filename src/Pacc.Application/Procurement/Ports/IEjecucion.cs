using Pacc.Application.Identity.Contracts;
using Pacc.Application.Procurement.Contracts;

namespace Pacc.Application.Procurement.Ports;

public interface IEjecucion
{
    Task<EjecucionCompra> ConsultarAsync(SesionAutorizada actor, long solicitudId, CancellationToken ct);
    Task<RegistroEjecucion> RegistrarAsync(SesionAutorizada actor, long solicitudId, RegistrarEjecucion datos,
        decimal importe, decimal? cantidad, CancellationToken ct);
}
