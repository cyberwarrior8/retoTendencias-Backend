"""Sesiones OIDC y datos efímeros compartidos por las decisiones de área y presupuesto."""
from uuid import uuid4

from test_cabeceras import A, ADMIN, B, ROUTE, EscenarioBorrador, operation
from test_envio import CONTEXT, prepare_limits, send, setup_draft
from test_lineas import ITEM, ITEMS, PAPER, save

DIRECTOR, OTRO, AJENO = "director-a", "otro-director-a", "director-departamento-12"
PRESUPUESTO = "presupuesto-a"
USERS = "/api/v1/usuarios"
AREA = "/api/v1/organizacion/15"
ROLES = {DIRECTOR: "director", OTRO: "director", AJENO: "director", PRESUPUESTO: "presupuesto"}


class EscenarioAprobacion(EscenarioBorrador):
    distribuir = True
    accounts = {A: "USER_A", B: "USER_B", ADMIN: "ADMIN_A", **{name: name for name in ROLES}}

    def configure(self, realm, passwords):
        super().configure(realm, passwords)
        self.subjects = {name: str(uuid4()) for name in ROLES}
        for name, subject in self.subjects.items():
            realm["users"].append({
                "id": subject, "username": name, "enabled": True, "emailVerified": True,
                "firstName": "Demo", "lastName": "A", "email": name + "@example.invalid",
                "credentials": [{"type": "password", "temporary": False, "value": passwords[name]}]
            })

    def prepare(self, db, issuer):
        # Enlazar cuentas sintéticas del emisor temporal. Los roles se otorgan por la API.
        self.users = {}
        self.grants = {r["rol"]: r["permisos"] for r in self.request(ADMIN, 200, "/api/v1/roles")}
        for name, role in ROLES.items():
            department = 12 if name == AJENO else 11
            uid = db.sql(CONTEXT + f"""
                INSERT INTO pacc.usuario(tenant_id,nombre,correo,departamento_id,emisor,cuenta,
                    sujeto,estado,resultado,actor)
                VALUES (101,'Z {name}','{name}@example.invalid',{department},'{issuer}','{name}',
                    '{self.subjects[name]}','activo','ALTA_DEMO','demo') RETURNING usuario_id""")
            self.users[name] = int(uid)
            self.request(ADMIN, 200, f"{USERS}/{uid}/permisos", "PUT",
                         {"rol": role, "revisionEsperada": 1, "permisos": self.grants[role]})
            self.assertEqual(self.request(name, 200, "/api/v1/sesion")["rol"], role)
        self.asignar(DIRECTOR)
        self.request(ADMIN, 201, ITEMS, "POST", operation(ITEM))
        self.draft = setup_draft(self)
        prepare_limits(db, self.draft)

    def asignar(self, account):
        area = self.request(ADMIN, 200, AREA)
        update = {key: area[key] for key in ("tipo", "codigo", "nombre", "padreId")}
        return self.request(ADMIN, 200, AREA, "PUT", update | {
            "revisionEsperada": area["revision"], "responsableId": self.users.get(account)
        })

    def enviar(self, linea=PAPER):
        created = self.request(A, 201, ROUTE, "POST", operation(self.draft))
        route = ROUTE + "/" + created["requerimientoId"]
        self.request(A, 200, route + "/lineas", "PUT", save(1, linea))
        self.request(A, 200, route + "/acciones", "POST", send(2))
        return route
