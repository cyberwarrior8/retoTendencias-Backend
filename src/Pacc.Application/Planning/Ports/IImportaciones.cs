using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Application.Planning.Ports;

public interface IImportaciones
{
    Task<ResultadoImportacion> ProcesarAsync(SesionAutorizada actor, CargaLineas carga, CancellationToken ct);
    Task<ResultadoImportacion> ConsultarAsync(SesionAutorizada actor, string id, Guid referencia, CancellationToken ct);
}
