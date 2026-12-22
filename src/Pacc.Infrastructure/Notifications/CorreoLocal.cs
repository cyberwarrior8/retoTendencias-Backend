using System.Net.Mail;
using System.Net.Sockets;
using Pacc.Application.Notifications.Contracts;

namespace Pacc.Infrastructure.Notifications;

// Simulador de desarrollo. No acepta un host externo, cuerpo libre ni enlaces recibidos del cliente.
public sealed class CorreoLocal(int puerto)
{
    public const int PuertoPredeterminado = 11025;

    public async Task<string?> EnviarAsync(Entrega entrega, CancellationToken ct)
    {
        using var limite = CancellationTokenSource.CreateLinkedTokenSource(ct);
        limite.CancelAfter(TimeSpan.FromSeconds(5));
        try
        {
            using var mensaje = new MailMessage();
            mensaje.From = new MailAddress("notificaciones@pacc.example.invalid");
            mensaje.To.Add(new MailAddress(entrega.Destino));
            mensaje.Subject = "PACC · Nuevo aviso";
            mensaje.Body = "Tiene una actualización en PACC. Inicie sesión para consultar sus avisos.";
            using var cliente = new SmtpClient("127.0.0.1", puerto) { UseDefaultCredentials = false };
            await cliente.SendMailAsync(mensaje, limite.Token);
            return null;
        }
        catch (FormatException) { return "SMTP_RECHAZADO"; }
        catch (ArgumentException) { return "SMTP_RECHAZADO"; }
        catch (SmtpException ex) when (ex.GetBaseException() is SocketException
        { SocketErrorCode: SocketError.ConnectionRefused })
        {
            return "SMTP_NO_DISPONIBLE";
        }
        catch (SmtpException ex) when ((int)ex.StatusCode >= 400) { return "SMTP_RECHAZADO"; }
        catch (Exception ex) when (ex is SmtpException or IOException or OperationCanceledException)
        {
            // Una desconexión después de DATA podría ocultar una aceptación del servidor.
            return "ENTREGA_INCIERTA";
        }
    }
}
