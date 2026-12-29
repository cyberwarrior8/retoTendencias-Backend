using System.Text.Json;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Consolidaciones(BaseInstitucional db) : IConsolidaciones
{
    public Task<ElegibilidadPlan> ElegibilidadAsync(long tenant, long periodo, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT p.ejercicio_id,p.revision,pacc.estado_periodo(p.estado,p.desde,p.hasta,statement_timestamp()),e.moneda,r.requerimiento_id,r.departamento_id,
                    h.revision,h.estado,h.numero_lineas,
                    CASE WHEN h.estado='aprobado_presupuesto' THEN (
                        SELECT sum(l.importe_anual)::text FROM pacc.linea_requerimiento l
                        WHERE (l.tenant_id,l.ejercicio_id,l.requerimiento_id,l.revision)
                            =(p.tenant_id,p.ejercicio_id,r.requerimiento_id,h.revision)
                    ) END,d.codigo || ' - ' || d.nombre
                FROM pacc.periodo p JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
                LEFT JOIN pacc.requerimiento r USING (tenant_id,ejercicio_id,periodo_id)
                LEFT JOIN pacc.organizacion d ON d.tenant_id=r.tenant_id AND d.nodo_id=r.departamento_id AND d.tipo='departamento'
                LEFT JOIN LATERAL (
                    SELECT v.revision,v.estado,v.numero_lineas FROM pacc.revision_requerimiento v
                    WHERE (v.tenant_id,v.ejercicio_id,v.requerimiento_id)
                        =(r.tenant_id,r.ejercicio_id,r.requerimiento_id)
                    ORDER BY v.revision DESC LIMIT 1
                ) h ON true
                WHERE p.periodo_id=$1 ORDER BY r.departamento_id,r.requerimiento_id
                """, c, tx);
            cmd.Parameters.AddWithValue(periodo);
            await using var rows = await cmd.ExecuteReaderAsync(token);
            if (!await rows.ReadAsync(token))
                throw new FalloOperacion(404);
            var resultado = new ElegibilidadPlan(rows.GetInt64(0), periodo, rows.GetInt64(1),
                rows.GetString(2), rows.GetString(3), []);
            List<CandidatoPlan> solicitudes = [];
            do
            {
                if (!rows.IsDBNull(6))
                    solicitudes.Add(new CandidatoPlan(rows.GetString(4), rows.GetInt64(5), rows.GetInt64(6),
                        rows.GetString(7), rows.GetInt32(8), !rows.IsDBNull(9), rows.IsDBNull(9) ? null : rows.GetString(9))
                    { Departamento = rows.IsDBNull(10) ? null : rows.GetString(10) });
            }
            while (await rows.ReadAsync(token));
            return resultado with { Requerimientos = solicitudes.ToArray() };
        }, ct);

    public async Task<ResultadoConsolidacion> GenerarAsync(long tenant, string sujeto, long periodo,
        GenerarConsolidacion datos, CancellationToken ct)
    {
        // Si el proceso pierde la conexión durante el cálculo, el UUID ya se puede consultar.
        await db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand(
                "SELECT pacc.iniciar_consolidacion($1,$2,$3,$4,$5,$6,$7)", c, tx);
            cmd.Parameters.AddWithValue(tenant);
            cmd.Parameters.AddWithValue(sujeto);
            cmd.Parameters.AddWithValue(datos.EjercicioId);
            cmd.Parameters.AddWithValue(periodo);
            cmd.Parameters.AddWithValue(datos.RevisionEsperada);
            cmd.Parameters.AddWithValue(datos.ReferenciaOperacion);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)datos.Motivo ?? DBNull.Value);
            try
            {
                return await cmd.ExecuteNonQueryAsync(token);
            }
            catch (PostgresException ex) when (ex.SqlState == "P0002")
            {
                throw new FalloOperacion(404);
            }
            catch (PostgresException ex) when (ex.SqlState == "PH001")
            {
                throw new FalloOperacion(409, "CONFLICTO_IDEMPOTENCIA", "referenciaOperacion",
                    "La referencia corresponde a otra operación.");
            }
        }, ct);

        return await db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("SELECT pacc.consolidar($1,$2,$3)", c, tx);
            cmd.Parameters.AddWithValue(tenant);
            cmd.Parameters.AddWithValue(sujeto);
            cmd.Parameters.AddWithValue(datos.ReferenciaOperacion);
            await cmd.ExecuteNonQueryAsync(token);
            return await Intento(c, tx, sujeto, periodo, datos.ReferenciaOperacion, token);
        }, ct);
    }

    public Task<ResultadoConsolidacion> ConsultarAsync(long tenant, string sujeto, long periodo, Guid referencia,
        CancellationToken ct) =>
        db.EjecutarAsync(tenant, (c, tx, token) => Intento(c, tx, sujeto, periodo, referencia, token), ct);

    public Task<VersionPlan> VersionAsync(long tenant, long periodo, long version, CancellationToken ct) =>
        db.EjecutarAsync(tenant, (c, tx, token) => LeerVersion(c, tx, periodo, version, token), ct);

    private static async Task<ResultadoConsolidacion> Intento(NpgsqlConnection c, NpgsqlTransaction tx,
        string sujeto, long periodo, Guid referencia, CancellationToken token)
    {
        await using var cmd = new NpgsqlCommand("""
            SELECT ejercicio_id,revision_periodo,iniciada,error,version_id,
                CASE WHEN version_id IS NOT NULL THEN 'consolidado'
                     WHEN error IS NOT NULL THEN 'fallido'
                     WHEN pg_try_advisory_xact_lock_shared(
                        hashtextextended('plan:'||tenant_id::text||':'||operacion::text,0))
                        THEN 'sin_confirmar'
                     ELSE 'en_proceso' END
            FROM pacc.consolidacion WHERE sujeto=$1 AND periodo_id=$2 AND operacion=$3
            """, c, tx);
        cmd.Parameters.AddWithValue(sujeto);
        cmd.Parameters.AddWithValue(periodo);
        cmd.Parameters.AddWithValue(referencia);
        await using var row = await cmd.ExecuteReaderAsync(token);
        if (!await row.ReadAsync(token))
            throw new FalloOperacion(404);
        var intento = new ResultadoConsolidacion(row.GetInt64(0), periodo, row.GetInt64(1), referencia,
            row.GetFieldValue<DateTimeOffset>(2), row.GetString(5), row.IsDBNull(3) ? null : row.GetString(3), null);
        if (row.IsDBNull(4))
            return intento;
        var id = row.GetInt64(4);
        await row.CloseAsync();
        return intento with { Version = await LeerVersion(c, tx, periodo, id, token) };
    }

    internal static async Task<VersionPlan> LeerVersion(NpgsqlConnection c, NpgsqlTransaction tx,
        long periodo, long id, CancellationToken token)
    {
        await using var cmd = new NpgsqlCommand("""
            WITH RECURSIVE cadena AS (
                SELECT tenant_id,version_id,recuperada_de FROM pacc.version_plan
                WHERE periodo_id=$1 AND version_id=$2
                UNION ALL
                SELECT v.tenant_id,v.version_id,v.recuperada_de
                FROM cadena c JOIN pacc.version_plan v ON v.tenant_id=c.tenant_id AND v.version_id=c.recuperada_de
            )
            SELECT v.tenant_id,v.ejercicio_id,v.operacion,v.corte,v.creada,v.criterios,v.recuperada_de,
                e.moneda,v.total::text,coalesce((
                    SELECT jsonb_agg(x.dato || jsonb_build_object('departamentoId',r.departamento_id,
                        'departamento',d.codigo || ' - ' || d.nombre) ORDER BY x.posicion)
                    FROM jsonb_array_elements(v.exclusiones) WITH ORDINALITY AS x(dato,posicion)
                    LEFT JOIN pacc.requerimiento r ON (r.tenant_id,r.ejercicio_id,r.periodo_id,r.requerimiento_id)
                        =(v.tenant_id,v.ejercicio_id,v.periodo_id,x.dato->>'requerimiento')
                    LEFT JOIN pacc.organizacion d ON d.tenant_id=r.tenant_id AND d.nodo_id=r.departamento_id AND d.tipo='departamento'
                ),'[]'::jsonb),coalesce((
                    SELECT i.duplicados FROM cadena c JOIN pacc.consolidacion i USING (tenant_id,version_id)
                    WHERE c.recuperada_de IS NULL
                ),'[]'::jsonb)
            FROM pacc.version_plan v JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
            WHERE v.periodo_id=$1 AND v.version_id=$2
            """, c, tx);
        cmd.Parameters.AddWithValue(periodo);
        cmd.Parameters.AddWithValue(id);
        await using var row = await cmd.ExecuteReaderAsync(token);
        if (!await row.ReadAsync(token))
            throw new FalloOperacion(404);
        var version = new VersionPlan(id, row.GetInt64(0), row.GetInt64(1), periodo, row.GetGuid(2),
            row.GetFieldValue<DateTimeOffset>(3), row.GetFieldValue<DateTimeOffset>(4), row.GetString(5),
            row.IsDBNull(6) ? null : row.GetInt64(6), row.GetString(7), row.GetString(8), [],
            JsonSerializer.Deserialize<ExclusionPlan[]>(row.GetString(9), JsonSerializerOptions.Web)!,
            JsonSerializer.Deserialize<DuplicadoPlan[]>(row.GetString(10), JsonSerializerOptions.Web)!);
        await row.CloseAsync();

        await using var detalle = new NpgsqlCommand("""
            SELECT g.grupo_id,g.departamento_id,g.codigo_unspsc,g.rubro,g.trimestre,
                g.codigo_unidad,g.codigo_auxiliar,g.moneda,g.importe::text,
                o.requerimiento_id,o.linea_id,o.revision,o.codigo_insumo,o.revision_insumo,
                o.proyecto_id,o.fuente_id,o.cantidad::text,o.precio_unitario::text,o.importe::text,
                d.codigo || ' - ' || d.nombre,pr.codigo || ' - ' || pr.nombre,f.codigo || ' - ' || f.nombre,
                i.nombre_insumo,u.nombre,a.nombre,m.nombre
            FROM pacc.grupo_plan g JOIN pacc.procedencia_plan o USING (tenant_id,version_id,grupo_id)
            LEFT JOIN pacc.organizacion d ON d.tenant_id=g.tenant_id AND d.nodo_id=g.departamento_id AND d.tipo='departamento'
            LEFT JOIN pacc.proyecto pr ON (pr.tenant_id,pr.ejercicio_id,pr.proyecto_id)=(o.tenant_id,o.ejercicio_id,o.proyecto_id)
            LEFT JOIN pacc.fuente f ON (f.tenant_id,f.ejercicio_id,f.fuente_id)=(o.tenant_id,o.ejercicio_id,o.fuente_id)
            LEFT JOIN pacc.insumo i ON (i.tenant_id,i.codigo_insumo,i.revision)=(o.tenant_id,o.codigo_insumo,o.revision_insumo)
            LEFT JOIN pacc.unspsc u ON (u.tenant_id,u.codigo_unspsc)=(g.tenant_id,g.codigo_unspsc)
            LEFT JOIN pacc.auxiliares_presupuestarios a ON (a.tenant_id,a.codigo_auxiliar)=(g.tenant_id,g.codigo_auxiliar)
            LEFT JOIN pacc.unidades_medida m ON (m.tenant_id,m.codigo_unidad)=(g.tenant_id,g.codigo_unidad)
            WHERE g.periodo_id=$1 AND g.version_id=$2
            ORDER BY g.grupo_id,o.requerimiento_id,o.linea_id
            """, c, tx);
        detalle.Parameters.AddWithValue(periodo);
        detalle.Parameters.AddWithValue(id);
        await using var filas = await detalle.ExecuteReaderAsync(token);
        List<GrupoPlan> grupos = [];
        List<OrigenPlan> origenes = [];
        GrupoPlan? grupo = null;
        while (await filas.ReadAsync(token))
        {
            if (grupo?.GrupoId != filas.GetInt64(0))
            {
                if (grupo is not null)
                    grupos.Add(grupo with { Origenes = origenes.ToArray() });
                origenes.Clear();
                grupo = new GrupoPlan(filas.GetInt64(0), filas.GetInt64(1), filas.GetString(2),
                    filas.GetString(3), filas.GetInt16(4), filas.GetString(5), filas.GetString(6),
                    filas.GetString(7), filas.GetString(8), [])
                {
                    Departamento = filas.IsDBNull(19) ? null : filas.GetString(19),
                    NombreUnspsc = filas.IsDBNull(23) ? null : filas.GetString(23),
                    NombreAuxiliar = filas.IsDBNull(24) ? null : filas.GetString(24),
                    NombreUnidad = filas.IsDBNull(25) ? null : filas.GetString(25)
                };
            }
            origenes.Add(new OrigenPlan(filas.GetString(9), filas.GetGuid(10), filas.GetInt64(11), grupo.Trimestre,
                filas.GetString(12), filas.GetInt64(13), filas.IsDBNull(14) ? null : filas.GetInt64(14),
                filas.IsDBNull(15) ? null : filas.GetInt64(15), filas.GetString(16), filas.GetString(17), filas.GetString(18))
            {
                Proyecto = filas.IsDBNull(20) ? null : filas.GetString(20),
                Fuente = filas.IsDBNull(21) ? null : filas.GetString(21),
                NombreInsumo = filas.IsDBNull(22) ? null : filas.GetString(22)
            });
        }
        if (grupo is not null)
            grupos.Add(grupo with { Origenes = origenes.ToArray() });
        return version with { Grupos = grupos.ToArray() };
    }
}
