using Pacc.Application.Identity.Contracts;
using Pacc.Application.Procurement.Contracts;

namespace Pacc.Application.Procurement.Ports;

public interface IProcesos
{
    Task<ModalidadCompra[]> ModalidadesAsync(SesionAutorizada actor, CancellationToken ct);
    Task<LineaCompra[]> LineasAsync(SesionAutorizada actor, CancellationToken ct);
    Task<ProcesoCompra> IniciarAsync(SesionAutorizada actor, IniciarCompra solicitud, CancellationToken ct);
    Task<ProcesoCompra> ConsultarAsync(SesionAutorizada actor, long? procesoId, Guid? referencia, CancellationToken ct);
    Task<FichaCompra[]> ListarAsync(SesionAutorizada actor, CancellationToken ct);
    Task<FichaCompra> SolicitudAsync(SesionAutorizada actor, long id, CancellationToken ct);
    Task<FichaCompra> GenerarAsync(SesionAutorizada actor, long procesoId, GenerarSolicitud datos, CancellationToken ct);
}
