using Pacc.Application.Audit.Contracts;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Audit.Ports;

public interface IBitacora
{
    Task<EventoAuditoria[]> ConsultarAsync(SesionAutorizada actor, FiltroAuditoria filtro, CancellationToken ct);
}
