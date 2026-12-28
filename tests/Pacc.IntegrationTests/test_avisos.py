"""BE-08-01. El SMTP de ensayo se inicia y detiene sin tocar el servicio del operador."""
import errno
import json
import re
import socket
import subprocess
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import URLError

from escenario_aprobacion import A, ADMIN, AJENO, B, DIRECTOR, OTRO, PRESUPUESTO, EscenarioAprobacion
from escenario_smtp import PuertoOcupado, ensayar_sin_smtp, rechazado
from test_cabeceras import dev, operation
from test_envio import CONTEXT

NOTICES = "/api/v1/avisos"


def wait_for(probe, timeout=18, *, timeout_error=AssertionError):
    deadline = time.monotonic() + timeout
    while True:
        value = probe()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise timeout_error("El simulador o la entrega no alcanzaron el estado esperado")
        time.sleep(0.2)


def esperar_rechazo(port, timeout=18):
    wait_for(lambda: rechazado(port), timeout, timeout_error=PuertoOcupado)


def conflicto_docker(error, port):
    detail = (error.stderr or "").lower()
    if error.returncode != 125 or not re.search(rf"127\.0\.0\.1:{port}(?!\d)", detail):
        return False
    if any(cause in detail for cause in (
            "port is already allocated", "address already in use", "only one usage of each socket address")):
        return True
    # Docker Desktop puede traducir el error de bind del sistema operativo.
    if "bind:" in detail:
        try:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))
        except OSError as exc:
            return exc.errno in (errno.EADDRINUSE, 10048)
    return False


class PreparacionSmtp(unittest.TestCase):
    def test_solo_repite_el_conflicto_del_puerto_smtp_de_docker(self):
        case = Avisos()
        case.port, case.image = 23456, "mailpit"
        for reason, expected in (
            ("Bind for 127.0.0.1:23456 failed: port is already allocated", PuertoOcupado),
            ("listen tcp 127.0.0.1:23456: bind: address already in use", PuertoOcupado),
            ("Bind for 127.0.0.1:23457 failed: port is already allocated", subprocess.CalledProcessError),
            ("image unavailable", subprocess.CalledProcessError),
        ):
            error = subprocess.CalledProcessError(125, "docker run", stderr=reason)
            with patch("subprocess.check_output", side_effect=error), self.assertRaises(expected):
                case.start_mail()

    def test_conflicto_de_docker_con_error_localizado(self):
        with socket.socket() as held:
            held.bind(("127.0.0.1", 0))
            port = held.getsockname()[1]
            message = f"listen tcp 127.0.0.1:{port}: bind: dirección en uso"
            error = subprocess.CalledProcessError(125, "docker run", stderr=message)
            self.assertTrue(conflicto_docker(error, port))
        self.assertFalse(conflicto_docker(error, port))

    def test_tras_mailpit_no_se_exige_bind_durante_time_wait(self):
        with patch("socket.socket", side_effect=AssertionError("bind inesperado")), patch(
                "socket.create_connection", side_effect=ConnectionRefusedError()) as connection:
            esperar_rechazo(12345, timeout=0)
        connection.assert_called_once_with(("127.0.0.1", 12345), timeout=3)

    def test_ocupacion_tras_detener_mailpit(self):
        for outcomes, expected in (([False, True], 2), ([False] * 3, 3)):
            case = Mock()
            case.ejecutar.side_effect = lambda migration, start: start(object())
            with patch("escenario_smtp.rechazado", return_value=True), patch(
                    __name__ + ".rechazado", side_effect=outcomes):
                def run():
                    ensayar_sin_smtp(case, {}, lambda db: esperar_rechazo(case.port, timeout=0))

                if outcomes[-1]:
                    run()
                else:
                    self.assertRaises(PuertoOcupado, run)
            self.assertEqual(case.ejecutar.call_count, expected)

    def test_solo_acepta_rechazo_explicito(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            self.assertFalse(rechazado(port))
        self.assertTrue(rechazado(port))
        for error in (TimeoutError(), ConnectionResetError()):
            with patch("socket.create_connection", side_effect=error):
                self.assertFalse(rechazado(port))

    def test_repite_solo_la_preparacion_con_entornos_separados(self):
        case, flow = Mock(), Mock()
        case.ejecutar.side_effect = lambda migration, start: start(object())
        with patch("escenario_smtp.rechazado", side_effect=[False, True]):
            ensayar_sin_smtp(case, {}, flow)
        self.assertEqual(case.ejecutar.call_count, 2)
        flow.assert_called_once()
        case.reset_mock()
        with patch("escenario_smtp.rechazado", return_value=False), self.assertRaises(PuertoOcupado):
            ensayar_sin_smtp(case, {}, flow)
        self.assertEqual(case.ejecutar.call_count, 3)
        flow.assert_called_once()
        case.reset_mock()
        flow.side_effect = AssertionError("Entrega incierta")
        with patch("escenario_smtp.rechazado", return_value=True), self.assertRaisesRegex(AssertionError, "incierta"):
            ensayar_sin_smtp(case, {}, flow)
        case.ejecutar.assert_called_once()


class Avisos(EscenarioAprobacion):
    def test_avisos(self):
        self.image = subprocess.check_output(dev.COMPOSE + ["config", "--images", "mailpit"],
                                             cwd=dev.ROOT, text=True).strip()
        # Descargar antes de que empiece el plazo de los reintentos de correo.
        if subprocess.run(["docker", "image", "inspect", self.image], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode:
            subprocess.run(["docker", "pull", self.image], check=True)
        self.container = None
        try:
            ensayar_sin_smtp(self, {"Avisos__TodasActivas": "true"}, self.check_flow)
        finally:
            self.stop_mail()

    def smtp_ready(self):
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=2) as connection:
                with connection.makefile("rb") as stream:
                    return stream.readline(512).startswith(b"220 ")
        except OSError:
            return False

    def start_mail(self):
        address = f"127.0.0.1:{self.port}"
        try:
            self.container = subprocess.check_output(["docker", "run", "--rm", "-d",
                "-p", address + ":1025", "-p", "127.0.0.1::8025", self.image],
                stderr=subprocess.PIPE, encoding="utf-8", errors="replace").strip()
        except subprocess.CalledProcessError as error:
            # Entre la prueba y docker run otro proceso puede tomar este puerto concreto.
            if conflicto_docker(error, self.port):
                raise PuertoOcupado(address) from error
            if hasattr(error, "add_note"):
                error.add_note(error.stderr or "No se pudo iniciar el simulador de correo")
            raise
        address = subprocess.check_output(["docker", "port", self.container, "8025/tcp"], text=True)
        self.ui = int(address.strip().rsplit(":", 1)[1])
        wait_for(self.smtp_ready)
        wait_for(self.messages)

    def recover_mail(self, db, notice_id):
        # El trabajador usa FOR UPDATE SKIP LOCKED. Bloquear solo este aviso mientras
        # arranca Docker preserva la fecha original de reintento y evita agotar los intentos.
        command = db.command + ["psql", "-X", "-qtA", "-v", "ON_ERROR_STOP=1",
                                "-U", "pacc_migration", "-d", "pacc"]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as session:
            session.stdin.write(f"""BEGIN;
                SET LOCAL statement_timeout='5s';
                SELECT count(*) FROM (SELECT 1 FROM pacc.aviso
                    WHERE tenant_id=101 AND aviso_id={int(notice_id)} AND estado_correo='fallido'
                        AND intentos=1 FOR UPDATE) AS aviso;
            """)
            session.stdin.flush()
            self.assertEqual(session.stdout.readline().strip(), "1", "Falta el aviso pendiente de reintento")
            self.start_mail()
            session.communicate("COMMIT;\n", timeout=10)
            self.assertEqual(session.returncode, 0)

    def stop_mail(self):
        if self.container:
            subprocess.run(["docker", "stop", self.container], check=True, stdout=subprocess.DEVNULL)
            self.container = None

    def messages(self):
        try:
            with dev.HTTP.open(f"http://127.0.0.1:{self.ui}/api/v1/messages", timeout=2) as response:
                return json.load(response)
        except (URLError, ConnectionError):
            return None

    def status(self, user, path, state):
        def read():
            response = self.request(user, 200, path)
            self.assertNotEqual(response["estadoCorreo"], "incierto", "SMTP perdió la confirmación de entrega")
            return response if response["estadoCorreo"] == state else None
        return wait_for(read)

    def check_flow(self, db):
        gestion = NOTICES + "/gestion"
        self.request(ADMIN, 403, NOTICES)
        self.request(DIRECTOR, 403, gestion)
        self.request(B, 403, gestion)
        self.assertEqual(self.request(ADMIN, 200, gestion), {"sinAsignar": 0, "pendientes": 0, "fallidos": 0})
        self.request(DIRECTOR, 422, NOTICES + "?limite=101")
        self.request(DIRECTOR, 422, NOTICES + "?antesDe=0")
        # El primer intento falla con el simulador apagado. El aviso ya está disponible.
        self.asignar(None)
        route = self.enviar()
        self.assertEqual(self.request(ADMIN, 200, gestion), {"sinAsignar": 1, "pendientes": 0, "fallidos": 0})
        self.assertEqual(self.request(DIRECTOR, 200, NOTICES)["noLeidos"], 0)
        self.asignar(DIRECTOR)
        self.asignar(DIRECTOR)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.aviso"), "1")
        self.assertEqual(self.request(DIRECTOR, 200, NOTICES)["noLeidos"], 1)
        rid = route.rsplit("/", 1)[1]
        [first] = self.request(DIRECTOR, 200, NOTICES)["avisos"]
        path = NOTICES + "/" + str(first["id"])
        self.assertEqual(self.status(DIRECTOR, path, "fallido")["intentos"], 1)
        self.recover_mail(db, first["id"])
        self.assertEqual((first["accion"], first["revision"], first["requerimientoId"]),
                         ("EnviarRevision", 3, rid))
        self.assertEqual(first["enlace"], route + "/cronologia")
        self.assertEqual(first["contexto"]["departamento"], "D1 - Departamento A1")
        self.assertEqual(set(first["contexto"]), {"departamento", "desde", "hasta"})
        self.assertEqual(self.request(DIRECTOR, 200, first["enlace"])[-1]["estado"], "en_revision")
        self.assertIsNone(first["leido"])
        for user in (A, B, AJENO, OTRO, PRESUPUESTO):
            self.assertEqual(self.request(user, 200, NOTICES)["avisos"], [])
            self.request(user, 404, path)
            self.request(user, 404, path + "/lectura", "PUT")
        self.assertEqual(self.status(DIRECTOR, path, "enviado")["intentos"], 2)
        inbox = self.messages()
        self.assertEqual(inbox["total"], 1)
        self.assertEqual(inbox["messages"][0]["To"][0]["Address"], DIRECTOR + "@example.invalid")
        self.assertNotIn(rid, str(inbox))
        read = self.request(DIRECTOR, 200, path + "/lectura", "PUT")
        self.assertTrue(read["leido"])
        self.assertEqual(self.request(DIRECTOR, 200, NOTICES)["noLeidos"], 0)
        self.assertEqual(self.request(DIRECTOR, 200, path + "/lectura", "PUT"), read)
        self.assertEqual(self.request(DIRECTOR, 200, path), read)
        self.asignar(OTRO)
        self.request(DIRECTOR, 404, path)
        self.request(OTRO, 404, path)
        [other] = self.request(OTRO, 200, NOTICES)["avisos"]
        self.status(OTRO, NOTICES + "/" + str(other["id"]), "enviado")
        self.request(DIRECTOR, 404, first["enlace"])
        db.sql(f"SELECT pacc.publicar_aviso(101,{self.draft['ejercicioId']},'{rid}',3)")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.aviso"), "2")
        self.asignar(DIRECTOR)
        self.assertEqual(self.request(OTRO, 200, NOTICES)["noLeidos"], 0)
        self.assertEqual(self.request(DIRECTOR, 200, path), read)
        second = self.enviar()
        page = self.request(DIRECTOR, 200, NOTICES + "?limite=1")
        [latest] = page["avisos"]
        self.assertEqual(page["siguiente"], latest["id"])
        self.assertEqual(latest["requerimientoId"], second.rsplit("/", 1)[1])
        last = self.request(DIRECTOR, 200, NOTICES + "?limite=1&antesDe=" + str(page["siguiente"]))
        self.assertEqual(last["avisos"], [read])
        self.assertIsNone(last["siguiente"])
        empty = self.request(DIRECTOR, 200, NOTICES + "?antesDe=" + str(read["id"]))
        self.assertEqual(empty, {"noLeidos": 1, "avisos": [], "siguiente": None})
        self.status(DIRECTOR, NOTICES + "/" + str(latest["id"]), "enviado")
        self.assertEqual(self.messages()["total"], 3)

        # La aprobación permanece confirmada aunque se agoten los reintentos.
        self.stop_mail()
        # Docker puede tardar en retirar la publicación del puerto.
        esperar_rechazo(self.port)
        approve = operation({"accion": "AprobarArea", "revisionEsperada": 3})
        receipt = self.request(DIRECTOR, 200, route + "/acciones", "POST", approve)
        self.assertEqual(receipt["estado"], "aprobado_area")
        self.assertEqual(self.request(DIRECTOR, 200, route + "/acciones", "POST", approve), receipt)
        db.sql(f"SELECT pacc.publicar_aviso(101,{self.draft['ejercicioId']},'{rid}',4)")
        [notice] = self.request(PRESUPUESTO, 200, NOTICES)["avisos"]
        target = NOTICES + "/" + str(notice["id"])
        self.assertEqual(self.status(PRESUPUESTO, target, "agotado")["intentos"], 3)
        self.assertEqual(self.request(PRESUPUESTO, 200, notice["enlace"])[-1]["estado"], "aprobado_area")
        self.assertEqual(db.sql(f"""SELECT string_agg(resultado,',' ORDER BY numero) FROM pacc.intento_correo
            WHERE tenant_id=101 AND aviso_id={notice['id']} AND causa='SMTP_NO_DISPONIBLE'"""),
            "fallido,fallido,agotado")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='AprobarArea'"), "1")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.aviso"), "4")
        self.assertEqual(self.request(ADMIN, 200, gestion)["fallidos"], 1)
        self.start_mail()
        observe = operation({"accion": "Observar", "revisionEsperada": 4, "motivo": "Explicar precio de referencia",
                             "ubicacion": {"seccion": "linea", "linea": 1}})
        self.request(PRESUPUESTO, 200, route + "/acciones", "POST", observe)
        [back] = self.request(A, 200, NOTICES)["avisos"]
        self.assertEqual(back["accion"], "Observar")
        event = self.request(A, 200, route + "/cronologia")[-1]
        self.assertEqual((event["revision"], event["motivo"], event["ubicacion"]),
                         (back["revision"], observe["motivo"], "Línea 1"))
        self.status(A, NOTICES + "/" + str(back["id"]), "enviado")
        inbox = self.messages()
        self.assertEqual(inbox["total"], 1)
        self.assertEqual(inbox["messages"][0]["To"][0]["Address"], A + "@example.invalid")
        self.assertNotIn("Explicar precio", str(inbox))

        # El fallo de auditoría revierte también el aviso y su solicitud de correo.
        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo CHECK (accion<>'Rechazar') NOT VALID")
        self.request(DIRECTOR, 503, second + "/acciones", "POST",
                     operation({"accion": "Rechazar", "revisionEsperada": 3, "motivo": "Prueba"}))
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.aviso"), "5")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")

        # El destinatario que realizó el último envío recibe también el resultado presupuestario.
        self.request(DIRECTOR, 200, second + "/acciones", "POST",
                     operation({"accion": "AprobarArea", "revisionEsperada": 3}))
        pending = self.request(PRESUPUESTO, 200, NOTICES)["avisos"][0]
        self.status(PRESUPUESTO, NOTICES + "/" + str(pending["id"]), "enviado")
        approved = operation({"accion": "AprobarPresupuesto", "revisionEsperada": 4})
        self.request(PRESUPUESTO, 200, second + "/acciones", "POST", approved)
        self.request(PRESUPUESTO, 200, second + "/acciones", "POST", approved)
        final, previous = self.request(A, 200, NOTICES)["avisos"]
        self.assertEqual((final["accion"], final["revision"]), ("AprobarPresupuesto", 5))
        self.assertEqual(previous["id"], back["id"])
        self.status(A, NOTICES + "/" + str(final["id"]), "enviado")
        self.assertEqual(self.messages()["total"], 3)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_aviso"), "6")
        self.asignar(OTRO)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.aviso"), "7")
        # Revocar y restituir la facultad de decisión con una etapa abierta.
        uid = self.users[OTRO]
        def grant(permissions):
            user = self.request(ADMIN, 200, f"/api/v1/usuarios/{uid}")
            self.request(ADMIN, 200, f"/api/v1/usuarios/{uid}/permisos", "PUT",
                         {"rol": "director", "revisionEsperada": user["revision"], "permisos": permissions})
        grant([p for p in self.grants["director"] if p != "aprobaciones.aprobar_area"])
        db.sql(CONTEXT + """UPDATE pacc.techo SET monto=40.06,revision=revision+1
                            WHERE tenant_id=101 AND fuente_id IS NOT NULL""")
        self.enviar()
        self.assertEqual(self.request(ADMIN, 200, gestion)["sinAsignar"], 1)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.aviso"), "7")
        period = f"/api/v1/periodos/{self.draft['periodoId']}/estado"
        self.request(ADMIN, 200, period, "PUT", {"accion": "suspender", "motivo": "Revisión institucional", "revisionEsperada": 1})
        self.assertEqual(self.request(ADMIN, 200, gestion)["sinAsignar"], 0)
        grant(self.grants["director"])
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.aviso"), "7")
        db.sql("UPDATE pacc.rol_delegable SET ambito='institucion' WHERE rol='director'")
        self.request(ADMIN, 200, period, "PUT", {"accion": "reanudar", "motivo": "Revisión institucional", "revisionEsperada": 2})
        self.assertEqual(self.request(ADMIN, 200, gestion)["sinAsignar"], 1)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.aviso"), "7")
        db.sql("UPDATE pacc.rol_delegable SET ambito='departamento' WHERE rol='director'")
        self.assertEqual(self.request(ADMIN, 200, gestion)["sinAsignar"], 0)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.aviso"), "8")
        self.assertEqual(self.request(OTRO, 200, NOTICES)["noLeidos"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
