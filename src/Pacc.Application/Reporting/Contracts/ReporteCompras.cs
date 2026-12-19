namespace Pacc.Application.Reporting.Contracts;

public sealed record ProyectoReporte(long ProyectoId, string Codigo, string Nombre);
public sealed record PartidaReporte(long PartidaId, string Codigo, string Nombre);
public sealed record DimensionesCompra(ProyectoReporte[] Proyectos, string[] Proveedores, PartidaReporte[] Partidas);
public sealed record DetalleReporte(long SolicitudId, long ExpedienteId, string Numero, string? Proveedor,
    PartidaReporte? Partida, string CodigoAuxiliar, string Rubro, ProyectoReporte[] Proyectos);
public sealed record FuenteOperacional(FuentePanel Panel, Dictionary<long, DetalleReporte> Detalles);

public sealed record FilaCompra(long RegistroId, long SolicitudId, long ExpedienteId, long VersionId, long GrupoId,
    long DepartamentoId, string Departamento, int Trimestre, DateOnly Fecha, string Tipo, string Numero,
    long? OrigenId, string? Proveedor, long? PartidaId, string? Partida, string CodigoAuxiliar, string Rubro,
    ProyectoReporte[] Proyectos, string Importe);
public sealed record TotalesCompra(string Orden, string Contrato, string Recepcion, string Factura, string Pago);
public sealed record ReporteCompras(PeriodoReporte Periodo, long? VersionId, DateTimeOffset Corte,
    long? DepartamentoId, int? Trimestre, long? ProyectoId, string? Proveedor, long? PartidaId,
    int Pagina, int Limite, int TotalFilas, TotalesCompra Totales, FilaCompra[] Filas, DimensionesCompra Opciones);
