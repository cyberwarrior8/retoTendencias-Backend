using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;
using static Pacc.Application.Planning.Commands.AccesoBorrador;

namespace Pacc.Application.Planning.Commands;

internal static class AccesoBorrador
{
    internal static void ExigirLectura(SesionAutorizada actor) =>
        actor.Exigir("requerimientos.consultar", actor.TenantId, actor.DepartamentoId);

    internal static long ExigirEdicion(SesionAutorizada actor)
    {
        ExigirLectura(actor);
        actor.Exigir("requerimientos.editar", actor.TenantId, actor.DepartamentoId);
        if (actor.Rol != "planificador" || actor.DepartamentoId is not > 0)
            throw new FalloOperacion(403);
        return actor.DepartamentoId.Value;
    }
}

public sealed class AdministrarCabeceras(ICabeceras repo)
{
    public Task<OpcionesCabecera> OpcionesAsync(SesionAutorizada actor, CancellationToken ct) =>
        repo.OpcionesAsync(actor.TenantId, ExigirEdicion(actor), ct);

    public Task<CabeceraBorrador[]> ListarAsync(SesionAutorizada actor, long? periodo, CancellationToken ct)
    {
        ExigirLectura(actor);
        if (periodo is <= 0)
            throw Invalido("periodoId");
        return repo.LeerAsync(actor, periodo, null, null, ct);
    }

    public async Task<CabeceraBorrador> ConsultarAsync(SesionAutorizada actor, string? id, Guid? referencia,
        CancellationToken ct)
    {
        ExigirLectura(actor);
        if (referencia is null && (string.IsNullOrWhiteSpace(id) || id.Any(char.IsControl)))
            throw new FalloOperacion(404);
        return (await repo.LeerAsync(actor, null, id, referencia, ct)).SingleOrDefault() ?? throw new FalloOperacion(404);
    }

    public Task<CabeceraBorrador> GuardarAsync(SesionAutorizada actor, string? id, DatosCabecera datos, CancellationToken ct)
    {
        var departamento = ExigirEdicion(actor);
        if (id is not null && (string.IsNullOrWhiteSpace(id) || id.Any(char.IsControl)))
            throw new FalloOperacion(404);
        if (departamento != datos.DepartamentoId)
            throw Invalido("departamentoId");
        if (datos.EjercicioId <= 0)
            throw Invalido("ejercicioId");
        if (datos.Anio is < 1 or > 9999)
            throw Invalido("anio");
        if (datos.PeriodoId <= 0)
            throw Invalido("periodoId");
        if (datos.ReferenciaOperacion == Guid.Empty)
            throw new FalloOperacion(422, campo: "referenciaOperacion", detalle: "Use un UUID por operación.");
        if (id is null ? datos.RevisionEsperada is not null : datos.RevisionEsperada is not > 0)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Envíe la revisión actual solo al editar.");
        return repo.GuardarAsync(actor, id, datos, ct);
    }

    private static FalloOperacion Invalido(string campo) =>
        new(422, "REFERENCIA_NO_DISPONIBLE", campo, "Seleccione un valor disponible en su ámbito.");
}
