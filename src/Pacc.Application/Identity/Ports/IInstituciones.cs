using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Identity.Ports;

public interface IInstituciones
{
    Task<string?> NombreActivoAsync(long tenantId, CancellationToken ct);
    Task<Institucion[]> LeerAsync(SesionAutorizada actor, long? id, CancellationToken ct);
    Task<Institucion> GuardarAsync(SesionAutorizada actor, long? id, DatosInstitucion datos, byte[]? logo, CancellationToken ct);
    Task<Institucion> PrepararAsync(SesionAutorizada actor, long id, PreparacionEjercicio datos, CancellationToken ct);
    Task<Institucion> ActivarAsync(SesionAutorizada actor, long id, VigenciaEjercicio datos, CancellationToken ct);
    Task<Institucion> CambiarEstadoAsync(SesionAutorizada actor, long id, EstadoInstitucion estado, CancellationToken ct);
}
