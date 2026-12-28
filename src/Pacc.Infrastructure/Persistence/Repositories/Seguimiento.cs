using System.Globalization;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Approval.Contracts;
using Pacc.Application.Approval.Ports;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Seguimiento(BaseInstitucional db) : ISeguimiento
{
    public Task<EnRevision[]> CorreccionesAsync(SesionAutorizada actor, long? periodoId, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT r.requerimiento_id,r.revision,r.estado,r.departamento_id,r.periodo_id,r.anio,
                    r.moneda,coalesce((SELECT sum(l.importe_anual) FROM pacc.linea_requerimiento l
                        WHERE (l.tenant_id,l.ejercicio_id,l.requerimiento_id,l.revision)
                            =(r.tenant_id,r.ejercicio_id,r.requerimiento_id,r.revision)),0),
                    r.numero_lineas,r.instante,
                    pacc.estado_periodo(p.estado,p.desde,p.hasta,statement_timestamp()),
                    d.codigo || ' - ' || d.nombre,p.desde,p.hasta
                FROM pacc.requerimiento_actual r
                JOIN pacc.periodo p USING (tenant_id,ejercicio_id,periodo_id)
                LEFT JOIN pacc.organizacion d ON d.tenant_id=r.tenant_id AND d.nodo_id=r.departamento_id AND d.tipo='departamento'
                WHERE r.tenant_id=$1 AND r.departamento_id=$2 AND ($3 IS NULL OR r.periodo_id=$3)
                  AND r.estado IN ('observado','corregido','rechazado') AND pacc.sujeto_unico(r.tenant_id,$4)
                ORDER BY r.instante DESC,r.requerimiento_id
                """, cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(actor.DepartamentoId!.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)periodoId ?? DBNull.Value);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            await using var row = await cmd.ExecuteReaderAsync(token);
            var items = new List<EnRevision>();
            while (await row.ReadAsync(token))
                items.Add(new(row.GetString(0), row.GetInt64(1), row.GetString(2), row.GetInt64(3), row.GetInt64(4),
                    row.GetInt16(5), row.GetString(6), row.GetDecimal(7).ToString("F2", CultureInfo.InvariantCulture),
                    row.GetInt32(8), row.GetFieldValue<DateTimeOffset>(9), row.GetString(10))
                {
                    Contexto = new(row.IsDBNull(11) ? null : row.GetString(11),
                        row.GetFieldValue<DateOnly>(12), row.GetFieldValue<DateOnly>(13))
                });
            return items.ToArray();
        }, ct);

    public Task<RegistroRevision[]> CronologiaAsync(SesionAutorizada actor, string id, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                WITH autorizada AS MATERIALIZED (
                    SELECT tenant_id,ejercicio_id,requerimiento_id FROM pacc.requerimiento_actual r
                    WHERE r.tenant_id=$1 AND r.requerimiento_id=$2 AND ($3 IS NULL OR r.departamento_id=$3)
                      AND r.estado<>'borrador' AND pacc.puede_consultar_revision(
                          r.tenant_id,r.departamento_id,r.area_id,r.requerimiento_id,$4,$5)
                )
                SELECT h.revision,coalesce(t.accion,CASE WHEN h.revision=1 THEN 'Crear'
                    WHEN l.revision IS NOT NULL THEN 'GuardarLineas' ELSE 'EditarCabecera' END),
                    h.sujeto,t.motivo,lag(h.estado) OVER (ORDER BY h.revision),h.estado,h.instante,t.ubicacion
                FROM autorizada r JOIN pacc.revision_requerimiento h USING (tenant_id,ejercicio_id,requerimiento_id)
                LEFT JOIN pacc.transicion_requerimiento t USING (tenant_id,ejercicio_id,requerimiento_id,revision)
                LEFT JOIN pacc.operacion_lineas l USING (tenant_id,ejercicio_id,requerimiento_id,revision)
                ORDER BY h.revision
                """, cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(id);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)actor.DepartamentoId ?? DBNull.Value);
            cmd.Parameters.AddWithValue(actor.Rol);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            await using var row = await cmd.ExecuteReaderAsync(token);
            var events = new List<RegistroRevision>();
            while (await row.ReadAsync(token))
                events.Add(new(row.GetInt64(0), row.GetString(1), row.GetString(2),
                    row.IsDBNull(3) ? null : row.GetString(3), row.IsDBNull(4) ? null : row.GetString(4),
                    row.GetString(5), row.GetFieldValue<DateTimeOffset>(6), row.IsDBNull(7) ? null : row.GetString(7)));
            return events.Count == 0 ? throw new FalloOperacion(404) : events.ToArray();
        }, ct);

    public Task<DetalleBorrador> DetalleAsync(SesionAutorizada actor, string id, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId,
            (cn, tx, token) => Lineas.Leer(cn, tx, actor, id, null, token, seguimiento: true), ct);
}
