namespace Pacc.Application.Catalog.Contracts;

public sealed record FilaInsumo(int Fila, string Codigo, string Nombre, string Descripcion,
    string Unspsc, string Auxiliar, string Unidad, decimal Precio, string Estado, DateOnly Desde);

public sealed record ErrorCatalogo(int Fila, string Campo, string Codigo, string Valor = "");

public sealed class CargaInvalida(params ErrorCatalogo[] errores) : Exception("Carga inválida")
{
    public ErrorCatalogo[] Errores { get; } = errores;
}

public sealed record RevisionInsumo(int Fila, string Codigo, long Revision);
public sealed record LoteConfirmado(Guid ImportacionId, RevisionInsumo[] Filas);
public sealed class ConflictoImportacion() : Exception("CONFLICTO_IDEMPOTENCIA");

public interface IImportadorCatalogo
{
    Task<LoteConfirmado> GuardarAsync(long tenant, string sujeto, DatosInsumo datos, CancellationToken ct);
    Task<LoteConfirmado> Aplicar(long tenant, string sujeto, string referencia, string archivo,
        byte[] datos, CancellationToken ct);
}
