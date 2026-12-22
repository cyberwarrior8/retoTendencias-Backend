using Pacc.Api.Bootstrap;
using Pacc.Api.Endpoints;
using Pacc.Services;

var builder = WebApplication.CreateBuilder(args);
builder.AddService(administrar: true);
builder.AddAdministracion();

var app = builder.Build();
app.UseService("postgres", "keycloak");
app.MapSesion();
app.MapInstituciones();
app.MapUsuarios();
app.MapOrganizacion();
app.Run();
