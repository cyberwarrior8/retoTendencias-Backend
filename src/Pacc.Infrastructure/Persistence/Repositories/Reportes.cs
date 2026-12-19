using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Reporting.Contracts;
using Pacc.Application.Reporting.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Reportes(BaseInstitucional db) : IReportes
{
    public Task<OpcionesReporte> OpcionesAsync(SesionAutorizada sesion, CancellationToken ct) =>
        db.EjecutarAsync(sesion.TenantId, (cn, tx, token) => Opciones(cn, tx, sesion, token), ct);

    private static async Task<OpcionesReporte> Opciones(NpgsqlConnection cn, NpgsqlTransaction tx,
        SesionAutorizada sesion, CancellationToken ct, long? periodoId = null)
    {
        await using var permiso = new NpgsqlCommand("SELECT pacc.exigir_reportes($1,$2,$3,$4,$5)", cn, tx);
        permiso.Parameters.AddWithValue(sesion.TenantId);
        permiso.Parameters.AddWithValue(sesion.Sujeto);
        permiso.Parameters.AddWithValue(sesion.Rol);
        permiso.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)sesion.DepartamentoId ?? DBNull.Value);
        permiso.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)periodoId ?? DBNull.Value);
        await permiso.ExecuteNonQueryAsync(ct);
        await using var batch = new NpgsqlBatch(cn, tx);
        var periodosSql = new NpgsqlBatchCommand("""
            SELECT periodo_id,ejercicio_id,e.anio,e.moneda,p.desde,p.hasta
            FROM pacc.periodo p JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
            WHERE tenant_id=$1 ORDER BY p.desde DESC,periodo_id DESC
            """);
        periodosSql.Parameters.AddWithValue(sesion.TenantId);
        batch.BatchCommands.Add(periodosSql);
        var cmd = new NpgsqlBatchCommand("""
            SELECT nodo_id,nombre FROM pacc.organizacion WHERE tenant_id=$1 AND tipo='departamento'
                AND ($2 IS NULL OR nodo_id=$2) ORDER BY nombre,nodo_id
            """);
        cmd.Parameters.AddWithValue(sesion.TenantId);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)sesion.DepartamentoId ?? DBNull.Value);
        batch.BatchCommands.Add(cmd);
        await using var row = await batch.ExecuteReaderAsync(ct);
        List<PeriodoReporte> periodos = [];
        List<DepartamentoReporte> departamentos = [];
        while (await row.ReadAsync(ct))
            periodos.Add(new(row.GetInt64(0), row.GetInt64(1), row.GetInt16(2), row.GetString(3),
                row.GetFieldValue<DateOnly>(4), row.GetFieldValue<DateOnly>(5)));
        await row.NextResultAsync(ct);
        while (await row.ReadAsync(ct))
            departamentos.Add(new(row.GetInt64(0), row.GetString(1)));
        return new(periodos.ToArray(), departamentos.ToArray());
    }

    public Task<FuentePanel> ConsultarAsync(SesionAutorizada sesion, FiltroPanel filtro, CancellationToken ct) =>
        db.EjecutarAsync(sesion.TenantId, async (cn, tx, token) =>
        {
            var opciones = await Opciones(cn, tx, sesion, token, filtro.PeriodoId);
            var periodo = opciones.Periodos.SingleOrDefault(p => p.PeriodoId == filtro.PeriodoId) ?? throw new FalloOperacion(404);
            var departamentos = opciones.Departamentos
                .Where(d => filtro.DepartamentoId is null || d.DepartamentoId == filtro.DepartamentoId).ToArray();
            if (filtro.DepartamentoId is not null && departamentos.Length == 0)
                throw new FalloOperacion(404);
            if (filtro.Moneda is not null && filtro.Moneda != periodo.Moneda)
                throw new FalloOperacion(422, "MONEDA_INCOMPATIBLE", "moneda", "Use la moneda del ejercicio.");
            // La foto del plan y los hechos de todas las publicaciones del período
            // comparten una instantánea. Cambiar de corte no borra pagos anteriores.
            await using var cmd = new NpgsqlCommand("""
                WITH limite AS (
                    SELECT coalesce($3,statement_timestamp()) AS corte,statement_timestamp() AS ahora
                ), vigente AS (
                    SELECT l.*,(SELECT d.version_id FROM pacc.decision_plan d
                        WHERE d.tenant_id=$1 AND d.periodo_id=$2 AND d.revision=3 AND d.instante<=l.corte
                        ORDER BY d.version_id DESC LIMIT 1) AS version_id
                    FROM limite l
                ), hechos AS (
                    SELECT g.departamento_id,g.version_id,g.grupo_id,g.trimestre::integer AS trimestre,
                        'plan'::text AS tipo,g.importe,NULL::numeric AS cantidad,
                        NULL::bigint AS registro_id,NULL::bigint AS origen_id,NULL::date AS fecha
                    FROM pacc.grupo_plan g JOIN vigente v ON v.version_id=g.version_id
                    WHERE g.tenant_id=$1 AND g.periodo_id=$2 AND ($4 IS NULL OR g.departamento_id=$4)
                    UNION ALL
                    SELECT g.departamento_id,p.version_id,p.grupo_id,extract(quarter FROM r.fecha)::integer,
                        r.tipo,r.importe,r.cantidad,r.registro_id,r.origen_id,r.fecha
                    FROM pacc.registro_ejecucion r
                    JOIN pacc.solicitud_compra s USING (tenant_id,solicitud_id,expediente_id)
                    JOIN pacc.proceso_compra p USING (tenant_id,proceso_id)
                    JOIN pacc.grupo_plan g USING (tenant_id,version_id,grupo_id)
                    CROSS JOIN limite l
                    WHERE r.tenant_id=$1 AND p.periodo_id=$2 AND r.creado<=l.corte
                        AND ($4 IS NULL OR g.departamento_id=$4)
                )
                SELECT v.corte,v.ahora,v.version_id,h.* FROM vigente v LEFT JOIN hechos h ON true
                """, cn, tx);
            cmd.Parameters.AddWithValue(sesion.TenantId);
            cmd.Parameters.AddWithValue(filtro.PeriodoId);
            cmd.Parameters.AddWithValue(NpgsqlDbType.TimestampTz, (object?)filtro.Corte ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)filtro.DepartamentoId ?? DBNull.Value);
            await using var row = await cmd.ExecuteReaderAsync(token);
            await row.ReadAsync(token);
            var corte = row.GetFieldValue<DateTimeOffset>(0);
            if (corte > row.GetFieldValue<DateTimeOffset>(1))
                throw new FalloOperacion(422, "FILTRO_INVALIDO", "corte", "El corte no puede ser futuro.");
            long? version = row.IsDBNull(2) ? null : row.GetInt64(2);
            List<HechoReporte> hechos = [];
            do
            {
                if (!row.IsDBNull(3))
                    hechos.Add(new(row.GetInt64(3), row.GetInt64(4), row.GetInt64(5), row.GetInt32(6), row.GetString(7),
                        row.GetDecimal(8), row.IsDBNull(9) ? null : row.GetDecimal(9), row.IsDBNull(10) ? null : row.GetInt64(10),
                        row.IsDBNull(11) ? null : row.GetInt64(11), row.IsDBNull(12) ? null : row.GetFieldValue<DateOnly>(12)));
            }
            while (await row.ReadAsync(token));
            return new FuentePanel(periodo, departamentos, version, corte, hechos.ToArray());
        }, ct);
}
