namespace Pacc.Application.Planning.Contracts;

public sealed record CargaLineas(string RequerimientoId, long RevisionEsperada, Guid ReferenciaOperacion,
    string Formato, string? HuellaValidacion, byte[] Archivo);

public sealed record FilaImportada(int Fila, string Estado, Guid? LineaId, string CodigoInsumo, long RevisionInsumo,
    string NombreInsumo, string CodigoUnspsc, string CodigoAuxiliar, string CodigoUnidad, string ImporteAnual);

public sealed record ResultadoImportacion(Guid ReferenciaOperacion, string Formato, string VersionPlantilla,
    string Estrategia, string Estado, string RequerimientoId, long EjercicioId, int Anio, long PeriodoId,
    long RevisionEsperada, long? Revision, string Moneda, int LineasAnteriores, int Validadas, int Confirmadas,
    string MontoAnual, string HuellaValidacion, FilaImportada[] Filas);

public sealed record ErrorImportacion(int Fila, string Campo, string Codigo, string Valor = "");

public sealed class ImportacionInvalida(string nivel, ErrorImportacion[] errores, int[]? validadas = null)
    : Exception("Carga inválida")
{
    public string Nivel { get; } = nivel;
    public ErrorImportacion[] Errores { get; } = errores;
    public int[] FilasValidadas { get; } = validadas ?? [];
}
