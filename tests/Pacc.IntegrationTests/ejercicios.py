"""Comprobaciones de ejercicio y moneda integradas en test_instituciones.py."""
from concurrent.futures import ThreadPoolExecutor


ROUTE = "/api/v1/instituciones"


class Ejercicios:
    def moneda_y_precios(self, db):
        # Ambas instituciones de ensayo ya tenían precios. Una nueva puede usar USD.
        data = {"codigo": "SINPRECIOS", "nombre": "Sin precios", "dominio": "sin-precios.example.invalid",
                "anio": 2026, "moneda": "DOP", "parametros": {}, "logoPng": None}
        new = self.request("plataforma", 201, ROUTE, "POST", data)
        empty = ROUTE + "/" + str(new["tenantId"])
        pending = self.request("plataforma", 200, empty + "/ejercicios", "POST",
                               {"anio": 2027, "moneda": "USD", "revisionEsperada": 1})
        self.assertEqual((pending["anio"], pending["moneda"], pending["revision"]), (2026, "DOP", 1))
        selected = pending["ejercicios"][0]["ejercicioId"]
        allowed = self.request("plataforma", 200, empty + "/ejercicio-vigente", "PUT",
                               {"ejercicioId": selected, "revisionEsperada": 1})
        self.assertEqual((allowed["anio"], allowed["moneda"]), (2027, "USD"))
        self.assertEqual([(e["anio"], e["moneda"]) for e in allowed["ejercicios"]], [(2027, "USD"), (2026, "DOP")])
        self.request("plataforma", 422, empty + "/ejercicios", "POST",
                     {"anio": 2028, "moneda": None, "revisionEsperada": 2})
        self.request("plataforma", 422, ROUTE, "POST", data | {"moneda": None})
        # Una institución anterior a la lista de monedas sigue admitiendo correcciones del nombre.
        db.sql("""SET pacc.tenant_id='0';
            SET pacc.ip='127.0.0.1';
            SET pacc.correlacion='ejercicio-anterior';
            SELECT pacc.gestionar_institucion_040('alta',NULL,'ensayo',NULL,
                '{"codigo":"LEGADO","nombre":"Legado","dominio":"legado.example.invalid",
                  "anio":2025,"moneda":"EUR","parametros":{}}',NULL);""")
        old = next(x for x in self.request("plataforma", 200) if x["codigo"] == "LEGADO")
        path = ROUTE + "/" + str(old["tenantId"])
        keep = {key: old[key] for key in data} | {"nombre": "Renombrada", "moneda": None, "revisionEsperada": 1}
        self.request("plataforma", 422, path, "PUT", keep | {"moneda": "XYZ"})
        changed = self.request("plataforma", 200, path, "PUT", keep)
        self.assertEqual((changed["nombre"], changed["moneda"]), ("Renombrada", "EUR"))
        self.request("plataforma", 404, ROUTE + "/9999999", "PUT", keep)
        stale = self.request("plataforma", 409, path, "PUT", keep)
        self.assertEqual(stale["code"], "REVISION_OBSOLETA")
        self.request("plataforma", 200, path + "/estado", "PUT", {"activa": False, "revisionEsperada": 2})
        self.request("plataforma", 403, path, "PUT", keep | {"revisionEsperada": 2})
        consulta = """SELECT c.tenant_id,c.moneda,i.precio_referencia
                      FROM pacc.contexto c JOIN pacc.insumo i USING (tenant_id)
                      WHERE i.codigo_insumo='INS-0001' ORDER BY c.tenant_id"""
        self.assertEqual(db.sql(consulta), "101|DOP|12.50\n202|DOP|30.00")
        for tenant, cuenta, otra in [(101, "admin-a", "USD"), (202, "plataforma", "USD")]:
            path = ROUTE + "/" + str(tenant)
            original = self.request(cuenta, 200, path)
            data = {"anio": 2027, "moneda": otra, "revisionEsperada": original["revision"]}
            problem = self.request(cuenta, 409, path + "/ejercicios", "POST", data)
            self.assertEqual(problem["code"], "MONEDA_CATALOGO_INCOMPATIBLE")
            self.assertEqual(original, self.request(cuenta, 200, path))
            self.assertEqual(db.sql(f"SELECT count(*) FROM pacc.ejercicio WHERE tenant_id={tenant} AND anio=2027"), "0")
        self.assertEqual(db.sql(consulta), "101|DOP|12.50\n202|DOP|30.00")

    def ejercicio_siguiente(self, db):
        path = ROUTE + "/101"
        admin = "admin-a"
        current = self.request(admin, 200, path)
        self.assertEqual(current["anio"], 2026)
        self.assertTrue(current["logoPng"])
        rev = current["revision"]
        new = {"revisionEsperada": rev, "anio": 2027, "moneda": "DOP"}
        prepare = path + "/ejercicios"
        activate = path + "/ejercicio-vigente"
        self.request(admin, 404, ROUTE + "/202/ejercicios", "POST", new)
        self.request("planificador-b", 403, ROUTE + "/202/ejercicios", "POST", new)
        for patch, status in [({"anio": 2026}, 409), ({"anio": 2028}, 409), ({"moneda": "XYZ"}, 422),
                              ({"revisionEsperada": rev - 1}, 409), ({"tenantId": 202}, 400)]:
            self.request(admin, status, prepare, "POST", new | patch)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.request(admin, (200, 409), prepare, "POST", new), range(2)))
        [prepared] = [result for result in results if "ejercicios" in result]
        [conflict] = [result for result in results if "code" in result]
        self.assertEqual(conflict["code"], "EJERCICIO_PREPARADO")
        self.assertEqual(current | {"ejercicios": prepared["ejercicios"]}, prepared)
        following, prior = prepared["ejercicios"]
        self.assertEqual((following["anio"], prior["anio"]), (2027, 2026))
        eid = following["ejercicioId"]
        windows = "/api/v1/periodos"
        first = {"ejercicioId": eid, "desde": "2026-11-15", "hasta": "2026-12-10"}
        self.request(admin, 422, windows, "POST", first | {"desde": "2025-12-31"})
        self.request(admin, 422, windows, "POST", first | {"hasta": "2028-01-01"})
        self.request(admin, 404, windows, "POST", first | {"ejercicioId": 2001})
        for dates in (first, first | {"desde": "2026-12-20", "hasta": "2027-01-15"}):
            period = self.request(admin, 201, windows, "POST", dates)
            self.assertEqual((period["anio"], period["ejercicioId"], period["moneda"]), (2027, eid, "DOP"))
            self.assertEqual((period["desde"], period["hasta"]), (dates["desde"], dates["hasta"]))
        self.assertEqual(self.request(admin, 200, path), prepared)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE tenant_id=101 "
                                "AND entidad='ejercicio' AND accion='preparar'"), "1")
        choose = {"revisionEsperada": rev, "ejercicioId": eid}
        self.request(admin, 404, activate, "PUT", choose | {"ejercicioId": 2001})
        self.request(admin, 404, ROUTE + "/202/ejercicio-vigente", "PUT", choose)
        self.request(admin, 409, activate, "PUT", choose | {"revisionEsperada": rev - 1})
        self.request(admin, 409, activate, "PUT", choose | {"ejercicioId": prior["ejercicioId"]})
        db.sql("""ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT cancelar_activacion
                  CHECK(accion <> 'establecer_vigente') NOT VALID""")
        self.request(admin, 503, activate, "PUT", choose)
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT cancelar_activacion")
        self.assertEqual(self.request(admin, 200, path), prepared)
        activated = self.request(admin, 200, activate, "PUT", choose)
        self.assertEqual(activated, prepared | following | {"revision": rev + 1})
        self.request(admin, 409, activate, "PUT", choose)
        self.request(admin, 409, activate, "PUT", {"revisionEsperada": rev + 1, "ejercicioId": prior["ejercicioId"]})
        self.assertEqual(db.sql(f"""SELECT anterior.anio_ejercicio,nueva.anio_ejercicio,anterior.vigente,nueva.vigente,
            anterior.logo_ref=nueva.logo_ref,anterior.parametros=nueva.parametros
            FROM pacc.configuracion anterior JOIN pacc.configuracion nueva USING (tenant_id)
            WHERE anterior.tenant_id=101 AND anterior.revision={rev} AND nueva.revision={rev + 1}"""),
                         "2026|2027|f|t|t|t")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE tenant_id=101 "
                                "AND entidad='ejercicio' AND accion='establecer_vigente'"), "1")

    def primera_tarifa(self, route):
        # No se admite el primer precio en la moneda saliente entre preparación y activación.
        actor = "inicial"
        row = self.request(actor, 200, route)
        rev = row["revision"]
        for kind, code in (("unspsc", "10101010"), ("auxiliares", "A.10"), ("unidades", "UND")):
            self.request(actor, 200, "/api/v1/catalogo/referencias/gestion", "PUT",
                         {"tipo": kind, "codigo": code, "nombre": "Prueba", "activo": True, "revisionEsperada": 0})
        prepared = self.request(actor, 200, route + "/ejercicios", "POST",
                                {"revisionEsperada": rev, "anio": 2027, "moneda": "USD"})
        item = {"codigo": "PRUEBA", "nombre": "Prueba", "codigoUnspsc": "10101010", "codigoAuxiliar": "A.10",
                "codigoUnidad": "UND", "precioReferencia": "1.00", "estado": "ACTIVO", "vigenteDesde": "2026-01-01",
                "referenciaOperacion": "tarifa"}
        catalog = "/api/v1/catalogo/insumos"
        self.assertEqual(self.request(actor, 409, catalog, "POST", item)["code"], "MONEDA_PENDIENTE")
        self.assertEqual(self.request(actor, 200, catalog)["total"], 0)
        self.request(actor, 200, route + "/ejercicio-vigente", "PUT",
                     {"revisionEsperada": rev, "ejercicioId": prepared["ejercicios"][0]["ejercicioId"]})
        self.request(actor, 201, catalog, "POST", item)
        result = self.request(actor, 200, catalog + "?fecha=2027-01-01")
        self.assertEqual((result["moneda"], result["total"]), ("USD", 1))
