using Pacc.Application.Identity.Contracts;
using Pacc.Application.Reporting.Contracts;

namespace Pacc.Application.Reporting.Ports;

public interface IReportes
{
    Task<OpcionesReporte> OpcionesAsync(SesionAutorizada sesion, CancellationToken ct);
    Task<FuentePanel> ConsultarAsync(SesionAutorizada sesion, FiltroPanel filtro, CancellationToken ct);
    Task<FuenteOperacional> OperacionalAsync(SesionAutorizada sesion, FiltroPanel filtro, CancellationToken ct);
}
