using System.Globalization;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Periodos(BaseInstitucional db) : IPeriodos
{
    public Task<int> MilisegundosHastaMedianocheAsync(long tenant, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT ceil(extract(epoch FROM (
                    ((statement_timestamp() AT TIME ZONE 'America/Santo_Domingo')::date + 1)::timestamp
                    AT TIME ZONE 'America/Santo_Domingo' - statement_timestamp())) * 1000)::int
                """, c, tx);
            return (int)(await cmd.ExecuteScalarAsync(token))!;
        }, ct);

    public Task<EjercicioFiscal[]> EjerciciosAsync(long tenant, CancellationToken ct) =>
        db.EjecutarAsync(tenant, async (c, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand("""
                SELECT ejercicio_id,anio,moneda FROM pacc.ejercicio ORDER BY anio DESC
                """, c, tx);
            await using var rows = await cmd.ExecuteReaderAsync(token);
            List<EjercicioFiscal> resultado = [];
            while (await rows.ReadAsync(token))
                resultado.Add(new EjercicioFiscal(rows.GetInt64(0), rows.GetInt16(1), rows.GetString(2)));
            return resultado.ToArray();
        }, ct);

    public Task<Periodo[]> ConsultarAsync(long tenant, long? ejercicio, long? id, bool administra, CancellationToken ct) =>
        db.EjecutarAsync(tenant, (c, tx, token) => Leer(c, tx, ejercicio, id, administra, token), ct);

    private static async Task<Periodo[]> Leer(NpgsqlConnection c, NpgsqlTransaction tx, long? ejercicio,
        long? id, bool administra, CancellationToken token)
    {
        if (ejercicio.HasValue)
        {
            await using var validar = new NpgsqlCommand("SELECT 1 FROM pacc.ejercicio WHERE ejercicio_id=$1", c, tx);
            validar.Parameters.AddWithValue(ejercicio.Value);
            if (await validar.ExecuteScalarAsync(token) is null)
                throw new FalloOperacion(404);
        }
        await using var cmd = new NpgsqlCommand("""
            SELECT p.periodo_id,p.tenant_id,p.ejercicio_id,e.anio,e.moneda,p.desde,p.hasta,efectivo,p.revision,
                   pacc.en_plazo(p.desde,p.hasta,statement_timestamp()),pacc.acciones_periodo(efectivo)
            FROM pacc.periodo p JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
            CROSS JOIN LATERAL (SELECT pacc.estado_periodo(p.estado,p.desde,p.hasta,statement_timestamp()) AS efectivo) estado
            WHERE ($1 IS NULL OR p.ejercicio_id=$1) AND ($2 IS NULL OR p.periodo_id=$2)
            ORDER BY e.anio DESC,p.desde,p.periodo_id
            """, c, tx);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)ejercicio ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)id ?? DBNull.Value);
        await using var rows = await cmd.ExecuteReaderAsync(token);
        List<Periodo> resultado = [];
        while (await rows.ReadAsync(token))
        {
            var estado = rows.GetString(7);
            var enPlazo = rows.GetBoolean(9);
            resultado.Add(new Periodo(rows.GetInt64(0), rows.GetInt64(1), rows.GetInt64(2), rows.GetInt16(3),
                rows.GetString(4), rows.GetFieldValue<DateOnly>(5), rows.GetFieldValue<DateOnly>(6),
                "America/Santo_Domingo", estado, rows.GetInt64(8), enPlazo, enPlazo && estado == "abierto",
                administra && enPlazo ? rows.GetFieldValue<string[]>(10) : []));
        }
        return resultado.ToArray();
    }

    public Task<Periodo> GuardarAsync(long tenant, string sujeto, NuevoPeriodo nuevo, CancellationToken ct) =>
        EjecutarAsync(tenant, sujeto, nuevo, null, null, ct);

    public Task<Periodo> CambiarAsync(long tenant, string sujeto, long id, CambioPeriodo cambio, CancellationToken ct) =>
        EjecutarAsync(tenant, sujeto, null, id, cambio, ct);

    private Task<Periodo> EjecutarAsync(long tenant, string sujeto, NuevoPeriodo? nuevo, long? id,
        CambioPeriodo? cambio, CancellationToken ct) => db.EjecutarAsync(tenant, async (c, tx, token) =>
    {
        await using var cmd = new NpgsqlCommand(
            "SELECT pacc.gestionar_periodo($1,$2,$3,$4,$5,$6,$7::date,$8::date,$9)", c, tx);
        cmd.Parameters.AddWithValue(tenant);
        cmd.Parameters.AddWithValue(sujeto);
        cmd.Parameters.AddWithValue(cambio?.Accion ?? "crear");
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)id ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)cambio?.RevisionEsperada ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)nuevo?.EjercicioId ?? DBNull.Value);
        // Evitar que el adaptador sustituya los extremos de DateOnly por infinitos de PostgreSQL.
        cmd.Parameters.AddWithValue(NpgsqlDbType.Text,
            (object?)nuevo?.Desde.ToString("O", CultureInfo.InvariantCulture) ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Text,
            (object?)nuevo?.Hasta.ToString("O", CultureInfo.InvariantCulture) ?? DBNull.Value);
        cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)cambio?.Motivo ?? DBNull.Value);
        try
        {
            var guardado = (long)(await cmd.ExecuteScalarAsync(token))!;
            return (await Leer(c, tx, null, guardado, true, token)).Single();
        }
        catch (PostgresException error)
        {
            throw error.SqlState switch
            {
                "P0002" => new FalloOperacion(404),
                "PP001" => new FalloOperacion(409),
                "PP002" => new FalloOperacion(409, "TRANSICION_NO_DISPONIBLE",
                    detalle: "La acción no está disponible en el estado actual."),
                "PP004" => new FalloOperacion(422, "FECHAS_FUERA_EJERCICIO", "desde",
                    "Use fechas del ejercicio seleccionado o del año anterior."),
                "PP005" when nuevo is not null => ConflictoDeFechas(nuevo, error.MessageText),
                "23505" => new FalloOperacion(409, "PERIODO_EXISTENTE", "desde",
                    "Ya existe un periodo con esas fechas en el ejercicio."),
                _ => error
            };
        }
    }, ct);

    private static FalloOperacion ConflictoDeFechas(NuevoPeriodo nuevo, string intervalo)
    {
        var fechas = intervalo.Split('/');
        if (fechas.Length != 2 ||
            !DateOnly.TryParseExact(fechas[0], "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out var desde) ||
            !DateOnly.TryParseExact(fechas[1], "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out var hasta))
            return new FalloOperacion(409, "PERIODO_SOLAPADO", "desde", "Revisa el periodo que coincide con estas fechas.");

        var rango = FormattableString.Invariant($"{desde:dd/MM/yyyy} – {hasta:dd/MM/yyyy}");
        if (nuevo.Desde == desde && nuevo.Hasta == hasta)
            return new FalloOperacion(409, "PERIODO_EXISTENTE", "desde", $"Ya existe un periodo con esas fechas ({rango}).");
        if (nuevo.Desde == hasta || nuevo.Hasta == desde)
            return new FalloOperacion(409, "PERIODO_LIMITE_COMPARTIDO", "desde",
                $"El periodo {rango} incluye el día del límite compartido. Elige fechas sin días en común.");
        return new FalloOperacion(409, "PERIODO_SOLAPADO", "desde",
            $"Las fechas se superponen con el periodo {rango}. Elige fechas sin días en común.");
    }
}
