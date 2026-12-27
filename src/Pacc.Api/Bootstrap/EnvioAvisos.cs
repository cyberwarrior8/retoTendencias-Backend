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
        var todas = config.GetValue<bool>("TodasActivas");
        if (!todas && instituciones.Length == 0)
            return;
        var puerto = config.GetValue("Puerto", CorreoLocal.PuertoPredeterminado);
        if (puerto is < 1 or > 65535 || instituciones.Any(id => id <= 0))
            throw new InvalidOperationException("Revise el puerto y las instituciones del simulador SMTP.");
        builder.Services.AddSingleton<IEntregas, Avisos>();
        builder.Services.AddSingleton(new CorreoLocal(puerto));
        builder.Services.AddHostedService(sp => new EnvioAvisos(sp.GetRequiredService<IEntregas>(),
            sp.GetRequiredService<CorreoLocal>(), instituciones.Distinct().ToArray(), todas,
            sp.GetRequiredService<ILogger<EnvioAvisos>>()));
    }
}

internal sealed class EnvioAvisos(IEntregas repo, CorreoLocal correo, long[] instituciones, bool todas,
    ILogger<EnvioAvisos> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        var ciclo = 0;
        var destinos = instituciones;
        while (!stoppingToken.IsCancellationRequested)
        {
            var revisar = ciclo++ % 10 == 0;
            if (todas && revisar)
            {
                try { destinos = await repo.ActivasAsync(stoppingToken); }
                catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { return; }
                catch (Exception ex)
                {
                    logger.LogWarning("No se pudo actualizar la lista de entregas ({Tipo})", ex.GetType().Name);
                }
            }
            foreach (var id in destinos)
            {
                try
                {
                    if (revisar)
                        await repo.ReconciliarAsync(id, stoppingToken);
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
