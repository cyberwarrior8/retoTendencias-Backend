using Npgsql;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;
using Pacc.Infrastructure.Persistence;

namespace Pacc.Infrastructure.Identity;

public sealed class Membresias(MembresiasJson directorio, BaseInstitucional db, NpgsqlDataSource origen,
    IProveedorIdentidad? proveedor = null) : IMembresias
{
    public async Task<SesionAutorizada?> ConsultarAsync(string emisor, string sujeto, long emitido, CancellationToken ct)
    {
        var registro = await directorio.ConsultarAsync(emisor, sujeto, ct);
        var inicial = registro?.Sesion;
        if (inicial is not null && !inicial.Permisos.Contains("sesion.consultar"))
            return null;
        // El origen de la cuenta es independiente de su alcance departamental.
        if (registro is { Arranque: true, Sesion: var cuenta })
        {
            if (cuenta.DepartamentoId is not long nodo)
                return cuenta;
            if (cuenta.TenantId <= 0 || cuenta.Rol != "administrador")
                return null;
            return await db.EjecutarAsync<SesionAutorizada?>(cuenta.TenantId, async (c, tx, token) =>
            {
                await using var validar = new NpgsqlCommand("""
                    SELECT codigo || ' - ' || nombre FROM pacc.organizacion
                    WHERE tenant_id=$1 AND nodo_id=$2 AND tipo='departamento' AND activa
                    """, c, tx);
                validar.Parameters.AddWithValue(cuenta.TenantId);
                validar.Parameters.AddWithValue(nodo);
                if (await validar.ExecuteScalarAsync(token) is not string nombre)
                    return null;
                return cuenta with
                {
                    Departamento = nombre,
                    Permisos = cuenta.Permisos.Where(p =>
                        p is "sesion.consultar" or "usuarios.consultar" or "usuarios.administrar").ToArray()
                };
            }, ct);
        }
        if (inicial is { TenantId: <= 0 })
            return null;
        var tenant = inicial?.TenantId ?? await ResolverAsync(emisor, sujeto, false, ct);
        if (tenant is null && await ResolverAsync(emisor, sujeto, true, ct) is long sede)
            return await AdministradorAsync(sede, emisor, sujeto, ct);
        if (tenant is null)
            return null;
        return await db.EjecutarAsync<SesionAutorizada?>(tenant.Value, async (c, tx, token) =>
        {
            var iss = inicial is null ? emisor : "demo";
            // Serializar la primera activación con los cambios de acceso y de contraseña.
            await using var estado = new NpgsqlCommand("""
                SELECT alta_temporal FROM pacc.usuario
                WHERE tenant_id=$1 AND emisor=$2 AND sujeto=$3 AND estado='invitado'
                  AND pendiente IS NULL AND revocado_hasta < $4 FOR UPDATE
                """, c, tx);
            estado.Parameters.AddWithValue(tenant.Value);
            estado.Parameters.AddWithValue(iss);
            estado.Parameters.AddWithValue(sujeto);
            estado.Parameters.AddWithValue(emitido);
            if (await estado.ExecuteScalarAsync(token) is true &&
                !await CambioConfirmadoAsync(emisor, sujeto, token))
                return null;
            await using var activar = new NpgsqlCommand("""
                UPDATE pacc.usuario SET estado='activo',revision=revision+1,actor=$3,resultado='ACCESO_ACTIVADO'
                WHERE tenant_id=$1 AND emisor=$2 AND sujeto=$3 AND estado='invitado'
                    AND pendiente IS NULL AND revocado_hasta < $4
                """, c, tx);
            activar.Parameters.AddWithValue(tenant.Value);
            activar.Parameters.AddWithValue(iss);
            activar.Parameters.AddWithValue(sujeto);
            activar.Parameters.AddWithValue(emitido);
            await activar.ExecuteNonQueryAsync(token);
            await using var cmd = new NpgsqlCommand("""
                SELECT u.departamento_id,u.rol,u.permisos,r.ambito,d.codigo || ' - ' || d.nombre
                FROM pacc.usuario u
                LEFT JOIN pacc.organizacion d ON d.tenant_id=u.tenant_id AND d.nodo_id=u.departamento_id
                    AND d.tipo='departamento'
                JOIN pacc.rol_delegable r ON r.rol=u.rol AND u.permisos <@ r.permisos
                WHERE u.tenant_id=$1 AND u.emisor=$2 AND u.sujeto=$3 AND u.revocado_hasta < $4 AND u.estado='activo'
                """, c, tx);
            cmd.Parameters.AddWithValue(tenant.Value);
            cmd.Parameters.AddWithValue(iss);
            cmd.Parameters.AddWithValue(sujeto);
            cmd.Parameters.AddWithValue(emitido);
            await using var acceso = await cmd.ExecuteReaderAsync(token);
            if (!await acceso.ReadAsync(token))
                return null;
            long? departamento = acceso.GetString(3) == "institucion" ? null : acceso.GetInt64(0);
            return new SesionAutorizada(sujeto, tenant.Value, "", acceso.GetString(1), departamento,
                ["sesion.consultar", .. acceso.GetFieldValue<string[]>(2)])
            {
                Departamento = departamento is null || acceso.IsDBNull(4) ? null : acceso.GetString(4)
            };
        }, ct);
    }

    private Task<SesionAutorizada?> AdministradorAsync(long tenant, string emisor, string sujeto, CancellationToken ct) =>
        db.EjecutarAsync<SesionAutorizada?>(tenant, async (conn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("SELECT pacc.administrador_activo($1,$2,$3)", conn, tx);
            cmd.Parameters.AddWithValue(tenant);
            cmd.Parameters.AddWithValue(emisor);
            cmd.Parameters.AddWithValue(sujeto);
            if (await cmd.ExecuteScalarAsync(token) is not true)
            {
                // Solo identidad completa el alta. Un JWT emitido antes del último
                // restablecimiento no basta si el proveedor aún exige un cambio.
                if (!await CambioConfirmadoAsync(emisor, sujeto, token))
                    return null;
                cmd.CommandText = "SELECT pacc.activar_administrador($1,$2,$3)";
                if (await cmd.ExecuteScalarAsync(token) is not true)
                    return null;
            }
            return new SesionAutorizada(sujeto, tenant, "", "administrador", null,
                [
                    "sesion.consultar", "instituciones.consultar", "instituciones.administrar",
                    "roles.administrar", "usuarios.consultar", "usuarios.administrar",
                    "organizacion.administrar", "catalogo.consultar", "catalogo.administrar",
                    "techos.consultar", "techos.administrar",
                    "periodos.consultar", "periodos.administrar", "planes.consultar",
                    "planes.consolidar", "planes.recuperar", "planes.exportar_dgcp"
                ]);
        }, ct);

    private async Task<bool> CambioConfirmadoAsync(string emisor, string sujeto, CancellationToken ct)
    {
        if (proveedor is null)
            return false;
        var estado = await proveedor.ComprobarCambioAsync(emisor, sujeto, ct);
        if (estado.Confirmado)
            return true;
        if (estado.Codigo == "CAMBIO_REQUERIDO")
            return false;
        throw new FalloOperacion(503);
    }

    private async Task<long?> ResolverAsync(string emisor, string sujeto, bool administrador, CancellationToken ct)
    {
        try
        {
            await using var cmd = origen.CreateCommand(administrador
                ? "SELECT pacc.institucion_administrador($1,$2)" : "SELECT pacc.institucion_usuario($1,$2)");
            cmd.Parameters.AddWithValue(emisor);
            cmd.Parameters.AddWithValue(sujeto);
            return await cmd.ExecuteScalarAsync(ct) as long?;
        }
        catch (NpgsqlException ex) when (ex is not PostgresException || ex.IsTransient)
        {
            throw new FalloOperacion(503);
        }
    }
}
