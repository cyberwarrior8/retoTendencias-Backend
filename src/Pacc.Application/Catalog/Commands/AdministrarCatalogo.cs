using Pacc.Application.Catalog.Contracts;
using Pacc.Application.Catalog.Ports;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Catalog.Commands;

public sealed class AdministrarCatalogo(ICatalogo catalogo, IImportadorCatalogo importador)
{
    public const int MaxBytes = 5_000_000;

    private static void Autorizar(SesionAutorizada sesion, bool escritura = false)
    {
        if (sesion.TenantId <= 0 || !sesion.Permisos.Contains("catalogo.consultar")
            || escritura && (sesion.DepartamentoId is not null || !sesion.Permisos.Contains("catalogo.administrar")))
            throw new FalloOperacion(403);
    }

    public Task<PaginaCatalogo> ConsultarAsync(SesionAutorizada sesion, ConsultaCatalogo q, CancellationToken ct)
    {
        Autorizar(sesion);
        var vista = q.Vista ?? "vigentes";
        if (vista is not ("vigentes" or "historial"))
            throw Invalido("vista", "Elija vigentes o historial.");
        if (q.Estado is not (null or "ACTIVO" or "INACTIVO"))
            throw Invalido("estado", "Elija ACTIVO o INACTIVO.");
        if (q.Pagina is < 1 || q.Tamano is < 1 or > 100)
            throw Invalido("pagina", "Use una página positiva y un tamaño entre 1 y 100.");
        if (q.Texto?.EnumerateRunes().Count() > 200 || q.Texto?.Any(char.IsControl) == true ||
            q.Codigo is { Length: > 32 } || q.Codigo?.Any(char.IsControl) == true)
            throw Invalido("texto", "Revise el texto y el código de búsqueda.");
        var fecha = q.Fecha ?? DateOnly.FromDateTime(TimeZoneInfo.ConvertTimeBySystemTimeZoneId(
            DateTime.UtcNow, "America/Santo_Domingo"));
        return catalogo.ConsultarAsync(sesion.TenantId, q, fecha, vista, q.Pagina ?? 1, q.Tamano ?? 25, ct);
    }

    public Task<ReferenciaAdministrada[]> DirectorioAsync(SesionAutorizada sesion, CancellationToken ct)
    {
        Autorizar(sesion, true);
        return catalogo.DirectorioAsync(sesion.TenantId, ct);
    }

    public Task<ReferenciaAdministrada> GuardarReferenciaAsync(SesionAutorizada sesion, CambioReferencia datos,
        CancellationToken ct)
    {
        Autorizar(sesion, true);
        var patron = datos.Tipo switch
        {
            "unspsc" => @"^[0-9]{8}\z",
            "auxiliares" => @"^[A-Z0-9.-]{2,20}\z",
            "unidades" => @"^[A-Z0-9]{2,16}\z",
            _ => throw Invalido("tipo", "Elija una familia de referencias.")
        };
        if (datos.Codigo is not { Length: <= 20 } || !System.Text.RegularExpressions.Regex.IsMatch(datos.Codigo, patron))
            throw Invalido("codigo", "Revise el formato del código.");
        if (string.IsNullOrWhiteSpace(datos.Nombre) || datos.Nombre.EnumerateRunes().Count() > 200 ||
            datos.Nombre.Any(char.IsControl))
            throw Invalido("nombre", "Indique un nombre de hasta 200 caracteres.");
        if (datos.RevisionEsperada < 0 || datos.RevisionEsperada == 0 && !datos.Activo)
            throw Invalido("revisionEsperada", "Use cero y estado activo para crear, o la revisión actual para editar.");
        return catalogo.GuardarReferenciaAsync(sesion.TenantId, sesion.Sujeto,
            datos with { Nombre = datos.Nombre.Trim() }, ct);
    }

    public Task<ReferenciasCatalogo> ReferenciasAsync(SesionAutorizada sesion, CancellationToken ct)
    {
        Autorizar(sesion);
        return catalogo.ReferenciasAsync(sesion.TenantId, ct);
    }

    public async Task<ResultadoCatalogo> BuscarAsync(SesionAutorizada sesion, Guid? id, string? referencia, CancellationToken ct)
    {
        Autorizar(sesion, true);
        if (id is null)
            ValidarReferencia(referencia);
        return await catalogo.BuscarAsync(sesion.TenantId, id, referencia, ct) ?? throw new FalloOperacion(404);
    }

    public async Task<ResultadoCatalogo> GuardarAsync(SesionAutorizada sesion, string? codigo, DatosInsumo datos,
        CancellationToken ct)
    {
        Autorizar(sesion, true);
        ValidarReferencia(datos.ReferenciaOperacion);
        if (codigo is not null && codigo != datos.Codigo)
            throw Invalido("codigo", "Conserve el código del insumo.");
        if (codigo is null ? datos.RevisionEsperada is not null : datos.RevisionEsperada is not > 0)
            throw Invalido("revisionEsperada", "Indique la revisión actual solo al editar.");
        var lote = await importador.GuardarAsync(sesion.TenantId, sesion.Sujeto, datos, ct);
        return new(lote.ImportacionId, datos.ReferenciaOperacion, "CONFIRMADO", lote.Filas);
    }

    public async Task<ResultadoCatalogo> ImportarAsync(SesionAutorizada sesion, string referencia, string formato,
        Stream archivo, long? longitud, CancellationToken ct)
    {
        Autorizar(sesion, true);
        ValidarReferencia(referencia);
        if (formato is not ("csv" or "xlsx"))
            throw new CargaInvalida(new ErrorCatalogo(0, "archivo", "FORMATO_INVALIDO"));
        if (longitud > MaxBytes)
            throw TamanoInvalido();

        // El límite también se aplica sin Content-Length.
        using var contenido = new MemoryStream();
        var bloque = new byte[65536];
        int cantidad;
        while ((cantidad = await archivo.ReadAsync(bloque, ct)) != 0)
        {
            if (contenido.Length + cantidad > MaxBytes)
                throw TamanoInvalido();
            contenido.Write(bloque, 0, cantidad);
        }
        var lote = await importador.Aplicar(sesion.TenantId, sesion.Sujeto, referencia, "insumos." + formato,
            contenido.ToArray(), ct);
        return new(lote.ImportacionId, referencia, "CONFIRMADO", lote.Filas);
    }

    private static void ValidarReferencia(string? referencia)
    {
        if (string.IsNullOrWhiteSpace(referencia) || referencia.EnumerateRunes().Count() > 128 ||
            referencia.Any(char.IsControl) || referencia.Trim() != referencia)
            throw Invalido("referenciaOperacion", "Indique una referencia de hasta 128 caracteres.");
    }

    private static FalloOperacion Invalido(string campo, string detalle) => new(422, campo: campo, detalle: detalle);
    private static CargaInvalida TamanoInvalido() => new(new ErrorCatalogo(0, "archivo", "LIMITE_BYTES"));
}
