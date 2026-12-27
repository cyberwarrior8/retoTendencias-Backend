using Pacc.Application.Identity.Contracts;
using Pacc.Application.Notifications.Contracts;
using Pacc.Application.Notifications.Ports;

namespace Pacc.Application.Notifications.Queries;

public sealed class ConsultarAvisos(IAvisos repo)
{
    private static void Exigir(SesionAutorizada actor)
    {
        actor.Exigir("requerimientos.consultar", actor.TenantId, actor.DepartamentoId);
        if (actor.Rol is not ("planificador" or "director" or "presupuesto") ||
            (actor.Rol == "presupuesto" ? actor.DepartamentoId is not null : actor.DepartamentoId is not > 0))
            throw new FalloOperacion(403);
        if (actor.Rol != "planificador")
            actor.Exigir("aprobaciones.consultar", actor.TenantId, actor.DepartamentoId);
    }

    public Task<GestionAvisos> GestionAsync(SesionAutorizada actor, CancellationToken ct)
    {
        if (actor.TenantId <= 0 || actor.DepartamentoId is not null || actor.Rol != "administrador" ||
            !actor.Permisos.Contains("organizacion.administrar"))
            throw new FalloOperacion(403);
        return repo.GestionAsync(actor.TenantId, ct);
    }

    public Task<PaginaAvisos> ListarAsync(SesionAutorizada actor, long? antesDe, int? limite, CancellationToken ct)
    {
        Exigir(actor);
        if (antesDe <= 0 || limite is < 1 or > 100)
            throw new FalloOperacion(422, campo: antesDe <= 0 ? "antesDe" : "limite",
                detalle: "Use un cursor válido y un tamaño entre 1 y 100.");
        return repo.ListarAsync(actor, antesDe, limite ?? 25, ct);
    }

    public Task<Aviso> LeerAsync(SesionAutorizada actor, long id, bool marcar, CancellationToken ct)
    {
        Exigir(actor);
        if (id <= 0)
            throw new FalloOperacion(404);
        return repo.ConsultarAsync(actor, id, marcar, ct);
    }
}
