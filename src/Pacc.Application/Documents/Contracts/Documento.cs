using System.Text.Json.Serialization;

namespace Pacc.Application.Documents.Contracts;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record RegistrarCarga(Guid ReferenciaOperacion, [property: JsonRequired] long RevisionEsperada, string Nombre,
    int Longitud, string Sha256, DateOnly? VigenteDesde = null, DateOnly? VigenteHasta = null);

public sealed record Documento(long ExpedienteId, Guid DocumentoId, Guid ReferenciaOperacion, string Nombre,
    int Longitud, string Sha256, DateOnly? VigenteDesde, DateOnly? VigenteHasta, string Vigencia,
    long RevisionEsperada, long RevisionActual, long? Version, DateTimeOffset Registrada, DateTimeOffset? Confirmada,
    string EstadoCarga, string EstadoObjeto, bool Descargable);

public sealed record HistorialDocumental(Documento[] Documentos, long? Siguiente);
public sealed record Descarga(string Nombre, byte[] Contenido);
