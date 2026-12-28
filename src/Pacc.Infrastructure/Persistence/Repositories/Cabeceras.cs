using System.Globalization;
using System.Text.Json;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Cabeceras(BaseInstitucional db) : ICabeceras
{
    private static readonly JsonSerializerOptions Nombres = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };

    public Task<OpcionesCabecera> OpcionesAsync(long tenant, long departamento, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (cn, tx, token) =>
        {
            // Una instantánea para todos los selectores. Cada opción incluye la clave de su ámbito padre.
            await using var cmd = new NpgsqlCommand("""
                WITH abiertos AS MATERIALIZED (
                    SELECT periodo_id,ejercicio_id,e.anio,e.moneda,desde,hasta
                    FROM pacc.periodo p JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
                    WHERE p.tenant_id=$1 AND pacc.estado_periodo(p.estado,p.desde,p.hasta,statement_timestamp())='abierto'
                ), departamento AS (
                    SELECT nodo_id AS departamento_id,codigo,nombre FROM pacc.organizacion
                    WHERE tenant_id=$1 AND nodo_id=$2 AND tipo='departamento' AND activa
                )
                SELECT (SELECT jsonb_agg(p ORDER BY desde,periodo_id) FROM abiertos p),
                       (SELECT jsonb_agg(d) FROM departamento d),
                       (SELECT jsonb_agg(x ORDER BY codigo) FROM (
                           SELECT proyecto_id,ejercicio_id,codigo,nombre FROM pacc.proyecto p
                           WHERE tenant_id=$1 AND activo AND ejercicio_id IN (SELECT ejercicio_id FROM abiertos)
                             AND EXISTS (SELECT FROM pacc.techo t WHERE t.tenant_id=p.tenant_id
                                 AND t.ejercicio_id=p.ejercicio_id AND t.proyecto_id=p.proyecto_id
                                 AND t.departamento_id=$2 AND t.nivel='PARTICIPACION' AND t.monto>0)
                       ) x),
                       (SELECT jsonb_agg(x ORDER BY codigo) FROM (
                           SELECT fuente_id,ejercicio_id,codigo,nombre FROM pacc.fuente
                           WHERE tenant_id=$1 AND activo AND ejercicio_id IN (SELECT ejercicio_id FROM abiertos)
                       ) x),
                       (SELECT jsonb_agg(x ORDER BY codigo) FROM (
                           SELECT a.nodo_id AS area_id,u.padre_id AS departamento_id,a.codigo,a.nombre
                           FROM pacc.organizacion a JOIN pacc.organizacion u
                             ON (u.tenant_id,u.nodo_id)=(a.tenant_id,a.padre_id)
                           JOIN departamento d ON d.departamento_id=u.padre_id
                           WHERE a.tenant_id=$1 AND a.tipo='area' AND a.activa AND u.activa
                       ) x),
                       (SELECT jsonb_agg(x ORDER BY nombre,responsable_id) FROM (
                           SELECT usuario_id AS responsable_id,departamento_id,u.nombre FROM pacc.usuario u
                           JOIN departamento USING (departamento_id)
                           WHERE u.tenant_id=$1 AND estado='activo' AND pendiente IS NULL
                       ) x)
                """, cn, tx);
            cmd.Parameters.AddWithValue(tenant);
            cmd.Parameters.AddWithValue(departamento);
            await using var row = await cmd.ExecuteReaderAsync(token);
            await row.ReadAsync(token);
            T[] Lista<T>(int i) => row.IsDBNull(i) ? [] : JsonSerializer.Deserialize<T[]>(row.GetString(i), Nombres)!;
            return new OpcionesCabecera(Lista<PeriodoCaptura>(0), Lista<DepartamentoCaptura>(1), Lista<ProyectoCaptura>(2),
                Lista<FuenteCaptura>(3), Lista<AreaCaptura>(4), Lista<ResponsableCaptura>(5));
        }, ct);

    public Task<CabeceraBorrador[]> LeerAsync(SesionAutorizada actor, long? periodo, string? id, Guid? referencia,
        CancellationToken ct) => db.EjecutarAsync(actor.TenantId, (cn, tx, token) =>
            Leer(cn, tx, actor, periodo, id, referencia, token), ct);

    private static async Task<CabeceraBorrador[]> Leer(NpgsqlConnection cn, NpgsqlTransaction tx,
        SesionAutorizada actor, long? periodo, string? id, Guid? referencia, CancellationToken ct)
    {
        // Para recuperar una operación se devuelve su revisión exacta. En los demás casos se
        // filtra el estado después de seleccionar la última revisión, sin resucitar borradores.
        await using var cmd = new NpgsqlCommand("""
            SELECT r.requerimiento_id,v.revision,v.estado,r.ejercicio_id,e.anio,e.moneda,r.periodo_id,
                r.departamento_id,v.proyecto_id,v.fuente_id,v.area_id,v.responsable_id,v.numero_lineas,
                (SELECT coalesce(sum(l.importe_anual),0) FROM pacc.linea_requerimiento l
                 WHERE (l.tenant_id,l.ejercicio_id,l.requerimiento_id,l.revision)
                     =(r.tenant_id,r.ejercicio_id,r.requerimiento_id,v.revision)),
                pacc.estado_periodo(p.estado,p.desde,p.hasta,statement_timestamp()),
                d.codigo || ' - ' || d.nombre,p.desde,p.hasta,pr.codigo || ' - ' || pr.nombre,
                f.codigo || ' - ' || f.nombre,a.codigo || ' - ' || a.nombre,u.nombre
            FROM pacc.requerimiento r JOIN pacc.ejercicio e USING(tenant_id,ejercicio_id)
            JOIN pacc.periodo p ON (p.tenant_id,p.ejercicio_id,p.periodo_id)=(r.tenant_id,r.ejercicio_id,r.periodo_id)
            LEFT JOIN pacc.operacion_cabecera o ON o.tenant_id=r.tenant_id AND o.sujeto=$1
                AND o.referencia=$2 AND o.requerimiento_id=r.requerimiento_id
            JOIN LATERAL (
                SELECT * FROM pacc.revision_requerimiento x
                WHERE (x.tenant_id,x.ejercicio_id,x.requerimiento_id)=(r.tenant_id,r.ejercicio_id,r.requerimiento_id)
                    AND ($2 IS NULL OR x.revision=o.revision)
                ORDER BY revision DESC LIMIT 1
            ) v ON true
            LEFT JOIN pacc.organizacion d ON d.tenant_id=r.tenant_id AND d.nodo_id=r.departamento_id AND d.tipo='departamento'
            LEFT JOIN pacc.proyecto pr ON (pr.tenant_id,pr.ejercicio_id,pr.proyecto_id)=(r.tenant_id,r.ejercicio_id,v.proyecto_id)
            LEFT JOIN pacc.fuente f ON (f.tenant_id,f.ejercicio_id,f.fuente_id)=(r.tenant_id,r.ejercicio_id,v.fuente_id)
            LEFT JOIN pacc.organizacion a ON a.tenant_id=r.tenant_id AND a.nodo_id=v.area_id AND a.tipo='area'
            LEFT JOIN pacc.usuario u ON (u.tenant_id,u.departamento_id,u.usuario_id)=(r.tenant_id,r.departamento_id,v.responsable_id)
            WHERE r.tenant_id=$3 AND ($4 IS NULL OR r.departamento_id=$4) AND ($5 IS NULL OR r.periodo_id=$5)
                AND ($6 IS NULL OR r.requerimiento_id=$6) AND (v.estado='borrador'
                    OR ($7 AND ($6 IS NOT NULL OR $2 IS NOT NULL) AND v.estado IN ('observado','corregido')
                        AND pacc.sujeto_unico(r.tenant_id,$1)))
            ORDER BY v.instante DESC,r.requerimiento_id
            """, cn, tx);
        cmd.Parameters.AddWithValue(actor.Sujeto);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Uuid, (object?)referencia ?? DBNull.Value);
        cmd.Parameters.AddWithValue(actor.TenantId);
        Id(cmd, actor.DepartamentoId);
        Id(cmd, periodo);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)id ?? DBNull.Value);
        cmd.Parameters.AddWithValue(actor.Rol == "planificador" && actor.DepartamentoId is > 0);
        await using var rows = await cmd.ExecuteReaderAsync(ct);
        List<CabeceraBorrador> borradores = [];
        long? Nullable(int i) => rows.IsDBNull(i) ? null : rows.GetInt64(i);
        string? Texto(int i) => rows.IsDBNull(i) ? null : rows.GetString(i);
        while (await rows.ReadAsync(ct))
            borradores.Add(new(rows.GetString(0), rows.GetInt64(1), rows.GetString(2), rows.GetInt64(3),
                rows.GetInt16(4), rows.GetString(5), rows.GetInt64(6), rows.GetInt64(7), Nullable(8), Nullable(9),
                Nullable(10), Nullable(11), rows.GetInt32(12), rows.GetDecimal(13).ToString("F2", CultureInfo.InvariantCulture),
                rows.GetString(14))
            {
                Contexto = new(Texto(15), rows.GetFieldValue<DateOnly>(16), rows.GetFieldValue<DateOnly>(17)),
                Proyecto = Texto(18),
                Fuente = Texto(19),
                Area = Texto(20),
                Responsable = Texto(21)
            });
        return borradores.ToArray();
    }

    public Task<CabeceraBorrador> GuardarAsync(SesionAutorizada actor, string? id, DatosCabecera datos, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand(
                "SELECT pacc.guardar_cabecera($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)", cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            Id(cmd, actor.DepartamentoId);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)id ?? DBNull.Value);
            Id(cmd, datos.RevisionEsperada);
            cmd.Parameters.AddWithValue(datos.ReferenciaOperacion);
            cmd.Parameters.AddWithValue(datos.EjercicioId);
            cmd.Parameters.AddWithValue(datos.Anio);
            cmd.Parameters.AddWithValue(datos.PeriodoId);
            Id(cmd, datos.ProyectoId);
            Id(cmd, datos.FuenteId);
            Id(cmd, datos.AreaId);
            Id(cmd, datos.ResponsableId);
            try
            {
                await cmd.ExecuteNonQueryAsync(token);
                return (await Leer(cn, tx, actor, null, id, datos.ReferenciaOperacion, token)).Single();
            }
            catch (PostgresException ex)
            {
                throw Fallo(ex);
            }
        }, ct);

    internal static Exception Fallo(PostgresException ex) => ex.SqlState switch
    {
        "P0002" => new FalloOperacion(404),
        "PP003" => new FalloOperacion(409, "PERIODO_NO_DISPONIBLE", "periodoId",
            "Solo se admite captura en un periodo abierto y dentro de sus fechas."),
        "PH001" => new FalloOperacion(409, "CONFLICTO_IDEMPOTENCIA", "referenciaOperacion",
            "Esta referencia ya identifica otra solicitud."),
        "PH002" => new FalloOperacion(422, "REFERENCIA_NO_DISPONIBLE", ex.ColumnName,
            "Revise la vigencia, el ejercicio y el ámbito del dato."),
        "PH003" => new FalloOperacion(409, "REVISION_OBSOLETA", "revisionEsperada",
            "La revisión cambió. Consulte la última antes de continuar."),
        "PH004" => new FalloOperacion(409, "ESTADO_NO_EDITABLE", detalle: "El estado actual no permite editar este requerimiento."),
        _ => ex
    };

    private static void Id(NpgsqlCommand cmd, long? id) =>
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)id ?? DBNull.Value);
}
