using Npgsql;
using Pacc.Application;

namespace Pacc.Infrastructure.Identity;

public sealed class Cierres(NpgsqlDataSource db)
{
    public Task<bool> BloqueadaAsync(string emisor, string sesion, CancellationToken ct) =>
        ConsultarAsync("SELECT pacc.sesion_bloqueada($1,$2)", emisor, sesion, ct);

    public Task BloquearAsync(string emisor, string sesion, CancellationToken ct) =>
        ConsultarAsync("SELECT pacc.bloquear_sesion($1,$2)", emisor, sesion, ct);

    private async Task<bool> ConsultarAsync(string sql, string emisor, string sesion, CancellationToken ct)
    {
        try
        {
            await using var cmd = db.CreateCommand(sql);
            cmd.Parameters.AddWithValue(emisor);
            cmd.Parameters.AddWithValue(sesion);
            return await cmd.ExecuteScalarAsync(ct) is true;
        }
        catch (NpgsqlException)
        {
            throw new FalloOperacion(503);
        }
    }
}
