using Pacc.Application.Budget.Contracts;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Budget.Ports;

public interface IPresupuesto
{
    Task<AmbitosPresupuestarios> AmbitosAsync(SesionAutorizada actor, CancellationToken ct);
    Task<CatalogoPresupuestario> CatalogoAsync(SesionAutorizada actor, long ejercicio, CancellationToken ct);
    Task<Clasificador> GuardarClasificadorAsync(SesionAutorizada actor, long ejercicio, string tipo, long? id,
        DatosClasificador datos, CancellationToken ct);
    Task<Clasificacion> GuardarClasificacionAsync(SesionAutorizada actor, long ejercicio, long? id,
        DatosClasificacion datos, CancellationToken ct);
    Task<Techo[]> ListarAsync(SesionAutorizada actor, long ejercicio, CancellationToken ct);
    Task<Techo> CrearAsync(SesionAutorizada actor, long ejercicio, NuevoTecho datos, decimal monto, CancellationToken ct);
    Task<Techo> EditarAsync(SesionAutorizada actor, long ejercicio, long id, CambioTecho datos, decimal monto, CancellationToken ct);
    Task<Techo[]> DisponibilidadAsync(SesionAutorizada actor, long ejercicio, long departamento,
        long? proyecto, long? fuente, CancellationToken ct);
}
