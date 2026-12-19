using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Pacc.Application.Documents.Contracts;
using Pacc.Application.Documents.Ports;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Documents.Commands;

public sealed class GestionarDocumentos(IDocumentos registros, IAlmacenes almacenes)
{
    private const int Maximo = 5_000_000;

    private static void Autorizar(SesionAutorizada actor, bool escritura = false)
    {
        if (actor.Rol != "compras" || actor.DepartamentoId is not null)
            throw new FalloOperacion(403);
        actor.Exigir("compras.consultar", actor.TenantId, null);
        if (escritura) actor.Exigir("compras.adjuntar", actor.TenantId, null);
    }

    public async Task<Documento> RegistrarAsync(SesionAutorizada actor, long expediente, Guid documento,
        RegistrarCarga datos, CancellationToken ct)
    {
        Autorizar(actor, true);
        if (documento == Guid.Empty || datos.ReferenciaOperacion == Guid.Empty)
            throw new FalloOperacion(422, "REFERENCIA_INVALIDA", documento == Guid.Empty ? "documentoId" : "referenciaOperacion");
        if (datos.RevisionEsperada < 0)
            throw new FalloOperacion(422, campo: "revisionEsperada");
        if (datos.Nombre is not { Length: >= 5 and <= 120 } ||
            !Regex.IsMatch(datos.Nombre, @"\A[\p{L}\p{N}][\p{L}\p{M}\p{N} _()-]*\.(pdf|txt)\z",
                RegexOptions.IgnoreCase | RegexOptions.CultureInvariant))
            throw new FalloOperacion(422, "FORMATO_NO_ADMITIDO", "nombre", "Use un nombre sencillo y extensión PDF o TXT.");
        if (datos.Longitud is < 1 or > Maximo)
            throw new FalloOperacion(422, "LONGITUD_INVALIDA", "longitud", "De 1 a 5 000 000 bytes.");
        if (datos.Sha256 is null || !Regex.IsMatch(datos.Sha256, @"\A[A-Fa-f0-9]{64}\z"))
            throw new FalloOperacion(422, "HUELLA_INVALIDA", "sha256");
        if (datos.VigenteDesde > datos.VigenteHasta || datos.VigenteDesde is { Year: 1 or 9999 }
            || datos.VigenteHasta is { Year: 1 or 9999 })
            throw new FalloOperacion(422, "VIGENCIA_INVALIDA", "vigenteHasta");
        await registros.Abrir(actor, expediente, documento, datos with { Sha256 = datos.Sha256.ToUpperInvariant() }, ct);
        return await ReciboAsync(actor, expediente, datos.ReferenciaOperacion, ct);
    }

    private static bool Formato(string nombre, byte[] bytes)
    {
        if (nombre.EndsWith(".pdf", StringComparison.OrdinalIgnoreCase))
        {
            var pdf = bytes.AsSpan();
            while (!pdf.IsEmpty && pdf[^1] is 9 or 10 or 12 or 13 or 32) pdf = pdf[..^1];
            return pdf.Length > 13 && (pdf.StartsWith("%PDF-1."u8) && pdf[7] is >= 48 and <= 55 ||
                pdf.StartsWith("%PDF-2.0"u8)) && pdf[8] is 10 or 13 && pdf.EndsWith("%%EOF"u8);
        }
        try
        {
            var text = new UTF8Encoding(false, true).GetString(bytes);
            return !text.StartsWith("%PDF-", StringComparison.Ordinal)
                && !text.Any(c => char.IsControl(c) && c is not ('\r' or '\n' or '\t'));
        }
        catch (DecoderFallbackException) { return false; }
    }

    private static async Task<byte[]> Leer(Stream body, long? longitud, Documento datos, CancellationToken ct)
    {
        if (longitud is > Maximo) throw new FalloOperacion(413, "ARCHIVO_DEMASIADO_GRANDE");
        if (longitud is not null && longitud != datos.Longitud)
            throw new FalloOperacion(422, "LONGITUD_INVALIDA", "contenido");
        var bytes = new byte[datos.Longitud];
        var n = await body.ReadAtLeastAsync(bytes, bytes.Length, throwOnEndOfStream: false, cancellationToken: ct);
        if (n != bytes.Length || await body.ReadAsync(new byte[1], ct) != 0)
            throw new FalloOperacion(422, "LONGITUD_INVALIDA", "contenido");
        if (Convert.ToHexString(SHA256.HashData(bytes)) != datos.Sha256)
            throw new FalloOperacion(422, "HUELLA_INVALIDA", "contenido");
        if (!Formato(datos.Nombre, bytes))
            throw new FalloOperacion(422, "FORMATO_NO_ADMITIDO", "contenido");
        return bytes;
    }

    public async Task<Documento> SubirAsync(SesionAutorizada actor, long expediente, Guid operacion,
        Stream body, long? longitud, CancellationToken ct)
    {
        Autorizar(actor, true);
        var carga = await registros.Carga(actor, expediente, operacion, true, ct);
        var bytes = await Leer(body, longitud, carga.Datos, ct);
        if (carga.Objeto.Version is not null) return await Confirmar(actor, carga, ct);
        var almacen = almacenes.Obtener(actor.TenantId);
        await registros.Avanzar(actor, expediente, operacion, "iniciar", null, ct);
        string? version = null;
        try
        {
            var respuesta = await almacen.Guardar(carga.Objeto.Objeto, bytes, ct);
            version = respuesta.Version;
        }
        catch (ConfirmacionPendiente ex)
        {
            if (!string.IsNullOrWhiteSpace(ex.Version.Version) && ex.Version.Version != "null")
                version = ex.Version.Version;
            throw new FalloOperacion(503, version is null ? "CARGA_INCOMPLETA" : "CONFIRMACION_PENDIENTE");
        }
        catch (Exception ex) when (ex is IOException or OperationCanceledException)
        {
            throw new FalloOperacion(503, "CARGA_INCOMPLETA");
        }
        finally
        {
            // El navegador puede haberse desconectado después del PUT. Conservar el ID antes de publicar.
            using var guardar = new CancellationTokenSource(TimeSpan.FromSeconds(10));
            await registros.Avanzar(actor, expediente, operacion, "resultado", version, guardar.Token);
        }
        // Guardar ya leyó esta versión y comprobó longitud y huella.
        await registros.Avanzar(actor, expediente, operacion, "confirmar", version, ct);
        return await ReciboAsync(actor, expediente, operacion, ct);
    }

    public async Task<Documento> ConfirmarAsync(SesionAutorizada actor, long expediente, Guid operacion, CancellationToken ct)
    {
        Autorizar(actor, true);
        return await Confirmar(actor, await registros.Carga(actor, expediente, operacion, true, ct), ct);
    }

    private async Task<Documento> Confirmar(SesionAutorizada actor, Registro carga, CancellationToken ct)
    {
        if (carga.Objeto.Version is null) throw new FalloOperacion(409, "ESTADO_CARGA_INVALIDO");
        var estado = await Comprobar(carga, ct);
        if (estado.EstadoObjeto is not ("disponible" or "verificado"))
            throw new FalloOperacion(503, "OBJETO_NO_DISPONIBLE");
        await registros.Avanzar(actor, estado.ExpedienteId, estado.ReferenciaOperacion, "confirmar", carga.Objeto.Version, ct);
        return await ReciboAsync(actor, estado.ExpedienteId, estado.ReferenciaOperacion, ct);
    }

    private async Task<Documento> Comprobar(Registro carga, CancellationToken ct)
    {
        var datos = carga.Datos;
        if (carga.Objeto.Version is null)
            return datos with { EstadoObjeto = datos.EstadoCarga == "incompleta" ? "sin_referencia" : "pendiente" };
        EstadoObjeto estado;
        try
        {
            var almacen = almacenes.Obtener(carga.Objeto.Objeto.TenantId);
            estado = await almacen.Verificar(carga.Objeto, ct);
        }
        catch (FalloOperacion ex) when (ex.Status == 503) { estado = EstadoObjeto.NoDisponible; }
        return datos with
        {
            EstadoObjeto = estado switch
            {
                EstadoObjeto.Disponible => datos.Version.HasValue ? "disponible" : "verificado",
                EstadoObjeto.Pendiente => "ausente",
                _ => "no_disponible"
            },
            Descargable = estado == EstadoObjeto.Disponible && datos.Version.HasValue
        };
    }

    public async Task<Documento> ReciboAsync(SesionAutorizada actor, long expediente, Guid operacion, CancellationToken ct)
    {
        Autorizar(actor);
        var carga = await registros.Carga(actor, expediente, operacion, false, ct);
        var datos = await Comprobar(carga, ct);
        await registros.ExigirLectura(actor, expediente, ct);
        return datos;
    }

    public async Task<HistorialDocumental> ListarAsync(SesionAutorizada actor, long expediente, long? antesDe,
        int limite, CancellationToken ct)
    {
        Autorizar(actor);
        if (limite is < 1 or > 20 || antesDe is <= 0)
            throw new FalloOperacion(422, campo: antesDe is <= 0 ? "antesDe" : "limite");
        var filas = await registros.Historial(actor, expediente, antesDe, limite + 1, ct);
        var result = new Documento[Math.Min(limite, filas.Length)];
        await Parallel.ForEachAsync(Enumerable.Range(0, result.Length),
            new ParallelOptions { MaxDegreeOfParallelism = 4, CancellationToken = ct },
            async (i, token) => result[i] = await Comprobar(filas[i], token));
        await registros.ExigirLectura(actor, expediente, ct);
        return new(result, filas.Length > limite ? filas[limite - 1].Id : null);
    }

    public async Task<Descarga> DescargarAsync(SesionAutorizada actor, long expediente, Guid documento,
        long version, CancellationToken ct)
    {
        Autorizar(actor);
        var carga = await registros.Version(actor, expediente, documento, version, ct);
        try
        {
            var contenido = await almacenes.Obtener(actor.TenantId).Leer(carga.Objeto, ct);
            await registros.ExigirLectura(actor, expediente, ct);
            return new(carga.Datos.Nombre, contenido);
        }
        catch (ObjetoAusente) { throw new FalloOperacion(409, "OBJETO_AUSENTE"); }
        catch (Exception ex) when (ex is IOException or OperationCanceledException)
        {
            throw new FalloOperacion(503, "OBJETO_NO_DISPONIBLE");
        }
    }
}
