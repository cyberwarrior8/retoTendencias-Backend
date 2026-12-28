namespace Pacc.Application;

/// <summary>Etiqueta de la unidad y fechas civiles. El alcance se valida con los identificadores.</summary>
public sealed record ContextoRequerimiento(string? Departamento, DateOnly Desde, DateOnly Hasta);
