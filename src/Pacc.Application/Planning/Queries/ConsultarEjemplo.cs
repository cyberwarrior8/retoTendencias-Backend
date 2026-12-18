using System.ComponentModel.DataAnnotations;
using FluentValidation;

namespace Pacc.Application.Planning.Queries;

public sealed record Consulta(string Id, string? RevisionEsperada);
public sealed record Resumen(string Id, string RevisionActual,
    [property: RegularExpression("^[A-Z]{3}$")] string Moneda,
    [property: RegularExpression(@"^(0|[1-9][0-9]{0,15})\.[0-9]{2}$")] string TotalAnual);
public enum Resultado { Correcto, SinPermiso, Ausente, Invalido, Conflicto }

public sealed record Respuesta(Resultado Estado, Resumen? Datos = null,
    IDictionary<string, string[]>? Errores = null);

public sealed class ValidarConsulta : AbstractValidator<Consulta>
{
    public ValidarConsulta()
    {
        RuleFor(c => c.Id).Matches(@"\AREQ-[A-Z]-[0-9]{2}\z")
            .WithMessage("Use el formato REQ-A-01.").OverridePropertyName("id");
        RuleFor(c => c.RevisionEsperada).Matches(@"\A[1-9][0-9]{0,17}\z")
            .WithMessage("Indique una revisión positiva de hasta 18 dígitos.")
            .OverridePropertyName("revisionEsperada");
    }
}

// Juego sintético de BE-01-01. El sujeto autenticado determina la membresía y el permiso.
public sealed class ConsultarEjemplo(IValidator<Consulta> validator)
{
    public Respuesta Ejecutar(string? sujeto, Consulta consulta)
    {
        var autorizado = sujeto switch
        {
            "planificador-a" => new Resumen("REQ-A-01", "3", "DOP", "75.00"),
            "planificador-b" => new Resumen("REQ-B-01", "1", "DOP", "0.00"),
            _ => null
        };
        if (autorizado is null)
            return new(Resultado.SinPermiso);

        var validacion = validator.Validate(consulta);
        if (!validacion.IsValid)
            return new(Resultado.Invalido, Errores: validacion.ToDictionary());
        if (autorizado.Id != consulta.Id)
            return new(Resultado.Ausente);
        if (consulta.RevisionEsperada is not null && consulta.RevisionEsperada != autorizado.RevisionActual)
            return new(Resultado.Conflicto);
        return new(Resultado.Correcto, autorizado);
    }
}
