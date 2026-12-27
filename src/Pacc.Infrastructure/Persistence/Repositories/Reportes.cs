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
        db.EjecutarAsync(sesion.TenantId, (cn, tx, token) => Fuente(cn, tx, sesion, filtro, token), ct);

    private static async Task<FuentePanel> Fuente(NpgsqlConnection cn, NpgsqlTransaction tx,
        SesionAutorizada sesion, FiltroPanel filtro, CancellationToken token)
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
                    NULL::bigint AS registro_id,NULL::bigint AS origen_id,NULL::date AS fecha,
                    NOT EXISTS (
                        SELECT FROM pacc.origen_plan o
                        JOIN pacc.origen_compra c USING (tenant_id,requerimiento_id,linea_id,trimestre)
                        JOIN pacc.proceso_compra p ON (p.tenant_id,p.proceso_id)=(c.tenant_id,c.proceso_id)
                        WHERE (o.tenant_id,o.version_id,o.grupo_id)=(g.tenant_id,g.version_id,g.grupo_id)
                            AND p.creado<=v.corte
                    ) AS pendiente_inicio
                FROM pacc.grupo_plan g JOIN vigente v ON v.version_id=g.version_id
                WHERE g.tenant_id=$1 AND g.periodo_id=$2 AND ($4 IS NULL OR g.departamento_id=$4)
                UNION ALL
                SELECT g.departamento_id,p.version_id,p.grupo_id,extract(quarter FROM r.fecha)::integer,
                    r.tipo,r.importe,r.cantidad,r.registro_id,r.origen_id,r.fecha,false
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
                    row.IsDBNull(11) ? null : row.GetInt64(11), row.IsDBNull(12) ? null : row.GetFieldValue<DateOnly>(12),
                    row.GetBoolean(13)));
        }
        while (await row.ReadAsync(token));
        return new FuentePanel(periodo, departamentos, version, corte, hechos.ToArray());
    }

    public Task<FuenteOperacional> OperacionalAsync(SesionAutorizada sesion, FiltroPanel filtro, CancellationToken ct) =>
        db.EjecutarAsync(sesion.TenantId, async (cn, tx, token) =>
        {
            var panel = await Fuente(cn, tx, sesion, filtro, token);
            await using var cmd = new NpgsqlCommand("""
                SELECT DISTINCT r.registro_id,r.solicitud_id,r.expediente_id,r.numero,d.proveedor,
                    b.partida_id,b.codigo,b.nombre,g.codigo_auxiliar,g.rubro,j.proyecto_id,j.codigo,j.nombre
                FROM pacc.registro_ejecucion r
                JOIN pacc.solicitud_compra s USING (tenant_id,solicitud_id,expediente_id)
                JOIN pacc.proceso_compra p USING (tenant_id,proceso_id)
                JOIN pacc.grupo_plan g USING (tenant_id,ejercicio_id,periodo_id,version_id,grupo_id)
                JOIN pacc.origen_plan o USING (tenant_id,ejercicio_id,periodo_id,version_id,grupo_id)
                JOIN pacc.revision_requerimiento h ON
                    (h.tenant_id,h.ejercicio_id,h.requerimiento_id,h.revision)
                    =(o.tenant_id,o.ejercicio_id,o.requerimiento_id,o.revision)
                LEFT JOIN pacc.proyecto j ON (j.tenant_id,j.ejercicio_id,j.proyecto_id)
                    =(h.tenant_id,h.ejercicio_id,h.proyecto_id)
                LEFT JOIN pacc.detalle_orden d ON (d.tenant_id,d.registro_id)=(r.tenant_id,r.registro_id)
                LEFT JOIN pacc.partida b ON (b.tenant_id,b.ejercicio_id,b.partida_id)=(d.tenant_id,d.ejercicio_id,d.partida_id)
                WHERE r.tenant_id=$1 AND p.periodo_id=$2 AND r.creado<=$3
                    AND ($4 IS NULL OR g.departamento_id=$4)
                ORDER BY r.registro_id,j.proyecto_id
                """, cn, tx);
            cmd.Parameters.AddWithValue(sesion.TenantId);
            cmd.Parameters.AddWithValue(filtro.PeriodoId);
            cmd.Parameters.AddWithValue(panel.Corte);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)filtro.DepartamentoId ?? DBNull.Value);
            Dictionary<long, DetalleReporte> detalles = [];
            List<ProyectoReporte> proyectos = [];
            long? previo = null;
            await using var row = await cmd.ExecuteReaderAsync(token);
            while (await row.ReadAsync(token))
            {
                var id = row.GetInt64(0);
                if (previo != id)
                {
                    if (previo.HasValue)
                        detalles[previo.Value] = detalles[previo.Value] with { Proyectos = proyectos.ToArray() };
                    proyectos.Clear();
                    detalles[id] = new(row.GetInt64(1), row.GetInt64(2), row.GetString(3),
                        row.IsDBNull(4) ? null : row.GetString(4),
                        row.IsDBNull(5) ? null : new(row.GetInt64(5), row.GetString(6), row.GetString(7)),
                        row.GetString(8), row.GetString(9), []);
                    previo = id;
                }
                if (!row.IsDBNull(10))
                    proyectos.Add(new(row.GetInt64(10), row.GetString(11), row.GetString(12)));
            }
            if (previo.HasValue)
                detalles[previo.Value] = detalles[previo.Value] with { Proyectos = proyectos.ToArray() };
            return new FuenteOperacional(panel, detalles);
        }, ct);
}
