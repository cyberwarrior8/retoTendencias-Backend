namespace Pacc.Application.Identity.Ports;

public interface IOrigenSolicitud
{
    string? Ip { get; }
    string? Correlacion { get; }
}
