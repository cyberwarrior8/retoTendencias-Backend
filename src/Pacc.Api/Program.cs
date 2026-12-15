using Pacc.Api.Bootstrap;

var builder = WebApplication.CreateBuilder(args);
builder.AddLocalHealth();
var app = builder.Build();
app.MapLocalHealth();
app.Run();
