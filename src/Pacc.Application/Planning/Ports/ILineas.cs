using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Application.Planning.Ports;

public interface ILineas
{
    Task<DetalleBorrador> ConsultarAsync(SesionAutorizada actor, string id, Guid? referencia, CancellationToken ct);
    Task<DetalleBorrador> GuardarAsync(SesionAutorizada actor, string id, long revision, Guid referencia,
        LineaValidada[] lineas, CancellationToken ct);
}
