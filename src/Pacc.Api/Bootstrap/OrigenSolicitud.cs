using System.Diagnostics;
using Pacc.Application.Identity.Ports;

namespace Pacc.Api.Bootstrap;

internal sealed class OrigenSolicitud(IHttpContextAccessor accessor) : IOrigenSolicitud
{
    public string? Ip => accessor.HttpContext?.Connection.RemoteIpAddress?.ToString();
    public string? Correlacion => Activity.Current?.TraceId.ToString() ?? accessor.HttpContext?.TraceIdentifier;
}
