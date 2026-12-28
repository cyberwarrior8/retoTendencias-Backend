using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Usuarios(BaseInstitucional db, string emisor) : IUsuarios, IRoles
{
    private const string Campos = """
        usuario_id,tenant_id,nombre,correo,departamento_id,estado,
        rol,revision,resultado,pendiente,emisor,cuenta,sujeto,revocado_hasta,permisos,rol_inicial,permisos_iniciales,alta_temporal,
        (SELECT d.codigo || ' - ' || d.nombre FROM pacc.organizacion d
         WHERE d.tenant_id=usuario.tenant_id AND d.nodo_id=usuario.departamento_id AND d.tipo='departamento')
        """;

    public Task<Usuario[]> ConsultarAsync(SesionAutorizada actor, long? id, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, (c, tx, token) => Leer(c, tx, actor, id, false, token), ct);

    public Task<RolDelegable[]> ListarAsync(long tenantId, CancellationToken ct) =>
        db.EjecutarAsync(tenantId, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand(
                "SELECT rol,ambito,permisos FROM pacc.rol_delegable ORDER BY rol", c, tx);
            List<RolDelegable> catalogo = [];
            await using var rows = await cmd.ExecuteReaderAsync(token);
            while (await rows.ReadAsync(token))
                catalogo.Add(new RolDelegable(rows.GetString(0), rows.GetString(1), rows.GetFieldValue<string[]>(2)));
            return catalogo.ToArray();
        }, ct);

    public Task<Usuario> AsignarAsync(SesionAutorizada actor, long id, AsignacionRol asignacion, CancellationToken ct) =>
        GuardarPermisosAsync(actor, id, asignacion, inicial: false, ambitoEsperado: null, ct);

    public Task<Usuario> EditarAccesoInicialAsync(SesionAutorizada actor, long id, AsignacionRol asignacion,
        string? ambitoEsperado, CancellationToken ct) =>
        GuardarPermisosAsync(actor, id, asignacion, inicial: true, ambitoEsperado, ct);

    private Task<Usuario> GuardarPermisosAsync(SesionAutorizada actor, long id, AsignacionRol asignacion,
        bool inicial, string? ambitoEsperado, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (c, tx, token) =>
        {
            var sql = inicial ? "SELECT pacc.editar_acceso_inicial($1,$2,$3,$4,$5,$6,$7)"
                : "SELECT pacc.asignar_permisos($1,$2,$3,$4,$5,$6)";
            await using var cmd = new NpgsqlCommand(sql, c, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(id);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            cmd.Parameters.AddWithValue(asignacion.RevisionEsperada);
            cmd.Parameters.AddWithValue(asignacion.Rol);
            cmd.Parameters.AddWithValue(asignacion.Permisos);
            if (inicial) cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)ambitoEsperado ?? DBNull.Value);
            try
            {
                await cmd.ExecuteNonQueryAsync(token);
                return (await Leer(c, tx, actor, id, false, token)).Single();
            }
            catch (PostgresException error) when (error.SqlState is "P0002" or "PR001" or "PR002" or "PR003")
            {
                throw error.SqlState switch
                {
                    "P0002" => new FalloOperacion(404),
                    "PR001" => new FalloOperacion(409),
                    "PR002" => new FalloOperacion(409, "CUENTA_NO_DISPONIBLE", detalle: inicial
                        ? "Seleccione una invitación enviada que aún no se haya activado."
                        : "Seleccione una cuenta activa sin acciones pendientes."),
                    _ => PermisosInvalidos()
                };
            }
        }, ct);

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
            row.IsDBNull(9) ? null : row.GetString(9), row.GetFieldValue<string[]>(14), row.GetString(10), row.GetString(11),
            row.IsDBNull(12) ? null : row.GetString(12), row.GetInt64(13),
            row.IsDBNull(15) ? null : new AccesoInicial(row.GetString(15), row.GetFieldValue<string[]>(16)),
            row.GetBoolean(17))
        { Departamento = row.IsDBNull(18) ? null : row.GetString(18) };

    public Task ValidarAltaAsync(SesionAutorizada actor, AltaUsuario alta, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT EXISTS(SELECT FROM pacc.organizacion
                    WHERE tenant_id=$1 AND tipo='departamento' AND nodo_id=$2 AND activa),
                    EXISTS(SELECT FROM pacc.usuario WHERE tenant_id=$1 AND correo=$3),
                    $4::text IS NULL OR EXISTS(SELECT FROM pacc.rol_delegable
                        WHERE rol=$4 AND rol <> 'sin_rol' AND cardinality($5::text[]) BETWEEN 1 AND 64
                        AND $5 <@ permisos AND cardinality($5)=(SELECT count(DISTINCT permiso) FROM unnest($5) permiso)
                        AND NOT EXISTS(SELECT FROM unnest($5) permiso
                            WHERE NOT (split_part(permiso,'.',1)||'.consultar')=ANY($5)))
                """, c, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(alta.DepartamentoId);
            cmd.Parameters.AddWithValue(alta.Correo);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)alta.AccesoInicial?.Rol ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Array | NpgsqlDbType.Text,
                (object?)alta.AccesoInicial?.Permisos ?? DBNull.Value);
            await using var row = await cmd.ExecuteReaderAsync(token);
            if (!await row.ReadAsync(token) || !row.GetBoolean(0))
                throw new FalloOperacion(422, "DEPARTAMENTO_INVALIDO", "departamentoId", "Seleccione un departamento vigente de su ámbito.");
            if (!row.GetBoolean(2))
                throw PermisosInvalidos();
            if (row.GetBoolean(1))
                throw new FalloOperacion(409, "CUENTA_EXISTENTE", "correo", "Ya existe una cuenta para estos datos.");
            return true;
        }, ct);

    public Task<Usuario> CrearAsync(SesionAutorizada actor, AltaUsuario alta, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand($"""
                INSERT INTO pacc.usuario (tenant_id,nombre,correo,departamento_id,emisor,estado,pendiente,resultado,actor,
                    rol_inicial,permisos_iniciales,alta_temporal)
                VALUES ($1,$2,$3,$4,$5,'invitado','temporal','IDP_PENDIENTE',$6,$7,$8,true) RETURNING {Campos}
                """, c, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(alta.Nombre);
            cmd.Parameters.AddWithValue(alta.Correo);
            cmd.Parameters.AddWithValue(alta.DepartamentoId);
            cmd.Parameters.AddWithValue(emisor);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)alta.AccesoInicial?.Rol ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Array | NpgsqlDbType.Text,
                (object?)alta.AccesoInicial?.Permisos ?? DBNull.Value);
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

    private static FalloOperacion PermisosInvalidos() =>
        new(422, "PERMISOS_NO_DELEGABLES", "permisos",
            "Elija permisos del mismo rol e incluya la consulta de cada módulo.");

    private static async Task<Usuario> Guardar(NpgsqlCommand cmd, CancellationToken ct)
    {
        try
        {
            await using var rows = await cmd.ExecuteReaderAsync(ct);
            if (!await rows.ReadAsync(ct))
                throw new FalloOperacion(404);
            return LeerFila(rows);
        }
        catch (PostgresException ex) when (ex.SqlState == "PR003")
        {
            throw PermisosInvalidos();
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
