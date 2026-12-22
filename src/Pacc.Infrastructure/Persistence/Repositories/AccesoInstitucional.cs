using Npgsql;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class AccesoInstitucional(NpgsqlDataSource db, BaseInstitucional contexto)
{
    public async Task<string?> ResolverAsync(string entrada, CancellationToken ct)
    {
        await using var cmd = db.CreateCommand("SELECT pacc.codigo_acceso($1)");
        cmd.Parameters.AddWithValue(entrada);
        return await cmd.ExecuteScalarAsync(ct) as string;
    }

    public Task<bool> CoincideAsync(long tenantId, string codigo, CancellationToken ct) =>
        contexto.EjecutarAsync(tenantId, async (conn, tx, token) =>
        {
            // La entrada ya contiene el código resuelto. Un nombre ajeno puede coincidir con esa sigla.
            await using var cmd = new NpgsqlCommand("""
                SELECT EXISTS (SELECT FROM pacc.institucion i
                    JOIN pacc.contexto USING (tenant_id, dominio)
                    WHERE i.tenant_id=$1 AND i.codigo=$2)
                """, conn, tx);
            cmd.Parameters.AddWithValue(tenantId);
            cmd.Parameters.AddWithValue(codigo);
            return await cmd.ExecuteScalarAsync(token) is true;
        }, ct);
}
