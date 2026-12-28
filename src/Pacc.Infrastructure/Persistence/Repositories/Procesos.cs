using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Procurement.Contracts;
using Pacc.Application.Procurement.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Procesos(BaseInstitucional db) : IProcesos
{
    private static async Task Autorizar(NpgsqlConnection cn, NpgsqlTransaction tx, SesionAutorizada actor, CancellationToken ct)
    {
        await using var check = new NpgsqlCommand("SELECT pacc.exigir_compras($1,$2,false)", cn, tx);
        check.Parameters.AddWithValue(actor.TenantId);
        check.Parameters.AddWithValue(actor.Sujeto);
        await check.ExecuteNonQueryAsync(ct);
    }

    public Task<ModalidadCompra[]> ModalidadesAsync(SesionAutorizada actor, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await Autorizar(cn, tx, actor, token);
            await using var cmd = new NpgsqlCommand("""
                SELECT codigo,nombre,desde,hasta FROM pacc.modalidad_compra
                WHERE tenant_id=$1 AND (statement_timestamp() AT TIME ZONE 'America/Santo_Domingo')::date
                  BETWEEN desde AND coalesce(hasta,'infinity'::date)
                ORDER BY codigo
                """, cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            List<ModalidadCompra> result = [];
            await using var row = await cmd.ExecuteReaderAsync(token);
            while (await row.ReadAsync(token))
                result.Add(new(row.GetString(0), row.GetString(1), row.GetFieldValue<DateOnly>(2),
                    row.IsDBNull(3) ? null : row.GetFieldValue<DateOnly>(3)));
            return result.ToArray();
        }, ct);

    public Task<LineaCompra[]> LineasAsync(SesionAutorizada actor, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await Autorizar(cn, tx, actor, token);
            await using var cmd = new NpgsqlCommand("""
                SELECT l.ejercicio_id,l.periodo_id,version_id,grupo_id,l.revision,corte,departamento_id,
                    trimestre,codigo_unspsc,rubro,codigo_unidad,codigo_auxiliar,l.moneda,importe::text,bloqueo,origenes,
                    ARRAY(SELECT DISTINCT c.proceso_id FROM pacc.origen_plan o
                        JOIN pacc.origen_compra c USING (tenant_id,requerimiento_id,linea_id,trimestre)
                        WHERE (o.tenant_id,o.version_id,o.grupo_id)=(l.tenant_id,l.version_id,l.grupo_id)
                        ORDER BY c.proceso_id),e.anio,d.codigo || ' - ' || d.nombre,p.desde,p.hasta
                FROM pacc.lineas_compra l JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
                JOIN pacc.periodo p ON (p.tenant_id,p.ejercicio_id,p.periodo_id)=(l.tenant_id,l.ejercicio_id,l.periodo_id)
                LEFT JOIN pacc.organizacion d ON d.tenant_id=l.tenant_id AND d.nodo_id=l.departamento_id AND d.tipo='departamento'
                WHERE l.tenant_id=$1 ORDER BY corte DESC,version_id DESC,grupo_id
                """, cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            List<LineaCompra> result = [];
            await using var row = await cmd.ExecuteReaderAsync(token);
            while (await row.ReadAsync(token))
                result.Add(new(row.GetInt64(0), row.GetInt64(1), row.GetInt64(2), row.GetInt64(3), row.GetInt64(4),
                    row.GetFieldValue<DateTimeOffset>(5), row.GetInt64(6), row.GetInt16(7), row.GetString(8),
                    row.GetString(9), row.GetString(10), row.GetString(11), row.GetString(12), row.GetString(13),
                    row.IsDBNull(14), row.IsDBNull(14) ? null : row.GetString(14), row.GetInt32(15),
                    row.GetFieldValue<long[]>(16), row.GetInt16(17))
                {
                    Contexto = new(row.IsDBNull(18) ? null : row.GetString(18),
                        row.GetFieldValue<DateOnly>(19), row.GetFieldValue<DateOnly>(20))
                });
            return result.ToArray();
        }, ct);

    public Task<ProcesoCompra> IniciarAsync(SesionAutorizada actor, IniciarCompra solicitud, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("SELECT pacc.iniciar_compra($1,$2,$3,$4,$5,$6,$7)", cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            cmd.Parameters.AddWithValue(solicitud.VersionId);
            cmd.Parameters.AddWithValue(solicitud.GrupoId);
            cmd.Parameters.AddWithValue(solicitud.RevisionEsperada);
            cmd.Parameters.AddWithValue(solicitud.Modalidad);
            cmd.Parameters.AddWithValue(solicitud.ReferenciaOperacion);
            long id;
            try
            {
                id = (long)(await cmd.ExecuteScalarAsync(token))!;
            }
            catch (PostgresException ex)
            {
                throw ex.SqlState switch
                {
                    "P0002" => new FalloOperacion(404),
                    "PH001" => new FalloOperacion(409, "CONFLICTO_IDEMPOTENCIA"),
                    "PH003" => new FalloOperacion(409, "REVISION_OBSOLETA"),
                    "PC601" => new FalloOperacion(409, "VERSION_NO_VIGENTE"),
                    "PC602" => new FalloOperacion(409, "PROCESO_ACTIVO"),
                    "PC603" => new FalloOperacion(409, "ORIGEN_INDETERMINADO"),
                    "PC604" => new FalloOperacion(422, "MODALIDAD_NO_VIGENTE", "modalidad", "Seleccione una modalidad vigente."),
                    "PC605" => new FalloOperacion(503, "EXPEDIENTE_NO_DISPONIBLE"),
                    _ => ex
                };
            }
            return await Leer(cn, tx, actor, id, null, token);
        }, ct);

    public Task<ProcesoCompra> ConsultarAsync(SesionAutorizada actor, long? procesoId, Guid? referencia, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await Autorizar(cn, tx, actor, token);
            return await Leer(cn, tx, actor, procesoId, referencia, token);
        }, ct);

    private static async Task<ProcesoCompra> Leer(NpgsqlConnection cn, NpgsqlTransaction tx, SesionAutorizada actor,
        long? id, Guid? referencia, CancellationToken ct)
    {
        var fichas = await Fichas(cn, tx, actor, id, referencia, null, ct);
        return fichas.Length == 0 ? throw new FalloOperacion(404) : fichas[0].Proceso;
    }

    public Task<FichaCompra[]> ListarAsync(SesionAutorizada actor, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await Autorizar(cn, tx, actor, token);
            return await Fichas(cn, tx, actor, null, null, null, token);
        }, ct);

    public Task<FichaCompra> SolicitudAsync(SesionAutorizada actor, long id, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await Autorizar(cn, tx, actor, token);
            return await Solicitud(cn, tx, actor, id, token);
        }, ct);

    public Task<FichaCompra> GenerarAsync(SesionAutorizada actor, long procesoId, GenerarSolicitud datos, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("SELECT pacc.generar_solicitud($1,$2,$3,$4,$5)", cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            cmd.Parameters.AddWithValue(procesoId);
            cmd.Parameters.AddWithValue(datos.RevisionEsperada);
            cmd.Parameters.AddWithValue(datos.ReferenciaOperacion);
            long id;
            try
            {
                id = (long)(await cmd.ExecuteScalarAsync(token))!;
            }
            catch (PostgresException ex)
            {
                throw ex.SqlState switch
                {
                    "P0002" => new FalloOperacion(404),
                    "PH001" => new FalloOperacion(409, "CONFLICTO_IDEMPOTENCIA"),
                    "PH003" => new FalloOperacion(409, "REVISION_OBSOLETA"),
                    "PC606" => new FalloOperacion(409, "SOLICITUD_EXISTENTE"),
                    "PC607" => new FalloOperacion(409, "PROCESO_NO_ELEGIBLE"),
                    _ => ex
                };
            }
            return await Solicitud(cn, tx, actor, id, token);
        }, ct);

    private static async Task<FichaCompra> Solicitud(NpgsqlConnection cn, NpgsqlTransaction tx, SesionAutorizada actor,
        long id, CancellationToken ct)
    {
        var fichas = await Fichas(cn, tx, actor, null, null, id, ct);
        return fichas.Length == 0 ? throw new FalloOperacion(404) : fichas[0];
    }

    private static async Task<FichaCompra[]> Fichas(NpgsqlConnection cn, NpgsqlTransaction tx, SesionAutorizada actor,
        long? id, Guid? referencia, long? solicitud, CancellationToken ct)
    {
        await using var cmd = new NpgsqlCommand("""
            SELECT p.proceso_id,'PC-'||p.proceso_id::text,x.expediente_id,p.ejercicio_id,p.periodo_id,
                p.version_id,p.grupo_id,p.revision,p.estado,p.modalidad,g.moneda,g.importe::text,p.operacion,p.creado,
                s.solicitud_id,'SC-'||s.solicitud_id::text,s.operacion,s.creada,e.anio
            FROM pacc.proceso_compra p JOIN pacc.expediente x USING (tenant_id,proceso_id)
            JOIN pacc.grupo_plan g USING (tenant_id,version_id,grupo_id)
            LEFT JOIN pacc.solicitud_compra s USING (tenant_id,proceso_id,expediente_id)
            JOIN pacc.ejercicio e ON (e.tenant_id,e.ejercicio_id)=(p.tenant_id,p.ejercicio_id)
            WHERE p.tenant_id=$1 AND ($2 IS NULL OR p.proceso_id=$2)
                AND ($3 IS NULL OR (p.operacion=$3 AND p.sujeto=$4))
                AND ($5 IS NULL OR s.solicitud_id=$5)
            ORDER BY p.proceso_id DESC
            """, cn, tx);
        cmd.Parameters.AddWithValue(actor.TenantId);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)id ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Uuid, (object?)referencia ?? DBNull.Value);
        cmd.Parameters.AddWithValue(actor.Sujeto);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)solicitud ?? DBNull.Value);
        await using var row = await cmd.ExecuteReaderAsync(ct);
        List<FichaCompra> result = [];
        while (await row.ReadAsync(ct))
        {
            var proceso = new ProcesoCompra(row.GetInt64(0), row.GetString(1), row.GetInt64(2), row.GetInt64(3), row.GetInt64(4),
                row.GetInt64(5), row.GetInt64(6), row.GetInt64(7), row.GetString(8), row.GetString(9),
                row.GetString(10), row.GetString(11), row.GetGuid(12), row.GetFieldValue<DateTimeOffset>(13), row.GetInt16(18));
            result.Add(new(proceso, row.IsDBNull(14) ? null :
                new(row.GetInt64(14), row.GetString(15), row.GetGuid(16), row.GetFieldValue<DateTimeOffset>(17))));
        }
        return result.ToArray();
    }
}
