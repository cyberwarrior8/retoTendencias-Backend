using System.Globalization;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Documents.Contracts;
using Pacc.Application.Documents.Ports;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Documentos(BaseInstitucional db) : IDocumentos
{
    private static NpgsqlCommand Comando(string sql, NpgsqlConnection cn, NpgsqlTransaction tx,
        SesionAutorizada actor, long expediente)
    {
        var cmd = new NpgsqlCommand(sql, cn, tx);
        cmd.Parameters.AddWithValue(actor.TenantId);
        cmd.Parameters.AddWithValue(expediente);
        cmd.Parameters.AddWithValue(actor.Sujeto);
        return cmd;
    }

    private static async Task Ejecutar(NpgsqlCommand cmd, CancellationToken ct)
    {
        try
        {
            await cmd.ExecuteNonQueryAsync(ct);
        }
        catch (PostgresException ex)
        {
            throw ex.SqlState switch
            {
                "P0002" => new FalloOperacion(404),
                "PH001" => new FalloOperacion(409, "CONFLICTO_IDEMPOTENCIA"),
                "PH003" => new FalloOperacion(409, "REVISION_OBSOLETA"),
                "PD401" => new FalloOperacion(409, "ESTADO_CARGA_INVALIDO"),
                _ => ex
            };
        }
    }

    public Task Abrir(SesionAutorizada actor, long expediente, Guid documento, RegistrarCarga carga, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await using var cmd = Comando("SELECT pacc.abrir_carga($1,$2,$3,$4,$5,$6,$7,$8,$9,$10::date,$11::date)",
                cn, tx, actor, expediente);
            cmd.Parameters.AddWithValue(documento);
            cmd.Parameters.AddWithValue(carga.ReferenciaOperacion);
            cmd.Parameters.AddWithValue(carga.RevisionEsperada);
            cmd.Parameters.AddWithValue(carga.Nombre);
            cmd.Parameters.AddWithValue(carga.Longitud);
            cmd.Parameters.AddWithValue(carga.Sha256);
            // Npgsql interpreta DateOnly.MinValue y MaxValue como infinitos al enlazar parámetros date.
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)carga.VigenteDesde?.ToString("O", CultureInfo.InvariantCulture) ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)carga.VigenteHasta?.ToString("O", CultureInfo.InvariantCulture) ?? DBNull.Value);
            await Ejecutar(cmd, token);
            return true;
        }, ct);

    public Task Avanzar(SesionAutorizada actor, long expediente, Guid operacion, string paso, string? almacen, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await using var cmd = Comando("SELECT pacc.avanzar_carga($1,$2,$3,$4,$5,$6)", cn, tx, actor, expediente);
            cmd.Parameters.AddWithValue(operacion);
            cmd.Parameters.AddWithValue(paso);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)almacen ?? DBNull.Value);
            await Ejecutar(cmd, token);
            return true;
        }, ct);

    private static async Task<bool> Exigir(NpgsqlConnection cn, NpgsqlTransaction tx, SesionAutorizada actor,
        long expediente, bool escritura, CancellationToken ct)
    {
        await using var cmd = Comando("SELECT pacc.exigir_documentos($1,$2,$3,$4)", cn, tx, actor, expediente);
        cmd.Parameters.AddWithValue(escritura);
        await Ejecutar(cmd, ct);
        return true;
    }

    public Task ExigirLectura(SesionAutorizada actor, long expediente, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, (cn, tx, token) => Exigir(cn, tx, actor, expediente, false, token), ct);

    public async Task<Registro> Carga(SesionAutorizada actor, long expediente, Guid operacion, bool escritura,
        CancellationToken ct) =>
        (await Leer(actor, expediente, operacion, null, null, null, 1, escritura, ct)).SingleOrDefault()
            ?? throw new FalloOperacion(404);

    public async Task<Registro> Version(SesionAutorizada actor, long expediente, Guid documento, long version,
        CancellationToken ct) =>
        (await Leer(actor, expediente, null, documento, version, null, 1, false, ct)).SingleOrDefault()
            ?? throw new FalloOperacion(404);

    public Task<Registro[]> Historial(SesionAutorizada actor, long expediente, long? antesDe, int limite,
        CancellationToken ct) => Leer(actor, expediente, null, null, null, antesDe, limite, false, ct);

    private Task<Registro[]> Leer(SesionAutorizada actor, long expediente, Guid? operacion, Guid? documento, long? version,
        long? antesDe, int limite, bool escritura, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await Exigir(cn, tx, actor, expediente, escritura, token);
            await using var cmd = Comando("""
                SELECT c.carga_id,c.documento_id,c.operacion,c.nombre,c.longitud,c.sha256,c.desde,c.hasta,
                    CASE WHEN c.hasta<hoy THEN 'vencida' WHEN c.desde>hoy THEN 'futura' ELSE 'vigente' END,
                    c.previa,(SELECT coalesce(max(v.previa)+1,0) FROM pacc.carga_documento v
                        WHERE v.tenant_id=c.tenant_id AND v.expediente_id=c.expediente_id
                            AND v.documento_id=c.documento_id AND v.estado='confirmada'),
                    c.creada,c.confirmada,c.estado,e.carpeta_objetos,c.version_objeto
                FROM pacc.carga_documento c JOIN pacc.expediente e USING (tenant_id,expediente_id)
                CROSS JOIN (SELECT (statement_timestamp() AT TIME ZONE 'America/Santo_Domingo')::date AS hoy) fecha
                WHERE c.tenant_id=$1 AND c.expediente_id=$2
                  AND ($4 IS NULL OR (c.operacion=$4 AND c.sujeto=$3))
                  AND ($5 IS NULL OR (c.documento_id=$5 AND c.estado='confirmada' AND c.previa+1=$6))
                  AND (c.estado='confirmada' OR c.sujeto=$3)
                  AND ($7 IS NULL OR c.carga_id<$7)
                ORDER BY c.carga_id DESC LIMIT $8
                """, cn, tx, actor, expediente);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Uuid, (object?)operacion ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Uuid, (object?)documento ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)version ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)antesDe ?? DBNull.Value);
            cmd.Parameters.AddWithValue(limite);
            List<Registro> result = [];
            await using var row = await cmd.ExecuteReaderAsync(token);
            while (await row.ReadAsync(token))
            {
                var previa = row.GetInt64(9);
                var datos = new Documento(expediente, row.GetGuid(1), row.GetGuid(2), row.GetString(3), row.GetInt32(4),
                    row.GetString(5), row.IsDBNull(6) ? null : row.GetFieldValue<DateOnly>(6),
                    row.IsDBNull(7) ? null : row.GetFieldValue<DateOnly>(7), row.IsDBNull(12) ? "sin_confirmar" : row.GetString(8),
                    previa, row.GetInt64(10), row.IsDBNull(12) ? null : previa + 1, row.GetFieldValue<DateTimeOffset>(11),
                    row.IsDBNull(12) ? null : row.GetFieldValue<DateTimeOffset>(12), row.GetString(13), "pendiente", false);
                var objeto = new Objeto(actor.TenantId, row.GetGuid(14), datos.DocumentoId);
                result.Add(new(row.GetInt64(0), datos,
                    new(objeto, row.IsDBNull(15) ? null : row.GetString(15), datos.Longitud, datos.Sha256)));
            }
            return result.ToArray();
        }, ct);
}
