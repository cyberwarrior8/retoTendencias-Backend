using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Identity.Ports;

public interface IUsuarios
{
    Task<Usuario[]> ConsultarAsync(SesionAutorizada actor, long? id, CancellationToken ct);
    Task ValidarAltaAsync(SesionAutorizada actor, AltaUsuario alta, CancellationToken ct);
    Task<Usuario> CrearAsync(SesionAutorizada actor, AltaUsuario alta, CancellationToken ct);
    Task<Usuario> CambiarAsync(SesionAutorizada actor, long id, long revision,
        Func<Usuario, CancellationToken, Task<Usuario>> cambio, CancellationToken ct);
}

public interface IProveedorIdentidad
{
    Task<ResultadoProveedor> ReservarAsync(CuentaTemporal cuenta, CancellationToken ct);
    Task<ResultadoProveedor> ComprobarCambioAsync(string emisor, string sujeto, CancellationToken ct);
    Task<ResultadoProveedor> TemporalAsync(CuentaTemporal cuenta, string clave, CancellationToken ct);
    Task<ResultadoProveedor> EjecutarAsync(Usuario usuario, CancellationToken ct);
}
