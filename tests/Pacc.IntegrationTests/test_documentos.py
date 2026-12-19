"""BE-07-04. Dos instituciones, recibos y versiones verificadas en MinIO real."""
from concurrent.futures import ThreadPoolExecutor
import unittest
from uuid import uuid4

from escenario_aprobacion import A, ADMIN, B, USERS
from escenario_compras import COMPRAS, SEGUNDO
from escenario_documentos import AlmacenTemporal, EscenarioDocumentos, intencion
from test_envio import CONTEXT, balances


class Documentos(EscenarioDocumentos):
    def test_documentos(self):
        self.almacen = AlmacenTemporal()
        with self.almacen.provision() as self.server_config:
            self.ejecutar("034_documentos", self.check_flow)

    def check_flow(self, db):
        before = balances(db)
        doc = str(uuid4())
        content = "Acta sintética\n".encode()
        first = intencion(content, vigenteDesde="2001-01-01", vigenteHasta="2002-12-31")
        self.validar_entrada(doc, first, content)
        with ThreadPoolExecutor(2) as pool:
            pending, replay = pool.map(lambda _: self.register(doc, first), range(2))
        self.assertEqual(replay, pending)
        self.assertEqual((pending["estadoCarga"], pending["estadoObjeto"], pending["vigencia"],
                          pending["version"], pending["descargable"]), ("pendiente", "pendiente", "sin_confirmar", None, False))
        self.assertEqual(pending["sha256"], first["sha256"].upper())
        self.assertEqual(self.register(doc, first | {"nombre": "Otro.txt"}, 409)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.confirm(first, 409)["code"], "ESTADO_CARGA_INVALIDO")
        self.assertEqual(self.request(SEGUNDO, 200, self.documents)["documentos"], [])
        self.assertEqual(self.upload(first, content[:-1], 422)["code"], "LONGITUD_INVALIDA")
        self.assertEqual(self.upload(first, b"a" * len(content), 422)["code"], "HUELLA_INVALIDA")
        self.assertEqual(self.receipt(first), pending)
        self.upload(first, content, 404, B)
        self.upload(first, content, 404, SEGUNDO)
        self.receipt(first, 404, SEGUNDO)
        self.confirm(first, 404, B)
        self.download(doc, 1, 404)

        competing = intencion(content)
        self.register(doc, competing)
        item = self.upload(first, content)
        self.assertEqual(self.upload(competing, content, 409)["code"], "REVISION_OBSOLETA")
        self.assertEqual((item["estadoCarga"], item["estadoObjeto"], item["vigencia"], item["version"],
                          item["revisionActual"], item["descargable"]), ("confirmada", "disponible", "vencida", 1, 1, True))
        self.assertEqual(self.upload(first, content), item)
        self.assertEqual(self.confirm(first), item)
        self.assertEqual(self.register(doc, first), item)
        self.assertEqual(self.download(doc, 1, actor=SEGUNDO), content)
        self.download(doc, 1, 404, B)
        self.download(doc, 1, 403, ADMIN)
        self.assertEqual(self.register(doc, intencion(content), 409)["code"], "REVISION_OBSOLETA")
        other = b"%PDF-1.7\n% demostracion\n%%EOF\n"
        next_data = intencion(other, 1, "Acta 2.pdf", vigenteDesde="9999-06-01", vigenteHasta="9999-07-01")
        self.register(doc, next_data)
        self.recuperar(db, doc, next_data, other, content)
        self.historial(db, doc, first, next_data, content, other)
        self.revocar(doc, other)
        self.incidencias(db, doc, first, next_data, other)
        self.assertEqual(balances(db), before)

    def validar_entrada(self, doc, data, content):
        for actor in (ADMIN, A):
            self.register(doc, data, 403, actor)
            self.request(actor, 403, self.documents)
        self.request(B, 404, self.documents)
        self.register(doc, data, 404, B)
        self.register(doc, data | {"tenantId": 202}, 400)
        self.register(doc, {k: v for k, v in data.items() if k != "revisionEsperada"}, 400)
        self.request(COMPRAS, 422, self.documents + "?limite=21")
        for patch in ({"nombre": "../Acta.txt"}, {"nombre": "Acta.exe"}, {"nombre": "Acta.txt\n"},
                      {"longitud": 5000001}, {"longitud": 0}, {"sha256": "00"}, {"revisionEsperada": -1},
                      {"vigenteHasta": "2000-01-01"}):
            self.register(doc, data | patch, 422)
        self.assertEqual(self.request(COMPRAS, 200, self.documents)["documentos"], [])
        for name, raw in (("No.pdf", content), ("No.txt", b"\x00texto"), ("No.txt", b"\x80"),
                          ("No.txt", b"%PDF-1.7\n%%EOF\n")):
            invalid = intencion(raw, nombre=name)
            self.register(str(uuid4()), invalid)
            self.assertEqual(self.upload(invalid, raw, 422)["code"], "FORMATO_NO_ADMITIDO")
            self.assertFalse(self.receipt(invalid)["descargable"])

    def recuperar(self, db, doc, data, content, original):
        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo CHECK (accion<>'AdjuntarDocumento') NOT VALID")
        try:
            self.assertEqual(self.upload(data, content, 503)["code"], "AUDITORIA_NO_DISPONIBLE")
        finally:
            db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")
        check = f"SELECT version_objeto FROM pacc.carga_documento WHERE operacion='{data['referenciaOperacion']}'"
        version = db.sql(check)
        self.assertTrue(version)
        pending = self.receipt(data)
        self.assertEqual((pending["estadoCarga"], pending["estadoObjeto"], pending["version"], pending["descargable"]),
                         ("por_confirmar", "verificado", None, False))
        self.download(doc, 2, 404)
        self.assertEqual(self.download(doc, 1), original)
        self.assertEqual(len(self.request(SEGUNDO, 200, self.documents)["documentos"]), 1)
        with ThreadPoolExecutor(2) as pool:
            item, retry = pool.map(lambda _: self.confirm(data), range(2))
        self.assertEqual(item, retry)
        self.assertEqual((item["version"], item["vigencia"], item["descargable"]), (2, "futura", True))
        self.assertEqual(db.sql(check), version)

    def historial(self, db, doc, first, second, original, current):
        for version, content in ((1, original), (2, current), (1, original)):
            self.assertEqual(self.download(doc, version), content)
        page = self.request(SEGUNDO, 200, self.documents + "?limite=1")
        self.assertEqual(page["documentos"], [self.receipt(second)])
        last = self.request(SEGUNDO, 200, self.documents + f"?limite=1&antesDe={page['siguiente']}")
        self.assertEqual(last, {"documentos": [self.receipt(first)], "siguiente": None})
        self.assertEqual(last["documentos"][0]["revisionActual"], 2)
        self.assertEqual(db.sql("""SELECT count(DISTINCT version_objeto) FROM pacc.carga_documento;
            SELECT count(*) FROM pacc.evento_auditoria WHERE accion='AdjuntarDocumento';
            SELECT has_table_privilege('pacc_app','pacc.carga_documento','INSERT,UPDATE,DELETE')"""), "2\n2\nf")
        self.assertEqual(db.sql(CONTEXT.replace("'101'", "'202'") +
                                "SELECT count(*) FROM pacc.carga_documento", "pacc_app"), "0")

    def revocar(self, doc, content):
        data = intencion(content, 2, "Copia.pdf")
        self.register(doc, data, actor=SEGUNDO)
        user = f"{USERS}/{self.users[SEGUNDO]}"
        revision = self.request(ADMIN, 200, user)["revision"]
        self.request(ADMIN, 200, user + "/permisos", "PUT",
                     {"rol": "compras", "permisos": ["compras.consultar"], "revisionEsperada": revision})
        self.upload(data, content, 403, SEGUNDO)
        self.confirm(data, 403, SEGUNDO)
        self.register(doc, data, 403, SEGUNDO)
        self.assertEqual(self.download(doc, 2, actor=SEGUNDO), content)

    def incidencias(self, db, doc, first, second, current):
        plain = intencion(b"Vigente", vigenteDesde="0001-01-01", vigenteHasta="9999-12-31")
        self.register(str(uuid4()), plain)
        row = self.upload(plain, b"Vigente")
        self.assertEqual((row["vigencia"], row["vigenteDesde"], row["vigenteHasta"]),
                         ("vigente", "0001-01-01", "9999-12-31"))
        self.assertEqual(db.sql(f"""SELECT desde,hasta,isfinite(desde),isfinite(hasta)
            FROM pacc.carga_documento WHERE operacion='{plain["referenciaOperacion"]}'"""),
            "0001-01-01|9999-12-31|t|t")
        with self.pasarela_404(db) as gateway:
            for code in ("NoSuchBucket", None, "NoSuchKey", "NoSuchVersion"):
                with self.subTest(error_s3=code):
                    gateway.error_code = code
                    missing = code in ("NoSuchKey", "NoSuchVersion")
                    row = self.receipt(second)
                    self.assertEqual(row["estadoObjeto"], "ausente" if missing else "no_disponible")
                    self.assertFalse(row["descargable"])
                    self.assertEqual(self.download(doc, 2, 409 if missing else 503)["code"],
                                     "OBJETO_AUSENTE" if missing else "OBJETO_NO_DISPONIBLE")
        self.assertEqual(self.download(doc, 2), current)
        self.almacen.remove_version(db, first["referenciaOperacion"])
        missing = self.receipt(first)
        self.assertEqual((missing["estadoObjeto"], missing["descargable"]), ("ausente", False))
        self.assertEqual(self.download(doc, 1, 409)["code"], "OBJETO_AUSENTE")
        self.assertEqual(self.download(doc, 2), current)
        lost = intencion(b"Interrumpida", 2)
        self.register(doc, lost)
        self.almacen.stop()
        self.assertEqual(self.upload(lost, b"Interrumpida", 503)["code"], "CARGA_INCOMPLETA")
        pending = self.receipt(lost)
        self.assertEqual((pending["estadoCarga"], pending["estadoObjeto"], pending["descargable"]),
                         ("incompleta", "sin_referencia", False))
        self.assertEqual(self.receipt(second)["estadoObjeto"], "no_disponible")
        self.assertEqual(self.download(doc, 2, 503)["code"], "OBJETO_NO_DISPONIBLE")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.carga_documento WHERE estado='confirmada'"), "3")


if __name__ == "__main__":
    unittest.main()
