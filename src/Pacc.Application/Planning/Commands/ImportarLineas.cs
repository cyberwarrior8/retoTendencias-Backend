using System.Text.RegularExpressions;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;

namespace Pacc.Application.Planning.Commands;

public sealed class ImportarLineas(IImportaciones repo)
{
    public const string Version = "PACC-REQ-V1";
    private const int MaxBytes = 5_000_000;

    public Task<ResultadoImportacion> ConsultarAsync(SesionAutorizada actor, string id, Guid referencia, CancellationToken ct)
    {
        AccesoBorrador.ExigirEdicion(actor);
        return repo.ConsultarAsync(actor, id, referencia, ct);
    }

    public async Task<ResultadoImportacion> ProcesarAsync(SesionAutorizada actor, string id, long revision,
        Guid referencia, string formato, Stream archivo, long? longitud, string? huella, bool? confirmar, CancellationToken ct)
    {
        AccesoBorrador.ExigirEdicion(actor);
        if (revision < 1)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Indique la revisión del borrador.");
        if (referencia == Guid.Empty)
            throw new FalloOperacion(422, campo: "referenciaOperacion", detalle: "Indique un UUID por carga.");
        if (confirmar is false)
            throw new FalloOperacion(422, campo: "confirmarReemplazo", detalle: "Confirme el reemplazo de todas las líneas.");
        if (confirmar is true && !Regex.IsMatch(huella ?? "", @"\A[A-F0-9]{64}\z"))
            throw new FalloOperacion(422, campo: "huellaValidacion", detalle: "Use la huella de la prevalidación.");
        if (formato is not ("csv" or "xlsx"))
            throw Archivo("FORMATO_INVALIDO");
        if (longitud is 0 or > MaxBytes)
            throw Archivo("TAMANO_INVALIDO");

        using var contenido = new MemoryStream();
        var bloque = new byte[65536];
        int n;
        while ((n = await archivo.ReadAsync(bloque, ct)) != 0)
        {
            if (contenido.Length + n > MaxBytes)
                throw Archivo("TAMANO_INVALIDO");
            contenido.Write(bloque, 0, n);
        }
        if (contenido.Length == 0)
            throw Archivo("TAMANO_INVALIDO");
        return await repo.ProcesarAsync(actor, new(id, revision, referencia, formato,
            confirmar is true ? huella : null, contenido.ToArray()), ct);
    }

    private static ImportacionInvalida Archivo(string codigo) => new("archivo", [new(0, "archivo", codigo)]);
}
