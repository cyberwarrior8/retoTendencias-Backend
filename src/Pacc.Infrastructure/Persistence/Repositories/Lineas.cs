using System.Globalization;
using System.Security.Cryptography;
using System.Text.Json;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Lineas(BaseInstitucional db) : ILineas
{
    internal static readonly JsonSerializerOptions Nombres = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };

    public Task<DetalleBorrador> ConsultarAsync(SesionAutorizada actor, string id, Guid? referencia, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, (cn, tx, token) => Leer(cn, tx, actor, id, referencia, token), ct);

    internal static async Task<DetalleBorrador> Leer(NpgsqlConnection cn, NpgsqlTransaction tx, SesionAutorizada actor,
        string id, Guid? referencia, CancellationToken ct, bool seguimiento = false)
    {
        // El orden del último reemplazo también se conserva tras un cambio de cabecera.
        await using var cmd = new NpgsqlCommand("""
            WITH elegida AS MATERIALIZED (
                SELECT r.tenant_id,r.ejercicio_id,r.requerimiento_id,r.departamento_id,v.area_id,v.revision,v.estado,e.moneda
                FROM pacc.requerimiento r
                JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
                JOIN pacc.revision_requerimiento v USING (tenant_id,ejercicio_id,requerimiento_id)
                WHERE r.tenant_id=$1 AND r.requerimiento_id=$2 AND ($3 IS NULL OR r.departamento_id=$3)
                    AND ($4 IS NULL OR EXISTS (
                        SELECT FROM pacc.operacion_lineas o WHERE o.tenant_id=$1 AND o.requerimiento_id=$2
                            AND o.sujeto=$5 AND o.referencia=$4 AND o.revision=v.revision))
                ORDER BY v.revision DESC LIMIT 1
            ), orden AS (
                SELECT linea_id,posicion FROM elegida e
                JOIN LATERAL (
                    SELECT orden FROM pacc.operacion_lineas
                    WHERE tenant_id=$1 AND requerimiento_id=$2 AND revision<=e.revision
                    ORDER BY revision DESC LIMIT 1
                ) o ON true CROSS JOIN LATERAL unnest(o.orden) WITH ORDINALITY AS x(linea_id,posicion)
            )
            SELECT v.revision,v.estado,v.moneda,d.linea_id,d.rubro,d.codigo_insumo,d.revision_insumo,d.nombre_insumo,
                d.descripcion_tecnica,d.codigo_unspsc,d.codigo_auxiliar,d.codigo_unidad,d.precio_unitario,
                d.cantidad_t1,d.cantidad_t2,d.cantidad_t3,d.cantidad_t4,d.importe_t1,d.importe_t2,d.importe_t3,
                d.importe_t4,d.importe_anual,u.nombre,a.nombre,m.nombre
            FROM elegida v LEFT JOIN pacc.detalle_requerimiento d USING (tenant_id,ejercicio_id,requerimiento_id,revision)
            LEFT JOIN orden USING (linea_id)
            LEFT JOIN pacc.unspsc u ON (u.tenant_id,u.codigo_unspsc)=(d.tenant_id,d.codigo_unspsc)
            LEFT JOIN pacc.auxiliares_presupuestarios a ON (a.tenant_id,a.codigo_auxiliar)=(d.tenant_id,d.codigo_auxiliar)
            LEFT JOIN pacc.unidades_medida m ON (m.tenant_id,m.codigo_unidad)=(d.tenant_id,d.codigo_unidad)
            WHERE CASE WHEN $6 THEN v.estado<>'borrador' AND pacc.puede_consultar_revision(
                    v.tenant_id,v.departamento_id,v.area_id,v.requerimiento_id,$7,$5)
                ELSE v.estado='borrador' OR ($7='planificador' AND $3 IS NOT NULL
                    AND v.estado IN ('observado','corregido') AND pacc.sujeto_unico(v.tenant_id,$5)) END
            ORDER BY orden.posicion,d.linea_id
            """, cn, tx);
        cmd.Parameters.AddWithValue(actor.TenantId);
        cmd.Parameters.AddWithValue(id);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)actor.DepartamentoId ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Uuid, (object?)referencia ?? DBNull.Value);
        cmd.Parameters.AddWithValue(actor.Sujeto);
        cmd.Parameters.AddWithValue(seguimiento);
        cmd.Parameters.AddWithValue(actor.Rol);
        await using var rows = await cmd.ExecuteReaderAsync(ct);
        if (!await rows.ReadAsync(ct))
            throw new FalloOperacion(404);
        var revision = rows.GetInt64(0);
        var estado = rows.GetString(1);
        var moneda = rows.GetString(2);
        var lineas = new List<LineaBorrador>();
        decimal total = 0;
        string Numero(int columna, string formato = "F2") =>
            rows.GetDecimal(columna).ToString(formato, CultureInfo.InvariantCulture);
        string? Texto(int columna) => rows.IsDBNull(columna) ? null : rows.GetString(columna);
        do
        {
            if (rows.IsDBNull(3))
                break;
            lineas.Add(new(rows.GetGuid(3), Texto(4), rows.GetString(5), rows.GetInt64(6), rows.GetString(7),
                Texto(8), rows.GetString(9), rows.GetString(10), rows.GetString(11), Numero(12),
                Numero(13, "F4"), Numero(14, "F4"), Numero(15, "F4"), Numero(16, "F4"),
                Numero(17), Numero(18), Numero(19), Numero(20), Numero(21))
            {
                NombreUnspsc = Texto(22),
                NombreAuxiliar = Texto(23),
                NombreUnidad = Texto(24)
            });
            total += rows.GetDecimal(21);
        } while (await rows.ReadAsync(ct));
        return new(id, revision, estado, moneda, total.ToString("F2", CultureInfo.InvariantCulture), lineas.ToArray());
    }

    public Task<DetalleBorrador> GuardarAsync(SesionAutorizada actor, string id, long revision, Guid referencia,
        LineaValidada[] lineas, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            var entrada = JsonSerializer.SerializeToUtf8Bytes(lineas, Nombres);
            await using var cmd = new NpgsqlCommand(
                "SELECT pacc.guardar_lineas($1,$2,$3,$4,$5,$6,$7,$8)", cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            cmd.Parameters.AddWithValue(actor.DepartamentoId!.Value);
            cmd.Parameters.AddWithValue(id);
            cmd.Parameters.AddWithValue(revision);
            cmd.Parameters.AddWithValue(referencia);
            cmd.Parameters.AddWithValue(Convert.ToHexString(SHA256.HashData(entrada)));
            cmd.Parameters.AddWithValue(NpgsqlDbType.Jsonb, entrada);
            try
            {
                await cmd.ExecuteNonQueryAsync(token);
                return await Leer(cn, tx, actor, id, referencia, token);
            }
            catch (PostgresException ex)
            {
                throw Fallo(ex);
            }
        }, ct);

    internal static Exception Fallo(PostgresException ex) => ex.SqlState switch
    {
        "PL001" => new FalloOperacion(422, "LINEA_NO_DISPONIBLE", ex.ColumnName,
            "Conserve solo los identificadores que pertenecen al borrador."),
        "PL002" => new FalloOperacion(422, "INSUMO_INACTIVO", ex.ColumnName,
            "El insumo no está disponible en el catálogo vigente. Seleccione otro."),
        "PL003" => new FalloOperacion(409, "INSUMO_ACTUALIZADO", ex.ColumnName,
            "El insumo cambió. Actualice la selección y confirme sus atributos."),
        "PL004" => new FalloOperacion(422, "DERIVADO_DISCREPANTE", ex.ColumnName,
            "Use los códigos vigentes del catálogo."),
        "22003" => new FalloOperacion(422, "MONTO_FUERA_DE_RANGO", "lineas",
            "Revise el cálculo de los importes."),
        _ => Cabeceras.Fallo(ex)
    };
}
