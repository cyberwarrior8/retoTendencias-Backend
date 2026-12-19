using Npgsql;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;
using Pacc.Infrastructure.Persistence;

namespace Pacc.Infrastructure.Identity;

public sealed class Membresias(MembresiasJson directorio, BaseInstitucional db, NpgsqlDataSource origen) : IMembresias
{
    public async Task<SesionAutorizada?> ConsultarAsync(string emisor, string sujeto, long emitido, CancellationToken ct)
    {
        var inicial = await directorio.ConsultarAsync(emisor, sujeto, ct);
        // Las cuentas institucionales de arranque y la plataforma tienen administración independiente.
        if (inicial is { DepartamentoId: null })
            return inicial;
        if (inicial is not null && !inicial.Permisos.Contains("sesion.consultar"))
            return null;
        var tenant = inicial?.TenantId ?? await ResolverAsync(emisor, sujeto, ct);
        if (tenant is null)
            return null;
        return await db.EjecutarAsync<SesionAutorizada?>(tenant.Value, async (c, tx, token) =>
        {
            var iss = inicial is null ? emisor : "demo";
            // La primera sesión verificada activa la invitación. Dos pestañas pueden iniciar a la vez.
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
                SELECT departamento_id FROM pacc.usuario
                WHERE tenant_id=$1 AND emisor=$2 AND sujeto=$3 AND revocado_hasta < $4 AND estado='activo'
                """, c, tx);
            cmd.Parameters.AddWithValue(tenant.Value);
            cmd.Parameters.AddWithValue(iss);
            cmd.Parameters.AddWithValue(sujeto);
            cmd.Parameters.AddWithValue(emitido);
            if (await cmd.ExecuteScalarAsync(token) is not long departamento)
                return null;
            return inicial is null
                ? new SesionAutorizada(sujeto, tenant.Value, "", "sin_rol", departamento, ["sesion.consultar"])
                : inicial with { DepartamentoId = departamento };
        }, ct);
    }

    private async Task<long?> ResolverAsync(string emisor, string sujeto, CancellationToken ct)
    {
        try
        {
            await using var cmd = origen.CreateCommand("SELECT pacc.institucion_usuario($1,$2)");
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
