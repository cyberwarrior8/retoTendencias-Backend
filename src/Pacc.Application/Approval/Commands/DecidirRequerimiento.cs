using Pacc.Application.Approval.Contracts;
using Pacc.Application.Approval.Ports;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Approval.Commands;

public sealed class DecidirRequerimiento(ITransiciones repo)
{
    private static void Consultar(SesionAutorizada actor, string id)
    {
        actor.Exigir("requerimientos.consultar", actor.TenantId, actor.DepartamentoId);
        if (string.IsNullOrWhiteSpace(id) || id.Any(char.IsControl))
            throw new FalloOperacion(404);
    }

    public Task<Transicion> EjecutarAsync(SesionAutorizada actor, string id, AccionRequerimiento datos, CancellationToken ct)
    {
        Consultar(actor, id);
        var revisor = actor.Rol == "presupuesto" ? "presupuesto" : "director";
        var (rol, permiso) = datos.Accion switch
        {
            "EnviarRevision" => ("planificador", "requerimientos.enviar"),
            "AprobarArea" => ("director", "aprobaciones.aprobar_area"),
            "AprobarPresupuesto" => ("presupuesto", "aprobaciones.aprobar_presupuesto"),
            "Observar" => (revisor, "aprobaciones.observar"),
            "Rechazar" => (revisor, "aprobaciones.rechazar"),
            "Corregir" => ("planificador", "requerimientos.editar"),
            _ => throw new FalloOperacion(422, "ACCION_INVALIDA", "accion", "Seleccione una acción disponible.")
        };
        if (actor.Rol != rol || (rol == "presupuesto" ? actor.DepartamentoId is not null : actor.DepartamentoId is not > 0))
            throw new FalloOperacion(403);
        actor.Exigir(permiso, actor.TenantId, actor.DepartamentoId);
        if (rol != "planificador")
            actor.Exigir("aprobaciones.consultar", actor.TenantId, actor.DepartamentoId);
        if (datos.RevisionEsperada <= 0)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Indique la revisión actual.");
        if (datos.ReferenciaOperacion == Guid.Empty)
            throw new FalloOperacion(422, campo: "referenciaOperacion", detalle: "Use una referencia UUID nueva.");
        var motivo = string.IsNullOrWhiteSpace(datos.Motivo) ? null : datos.Motivo.Trim();
        if (motivo is null && datos.Accion is "Observar" or "Rechazar")
            throw new FalloOperacion(422, "MOTIVO_REQUERIDO", "motivo", "Indique el motivo de la decisión.");
        if (motivo?.EnumerateRunes().Count() > 1000 || motivo?.Contains('\0') == true)
            throw new FalloOperacion(422, campo: "motivo", detalle: "Use como máximo 1 000 caracteres válidos.");
        if (datos.Accion == "Observar" ? !UbicacionValida(datos.Ubicacion) : datos.Ubicacion is not null)
            throw new FalloOperacion(422, "UBICACION_INVALIDA", "ubicacion",
                datos.Accion == "Observar" ? "Seleccione la cabecera, una línea o una cantidad trimestral."
                    : "Solo las solicitudes de cambios incluyen ubicación.");
        return repo.EjecutarAsync(actor, id, datos with { Motivo = motivo }, ct);
    }

    private static bool UbicacionValida(UbicacionCambio? lugar) => lugar is
    { Seccion: "cabecera", Linea: null, Trimestre: null } or
    { Seccion: "linea", Linea: >= 1 and <= 5000, Trimestre: null } or
    { Seccion: "cantidad", Linea: >= 1 and <= 5000, Trimestre: >= 1 and <= 4 };

    public Task<Transicion> ConfirmacionAsync(SesionAutorizada actor, string id, Guid referencia, CancellationToken ct)
    {
        Consultar(actor, id);
        return repo.ConfirmacionAsync(actor, id, referencia, ct);
    }

    public Task<EnRevision[]> BandejaAsync(SesionAutorizada actor, string estado, long? periodoId, CancellationToken ct)
    {
        actor.Exigir("requerimientos.consultar", actor.TenantId, actor.DepartamentoId);
        if (actor.Rol != "planificador")
            actor.Exigir("aprobaciones.consultar", actor.TenantId, actor.DepartamentoId);
        if (actor.DepartamentoId is null && actor.Rol != "presupuesto")
            throw new FalloOperacion(403);
        if (periodoId <= 0)
            throw new FalloOperacion(422, campo: "periodoId", detalle: "Seleccione un periodo válido.");
        return repo.BandejaAsync(actor, estado, periodoId, ct);
    }
}
