using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Notifications.Contracts;
using Pacc.Application.Notifications.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Avisos(BaseInstitucional db, NpgsqlDataSource source) : IAvisos, IEntregas
{
    private const string Ambito = """
        n.tenant_id=$1 AND u.sujeto=$2 AND n.perfil=$3
          AND n.tenant_id=u.tenant_id AND n.usuario_id=u.usuario_id
          AND ($4 IS NULL OR u.departamento_id=$4)
          AND pacc.aviso_vigente(n)
        """;

    public async Task<long[]> ActivasAsync(CancellationToken ct)
    {
        // Solo el simulador local opta por incluir todas las instituciones activas.
        await using var cn = await source.OpenConnectionAsync(ct);
        await using var tx = await cn.BeginTransactionAsync(ct);
        await using var cmd = new NpgsqlCommand("""
            SELECT set_config('pacc.tenant_id','0',true);
            SELECT tenant_id FROM pacc.instituciones_visibles(NULL) WHERE activa
            """, cn, tx);
        await using var row = await cmd.ExecuteReaderAsync(ct);
        await row.NextResultAsync(ct);
        var ids = new List<long>();
        while (await row.ReadAsync(ct))
            ids.Add(row.GetInt64(0));
        return ids.ToArray();
    }

    public Task<GestionAvisos> GestionAsync(long tenantId, CancellationToken ct) =>
        db.EjecutarAsync(tenantId, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("SELECT * FROM pacc.gestion_avisos($1)", cn, tx);
            cmd.Parameters.AddWithValue(tenantId);
            await using var row = await cmd.ExecuteReaderAsync(token);
            await row.ReadAsync(token);
            return new GestionAvisos(row.GetInt32(0), row.GetInt32(1), row.GetInt32(2));
        }, ct);

    public Task ReconciliarAsync(long tenantId, CancellationToken ct) =>
        db.EjecutarAsync(tenantId, (cn, tx, token) => Reconciliar(cn, tx, tenantId, token), ct);

    private static async Task<int> Reconciliar(NpgsqlConnection cn, NpgsqlTransaction tx, long tenantId, CancellationToken ct)
    {
        await using var cmd = new NpgsqlCommand("SELECT pacc.reconciliar_avisos($1)", cn, tx);
        cmd.Parameters.AddWithValue(tenantId);
        return await cmd.ExecuteNonQueryAsync(ct);
    }

    public Task<PaginaAvisos> ListarAsync(SesionAutorizada actor, long? antesDe, int limite, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await Reconciliar(cn, tx, actor.TenantId, token);
            var (items, noLeidos) = await Consultar(cn, tx, actor, null, antesDe, limite + 1, token);
            return items.Length <= limite ? new PaginaAvisos(items, null, noLeidos)
                : new(items[..limite], items[limite - 1].Id, noLeidos);
        }, ct);

    public Task<Aviso> ConsultarAsync(SesionAutorizada actor, long id, bool marcar, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            if (marcar)
            {
                await using var cmd = new NpgsqlCommand($"""
                    UPDATE pacc.aviso n SET leido=clock_timestamp() FROM pacc.usuario u
                    WHERE {Ambito} AND n.aviso_id=$5 AND n.leido IS NULL
                    """, cn, tx);
                Parametros(cmd, actor);
                cmd.Parameters.AddWithValue(id);
                await cmd.ExecuteNonQueryAsync(token);
            }
            var (items, _) = await Consultar(cn, tx, actor, id, null, 1, token);
            return items.SingleOrDefault() ?? throw new FalloOperacion(404);
        }, ct);

    private static void Parametros(NpgsqlCommand cmd, SesionAutorizada actor)
    {
        cmd.Parameters.AddWithValue(actor.TenantId);
        cmd.Parameters.AddWithValue(actor.Sujeto);
        cmd.Parameters.AddWithValue(actor.Rol);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)actor.DepartamentoId ?? DBNull.Value);
    }

    private static async Task<(Aviso[] Items, int NoLeidos)> Consultar(NpgsqlConnection cn, NpgsqlTransaction tx, SesionAutorizada actor,
        long? id, long? antesDe, int cantidad, CancellationToken ct)
    {
        await using var cmd = new NpgsqlCommand($"""
            WITH visibles AS MATERIALIZED (
                SELECT n.aviso_id,t.accion,n.requerimiento_id,n.revision,n.creado,n.leido,n.estado_correo,n.intentos,
                    n.tenant_id,n.ejercicio_id
                FROM pacc.aviso n JOIN pacc.transicion_requerimiento t USING (tenant_id,ejercicio_id,requerimiento_id,revision)
                JOIN pacc.usuario u USING (tenant_id,usuario_id)
                WHERE {Ambito} AND ($5 IS NULL OR n.aviso_id=$5)
            )
            SELECT pagina.aviso_id,pagina.accion,pagina.requerimiento_id,pagina.revision,pagina.creado,pagina.leido,
                pagina.estado_correo,pagina.intentos,total.no_leidos,d.codigo || ' - ' || d.nombre,p.desde,p.hasta
            FROM (SELECT count(*)::int AS no_leidos FROM visibles WHERE leido IS NULL) total
            LEFT JOIN (
                SELECT * FROM visibles WHERE $6 IS NULL OR aviso_id<$6 ORDER BY aviso_id DESC LIMIT $7
            ) pagina ON true
            LEFT JOIN pacc.requerimiento r ON (r.tenant_id,r.ejercicio_id,r.requerimiento_id)
                =(pagina.tenant_id,pagina.ejercicio_id,pagina.requerimiento_id)
            LEFT JOIN pacc.periodo p ON (p.tenant_id,p.ejercicio_id,p.periodo_id)=(r.tenant_id,r.ejercicio_id,r.periodo_id)
            LEFT JOIN pacc.organizacion d ON d.tenant_id=r.tenant_id AND d.nodo_id=r.departamento_id AND d.tipo='departamento'
            ORDER BY pagina.aviso_id DESC
            """, cn, tx);
        Parametros(cmd, actor);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)id ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)antesDe ?? DBNull.Value);
        cmd.Parameters.AddWithValue(cantidad);
        await using var row = await cmd.ExecuteReaderAsync(ct);
        var items = new List<Aviso>();
        var noLeidos = 0;
        while (await row.ReadAsync(ct))
        {
            noLeidos = row.GetInt32(8);
            if (row.IsDBNull(0))
                break;
            var objetivo = row.GetString(2);
            items.Add(new(row.GetInt64(0), row.GetString(1), objetivo, row.GetInt64(3),
                row.GetFieldValue<DateTimeOffset>(4), row.IsDBNull(5) ? null : row.GetFieldValue<DateTimeOffset>(5),
                row.GetString(6), row.GetInt32(7),
                $"/api/v1/requerimientos/{Uri.EscapeDataString(objetivo)}/cronologia")
            {
                Contexto = row.IsDBNull(10) ? null : new(row.IsDBNull(9) ? null : row.GetString(9),
                    row.GetFieldValue<DateOnly>(10), row.GetFieldValue<DateOnly>(11))
            });
        }
        return (items.ToArray(), noLeidos);
    }

    public Task<Entrega?> SiguienteAsync(long tenantId, CancellationToken ct) =>
        db.EjecutarAsync<Entrega?>(tenantId, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("SELECT * FROM pacc.siguiente_correo($1)", cn, tx);
            cmd.Parameters.AddWithValue(tenantId);
            await using var row = await cmd.ExecuteReaderAsync(token);
            return await row.ReadAsync(token) ? new Entrega(row.GetInt64(0), row.GetInt32(1), row.GetString(2)) : null;
        }, ct);

    public Task RegistrarAsync(long tenantId, Entrega entrega, string? error, CancellationToken ct) =>
        db.EjecutarAsync(tenantId, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("SELECT pacc.finalizar_correo($1,$2,$3,$4)", cn, tx);
            cmd.Parameters.AddWithValue(tenantId);
            cmd.Parameters.AddWithValue(entrega.Id);
            cmd.Parameters.AddWithValue(entrega.Intento);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)error ?? DBNull.Value);
            return await cmd.ExecuteNonQueryAsync(token);
        }, ct);
}
