namespace Pacc.Application.Notifications.Contracts;

public sealed record Aviso(long Id, string Accion, string RequerimientoId, long Revision, DateTimeOffset Creado,
    DateTimeOffset? Leido, string EstadoCorreo, int Intentos, string Enlace)
{
    public ContextoRequerimiento? Contexto { get; init; }
}
public sealed record PaginaAvisos(Aviso[] Avisos, long? Siguiente, int NoLeidos);
public sealed record GestionAvisos(int SinAsignar, int Pendientes, int Fallidos);
public sealed record Entrega(long Id, int Intento, string Destino);
