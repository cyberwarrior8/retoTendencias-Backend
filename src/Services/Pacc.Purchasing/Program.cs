using Pacc.Api.Bootstrap;
using Pacc.Api.Endpoints;
using Pacc.Services;

var builder = WebApplication.CreateBuilder(args);
builder.AddService(administrar: false);
builder.AddCompras();
builder.AddArchivos();

var app = builder.Build();
app.UseService("postgres", "minio");
app.MapCompras();
app.MapDocumentos();
app.Run();
