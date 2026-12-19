using System.Globalization;
using System.Security.Cryptography;
using System.Text.Json;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Commands;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;
using Pacc.Infrastructure.Planning;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Importaciones(BaseInstitucional db) : IImportaciones
{
    private sealed record Contexto(long Ejercicio, int Anio, long Periodo, string Moneda, int Anteriores,
        string? Objetivo, long? Revision, string? Formato, string? Archivo, string? Huella, int[]? Filas);

    public Task<ResultadoImportacion> ConsultarAsync(SesionAutorizada actor, string id, Guid referencia, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            var contexto = await Consultar(cn, tx, actor, id, referencia, token);
            if (contexto.Objetivo != id || contexto.Huella == null)
                throw new FalloOperacion(404);
            return await Recuperar(cn, tx, actor, id, referencia, contexto, token);
        }, ct);

    public Task<ResultadoImportacion> ProcesarAsync(SesionAutorizada actor, CargaLineas carga, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            try
            {
                var id = carga.RequerimientoId;
                var referencia = carga.ReferenciaOperacion;
                var archivo = Convert.ToHexString(SHA256.HashData(carga.Archivo));
                // Misma clave que 020. Consultar el resultado antes de depender del catálogo actual.
                await using (var inicio = new NpgsqlCommand("""
                    SELECT pg_advisory_xact_lock(hashtextextended('lineas:'||$1::text||':'||$2::text,0))
                    """, cn, tx))
                {
                    inicio.Parameters.AddWithValue(actor.TenantId);
                    inicio.Parameters.AddWithValue(referencia);
                    await inicio.ExecuteNonQueryAsync(token);
                }
                var contexto = await Consultar(cn, tx, actor, id, referencia, token);
                if (contexto.Objetivo != null)
                {
                    if (contexto.Objetivo != id || contexto.Revision - 1 != carga.RevisionEsperada ||
                        contexto.Archivo != archivo || contexto.Formato != carga.Formato ||
                        carga.HuellaValidacion != null && contexto.Huella != carga.HuellaValidacion)
                        throw new FalloOperacion(409, "CONFLICTO_IDEMPOTENCIA", "referenciaOperacion",
                            "La referencia ya identifica otra operación. Consulte la confirmación.");
                    return await Recuperar(cn, tx, actor, id, referencia, contexto, token);
                }

                var plantilla = new PlantillaRequerimientos(carga);
                var (anteriores, catalogo) = await Prevalidar(cn, tx, actor, carga, plantilla.Codigos, token);
                contexto = contexto with { Anteriores = anteriores };
                var lineas = plantilla.Validar(catalogo);
                var huella = Convert.ToHexString(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(new
                {
                    actor.TenantId,
                    actor.Sujeto,
                    actor.DepartamentoId,
                    id,
                    referencia,
                    carga.RevisionEsperada,
                    carga.Formato,
                    archivo,
                    Version = ImportarLineas.Version,
                    Revisiones = lineas.Select(l => l.RevisionInsumo)
                })));
                int[] numeros = plantilla.Numeros;
                if (carga.HuellaValidacion == null)
                {
                    var filas = lineas.Select(l =>
                    {
                        var insumo = catalogo[l.CodigoInsumo];
                        return new FilaImportada(numeros[l.Posicion], "VALIDADA", null, l.CodigoInsumo, insumo.Revision,
                            insumo.Nombre, insumo.Unspsc, insumo.Auxiliar, insumo.Unidad, Importe(l.ImporteAnual));
                    }).ToArray();
                    return new ResultadoImportacion(referencia, carga.Formato, ImportarLineas.Version, "REEMPLAZO_TOTAL",
                        "VALIDADO", id, contexto.Ejercicio, contexto.Anio, contexto.Periodo, carga.RevisionEsperada,
                        null, contexto.Moneda, contexto.Anteriores, filas.Length, 0, Importe(lineas.Sum(l => l.ImporteAnual)),
                        huella, filas);
                }
                if (carga.HuellaValidacion != huella)
                    throw new FalloOperacion(409, "PREVALIDACION_OBSOLETA", "huellaValidacion",
                        "El archivo, la operación o las versiones del catálogo cambiaron. Vuelva a prevalidar.");

                await using var guardar = new NpgsqlCommand(
                    "SELECT pacc.confirmar_importacion($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)", cn, tx);
                guardar.Parameters.AddWithValue(actor.TenantId);
                guardar.Parameters.AddWithValue(actor.Sujeto);
                guardar.Parameters.AddWithValue(actor.DepartamentoId!.Value);
                guardar.Parameters.AddWithValue(id);
                guardar.Parameters.AddWithValue(carga.RevisionEsperada);
                guardar.Parameters.AddWithValue(referencia);
                guardar.Parameters.AddWithValue(carga.Formato);
                guardar.Parameters.AddWithValue(archivo);
                guardar.Parameters.AddWithValue(huella);
                guardar.Parameters.AddWithValue(numeros);
                guardar.Parameters.AddWithValue(NpgsqlDbType.Jsonb, JsonSerializer.SerializeToUtf8Bytes(lineas, Lineas.Nombres));
                await guardar.ExecuteNonQueryAsync(token);
                return await Recuperar(cn, tx, actor, id, referencia,
                    contexto with { Formato = carga.Formato, Huella = huella, Filas = numeros }, token);
            }
            catch (PostgresException ex)
            {
                throw Lineas.Fallo(ex);
            }
        }, ct);

    private static string Importe(decimal monto) => monto.ToString("F2", CultureInfo.InvariantCulture);

    private static async Task<Contexto> Consultar(NpgsqlConnection cn, NpgsqlTransaction tx, SesionAutorizada actor,
        string id, Guid referencia, CancellationToken ct)
    {
        await using var cmd = new NpgsqlCommand("""
            SELECT e.ejercicio_id,e.anio,r.periodo_id,e.moneda,coalesce(v.numero_lineas,0),
                o.requerimiento_id,o.revision,i.formato,i.sha256_archivo,i.huella_validacion,i.filas
            FROM pacc.requerimiento r JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
            LEFT JOIN pacc.operacion_lineas o ON o.tenant_id=r.tenant_id AND o.sujeto=$4 AND o.referencia=$5
            LEFT JOIN pacc.importacion_lineas i
                ON (i.tenant_id,i.sujeto,i.referencia)=(o.tenant_id,o.sujeto,o.referencia)
            LEFT JOIN pacc.revision_requerimiento v ON v.tenant_id=r.tenant_id AND v.ejercicio_id=r.ejercicio_id
                AND v.requerimiento_id=r.requerimiento_id AND v.revision=o.revision-1
            WHERE r.tenant_id=$1 AND r.departamento_id=$2 AND r.requerimiento_id=$3
            """, cn, tx);
        cmd.Parameters.AddWithValue(actor.TenantId);
        cmd.Parameters.AddWithValue(actor.DepartamentoId!.Value);
        cmd.Parameters.AddWithValue(id);
        cmd.Parameters.AddWithValue(actor.Sujeto);
        cmd.Parameters.AddWithValue(referencia);
        await using var row = await cmd.ExecuteReaderAsync(ct);
        if (!await row.ReadAsync(ct))
            throw new FalloOperacion(404);
        string? Texto(int i) => row.IsDBNull(i) ? null : row.GetString(i);
        return new(row.GetInt64(0), row.GetInt16(1), row.GetInt64(2), row.GetString(3), row.GetInt32(4),
            Texto(5), row.IsDBNull(6) ? null : row.GetInt64(6), Texto(7), Texto(8), Texto(9),
            row.IsDBNull(10) ? null : row.GetFieldValue<int[]>(10));
    }

    private static async Task<(int Anteriores, Dictionary<string, ReferenciaInsumo> Catalogo)> Prevalidar(
        NpgsqlConnection cn, NpgsqlTransaction tx, SesionAutorizada actor, CargaLineas carga, string[] codigos, CancellationToken ct)
    {
        int anteriores;
        await using (var cmd = new NpgsqlCommand("SELECT pacc.prevalidar_importacion($1,$2,$3,$4)", cn, tx))
        {
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(actor.DepartamentoId!.Value);
            cmd.Parameters.AddWithValue(carga.RequerimientoId);
            cmd.Parameters.AddWithValue(carga.RevisionEsperada);
            anteriores = (int)(await cmd.ExecuteScalarAsync(ct))!;
        }
        await using var catalogo = new NpgsqlCommand("""
            SELECT codigo_insumo,revision,nombre_insumo,codigo_unspsc,codigo_auxiliar,codigo_unidad
            FROM pacc.catalogo_en((clock_timestamp() AT TIME ZONE 'America/Santo_Domingo')::date)
            WHERE tenant_id=$1 AND codigo_insumo=ANY($2)
            """, cn, tx);
        catalogo.Parameters.AddWithValue(actor.TenantId);
        catalogo.Parameters.AddWithValue(codigos);
        await using var rows = await catalogo.ExecuteReaderAsync(ct);
        var resultado = new Dictionary<string, ReferenciaInsumo>();
        while (await rows.ReadAsync(ct))
            resultado.Add(rows.GetString(0), new(rows.GetInt64(1), rows.GetString(2),
                rows.GetString(3), rows.GetString(4), rows.GetString(5)));
        return (anteriores, resultado);
    }

    private static async Task<ResultadoImportacion> Recuperar(NpgsqlConnection cn, NpgsqlTransaction tx,
        SesionAutorizada actor, string id, Guid referencia, Contexto contexto, CancellationToken ct)
    {
        var detalle = await Lineas.Leer(cn, tx, actor, id, referencia, ct);
        var filas = detalle.Lineas.Select((l, i) => new FilaImportada(contexto.Filas![i], "CONFIRMADA",
            l.LineaId, l.CodigoInsumo, l.RevisionInsumo, l.NombreInsumo,
            l.CodigoUnspsc, l.CodigoAuxiliar, l.CodigoUnidad, l.ImporteAnual)).ToArray();
        return new(referencia, contexto.Formato!, ImportarLineas.Version, "REEMPLAZO_TOTAL", "CONFIRMADO",
            id, contexto.Ejercicio, contexto.Anio, contexto.Periodo, detalle.Revision - 1, detalle.Revision,
            detalle.Moneda, contexto.Anteriores, filas.Length, filas.Length, detalle.MontoAnual, contexto.Huella!, filas);
    }
}
