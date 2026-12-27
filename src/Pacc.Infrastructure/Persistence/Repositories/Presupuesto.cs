using System.Globalization;
using System.Text.Json;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Budget.Contracts;
using Pacc.Application.Budget.Ports;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Presupuesto(BaseInstitucional db) : IPresupuesto
{
    public Task<AmbitosPresupuestarios> AmbitosAsync(SesionAutorizada actor, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (conn, tx, token) =>
        {
            List<EjercicioPresupuestario> ejercicios = [];
            await using (var cmd = new NpgsqlCommand("""
                SELECT e.ejercicio_id,e.anio,e.moneda,c.ejercicio_id IS NOT NULL
                FROM pacc.ejercicio e LEFT JOIN pacc.contexto c USING (tenant_id,ejercicio_id)
                ORDER BY e.anio DESC
                """, conn, tx))
            await using (var rows = await cmd.ExecuteReaderAsync(token))
                while (await rows.ReadAsync(token))
                    ejercicios.Add(new(rows.GetInt64(0), rows.GetInt16(1), rows.GetString(2), rows.GetBoolean(3)));

            List<DepartamentoPresupuestario> departamentos = [];
            await using var d = new NpgsqlCommand("""
                SELECT nodo_id,codigo,nombre FROM pacc.organizacion
                WHERE tipo='departamento' AND activa AND ($1 IS NULL OR nodo_id=$1) ORDER BY codigo
                """, conn, tx);
            AgregarId(d, actor.DepartamentoId);
            await using var items = await d.ExecuteReaderAsync(token);
            while (await items.ReadAsync(token))
                departamentos.Add(new(items.GetInt64(0), items.GetString(1), items.GetString(2)));
            return new AmbitosPresupuestarios(ejercicios.ToArray(), departamentos.ToArray());
        }, ct);

    private static readonly JsonSerializerOptions Nombres = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };

    // Una sola instantánea para evitar mezclar una combinación con padres ya sustituidos.
    public Task<CatalogoPresupuestario> CatalogoAsync(SesionAutorizada actor, long ejercicio, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (conn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT e.moneda,
                    (SELECT jsonb_agg(c ORDER BY tipo,codigo,id) FROM (
                        SELECT id,tipo,codigo,nombre,padre_id FROM pacc.clasificadores WHERE ejercicio_id=$1
                    ) c),
                    (SELECT jsonb_agg(a ORDER BY codigo) FROM (
                        SELECT codigo_auxiliar AS codigo,nombre FROM pacc.auxiliares_presupuestarios WHERE activo
                    ) a),
                    (SELECT jsonb_agg(b ORDER BY clasificacion_id) FROM (
                        SELECT clasificacion_id,partida_id,c.codigo_auxiliar,actividad_id,proyecto_id,
                               fondo_id,fuente_id,financiador_id FROM pacc.clasificacion_presupuestaria c
                        JOIN pacc.detalle_clasificacion d USING (tenant_id,ejercicio_id,clasificacion_id)
                        WHERE c.ejercicio_id=$1 AND d.vigente
                    ) b)
                FROM pacc.ejercicio e WHERE e.ejercicio_id=$1
                """, conn, tx);
            cmd.Parameters.AddWithValue(ejercicio);
            await using var rows = await cmd.ExecuteReaderAsync(token);
            if (!await rows.ReadAsync(token))
                throw new FalloOperacion(404);
            T[] Lista<T>(int index) =>
                rows.IsDBNull(index) ? [] : JsonSerializer.Deserialize<T[]>(rows.GetString(index), Nombres)!;
            return new CatalogoPresupuestario(ejercicio, rows.GetString(0), Lista<Clasificador>(1),
                Lista<AuxiliarPresupuestario>(2), Lista<Clasificacion>(3));
        }, ct);

    public Task<Clasificador> GuardarClasificadorAsync(SesionAutorizada actor, long ejercicio, string tipo, long? id,
        DatosClasificador datos, CancellationToken ct) =>
        Guardar(actor, ejercicio, null, async (conn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("SELECT pacc.guardar_clasificador($1,$2,$3,$4,$5,$6,$7)", conn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(ejercicio);
            cmd.Parameters.AddWithValue(tipo);
            AgregarId(cmd, id);
            cmd.Parameters.AddWithValue(datos.Codigo);
            cmd.Parameters.AddWithValue(datos.Nombre);
            AgregarId(cmd, datos.PadreId);
            var nuevo = (long)(await cmd.ExecuteScalarAsync(token))!;
            return new Clasificador(nuevo, tipo, datos.Codigo, datos.Nombre, datos.PadreId);
        }, ct);

    public Task<Clasificacion> GuardarClasificacionAsync(SesionAutorizada actor, long ejercicio, long? id,
        DatosClasificacion datos, CancellationToken ct) =>
        Guardar(actor, ejercicio, null, async (conn, tx, token) =>
        {
            if (id.HasValue)
            {
                await using var cerrar = new NpgsqlCommand("""
                    SELECT activo FROM pacc.clasificacion_presupuestaria
                    WHERE ejercicio_id=$1 AND clasificacion_id=$2 FOR UPDATE
                    """, conn, tx);
                cerrar.Parameters.AddWithValue(ejercicio);
                cerrar.Parameters.AddWithValue(id.Value);
                var activa = await cerrar.ExecuteScalarAsync(token);
                if (activa is null) throw new FalloOperacion(404);
                if (activa is false) throw new FalloOperacion(409);
                cerrar.CommandText = """
                    UPDATE pacc.clasificacion_presupuestaria SET activo=false
                    WHERE ejercicio_id=$1 AND clasificacion_id=$2
                    """;
                await cerrar.ExecuteNonQueryAsync(token);
            }
            await using var cmd = new NpgsqlCommand("""
                INSERT INTO pacc.clasificacion_presupuestaria (tenant_id,ejercicio_id,partida_id,codigo_auxiliar,
                    actividad_id,proyecto_id,fondo_id,fuente_id,financiador_id)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) RETURNING clasificacion_id
                """, conn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(ejercicio);
            cmd.Parameters.AddWithValue(datos.PartidaId);
            cmd.Parameters.AddWithValue(datos.CodigoAuxiliar);
            cmd.Parameters.AddWithValue(datos.ActividadId);
            AgregarId(cmd, datos.ProyectoId);
            cmd.Parameters.AddWithValue(datos.FondoId);
            cmd.Parameters.AddWithValue(datos.FuenteId);
            cmd.Parameters.AddWithValue(datos.FinanciadorId);
            var nuevo = (long)(await cmd.ExecuteScalarAsync(token))!;
            return new Clasificacion(nuevo, datos.PartidaId, datos.CodigoAuxiliar, datos.ActividadId, datos.ProyectoId,
                datos.FondoId, datos.FuenteId, datos.FinanciadorId);
        }, ct);

    private const string Columnas = """
        ejercicio_id,moneda,nivel,departamento_id,proyecto_id,fuente_id,techo_id,revision,monto,disponible,
        CASE WHEN monto=0 THEN 'CERO' WHEN disponible=0 THEN 'AGOTADO' ELSE 'DISPONIBLE' END
        """;

    public Task<Techo[]> ListarAsync(SesionAutorizada actor, long ejercicio, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (conn, tx, token) =>
        {
            await Moneda(conn, tx, ejercicio, token);
            await using var cmd = new NpgsqlCommand($"""
                SELECT {Columnas}, CASE WHEN $2 IS NULL THEN (
                    SELECT nullif(sum(r.total),0) FROM pacc.reservas_sin_participacion r
                    WHERE r.tenant_id=t.tenant_id AND r.ejercicio_id=t.ejercicio_id AND r.moneda=t.moneda AND
                        ((t.nivel='DEPARTAMENTAL' AND r.departamento_id=t.departamento_id)
                         OR (t.nivel='PROYECTO' AND t.fuente_id IS NULL AND t.proyecto_id=r.proyecto_id))
                ) END FROM pacc.techo t
                WHERE ejercicio_id=$1 AND ($2 IS NULL OR departamento_id IS NULL OR departamento_id=$2)
                    AND ($2 IS NULL OR t.proyecto_id IS NULL OR EXISTS (
                        SELECT FROM pacc.techo p WHERE p.tenant_id=t.tenant_id AND p.ejercicio_id=t.ejercicio_id
                        AND p.nivel='PARTICIPACION' AND p.proyecto_id=t.proyecto_id AND p.departamento_id=$2 AND p.monto>0))
                ORDER BY techo_id
                """, conn, tx);
            cmd.Parameters.AddWithValue(ejercicio);
            AgregarId(cmd, actor.DepartamentoId);
            return await LeerTechos(cmd, token);
        }, ct);

    public Task<Techo> CrearAsync(SesionAutorizada actor, long ejercicio, NuevoTecho datos, decimal monto,
        CancellationToken ct) => Guardar(actor, ejercicio, datos.Moneda, async (conn, tx, token) =>
    {
        await using var cmd = new NpgsqlCommand($"""
            INSERT INTO pacc.techo (tenant_id,ejercicio_id,moneda,nivel,departamento_id,proyecto_id,fuente_id,monto,sujeto)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) RETURNING {Columnas}
            """, conn, tx);
        cmd.Parameters.AddWithValue(actor.TenantId);
        cmd.Parameters.AddWithValue(ejercicio);
        cmd.Parameters.AddWithValue(datos.Moneda);
        cmd.Parameters.AddWithValue(datos.Nivel);
        AgregarId(cmd, datos.DepartamentoId);
        AgregarId(cmd, datos.ProyectoId);
        AgregarId(cmd, datos.FuenteId);
        cmd.Parameters.AddWithValue(monto);
        cmd.Parameters.AddWithValue(actor.Sujeto);
        return (await LeerTechos(cmd, token)).Single();
    }, ct);

    public Task<Techo> EditarAsync(SesionAutorizada actor, long ejercicio, long id, CambioTecho datos, decimal monto,
        CancellationToken ct) => Guardar(actor, ejercicio, datos.Moneda, async (conn, tx, token) =>
    {
        await using var cmd = new NpgsqlCommand($"""
            UPDATE pacc.techo SET monto=$1,revision=revision+1,sujeto=$2
            WHERE ejercicio_id=$3 AND techo_id=$4 AND revision=$5 RETURNING {Columnas}
            """, conn, tx);
        cmd.Parameters.AddWithValue(monto);
        cmd.Parameters.AddWithValue(actor.Sujeto);
        cmd.Parameters.AddWithValue(ejercicio);
        cmd.Parameters.AddWithValue(id);
        cmd.Parameters.AddWithValue(datos.RevisionEsperada);
        var guardado = (await LeerTechos(cmd, token)).SingleOrDefault();
        if (guardado is not null)
            return guardado;
        await using var buscar = new NpgsqlCommand("SELECT 1 FROM pacc.techo WHERE ejercicio_id=$1 AND techo_id=$2", conn, tx);
        buscar.Parameters.AddWithValue(ejercicio);
        buscar.Parameters.AddWithValue(id);
        throw new FalloOperacion(await buscar.ExecuteScalarAsync(token) is null ? 404 : 409);
    }, ct);

    public Task<Techo[]> DisponibilidadAsync(SesionAutorizada actor, long ejercicio, long departamento, long? proyecto,
        long? fuente, CancellationToken ct) => db.EjecutarAsync(actor.TenantId, async (conn, tx, token) =>
    {
        var moneda = await Moneda(conn, tx, ejercicio, token);
        await using var cmd = new NpgsqlCommand("""
            SELECT $2,$3,a.nivel,CASE WHEN a.nivel IN ('DEPARTAMENTAL','PARTICIPACION') THEN $4 END,
                CASE WHEN a.nivel IN ('PROYECTO','PARTICIPACION') THEN $5 END,
                CASE WHEN a.ordinality=5 THEN $6 ELSE t.fuente_id END,
                a.techo_id,a.revision,a.monto,a.disponible,a.condicion
            FROM pacc.techos_aplicables($1,$2,$3,$4,$5,$6) WITH ORDINALITY a
            LEFT JOIN pacc.techo t ON t.tenant_id=$1 AND t.ejercicio_id=$2 AND t.techo_id=a.techo_id
            ORDER BY a.ordinality
            """, conn, tx);
        cmd.Parameters.AddWithValue(actor.TenantId);
        cmd.Parameters.AddWithValue(ejercicio);
        cmd.Parameters.AddWithValue(moneda);
        cmd.Parameters.AddWithValue(departamento);
        AgregarId(cmd, proyecto);
        AgregarId(cmd, fuente);
        var niveles = await LeerTechos(cmd, token);
        if (actor.DepartamentoId is not null && proyecto is not null &&
            !niveles.Any(t => t.Nivel == "PARTICIPACION" && t.Monto is not (null or "0.00")))
            throw Referencia();
        return niveles.Length == 0 ? throw Referencia() : niveles;
    }, ct);

    private static async Task<Techo[]> LeerTechos(NpgsqlCommand cmd, CancellationToken ct)
    {
        await using var rows = await cmd.ExecuteReaderAsync(ct);
        long? Id(int i) => rows.IsDBNull(i) ? null : rows.GetInt64(i);
        string? Importe(int i) => rows.IsDBNull(i) ? null : rows.GetDecimal(i).ToString("F2", CultureInfo.InvariantCulture);
        List<Techo> techos = [];
        while (await rows.ReadAsync(ct))
            techos.Add(new(rows.GetInt64(0), rows.GetString(1), rows.GetString(2), Id(3), Id(4), Id(5),
                Id(6), Id(7), Importe(8), Importe(9), rows.GetString(10), rows.FieldCount > 11 ? Importe(11) : null));
        return techos.ToArray();
    }

    private static void AgregarId(NpgsqlCommand cmd, long? id) =>
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)id ?? DBNull.Value);

    private static async Task<string> Moneda(NpgsqlConnection conn, NpgsqlTransaction tx, long ejercicio,
        CancellationToken ct)
    {
        await using var cmd = new NpgsqlCommand("SELECT moneda FROM pacc.ejercicio WHERE ejercicio_id=$1", conn, tx);
        cmd.Parameters.AddWithValue(ejercicio);
        return await cmd.ExecuteScalarAsync(ct) as string ?? throw new FalloOperacion(404);
    }

    private static FalloOperacion Referencia() =>
        new(422, "REFERENCIA_NO_DISPONIBLE", detalle: "Seleccione referencias vigentes de la institución y el ejercicio.");

    private Task<T> Guardar<T>(SesionAutorizada actor, long ejercicio, string? moneda,
        Func<NpgsqlConnection, NpgsqlTransaction, CancellationToken, Task<T>> cambio, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (conn, tx, token) =>
        {
            var divisa = await Moneda(conn, tx, ejercicio, token);
            if (moneda is not null && moneda != divisa)
                throw new FalloOperacion(422, "MONEDA_INCOMPATIBLE", "moneda", "Use la moneda del ejercicio.");
            await using var sujeto = new NpgsqlCommand("SELECT set_config('pacc.sujeto',$1,true)", conn, tx);
            sujeto.Parameters.AddWithValue(actor.Sujeto);
            await sujeto.ExecuteNonQueryAsync(token);
            try
            {
                return await cambio(conn, tx, token);
            }
            catch (PostgresException error)
            {
                throw error.SqlState switch
                {
                    "P0002" => new FalloOperacion(404),
                    "PB001" => new FalloOperacion(409),
                    "PB003" => new FalloOperacion(409, "REPARTO_EXCEDIDO", "monto", error.MessageText),
                    "PB002" => new FalloOperacion(409, "CLASIFICADOR_EN_USO",
                        detalle: "El clasificador mantiene vínculos con niveles inferiores, combinaciones o techos."),
                    "23503" => Referencia(),
                    "23505" => new FalloOperacion(409, "CONFIGURACION_EXISTENTE",
                        detalle: "Esta configuración ya existe en el ejercicio."),
                    "23514" when error.TableName == "techo" => new FalloOperacion(409, "MONTO_RESERVADO",
                        "monto", "El techo debe cubrir las reservas vigentes."),
                    _ => error
                };
            }
        }, ct);
}
