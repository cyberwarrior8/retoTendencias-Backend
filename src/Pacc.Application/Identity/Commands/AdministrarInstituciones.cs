using System.Buffers.Binary;
using System.Text.RegularExpressions;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;
using StbImageSharp;

namespace Pacc.Application.Identity.Commands;

public sealed class AdministrarInstituciones(IInstituciones repository)
{
    // DEC-04. Sin conversión implícita entre los importes de dos ejercicios.
    public static IReadOnlyList<string> Monedas { get; } = Array.AsReadOnly(new[] { "DOP", "USD" });

    public Task<Institucion[]> ListarAsync(SesionAutorizada actor, CancellationToken ct)
    {
        Autorizar(actor, "instituciones.consultar", null);
        return repository.LeerAsync(actor, null, ct);
    }

    public async Task<Institucion> ConsultarAsync(SesionAutorizada actor, long id, CancellationToken ct)
    {
        Autorizar(actor, "instituciones.consultar", id);
        return (await repository.LeerAsync(actor, id, ct)).SingleOrDefault() ?? throw new FalloOperacion(404);
    }

    public Task<Institucion> GuardarAsync(SesionAutorizada actor, long? id, DatosInstitucion datos, CancellationToken ct)
    {
        Autorizar(actor, "instituciones.administrar", id);
        if (id is null && !actor.EsPlataforma())
            throw new FalloOperacion(403);
        if (id is not null && !(datos.RevisionEsperada > 0) || id is null && datos.RevisionEsperada is not null)
            throw Invalido("revisionEsperada", "Indique la revisión positiva solo al editar.");

        var normal = datos with
        {
            Codigo = datos.Codigo?.Trim().ToUpperInvariant() ?? "",
            Nombre = datos.Nombre?.Trim() ?? "",
            Dominio = datos.Dominio?.Trim().ToLowerInvariant() ?? "",
            Moneda = datos.Moneda?.Trim().ToUpperInvariant()
        };
        if (!Regex.IsMatch(normal.Codigo, @"\A[A-Z0-9_-]{1,32}\z"))
            throw Invalido("codigo", "Use de 1 a 32 letras, dígitos, guiones o guiones bajos.");
        if (normal.Nombre.Length is < 1 or > 200 || normal.Nombre.Any(char.IsControl))
            throw Invalido("nombre", "Indique un nombre de hasta 200 caracteres.");
        if (normal.Dominio.Length > 253 || !Regex.IsMatch(normal.Dominio,
            @"\A[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+\z"))
            throw Invalido("dominio", "Indique el dominio sin esquema ni puerto.");
        if (normal.Anio is < 1 or > 9999)
            throw Invalido("anio", "Indique un ejercicio válido.");
        // Al editar, null conserva la moneda registrada, también para códigos anteriores al catálogo.
        if (normal.Moneda is null ? id is null : !Monedas.Contains(normal.Moneda))
            throw Invalido("moneda", "Seleccione una moneda admitida para el ejercicio.");
        if (normal.Parametros is null || normal.Parametros.Count > 50 ||
            normal.Parametros.Any(p => string.IsNullOrWhiteSpace(p.Key) || p.Key.Length > 64 ||
                p.Key.Any(char.IsControl) || p.Value.ToString().Length > 500 ||
                p.Value.GetRawText().Contains(@"\u0000", StringComparison.Ordinal)))
            throw Invalido("parametros", "Revise las claves y los valores de los parámetros.");
        return repository.GuardarAsync(actor, id, normal, LeerLogo(normal.LogoPng), ct);
    }

    public Task<Institucion> PrepararAsync(SesionAutorizada actor, long id, PreparacionEjercicio datos, CancellationToken ct)
    {
        Autorizar(actor, "instituciones.administrar", id);
        if (datos.RevisionEsperada <= 0)
            throw Invalido("revisionEsperada", "Indique la revisión institucional.");
        if (datos.Anio is < 2 or > 9999)
            throw Invalido("anio", "Indique un ejercicio válido.");
        var moneda = datos.Moneda?.Trim().ToUpperInvariant() ?? "";
        if (!Monedas.Contains(moneda))
            throw Invalido("moneda", "Seleccione una moneda admitida para el ejercicio.");
        return repository.PrepararAsync(actor, id, datos with { Moneda = moneda }, ct);
    }

    public Task<Institucion> ActivarAsync(SesionAutorizada actor, long id, VigenciaEjercicio datos, CancellationToken ct)
    {
        Autorizar(actor, "instituciones.administrar", id);
        if (datos.RevisionEsperada <= 0)
            throw Invalido("revisionEsperada", "Indique la revisión institucional.");
        if (datos.EjercicioId <= 0)
            throw Invalido("ejercicioId", "Seleccione un ejercicio preparado.");
        return repository.ActivarAsync(actor, id, datos, ct);
    }

    public Task<Institucion> EstadoAsync(SesionAutorizada actor, long id, EstadoInstitucion estado, CancellationToken ct)
    {
        Autorizar(actor, "instituciones.administrar", id);
        if (estado.Activa && !actor.EsPlataforma())
            throw new FalloOperacion(403);
        if (estado.RevisionEsperada <= 0)
            throw Invalido("revisionEsperada", "Indique la revisión positiva.");
        return repository.CambiarEstadoAsync(actor, id, estado, ct);
    }

    private static void Autorizar(SesionAutorizada actor, string permiso, long? id)
    {
        if (!actor.Permisos.Contains(permiso))
            throw new FalloOperacion(403);
        if (id is not null && id != actor.TenantId && !actor.EsPlataforma())
            throw new FalloOperacion(404);
    }

    private static FalloOperacion Invalido(string campo, string detalle) =>
        new(422, campo: campo, detalle: detalle);

    private static byte[]? LeerLogo(string? base64)
    {
        if (base64 is null)
            return null;
        var error = Invalido("logoPng", "Use un PNG en base64 de hasta 256 KiB y 1024 píxeles por lado.");
        if (base64.Length > 349528)
            throw error;
        try
        {
            var bytes = Convert.FromBase64String(base64);
            if (bytes.Length is < 45 or > 262144 ||
                !bytes.AsSpan(0, 8).SequenceEqual(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 }) ||
                !bytes.AsSpan(^12).SequenceEqual(new byte[] { 0, 0, 0, 0, 73, 69, 78, 68, 174, 66, 96, 130 }))
                throw error;
            if (!bytes.AsSpan(8, 8).SequenceEqual(new byte[] { 0, 0, 0, 13, 73, 72, 68, 82 }) ||
                BinaryPrimitives.ReadUInt32BigEndian(bytes.AsSpan(16)) is 0 or > 1024 ||
                BinaryPrimitives.ReadUInt32BigEndian(bytes.AsSpan(20)) is 0 or > 1024)
                throw error;
            _ = ImageResult.FromMemory(bytes);
            return bytes;
        }
        catch (Exception ex) when (ex is FormatException or InvalidDataException or InvalidOperationException
            or ArgumentException or EndOfStreamException or OverflowException || ex.GetType() == typeof(Exception))
        {
            throw error;
        }
    }
}
