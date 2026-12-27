using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Identity.Ports;

public interface IAltaAdministrador
{
    Task ValidarAsync(SesionAutorizada actor, long id, long revision, CancellationToken ct);
    Task<AdministradorInstitucional> ConfirmarAsync(SesionAutorizada actor, long id, SolicitudAdministrador solicitud,
        Func<CuentaTemporal, CancellationToken, Task<ResultadoProveedor>> enviar, CancellationToken ct);
}
