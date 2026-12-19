using System.Text.Json;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Interoperability.Contracts;
using Pacc.Application.Interoperability.Ports;
using Pacc.Infrastructure.Integrations.Dgcp;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class GeneracionesDgcp(BaseInstitucional db) : IDgcp
{
    public Task<ReciboDgcp> GenerarAsync(long tenant, string sujeto, long periodo, long version, SolicitudDgcp datos,
        CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            // Leer en una sentencia posterior a la espera. El reintento recupera incluso un rechazo
            // y sigue disponible cuando una publicación posterior sustituye el corte.
            await using var bloqueo = new NpgsqlCommand("""
                SELECT pg_advisory_xact_lock(hashtextextended('dgcp:'||$1::bigint::text||':'||$2::uuid::text,0))
                """, c, tx);
            bloqueo.Parameters.AddWithValue(tenant);
            bloqueo.Parameters.AddWithValue(datos.ReferenciaOperacion);
            await bloqueo.ExecuteNonQueryAsync(token);
            if (await Buscar(c, tx, datos.ReferenciaOperacion, token) is { } previa)
            {
                if (previa.Sujeto != sujeto || previa.Recibo.PeriodoId != periodo ||
                    previa.Recibo.VersionId != version || previa.Recibo.Formato != datos.Formato)
                    throw new FalloOperacion(409, "CONFLICTO_IDEMPOTENCIA");
                return previa.Recibo;
            }

            var fuente = await Fuente(c, tx, periodo, version, token);
            var intento = fuente.Generar(datos.Formato);
            await using var cmd = new NpgsqlCommand("SELECT pacc.guardar_dgcp($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)", c, tx);
            cmd.Parameters.AddWithValue(tenant);
            cmd.Parameters.AddWithValue(periodo);
            cmd.Parameters.AddWithValue(version);
            cmd.Parameters.AddWithValue(sujeto);
            cmd.Parameters.AddWithValue(datos.ReferenciaOperacion);
            cmd.Parameters.AddWithValue(datos.Formato);
            cmd.Parameters.AddWithValue(intento.Filas);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bytea, (object?)intento.Archivo ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)intento.Error?.Codigo ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)intento.Error?.Campo ?? DBNull.Value);
            try
            {
                await cmd.ExecuteNonQueryAsync(token);
            }
            catch (PostgresException ex) when (ex.SqlState == "PD001")
            {
                throw new FalloOperacion(409, "PUBLICACION_NO_VIGENTE");
            }
            catch (PostgresException ex) when (ex.SqlState == PostgresErrorCodes.NoDataFound)
            {
                throw new FalloOperacion(404);
            }
            return (await Buscar(c, tx, datos.ReferenciaOperacion, token))?.Recibo ?? throw new FalloOperacion(503);
        }, ct);

    public Task<ReciboDgcp> ReciboAsync(long tenant, string sujeto, long periodo, long version, Guid referencia,
        CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            var intento = await Buscar(c, tx, referencia, token);
            if (intento is not { } propio || propio.Sujeto != sujeto || propio.Recibo.PeriodoId != periodo ||
                propio.Recibo.VersionId != version)
                throw new FalloOperacion(404);
            return propio.Recibo;
        }, ct);

    public Task<byte[]> ArchivoAsync(long tenant, string sujeto, long periodo, long version, Guid referencia,
        CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT archivo FROM pacc.generacion_dgcp
                WHERE sujeto=$1 AND periodo_id=$2 AND version_id=$3 AND referencia=$4
                """, c, tx);
            cmd.Parameters.AddWithValue(sujeto);
            cmd.Parameters.AddWithValue(periodo);
            cmd.Parameters.AddWithValue(version);
            cmd.Parameters.AddWithValue(referencia);
            var archivo = await cmd.ExecuteScalarAsync(token);
            if (archivo is null)
                throw new FalloOperacion(404);
            return archivo as byte[] ?? throw new FalloOperacion(409, "ARCHIVO_NO_DISPONIBLE");
        }, ct);

    public Task<ValidacionDgcp> ValidarAsync(long tenant, long periodo, long version, JsonElement archivo, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            var fuente = await Fuente(c, tx, periodo, version, token);
            var error = fuente.Validar(archivo);
            return new ValidacionDgcp(error is null, error);
        }, ct);

    private static async Task<PlantillaDgcp> Fuente(NpgsqlConnection c, NpgsqlTransaction tx, long periodo, long version,
        CancellationToken token)
    {
        await using var cmd = new NpgsqlCommand("""
            SELECT e.anio,d.operacion,d.instante FROM pacc.version_plan v
            JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
            LEFT JOIN pacc.decision_plan d ON d.tenant_id=v.tenant_id AND d.version_id=v.version_id AND d.revision=3
            WHERE v.periodo_id=$1 AND v.version_id=$2
            """, c, tx);
        cmd.Parameters.AddWithValue(periodo);
        cmd.Parameters.AddWithValue(version);
        await using var row = await cmd.ExecuteReaderAsync(token);
        if (!await row.ReadAsync(token))
            throw new FalloOperacion(404);
        if (row.IsDBNull(1))
            throw new FalloOperacion(409, "VERSION_NO_PUBLICADA");
        var anio = row.GetInt16(0);
        var referencia = row.GetGuid(1);
        var publicada = row.GetFieldValue<DateTimeOffset>(2);
        await row.CloseAsync();
        var plan = await Consolidaciones.LeerVersion(c, tx, periodo, version, token);
        return new PlantillaDgcp(plan, anio, referencia, publicada);
    }

    private static async Task<(string Sujeto, ReciboDgcp Recibo)?> Buscar(NpgsqlConnection c, NpgsqlTransaction tx,
        Guid referencia, CancellationToken token)
    {
        await using var cmd = new NpgsqlCommand("""
            SELECT g.formato,g.canal,g.estado,g.generado,g.tenant_id,g.ejercicio_id,g.periodo_id,g.version_id,
                g.revision_publicacion,d.operacion,d.instante,v.corte,e.moneda,v.total::text,g.filas,
                g.codigo_error,g.campo_error,g.sujeto FROM pacc.generacion_dgcp g
            JOIN pacc.version_plan v USING (tenant_id,ejercicio_id,periodo_id,version_id)
            JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
            JOIN pacc.decision_plan d USING (tenant_id,ejercicio_id,periodo_id,version_id)
            WHERE g.referencia=$1 AND d.revision=g.revision_publicacion
            """, c, tx);
        cmd.Parameters.AddWithValue(referencia);
        await using var row = await cmd.ExecuteReaderAsync(token);
        if (!await row.ReadAsync(token))
            return null;
        var recibo = new ReciboDgcp(referencia, row.GetString(0), row.GetString(1), row.GetString(2),
            row.GetFieldValue<DateTimeOffset>(3), row.GetInt64(4), row.GetInt64(5), row.GetInt64(6), row.GetInt64(7),
            row.GetInt64(8), row.GetGuid(9), row.GetFieldValue<DateTimeOffset>(10), row.GetFieldValue<DateTimeOffset>(11),
            row.GetString(12), row.GetString(13), row.GetInt32(14), row.IsDBNull(15) ? null : new(row.GetString(15), row.GetString(16)));
        return (row.GetString(17), recibo);
    }
}
