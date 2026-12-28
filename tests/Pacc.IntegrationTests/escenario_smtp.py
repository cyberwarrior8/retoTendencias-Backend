"""QA-SMTP-01. La prueba necesita un rechazo TCP, no una entrega de resultado desconocido."""
import socket

HOST = "127.0.0.1"


class PuertoOcupado(Exception):
    """Solo la preparación del simulador puede reiniciar el entorno desechable."""


def rechazado(port):
    # En macOS un puerto ligado sin listen() puede agotar el plazo en vez de rechazar.
    try:
        with socket.create_connection((HOST, port), timeout=3):
            return False
    except ConnectionRefusedError:
        return True
    except OSError:
        return False


def comprobar_rechazo(port):
    # Solo el puerto nuevo debe admitir bind. Tras parar Mailpit puede quedar TIME_WAIT.
    try:
        with socket.socket() as probe:
            probe.bind((HOST, port))
    except OSError as error:
        raise PuertoOcupado(f"El puerto de ensayo {port} ya está en uso") from error
    if not rechazado(port):
        raise PuertoOcupado(f"No se confirmó el rechazo SMTP local en {port}")


def ensayar_sin_smtp(case, config, flow):
    for attempt in range(3):
        # Evitar que los servicios temporales tomen el puerto durante su arranque.
        with socket.socket() as reserved:
            reserved.bind((HOST, 0))
            case.port = reserved.getsockname()[1]
            case.server_config = config | {"Avisos__Puerto": str(case.port)}

            def start(db):
                reserved.close()
                comprobar_rechazo(case.port)
                flow(db)

            try:
                case.ejecutar("026_avisos", start)
                return
            except PuertoOcupado:
                # Cada llamada a ejecutar crea una base, identidades y servicios nuevos.
                if attempt == 2:
                    raise
