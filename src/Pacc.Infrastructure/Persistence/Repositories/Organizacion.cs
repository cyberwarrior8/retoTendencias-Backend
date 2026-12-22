using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Organizacion(BaseInstitucional db) : IOrganizacion
{
    public Task<NodoOrganizacion[]> LeerAsync(long tenant, long? id, bool incluirInactivos, CancellationToken ct) =>
        db.EjecutarAsync(tenant, (conn, tx, token) => Obtener(conn, tx, id, incluirInactivos, token), ct);

    private static async Task<NodoOrganizacion[]> Obtener(NpgsqlConnection conn, NpgsqlTransaction tx, long? id,
        bool incluirInactivos, CancellationToken ct)
    {
        await using var cmd = new NpgsqlCommand("""
            SELECT n.nodo_id,n.tipo,n.codigo,n.nombre,n.padre_id,n.activa,n.responsable_id,u.nombre,n.revision
            FROM pacc.organigrama n
            LEFT JOIN pacc.usuario u ON u.tenant_id=n.tenant_id AND u.usuario_id=n.responsable_id
            WHERE ($1 IS NULL OR n.nodo_id=$1) AND ($2 OR n.activa)
            ORDER BY n.tipo,n.codigo,n.nodo_id
            """, conn, tx);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)id ?? DBNull.Value);
        cmd.Parameters.AddWithValue(incluirInactivos);
        await using var rows = await cmd.ExecuteReaderAsync(ct);
        List<NodoOrganizacion> result = [];
        while (await rows.ReadAsync(ct))
            result.Add(new NodoOrganizacion(rows.GetInt64(0), rows.GetString(1), rows.GetString(2), rows.GetString(3),
                rows.IsDBNull(4) ? null : rows.GetInt64(4), rows.GetBoolean(5),
                rows.IsDBNull(6) ? null : rows.GetInt64(6), rows.IsDBNull(7) ? null : rows.GetString(7), rows.GetInt64(8)));
        return result.ToArray();
    }

    public Task<ResponsableDisponible[]> ResponsablesAsync(long tenant, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (conn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT u.usuario_id,u.nombre,u.departamento_id
                FROM pacc.usuario u JOIN pacc.organizacion d
                  ON d.tenant_id=u.tenant_id AND d.nodo_id=u.departamento_id
                WHERE d.activa AND u.estado='activo' AND u.pendiente IS NULL
                ORDER BY u.nombre,u.usuario_id
                """, conn, tx);
            await using var rows = await cmd.ExecuteReaderAsync(token);
            List<ResponsableDisponible> result = [];
            while (await rows.ReadAsync(token))
                result.Add(new ResponsableDisponible(rows.GetInt64(0), rows.GetString(1), rows.GetInt64(2)));
            return result.ToArray();
        }, ct);

    public Task<NodoOrganizacion> GuardarAsync(SesionAutorizada actor, long? id, long? revision,
        DatosNodo? datos, CancellationToken ct) => db.EjecutarAsync(actor.TenantId, async (conn, tx, token) =>
    {
        await using var cmd = new NpgsqlCommand(
            "SELECT pacc.gestionar_nodo($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)", conn, tx);
        cmd.Parameters.AddWithValue(actor.TenantId);
        cmd.Parameters.AddWithValue(actor.Sujeto);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)id ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)revision ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)datos?.Tipo ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)datos?.Codigo ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)datos?.Nombre ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)datos?.PadreId ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)datos?.ResponsableId ?? DBNull.Value);
        cmd.Parameters.AddWithValue(datos is null);
        try
        {
            var saved = (long)(await cmd.ExecuteScalarAsync(token))!;
            return (await Obtener(conn, tx, saved, true, token)).Single();
        }
        catch (PostgresException error)
        {
            throw error.SqlState switch
            {
                "P0002" => new FalloOperacion(404),
                "PO001" => new FalloOperacion(409),
                "PO002" => new FalloOperacion(422, "RESPONSABLE_NO_DISPONIBLE", "responsableId",
                    "Seleccione un usuario activo del departamento correspondiente."),
                "PO004" => new FalloOperacion(422, "NODO_INMUTABLE", "codigo", "Conserve el tipo y el código."),
                "PO005" => new FalloOperacion(409, "RESPONSABLE_SUBORDINADO", detalle:
                    "Revise y retire la asignación incompatible en el centro de costo o área antes de modificar la unidad."),
                // PostgreSQL informa el índice de la partición en el esquema institucional.
                "23505" when error.TableName == "organizacion" &&
                    error.ConstraintName is "nodo_vigente" or "organizacion_tenant_id_tipo_codigo_idx" =>
                    new FalloOperacion(409, "CODIGO_OCUPADO", "codigo", "El código ya está vigente para este tipo."),
                "23503" => new FalloOperacion(422, "PADRE_NO_DISPONIBLE", "padreId",
                    "Seleccione un nodo superior vigente del tipo correspondiente."),
                "23514" => new FalloOperacion(409, "NODO_REFERENCIADO", detalle:
                    "El nodo mantiene vínculos con hijos vigentes, usuarios o techos presupuestarios."),
                _ => error
            };
        }
    }, ct);
}
