using Pacc.Application.Identity.Contracts;
using Pacc.Application.Notifications.Contracts;

namespace Pacc.Application.Notifications.Ports;

public interface IAvisos
{
    Task<GestionAvisos> GestionAsync(long tenantId, CancellationToken ct);
    Task<PaginaAvisos> ListarAsync(SesionAutorizada actor, long? antesDe, int limite, CancellationToken ct);
    Task<Aviso> ConsultarAsync(SesionAutorizada actor, long id, bool marcar, CancellationToken ct);
}

public interface IEntregas
{
    Task<long[]> ActivasAsync(CancellationToken ct);
    Task ReconciliarAsync(long tenantId, CancellationToken ct);
    Task<Entrega?> SiguienteAsync(long tenantId, CancellationToken ct);
    Task RegistrarAsync(long tenantId, Entrega entrega, string? error, CancellationToken ct);
}
