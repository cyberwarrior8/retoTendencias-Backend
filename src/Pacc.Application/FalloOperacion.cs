namespace Pacc.Application;

public sealed class FalloOperacion(int status, string? codigo = null, string? campo = null, string? detalle = null)
    : Exception(detalle ?? codigo)
{
    public int Status { get; } = status;
    public string? Codigo { get; } = codigo;
    public string? Campo { get; } = campo;
    public string? Detalle { get; } = detalle;
}
