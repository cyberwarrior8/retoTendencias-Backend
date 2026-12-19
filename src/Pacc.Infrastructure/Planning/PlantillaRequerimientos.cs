using System.Text.Json;
using Pacc.Application;
using Pacc.Application.Catalog.Contracts;
using Pacc.Application.Planning.Commands;
using Pacc.Application.Planning.Contracts;
using Pacc.Infrastructure.Catalog;

namespace Pacc.Infrastructure.Planning;

internal sealed record ReferenciaInsumo(long Revision, string Nombre, string Unspsc, string Auxiliar, string Unidad);

internal sealed class PlantillaRequerimientos
{
    private static readonly string[] Campos = ["version_plantilla", "codigo_insumo", "rubro", "descripcion_tecnica",
        "precio_unitario", "cantidad_t1", "cantidad_t2", "cantidad_t3", "cantidad_t4"];
    private readonly List<(int Numero, string[] Datos)> filas = [];
    private readonly List<ErrorCatalogo> celdas = [];

    public int[] Numeros => filas.Select(f => f.Numero).ToArray();
    public string[] Codigos => filas.Select(f => f.Datos[1]).Where(c => c.Length <= 32 && !c.Contains('\0')).Distinct().ToArray();

    public PlantillaRequerimientos(CargaLineas carga)
    {
        try
        {
            var entrada = carga.Formato == "csv" ? Plantilla.Csv(carga.Archivo)
                : Plantilla.Excel(carga.Archivo, "Lineas", Campos, [1], celdas, [4, 5, 6, 7, 8]);
            using var lector = entrada.GetEnumerator();
            if (!lector.MoveNext() || lector.Current.Item1 != 1 || !lector.Current.Item2.SequenceEqual(Campos))
                throw Error("CABECERA_INVALIDA");
            while (lector.MoveNext())
            {
                var (numero, datos) = lector.Current;
                if (filas.Count == 5000)
                    throw Error("LIMITE_FILAS", numero);
                if (datos.Length != Campos.Length)
                    throw Error("COLUMNAS_INVALIDAS", numero);
                if (datos[0] != ImportarLineas.Version)
                    throw Error("PLANTILLA_VERSION_NO_SOPORTADA", numero, Campos[0], datos[0]);
                filas.Add((numero, datos));
            }
            if (filas.Count == 0)
                throw Error("SIN_FILAS");
        }
        catch (ImportacionInvalida) { throw; }
        catch (CargaInvalida ex)
        {
            var e = ex.Errores[0];
            throw Error(e.Codigo, e.Fila, e.Campo, e.Valor);
        }
        catch (Exception ex) when (ex is not (OutOfMemoryException or OperationCanceledException))
        {
            throw Error("ARCHIVO_INVALIDO");
        }
    }

    private static ImportacionInvalida Error(string codigo, int fila = 1, string campo = "archivo", string valor = "") =>
        new("archivo", [new(fila, campo, codigo, valor)]);

    public LineaValidada[] Validar(IReadOnlyDictionary<string, ReferenciaInsumo> catalogo)
    {
        var errores = celdas.Select(e => new ErrorImportacion(e.Fila, e.Campo, e.Codigo, e.Valor)).ToList();
        var defectuosas = celdas.Select(e => e.Fila).ToHashSet();
        var correctas = new List<int>();
        var datos = new List<LineaValidada>();
        var lote = new AdministrarLineas.ValidacionLote();
        foreach (var (numero, fila) in filas)
        {
            if (defectuosas.Contains(numero))
                continue;
            int inicio = errores.Count;
            for (int i = 1; i < fila.Length; i++)
            {
                var valor = fila[i].AsSpan().TrimStart();
                if (!valor.IsEmpty && (valor[0] is '=' or '@' or '+' || i is 2 or 3 && valor[0] == '-'))
                    errores.Add(new(numero, Campos[i], "FORMULA_NO_PERMITIDA", fila[i]));
                else if (i >= 4 && valor is "#REF!" or "#VALUE!" or "#DIV/0!" or "#N/A")
                    errores.Add(new(numero, Campos[i], "CELDA_ERROR", fila[i]));
            }
            if (errores.Count != inicio)
                continue;
            if (!catalogo.TryGetValue(fila[1], out var insumo))
            {
                errores.Add(new(numero, Campos[1], "INSUMO_INACTIVO", fila[1]));
                continue;
            }
            var entrada = new DatosLinea(fila[2], fila[1], insumo.Revision, fila[4], fila[5], fila[6], fila[7], fila[8],
                DescripcionTecnica: fila[3] == "" ? null : fila[3]);
            try
            {
                datos.Add(lote.Validar(entrada, datos.Count));
                correctas.Add(numero);
            }
            catch (FalloOperacion ex) when (ex.Status == 422)
            {
                var campo = JsonNamingPolicy.SnakeCaseLower.ConvertName(ex.Campo!.Split('.')[^1]);
                var index = Array.IndexOf(Campos, campo);
                errores.Add(new(numero, campo, ex.Codigo!, index < 0 ? "" : fila[index]));
            }
        }
        if (errores.Count != 0)
            throw new ImportacionInvalida("fila", errores.OrderBy(e => e.Fila).ToArray(), correctas.ToArray());

        return datos.ToArray();
    }
}
