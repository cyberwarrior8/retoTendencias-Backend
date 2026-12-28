"""BE-09-05. Consultas con dos auditores institucionales y la misma marca de tiempo."""
import json
import unittest
from urllib.parse import urlencode

from escenario_aprobacion import A, ADMIN, B, DIRECTOR, OTRO, PRESUPUESTO, USERS, EscenarioAprobacion
from test_cabeceras import operation
from test_envio import CONTEXT

AUDIT = "/api/v1/auditoria"


class Auditoria(EscenarioAprobacion):
    def test_auditoria(self):
        self.ejecutar("028_consulta_auditoria", self.check_flow)

    def check_flow(self, db):
        for user in (ADMIN, A, B, OTRO, DIRECTOR, PRESUPUESTO):
            self.request(user, 403, AUDIT)
        resource = f"{USERS}/{self.users[OTRO]}/permisos"
        grant = self.request(ADMIN, 200, resource, "PUT", {
            "revisionEsperada": 2, "rol": "auditor", "permisos": ["auditoria.consultar"]})
        db.sql(CONTEXT.replace("'101'", "'202'") + """
            SELECT pacc.asignar_permisos(202,usuario_id,'admin-b',revision,'auditor',ARRAY['auditoria.consultar'])
                FROM pacc.usuario WHERE tenant_id=202 AND cuenta='planificador-b'""")
        self.assertEqual(db.sql("SELECT has_table_privilege('pacc_app','pacc.evento_auditoria','SELECT')"), "f")
        db.sql("INSERT INTO pacc.ejercicio(tenant_id,ejercicio_id,anio,moneda) VALUES (101,12003,9000,'DOP')")
        periods = "/api/v1/periodos"
        period = self.request(ADMIN, 201, periods, "POST", {
            "ejercicioId": 12003, "desde": "9000-01-01", "hasta": "9000-12-31"})
        key = str(period["periodoId"])
        [created] = [e for e in self.request(OTRO, 200, AUDIT)["eventos"]
                     if e["entidad"] == "periodo" and e["clave"] == key]
        self.assertEqual((created["accion"], created["posterior"]["valores"]["estado"]), ("crear", "programado"))
        today = db.sql("SELECT (clock_timestamp() AT TIME ZONE 'America/Santo_Domingo')::date")
        # El ejercicio del borrador ya tiene una ventana anual. Auditar otra del año siguiente.
        year = int(today[:4]) + 1
        db.sql(f"""INSERT INTO pacc.ejercicio(tenant_id,anio,moneda) VALUES(101,{year},'DOP')
                   ON CONFLICT (tenant_id,anio) DO NOTHING""")
        exercise = int(db.sql(f"SELECT ejercicio_id FROM pacc.ejercicio WHERE tenant_id=101 AND anio={year}"))
        one = self.request(ADMIN, 201, periods, "POST", {
            "ejercicioId": exercise, "desde": today, "hasta": today})
        key = str(one["periodoId"])
        self.request(ADMIN, 200, periods + "/" + key + "/estado", "PUT",
                     {"accion": "suspender", "revisionEsperada": 1, "motivo": "Revisión reservada"})
        suspended, created = [e for e in self.request(OTRO, 200, AUDIT)["eventos"]
                              if e["entidad"] == "periodo" and e["clave"] == key]
        self.assertEqual((created["accion"], created["posterior"]["valores"]["estado"]), ("crear", "abierto"))
        self.assertEqual((suspended["accion"], suspended["anterior"]["valores"]["estado"],
                          suspended["posterior"]["valores"]["estado"]), ("suspender", "abierto", "suspendido"))
        self.assertNotIn("Revisión reservada", json.dumps(suspended, ensure_ascii=False))
        # El error se provoca en la misma transacción que el cambio de estado.
        route = self.enviar()
        path = route + "/acciones"
        data = operation({"accion": "AprobarArea", "revisionEsperada": 3, "motivo": "Texto reservado"})
        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo CHECK (accion<>'AprobarArea') NOT VALID")
        self.request(DIRECTOR, 503, path, "POST", data)
        self.assertEqual(self.request(OTRO, 200, AUDIT + "?accion=AprobarArea")["eventos"], [])
        self.assertEqual(self.request(A, 200, route + "/cronologia")[-1]["estado"], "en_revision")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")
        result = self.request(DIRECTOR, 200, path, "POST", data)
        who = self.subjects[DIRECTOR]
        query = AUDIT + "?" + urlencode({"accion": "AprobarArea", "actor": who})
        [event] = self.request(OTRO, 200, query)["eventos"]
        self.assertEqual((event["actor"], event["revision"], event["clave"]),
                         (who, result["revisionActual"], result["requerimientoId"]))
        self.assertEqual(event["anterior"]["valores"]["estado"], "en_revision")
        self.assertEqual(event["posterior"]["valores"]["estado"], "aprobado_area")
        self.assertEqual(event["posterior"]["valores"]["montoAnual"], "20.03")
        self.assertTrue(event["correlacion"])
        self.assertNotIn("Texto reservado", str(event))
        self.assertNotIn("ip", event)
        self.assertEqual(self.request(B, 200, query + "&tenantId=101")["eventos"], [])
        self.assertEqual(self.request(OTRO, 200, query.replace(who, "otro"))["eventos"], [])

        # Eventos artificiales con empate, campos privados y límites exactos a un microsegundo.
        db.sql("""INSERT INTO pacc.evento_auditoria(tenant_id,sujeto,instante,ip,correlacion,accion,entidad,
                   clave,revision,anterior,posterior)
            SELECT 101,'prueba','2026-03-31 23:59:59.123456-04','127.0.0.1','traza','Empate','prueba',
                g::text,g,NULL,'{"revision":1,"fuenteId":null,"correo":"privado@example.invalid",
                "token":"valor-oculto","montoAnual":{"interno":"valor-oculto"}}'::jsonb
            FROM generate_series(1,5) g;
            INSERT INTO pacc.evento_auditoria(tenant_id,sujeto,instante,ip,correlacion,accion,entidad,clave,
                   revision,anterior,posterior) VALUES
            (101,'oculto@example.invalid','2026-04-01 03:59:59.123457Z','127.0.0.1','traza','Privado','prueba',
             'Texto reservado',1,NULL,'{"estado":["activo"],"rol":{"nombre":"auditor"}}'),
            (101,'prueba','2026-04-01 03:59:59.123457Z','127.0.0.1','traza','Empate','prueba','fin',6,NULL,'{}'),
            (202,'prueba','2026-04-01 03:59:59.123456Z','127.0.0.1','traza','Empate','prueba','ajeno',7,NULL,
            '{"parametros":"reservado"}')""")
        query = AUDIT + "?" + urlencode({"actor": "prueba", "accion": "Empate", "limite": 2,
            "desde": "2026-03-31T23:59:59.123456-04:00", "hasta": "2026-04-01T03:59:59.123457Z"})
        [masked] = self.request(OTRO, 200, AUDIT + "?accion=Privado")["eventos"]
        self.assertEqual((masked["actor"], masked["clave"]), ("[restringido]", "[restringido]"))
        self.assertEqual(masked["posterior"], {"valores": {}, "hayCamposRestringidos": True})
        self.assertEqual(self.request(OTRO, 200, AUDIT + "?actor=oculto%40example.invalid")["eventos"], [])
        first = self.request(OTRO, 200, query)
        second = self.request(OTRO, 200, query + "&cursor=" + first["siguiente"])
        third = self.request(OTRO, 200, query + "&cursor=" + second["siguiente"])
        self.assertIsNone(third["siguiente"])
        rows = first["eventos"] + second["eventos"] + third["eventos"]
        self.assertEqual(len(rows), 5)
        keys = [e["eventoId"] for e in rows]
        self.assertEqual(keys, sorted(set(keys), reverse=True))
        self.assertNotIn("valor-oculto", json.dumps(rows))
        self.assertNotIn("example.invalid", json.dumps(rows))
        self.assertIsNone(rows[0]["anterior"])
        self.assertEqual(rows[0]["posterior"], {"valores": {"revision": "1", "fuenteId": None},
                                               "hayCamposRestringidos": True})
        [foreign] = self.request(B, 200, query)["eventos"]
        self.assertEqual(foreign["clave"], "ajeno")
        self.assertEqual(foreign["posterior"], {"valores": {}, "hayCamposRestringidos": True})
        self.assertEqual(self.request(B, 200, query + "&cursor=" + first["siguiente"])["eventos"], [])
        for invalid in ("limite=0", "limite=101", "cursor=4", "cursor=456.0", "desde=2026-01-01",
                        "desde=2026-02-01T00:00:00Z&hasta=2026-02-01T00:00:00Z"):
            self.assertEqual(self.request(OTRO, 422, AUDIT + "?" + invalid)["code"], "FILTRO_INVALIDO")
        self.request(ADMIN, 200, resource, "PUT", {"revisionEsperada": grant["revision"],
            "rol": "auditor", "permisos": ["planes.consultar"]})
        self.request(OTRO, 403, query)


if __name__ == "__main__":
    unittest.main(verbosity=2)
