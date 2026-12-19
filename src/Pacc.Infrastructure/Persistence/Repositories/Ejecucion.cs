using System.Globalization;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Procurement.Contracts;
using Pacc.Application.Procurement.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Ejecucion(BaseInstitucional db) : IEjecucion
{
    public Task<EjecucionCompra> ConsultarAsync(SesionAutorizada actor, long solicitudId, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await using var check = new NpgsqlCommand("SELECT pacc.exigir_compras($1,$2,false)", cn, tx);
            check.Parameters.AddWithValue(actor.TenantId);
            check.Parameters.AddWithValue(actor.Sujeto);
            await check.ExecuteNonQueryAsync(token);
            await using var cmd = new NpgsqlCommand("""
                SELECT expediente_id,proceso_id,version_id,grupo_id,ejercicio_id,anio,codigo_unidad,moneda,
                    importe::text,cantidad::text FROM pacc.cabecera_ejecucion WHERE tenant_id=$1 AND solicitud_id=$2
                """, cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(solicitudId);
            EjecucionCompra cabecera;
            await using (var row = await cmd.ExecuteReaderAsync(token))
            {
                if (!await row.ReadAsync(token))
                    throw new FalloOperacion(404);
                cabecera = new(solicitudId, row.GetInt64(0), row.GetInt64(1), row.GetInt64(2), row.GetInt64(3),
                    row.GetInt64(4), row.GetInt16(5), row.GetString(6), row.GetString(7), row.GetString(8), row.GetString(9), []);
            }
            List<PartidaOrden> partidas = [];
            await using var opciones = new NpgsqlCommand("""
                SELECT partida_id,codigo,nombre FROM pacc.partida
                WHERE tenant_id=$1 AND ejercicio_id=$2 AND activo ORDER BY codigo,partida_id
                """, cn, tx);
            opciones.Parameters.AddWithValue(actor.TenantId);
            opciones.Parameters.AddWithValue(cabecera.EjercicioId);
            await using (var rows = await opciones.ExecuteReaderAsync(token))
            {
                while (await rows.ReadAsync(token))
                    partidas.Add(new(rows.GetInt64(0), rows.GetString(1), rows.GetString(2)));
            }
            return cabecera with
            {
                Registros = await Leer(cn, tx, actor.TenantId, solicitudId, null, token),
                Partidas = partidas.ToArray()
            };
        }, ct);

    public Task<RegistroEjecucion> RegistrarAsync(SesionAutorizada actor, long solicitudId, RegistrarEjecucion datos,
        decimal importe, decimal? cantidad, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand(
                "SELECT pacc.documentar_ejecucion($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11::date,$12,$13,$14)", cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            cmd.Parameters.AddWithValue(solicitudId);
            cmd.Parameters.AddWithValue(datos.ExpedienteId);
            cmd.Parameters.AddWithValue(datos.Tipo);
            cmd.Parameters.AddWithValue(datos.Numero);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)datos.OrigenId ?? DBNull.Value);
            cmd.Parameters.AddWithValue(datos.Moneda);
            cmd.Parameters.AddWithValue(importe);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Numeric, (object?)cantidad ?? DBNull.Value);
            // Conservar los extremos del calendario sin convertirlos en infinitos de PostgreSQL.
            cmd.Parameters.AddWithValue(datos.Fecha.ToString("O", CultureInfo.InvariantCulture));
            cmd.Parameters.AddWithValue(datos.ReferenciaOperacion);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)datos.Proveedor ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)datos.PartidaId ?? DBNull.Value);
            long id;
            try
            {
                id = (long)(await cmd.ExecuteScalarAsync(token))!;
            }
            catch (PostgresException ex)
            {
                throw ex.SqlState switch
                {
                    "P0002" => new FalloOperacion(404),
                    "PH001" => new FalloOperacion(409, "CONFLICTO_IDEMPOTENCIA"),
                    "PC607" => new FalloOperacion(409, "PROCESO_NO_ELEGIBLE"),
                    "PE701" => new FalloOperacion(422, "MONEDA_INCOMPATIBLE", "moneda", "Use la moneda de la solicitud."),
                    "PE702" => new FalloOperacion(409, "ORIGEN_INCOMPATIBLE"),
                    "PE703" => new FalloOperacion(422, "FECHA_INCOMPATIBLE", "fecha", "Revise el ejercicio y la fecha de origen."),
                    "PE704" => new FalloOperacion(409, "NUMERO_DUPLICADO"),
                    "PE705" => new FalloOperacion(409, "IMPORTE_EXCEDIDO"),
                    "PE706" => new FalloOperacion(409, "CANTIDAD_EXCEDIDA"),
                    _ => ex
                };
            }
            return (await Leer(cn, tx, actor.TenantId, solicitudId, id, token)).Single();
        }, ct);

    private static async Task<RegistroEjecucion[]> Leer(NpgsqlConnection cn, NpgsqlTransaction tx,
        long tenant, long solicitud, long? id, CancellationToken ct)
    {
        await using var cmd = new NpgsqlCommand("""
            SELECT registro_id,solicitud_id,expediente_id,tipo,numero,origen_id,moneda,importe::text,
                cantidad::text,fecha,usuario_id,operacion,creado,proveedor,partida_id
            FROM pacc.registro_ejecucion LEFT JOIN pacc.detalle_orden USING (tenant_id,registro_id)
            WHERE tenant_id=$1 AND solicitud_id=$2 AND ($3 IS NULL OR registro_id=$3) ORDER BY registro_id
            """, cn, tx);
        cmd.Parameters.AddWithValue(tenant);
        cmd.Parameters.AddWithValue(solicitud);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)id ?? DBNull.Value);
        List<RegistroEjecucion> result = [];
        await using var row = await cmd.ExecuteReaderAsync(ct);
        while (await row.ReadAsync(ct))
            result.Add(new(row.GetInt64(0), row.GetInt64(1), row.GetInt64(2), row.GetString(3), row.GetString(4),
                row.IsDBNull(5) ? null : row.GetInt64(5), row.GetString(6), row.GetString(7),
                row.IsDBNull(8) ? null : row.GetString(8), row.GetFieldValue<DateOnly>(9), row.GetInt64(10),
                row.GetGuid(11), row.GetFieldValue<DateTimeOffset>(12), row.IsDBNull(13) ? null : row.GetString(13),
                row.IsDBNull(14) ? null : row.GetInt64(14)));
        return result.ToArray();
    }
}
