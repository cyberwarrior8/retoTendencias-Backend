using Pacc.Application.Approval.Commands;
using Pacc.Application.Approval.Ports;
using Npgsql;
using Pacc.Application.Procurement.Commands;
using Pacc.Application.Procurement.Ports;
using Pacc.Application.Audit.Ports;
using Pacc.Application.Audit.Queries;
using Pacc.Application.Budget.Commands;
using Pacc.Application.Budget.Ports;
using Pacc.Application.Catalog.Commands;
using Pacc.Application.Catalog.Contracts;
using Pacc.Application.Catalog.Ports;
using Pacc.Application.Identity.Commands;
using Pacc.Application.Identity.Ports;
using Pacc.Application.Interoperability.Commands;
using Pacc.Application.Interoperability.Ports;
using Pacc.Application.Planning.Commands;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;
using Pacc.Application.Reporting.Ports;
using Pacc.Application.Reporting.Queries;
using Pacc.Infrastructure.Catalog;
using Pacc.Infrastructure.Reporting;
using Pacc.Infrastructure.Persistence;
using Pacc.Infrastructure.Persistence.Repositories;

namespace Pacc.Api.Bootstrap;

internal static class Persistencia
{
    internal static void AddPersistencia(this WebApplicationBuilder builder)
    {
        builder.AddBaseInstitucional();
        builder.AddAdministracion();
        builder.AddPlanificacion();
        builder.AddCompras();
        builder.AddInformes();
    }

    internal static void AddBaseInstitucional(this WebApplicationBuilder builder)
    {
        var config = builder.Configuration;
        var connection = new NpgsqlConnectionStringBuilder(config.GetConnectionString("Pacc") ?? "")
        {
            Username = "pacc_app",
            NoResetOnClose = false
        };
        if (string.IsNullOrWhiteSpace(connection.Host))
        {
            connection.Host = "127.0.0.1";
            connection.Port = 15432;
            connection.Database = "pacc";
            connection.Password = config["PaccLocalPassword"];
        }
        builder.Services.AddSingleton(_ => NpgsqlDataSource.Create(connection.ConnectionString));
        builder.Services.AddHttpContextAccessor();
        builder.Services.AddSingleton<IOrigenSolicitud, OrigenSolicitud>();
        builder.Services.AddSingleton<BaseInstitucional>();
        builder.Services.AddScoped<IInstituciones, Instituciones>();
    }

    internal static void AddAdministracion(this WebApplicationBuilder builder)
    {
        builder.Services.AddScoped<AdministrarInstituciones>();
        builder.Services.AddScoped<IOrganizacion, Organizacion>();
        builder.Services.AddScoped<AdministrarOrganizacion>();
    }

    internal static void AddCompras(this WebApplicationBuilder builder)
    {
        builder.Services.AddScoped<IProcesos, Procesos>();
        builder.Services.AddScoped<GestionarProcesos>();
        builder.Services.AddScoped<IEjecucion, Ejecucion>();
        builder.Services.AddScoped<GestionarEjecucion>();
    }

    internal static void AddInformes(this WebApplicationBuilder builder)
    {
        var config = builder.Configuration;
        builder.Services.AddScoped<IReportes, Reportes>();
        builder.Services.AddScoped<ConsultarPanel>();
        builder.Services.AddScoped<ConsultarCompras>();
        builder.Services.AddScoped<ExportarCompras>();
        builder.Services.AddSingleton<IArchivoReporte>(new ArchivoCompras(builder.Environment.IsDevelopment(), config["Reportes:Fuente"]));
        builder.Services.AddScoped<IBitacora, Bitacora>();
        builder.Services.AddScoped<ConsultarAuditoria>();
    }

    internal static void AddPlanificacion(this WebApplicationBuilder builder)
    {
        var config = builder.Configuration;
        builder.Services.AddScoped<ITransiciones, Transiciones>();
        builder.Services.AddScoped<DecidirRequerimiento>();
        builder.Services.AddScoped<ISeguimiento, Seguimiento>();
        builder.Services.AddScoped<ConsultarSeguimiento>();
        builder.Services.AddScoped<IPresupuesto, Presupuesto>();
        builder.Services.AddScoped<AdministrarPresupuesto>();
        builder.Services.AddScoped<IPeriodos, Periodos>();
        builder.Services.AddScoped<AdministrarPeriodos>();
        builder.Services.AddScoped<IConsolidaciones, Consolidaciones>();
        builder.Services.AddScoped<ConsolidarPlan>();
        builder.Services.AddScoped<IVersiones, Versiones>();
        builder.Services.AddScoped<GestionarVersiones>();
        builder.Services.AddSingleton(new CanalPublicacion(
            config.GetValue("Planes:PublicacionInterna", builder.Environment.IsDevelopment())));
        builder.Services.AddScoped<IPublicaciones, Publicaciones>();
        builder.Services.AddScoped<DecidirVersion>();
        if (builder.Environment.IsDevelopment())
        {
            builder.Services.AddScoped<IDgcp, GeneracionesDgcp>();
            builder.Services.AddScoped<ExportarDgcp>();
        }
        builder.Services.AddScoped<ICabeceras, Cabeceras>();
        builder.Services.AddScoped<AdministrarCabeceras>();
        builder.Services.AddScoped<ILineas, Lineas>();
        builder.Services.AddScoped<AdministrarLineas>();
        builder.Services.AddScoped<IImportaciones, Importaciones>();
        builder.Services.AddScoped<ImportarLineas>();
        builder.Services.AddScoped<ICatalogo, Catalogo>();
        builder.Services.AddScoped<IImportadorCatalogo, ImportadorCatalogo>();
        builder.Services.AddScoped<AdministrarCatalogo>();
    }
}
