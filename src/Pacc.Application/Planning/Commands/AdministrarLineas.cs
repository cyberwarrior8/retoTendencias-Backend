using System.Globalization;
using System.Text.RegularExpressions;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;

namespace Pacc.Application.Planning.Commands;

public sealed class AdministrarLineas(ILineas repo)
{
    private const decimal Maximo = 9999999999999999.99m;

    public Task<DetalleBorrador> ConsultarAsync(SesionAutorizada actor, string id, Guid? referencia, CancellationToken ct)
    {
        AccesoBorrador.ExigirLectura(actor);
        ValidarId(id);
        return repo.ConsultarAsync(actor, id, referencia, ct);
    }

    public Task<DetalleBorrador> GuardarAsync(SesionAutorizada actor, string id, GuardarLineas datos, CancellationToken ct)
    {
        AccesoBorrador.ExigirEdicion(actor);
        ValidarId(id);
        if (datos.RevisionEsperada <= 0)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Indique la última revisión.");
        if (datos.ReferenciaOperacion == Guid.Empty)
            throw new FalloOperacion(422, campo: "referenciaOperacion", detalle: "Use un UUID por operación.");
        var lineas = Validar(datos.Lineas);
        return repo.GuardarAsync(actor, id, datos.RevisionEsperada, datos.ReferenciaOperacion, lineas, ct);
    }

    private static void ValidarId(string id)
    {
        if (string.IsNullOrWhiteSpace(id) || id.Any(char.IsControl))
            throw new FalloOperacion(404);
    }

    // La captura y la importación de BE-03-04 comparten validación y cálculo.
    public static LineaValidada[] Validar(DatosLinea[] lineas)
    {
        if (lineas is null || lineas.Length > 5000)
            throw new FalloOperacion(422, campo: "lineas", detalle: "Envíe una lista de hasta 5 000 líneas.");
        var lote = new ValidacionLote();
        var resultado = new LineaValidada[lineas.Length];
        for (int i = 0; i < lineas.Length; i++)
            resultado[i] = lote.Validar(lineas[i], i);
        return resultado;
    }

    public sealed class ValidacionLote
    {
        private readonly HashSet<Guid> usadas = [];
        private decimal total;

        public LineaValidada Validar(DatosLinea? dato, int i)
        {
            if (dato == null)
                throw Invalido(i, "linea");
            if (dato.LineaId is Guid clave && (clave == Guid.Empty || !usadas.Add(clave)))
                throw Invalido(i, "lineaId");
            var rubro = dato.Rubro?.Trim() ?? "";
            if (rubro.Length == 0 || rubro.EnumerateRunes().Count() > 120 || rubro.Any(char.IsControl))
                throw Invalido(i, "rubro");
            if (!Regex.IsMatch(dato.CodigoInsumo ?? "", @"\A[A-Z0-9_-]{2,32}\z"))
                throw Invalido(i, "codigoInsumo");
            if (dato.RevisionInsumo < 1)
                throw Invalido(i, "revisionInsumo");
            if (dato.DescripcionTecnica?.EnumerateRunes().Count() > 2000 || dato.DescripcionTecnica?.Contains('\0') == true)
                throw Invalido(i, "descripcionTecnica");
            if (new[] { dato.CodigoUnspsc, dato.CodigoAuxiliar, dato.CodigoUnidad }.Any(c => c?.Contains('\0') == true))
                throw new FalloOperacion(422, "DERIVADO_DISCREPANTE", $"lineas[{i}].codigoInsumo",
                    "Conserve los códigos derivados del catálogo.");
            decimal precio = Numero(dato.PrecioUnitario, i, "precioUnitario", 2, Maximo);
            string[] valores = [dato.CantidadT1, dato.CantidadT2, dato.CantidadT3, dato.CantidadT4];
            var cantidades = new decimal[4];
            decimal anual = 0;
            for (int k = 0; k < 4; k++)
            {
                cantidades[k] = Numero(valores[k], i, $"cantidadT{k + 1}", 4, 99999999999999.9999m);
                decimal importe;
                try
                {
                    importe = decimal.Round(precio * cantidades[k], 2, MidpointRounding.AwayFromZero);
                }
                catch (OverflowException)
                {
                    throw Rango(i, $"importeT{k + 1}");
                }
                if (importe > Maximo)
                    throw Rango(i, $"importeT{k + 1}");
                anual += importe;
            }
            if (anual > Maximo)
                throw Rango(i, "importeAnual");
            if (total + anual > Maximo)
                throw Rango(i, "montoAnual");
            total += anual;
            return new(i, dato.LineaId, rubro, dato.CodigoInsumo!, dato.RevisionInsumo, dato.DescripcionTecnica,
                precio, cantidades[0], cantidades[1], cantidades[2], cantidades[3],
                dato.CodigoUnspsc, dato.CodigoAuxiliar, dato.CodigoUnidad, anual);
        }
    }

    private static decimal Numero(string texto, int i, string campo, int escala, decimal maximo)
    {
        if (texto is null || !Regex.IsMatch(texto, escala == 2
            ? @"\A[0-9]+(\.[0-9]{1,2})?\z" : @"\A[0-9]+(\.[0-9]{1,4})?\z"))
            throw Invalido(i, campo);
        if (!decimal.TryParse(texto, NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out var valor) ||
            valor > maximo)
            throw Rango(i, campo);
        return valor;
    }

    private static FalloOperacion Invalido(int i, string campo) =>
        new(422, "LINEA_INVALIDA", $"lineas[{i}].{campo}", "Revise el formato y la precisión del valor.");
    private static FalloOperacion Rango(int i, string campo) =>
        new(422, "MONTO_FUERA_DE_RANGO", $"lineas[{i}].{campo}", "El valor supera el límite permitido.");
}
