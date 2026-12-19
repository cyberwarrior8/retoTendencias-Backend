using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Identity.Ports;

public interface IMembresias
{
    Task<SesionAutorizada?> ConsultarAsync(string emisor, string sujeto, long emitido, CancellationToken cancellation);
}
