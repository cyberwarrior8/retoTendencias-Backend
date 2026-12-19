using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Usuarios(BaseInstitucional db, string emisor) : IUsuarios
{
    private const string Campos = """
        usuario_id,tenant_id,nombre,correo,departamento_id,estado,
        CASE WHEN emisor='demo' THEN 'planificador' ELSE 'sin_rol' END,
        revision,resultado,pendiente,emisor,cuenta,sujeto,revocado_hasta
        """;

    public Task<Usuario[]> ConsultarAsync(SesionAutorizada actor, long? id, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, (c, tx, token) => Leer(c, tx, actor, id, false, token), ct);

    private static async Task<Usuario[]> Leer(NpgsqlConnection c, NpgsqlTransaction tx, SesionAutorizada actor,
        long? id, bool bloquear, CancellationToken ct)
    {
        await using var cmd = new NpgsqlCommand($"""
            SELECT {Campos} FROM pacc.usuario
            WHERE tenant_id=$1 AND ($2::bigint IS NULL OR usuario_id=$2)
              AND ($3::bigint IS NULL OR departamento_id=$3)
            ORDER BY usuario_id {(bloquear ? "FOR UPDATE" : "")}
            """, c, tx);
        cmd.Parameters.AddWithValue(actor.TenantId);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)id ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)actor.DepartamentoId ?? DBNull.Value);
        List<Usuario> resultado = [];
        await using var rows = await cmd.ExecuteReaderAsync(ct);
        while (await rows.ReadAsync(ct))
            resultado.Add(LeerFila(rows));
        return resultado.ToArray();
    }

    private static Usuario LeerFila(NpgsqlDataReader row) =>
        new(row.GetInt64(0), row.GetInt64(1), row.GetString(2), row.GetString(3), row.GetInt64(4),
            row.GetString(5), row.GetString(6), row.GetInt64(7), row.GetString(8),
            row.IsDBNull(9) ? null : row.GetString(9), row.GetString(10), row.GetString(11),
            row.IsDBNull(12) ? null : row.GetString(12), row.GetInt64(13));

    public Task<Usuario> CrearAsync(SesionAutorizada actor, AltaUsuario alta, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand($"""
                INSERT INTO pacc.usuario (tenant_id,nombre,correo,departamento_id,emisor,estado,pendiente,resultado,actor)
                VALUES ($1,$2,$3,$4,$5,'invitado','invitar','IDP_PENDIENTE',$6) RETURNING {Campos}
                """, c, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(alta.Nombre);
            cmd.Parameters.AddWithValue(alta.Correo);
            cmd.Parameters.AddWithValue(alta.DepartamentoId);
            cmd.Parameters.AddWithValue(emisor);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            return await Guardar(cmd, token);
        }, ct);

    public Task<Usuario> CambiarAsync(SesionAutorizada actor, long id, long revision,
        Func<Usuario, CancellationToken, Task<Usuario>> cambio, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (c, tx, token) =>
        {
            var actual = (await Leer(c, tx, actor, id, true, token)).SingleOrDefault() ?? throw new FalloOperacion(404);
            if (revision != actual.Revision)
                throw new FalloOperacion(409);
            var modificada = await cambio(actual, token);
            await using var cmd = new NpgsqlCommand($"""
                UPDATE pacc.usuario SET nombre=$3,departamento_id=$4,estado=$5,pendiente=$6,resultado=$7,
                    sujeto=$8,revocado_hasta=$9,actor=$10,revision=revision+1
                WHERE tenant_id=$1 AND usuario_id=$2 RETURNING {Campos}
                """, c, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(id);
            cmd.Parameters.AddWithValue(modificada.Nombre);
            cmd.Parameters.AddWithValue(modificada.DepartamentoId);
            cmd.Parameters.AddWithValue(modificada.Estado);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)modificada.Pendiente ?? DBNull.Value);
            cmd.Parameters.AddWithValue(modificada.Resultado);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)modificada.Sujeto ?? DBNull.Value);
            cmd.Parameters.AddWithValue(modificada.RevocadoHasta);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            return await Guardar(cmd, token);
        }, ct);

    private static async Task<Usuario> Guardar(NpgsqlCommand cmd, CancellationToken ct)
    {
        try
        {
            await using var rows = await cmd.ExecuteReaderAsync(ct);
            if (!await rows.ReadAsync(ct))
                throw new FalloOperacion(404);
            return LeerFila(rows);
        }
        catch (PostgresException ex) when (ex.SqlState == "23503")
        {
            throw new FalloOperacion(422, "DEPARTAMENTO_INVALIDO", "departamentoId", "Seleccione un departamento vigente de su ámbito.");
        }
        catch (PostgresException ex) when (ex.SqlState == "23505")
        {
            throw new FalloOperacion(409, "CUENTA_EXISTENTE", "correo", "Ya existe una cuenta para estos datos.");
        }
        catch (PostgresException ex) when (ex.SqlState == "PO003")
        {
            throw new FalloOperacion(409, "RESPONSABLE_ASIGNADO", "departamentoId", "Sustituya al responsable antes de este cambio.");
        }
    }
}
