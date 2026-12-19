using System.Text.RegularExpressions;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Procurement.Contracts;
using Pacc.Application.Procurement.Ports;

namespace Pacc.Application.Procurement.Commands;

public sealed class GestionarProcesos(IProcesos procesos)
{
    private static void Autorizar(SesionAutorizada actor)
    {
        if (actor.Rol != "compras" || actor.DepartamentoId is not null)
            throw new FalloOperacion(403);
        actor.Exigir("compras.consultar", actor.TenantId, null);
    }

    public Task<ModalidadCompra[]> ModalidadesAsync(SesionAutorizada actor, CancellationToken ct)
    {
        Autorizar(actor);
        return procesos.ModalidadesAsync(actor, ct);
    }

    public Task<LineaCompra[]> LineasAsync(SesionAutorizada actor, CancellationToken ct)
    {
        Autorizar(actor);
        return procesos.LineasAsync(actor, ct);
    }

    public Task<ProcesoCompra> IniciarAsync(SesionAutorizada actor, IniciarCompra datos, CancellationToken ct)
    {
        Autorizar(actor);
        actor.Exigir("compras.iniciar", actor.TenantId, null);
        if (datos.VersionId <= 0)
            throw new FalloOperacion(422, campo: "versionId", detalle: "Indique una versión publicada.");
        if (datos.GrupoId <= 0)
            throw new FalloOperacion(422, campo: "grupoId", detalle: "Seleccione una línea del plan.");
        if (datos.RevisionEsperada <= 0)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Indique la revisión publicada.");
        if (datos.ReferenciaOperacion == Guid.Empty)
            throw new FalloOperacion(422, campo: "referenciaOperacion", detalle: "Indique un UUID de operación.");
        if (datos.Modalidad is null || !Regex.IsMatch(datos.Modalidad, @"\A[A-Z0-9_-]{1,40}\z"))
            throw new FalloOperacion(422, "MODALIDAD_NO_VIGENTE", "modalidad", "Seleccione una modalidad vigente.");
        return procesos.IniciarAsync(actor, datos, ct);
    }

    public Task<ProcesoCompra> ConsultarAsync(SesionAutorizada actor, long? id, Guid? referencia, CancellationToken ct)
    {
        Autorizar(actor);
        if (id is <= 0 || referencia == Guid.Empty || id.HasValue == referencia.HasValue)
            throw new FalloOperacion(404);
        return procesos.ConsultarAsync(actor, id, referencia, ct);
    }

    public Task<FichaCompra[]> ListarAsync(SesionAutorizada actor, CancellationToken ct)
    {
        Autorizar(actor);
        return procesos.ListarAsync(actor, ct);
    }

    public Task<FichaCompra> SolicitudAsync(SesionAutorizada actor, long id, CancellationToken ct)
    {
        Autorizar(actor);
        if (id <= 0)
            throw new FalloOperacion(404);
        return procesos.SolicitudAsync(actor, id, ct);
    }

    public Task<FichaCompra> GenerarAsync(SesionAutorizada actor, long procesoId, GenerarSolicitud datos, CancellationToken ct)
    {
        Autorizar(actor);
        actor.Exigir("compras.iniciar", actor.TenantId, null);
        if (procesoId <= 0)
            throw new FalloOperacion(404);
        if (datos.RevisionEsperada <= 0)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Indique la revisión del proceso.");
        if (datos.ReferenciaOperacion == Guid.Empty)
            throw new FalloOperacion(422, campo: "referenciaOperacion", detalle: "Indique un UUID de operación.");
        return procesos.GenerarAsync(actor, procesoId, datos, ct);
    }
}
