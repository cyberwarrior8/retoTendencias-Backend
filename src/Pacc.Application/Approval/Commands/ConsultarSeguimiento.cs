using Pacc.Application.Approval.Contracts;
using Pacc.Application.Approval.Ports;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Application.Approval.Commands;

public sealed class ConsultarSeguimiento(ISeguimiento repo)
{
    public Task<EnRevision[]> CorreccionesAsync(SesionAutorizada actor, long? periodoId, CancellationToken ct)
    {
        actor.Exigir("requerimientos.consultar", actor.TenantId, actor.DepartamentoId);
        if (actor.Rol != "planificador" || actor.DepartamentoId is not > 0)
            throw new FalloOperacion(403);
        if (periodoId <= 0)
            throw new FalloOperacion(422, campo: "periodoId", detalle: "Seleccione un periodo válido.");
        return repo.CorreccionesAsync(actor, periodoId, ct);
    }

    public Task<RegistroRevision[]> CronologiaAsync(SesionAutorizada actor, string id, CancellationToken ct)
    {
        ExigirAcceso(actor, id);
        return repo.CronologiaAsync(actor, id, ct);
    }

    public Task<DetalleBorrador> DetalleAsync(SesionAutorizada actor, string id, CancellationToken ct)
    {
        ExigirAcceso(actor, id);
        return repo.DetalleAsync(actor, id, ct);
    }

    private static void ExigirAcceso(SesionAutorizada actor, string id)
    {
        actor.Exigir("requerimientos.consultar", actor.TenantId, actor.DepartamentoId);
        if (actor.Rol is not ("planificador" or "director" or "presupuesto") ||
            (actor.Rol == "presupuesto" ? actor.DepartamentoId is not null : actor.DepartamentoId is not > 0))
            throw new FalloOperacion(403);
        if (actor.Rol != "planificador")
            actor.Exigir("aprobaciones.consultar", actor.TenantId, actor.DepartamentoId);
        if (string.IsNullOrWhiteSpace(id) || id.Any(char.IsControl))
            throw new FalloOperacion(404);
    }
}
