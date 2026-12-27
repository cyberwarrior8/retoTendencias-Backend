using Microsoft.Extensions.Caching.Memory;

namespace Pacc.Api.Bootstrap;

// La referencia solo transporta la sigla entre dos orígenes. Nunca acredita una sesión ni una membresía.
internal sealed class SeleccionesAcceso : IDisposable
{
    private readonly MemoryCache cache = new(new MemoryCacheOptions { SizeLimit = 4096 });

    public bool Guardar(Guid id, string codigo)
    {
        cache.Set(id, codigo, new MemoryCacheEntryOptions().SetSize(1).SetAbsoluteExpiration(TimeSpan.FromMinutes(5)));
        return Leer(id) == codigo;
    }

    public string? Leer(Guid id) => cache.Get<string>(id);

    public void Dispose() => cache.Dispose();
}
