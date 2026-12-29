using System.Globalization;
using System.Text.Json;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Catalog.Contracts;
using Pacc.Application.Catalog.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Catalogo(BaseInstitucional db) : ICatalogo
{
    public Task<PaginaCatalogo> ConsultarAsync(long tenant, ConsultaCatalogo consulta, DateOnly fecha,
        string vista, int pagina, int tamano, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (cn, tx, token) =>
        {
            // La página y el total se leen en una sola instantánea, incluso si la página está vacía.
            await using var cmd = new NpgsqlCommand("""
                WITH filtrado AS MATERIALIZED (
                    SELECT i.*, v.revision IS NOT NULL AS vigente
                    FROM pacc.insumo i
                    LEFT JOIN pacc.catalogo_en($1::date) v USING (tenant_id,codigo_insumo,revision)
                    WHERE i.tenant_id=$2 AND ($3 OR v.revision IS NOT NULL)
                      AND ($4='' OR i.codigo_insumo=$4) AND ($5='' OR i.estado=$5)
                      AND ($6='' OR strpos(lower(i.codigo_insumo||' '||i.nombre_insumo),lower($6))>0)
                )
                SELECT c.total,i.codigo_insumo,i.nombre_insumo,i.descripcion_tecnica,
                       i.codigo_unspsc,i.codigo_auxiliar,i.codigo_unidad,i.precio_referencia,
                       i.estado,i.vigente_desde,i.revision,i.vigente,
                       (SELECT max(m.revision) FROM pacc.insumo m
                        WHERE m.tenant_id=i.tenant_id AND m.codigo_insumo=i.codigo_insumo),
                       (SELECT moneda FROM pacc.contexto WHERE tenant_id=$2),u.nombre,a.nombre,m.nombre
                FROM (SELECT count(*) AS total FROM filtrado) c
                LEFT JOIN (SELECT * FROM filtrado ORDER BY codigo_insumo,revision DESC LIMIT $7 OFFSET $8) i ON true
                LEFT JOIN pacc.unspsc u ON (u.tenant_id,u.codigo_unspsc)=(i.tenant_id,i.codigo_unspsc)
                LEFT JOIN pacc.auxiliares_presupuestarios a ON (a.tenant_id,a.codigo_auxiliar)=(i.tenant_id,i.codigo_auxiliar)
                LEFT JOIN pacc.unidades_medida m ON (m.tenant_id,m.codigo_unidad)=(i.tenant_id,i.codigo_unidad)
                ORDER BY i.codigo_insumo,i.revision DESC
                """, cn, tx);
            cmd.Parameters.AddWithValue(fecha.ToString("O", CultureInfo.InvariantCulture));
            cmd.Parameters.AddWithValue(tenant);
            cmd.Parameters.AddWithValue(vista == "historial");
            cmd.Parameters.AddWithValue(consulta.Codigo?.Trim().ToUpperInvariant() ?? "");
            cmd.Parameters.AddWithValue(consulta.Estado ?? "");
            cmd.Parameters.AddWithValue(consulta.Texto?.Trim() ?? "");
            cmd.Parameters.AddWithValue(tamano);
            cmd.Parameters.AddWithValue((pagina - 1L) * tamano);
            await using var rows = await cmd.ExecuteReaderAsync(token);
            List<InsumoCatalogo> items = [];
            long total = 0;
            string? moneda = null;
            while (await rows.ReadAsync(token))
            {
                total = rows.GetInt64(0);
                moneda = rows.IsDBNull(13) ? null : rows.GetString(13);
                if (!rows.IsDBNull(1))
                    items.Add(new(rows.GetString(1), rows.GetString(2), rows.IsDBNull(3) ? null : rows.GetString(3),
                        rows.GetString(4), rows.GetString(5), rows.GetString(6),
                        rows.GetDecimal(7).ToString("0.00", CultureInfo.InvariantCulture),
                        rows.GetString(8), rows.GetFieldValue<DateOnly>(9), rows.GetInt64(10),
                        rows.GetInt64(12), rows.GetBoolean(11))
                    {
                        NombreUnspsc = rows.IsDBNull(14) ? null : rows.GetString(14),
                        NombreAuxiliar = rows.IsDBNull(15) ? null : rows.GetString(15),
                        NombreUnidad = rows.IsDBNull(16) ? null : rows.GetString(16)
                    });
            }
            return new PaginaCatalogo(fecha, vista, pagina, tamano, moneda, total, items.ToArray());
        }, ct);

    public Task<ReferenciaAdministrada[]> DirectorioAsync(long tenant, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT 'unspsc',codigo_unspsc,nombre,activo,revision FROM pacc.unspsc WHERE tenant_id=$1
                UNION ALL
                SELECT 'auxiliares',codigo_auxiliar,nombre,activo,revision FROM pacc.auxiliares_presupuestarios WHERE tenant_id=$1
                UNION ALL
                SELECT 'unidades',codigo_unidad,nombre,activo,revision FROM pacc.unidades_medida WHERE tenant_id=$1
                ORDER BY 1,2
                """, cn, tx);
            cmd.Parameters.AddWithValue(tenant);
            await using var rows = await cmd.ExecuteReaderAsync(token);
            List<ReferenciaAdministrada> result = [];
            while (await rows.ReadAsync(token))
                result.Add(new(rows.GetString(0), rows.GetString(1), rows.GetString(2), rows.GetBoolean(3), rows.GetInt64(4)));
            return result.ToArray();
        }, ct);

    public Task<ReferenciaAdministrada> GuardarReferenciaAsync(long tenant, string sujeto, CambioReferencia cambio,
        CancellationToken ct) => db.EjecutarAsync(tenant, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("SELECT pacc.guardar_referencia($1,$2,$3,$4,$5,$6,$7)", cn, tx);
            cmd.Parameters.AddWithValue(tenant);
            cmd.Parameters.AddWithValue(sujeto);
            cmd.Parameters.AddWithValue(cambio.Tipo);
            cmd.Parameters.AddWithValue(cambio.Codigo);
            cmd.Parameters.AddWithValue(cambio.Nombre);
            cmd.Parameters.AddWithValue(cambio.Activo);
            cmd.Parameters.AddWithValue(cambio.RevisionEsperada);
            if (await cmd.ExecuteScalarAsync(token) is not long revision)
                throw new FalloOperacion(409, "REFERENCIA_DESACTUALIZADA");
            return new ReferenciaAdministrada(cambio.Tipo, cambio.Codigo, cambio.Nombre, cambio.Activo, revision);
        }, ct);

    public Task<ReferenciasCatalogo> ReferenciasAsync(long tenant, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT 0 AS clase,codigo_unspsc AS codigo,nombre FROM pacc.unspsc WHERE tenant_id=$1 AND activo
                UNION ALL
                SELECT 1,codigo_auxiliar,nombre FROM pacc.auxiliares_presupuestarios WHERE tenant_id=$1 AND activo
                UNION ALL
                SELECT 2,codigo_unidad,nombre FROM pacc.unidades_medida WHERE tenant_id=$1 AND activo
                ORDER BY clase,codigo
                """, cn, tx);
            cmd.Parameters.AddWithValue(tenant);
            await using var rows = await cmd.ExecuteReaderAsync(token);
            List<ReferenciaCatalogo>[] listas = [[], [], []];
            while (await rows.ReadAsync(token))
                listas[rows.GetInt32(0)].Add(new(rows.GetString(1), rows.GetString(2)));
            return new ReferenciasCatalogo(listas[0].ToArray(), listas[1].ToArray(), listas[2].ToArray());
        }, ct);

    public Task<ResultadoCatalogo?> BuscarAsync(long tenant, Guid? id, string? referencia, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT importacion_id,referencia_operacion,estado,filas::text FROM pacc.importacion_catalogo
                WHERE tenant_id=$1 AND (importacion_id=$2 OR referencia_operacion=$3)
                """, cn, tx);
            cmd.Parameters.AddWithValue(tenant);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Uuid, (object?)id ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)referencia ?? DBNull.Value);
            await using var rows = await cmd.ExecuteReaderAsync(token);
            return await rows.ReadAsync(token)
                ? new ResultadoCatalogo(rows.GetGuid(0), rows.GetString(1), rows.GetString(2),
                    JsonSerializer.Deserialize<RevisionInsumo[]>(rows.GetString(3))!)
                : null;
        }, ct);
}
