using Pacc.Application.Documents.Commands;
using Pacc.Application.Documents.Ports;
using Pacc.Infrastructure.Persistence.Repositories;
using Pacc.Infrastructure.Storage;

namespace Pacc.Api.Bootstrap;

internal static class Archivos
{
    internal static void AddArchivos(this WebApplicationBuilder builder)
    {
        builder.Services.AddScoped<IDocumentos, Documentos>();
        builder.Services.AddScoped<GestionarDocumentos>();
        var local = builder.Environment.IsDevelopment();
        var config = builder.Configuration;
        builder.Services.AddSingleton<IAlmacenes>(_ =>
        {
            var claves = config.GetSection("Objetos:Claves").Get<Dictionary<long, string>>() ?? [];
            if (local)
            {
                if (config["S3_A"] is { } a) claves.TryAdd(101, a);
                if (config["S3_B"] is { } b) claves.TryAdd(202, b);
            }
            return new AlmacenesS3(config["Objetos:Endpoint"] ?? (local ? "http://127.0.0.1:19000" : null),
                local, config["Objetos:Bucket"] ?? "pacc-expedientes", claves);
        });
    }
}
