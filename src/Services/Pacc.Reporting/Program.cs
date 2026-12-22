using Pacc.Api.Bootstrap;
using Pacc.Api.Endpoints;
using Pacc.Services;

var builder = WebApplication.CreateBuilder(args);
builder.AddService(administrar: false);
builder.AddInformes();
builder.AddAvisos();

var app = builder.Build();
app.UseService("postgres", "mailpit");
app.MapReportes();
app.MapAuditoria();
app.MapAvisos();
app.Run();
