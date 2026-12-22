using Pacc.Application.Notifications.Ports;
using Pacc.Application.Notifications.Queries;
using Pacc.Infrastructure.Notifications;
using Pacc.Infrastructure.Persistence.Repositories;

namespace Pacc.Api.Bootstrap;

internal static class ConfigurarAvisos
{
    internal static void AddAvisos(this WebApplicationBuilder builder)
    {
        builder.Services.AddScoped<IAvisos, Avisos>();
        builder.Services.AddScoped<ConsultarAvisos>();
        if (!builder.Environment.IsDevelopment())
            return;
        var config = builder.Configuration.GetSection("Avisos");
        var instituciones = config.GetSection("Instituciones").Get<long[]>() ?? [];
        if (instituciones.Length == 0)
            return;
        var puerto = config.GetValue("Puerto", CorreoLocal.PuertoPredeterminado);
        if (puerto is < 1 or > 65535 || instituciones.Any(id => id <= 0))
            throw new InvalidOperationException("Revise el puerto y las instituciones del simulador SMTP.");
        builder.Services.AddSingleton<IEntregas, Avisos>();
        builder.Services.AddSingleton(new CorreoLocal(puerto));
        builder.Services.AddHostedService(sp => new EnvioAvisos(sp.GetRequiredService<IEntregas>(),
            sp.GetRequiredService<CorreoLocal>(), instituciones.Distinct().ToArray(),
            sp.GetRequiredService<ILogger<EnvioAvisos>>()));
    }
}

internal sealed class EnvioAvisos(IEntregas repo, CorreoLocal correo, long[] instituciones,
    ILogger<EnvioAvisos> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        while (!stoppingToken.IsCancellationRequested)
        {
            foreach (var id in instituciones)
            {
                try
                {
                    for (var i = 0; i < 10; i++)
                    {
                        var envio = await repo.SiguienteAsync(id, stoppingToken);
                        if (envio is null)
                            break;
                        var error = await correo.EnviarAsync(envio, stoppingToken);
                        await repo.RegistrarAsync(id, envio, error, stoppingToken);
                    }
                }
                catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { return; }
                catch (Exception ex)
                {
                    logger.LogWarning("Entrega de avisos interrumpida para {TenantId} ({Tipo})", id, ex.GetType().Name);
                }
            }
            await Task.Delay(TimeSpan.FromSeconds(1), stoppingToken);
        }
    }
}
