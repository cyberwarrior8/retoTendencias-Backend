using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;

namespace Pacc.Application.Identity.Commands;

public sealed class PrimerAdministrador(IAltaAdministrador altas, ClavesTemporales claves, IProveedorIdentidad proveedor)
{
    public async Task<VistaClave> PrepararAsync(SesionAutorizada actor, long id, SolicitudAdministrador solicitud,
        CancellationToken ct)
    {
        Autorizar(actor, id);
        if (solicitud.RevisionEsperada == 0)
            solicitud = solicitud with
            {
                Nombre = ClavesTemporales.Nombre(solicitud.Nombre),
                Correo = ClavesTemporales.Correo(solicitud.Correo)
            };
        else if (solicitud.RevisionEsperada < 0 || solicitud.Correo is not null || solicitud.Nombre is not null)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Para restablecer use solo la revisión.");
        await altas.ValidarAsync(actor, id, solicitud.RevisionEsperada, ct);
        return claves.Preparar(actor, id, solicitud);
    }

    public Task<AdministradorInstitucional> ConfirmarAsync(SesionAutorizada actor, long id, ConfirmacionClave datos,
        CancellationToken ct)
    {
        Autorizar(actor, id);
        var (solicitud, clave) = claves.Consumir<SolicitudAdministrador>(actor, id, datos);
        return altas.ConfirmarAsync(actor, id, solicitud,
            (cuenta, token) => proveedor.TemporalAsync(cuenta, clave, token), ct);
    }

    private static void Autorizar(SesionAutorizada actor, long id)
    {
        if (!actor.EsPlataforma() || !actor.Permisos.Contains("instituciones.administrar"))
            throw new FalloOperacion(403);
        if (id <= 0)
            throw new FalloOperacion(404);
    }
}
