using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;
using Pacc.Application.Planning.Queries;

namespace Pacc.Application.Planning.Commands;

public sealed class GestionarVersiones(IVersiones versiones, IConsolidaciones planes)
{
    private static void ExigirLectura(SesionAutorizada actor) => actor.Exigir("planes.consultar", actor.TenantId, null);

    private static void ExigirRecuperacion(SesionAutorizada actor)
    {
        ExigirLectura(actor);
        actor.Exigir("planes.recuperar", actor.TenantId, null);
        if (actor.Rol != "administrador")
            throw new FalloOperacion(403);
    }

    public Task<PeriodoPlan[]> PeriodosAsync(SesionAutorizada actor, CancellationToken ct)
    {
        ExigirLectura(actor);
        return versiones.PeriodosAsync(actor.TenantId, ct);
    }

    public Task<HistorialPlan> HistorialAsync(SesionAutorizada actor, long periodo, CancellationToken ct)
    {
        ExigirLectura(actor);
        return versiones.HistorialAsync(actor.TenantId, periodo, ct);
    }

    public async Task<ComparacionPlan> CompararAsync(SesionAutorizada actor, long periodo, long anterior,
        long posterior, CancellationToken ct)
    {
        ExigirLectura(actor);
        // Ambas versiones son inmutables y la consulta exige el mismo periodo y ámbito para las dos.
        var antes = await planes.VersionAsync(actor.TenantId, periodo, anterior, ct);
        var despues = await planes.VersionAsync(actor.TenantId, periodo, posterior, ct);
        return CompararVersiones.Comparar(antes, despues);
    }

    public Task<VersionPlan> RecuperarAsync(SesionAutorizada actor, long periodo, long origen,
        RecuperarVersion datos, CancellationToken ct)
    {
        ExigirRecuperacion(actor);
        if (datos.VersionActualId <= 0)
            throw new FalloOperacion(422, campo: "versionActualId", detalle: "Seleccione la última versión del periodo.");
        if (datos.RevisionEsperada <= 0)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Indique la revisión de la última versión.");
        if (datos.RevisionPeriodo <= 0)
            throw new FalloOperacion(422, campo: "revisionPeriodo", detalle: "Consulte la revisión del periodo.");
        if (datos.ReferenciaOperacion == Guid.Empty)
            throw new FalloOperacion(422, campo: "referenciaOperacion", detalle: "Indique un UUID para la recuperación.");
        var motivo = datos.Motivo?.Trim();
        if (string.IsNullOrEmpty(motivo))
            throw new FalloOperacion(422, "MOTIVO_REQUERIDO", "motivo", "Indique el motivo de la recuperación.");
        if (motivo.EnumerateRunes().Count() > 1000 || motivo.Contains('\0'))
            throw new FalloOperacion(422, campo: "motivo", detalle: "Use texto de hasta 1000 caracteres.");
        return versiones.RecuperarAsync(actor.TenantId, actor.Sujeto, periodo, origen, datos with { Motivo = motivo }, ct);
    }

    public Task<VersionPlan> ReciboAsync(SesionAutorizada actor, long periodo, Guid referencia, CancellationToken ct)
    {
        ExigirRecuperacion(actor);
        return versiones.ReciboAsync(actor.TenantId, actor.Sujeto, periodo, referencia, ct);
    }
}
