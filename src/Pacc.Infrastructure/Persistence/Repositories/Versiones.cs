using Npgsql;
using Pacc.Application;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Versiones(BaseInstitucional db) : IVersiones
{
    public Task<PeriodoPlan[]> PeriodosAsync(long tenant, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT p.periodo_id,p.ejercicio_id,e.anio,p.desde,p.hasta,e.moneda
                FROM pacc.periodo p JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
                WHERE EXISTS (SELECT FROM pacc.version_plan v
                    WHERE v.tenant_id=p.tenant_id AND v.periodo_id=p.periodo_id)
                ORDER BY e.anio DESC,p.desde DESC,p.periodo_id DESC
                """, c, tx);
            await using var rows = await cmd.ExecuteReaderAsync(token);
            List<PeriodoPlan> periodos = [];
            while (await rows.ReadAsync(token))
                periodos.Add(new(rows.GetInt64(0), rows.GetInt64(1), rows.GetInt16(2),
                    rows.GetFieldValue<DateOnly>(3), rows.GetFieldValue<DateOnly>(4), rows.GetString(5)));
            return periodos.ToArray();
        }, ct);

    public Task<HistorialPlan> HistorialAsync(long tenant, long periodo, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT p.ejercicio_id,p.revision,pacc.estado_periodo(p.estado,p.desde,p.hasta,statement_timestamp()),v.version_id,s.revision,s.estado,s.publicada_vigente,
                    v.creada,v.corte,v.criterios,e.moneda,v.total::text,v.recuperada_de,v.operacion,v.sujeto,v.motivo
                FROM pacc.periodo p JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
                LEFT JOIN pacc.version_plan v USING (tenant_id,ejercicio_id,periodo_id)
                LEFT JOIN pacc.estado_version s USING (tenant_id,ejercicio_id,periodo_id,version_id)
                WHERE p.periodo_id=$1 ORDER BY v.version_id DESC
                """, c, tx);
            cmd.Parameters.AddWithValue(periodo);
            await using var rows = await cmd.ExecuteReaderAsync(token);
            if (!await rows.ReadAsync(token))
                throw new FalloOperacion(404);
            var historial = new HistorialPlan(tenant, rows.GetInt64(0), periodo, rows.GetInt64(1), rows.GetString(2), []);
            List<VersionHistorica> versiones = [];
            do
            {
                if (!rows.IsDBNull(3))
                    versiones.Add(new(rows.GetInt64(3), rows.GetInt64(4), rows.GetString(5), versiones.Count == 0,
                        rows.GetBoolean(6), rows.GetFieldValue<DateTimeOffset>(7), rows.GetFieldValue<DateTimeOffset>(8),
                        rows.GetString(9), rows.GetString(10), rows.GetString(11), rows.IsDBNull(12) ? null : rows.GetInt64(12),
                        rows.GetGuid(13), rows.GetString(14), rows.IsDBNull(15) ? null : rows.GetString(15)));
            }
            while (await rows.ReadAsync(token));
            return historial with { Versiones = versiones.ToArray() };
        }, ct);

    public Task<VersionPlan> RecuperarAsync(long tenant, string sujeto, long periodo, long origen,
        RecuperarVersion datos, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("SELECT pacc.recuperar_plan($1,$2,$3,$4,$5,$6,$7,$8,$9)", c, tx);
            cmd.Parameters.AddWithValue(tenant);
            cmd.Parameters.AddWithValue(sujeto);
            cmd.Parameters.AddWithValue(periodo);
            cmd.Parameters.AddWithValue(origen);
            cmd.Parameters.AddWithValue(datos.VersionActualId);
            cmd.Parameters.AddWithValue(datos.RevisionEsperada);
            cmd.Parameters.AddWithValue(datos.RevisionPeriodo);
            cmd.Parameters.AddWithValue(datos.ReferenciaOperacion);
            cmd.Parameters.AddWithValue(datos.Motivo!);
            try
            {
                var id = (long)(await cmd.ExecuteScalarAsync(token))!;
                return await Consolidaciones.LeerVersion(c, tx, periodo, id, token);
            }
            catch (PostgresException ex)
            {
                throw ex.SqlState switch
                {
                    "P0002" => new FalloOperacion(404),
                    "PH003" => new FalloOperacion(409, "REVISION_OBSOLETA",
                        detalle: "Actualice el historial y compruebe la versión actual."),
                    "PH001" => new FalloOperacion(409, "CONFLICTO_IDEMPOTENCIA", "referenciaOperacion",
                        "La referencia corresponde a otra operación."),
                    "PP003" => new FalloOperacion(409, "PERIODO_NO_DISPONIBLE",
                        detalle: "El periodo está suspendido o aún no se ha abierto."),
                    "PT001" => new FalloOperacion(409, "TRANSICION_NO_DISPONIBLE",
                        detalle: "El estado actual no admite una recuperación."),
                    "PV002" => new FalloOperacion(422, "MOTIVO_REQUERIDO", "motivo",
                        "Indique el motivo de la recuperación."),
                    "23514" or "23503" => new FalloOperacion(409, "PLAN_SIN_CONCILIAR",
                        detalle: "Revise los importes y orígenes de la versión histórica."),
                    _ => ex
                };
            }
        }, ct);

    public Task<VersionPlan> ReciboAsync(long tenant, string sujeto, long periodo, Guid referencia, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT v.version_id FROM pacc.version_plan v
                JOIN pacc.recuperacion_plan r USING (tenant_id,ejercicio_id,periodo_id,version_id)
                WHERE v.periodo_id=$1 AND v.sujeto=$2 AND v.operacion=$3
                """, c, tx);
            cmd.Parameters.AddWithValue(periodo);
            cmd.Parameters.AddWithValue(sujeto);
            cmd.Parameters.AddWithValue(referencia);
            if (await cmd.ExecuteScalarAsync(token) is not long id)
                throw new FalloOperacion(404);
            return await Consolidaciones.LeerVersion(c, tx, periodo, id, token);
        }, ct);
}
