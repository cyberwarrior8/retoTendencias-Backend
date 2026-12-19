"""Muestra de panel para API, navegador y QA. Solo datos de ensayo y servicios locales."""
from urllib.parse import urlencode
from uuid import uuid4

from escenario_aprobacion import ADMIN, B, OTRO
from escenario_compras import COMPRAS
from escenario_consolidacion import ORGANIZATION
from escenario_ejecucion import DosInstituciones, documento
from test_envio import CONTEXT
from test_lineas import PAPER

AUTORIDAD = OTRO
AUTORIDAD_B = "autoridad-b"
AUDITOR = "auditor-reportes"
CONSULTOR = "consultor-reportes"
LECTORES = {AUDITOR: "auditor", CONSULTOR: "consultor"}
OPCIONES = "/api/v1/reportes/opciones"
PANEL = "/api/v1/reportes/panel"


class EscenarioReportes(DosInstituciones):
    accounts = DosInstituciones.accounts | {name: name for name in LECTORES}

    def configure(self, realm, passwords):
        super().configure(realm, passwords)
        for name in LECTORES:
            self.subjects[name] = str(uuid4())
            realm["users"].append({
                "id": self.subjects[name], "username": name, "enabled": True, "emailVerified": True,
                "firstName": "Reportes", "lastName": "A", "email": name + "@example.invalid",
                "credentials": [{"type": "password", "temporary": False, "value": passwords[name]}],
            })

    def prepare(self, db, issuer):
        super().prepare(db, issuer)
        for name, role in LECTORES.items():
            self.users[name] = int(db.sql(CONTEXT + f"""
                INSERT INTO pacc.usuario(tenant_id,nombre,correo,departamento_id,emisor,cuenta,
                    sujeto,estado,resultado,actor)
                VALUES (101,'Z {name}','{name}@example.invalid',11,'{issuer}','{name}',
                    '{self.subjects[name]}','activo','ALTA_DEMO','demo') RETURNING usuario_id"""))
            self.perfil(name, role)
        self.sin_datos = self.request(ADMIN, 201, ORGANIZATION, "POST", {
            "tipo": "departamento", "codigo": "DSD", "nombre": "Departamento sin movimientos",
            "padreId": 10, "responsableId": None})["nodoId"]
        self.periodo_a = self.draft["periodoId"]
        self.periodo_usd = int(db.sql("""
            WITH otro AS (
                INSERT INTO pacc.ejercicio(tenant_id,anio,moneda) VALUES (101,9000,'USD')
                RETURNING tenant_id,ejercicio_id)
            INSERT INTO pacc.periodo(tenant_id,ejercicio_id,desde,hasta,estado)
                SELECT tenant_id,ejercicio_id,'9000-01-01','9000-12-31','abierto' FROM otro
                RETURNING periodo_id"""))

    def panel(self, actor=AUTORIDAD, status=200, **filters):
        filters.setdefault("periodoId", self.periodo_a)
        return self.request(actor, status, PANEL + "?" + urlencode(filters))

    def muestra(self, db):
        """Publicar las dos instituciones y registrar movimientos mediante la API de compras."""
        _, self.publicacion = self.publicar_dos()
        lines = self.lineas()
        a = self.solicitud(self.oficina(lines))
        b = self.solicitud(self.oficina(lines, 12))
        c = self.solicitud(self.oficina(lines, 12, 2))

        def add(header, kind, number, amount, quantity, date, parent=None, actor=COMPRAS):
            origin = parent["registroId"] if parent else None
            return self.registrar(header, documento(header, kind, number, amount, quantity, origin, date),
                                  actor=actor)

        # Departamento 11. La primera orden se completa por contrato en dos entregas.
        # La segunda recibe la cantidad completa, pero falta un centavo del importe.
        first = add(a, "orden", "OC-1", "4.00", "0.80", "01-10")
        contract = add(a, "contrato", "CT-1", "4.00", "0.80", "01-11", first)
        r1 = add(a, "recepcion", "REC-1", "2.00", "0.40", "01-12", contract)
        r2 = add(a, "recepcion", "REC-2", "2.00", "0.40", "01-15", contract)
        f1 = add(a, "factura", "FAC-1", "2.00", None, "01-16", r1)
        f2 = add(a, "factura", "FAC-2", "2.00", None, "04-01", r2)
        second = add(a, "orden", "OC-2", "3.51", "0.70", "01-10")
        r3 = add(a, "recepcion", "REC-3", "3.50", "0.70", "01-15", second)
        f3 = add(a, "factura", "FAC-3", "3.00", None, "01-20", r3)

        # Departamento 12. La tercera orden recibe el importe, pero falta 0.0001 RES.
        # La cuarta, de otro trimestre, queda sin recepción y no aporta días al promedio.
        third = add(b, "orden", "OC-3", "5.01", "0.50", "03-01")
        r4 = add(b, "recepcion", "REC-4", "5.01", "0.4999", "03-08", third)
        f4 = add(b, "factura", "FAC-4", "4.00", None, "03-09", r4)
        fourth = add(c, "orden", "OC-4", "15.02", "1.50", "04-01")
        self.antes_de_pagar = fourth["creado"]
        self.primer_pago = add(a, "pago", "P-1", "1.00", None, "01-31", f1)
        add(a, "pago", "P-2", "0.50", None, "06-30", f1)
        add(a, "pago", "P-3", "1.50", None, "07-01", f2)
        add(a, "pago", "P-4", "2.00", None, "01-31", f3)
        add(b, "pago", "P-5", "1.00", None, "03-31", f4)

        # B repite los números de A en el mismo ejercicio y paga la totalidad.
        other = self.publicar_b(db)
        self.periodo_b = self.lineas(B)[0]["periodoId"]
        ob = add(other, "orden", "OC-1", "2.50", "1", "01-01", actor=B)
        rb = add(other, "recepcion", "REC-1", "2.50", "1", "01-01", ob, B)
        fb = add(other, "factura", "FAC-1", "2.50", None, "01-02", rb, B)
        add(other, "pago", "P-1", "2.50", None, "01-03", fb, B)

    def nueva_publicacion(self):
        self.aprobar_presupuesto(self.aprobar_area(11, PAPER))
        version = self.consolidar(self.nueva())["version"]
        return self.publicar_version(version["versionId"])
