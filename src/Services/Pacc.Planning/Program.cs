using Pacc.Api.Bootstrap;
using Pacc.Api.Endpoints;
using Pacc.Services;

var builder = WebApplication.CreateBuilder(args);
builder.AddService(administrar: false);
builder.AddPlanificacion();

var app = builder.Build();
app.UseService("postgres");
app.MapPeriodos();
app.MapCatalogo();
app.MapPresupuesto();
app.MapCabeceras();
app.MapTransiciones();
app.MapConsolidaciones();
app.MapVersiones();
if (app.Environment.IsDevelopment())
    app.MapDgcp();
app.Run();
