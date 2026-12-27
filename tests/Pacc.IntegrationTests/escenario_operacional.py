"""Muestra compartida de BE-09-02 para consultas, exportaciones y portal de ensayo."""
from urllib.parse import urlencode

from escenario_aprobacion import B
from escenario_compras import COMPRAS
from escenario_reportes import AUTORIDAD, EscenarioReportes
from test_envio import CONTEXT

COMPRAS_REPORTE = "/api/v1/reportes/compras"
NORTE = '="Oficina, Norte"'
SUR = "Papelería Sur"
TALLER = "@Taller"
SOLO_B = "Solo B"


class EscenarioOperacional(EscenarioReportes):
    def prepare(self, db, issuer):
        super().prepare(db, issuer)
        fiscal = self.draft["ejercicioId"]
        year = self.draft["anio"]
        self.proyecto_11 = self.draft["proyectoId"]
        self.proyecto_12 = int(db.sql(CONTEXT + f"""
            INSERT INTO pacc.proyecto(tenant_id,ejercicio_id,codigo,nombre)
            VALUES (101,{fiscal},'RP-12','Equipamiento del taller') RETURNING proyecto_id"""))
        self.draft12["proyectoId"] = self.proyecto_12
        db.sql(CONTEXT + f"""
            INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,proyecto_id,fuente_id,monto,sujeto)
            VALUES (101,{fiscal},'DOP','PROYECTO',{self.proyecto_12},NULL,100,'presupuesto'),
                   (101,{fiscal},'DOP','PROYECTO',{self.proyecto_12},{self.draft12["fuenteId"]},100,'presupuesto');
            INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,departamento_id,proyecto_id,monto,sujeto)
            VALUES (101,{fiscal},'DOP','PARTICIPACION',12,{self.proyecto_12},100,'presupuesto')""")
        self.proyecto_b = int(db.sql(f"""
            SELECT proyecto_id FROM pacc.proyecto JOIN pacc.ejercicio USING(tenant_id,ejercicio_id)
            WHERE tenant_id=202 AND anio={year} AND codigo='DEMO-P'"""))

        def partida(tenant, anio, codigo, nombre):
            return int(db.sql(f"""
                INSERT INTO pacc.partida(tenant_id,ejercicio_id,codigo,nombre)
                SELECT tenant_id,ejercicio_id,'{codigo}','{nombre}' FROM pacc.ejercicio
                WHERE tenant_id={tenant} AND anio={anio} RETURNING partida_id"""))

        self.partida_11 = partida(101, year, "PT-11", "Suministros de oficina")
        self.partida_12 = partida(101, year, "PT-12", "Suministros del taller")
        self.partida_b = partida(202, year, "PT-11", "Materiales de B")
        self.partida_usd = partida(101, 9000, "PT-11", "Otro ejercicio")

    def registrar(self, cab, datos, status=200, actor=COMPRAS):
        # Completar solo las órdenes de la muestra. OC-4 conserva el formato anterior a 038.
        if datos["tipo"] == "orden" and "proveedor" not in datos and "partidaId" not in datos:
            dimensions = {
                (COMPRAS, "OC-1"): (NORTE, self.partida_11),
                (COMPRAS, "OC-2"): (SUR, self.partida_11),
                (COMPRAS, "OC-3"): (TALLER, self.partida_12),
                (B, "OC-1"): (SOLO_B, self.partida_b),
            }.get((actor, datos["numero"]))
            if dimensions:
                datos = datos | {"proveedor": dimensions[0], "partidaId": dimensions[1]}
                if actor == COMPRAS and datos["numero"] == "OC-1":
                    self.cabecera_11 = cab
                    self.orden_11 = datos
        return super().registrar(cab, datos, status, actor)

    def compras(self, actor=AUTORIDAD, status=200, **filters):
        filters.setdefault("periodoId", self.periodo_a)
        return self.request(actor, status, COMPRAS_REPORTE + "?" + urlencode(filters))

    def combinacion(self):
        return {"periodoId": self.periodo_a, "moneda": "DOP", "trimestre": 1, "departamentoId": 11,
                "proyectoId": self.proyecto_11, "proveedor": NORTE, "partidaId": self.partida_11}
