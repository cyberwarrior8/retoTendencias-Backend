using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;

namespace Pacc.Application.Planning.Commands;

public sealed class DecidirVersion(IPublicaciones publicaciones)
{
    private static void ExigirLectura(SesionAutorizada actor) => actor.Exigir("planes.consultar", actor.TenantId, null);

    private static void ExigirAutoridad(SesionAutorizada actor)
    {
        ExigirLectura(actor);
        if (actor.Rol != "autoridad")
            throw new FalloOperacion(403);
    }

    private static void ExigirPermiso(SesionAutorizada actor, string accion)
    {
        var permiso = accion switch
        {
            "AprobarVersion" => "planes.aprobar",
            "Publicar" => "planes.publicar",
            _ => throw new FalloOperacion(422, "ACCION_INVALIDA", "accion", "Seleccione AprobarVersion o Publicar.")
        };
        actor.Exigir(permiso, actor.TenantId, null);
    }

    public Task<DecisionVersion> EjecutarAsync(SesionAutorizada actor, long periodo, long version,
        AccionVersion datos, CancellationToken ct)
    {
        ExigirAutoridad(actor);
        ExigirPermiso(actor, datos.Accion);
        if (datos.RevisionEsperada <= 0)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Indique la revisión de la versión.");
        if (datos.ReferenciaOperacion == Guid.Empty)
            throw new FalloOperacion(422, campo: "referenciaOperacion", detalle: "Indique un UUID por decisión.");
        var motivo = string.IsNullOrWhiteSpace(datos.Motivo) ? null : datos.Motivo.Trim();
        if (motivo?.EnumerateRunes().Count() > 1000 || motivo?.Contains('\0') == true)
            throw new FalloOperacion(422, campo: "motivo", detalle: "Use texto de hasta 1000 caracteres.");
        return publicaciones.DecidirAsync(actor.TenantId, actor.Sujeto, periodo, version, datos with { Motivo = motivo }, ct);
    }

    public Task<DecisionVersion[]> HistorialAsync(SesionAutorizada actor, long periodo, long version, CancellationToken ct)
    {
        ExigirLectura(actor);
        return publicaciones.HistorialAsync(actor.TenantId, periodo, version, ct);
    }

    public async Task<DecisionVersion> ReciboAsync(SesionAutorizada actor, long periodo, long version,
        Guid referencia, CancellationToken ct)
    {
        ExigirAutoridad(actor);
        var recibo = await publicaciones.ReciboAsync(actor.TenantId, actor.Sujeto, periodo, version, referencia, ct);
        ExigirPermiso(actor, recibo.Accion);
        return recibo;
    }

    public Task<PublicacionPlan> VigenteAsync(SesionAutorizada actor, long periodo, CancellationToken ct)
    {
        ExigirLectura(actor);
        return publicaciones.VigenteAsync(actor.TenantId, periodo, ct);
    }
}
