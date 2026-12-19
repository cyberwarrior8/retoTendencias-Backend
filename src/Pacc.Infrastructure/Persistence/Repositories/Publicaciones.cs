using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Publicaciones(BaseInstitucional db, CanalPublicacion canal) : IPublicaciones
{
    public Task<DecisionVersion> DecidirAsync(long tenant, string sujeto, long periodo, long version,
        AccionVersion datos, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("SELECT pacc.decidir_plan($1,$2,$3,$4,$5,$6,$7,$8,$9)", c, tx);
            cmd.Parameters.AddWithValue(tenant);
            cmd.Parameters.AddWithValue(sujeto);
            cmd.Parameters.AddWithValue(periodo);
            cmd.Parameters.AddWithValue(version);
            cmd.Parameters.AddWithValue(datos.Accion);
            cmd.Parameters.AddWithValue(datos.RevisionEsperada);
            cmd.Parameters.AddWithValue(datos.ReferenciaOperacion);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)datos.Motivo ?? DBNull.Value);
            cmd.Parameters.AddWithValue(canal.InternoHabilitado);
            try
            {
                await cmd.ExecuteNonQueryAsync(token);
            }
            catch (PostgresException ex)
            {
                throw ex.SqlState switch
                {
                    "P0002" => new FalloOperacion(404),
                    "PH003" => new FalloOperacion(409, "REVISION_OBSOLETA",
                        detalle: "Consulte la última versión del periodo y su revisión."),
                    "PH001" => new FalloOperacion(409, "CONFLICTO_IDEMPOTENCIA", "referenciaOperacion",
                        "La referencia corresponde a otra operación."),
                    "PP003" => new FalloOperacion(409, "PERIODO_NO_DISPONIBLE",
                        detalle: "El periodo está suspendido o aún no se ha abierto."),
                    "PT001" => new FalloOperacion(409, "TRANSICION_NO_DISPONIBLE",
                        detalle: "Revise el estado de la candidata antes de aprobar o publicar."),
                    "PV003" => new FalloOperacion(409, "PUBLICACION_DESHABILITADA",
                        detalle: "El canal de publicación interna no está habilitado."),
                    "23514" => new FalloOperacion(409, "PLAN_SIN_CONCILIAR",
                        detalle: "Revise los importes y orígenes del corte."),
                    _ => ex
                };
            }
            return (await Leer(c, tx, periodo, version, sujeto, datos.ReferenciaOperacion, token)).Single();
        }, ct);

    public Task<DecisionVersion[]> HistorialAsync(long tenant, long periodo, long version, CancellationToken ct) =>
        db.EjecutarAsync(tenant, (c, tx, token) => Leer(c, tx, periodo, version, null, null, token), ct);

    public Task<DecisionVersion> ReciboAsync(long tenant, string sujeto, long periodo, long version,
        Guid referencia, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
            (await Leer(c, tx, periodo, version, sujeto, referencia, token)).Single(), ct);

    private static async Task<DecisionVersion[]> Leer(NpgsqlConnection c, NpgsqlTransaction tx, long periodo,
        long version, string? sujeto, Guid? referencia, CancellationToken ct)
    {
        await using var cmd = new NpgsqlCommand("""
            SELECT v.tenant_id,v.ejercicio_id,d.revision,d.accion,d.operacion,d.sujeto,d.motivo,
                d.instante,v.corte,v.total::text,e.moneda
            FROM pacc.version_plan v JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
            LEFT JOIN pacc.decision_plan d USING (tenant_id,ejercicio_id,periodo_id,version_id)
            WHERE v.periodo_id=$1 AND v.version_id=$2
              AND ($3 IS NULL OR (d.operacion=$3 AND d.sujeto=$4 AND pacc.sujeto_unico(v.tenant_id,$4)))
            ORDER BY d.revision
            """, c, tx);
        cmd.Parameters.AddWithValue(periodo);
        cmd.Parameters.AddWithValue(version);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Uuid, (object?)referencia ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)sujeto ?? DBNull.Value);
        await using var rows = await cmd.ExecuteReaderAsync(ct);
        if (!await rows.ReadAsync(ct))
            throw new FalloOperacion(404);
        if (rows.IsDBNull(2))
            return [];
        List<DecisionVersion> decisiones = [];
        do
        {
            var aprobar = rows.GetInt64(2) == 2;
            decisiones.Add(new(rows.GetInt64(0), rows.GetInt64(1), periodo, version, rows.GetInt64(2),
                rows.GetString(3), aprobar ? "consolidado" : "aprobado_autoridad",
                aprobar ? "aprobado_autoridad" : "publicado", rows.GetGuid(4), rows.GetString(5),
                rows.IsDBNull(6) ? null : rows.GetString(6), rows.GetFieldValue<DateTimeOffset>(7),
                rows.GetFieldValue<DateTimeOffset>(8), rows.GetString(9), rows.GetString(10)));
        }
        while (await rows.ReadAsync(ct));
        return decisiones.ToArray();
    }

    public Task<PublicacionPlan> VigenteAsync(long tenant, long periodo, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT ejercicio_id,version_id,revision,operacion,instante,corte,total::text,moneda
                FROM pacc.version_publicada WHERE periodo_id=$1
                """, c, tx);
            cmd.Parameters.AddWithValue(periodo);
            await using var row = await cmd.ExecuteReaderAsync(token);
            if (!await row.ReadAsync(token))
                throw new FalloOperacion(404);
            return new PublicacionPlan(tenant, row.GetInt64(0), periodo, row.GetInt64(1), row.GetInt64(2),
                row.GetGuid(3), row.GetFieldValue<DateTimeOffset>(4), row.GetFieldValue<DateTimeOffset>(5),
                row.GetString(6), row.GetString(7));
        }, ct);
}
