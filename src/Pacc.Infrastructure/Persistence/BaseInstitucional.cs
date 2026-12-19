using Npgsql;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;

namespace Pacc.Infrastructure.Persistence;

public sealed class BaseInstitucional(NpgsqlDataSource source, IOrigenSolicitud origen)
{
    public Task<T> EjecutarAsync<T>(long tenantId,
        Func<NpgsqlConnection, NpgsqlTransaction, CancellationToken, Task<T>> operacion,
        CancellationToken ct) => EjecutarInternoAsync(tenantId, false, operacion, ct);

    internal Task<T> RegistroAsync<T>(SesionAutorizada actor,
        Func<NpgsqlConnection, NpgsqlTransaction, CancellationToken, Task<T>> operacion,
        CancellationToken ct) => EjecutarInternoAsync(actor.TenantId, actor.EsPlataforma(), operacion, ct);

    private async Task<T> EjecutarInternoAsync<T>(long tenantId, bool plataforma,
        Func<NpgsqlConnection, NpgsqlTransaction, CancellationToken, Task<T>> operacion,
        CancellationToken ct)
    {
        if (tenantId <= 0 && !plataforma)
            throw new FalloOperacion(403);
        try
        {
            await using var connection = await source.OpenConnectionAsync(ct);
            await using var transaction = await connection.BeginTransactionAsync(ct);
            await using var scope = new NpgsqlCommand(plataforma
                ? "SELECT set_config('pacc.ip',$1,true), set_config('pacc.correlacion',$2,true), set_config('pacc.tenant_id','0',true)"
                : "SELECT set_config('pacc.ip',$1,true), set_config('pacc.correlacion',$2,true), pacc.fijar_contexto($3)",
                connection, transaction);
            scope.Parameters.AddWithValue(origen.Ip ?? "");
            scope.Parameters.AddWithValue(origen.Correlacion ?? "");
            if (!plataforma)
                scope.Parameters.AddWithValue(tenantId);
            await scope.ExecuteNonQueryAsync(ct);
            var result = await operacion(connection, transaction, ct);
            await transaction.CommitAsync(ct);
            return result;
        }
        catch (PostgresException ex) when (ex.SqlState == "PA501")
        {
            throw new FalloOperacion(503, "AUDITORIA_NO_DISPONIBLE");
        }
        catch (PostgresException ex) when (ex.SqlState == PostgresErrorCodes.InsufficientPrivilege)
        {
            throw new FalloOperacion(403);
        }
        catch (PostgresException ex) when (ex.SqlState is "40001" or "40P01")
        {
            throw new FalloOperacion(409, "CONFLICTO_CONCURRENTE");
        }
        catch (NpgsqlException ex) when (ex is not PostgresException || ex.IsTransient)
        {
            throw new FalloOperacion(503);
        }
    }
}
