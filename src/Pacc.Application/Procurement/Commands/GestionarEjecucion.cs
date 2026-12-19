using System.Globalization;
using System.Text.RegularExpressions;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Procurement.Contracts;
using Pacc.Application.Procurement.Ports;

namespace Pacc.Application.Procurement.Commands;

public sealed class GestionarEjecucion(IEjecucion ejecucion)
{
    private static void Autorizar(SesionAutorizada actor, long solicitudId)
    {
        if (actor.Rol != "compras" || actor.DepartamentoId is not null)
            throw new FalloOperacion(403);
        actor.Exigir("compras.consultar", actor.TenantId, null);
        if (solicitudId <= 0)
            throw new FalloOperacion(404);
    }

    public Task<EjecucionCompra> ConsultarAsync(SesionAutorizada actor, long solicitudId, CancellationToken ct)
    {
        Autorizar(actor, solicitudId);
        return ejecucion.ConsultarAsync(actor, solicitudId, ct);
    }

    public Task<RegistroEjecucion> RegistrarAsync(SesionAutorizada actor, long solicitudId, RegistrarEjecucion datos, CancellationToken ct)
    {
        Autorizar(actor, solicitudId);
        actor.Exigir("compras.iniciar", actor.TenantId, null);
        if (datos.ExpedienteId <= 0)
            throw Error("expedienteId", "Seleccione el expediente de la solicitud.");
        if (datos.Tipo is not ("orden" or "contrato" or "recepcion" or "factura" or "pago"))
            throw Error("tipo", "Seleccione un documento de ejecución permitido.");
        if (datos.OrigenId is <= 0 || (datos.Tipo == "orden") != (datos.OrigenId is null))
            throw Error("origenId", "Indique el documento anterior solo cuando corresponda.");
        if (!Regex.IsMatch(datos.Numero ?? "", @"\A[A-Za-z0-9][A-Za-z0-9._/-]{0,49}\z"))
            throw Error("numero", "Use de 1 a 50 letras ASCII, dígitos, puntos, barras, guiones o guiones bajos.");
        if (!Regex.IsMatch(datos.Moneda ?? "", @"\A[A-Z]{3}\z"))
            throw Error("moneda", "Indique la moneda de la solicitud.");
        if (datos.Importe is null || !Regex.IsMatch(datos.Importe, @"\A(?:0|[1-9][0-9]{0,15})\.[0-9]{2}\z") ||
            !decimal.TryParse(datos.Importe, CultureInfo.InvariantCulture, out var importe) || importe <= 0)
            throw Error("importe", "Use un importe positivo con dos decimales.");
        decimal? unidades = null;
        if (datos.Tipo is "factura" or "pago")
        {
            if (datos.Cantidad is not null)
                throw Error("cantidad", "La factura y el pago se concilian solo por importe.");
        }
        else if (datos.Cantidad is null || !Regex.IsMatch(datos.Cantidad, @"\A(?:0|[1-9][0-9]{0,23})(?:\.[0-9]{1,4})?\z") ||
            !decimal.TryParse(datos.Cantidad, CultureInfo.InvariantCulture, out var cantidad) || cantidad <= 0)
            throw Error("cantidad", "Use una cantidad positiva con hasta cuatro decimales.");
        else
            unidades = cantidad;
        if (datos.Proveedor is not null && (datos.Tipo != "orden" || datos.Proveedor.Length > 120 ||
            string.IsNullOrWhiteSpace(datos.Proveedor) || datos.Proveedor != datos.Proveedor.Trim() || datos.Proveedor.Any(char.IsControl)))
            throw Error("proveedor", "Indique el proveedor de la orden sin espacios en los extremos, hasta 120 caracteres.");
        if (datos.PartidaId is not null && (datos.Tipo != "orden" || datos.PartidaId <= 0))
            throw Error("partidaId", "Seleccione una partida del ejercicio solo para la orden.");
        if (datos.ReferenciaOperacion == Guid.Empty)
            throw Error("referenciaOperacion", "Indique un UUID de operación.");
        return ejecucion.RegistrarAsync(actor, solicitudId, datos with { Numero = datos.Numero!.ToUpperInvariant() },
            importe, unidades, ct);
    }

    private static FalloOperacion Error(string campo, string detalle) => new(422, campo: campo, detalle: detalle);
}
