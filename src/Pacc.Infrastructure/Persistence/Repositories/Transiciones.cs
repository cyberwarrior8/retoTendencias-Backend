using System.Globalization;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Approval.Contracts;
using Pacc.Application.Approval.Ports;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Transiciones(BaseInstitucional db) : ITransiciones
{
    public Task<Transicion> EjecutarAsync(SesionAutorizada actor, string id, AccionRequerimiento accion, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            var sql = accion.Accion switch
            {
                "EnviarRevision" => "SELECT pacc.enviar_revision($1,$2,$3,$4,$5,$6,$7)",
                "AprobarArea" => "SELECT pacc.aprobar_area($1,$2,$3,$4,$5,$6,$7)",
                "AprobarPresupuesto" => "SELECT pacc.aprobar_presupuesto($1,$2,$3,$4,$5,$6,$7)",
                "Observar" or "Corregir" or "Rechazar" => "SELECT pacc.resolver_revision($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)",
                _ => throw new FalloOperacion(422, "ACCION_INVALIDA")
            };
            await using var cmd = new NpgsqlCommand(sql, cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)actor.DepartamentoId ?? DBNull.Value);
            cmd.Parameters.AddWithValue(id);
            cmd.Parameters.AddWithValue(accion.RevisionEsperada);
            cmd.Parameters.AddWithValue(accion.ReferenciaOperacion);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)accion.Motivo ?? DBNull.Value);
            if (accion.Accion is "Observar" or "Corregir" or "Rechazar")
            {
                cmd.Parameters.AddWithValue(accion.Accion);
                cmd.Parameters.AddWithValue(actor.Rol);
                cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)accion.Ubicacion?.Seccion ?? DBNull.Value);
                cmd.Parameters.AddWithValue(NpgsqlDbType.Integer, (object?)accion.Ubicacion?.Linea ?? DBNull.Value);
                cmd.Parameters.AddWithValue(NpgsqlDbType.Integer, (object?)accion.Ubicacion?.Trimestre ?? DBNull.Value);
            }
            try
            {
                await cmd.ExecuteNonQueryAsync(token);
            }
            catch (PostgresException ex)
            {
                throw ex.SqlState switch
                {
                    "PP003" => new FalloOperacion(409, "PERIODO_NO_DISPONIBLE", "periodoId",
                        "La acción requiere un periodo abierto y dentro de sus fechas."),
                    "PT007" => new FalloOperacion(422, "UBICACION_INVALIDA", "ubicacion",
                        "Seleccione una ubicación de la revisión consultada."),
                    "PT006" or "P9004" => new FalloOperacion(409, "RESERVA_EXISTENTE", "accion",
                        "Presupuesto debe conciliar la reserva antes de continuar."),
                    "PT005" => new FalloOperacion(422, "MOTIVO_REQUERIDO", "motivo",
                        "Explique la respuesta cuando no haya cambiado los datos."),
                    "PT001" => new FalloOperacion(409, "TRANSICION_NO_DISPONIBLE", "accion",
                        "El estado vigente no permite esta acción."),
                    "PT002" => new FalloOperacion(422, "CABECERA_INCOMPLETA", ex.ColumnName,
                        "Complete la cabecera antes de enviar."),
                    "PT003" => new FalloOperacion(422, "DETALLE_INCOMPLETO", "lineas",
                        "Revise rubros, cantidades y precios. El total debe ser positivo."),
                    "PT004" => new FalloOperacion(409, "INSUMO_ACTUALIZADO", "lineas",
                        "Revise los insumos que ya no están vigentes."),
                    "P9001" => new FalloOperacion(409, "PRESUPUESTO_INSUFICIENTE", "montoAnual",
                        $"El saldo del techo {ex.ColumnName} es insuficiente."),
                    "P9002" => new FalloOperacion(409, "TECHO_NO_CONFIGURADO", "montoAnual",
                        $"Falta configurar el techo {ex.ColumnName}."),
                    "P9003" => new FalloOperacion(409, "CONFLICTO_IDEMPOTENCIA", "referenciaOperacion",
                        "Esta referencia ya identifica otra operación presupuestaria."),
                    "22003" => new FalloOperacion(422, "MONTO_FUERA_DE_RANGO", "montoAnual",
                        "Revise la precisión y el rango del total."),
                    _ => Cabeceras.Fallo(ex)
                };
            }
            return await Leer(cn, tx, actor, id, accion.ReferenciaOperacion, token);
        }, ct);

    public Task<Transicion> ConfirmacionAsync(SesionAutorizada actor, string id, Guid referencia, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, (cn, tx, token) => Leer(cn, tx, actor, id, referencia, token), ct);

    private static async Task<Transicion> Leer(NpgsqlConnection cn, NpgsqlTransaction tx, SesionAutorizada actor,
        string id, Guid referencia, CancellationToken ct)
    {
        await using var cmd = new NpgsqlCommand("""
            SELECT t.requerimiento_id,t.revision,v.estado,t.referencia,t.accion,t.monto,e.moneda,v.instante
            FROM pacc.transicion_requerimiento t
            JOIN pacc.revision_requerimiento v USING (tenant_id,ejercicio_id,requerimiento_id,revision)
            JOIN pacc.revision_requerimiento previa
              ON (previa.tenant_id,previa.ejercicio_id,previa.requerimiento_id,previa.revision)
               = (v.tenant_id,v.ejercicio_id,v.requerimiento_id,v.revision-1)
            JOIN pacc.requerimiento r ON (r.tenant_id,r.ejercicio_id,r.requerimiento_id)
                = (v.tenant_id,v.ejercicio_id,v.requerimiento_id)
            JOIN pacc.ejercicio e ON (e.tenant_id,e.ejercicio_id)=(v.tenant_id,v.ejercicio_id)
            WHERE t.tenant_id=$1 AND t.sujeto=$2 AND t.referencia=$3 AND t.requerimiento_id=$4
              AND pacc.sujeto_unico(t.tenant_id,t.sujeto)
              AND ($5 IS NULL OR r.departamento_id=$5)
              AND CASE
                  WHEN t.accion IN ('Observar','Rechazar','AprobarArea') AND previa.estado='en_revision'
                      THEN $6='director' AND $7 AND pacc.dirige_area(r.tenant_id,r.departamento_id,v.area_id,$2)
                  WHEN t.accion IN ('Observar','Rechazar','AprobarPresupuesto') AND previa.estado='aprobado_area'
                      THEN $6='presupuesto' AND $7 AND $5 IS NULL
                  WHEN t.accion IN ('EnviarRevision','Corregir')
                      THEN $6='planificador' AND $5 IS NOT NULL
                  ELSE false END
            """, cn, tx);
        cmd.Parameters.AddWithValue(actor.TenantId);
        cmd.Parameters.AddWithValue(actor.Sujeto);
        cmd.Parameters.AddWithValue(referencia);
        cmd.Parameters.AddWithValue(id);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)actor.DepartamentoId ?? DBNull.Value);
        cmd.Parameters.AddWithValue(actor.Rol);
        cmd.Parameters.AddWithValue(actor.Permisos.Contains("aprobaciones.consultar"));
        await using var row = await cmd.ExecuteReaderAsync(ct);
        if (!await row.ReadAsync(ct))
            throw new FalloOperacion(404);
        return new(row.GetString(0), row.GetInt64(1), row.GetString(2), row.GetGuid(3), row.GetString(4),
            row.GetDecimal(5).ToString("F2", CultureInfo.InvariantCulture), row.GetString(6), row.GetFieldValue<DateTimeOffset>(7));
    }

    public Task<EnRevision[]> BandejaAsync(SesionAutorizada actor, string estado, long? periodoId, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT r.requerimiento_id,r.revision,r.estado,r.departamento_id,r.periodo_id,r.anio,
                    r.moneda,t.monto,r.numero_lineas,r.instante,
                    pacc.estado_periodo(p.estado,p.desde,p.hasta,statement_timestamp()),
                    d.codigo || ' - ' || d.nombre,p.desde,p.hasta
                FROM pacc.requerimiento_actual r
                JOIN pacc.transicion_requerimiento t USING (tenant_id,ejercicio_id,requerimiento_id,revision)
                JOIN pacc.periodo p ON (p.tenant_id,p.ejercicio_id,p.periodo_id)=(r.tenant_id,r.ejercicio_id,r.periodo_id)
                LEFT JOIN pacc.organizacion d ON d.tenant_id=r.tenant_id AND d.nodo_id=r.departamento_id AND d.tipo='departamento'
                WHERE r.tenant_id=$1 AND r.estado=$4
                  AND pacc.sujeto_unico(r.tenant_id,$6)
                  AND ($2 IS NULL OR r.departamento_id=$2) AND ($3 IS NULL OR r.periodo_id=$3)
                  AND (NOT $5 OR pacc.dirige_area(r.tenant_id,r.departamento_id,r.area_id,$6))
                ORDER BY r.instante DESC,r.requerimiento_id
                """, cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)actor.DepartamentoId ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)periodoId ?? DBNull.Value);
            cmd.Parameters.AddWithValue(estado);
            cmd.Parameters.AddWithValue(actor.Rol == "director");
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
}
