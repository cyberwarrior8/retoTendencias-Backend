using System.Text.Json;
using System.Text.RegularExpressions;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Interoperability.Contracts;
using Pacc.Application.Interoperability.Ports;

namespace Pacc.Application.Interoperability.Commands;

public sealed class ExportarDgcp(IDgcp simulador)
{
    private static void Autorizar(SesionAutorizada actor)
    {
        if (actor.Rol != "administrador" || actor.DepartamentoId is not null)
            throw new FalloOperacion(403);
        actor.Exigir("planes.consultar", actor.TenantId, null);
        actor.Exigir("planes.exportar_dgcp", actor.TenantId, null);
    }

    public async Task<ReciboDgcp> GenerarAsync(SesionAutorizada actor, long periodo, long version, SolicitudDgcp datos,
        CancellationToken ct)
    {
        Autorizar(actor);
        if (datos.ReferenciaOperacion == Guid.Empty)
            throw new FalloOperacion(422, campo: "referenciaOperacion", detalle: "Use un UUID por intento.");
        if (datos.RevisionEsperada != 3)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Se requiere la revisión publicada 3.");
        if (datos.Formato is null || !Regex.IsMatch(datos.Formato, @"\A[A-Z0-9_-]{1,64}\z"))
            throw new FalloOperacion(422, campo: "formato", detalle: "Indique la versión del formato de ensayo.");

        // El rechazo del formato queda confirmado con su diagnóstico antes de responder 422.
        var recibo = await simulador.GenerarAsync(actor.TenantId, actor.Sujeto, periodo, version, datos, ct);
        if (recibo.Error is { } error)
            throw new FalloOperacion(422, error.Codigo, error.Campo,
                "Generación rechazada. Consulte el recibo local y corrija el dato antes de generar con otro UUID.");
        return recibo;
    }

    public Task<ReciboDgcp> ReciboAsync(SesionAutorizada actor, long periodo, long version, Guid referencia,
        CancellationToken ct)
    {
        Autorizar(actor);
        return simulador.ReciboAsync(actor.TenantId, actor.Sujeto, periodo, version, referencia, ct);
    }

    public Task<byte[]> ArchivoAsync(SesionAutorizada actor, long periodo, long version, Guid referencia,
        CancellationToken ct)
    {
        Autorizar(actor);
        return simulador.ArchivoAsync(actor.TenantId, actor.Sujeto, periodo, version, referencia, ct);
    }

    public Task<ValidacionDgcp> ValidarAsync(SesionAutorizada actor, long periodo, long version, JsonElement archivo,
        CancellationToken ct)
    {
        Autorizar(actor);
        return simulador.ValidarAsync(actor.TenantId, periodo, version, archivo, ct);
    }
}
