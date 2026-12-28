using System.Security.Cryptography;
using System.Text.Json;
using Npgsql;
using Pacc.Application;
using Pacc.Application.Catalog.Contracts;
using Pacc.Infrastructure.Persistence;

namespace Pacc.Infrastructure.Catalog;

public sealed class ImportadorCatalogo(BaseInstitucional db) : IImportadorCatalogo
{
    private const string Entrada = """
        WITH datos AS (
            SELECT * FROM jsonb_to_recordset(@datos::jsonb)
            AS f("Fila" int, "Codigo" text, "Nombre" text, "Descripcion" text,
                 "Unspsc" text, "Auxiliar" text, "Unidad" text, "Precio" numeric, "Estado" text, "Desde" date)
        )

        """;

    public Task<LoteConfirmado> GuardarAsync(long tenant, string sujeto, DatosInsumo datos, CancellationToken ct) =>
        EjecutarAsync(tenant, sujeto, datos.ReferenciaOperacion, JsonSerializer.SerializeToUtf8Bytes(datos),
            () => Plantilla.Leer(datos), datos.RevisionEsperada ?? 0, ct);

    public Task<LoteConfirmado> Aplicar(long tenant, string sujeto, string referencia, string archivo,
        byte[] datos, CancellationToken ct) =>
        EjecutarAsync(tenant, sujeto, referencia, datos, () => Plantilla.Leer(archivo, datos), null, ct);

    private Task<LoteConfirmado> EjecutarAsync(long tenant, string sujeto, string referencia, byte[] datos,
        Func<List<FilaInsumo>> leer, long? esperada, CancellationToken cancelar)
    {
        if (string.IsNullOrWhiteSpace(referencia) || referencia.EnumerateRunes().Count() > 128)
            throw new CargaInvalida(new ErrorCatalogo(0, "referencia", "REFERENCIA_INVALIDA"));
        if (datos.Length is 0 or > Plantilla.MaxBytes)
            throw new CargaInvalida(new ErrorCatalogo(0, "archivo", "TAMANO_INVALIDO"));
        var hash = Convert.ToHexString(SHA256.HashData(datos));
        return db.EjecutarAsync<LoteConfirmado>(tenant, async (cn, tx, ct) =>
        {
            // Serializar por institución para asignar revisiones y conciliar reintentos.
            await using (var inicio = new NpgsqlCommand("""
            SELECT pg_advisory_xact_lock(hashtextextended('catalogo:' || @tenant::text, 0));
            """, cn, tx))
            {
                inicio.Parameters.AddWithValue("tenant", tenant);
                await inicio.ExecuteNonQueryAsync(ct);
            }
            await using (var buscar = new NpgsqlCommand("""
            SELECT importacion_id, sha256_archivo, filas::text FROM pacc.importacion_catalogo
            WHERE tenant_id=@tenant AND referencia_operacion=@ref
            """, cn, tx))
            {
                buscar.Parameters.AddWithValue("tenant", tenant);
                buscar.Parameters.AddWithValue("ref", referencia);
                await using var reader = await buscar.ExecuteReaderAsync(ct);
                if (await reader.ReadAsync(ct))
                {
                    if (reader.GetString(1) != hash)
                        throw new ConflictoImportacion();
                    return new(reader.GetGuid(0), JsonSerializer.Deserialize<RevisionInsumo[]>(reader.GetString(2))!);
                }
            }

            // Un ejercicio preparado en otra moneda solo es posible con el catálogo vacío.
            // El primer precio debe esperar la activación, incluso si compite con la preparación.
            await using (var currency = new NpgsqlCommand("""
                SELECT EXISTS (
                    SELECT FROM pacc.contexto c JOIN pacc.ejercicio e USING (tenant_id)
                    WHERE c.tenant_id=$1 AND e.anio=c.anio+1 AND e.moneda<>c.moneda
                      AND NOT EXISTS (SELECT FROM pacc.insumo i WHERE i.tenant_id=c.tenant_id)
                )
                """, cn, tx))
            {
                currency.Parameters.AddWithValue(tenant);
                if (await currency.ExecuteScalarAsync(ct) is true)
                    throw new FalloOperacion(409, "MONEDA_PENDIENTE", detalle:
                        "Establezca como vigente el ejercicio preparado en otra moneda antes del primer precio.");
            }

            var entrada = leer();
            if (esperada is not null)
            {
                await using var revision = new NpgsqlCommand("""
                SELECT coalesce(max(revision),0) FROM pacc.insumo WHERE tenant_id=$1 AND codigo_insumo=$2
                """, cn, tx);
                revision.Parameters.AddWithValue(tenant);
                revision.Parameters.AddWithValue(entrada.Single().Codigo);
                long actual = (long)(await revision.ExecuteScalarAsync(ct))!;
                if (actual != esperada)
                    throw actual == 0 ? new FalloOperacion(404) :
                        esperada == 0 ? new FalloOperacion(409, "CODIGO_OCUPADO") : new FalloOperacion(409);
            }
            var json = JsonSerializer.Serialize(entrada);
            await using (var validar = new NpgsqlCommand(Entrada + """
            SELECT "Fila", "Unspsc", "Auxiliar", "Unidad", u.activo, a.activo, m.activo
            FROM datos
            LEFT JOIN pacc.unspsc u ON u.tenant_id=@tenant AND u.codigo_unspsc="Unspsc"
            LEFT JOIN pacc.auxiliares_presupuestarios a ON a.tenant_id=@tenant AND a.codigo_auxiliar="Auxiliar"
            LEFT JOIN pacc.unidades_medida m ON m.tenant_id=@tenant AND m.codigo_unidad="Unidad"
            ORDER BY "Fila"
            """, cn, tx))
            {
                validar.Parameters.AddWithValue("datos", json);
                validar.Parameters.AddWithValue("tenant", tenant);
                await using var reader = await validar.ExecuteReaderAsync(ct);
                string[] campos = ["codigo_unspsc", "codigo_auxiliar", "codigo_unidad"];
                var errores = new List<ErrorCatalogo>();
                while (await reader.ReadAsync(ct))
                    for (int i = 0; i < campos.Length; i++)
                        if (reader.IsDBNull(i + 4) || !reader.GetBoolean(i + 4))
                            errores.Add(new(reader.GetInt32(0), campos[i], "REFERENCIA_INVALIDA", reader.GetString(i + 1)));
                if (errores.Count != 0)
                    throw new CargaInvalida(errores.ToArray());
            }
            var filas = new List<RevisionInsumo>();
            await using (var insertar = new NpgsqlCommand(Entrada + """
            , altas AS (
                INSERT INTO pacc.insumo(tenant_id,codigo_insumo,revision,nombre_insumo,descripcion_tecnica,
                    codigo_unspsc,codigo_auxiliar,codigo_unidad,precio_referencia,estado,vigente_desde)
                SELECT @tenant,"Codigo", 1+coalesce((SELECT max(revision) FROM pacc.insumo
                    WHERE tenant_id=@tenant AND codigo_insumo="Codigo"),0),
                    "Nombre","Descripcion","Unspsc","Auxiliar","Unidad","Precio","Estado","Desde"
                FROM datos ORDER BY "Fila"
                RETURNING codigo_insumo,revision
            )
            SELECT "Fila",codigo_insumo,revision FROM datos JOIN altas ON codigo_insumo="Codigo" ORDER BY "Fila"
            """, cn, tx))
            {
                insertar.Parameters.AddWithValue("datos", json);
                insertar.Parameters.AddWithValue("tenant", tenant);
                try
                {
                    await using var reader = await insertar.ExecuteReaderAsync(ct);
                    while (await reader.ReadAsync(ct))
                        filas.Add(new(reader.GetInt32(0), reader.GetString(1), reader.GetInt64(2)));
                }
                catch (PostgresException ex) when (ex.SqlState == "P6001")
                {
                    var fila = entrada.FirstOrDefault(f => f.Codigo == ex.Hint);
                    string? valor = ex.ColumnName switch
                    {
                        "codigo_unspsc" => fila?.Unspsc,
                        "codigo_auxiliar" => fila?.Auxiliar,
                        _ => fila?.Unidad
                    };
                    throw new CargaInvalida(new ErrorCatalogo(fila?.Fila ?? 0,
                        ex.ColumnName ?? "referencia", "REFERENCIA_INVALIDA", valor ?? ""));
                }
            }
            var lote = new LoteConfirmado(Guid.NewGuid(), filas.ToArray());
            await using var registro = new NpgsqlCommand("""
            INSERT INTO pacc.importacion_catalogo
            (tenant_id,importacion_id,referencia_operacion,sha256_archivo,sujeto,estado,filas)
            VALUES (@tenant,@id,@ref,@hash,@sujeto,'CONFIRMADO',@filas::jsonb)
            """, cn, tx);
            registro.Parameters.AddWithValue("tenant", tenant);
            registro.Parameters.AddWithValue("id", lote.ImportacionId);
            registro.Parameters.AddWithValue("ref", referencia);
            registro.Parameters.AddWithValue("hash", hash);
            registro.Parameters.AddWithValue("sujeto", sujeto);
            registro.Parameters.AddWithValue("filas", JsonSerializer.Serialize(lote.Filas));
            await registro.ExecuteNonQueryAsync(ct);
            return lote;
        }, cancelar);
    }
}
