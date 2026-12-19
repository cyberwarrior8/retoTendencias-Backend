using System.Globalization;
using System.Text;
using System.Text.Json;
using ClosedXML.Excel;
using Pacc.Application;
using Pacc.Application.Reporting.Contracts;
using Pacc.Application.Reporting.Ports;

namespace Pacc.Infrastructure.Reporting;

public sealed class ArchivoCompras(bool ensayo, string? fuente) : IArchivoReporte
{
    private const string Version = "DIGECOG-DEMO-1";
    private static readonly string[] Columnas = ["Registro", "Fecha", "Tipo", "Número", "Origen", "Solicitud", "Expediente", "Versión", "Grupo", "Departamento", "Nombre", "Trimestre", "Proyectos", "Proveedor", "Partida", "Auxiliar", "Rubro", "Importe", "Moneda"];
    private sealed record Plantilla(string Version, string[] Columnas);

    public ArchivoReporte Crear(ReporteCompras datos, string formato, string? versionPlantilla, CancellationToken ct)
    {
        if (formato == "digecog" && !ensayo)
            throw new FalloOperacion(404);
        var nombre = $"compras-{datos.Periodo.PeriodoId}-{datos.Corte:yyyyMMdd-HHmmss}";
        var contexto = Contexto(datos);
        switch (formato)
        {
            case "xlsx":
                return new(Excel(datos, contexto, ct),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", nombre + ".xlsx");
            case "pdf":
                return new(PdfCompras.Escribir(datos, contexto, fuente, ct), "application/pdf", nombre + ".pdf");
            case "digecog":
                Validar(versionPlantilla);
                return new(Csv(datos, contexto, true, ct), "text/csv; charset=utf-8", "digecog-demo-1-" + nombre + ".csv");
            case "csv":
                return new(Csv(datos, contexto, false, ct), "text/csv; charset=utf-8", nombre + ".csv");
            default:
                throw new FalloOperacion(422, "FORMATO_INVALIDO");
        }
    }

    private static void Validar(string? solicitada)
    {
        using var archivo = typeof(ArchivoCompras).Assembly.GetManifestResourceStream(
            "Pacc.Infrastructure.Reporting.Plantillas.digecog-demo-1.json");
        Plantilla? plantilla;
        try
        {
            plantilla = archivo is null ? null : JsonSerializer.Deserialize<Plantilla>(archivo);
        }
        catch (JsonException)
        {
            plantilla = null;
        }
        if (plantilla?.Version != Version || plantilla.Columnas is null ||
            !plantilla.Columnas.SequenceEqual(Columnas.Prepend("Plantilla")))
            throw new FalloOperacion(503, "ESTRUCTURA_DIGECOG_INVALIDA");
        if (solicitada is not null && solicitada != Version)
            throw new FalloOperacion(422, "VERSION_DIGECOG_INVALIDA", "versionPlantilla", "Use " + Version + ".");
    }

    private static string Valor(object? valor) => Convert.ToString(valor, CultureInfo.InvariantCulture) ?? "";

    private static (string, string)[] Contexto(ReporteCompras datos) =>
    [
        ("Período", Valor(datos.Periodo.PeriodoId)), ("Ejercicio", Valor(datos.Periodo.Anio)),
        ("Moneda", datos.Periodo.Moneda), ("Corte", JsonSerializer.Serialize(datos.Corte).Trim('"')),
        ("Versión del plan", Valor(datos.VersionId)), ("Departamento", Valor(datos.DepartamentoId)),
        ("Trimestre", Valor(datos.Trimestre)), ("Proyecto", Valor(datos.ProyectoId)),
        ("Proveedor", datos.Proveedor ?? ""), ("Partida", Valor(datos.PartidaId)), ("Filas", Valor(datos.TotalFilas)),
        ("Orden", datos.Totales.Orden), ("Contrato", datos.Totales.Contrato), ("Recepción", datos.Totales.Recepcion),
        ("Factura", datos.Totales.Factura), ("Pago", datos.Totales.Pago)
    ];

    internal static string[] Valores(FilaCompra f, string moneda) =>
    [
        Valor(f.RegistroId), f.Fecha.ToString("O", CultureInfo.InvariantCulture), f.Tipo, f.Numero,
        Valor(f.OrigenId), Valor(f.SolicitudId), Valor(f.ExpedienteId), Valor(f.VersionId), Valor(f.GrupoId),
        Valor(f.DepartamentoId), f.Departamento, Valor(f.Trimestre),
        string.Join(" ", f.Proyectos.Select(p => Valor(p.ProyectoId))), f.Proveedor ?? "", f.Partida ?? "",
        f.CodigoAuxiliar, f.Rubro, f.Importe, moneda
    ];

    private static string Campo(string texto)
    {
        // Conservar el texto citado. Las hojas de cálculo pueden interpretar una
        // fórmula incluso después de eliminar espacios, controles o una marca BOM.
        var inicio = 0;
        while (inicio < texto.Length && (char.IsWhiteSpace(texto[inicio]) || char.IsControl(texto[inicio]) ||
            char.GetUnicodeCategory(texto[inicio]) == UnicodeCategory.Format))
            inicio++;
        if (inicio < texto.Length && texto[inicio] is '=' or '+' or '-' or '@' or '\'' or '＝' or '＋' or '－' or '＠' ||
            texto.Length > 0 && texto[0] is '\t' or '\r' or '\n')
            texto = "'" + texto;
        return "\"" + texto.Replace("\"", "\"\"") + "\"";
    }

    private static byte[] Csv(ReporteCompras datos, (string, string)[] contexto, bool digecog, CancellationToken ct)
    {
        using var buffer = new MemoryStream();
        using (var salida = new StreamWriter(buffer, new UTF8Encoding(true), leaveOpen: true) { NewLine = "\r\n" })
        {
            void Escribir(IEnumerable<string> valores) => salida.WriteLine(string.Join(',', valores.Select(Campo)));
            if (digecog)
                Escribir(["Plantilla de ensayo", Version]);
            foreach (var (nombre, valor) in contexto)
                Escribir([nombre, valor]);
            salida.WriteLine();
            Escribir(digecog ? Columnas.Prepend("Plantilla") : Columnas);
            foreach (var fila in datos.Filas)
            {
                ct.ThrowIfCancellationRequested();
                var valores = Valores(fila, datos.Periodo.Moneda);
                Escribir(digecog ? valores.Prepend(Version) : valores);
            }
        }
        return buffer.ToArray();
    }

    private static void Texto(IXLCell celda, string valor)
    {
        if (valor.Length > 32767)
            throw new FalloOperacion(422, "CELDA_DEMASIADO_LARGA");
        celda.Style.NumberFormat.Format = "@";
        celda.Value = valor.StartsWith('\'') ? "'" + valor : valor;
    }

    private static byte[] Excel(ReporteCompras datos, (string, string)[] contexto, CancellationToken ct)
    {
        if (datos.TotalFilas > 1048575)
            throw new FalloOperacion(422, "DEMASIADAS_FILAS");
        using var libro = new XLWorkbook();
        var portada = libro.AddWorksheet("Contexto");
        var tabla = libro.AddWorksheet("Compras");
        var azul = XLColor.FromHtml("#173658");
        var verde = XLColor.FromHtml("#086C67");
        portada.Column(1).Width = 26;
        portada.Column(2).Width = 56;
        for (var i = 0; i < contexto.Length; i++)
        {
            var (clave, valor) = contexto[i];
            Texto(portada.Cell(i + 1, 1), clave);
            Texto(portada.Cell(i + 1, 2), valor);
            portada.Row(i + 1).Height = 23;
        }
        var claves = portada.Range(1, 1, contexto.Length, 1);
        claves.Style.Fill.BackgroundColor = azul;
        claves.Style.Font.FontColor = XLColor.White;
        claves.Style.Font.Bold = true;
        portada.Cell(9, 2).Style.Alignment.WrapText = true;
        portada.Row(9).Height = 50;
        for (var i = 0; i < Columnas.Length; i++)
        {
            Texto(tabla.Cell(1, i + 1), Columnas[i]);
            tabla.Column(i + 1).Width = i is 10 or 13 or 16 ? 38 : 24;
        }
        var titulos = tabla.Range(1, 1, 1, Columnas.Length);
        titulos.Style.Fill.BackgroundColor = verde;
        titulos.Style.Font.FontColor = XLColor.White;
        titulos.Style.Font.Bold = true;
        tabla.Row(1).Height = 25;
        tabla.SheetView.FreezeRows(1);
        int n = 1;
        foreach (var fila in datos.Filas)
        {
            ct.ThrowIfCancellationRequested();
            n++;
            var valores = Valores(fila, datos.Periodo.Moneda);
            for (var i = 0; i < valores.Length; i++)
                Texto(tabla.Cell(n, i + 1), valores[i]);
            if (n % 2 == 0)
                tabla.Range(n, 1, n, valores.Length).Style.Fill.BackgroundColor = XLColor.FromHtml("#EAF5F4");
        }
        if (n > 1)
            tabla.Range(1, 1, n, Columnas.Length).SetAutoFilter();
        using var buffer = new MemoryStream();
        libro.SaveAs(buffer);
        return buffer.ToArray();
    }
}
