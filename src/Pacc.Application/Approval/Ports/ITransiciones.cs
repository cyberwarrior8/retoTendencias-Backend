using Pacc.Application.Approval.Contracts;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Approval.Ports;

public interface ITransiciones
{
    Task<Transicion> EjecutarAsync(SesionAutorizada actor, string id, AccionRequerimiento accion, CancellationToken ct);
    Task<Transicion> ConfirmacionAsync(SesionAutorizada actor, string id, Guid referencia, CancellationToken ct);
    Task<EnRevision[]> EnRevisionAsync(SesionAutorizada actor, long? periodoId, CancellationToken ct);
}
