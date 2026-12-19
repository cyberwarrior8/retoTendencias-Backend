using Pacc.Application.Approval.Contracts;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Application.Approval.Ports;

public interface ISeguimiento
{
    Task<EnRevision[]> CorreccionesAsync(SesionAutorizada actor, long? periodoId, CancellationToken ct);
    Task<RegistroRevision[]> CronologiaAsync(SesionAutorizada actor, string id, CancellationToken ct);
    Task<DetalleBorrador> DetalleAsync(SesionAutorizada actor, string id, CancellationToken ct);
}
