"""Aprobaciones reales de dos departamentos para las versiones del plan de ensayo."""
from escenario_aprobacion import A, ADMIN, AJENO, DIRECTOR, OTRO, PRESUPUESTO, USERS, EscenarioAprobacion
from test_aprobacion_presupuesto import decision
from test_area import approve
from test_cabeceras import ROUTE, operation
from test_envio import CONTEXT, send
from test_lineas import PAPER, save

ORGANIZATION = "/api/v1/organizacion"
SIMPLE = PAPER | {"precioUnitario": "2.50", "cantidadT1": "1", "cantidadT2": "0"}


class EscenarioConsolidacion(EscenarioAprobacion):
    def prepare(self, db, issuer):
        super().prepare(db, issuer)
        self.periodo = f"/api/v1/periodos/{self.draft['periodoId']}"
        self.lotes = self.periodo + "/consolidaciones"
        self.versions = self.periodo + "/versiones"
        self.draft["responsableId"] = self.users[DIRECTOR]
        self.perfil(OTRO, "planificador")
        self.request(ADMIN, 200, f"{USERS}/{self.users[OTRO]}", "PUT", {
            "nombre": "Planificador 12", "departamentoId": 12, "revisionEsperada": 3})
        unit = self.request(ADMIN, 201, ORGANIZATION, "POST", {
            "tipo": "unidad", "codigo": "U12", "nombre": "Unidad 12", "padreId": 12, "responsableId": None})
        area = self.request(ADMIN, 201, ORGANIZATION, "POST", {
            "tipo": "area", "codigo": "AR12", "nombre": "Área 12", "padreId": unit["nodoId"],
            "responsableId": self.users[AJENO]})
        self.draft12 = self.draft | {"departamentoId": 12, "areaId": area["nodoId"],
                                     "responsableId": self.users[AJENO]}
        db.sql(CONTEXT + f"""
            INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,departamento_id,monto,sujeto)
            VALUES (101,{self.draft["ejercicioId"]},'DOP','DEPARTAMENTAL',12,200,'presupuesto');
            UPDATE pacc.techo SET monto=70,revision=revision+1 WHERE tenant_id=101 AND nivel='PARTICIPACION';
            INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,departamento_id,proyecto_id,monto,sujeto)
            VALUES (101,{self.draft["ejercicioId"]},'DOP','PARTICIPACION',12,{self.draft["proyectoId"]},30,'presupuesto');
            UPDATE pacc.techo SET monto=100,revision=revision+1 WHERE tenant_id=101 AND fuente_id IS NOT NULL;
            INSERT INTO pacc.unidades_medida VALUES (101,'UND','Unidad');
            INSERT INTO pacc.auxiliares_presupuestarios VALUES (101,'211102','Otros');
            INSERT INTO pacc.insumo VALUES
              (101,'OTRO-UND',1,'Papel por unidad',NULL,'14111507','211101','UND',2.50,'ACTIVO','2000-01-01'),
              (101,'OTRO-AUX',1,'Papel auxiliar',NULL,'14111507','211102','RES',2.50,'ACTIVO','2000-01-01');""")

    def perfil(self, account, role):
        user = f"{USERS}/{self.users[account]}"
        revision = self.request(ADMIN, 200, user)["revision"]
        return self.request(ADMIN, 200, user + "/permisos", "PUT", {
            "rol": role, "permisos": self.grants[role], "revisionEsperada": revision})

    def aprobar_area(self, dept, *lines):
        planner, director, draft = (A, DIRECTOR, self.draft) if dept == 11 else (OTRO, AJENO, self.draft12)
        rid = self.request(planner, 201, ROUTE, "POST", operation(draft))["requerimientoId"]
        route = ROUTE + "/" + rid
        self.request(planner, 200, route + "/lineas", "PUT", save(1, *lines))
        self.request(planner, 200, route + "/acciones", "POST", send(2))
        self.request(director, 200, route + "/acciones", "POST", approve())
        return rid

    def aprobar_presupuesto(self, rid):
        return self.request(PRESUPUESTO, 200, ROUTE + "/" + rid + "/acciones", "POST", decision())

    def aprobar_dos(self):
        first = self.aprobar_area(11, PAPER, SIMPLE, SIMPLE | {"rubro": "Taller"},
                                  SIMPLE | {"codigoInsumo": "OTRO-UND"}, SIMPLE | {"codigoInsumo": "OTRO-AUX"})
        second = self.aprobar_area(12, PAPER)
        self.assertEqual(self.aprobar_presupuesto(first)["montoAnual"], "30.03")
        self.assertEqual(self.aprobar_presupuesto(second)["montoAnual"], "20.03")
        return first, second

    def nueva(self, revision=1, **patch):
        return operation({"ejercicioId": self.draft["ejercicioId"], "revisionEsperada": revision}, **patch)

    def consolidar(self, data, status=200):
        return self.request(ADMIN, status, self.lotes, "POST", data)

    def consultar(self, data, status=200):
        return self.request(ADMIN, status, self.lotes + "/" + data["referenciaOperacion"])
