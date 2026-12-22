"""Pruebas del perímetro con puertos independientes y una base sintética."""
import json
import os
from unittest.mock import patch
from pathlib import Path
import socket
import sys
import unittest
from urllib.error import HTTPError
from urllib.request import Request

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "infra"), str(ROOT / "tests/Pacc.IntegrationTests")]
from services import HTTP, cluster, stop, wait_alive
from local_db import database
from dev import service_config


class Gateway(unittest.TestCase):
    def request(self, path, expected, body=None):
        request = Request(self.base + path, data=None if body is None else json.dumps(body).encode(),
                          headers={"Content-Type": "application/json"})
        try:
            response = HTTP.open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            value = json.load(response)
            self.assertEqual(response.status, expected, value)
            return value

    def test_configuracion_local(self):
        with patch.dict(os.environ, {"PLANES__PUBLICACIONINTERNA": "false", "Avisos__Puerto": "1026",
                                     "Reportes__Fuente": "prueba.ttf", "Oidc__Origin": "https://otro.invalid"}):
            config = service_config({"PG_APP": "demo", "OIDC_USERS": "demo"})
        self.assertEqual(config["Planes__PublicacionInterna"], "false")
        self.assertEqual(config["Avisos__Puerto"], "1026")
        self.assertEqual(config["Reportes__Fuente"], "prueba.ttf")
        self.assertEqual(config["Oidc__Origin"], "http://localhost:5173")

    def test_servicios_y_directorio(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        with database() as db, cluster(self.base, {"ConnectionStrings__Pacc": db.connection_string}) as processes:
            self.assertEqual(len({p.pid for p in processes.values()}), 5)
            self.assertEqual(self.request("/health/ready", 200), {"status": "ready"})
            contract = self.request("/openapi/v1.json", 200)
            self.assertNotIn("/api/v1/ejemplos/requerimientos/{id}", contract["paths"])
            self.assertNotIn("ContratoLocal", contract["components"]["securitySchemes"])
            headers = contract["paths"]["/api/v1/sesion"]["get"]["parameters"]
            self.assertTrue(next(h for h in headers if h["name"] == "X-Pacc-Entrada")["required"])
            prefix = "/api/v1/"
            for route in ["instituciones", "reportes/compras", "compras/procesos", "requerimientos"]:
                self.assertEqual(self.request(prefix + route, 401)["code"], "SESION_REQUERIDA")
            self.request(prefix + "otros", 404)
            lookup = prefix + "acceso/institucion"

            def search(name, expected):
                self.assertEqual(self.request(lookup, 200, {"institucion": name}), {"codigo": expected})

            search(" a ", "A")
            search(" Institución B ", "B")
            search("Institución", None)
            search("No existe", None)
            self.request(lookup, 400, {"institucion": " "})
            db.sql("UPDATE pacc.institucion SET activa=false WHERE tenant_id=202")
            search("B", None)
            db.sql("UPDATE pacc.institucion SET activa=true, nombre='Institución A' WHERE tenant_id=202")
            search("Institución A", None)
            db.sql("UPDATE pacc.institucion SET nombre='A' WHERE tenant_id=202")
            search("A", None)
            search("Institución A", "A")
            db.sql("UPDATE pacc.institucion SET nombre='Institución B' WHERE tenant_id=202")
            stop(processes["Reporting"])
            self.assertEqual(self.request("/health/ready", 503)["services"], ["Reporting"])
            self.assertEqual(self.request(prefix + "reportes/compras", 503)["code"], "DEPENDENCIA_NO_DISPONIBLE")
            search("A", "A")
            identity = processes["Identity"].pid
            processes.recover()
            url, settings = processes.settings["Reporting"]
            wait_alive(url, settings["GatewayKey"], processes["Reporting"])
            self.assertEqual(self.request("/health/ready", 200), {"status": "ready"})
            self.assertEqual(processes["Identity"].pid, identity)


if __name__ == "__main__":
    unittest.main()
