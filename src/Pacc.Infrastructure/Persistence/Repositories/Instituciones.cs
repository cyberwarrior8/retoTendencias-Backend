using System.Text.Json;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;
using Pacc.Infrastructure.Identity;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Instituciones(BaseInstitucional db, MembresiasJson directorio) : IInstituciones
{
    public Task<string?> NombreActivoAsync(long tenantId, CancellationToken ct) =>
        db.EjecutarAsync(tenantId, async (conn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT i.nombre FROM pacc.institucion i
                JOIN pacc.contexto c USING (tenant_id, dominio)
                WHERE i.tenant_id=$1 AND i.activa
                """, conn, tx);
            cmd.Parameters.AddWithValue(tenantId);
            return await cmd.ExecuteScalarAsync(token) as string;
        }, ct);

    public Task<Institucion[]> LeerAsync(SesionAutorizada actor, long? id, CancellationToken ct) =>
        db.RegistroAsync(actor, (c, t, token) => Obtener(c, t, id, actor.EsPlataforma(), token), ct);

    private async Task<Institucion[]> Obtener(NpgsqlConnection conn, NpgsqlTransaction tx, long? id, bool plataforma,
        CancellationToken ct)
    {
        Dictionary<long, AdministradorInstitucional> estados = [];
        if (plataforma)
        {
            await using var consulta = new NpgsqlCommand("SELECT * FROM pacc.estado_administradores()", conn, tx);
            await using var datos = await consulta.ExecuteReaderAsync(ct);
            while (await datos.ReadAsync(ct))
                estados[datos.GetInt64(0)] = new(datos.GetBoolean(1) ? "activo" : "pendiente", datos.GetInt64(2));
            foreach (var tenant in await directorio.AdministradoresAsync(ct))
                estados[tenant] = new("activo", 0);
        }
        await using var cmd = new NpgsqlCommand("""
            SELECT i.*,pacc.ejercicios_institucion(i.tenant_id)
            FROM pacc.instituciones_visibles($1) i ORDER BY i.codigo
            """, conn, tx);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)id ?? DBNull.Value);
        await using var rows = await cmd.ExecuteReaderAsync(ct);
        List<Institucion> result = [];
        while (await rows.ReadAsync(ct))
            result.Add(new Institucion(rows.GetInt64(0), rows.GetString(1), rows.GetString(2), rows.GetString(3),
                rows.GetBoolean(4), rows.GetInt64(5), rows.GetInt16(6), rows.GetString(7),
                JsonSerializer.Deserialize<Dictionary<string, JsonElement>>(rows.GetString(8))!,
                rows.IsDBNull(9) ? null : Convert.ToBase64String(rows.GetFieldValue<byte[]>(9)), rows.GetInt64(10),
                JsonSerializer.Deserialize<EjercicioInstitucional[]>(rows.GetString(11), JsonSerializerOptions.Web)!,
                plataforma ? estados.GetValueOrDefault(rows.GetInt64(0), new AdministradorInstitucional("sin_administrador", 0)) : null));
        return result.ToArray();
    }

    public Task<Institucion> GuardarAsync(SesionAutorizada actor, long? id, DatosInstitucion datos, byte[]? logo,
        CancellationToken ct) => Mutar(actor, id, id is null ? "alta" : "edicion", datos.RevisionEsperada,
            new { datos.Codigo, datos.Nombre, datos.Dominio, datos.Anio, datos.Moneda, datos.Parametros }, logo, ct);

    public Task<Institucion> PrepararAsync(SesionAutorizada actor, long id, PreparacionEjercicio datos,
        CancellationToken ct) => Mutar(actor, id, "preparar", datos.RevisionEsperada, datos, null, ct);

    public Task<Institucion> ActivarAsync(SesionAutorizada actor, long id, VigenciaEjercicio datos,
        CancellationToken ct) => Mutar(actor, id, "establecer_vigente", datos.RevisionEsperada, datos, null, ct);

    public Task<Institucion> CambiarEstadoAsync(SesionAutorizada actor, long id, EstadoInstitucion estado,
        CancellationToken ct) => Mutar(actor, id, "estado", estado.RevisionEsperada, estado, null, ct);

    private Task<Institucion> Mutar(SesionAutorizada actor, long? id, string accion, long? revision, object datos,
        byte[]? logo, CancellationToken ct) => db.RegistroAsync(actor, async (conn, tx, token) =>
    {
        // Tras la baja el administrador institucional pierde de inmediato su permiso de lectura.
        var cierrePropio = datos is EstadoInstitucion { Activa: false } && !actor.EsPlataforma();
        var previa = cierrePropio ? (await Obtener(conn, tx, id, false, token)).SingleOrDefault() : null;
        if (previa is not null && previa.Revision != revision)
            throw new FalloOperacion(409);
        // Serializar las escrituras del directorio, incluso ediciones de dos filas distintas.
        // La siguiente sentencia ve el último cambio confirmado con READ COMMITTED.
        await using var gate = new NpgsqlCommand(
            "SELECT pg_advisory_xact_lock(hashtextextended('pacc.directorio_institucional', 0))", conn, tx);
        await gate.ExecuteNonQueryAsync(token);
        await using var cmd = new NpgsqlCommand(
            "SELECT pacc.gestionar_institucion($1,$2,$3,$4,$5,$6)", conn, tx);
        cmd.Parameters.AddWithValue(accion);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)id ?? DBNull.Value);
        cmd.Parameters.AddWithValue(actor.Sujeto);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)revision ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Jsonb, JsonSerializer.Serialize(datos, JsonSerializerOptions.Web));
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bytea, (object?)logo ?? DBNull.Value);
        try
        {
            var saved = (long)(await cmd.ExecuteScalarAsync(token))!;
            if (previa is not null)
                return previa with { Activa = false, Revision = previa.Revision + 1 };
            var registrada = (await Obtener(conn, tx, saved, actor.EsPlataforma(), token)).Single();
            if (registrada.Activa)
                await VerificarAccesoAsync(conn, tx, registrada, accion is "alta" or "estado", token);
            return registrada;
        }
        catch (PostgresException error)
        {
            throw error.SqlState switch
            {
                "23505" when error.ConstraintName == "institucion_dominio_key" =>
                    new FalloOperacion(409, "DOMINIO_OCUPADO", "dominio", "El dominio ya está registrado."),
                "23505" when error.ConstraintName == "institucion_codigo_key" =>
                    new FalloOperacion(409, "CODIGO_OCUPADO", "codigo", "El código ya está registrado."),
                "PI001" => new FalloOperacion(409),
                "PI002" => new FalloOperacion(409, "ESTADO_SIN_CAMBIO", "activa", "El estado ya está aplicado."),
                "PI003" => new FalloOperacion(422, "CODIGO_INMUTABLE", "codigo", "Conserve el código original."),
                "PI004" => new FalloOperacion(409, "EJERCICIO_INCOMPATIBLE", "moneda", "Conserve la moneda del ejercicio."),
                "PI005" => new FalloOperacion(409, "MONEDA_CATALOGO_INCOMPATIBLE", "moneda",
                    "El catálogo ya contiene precios en otra moneda. Conserve la moneda actual."),
                "PI006" => new FalloOperacion(422, campo: "moneda", detalle: "Seleccione una moneda para el nuevo ejercicio."),
                "PI007" => new FalloOperacion(409, "EJERCICIO_NO_DISPONIBLE", "anio",
                    "Use las acciones del ejercicio siguiente. Editar no cambia el ejercicio vigente."),
                "PI008" => new FalloOperacion(409, "EJERCICIO_PREPARADO", "anio",
                    "El ejercicio siguiente ya está preparado. Actualice la lista."),
                "P0002" => new FalloOperacion(404),
                _ => error
            };
        }
    }, ct);

    // Usar el mismo directorio que el inicio de sesión antes de confirmar la transacción.
    // Si hay ambigüedad se revierten también el esquema, el historial y la configuración.
    private static async Task VerificarAccesoAsync(NpgsqlConnection conn, NpgsqlTransaction tx,
        Institucion registrada, bool activaCodigo, CancellationToken ct)
    {
        await using var cmd = new NpgsqlCommand("""
            SELECT pacc.codigo_acceso($1) IS DISTINCT FROM $1 OR
                   -- El código es permanente. No debe impedir la reactivación de un nombre reservado.
                   ($3 AND EXISTS (SELECT 1 FROM pacc.instituciones_visibles(NULL) i
                       WHERE i.codigo <> $1 AND
                          (upper(btrim(i.nombre)) = $1 OR lower(btrim(i.nombre)) = lower($1)))),
                   pacc.codigo_acceso($2) IS DISTINCT FROM $1 OR
                   pacc.codigo_acceso(lower($2)) IS DISTINCT FROM $1
            """, conn, tx);
        cmd.Parameters.AddWithValue(registrada.Codigo);
        cmd.Parameters.AddWithValue(registrada.Nombre);
        cmd.Parameters.AddWithValue(activaCodigo);
        await using var reader = await cmd.ExecuteReaderAsync(ct);
        await reader.ReadAsync(ct);
        if (reader.GetBoolean(0))
            throw new FalloOperacion(409, "ACCESO_AMBIGUO", "codigo",
                "El código coincide con otro acceso institucional. Revisa el código o el nombre en conflicto.");
        if (reader.GetBoolean(1))
            throw new FalloOperacion(409, "ACCESO_AMBIGUO", "nombre",
                "El nombre coincide con otro acceso institucional. Elige un nombre distinto.");
    }
}
