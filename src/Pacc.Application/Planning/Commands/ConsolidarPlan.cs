using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;

namespace Pacc.Application.Planning.Commands;

public sealed class ConsolidarPlan(IConsolidaciones repo)
{
    private static void Autorizar(SesionAutorizada actor)
    {
        actor.Exigir("planes.consultar", actor.TenantId, null);
        actor.Exigir("planes.consolidar", actor.TenantId, null);
        if (actor.Rol != "administrador")
            throw new FalloOperacion(403);
    }

    public Task<ElegibilidadPlan> ElegibilidadAsync(SesionAutorizada actor, long periodo, CancellationToken ct)
    {
        Autorizar(actor);
        return repo.ElegibilidadAsync(actor.TenantId, periodo, ct);
    }

    public async Task<ResultadoConsolidacion> GenerarAsync(SesionAutorizada actor, long periodo,
        GenerarConsolidacion datos, CancellationToken ct)
    {
        Autorizar(actor);
        if (datos.EjercicioId <= 0)
            throw new FalloOperacion(422, campo: "ejercicioId", detalle: "Seleccione el ejercicio del periodo.");
        if (datos.RevisionEsperada <= 0)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Consulte la revisión del periodo.");
        if (datos.ReferenciaOperacion == Guid.Empty)
            throw new FalloOperacion(422, campo: "referenciaOperacion", detalle: "Indique un UUID nuevo para el corte.");
        var motivo = datos.Motivo?.Trim();
        if (motivo?.EnumerateRunes().Count() > 1000 || motivo?.Contains('\0') == true)
            throw new FalloOperacion(422, campo: "motivo", detalle: "Use texto de hasta 1000 caracteres.");

        var intento = await repo.GenerarAsync(actor.TenantId, actor.Sujeto, periodo,
            datos with { Motivo = string.IsNullOrEmpty(motivo) ? null : motivo }, ct);
        if (intento.Version is not null)
            return intento;

        // El registro del fallo ya se confirmó. El cliente podrá consultarlo por referencia.
        var detalle = intento.CodigoError switch
        {
            "SIN_APORTES_ELEGIBLES" => "No hay líneas con aprobación de Presupuesto en este periodo.",
            "TOTAL_FUERA_DE_RANGO" => "El total supera el límite de importe permitido.",
            "ORIGEN_CONTRADICTORIO" => "Revise las contribuciones incompatibles del corte.",
            "PLAN_SIN_CONCILIAR" => "Revise los grupos, rubros e importes de origen.",
            "PERIODO_NO_DISPONIBLE" => "El periodo está suspendido o aún no se ha abierto.",
            "CONFLICTO_IDEMPOTENCIA" => "La referencia corresponde a otra operación.",
            "REVISION_OBSOLETA" => "Actualice la revisión del periodo.",
            _ => null
        };
        throw new FalloOperacion(detalle is null ? 503 : 409, intento.CodigoError, detalle: detalle);
    }

    public Task<ResultadoConsolidacion> ConsultarAsync(SesionAutorizada actor, long periodo, Guid referencia,
        CancellationToken ct)
    {
        Autorizar(actor);
        return repo.ConsultarAsync(actor.TenantId, actor.Sujeto, periodo, referencia, ct);
    }

    public Task<VersionPlan> VersionAsync(SesionAutorizada actor, long periodo, long version, CancellationToken ct)
    {
        actor.Exigir("planes.consultar", actor.TenantId, null);
        return repo.VersionAsync(actor.TenantId, periodo, version, ct);
    }
}
