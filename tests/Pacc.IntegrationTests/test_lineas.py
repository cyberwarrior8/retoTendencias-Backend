"""BE-03-02. Revisión, vigencia de catálogo y cálculo DEC-04 en la API con PostgreSQL y OIDC."""
from concurrent.futures import ThreadPoolExecutor
import unittest
from uuid import uuid4

from test_cabeceras import A, ADMIN, B, OPTIONS, ROUTE, EscenarioBorrador, operation

ITEMS = "/api/v1/catalogo/insumos"
ITEM = {"codigo": "PAPEL", "nombre": "Resma blanca", "descripcionTecnica": None,
        "codigoUnspsc": "14111507", "codigoAuxiliar": "211101", "codigoUnidad": "RES",
        "precioReferencia": "12.50", "estado": "ACTIVO", "vigenteDesde": "2000-01-01"}
PAPER = {"rubro": "Oficina", "codigoInsumo": "PAPEL", "revisionInsumo": 1, "descripcionTecnica": "Resma",
         "precioUnitario": "10.01", "cantidadT1": "0.5", "cantidadT2": "1.5", "cantidadT3": "0", "cantidadT4": "0"}
EXTRA = PAPER | {"rubro": "Taller", "precioUnitario": "12.50", "cantidadT1": "2", "cantidadT2": "0",
                 "cantidadT3": "3", "cantidadT4": "1"}
DERIVED = {k: ITEM[k] for k in ("codigoUnspsc", "codigoAuxiliar", "codigoUnidad")}
MAX = "9999999999999999.99"


def save(revision, *lines):
    return operation({"revisionEsperada": revision, "lineas": list(lines)})


class Lineas(EscenarioBorrador):
    distribuir = True

    def test_lineas(self):
        self.ejecutar("020_lineas", self.check_flow, ("021_importaciones", "024_resoluciones"))

    def check_flow(self, db):
        self.request(ADMIN, 201, ITEMS, "POST", operation(ITEM))
        db.sql("""INSERT INTO pacc.insumo VALUES
            (202,'PAPEL',1,'Papel ajeno',NULL,'14111507','211101','UND',24.50,'ACTIVO','2000-01-01'),
            (202,'EXCLUSIVO',1,'Solo en B',NULL,'14111507','211101','UND',24.50,'ACTIVO','2000-01-01')""")
        [item] = self.request(A, 200, ITEMS + "?codigo=PAPEL")["items"]
        self.assertEqual((item["revision"], item["vigente"]), (1, True))
        period = self.request(A, 200, OPTIONS)["periodos"][0]
        pid = period["periodoId"]
        draft = operation({k: period[k] for k in ("ejercicioId", "periodoId", "anio")}, departamentoId=11)
        rid = self.request(A, 201, ROUTE, "POST", draft)["requerimientoId"]
        detail = ROUTE + "/" + rid
        path = detail + "/lineas"
        empty = self.request(A, 200, path)
        self.assertEqual((empty["revision"], empty["lineas"], empty["montoAnual"]), (1, [], "0.00"))

        data = save(1, PAPER, EXTRA | DERIVED)
        self.request(ADMIN, 403, path, "PUT", data)
        self.request(B, 404, path)
        self.request(B, 404, path, "PUT", data)
        db.sql(f"""BEGIN;
            INSERT INTO pacc.requerimiento(tenant_id,ejercicio_id,requerimiento_id,periodo_id,departamento_id,creador)
              VALUES(101,{period['ejercicioId']},'OTRO',{pid},12,'otro');
            INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,sujeto)
              VALUES(101,{period['ejercicioId']},'OTRO',1,'otro');
            COMMIT;""")
        self.request(A, 404, ROUTE + "/OTRO/lineas")
        self.request(A, 404, ROUTE + "/OTRO/lineas", "PUT", data)
        self.request(A, 400, path, "PUT", data | {"tenantId": 202})
        self.request(A, 400, path, "PUT", save(1, PAPER | {"importeAnual": "0.01"}))
        self.request(A, 400, path, "PUT", save(1, PAPER | {"precioUnitario": 10.01}))
        foreign_code = PAPER | {"codigoInsumo": "EXCLUSIVO"}
        self.assertEqual(self.request(A, 422, path, "PUT", save(1, foreign_code))["code"], "INSUMO_INACTIVO")
        db.sql("UPDATE pacc.unidades_medida SET activo=false WHERE tenant_id=101 AND codigo_unidad='RES'")
        self.assertEqual(self.request(A, 422, path, "PUT", data)["code"], "INSUMO_INACTIVO")
        db.sql("UPDATE pacc.unidades_medida SET activo=true WHERE tenant_id=101 AND codigo_unidad='RES'")
        for key in DERIVED:
            problem = self.request(A, 422, path, "PUT", save(1, PAPER, EXTRA | {key: "OTRO"}))
            self.assertEqual(problem["code"], "DERIVADO_DISCREPANTE")
            self.assertIn("lineas[1]." + key, problem["errors"])
        self.invalid_lines(path)
        self.assertEqual(self.request(A, 200, path), empty)
        # La revisión programada todavía no reemplaza el insumo efectivo.
        self.request(ADMIN, 200, ITEMS + "/PAPEL", "PUT",
                     operation(ITEM, revisionEsperada=1, nombre="Resma futura", vigenteDesde="2099-01-01"))

        # Retransmisión simultánea. Dos renglones del mismo insumo mantienen su propia identidad.
        with ThreadPoolExecutor(2) as executor:
            first, repeat = executor.map(lambda _: self.request(A, 200, path, "PUT", data), range(2))
        self.assertEqual(first, repeat)
        self.assertEqual((first["revision"], first["moneda"], first["montoAnual"]), (2, "DOP", "95.03"))
        one, two = first["lineas"]
        self.assertNotEqual(one["lineaId"], two["lineaId"])
        keys = ["importeT1", "importeT2", "importeT3", "importeT4", "importeAnual"]
        self.assertEqual([one[k] for k in keys], ["5.01", "15.02", "0.00", "0.00", "20.03"])
        self.assertEqual([two[k] for k in keys], ["25.00", "0.00", "37.50", "12.50", "75.00"])
        self.assertEqual({k: one[k] for k in DERIVED}, DERIVED)
        self.assertEqual((one["nombreUnspsc"], one["nombreAuxiliar"], one["nombreUnidad"]),
                         ("Papel", "Útiles", "Resma"))
        self.assertEqual((one["nombreInsumo"], one["cantidadT1"], one["precioUnitario"]),
                         (ITEM["nombre"], "0.5000", "10.01"))
        self.assertEqual(db.sql(f"""SELECT importe_t1,importe_t2,importe_t3,importe_t4,importe_anual
            FROM pacc.linea_requerimiento WHERE tenant_id=101 AND requerimiento_id='{rid}' AND revision=2
            ORDER BY rubro"""), "5.01|15.02|0.00|0.00|20.03\n25.00|0.00|37.50|12.50|75.00")
        self.assertEqual(self.request(A, 200, path), first)
        self.assertEqual(self.request(A, 200, detail)["montoAnual"], first["montoAnual"])
        recovery = path + "/operaciones/" + data["referenciaOperacion"]
        self.request(B, 404, recovery)
        self.assertEqual(self.request(A, 409, path, "PUT", data | {"lineas": []})["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.request(A, 409, path, "PUT", operation(data))["code"], "REVISION_OBSOLETA")
        self.request(A, 200, detail + "/cabecera", "PUT", operation(draft, revisionEsperada=2, areaId=15))
        self.assertEqual(self.request(A, 200, path), first | {"revision": 3})

        # Un cambio de catálogo obliga a revisar la selección, sin alterar la revisión guardada.
        selected = PAPER | {"lineaId": one["lineaId"]}
        self.request(A, 422, path, "PUT", save(3, selected, selected))
        another = self.request(A, 201, ROUTE, "POST", operation(draft))["requerimientoId"]
        foreign = self.request(A, 422, ROUTE + "/" + another + "/lineas", "PUT", save(1, selected))
        self.assertEqual(foreign["code"], "LINEA_NO_DISPONIBLE")
        updated = operation(ITEM, revisionEsperada=2, nombre="Resma reciclada")
        self.request(ADMIN, 200, ITEMS + "/PAPEL", "PUT", updated)
        changed = self.request(A, 409, path, "PUT", save(3, selected))
        self.assertEqual(changed["code"], "INSUMO_ACTUALIZADO")
        self.assertIn("lineas[0].revisionInsumo", changed["errors"])
        pending = save(3, selected | {"revisionInsumo": 3, "precioUnitario": MAX, "cantidadT1": "1", "cantidadT2": "0"})
        db.sql("""ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT simular_error
            CHECK (accion<>'guardar_lineas') NOT VALID""")
        self.assertEqual(self.request(A, 503, path, "PUT", pending)["code"], "AUDITORIA_NO_DISPONIBLE")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT simular_error")
        self.request(A, 404, path + "/operaciones/" + pending["referenciaOperacion"])
        self.assertEqual(self.request(A, 200, path), first | {"revision": 3})
        edited = self.request(A, 200, path, "PUT", pending)
        [remaining] = edited["lineas"]
        self.assertEqual((remaining["lineaId"], remaining["nombreInsumo"]), (one["lineaId"], updated["nombre"]))
        self.assertEqual((edited["revision"], edited["montoAnual"]), (4, MAX))
        self.assertEqual(self.request(A, 200, detail)["areaId"], 15)
        self.assertEqual(self.request(A, 422, path, "PUT", save(4, EXTRA | {
            "lineaId": two["lineaId"], "revisionInsumo": 3}))["code"], "LINEA_NO_DISPONIBLE")
        self.request(ADMIN, 200, ITEMS + "/PAPEL", "PUT", operation(updated, revisionEsperada=3, estado="INACTIVO"))
        self.assertEqual(self.request(A, 422, path, "PUT", operation(pending, revisionEsperada=4))["code"],
                         "INSUMO_INACTIVO")
        self.assertEqual(self.request(A, 200, path), edited)
        self.assertEqual(self.request(A, 200, recovery), first)
        self.assertEqual(self.request(A, 200, path, "PUT", data), first)
        self.assertEqual(self.request(A, 200, path, "PUT", save(4)), empty | {"revision": 5})

        [planner] = self.request(ADMIN, 200, "/api/v1/usuarios")
        self.invalid_references(db, draft)
        self.request(ADMIN, 200, "/api/v1/periodos/" + str(pid) + "/estado", "PUT",
                     {"accion": "suspender", "motivo": "Revisión institucional", "revisionEsperada": 1})
        self.assertEqual(self.request(A, 409, path, "PUT", save(5))["code"], "PERIODO_NO_DISPONIBLE")
        self.assertEqual(self.request(A, 200, recovery), first)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.operacion_lineas"), "3")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.movimiento_presupuestario"), "0")
        self.assertEqual(db.sql(f"""SELECT revision,posterior->>'numeroLineas',(posterior->>'montoAnual')::numeric(18,2)
            FROM pacc.evento_auditoria WHERE tenant_id=101 AND accion='guardar_lineas' AND clave='{rid}'
                AND ip IS NOT NULL AND correlacion<>'' AND (anterior->>'revision')::bigint=revision-1
            ORDER BY revision"""), "2|2|95.03\n4|1|" + MAX + "\n5|0|0.00")
        self.request(ADMIN, 200, f"/api/v1/usuarios/{planner['id']}/permisos", "PUT",
                     {"rol": "consultor", "permisos": ["requerimientos.consultar"],
                      "revisionEsperada": planner["revision"]})
        self.assertEqual(self.request(A, 200, path)["revision"], 5)
        self.request(A, 403, path, "PUT", data)

    def invalid_references(self, db, draft):
        self.request(ADMIN, 201, ITEMS, "POST", operation(ITEM, codigo="MATERIAL"))
        line = PAPER | {"codigoInsumo": "MATERIAL"}
        context = """BEGIN;
            SET LOCAL pacc.tenant_id='101';
            SET LOCAL pacc.ip='127.0.0.1';
            SET LOCAL pacc.correlacion='referencias';"""
        uid = int(db.sql(context + """
            INSERT INTO pacc.usuario(tenant_id,nombre,correo,departamento_id,emisor,sujeto,estado,resultado,actor)
            VALUES(101,'Mara Torres','responsable@example.invalid',11,'demo','responsable','activo','ALTA_DEMO','demo')
            RETURNING usuario_id;
            COMMIT;"""))
        user = f"/api/v1/usuarios/{uid}"
        options = self.request(A, 200, OPTIONS)

        def create(field, value):
            return self.request(A, 201, ROUTE, "POST", operation(draft | {field: value}))

        def rejected(header, field):
            detail = ROUTE + "/" + header["requerimientoId"]
            self.assertEqual(self.request(A, 200, detail), header)
            problem = self.request(A, 422, detail + "/lineas", "PUT", save(1, line))
            self.assertEqual(problem["code"], "REFERENCIA_NO_DISPONIBLE")
            self.assertIn(field, problem["errors"])
            self.assertEqual(self.request(A, 200, detail), header)
            self.assertEqual(self.request(A, 200, detail + "/lineas")["lineas"], [])

        # El responsable de la cabecera no ocupa un cargo del organigrama. El traslado es válido.
        header = create("responsableId", uid)
        self.assertEqual((header["responsableId"], header["responsable"]), (uid, "Mara Torres"))
        move = {"nombre": "Mara Torres", "departamentoId": 12, "revisionEsperada": 1}
        moved = self.request(ADMIN, 200, user, "PUT", move)
        # La referencia pertenece al borrador. El nombre se consulta dentro del departamento actual.
        rejected(header | {"responsable": None}, "responsableId")
        self.request(ADMIN, 200, user, "PUT", move | {"departamentoId": 11, "revisionEsperada": moved["revision"]})
        self.assertEqual(self.request(A, 200, ROUTE + "/" + header["requerimientoId"]), header)
        for state in ("pendiente='recuperar'", "pendiente=NULL,estado='desactivado'"):
            db.sql(context + f"""UPDATE pacc.usuario SET {state},revision=revision+1
                WHERE tenant_id=101 AND usuario_id={uid}; COMMIT;""")
            rejected(header, "responsableId")
        for table, field, key, status in [("proyecto", "proyectoId", "proyecto_id", "activo"),
                                          ("fuente", "fuenteId", "fuente_id", "activo"),
                                          ("organizacion", "areaId", "nodo_id", "activa")]:
            value = 15 if field == "areaId" else options[table + "s"][0][field]
            header = create(field, value)
            db.sql(f"UPDATE pacc.{table} SET {status}=false WHERE tenant_id=101 AND {key}={value}")
            rejected(header, field)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='guardar_lineas'"), "3")
        self.assertEqual(db.sql("""SELECT has_function_privilege('pacc_app',
            'pacc.validar_referencias_captura(bigint,bigint,bigint,bigint,bigint,bigint,bigint)','EXECUTE')"""), "f")

    def invalid_lines(self, path):
        for key, bad in [("rubro", "  "), ("rubro", "📦" * 121), ("descripcionTecnica", "a" * 2001),
                         ("codigoInsumo", "PAP EL"), ("revisionInsumo", 0), ("precioUnitario", "2,63"),
                         ("precioUnitario", "4.203"), ("cantidadT1", "-1"), ("cantidadT2", "0.00001"),
                         ("cantidadT3", "1E2"), ("cantidadT4", None)]:
            problem = self.request(A, 422, path, "PUT", save(1, PAPER | {key: bad}))
            self.assertIn("lineas[0]." + key, problem["errors"])
        self.request(A, 422, path, "PUT", save(1, None))
        self.request(A, 422, path, "PUT", save(1, PAPER | {"lineaId": str(uuid4())}))
        for price, t1, t2, field in [("10000000000000000", "1", "0", "precioUnitario"),
                                      ("1", "100000000000000", "0", "cantidadT1"),
                                      ("100000000", "100000000", "0", "importeT1"),
                                      (MAX, "99999999999999.9999", "0", "importeT1"),
                                      (MAX, "1", "1", "importeAnual")]:
            line = PAPER | {"precioUnitario": price, "cantidadT1": t1, "cantidadT2": t2}
            problem = self.request(A, 422, path, "PUT", save(1, line))
            self.assertEqual(problem["code"], "MONTO_FUERA_DE_RANGO")
            self.assertIn("lineas[0]." + field, problem["errors"])
        peak = PAPER | {"precioUnitario": MAX, "cantidadT1": "1", "cantidadT2": "0"}
        self.assertIn("lineas[1].montoAnual", self.request(A, 422, path, "PUT", save(1, peak, PAPER))["errors"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
