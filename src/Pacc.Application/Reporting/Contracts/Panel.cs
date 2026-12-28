namespace Pacc.Application.Reporting.Contracts;

public sealed record PeriodoReporte(long PeriodoId, long EjercicioId, int Anio, string Moneda, DateOnly Desde, DateOnly Hasta);
public sealed record DepartamentoReporte(long DepartamentoId, string Nombre);
public sealed record OpcionesReporte(PeriodoReporte[] Periodos, DepartamentoReporte[] Departamentos);
public sealed record FiltroPanel(long PeriodoId, long? DepartamentoId, int? Trimestre, string? Moneda, DateTimeOffset? Corte);
public sealed record Indicadores(string Estado, string? Planificado, string? Ejecutado, string? Desviacion,
    string? PorcentajeEjecucion, string? Variacion, string? PendientePago, string? Cumplimiento, string? TiempoMedioDias,
    int? LineasPendientesInicio, string? ImportePendienteInicio);
public sealed record TrimestrePanel(int Trimestre, Indicadores Total);
public sealed record DepartamentoPanel(long DepartamentoId, string Nombre, Indicadores Total);
public sealed record PanelEjecucion(PeriodoReporte Periodo, long? VersionId, DateTimeOffset Corte, long? DepartamentoId,
    int? Trimestre, Indicadores Total, TrimestrePanel[] Trimestres, DepartamentoPanel[] Departamentos);

public sealed record HechoReporte(long DepartamentoId, long VersionId, long GrupoId, int Trimestre, string Tipo,
    decimal Importe, decimal? Cantidad, long? RegistroId, long? OrigenId, DateOnly? Fecha, bool PendienteInicio);
public sealed record FuentePanel(PeriodoReporte Periodo, DepartamentoReporte[] Departamentos,
    long? VersionId, DateTimeOffset Corte, HechoReporte[] Hechos);
