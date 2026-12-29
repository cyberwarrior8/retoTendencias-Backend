"""DB-02-04. Catálogo institucional, cargas atómicas, recuperación y auditoría."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request

from local_db import database
from test_oidc import ROOT, dev, keycloak, server, sign_in, sync_playwright
import test_usuarios

ROOT_API = "/api/v1/catalogo"
ITEMS = ROOT_API + "/insumos"
BATCH = ROOT_API + "/importaciones"
REFS = ROOT_API + "/referencias"
COLUMNS = ("version_plantilla,codigo_insumo,nombre_insumo,descripcion_tecnica,codigo_unspsc,"
           "codigo_auxiliar,codigo_unidad,precio_referencia,estado,vigente_desde\n")
ROW = "PACC-CAT-V1,INS-0003,Resma de papel,,14111507,211101,RES,12.50,ACTIVO,2027-01-01\n"
FILE = (COLUMNS + ROW + ROW.replace("0003", "0004")).encode()


class Catalogo(unittest.TestCase):
    request = test_usuarios.Usuarios.request

    def upload(self, data, expected, reference="carga-01", user="admin", fmt="csv"):
        url = self.base + BATCH + "?formato=" + fmt + "&referenciaOperacion=" + reference
        req = Request(url, data=data, method="POST", headers={
            "Authorization": "Bearer " + self.tokens[user], "Content-Type": "application/octet-stream"
        })
        try:
            response = dev.HTTP.open(req, timeout=30)
        except HTTPError as error:
            response = error
        with response:
            body = json.load(response)
            self.assertEqual(response.status, expected, str(body)[:500])
            if expected >= 400:
                self.assertEqual(response.headers.get_content_type(), "application/problem+json")
                self.assertTrue(body["correlationId"])
            if expected == 422:
                self.assertEqual((body["estado"], body["confirmadas"]), ("RECHAZADO", 0))
            return body

    def test_catalogo(self):
        passwords = {key: secrets.token_hex(24) for key in ("USER_A", "USER_B", "ADMIN_A", "PLATFORM")}
        with tempfile.TemporaryDirectory(dir=dev.LOCAL) as tmp, database() as db:
            folder = Path(tmp)
            with keycloak(folder, passwords, lambda realm: realm.update(accessTokenLifespan=240)) as issuer, \
                    sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=os.environ.get("PACC_BROWSER") or None)
                directory = json.loads((ROOT / "tests/Fixtures/membresias.json").read_text(encoding="utf8"))
                directory["emisor"] = issuer
                grants = folder / "membresias.json"
                grants.write_text(json.dumps(directory))
                config = {"Oidc__Issuer": issuer, "Oidc__Audience": "pacc-api", "Oidc__ClientId": "pacc-spa",
                          "ConnectionStrings__Pacc": db.connection_string, "Oidc__MembershipsPath": str(grants),
                          "Oidc__UsersSecret": "", "NO_PROXY": "localhost,127.0.0.1"}
                with server("Development", config) as self.base:
                    accounts = [("admin", "admin-a", "ADMIN_A"), ("a", "planificador-a", "USER_A"),
                                ("b", "planificador-b", "USER_B"), ("platform", "plataforma", "PLATFORM")]
                    self.tokens = {alias: sign_in(browser, issuer, login, passwords[key])["access_token"]
                                   for alias, login, key in accounts}
                    browser.close()
                    self.maintenance()
                    self.imports(db, directory, grants)
                    self.references(db)

    def references(self, db):
        manage = REFS + "/gestion"
        data = {"tipo": "unidades", "codigo": "UND", "nombre": "Unidad A", "activo": True, "revisionEsperada": 0}
        self.request(manage, 403, user="a")
        self.request(manage, 403, data, "PUT", user="a")
        self.request(manage, 400, data | {"tenantId": 202}, "PUT")
        self.request(manage, 422, data | {"tipo": "unspsc"}, "PUT")
        self.request(manage, 422, data | {"nombre": "  "}, "PUT")
        self.request(manage, 400, {k: v for k, v in data.items() if k != "revisionEsperada"}, "PUT")
        for kind, code in (("unspsc", "10101010"), ("auxiliares", "A.10"), ("unidades", "UND")):
            change = data | {"tipo": kind, "codigo": code}
            self.assertEqual(self.request(manage, 200, change, "PUT")["revision"], 1)
            self.request(manage, 409, change, "PUT")
        rename = data | {"revisionEsperada": 1, "nombre": "Cambio incompleto"}
        self.request(manage, 400, {k: v for k, v in rename.items() if k != "activo"}, "PUT")
        self.assertIn({"codigo": "UND", "nombre": "Unidad A"}, self.request(REFS)["unidades"])
        item = {"codigo": "PRUEBA-GAP", "nombre": "Prueba", "codigoUnspsc": "10101010", "codigoAuxiliar": "A.10",
                "codigoUnidad": "UND", "precioReferencia": "1.00", "estado": "ACTIVO", "vigenteDesde": "2026-01-01",
                "referenciaOperacion": "gap03"}
        self.request(ITEMS, 201, item, "POST")
        update = data | {"nombre": "Unidad revisada", "activo": False, "revisionEsperada": 1}
        self.assertEqual(self.request(manage, 200, update, "PUT")["revision"], 2)
        self.request(manage, 409, update, "PUT")
        self.assertNotIn("UND", [r["codigo"] for r in self.request(REFS)["unidades"]])
        self.assertIn({"codigo": "UND", "nombre": "Unidad B"}, self.request(REFS, user="b")["unidades"])
        self.assertIn(False, [r["activo"] for r in self.request(manage) if r["codigo"] == "UND"])
        self.assertEqual(self.request(ITEMS + "?codigo=PRUEBA-GAP&fecha=2027-01-01")["total"], 0)
        self.assertEqual(self.request(ITEMS + "?codigo=PRUEBA-GAP&vista=historial")["items"][0]["codigoUnidad"], "UND")
        self.request(ITEMS, 422, item | {"codigo": "PRUEBA-BAJA", "referenciaOperacion": "inactiva"}, "POST")
        self.request(manage, 200, data | {"revisionEsperada": 2}, "PUT")
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.evento_auditoria
            WHERE entidad='referencia_catalogo' AND clave='unidades:UND' AND tenant_id=101"""), "3")

    def maintenance(self):
        self.request(ITEMS, 403, user="platform")
        self.request(ITEMS + "?tamano=101", 422)
        self.request(ITEMS + "?vista=todo", 422)
        self.assertEqual(self.request(ITEMS + "?fecha=2026-12-31")["items"], [])
        self.assertEqual(self.request(REFS, user="a")["unidades"], [{"codigo": "RES", "nombre": "Resma"}])
        self.assertEqual(len(self.request(REFS, user="b")["unidades"]), 2)
        for user, price in [("a", "12.50"), ("b", "30.00")]:
            [paper] = self.request(ITEMS + "?fecha=2027-01-01&texto=PApel", user=user)["items"]
            self.assertEqual((paper["codigo"], paper["precioReferencia"], paper["vigente"]), ("INS-0001", price, True))
            suffix = " B" if user == "b" else ""
            self.assertEqual((paper["nombreUnspsc"], paper["nombreAuxiliar"], paper["nombreUnidad"]),
                             ("Papel" + suffix, "Útiles" + suffix, "Resma" + suffix))
        item = {"codigo": "INS-0002", "nombre": "Resma reciclada", "descripcionTecnica": None,
                "codigoUnspsc": "14111507", "codigoAuxiliar": "211101", "codigoUnidad": "RES",
                "precioReferencia": "9999999999999999.99", "estado": "ACTIVO", "vigenteDesde": "2027-01-02",
                "referenciaOperacion": "alta-01"}
        self.request(ITEMS, 403, item, "POST", user="a")
        self.request(ITEMS, 400, item | {"tenantId": 202}, "POST")
        self.request(ITEMS, 422, item | {"nombre": "abc\0d"}, "POST")
        for name in ("📦A", "📦" * 201):
            invalid = self.request(ITEMS, 422, item | {"nombre": name}, "POST")
            self.assertEqual(invalid["errores"], [{"fila": 2, "campo": "nombre_insumo",
                                                  "codigo": "CAMPO_INVALIDO", "valor": name}])
        self.request(ITEMS, 422, item | {"descripcionTecnica": "📦" * 501}, "POST")
        self.request(ITEMS, 422, item | {"precioReferencia": "1.234"}, "POST")
        item.update(nombre="📦" * 200, descripcionTecnica="📦" * 500, referenciaOperacion="📦" * 128)
        first = self.request(ITEMS, 201, item, "POST")
        self.assertEqual(first, self.request(ITEMS, 201, item, "POST"))
        self.assertEqual(self.request(ITEMS, 409, item | {"referenciaOperacion": "otra"}, "POST")["code"],
                         "CODIGO_OCUPADO")
        path = ITEMS + "/" + item["codigo"]
        last = item | {"estado": "INACTIVO", "vigenteDesde": "2027-02-01",
                       "revisionEsperada": 1, "referenciaOperacion": "baja-01"}
        self.request(path, 422, last | {"codigo": "OTRO"}, "PUT")
        self.request(path, 403, last, "PUT", user="a")
        changed = self.request(path, 200, last, "PUT")
        self.assertEqual(changed["filas"][0]["revision"], 2)
        self.assertEqual(self.request(path, 200, last, "PUT"), changed)
        self.assertEqual(self.request(path, 409, last | {"referenciaOperacion": "obsoleta"}, "PUT")["code"],
                         "REVISION_OBSOLETA")
        query = ITEMS + "?codigo=ins-0002&fecha="
        [current] = self.request(query + "2027-01-31", user="a")["items"]
        self.assertEqual((current["nombre"], current["descripcionTecnica"]), (item["nombre"], item["descripcionTecnica"]))
        self.assertEqual((current["precioReferencia"], current["revision"], current["revisionActual"]),
                         (item["precioReferencia"], 1, 2))
        self.assertEqual(self.request(query + "2027-02-01")["total"], 0)
        history = query + "2027-01-31&vista=historial&tamano=1"
        for n, expected in [(1, [2]), (2, [1]), (3, [])]:
            page = self.request(history + "&pagina=" + str(n))
            self.assertEqual(page["total"], 2)
            self.assertEqual(page["moneda"], "DOP")
            self.assertEqual([i["revision"] for i in page["items"]], expected)
        [future] = self.request(history + "&estado=INACTIVO")["items"]
        self.assertFalse(future["vigente"])
        self.assertEqual(self.request(history, user="b")["total"], 0)

    def imports(self, db, directory, grants):
        def counts():
            return db.sql("""SELECT (SELECT count(*) FROM pacc.insumo),
                (SELECT count(*) FROM pacc.importacion_catalogo),
                (SELECT count(*) FROM pacc.evento_auditoria WHERE entidad IN ('insumo','importacion_catalogo'))""")

        before = counts()
        self.assertEqual(before, "4|2|4")
        self.upload(FILE, 403, user="a")
        self.upload(FILE, 403, user="b")
        self.assertEqual(self.upload(b"codigo\nX", 422)["nivel"], "archivo")
        self.assertEqual(self.upload(b"archivo", 422, fmt="xlsx")["code"], "ARCHIVO_INVALIDO")
        self.assertEqual(self.upload(FILE.replace(b"V1", b"V2"), 422)["code"], "PLANTILLA_VERSION_NO_SOPORTADA")
        self.assertEqual(self.upload(FILE.replace(b"0004", b"0003"), 422)["errores"][0]["codigo"],
                         "CODIGO_INSUMO_DUPLICADO")
        short = self.upload(FILE.replace(b"Resma de papel", "📦A".encode(), 1), 422)
        self.assertEqual(short["errores"], [{"fila": 2, "campo": "nombre_insumo",
                                            "codigo": "CAMPO_INVALIDO", "valor": "📦A"}])
        invalid = self.upload(FILE.replace(b"RES", b"UND", 1), 422)
        self.assertEqual(invalid["nivel"], "fila")
        self.assertEqual(invalid["errores"], [{"fila": 2, "campo": "codigo_unidad",
                                              "codigo": "REFERENCIA_INVALIDA", "valor": "UND"}])
        self.assertEqual(self.upload((COLUMNS + ROW * 5001).encode(), 422)["code"], "LIMITE_FILAS")
        oversized = b"X" * 5_000_001
        self.assertEqual(self.upload(oversized, 422)["code"], "LIMITE_BYTES")
        self.assertEqual(self.upload(iter([oversized[:3000000], oversized[3000000:]]), 422)["code"], "LIMITE_BYTES")
        recovery = BATCH + "?referenciaOperacion=carga-01"
        self.request(recovery, 404)
        db.sql("""ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT simular_error
                  CHECK (entidad<>'importacion_catalogo') NOT VALID""")
        self.assertEqual(self.upload(FILE, 503)["code"], "AUDITORIA_NO_DISPONIBLE")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT simular_error")
        self.assertEqual(counts(), before)
        with ThreadPoolExecutor(2) as executor:
            one, two = executor.map(lambda _: self.upload(FILE, 200), range(2))
        self.assertEqual(one, two)
        self.assertEqual((one["estado"], len(one["filas"])), ("CONFIRMADO", 2))
        self.assertEqual(self.upload(FILE + b"\n", 409)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(counts(), "6|3|7")
        self.assertEqual(db.sql("""SELECT anterior->>'estado', posterior->>'estado' FROM pacc.evento_auditoria
            WHERE entidad='insumo' AND clave='INS-0002' AND revision=2 AND tenant_id=101 AND ip IS NOT NULL
              AND correlacion<>'' AND NOT posterior ? 'descripcionTecnica'"""), "ACTIVO|INACTIVO")
        by_id = BATCH + "/" + one["importacionId"]
        for path in [recovery, by_id]:
            self.assertEqual(self.request(path), one)
            self.request(path, 403, user="a")
            self.request(path, 403, user="b")
        # Aun con el mismo permiso de administración, el lote de A es invisible en B.
        other = next(m for m in directory["miembros"] if m["tenantId"] == 202)
        other.update(rol="administrador", departamentoId=None,
                     permisos=["sesion.consultar", "catalogo.consultar", "catalogo.administrar"])
        directory["cuentasDeArranque"].append(other["sujeto"])
        grants.write_text(json.dumps(directory))
        self.request(by_id, 404, user="b")
        self.request(recovery, 404, user="b")
        separate = self.upload(FILE, 200, user="b")
        self.assertNotEqual(one["importacionId"], separate["importacionId"])
        self.assertEqual(self.request(recovery, user="b"), separate)
        self.assertEqual(self.request(recovery), one)
        # ESC-016. Límite exacto de bytes UTF-8 y filas con datos válidos.
        archivo = bytearray(COLUMNS.encode())
        for i in range(5000):
            fila = ROW.replace("INS-0003", f"MAX-{i:04}").encode()
            faltan = (i + 1) * 1000 - len(archivo) - len(fila)
            texto = ("á" * (faltan // 2) + "x" * (faltan % 2)).encode()
            archivo.extend(fila.replace(b",,", b"," + texto + b","))
        self.assertEqual(len(archivo), 5_000_000)
        limite = self.upload(bytes(archivo), 200, "limite")
        self.assertEqual(len(limite["filas"]), 5000)
        self.assertEqual(self.request(ITEMS + "?fecha=2027-02-01&texto=MAX-")["total"], 5000)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE entidad='insumo' "
                                "AND clave LIKE 'MAX-%' AND tenant_id=101"), "5000")


if __name__ == "__main__":
    unittest.main(verbosity=2)
