"""BE-07-01. Compras de dos instituciones con solicitudes y expedientes reales."""
from uuid import uuid4

from escenario_aprobacion import B
from escenario_compras import COMPRAS, PROCESOS, EscenarioCompras, compra
from escenario_consolidacion import SIMPLE
from test_aprobacion_presupuesto import decision
from test_area import approve
from test_cabeceras import OPTIONS, ROUTE, operation
from test_envio import CONTEXT, send
from test_lineas import save

ROLES_B = {"autoridad-b": "autoridad", "director-b": "director", "techo-b": "presupuesto",
           "captura-b": "planificador"}
CONTEXTO_B = CONTEXT.replace("'101'", "'202'")


def ruta(solicitud):
    return f"/api/v1/compras/solicitudes/{solicitud}/ejecucion"


def documento(cabecera, tipo, numero, importe, cantidad, origen=None, dia="02-01", **patch):
    return operation({"expedienteId": cabecera["expedienteId"], "tipo": tipo, "numero": numero,
                      "origenId": origen, "moneda": cabecera["moneda"], "importe": importe,
                      "cantidad": cantidad, "fecha": f"{cabecera['anio']}-{dia}"}, **patch)


class EscenarioEjecucion(EscenarioCompras):
    def solicitud(self, linea, actor=COMPRAS):
        proceso = self.iniciar(compra(linea), actor=actor)
        alta = self.request(actor, 200, f"{PROCESOS}/{proceso['procesoId']}/solicitud",
                            "POST", operation({"revisionEsperada": proceso["revision"]}))
        return self.request(actor, 200, ruta(alta["solicitud"]["solicitudId"]))

    def historial(self, cab, status=200, actor=COMPRAS):
        return self.request(actor, status, ruta(cab["solicitudId"]))

    def registrar(self, cab, datos, status=200, actor=COMPRAS):
        return self.request(actor, status, ruta(cab["solicitudId"]), "POST", datos)


class DosInstituciones(EscenarioEjecucion):
    accounts = EscenarioEjecucion.accounts | {name: name for name in ROLES_B}

    def configure(self, realm, passwords):
        super().configure(realm, passwords)
        for name in ROLES_B:
            self.subjects[name] = str(uuid4())
            realm["users"].append({
                "id": self.subjects[name], "username": name, "enabled": True, "emailVerified": True,
                "firstName": "Ejecución", "lastName": "B", "email": name + "@example.invalid",
                "credentials": [{"type": "password", "temporary": False, "value": passwords[name]}],
            })

    def prepare(self, db, issuer):
        super().prepare(db, issuer)
        for name, role in ROLES_B.items():
            self.users[name] = int(db.sql(CONTEXTO_B + f"""
                INSERT INTO pacc.usuario(tenant_id,nombre,correo,departamento_id,emisor,cuenta,
                    sujeto,estado,resultado,actor)
                VALUES (202,'Z {name}','{name}@example.invalid',22,'{issuer}','{name}',
                    '{self.subjects[name]}','activo','ALTA_DEMO','demo') RETURNING usuario_id"""))
            db.sql(CONTEXTO_B + f"""SELECT pacc.asignar_permisos(202,{self.users[name]},'admin-b',1,
                '{role}',permisos) FROM pacc.rol_delegable WHERE rol='{role}'""")
        db.sql(CONTEXTO_B + f"""
            INSERT INTO pacc.revision_organizacion(tenant_id,nodo_id,revision,responsable_id)
                SELECT 202,nodo_id,2,{self.users['director-b']} FROM pacc.organizacion
                WHERE tenant_id=202 AND codigo='AR-B';
            INSERT INTO pacc.insumo VALUES
                (202,'PAPEL',1,'Papel B',NULL,'14111507','211101','RES',2.50,'ACTIVO','2000-01-01');""")

    def publicar_b(self, db):
        options = self.request("captura-b", 200, OPTIONS)
        [period] = options["periodos"]
        e, p = period["ejercicioId"], period["periodoId"]
        draft = {"ejercicioId": e, "periodoId": p, "anio": period["anio"], "departamentoId": 22,
                 "areaId": options["areas"][0]["areaId"], "responsableId": self.users["director-b"],
                 "proyectoId": options["proyectos"][0]["proyectoId"], "fuenteId": options["fuentes"][0]["fuenteId"]}
        db.sql(CONTEXTO_B + f"""
            INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,departamento_id,proyecto_id,fuente_id,monto,sujeto)
            VALUES (202,{e},'DOP','INSTITUCIONAL',NULL,NULL,NULL,500,'presupuesto'),
                   (202,{e},'DOP','DEPARTAMENTAL',22,NULL,NULL,200,'presupuesto'),
                   (202,{e},'DOP','PROYECTO',NULL,{draft['proyectoId']},NULL,100,'presupuesto'),
                   (202,{e},'DOP','PROYECTO',NULL,{draft['proyectoId']},{draft['fuenteId']},50,'presupuesto');""")
        rp = ROUTE + "/" + self.request("captura-b", 201, ROUTE, "POST", operation(draft))["requerimientoId"]
        self.request("captura-b", 200, rp + "/lineas", "PUT", save(1, SIMPLE))
        for actor, data in (("captura-b", send(2)), ("director-b", approve()), ("techo-b", decision())):
            self.request(actor, 200, rp + "/acciones", "POST", data)
        op = uuid4()
        db.sql(CONTEXTO_B + f"""SELECT pacc.iniciar_consolidacion(202,'admin-b',{e},{p},1,'{op}',NULL);
            SELECT pacc.consolidar(202,'admin-b','{op}')""")
        version = db.sql("SELECT version_id FROM pacc.version_plan WHERE tenant_id=202")
        for rev, action in enumerate(("AprobarVersion", "Publicar"), 1):
            self.request("autoridad-b", 200, f"/api/v1/periodos/{p}/versiones/{version}/acciones",
                         "POST", operation({"accion": action, "revisionEsperada": rev, "motivo": None}))
        [line] = self.lineas(B)
        return self.solicitud(line, B)
