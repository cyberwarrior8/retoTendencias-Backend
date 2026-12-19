using System.Globalization;
using System.IO.Compression;
using System.Text;
using System.Text.RegularExpressions;
using ClosedXML.Excel;
using DocumentFormat.OpenXml;
using DocumentFormat.OpenXml.Packaging;
using DocumentFormat.OpenXml.Spreadsheet;
using Microsoft.VisualBasic.FileIO;
using Pacc.Application.Catalog.Commands;
using Pacc.Application.Catalog.Contracts;

namespace Pacc.Infrastructure.Catalog;

public static class Plantilla
{
    public const string Version = "PACC-CAT-V1";
    public const int MaxBytes = AdministrarCatalogo.MaxBytes;
    private static readonly string[] Campos = ["version_plantilla", "codigo_insumo", "nombre_insumo",
        "descripcion_tecnica", "codigo_unspsc", "codigo_auxiliar", "codigo_unidad",
        "precio_referencia", "estado", "vigente_desde"];

    internal static List<FilaInsumo> Leer(DatosInsumo datos) =>
        Validar([(1, Campos), (2, [Version, datos.Codigo ?? "", datos.Nombre ?? "", datos.DescripcionTecnica ?? "",
            datos.CodigoUnspsc ?? "", datos.CodigoAuxiliar ?? "", datos.CodigoUnidad ?? "",
            datos.PrecioReferencia ?? "", datos.Estado ?? "", datos.VigenteDesde ?? ""])]);

    public static List<FilaInsumo> Leer(string archivo, byte[] datos)
    {
        if (datos.Length is 0 or > MaxBytes)
            throw Error("TAMANO_INVALIDO");
        try
        {
            return Validar(Path.GetExtension(archivo).ToLowerInvariant() switch
            {
                ".csv" => Csv(datos),
                ".xlsx" => Excel(datos, "Insumos", Campos, [1, 4, 5, 6]),
                _ => throw Error("FORMATO_INVALIDO")
            });
        }
        catch (CargaInvalida) { throw; }
        catch (Exception ex) when (ex is not (OutOfMemoryException or OperationCanceledException))
        {
            throw Error("ARCHIVO_INVALIDO");
        }
    }

    private static CargaInvalida Error(string codigo, int fila = 1, string campo = "archivo", string valor = "") =>
        new(new ErrorCatalogo(fila, campo, codigo, valor));

    internal static IEnumerable<(int, string[])> Csv(byte[] datos)
    {
        var texto = new UTF8Encoding(false, true).GetString(datos).TrimStart('\uFEFF');
        using var parser = new TextFieldParser(new StringReader(texto)) { TrimWhiteSpace = false };
        parser.SetDelimiters(",");
        // ReadFields omite los renglones vacíos. Conservar el inicio físico del registro,
        // también después de campos entre comillas con saltos de línea.
        using var ubicacion = new StringReader(texto);
        int numero = 0;
        while (!parser.EndOfData)
        {
            int inicio = (int)parser.LineNumber;
            while (ubicacion.ReadLine() is string linea)
            {
                numero++;
                if (numero >= inicio && !string.IsNullOrWhiteSpace(linea))
                    break;
            }
            yield return (numero, parser.ReadFields()!);
        }
    }

    // La conversión de un valor decimal a double puede alterar los centavos o redondear a cero.
    // Tomar el literal del XML original antes de validar escala y rango, como se hace en CSV.
    private static Dictionary<string, string> NumerosOriginales(byte[] datos, string hoja)
    {
        using var archivo = new MemoryStream(datos, writable: false);
        using var libro = SpreadsheetDocument.Open(archivo, false);
        var principal = libro.WorkbookPart!;
        var registro = principal.Workbook.Sheets!.Elements<Sheet>().Single(s => s.Name?.Value == hoja);
        using var lector = OpenXmlReader.Create(principal.GetPartById(registro.Id!.Value!));
        var numeros = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        while (lector.Read())
        {
            if (!lector.IsStartElement || lector.ElementType != typeof(Cell))
                continue;
            var celda = (Cell)lector.LoadCurrentElement()!;
            if (celda.DataType != null && celda.DataType.Value != CellValues.Number ||
                celda.CellReference?.Value is not string direccion || celda.CellValue?.InnerText is not string numero)
                continue;
            if (numeros.Count >= 50_010)
                throw Error("LIMITE_FILAS");
            numeros.Add(direccion, numero);
        }
        return numeros;
    }

    internal static IEnumerable<(int, string[])> Excel(byte[] datos, string nombreHoja, string[] campos,
        int[] codigos, List<ErrorCatalogo>? errores = null, int[]? decimales = null)
    {
        using var stream = new MemoryStream(datos);
        using (var zip = new ZipArchive(stream, ZipArchiveMode.Read, true))
            if (zip.Entries.Sum(e => e.Length) > 50_000_000)
                throw Error("TAMANO_INVALIDO");
        stream.Position = 0;
        using var libro = new XLWorkbook(stream);
        var hoja = libro.Worksheet(nombreHoja);
        var control = libro.Worksheets.FirstOrDefault(h => h.Name == "Control");
        if (control != null && (control.Cell("A1").HasFormula || control.Cell("B1").HasFormula ||
            control.Cell("A1").GetString() != campos[0]))
            throw Error("PLANTILLA_VERSION_NO_SOPORTADA", 1, campos[0]);

        var declarada = control?.Cell("B1").GetString();
        bool corta = control != null && !hoja.Cell("A1").HasFormula && hoja.Cell("A1").GetString() == campos[1];
        int ancho = campos.Length - (corta ? 1 : 0);
        if (hoja.LastColumnUsed()?.ColumnNumber() > ancho)
            throw Error("CABECERA_INVALIDA");
        var numeros = decimales == null ? null : NumerosOriginales(datos, hoja.Name);
        foreach (var row in hoja.RowsUsed())
        {
            int fila = row.RowNumber();
            var valores = new string[campos.Length];
            for (int i = 0; i < campos.Length; i++)
            {
                if (corta && i == 0)
                {
                    valores[0] = fila == 1 ? campos[0] : declarada!;
                    continue;
                }
                var cell = row.Cell(i + (corta ? 0 : 1));
                string? error = cell.HasFormula ? "FORMULA_NO_PERMITIDA"
                    : cell.DataType == XLDataType.Error ? "CELDA_ERROR"
                    : fila > 1 && codigos.Contains(i) && cell.DataType != XLDataType.Text ? "CODIGO_REQUIERE_TEXTO" : null;
                if (fila > 1 && error == null && decimales?.Contains(i) == true && cell.DataType == XLDataType.Number)
                {
                    if (!numeros!.TryGetValue(cell.Address.ToStringRelative(), out var numero))
                        error = "DECIMAL_REQUIERE_TEXTO";
                    valores[i] = numero ?? "";
                }
                else
                    valores[i] = cell.HasFormula ? "=" + cell.FormulaA1 : cell.Value.ToString(CultureInfo.InvariantCulture);
                if (error != null)
                {
                    if (errores == null || fila == 1 || i == 0)
                        throw Error(error, fila, campos[i], valores[i]);
                    errores.Add(new(fila, campos[i], error, valores[i]));
                }
            }
            if (control != null && fila > 1 && valores[0] != declarada)
                throw Error("PLANTILLA_VERSION_CONFLICTO", fila, campos[0]);
            yield return (fila, valores);
        }
    }

    private static List<FilaInsumo> Validar(IEnumerable<(int, string[])> entrada)
    {
        using var iter = entrada.GetEnumerator();
        if (!iter.MoveNext() || iter.Current.Item1 != 1 || !iter.Current.Item2.SequenceEqual(Campos))
            throw Error("CABECERA_INVALIDA");
        var filas = new List<FilaInsumo>();
        var errores = new List<ErrorCatalogo>();
        var vistos = new HashSet<string>();
        while (iter.MoveNext())
        {
            var (n, f) = iter.Current;
            if (filas.Count == 5000)
                throw Error("LIMITE_FILAS", n);
            if (f.Length != 10)
                throw Error("COLUMNAS_INVALIDAS", n);
            if (f[0] != Version)
                throw Error("PLANTILLA_VERSION_NO_SOPORTADA", n, Campos[0]);

            void ValidarCampo(int i, bool ok, string code = "CAMPO_INVALIDO")
            {
                if (!ok)
                    errores.Add(new(n, Campos[i], code, f[i]));
            }

            ValidarCampo(1, Regex.IsMatch(f[1], @"\A[A-Z0-9_-]{2,32}\z"));
            ValidarCampo(1, vistos.Add(f[1]), "CODIGO_INSUMO_DUPLICADO");
            // PostgreSQL length(text) cuenta puntos de código, no unidades UTF-16.
            ValidarCampo(2, f[2].Trim().EnumerateRunes().Count() >= 3 &&
                f[2].EnumerateRunes().Count() <= 200 && !f[2].Contains('\0'));
            ValidarCampo(3, f[3].EnumerateRunes().Count() <= 500 && !f[3].Contains('\0'));
            foreach (int i in new[] { 2, 3 })
                ValidarCampo(i, !Regex.IsMatch(f[i], @"^\s*[=+@-]"), "FORMULA_NO_PERMITIDA");
            ValidarCampo(4, Regex.IsMatch(f[4], @"\A[0-9]{8}\z"));
            ValidarCampo(5, Regex.IsMatch(f[5], @"\A[A-Z0-9.-]{2,20}\z"));
            ValidarCampo(6, Regex.IsMatch(f[6], @"\A[A-Z0-9]{2,16}\z"));
            bool precioOk = decimal.TryParse(f[7], NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture,
                out decimal precio);
            ValidarCampo(7, precioOk && Regex.IsMatch(f[7], @"\A[0-9]+(\.[0-9]{1,2})?\z") &&
                precio <= 9999999999999999.99m, "PRECIO_INVALIDO");
            var estado = f[8].ToUpperInvariant();
            ValidarCampo(8, estado is "ACTIVO" or "INACTIVO");
            ValidarCampo(9, DateOnly.TryParseExact(f[9], "yyyy-MM-dd", CultureInfo.InvariantCulture,
                DateTimeStyles.None, out var desde));
            filas.Add(new(n, f[1], f[2], f[3], f[4], f[5], f[6], precio, estado, desde));
        }
        if (errores.Count > 0)
            throw new CargaInvalida(errores.ToArray());
        if (filas.Count == 0)
            throw Error("SIN_FILAS");
        return filas;
    }
}
