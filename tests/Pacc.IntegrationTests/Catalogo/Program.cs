using System.Text;
using ClosedXML.Excel;
using Npgsql;
using Pacc.Infrastructure.Catalog;
using Pacc.Application.Catalog.Contracts;
using Pacc.Application.Identity.Ports;
using Pacc.Infrastructure.Persistence;

const string cabecera = "version_plantilla,codigo_insumo,nombre_insumo,descripcion_tecnica,codigo_unspsc,codigo_auxiliar,codigo_unidad,precio_referencia,estado,vigente_desde";
const string fila = "PACC-CAT-V1,INS-0001,Resma de papel,Papel,14111507,211101,RES,12.50,ACTIVO,2027-01-01";
static byte[] Archivo(string texto) => Encoding.UTF8.GetBytes($"{cabecera}\n{texto}\n");
static void Comprobar(bool condicion)
{
    if (!condicion)
        throw new Exception("Resultado de catálogo inesperado");
}

static byte[] Excel(bool control, bool corta, bool formula = false, bool conflicto = false,
    bool numerico = false, string declaracion = Plantilla.Version)
{
    using var libro = new XLWorkbook();
    var hoja = libro.Worksheets.Add("Insumos");
    if (control)
    {
        var version = libro.Worksheets.Add("Control");
        version.Cell("A1").Value = "version_plantilla";
        version.Cell("B1").Value = declaracion;
    }
    for (int i = corta ? 1 : 0; i < 10; i++)
    {
        int col = corta ? i : i + 1;
        hoja.Cell(1, col).Value = cabecera.Split(',')[i];
        hoja.Cell(2, col).Value = fila.Split(',')[i];
    }
    if (numerico)
    {
        hoja.Cell("F2").Value = 1234;
        hoja.Cell("F2").Style.NumberFormat.Format = "000000";
    }
    if (formula)
        hoja.Cell("H2").FormulaA1 = "10+2.5";
    if (conflicto)
        hoja.Cell("A2").Value = "PACC-CAT-V0";
    using var bytes = new MemoryStream();
    libro.SaveAs(bytes);
    return bytes.ToArray();
}

static void Rechazar(byte[] datos, string codigo, string archivo = "m.csv", string? valor = null)
{
    try { Plantilla.Leer(archivo, datos); }
    catch (CargaInvalida ex) when (ex.Errores.Any(e => e.Codigo == codigo && (valor is null || valor == e.Valor))) { return; }
    throw new Exception("Se aceptó " + codigo);
}

var entrada = Archivo(fila);
var esperado = Plantilla.Leer("m.csv", entrada).Single();
foreach (var ejemplo in new[] { Excel(false, false), Excel(true, true), Excel(true, false) })
    Comprobar(esperado == Plantilla.Leer("m.xlsx", ejemplo).Single());
Rechazar(Archivo(fila.Replace("V1", "V0")), "PLANTILLA_VERSION_NO_SOPORTADA");
Rechazar(Excel(true, false, conflicto: true), "PLANTILLA_VERSION_CONFLICTO", "m.xlsx");
Rechazar(Excel(true, false, declaracion: "PACC-CAT-V0"), "PLANTILLA_VERSION_CONFLICTO", "m.xlsx");
Rechazar(Excel(false, false, numerico: true), "CODIGO_REQUIERE_TEXTO", "m.xlsx", "1234");
Rechazar(Excel(false, false, formula: true), "FORMULA_NO_PERMITIDA", "m.xlsx", "=10+2.5");
Rechazar(Archivo(fila.Replace("12.50", "\"12,50\"")), "PRECIO_INVALIDO");
Rechazar(Archivo(fila + "\n" + fila.Replace("RES", "UND")), "CODIGO_INSUMO_DUPLICADO");
Rechazar(Encoding.UTF8.GetBytes("codigo\nX\n"), "CABECERA_INVALIDA");
Rechazar([0xff], "ARCHIVO_INVALIDO");

await using var db = NpgsqlDataSource.Create(Environment.GetEnvironmentVariable("PACC_TEST_DB")
    ?? throw new Exception("Configure PACC_TEST_DB para la base desechable."));
var importador = new ImportadorCatalogo(new BaseInstitucional(db, new OrigenPrueba()));
string referencia = Guid.NewGuid().ToString();
Task<LoteConfirmado> Cargar(byte[] datos, string clave, string sujeto = "demo") =>
    importador.Aplicar(101, sujeto, clave, "dato.csv", datos, default);

async Task<long> Contar()
{
    await using var cn = await db.OpenConnectionAsync();
    await using var tx = await cn.BeginTransactionAsync();
    await using var inicio = new NpgsqlCommand("SELECT pacc.fijar_contexto(101)", cn, tx);
    await inicio.ExecuteNonQueryAsync();
    await using var cmd = new NpgsqlCommand("SELECT count(*) FROM pacc.insumo", cn, tx);
    return (long)(await cmd.ExecuteScalarAsync())!;
}

var antes = await Contar();
if (Environment.GetEnvironmentVariable("PACC_TEST_MIGRATION") is string migracion)
{
    await using var otra = new NpgsqlConnection(migracion);
    await otra.OpenAsync();
    await using var tx = await otra.BeginTransactionAsync();
    await using var cambio = new NpgsqlCommand("""
        UPDATE pacc.unidades_medida SET activo=false WHERE tenant_id=101 AND codigo_unidad='RES'
        """, otra, tx);
    Comprobar(await cambio.ExecuteNonQueryAsync() == 1);
    try
    {
        var carga = Cargar(entrada, referencia);
        await Task.Delay(300);
        Comprobar(!carga.IsCompleted);
        await tx.CommitAsync();
        try
        {
            await carga;
            throw new Exception("Se aceptó la unidad inactivada");
        }
        catch (CargaInvalida ex) when (ex.Errores.Single() is { Campo: "codigo_unidad", Fila: 2 }) { }
    }
    finally
    {
        await tx.DisposeAsync();
        await using var restaurar = new NpgsqlCommand("""
            UPDATE pacc.unidades_medida SET activo=true WHERE tenant_id=101 AND codigo_unidad='RES'
            """, otra);
        await restaurar.ExecuteNonQueryAsync();
    }
    Comprobar(await Contar() == antes);
}
var lote = Archivo(fila + "\n" + fila.Replace("0001", "0002"));
try
{
    await Cargar(Archivo(fila.Replace("RES", "UND")), referencia);
    throw new Exception("Se aceptó la unidad ajena");
}
catch (CargaInvalida ex) when (ex.Errores.Single().Campo == "codigo_unidad") { }
// Forzar error de registro DESPUÉS de insertar ambas revisiones.
try
{
    await Cargar(lote, referencia, "");
    throw new Exception("Se aceptó un lote sin responsable");
}
catch (PostgresException ex) when (ex.SqlState == "23514") { }
Comprobar(await Contar() == antes);
var pares = await Task.WhenAll(Cargar(lote, referencia), Cargar(lote, referencia));
Comprobar(pares[0].ImportacionId == pares[1].ImportacionId && pares[0].Filas.Length == 2);
Comprobar(await Contar() == antes + 2);
try
{
    await Cargar(entrada, referencia);
    throw new Exception("Se aceptó otra carga con la misma referencia");
}
catch (ConflictoImportacion) { }
var baja = await Cargar(Archivo(fila.Replace("ACTIVO", "INACTIVO")), referencia + "-baja");
Comprobar(baja.Filas.Single().Revision == pares[0].Filas[0].Revision + 1);
Console.WriteLine("ESC-008 a ESC-012: formatos, referencias, rollback, concurrencia y revisiones correctos.");

sealed class OrigenPrueba : IOrigenSolicitud
{
    public string Ip => "127.0.0.1";
    public string Correlacion => "prueba-catalogo";
}
