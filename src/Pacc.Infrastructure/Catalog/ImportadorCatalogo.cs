using System.Security.Cryptography;
using System.Text.Json;
using Npgsql;
using Pacc.Application.Catalog.Contracts;

namespace Pacc.Infrastructure.Catalog;

public sealed class ImportadorCatalogo(NpgsqlDataSource db) : IImportadorCatalogo
{
    private const string Entrada = """
        WITH datos AS (
            SELECT * FROM jsonb_to_recordset(@datos::jsonb)
            AS f("Fila" int, "Codigo" text, "Nombre" text, "Descripcion" text,
                 "Unspsc" text, "Auxiliar" text, "Unidad" text, "Precio" numeric, "Estado" text, "Desde" date)
        )

        """;

    public async Task<LoteConfirmado> Aplicar(long tenant, string sujeto, string referencia, string archivo,
        byte[] datos, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(referencia) || referencia.Length > 128)
            throw new CargaInvalida(new ErrorCatalogo(0, "referencia", "REFERENCIA_INVALIDA"));
        if (datos.Length is 0 or > Plantilla.MaxBytes)
            throw new CargaInvalida(new ErrorCatalogo(0, "archivo", "TAMANO_INVALIDO"));
        var hash = Convert.ToHexString(SHA256.HashData(datos));
        await using var cn = await db.OpenConnectionAsync(ct);
        await using var tx = await cn.BeginTransactionAsync(ct);
        // Serializar por institución para asignar revisiones y conciliar reintentos.
        await using (var inicio = new NpgsqlCommand("""
            SELECT pacc.fijar_contexto(@tenant);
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

        var entrada = Plantilla.Leer(archivo, datos);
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
                throw new CargaInvalida(new ErrorCatalogo(fila?.Fila ?? 0,
                    ex.ColumnName ?? "referencia", "REFERENCIA_INVALIDA"));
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
        await tx.CommitAsync(ct);
        return lote;
    }
}
