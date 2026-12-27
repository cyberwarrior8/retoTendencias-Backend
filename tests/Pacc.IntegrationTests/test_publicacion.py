"""BE-05-04 · ESC-030. Decisiones, concurrencia y publicación exclusivamente interna."""
import unittest

from escenario_aprobacion import A, ADMIN, B, DIRECTOR, OTRO, PRESUPUESTO, USERS
from escenario_publicacion import EscenarioPublicacion, aprobar, publicar
from test_cabeceras import operation
from test_envio import CONTEXT, balances
from test_lineas import PAPER


class Publicacion(EscenarioPublicacion):
    def test_publicacion(self):
        self.ejecutar("030_publicacion", self.check_flow)

    def check_flow(self, db):
        self.publicada(404)
        self.publicada(403, A)
        first, original = self.publicar_dos()
        v1 = first["versionId"]
        self.assertEqual((original["total"], original["moneda"], original["corte"]), ("50.06", "DOP", first["corte"]))
        self.vincular_compra(db, v1)
        links = self.links(db)
        self.assertEqual(len(links.splitlines()), 2)
        self.aprobar_presupuesto(self.aprobar_area(11, PAPER))
        before = balances(db)
        second = self.consolidar(self.nueva())["version"]
        v2 = second["versionId"]
        self.assertEqual(second["total"], "70.09")
        self.assertEqual(self.publicada(), original)
        self.assertEqual(self.request(OTRO, 200, self.acciones(v2)), [])
        self.validar_acceso(db, v2)
        self.validar_entradas(v2, second)
        self.assertEqual(self.decidir(v2, publicar() | {"revisionEsperada": 1}, 409)["code"],
                         "TRANSICION_NO_DISPONIBLE")
        self.assertEqual(self.decidir(v1, aprobar(), 409)["code"], "REVISION_OBSOLETA")
        self.assertEqual(self.decidir(v2, aprobar() | {"revisionEsperada": 2}, 409)["code"], "REVISION_OBSOLETA")

        # Dos POST de la misma intención bloqueados simultáneamente en el servidor.
        data = aprobar("  " + "📦" * 1000 + " ")
        path = self.acciones(v2)
        (status, approved), (again, copy) = self.compete(db, path, data, data, OTRO)
        self.assertEqual((status, again, approved), (200, 200, copy))
        self.assertEqual((approved["estadoAnterior"], approved["estado"], approved["revision"], approved["motivo"]),
                         ("consolidado", "aprobado_autoridad", 2, "📦" * 1000))
        self.assertEqual(self.publicada(), original)
        self.assertEqual(self.request(ADMIN, 200, path), [approved])
        self.assertEqual(self.decidir(v2, aprobar() | {"revisionEsperada": 2}, 409)["code"],
                         "TRANSICION_NO_DISPONIBLE")
        self.assertEqual(self.decidir(v2, publicar() | {"revisionEsperada": 1}, 409)["code"], "REVISION_OBSOLETA")
        self.comprobar_referencia(v1, v2, data)
        self.validar_revocacion(db, v2, data)

        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo CHECK (accion<>'Publicar') NOT VALID")
        failed = publicar()
        self.assertEqual(self.decidir(v2, failed, 503)["code"], "AUDITORIA_NO_DISPONIBLE")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")
        self.request(OTRO, 404, path + "/" + failed["referenciaOperacion"])
        self.assertEqual(self.publicada(), original)
        self.assertEqual(self.request(OTRO, 200, path), [approved])
        self.assertEqual(self.links(db), links)

        # Dos UUID distintos sobre la misma revisión. Una sola publicación y un solo evento.
        other = publicar("Aprobar el corte del ejercicio")
        (success, published), (conflict, error) = self.compete(db, path, failed, other, OTRO)
        self.assertEqual((success, conflict, error["code"]), (200, 409, "REVISION_OBSOLETA"))
        winner = failed if published["referenciaOperacion"] == failed["referenciaOperacion"] else other
        self.assertEqual((published["estadoAnterior"], published["estado"], published["revision"]),
                         ("aprobado_autoridad", "publicado", 3))
        receipt = path + "/" + winner["referenciaOperacion"]
        self.assertEqual(self.decidir(v2, winner), published)
        self.assertEqual(self.request(OTRO, 200, receipt), published)
        self.assertEqual(self.request(ADMIN, 200, path), [approved, published])
        self.assertEqual(self.decidir(v2, publicar() | {"revisionEsperada": 3}, 409)["code"],
                         "TRANSICION_NO_DISPONIBLE")
        confirmed = self.publicada()
        self.assertEqual(confirmed, {k: published[k] for k in (
            "tenantId", "ejercicioId", "periodoId", "versionId", "revision", "referenciaOperacion",
            "instante", "corte", "total", "moneda")})
        self.assertEqual((confirmed["versionId"], confirmed["total"], confirmed["corte"]),
                         (v2, second["total"], second["corte"]))
        self.assertEqual(self.publicada(actor=OTRO), confirmed)
        self.assertEqual(self.request(ADMIN, 200, self.versions + f"/{v2}"), second)
        self.verificar_eventos(db, v2)
        self.publicada(404, B)
        self.request(B, 404, path)
        self.request(B, 404, receipt)
        self.assertEqual(db.sql("SET pacc.tenant_id='202'; SELECT count(*) FROM pacc.decision_plan;"
                                "SELECT count(*) FROM pacc.version_publicada", "pacc_app"), "0\n0")

        # Una generación posterior falla en una transacción independiente, sin enviar nada.
        db.sql("""BEGIN;
            CREATE TEMP TABLE archivo_ensayo (version_id bigint, archivo text NOT NULL);
            DO $$ BEGIN
                INSERT INTO archivo_ensayo SELECT version_id,NULL FROM pacc.version_publicada WHERE tenant_id=101;
                RAISE EXCEPTION 'No se produjo el fallo del archivo';
            EXCEPTION WHEN not_null_violation THEN NULL;
            END $$;
            ROLLBACK;""")
        self.assertEqual(self.publicada(), confirmed)
        self.assertEqual(self.links(db), links)

        # Recuperar vuelve a exigir las dos decisiones y respeta la versión citada por Compras.
        restore = operation({"versionActualId": v2, "revisionEsperada": 3, "revisionPeriodo": 1,
                             "motivo": "Recuperar el primer corte"})
        third = self.request(ADMIN, 200, self.versions + f"/{v1}/recuperar", "POST", restore)
        v3 = third["versionId"]
        self.assertEqual((third["grupos"], third["corte"]), (first["grupos"], first["corte"]))
        self.assertEqual(self.publicada(), confirmed)
        self.assertEqual(self.decidir(v3, publicar() | {"revisionEsperada": 1}, 409)["code"],
                         "TRANSICION_NO_DISPONIBLE")
        self.assertEqual(self.decidir(v3, aprobar() | {"referenciaOperacion": restore["referenciaOperacion"]},
                                      409)["code"], "CONFLICTO_IDEMPOTENCIA")
        latest = self.publicar_version(v3)
        self.assertEqual((latest["corte"], latest["total"]), (first["corte"], first["total"]))
        history = self.request(ADMIN, 200, self.versions)["versiones"]
        self.assertEqual([(v["versionId"], v["estado"], v["publicadaVigente"]) for v in history],
                         [(v3, "publicado", True), (v2, "publicado", False), (v1, "publicado", False)])
        self.assertEqual(self.links(db), links)
        self.assertEqual(self.decidir(v2, winner), published)
        self.assertEqual(self.request(OTRO, 200, receipt), published)
        self.assertEqual(self.publicada(), latest)
        self.assertEqual(self.request(ADMIN, 200, self.versions + f"/{v1}"), first)

        # Ni una aprobación de una candidata anterior ni un periodo suspendido autorizan una publicación.
        fourth = self.consolidar(self.nueva())["version"]["versionId"]
        self.decidir(fourth, aprobar())
        fifth = self.consolidar(self.nueva())["version"]["versionId"]
        self.assertEqual(self.decidir(fourth, publicar(), 409)["code"], "REVISION_OBSOLETA")
        self.decidir(fifth, aprobar())
        self.request(ADMIN, 200, self.periodo + "/estado", "PUT", {"accion": "suspender", "motivo": "Revisión institucional", "revisionEsperada": 1})
        self.assertEqual(self.decidir(fifth, publicar(), 409)["code"], "PERIODO_NO_DISPONIBLE")
        self.assertEqual(self.decidir(v2, winner), published)
        self.assertEqual(self.publicada(), latest)
        self.assertEqual(balances(db), before)
        self.assertEqual(self.links(db), links)

    def validar_acceso(self, db, version):
        self.assertEqual(db.sql("""SELECT has_table_privilege('pacc_app','pacc.decision_plan',
            'INSERT,UPDATE,DELETE,TRUNCATE')"""), "f")
        for actor in (A, ADMIN, DIRECTOR, PRESUPUESTO):
            self.decidir(version, aprobar(), 403, actor)
            self.decidir(version, publicar(), 403, actor)
        db.sql(CONTEXT.replace("'101'", "'202'") + """
            SELECT pacc.asignar_permisos(202,usuario_id,'admin-b',revision,'autoridad',
                ARRAY['planes.consultar','planes.aprobar','planes.publicar'])
            FROM pacc.usuario WHERE tenant_id=202 AND cuenta='planificador-b'""")
        self.decidir(version, aprobar(), 404, B)
        self.request(B, 404, self.acciones(version))
        self.decidir(version + 100, aprobar(), 404)
        self.request(ADMIN, 404, self.acciones(version + 100))
        self.limitar_a("planes.publicar")
        self.decidir(version, aprobar(), 403)
        self.perfil(OTRO, "autoridad")

    def validar_entradas(self, version, source):
        for patch in ({"tenantId": 202}, {"sujeto": "otro"}, {"canalInterno": True}):
            self.decidir(version, aprobar() | patch, 400)
        for field, value in (("accion", "Enviar"), ("revisionEsperada", 0), ("motivo", "📦" * 1001),
                             ("motivo", "x\0y"), ("referenciaOperacion", "00000000-0000-0000-0000-000000000000")):
            self.assertIn(field, self.decidir(version, aprobar() | {field: value}, 422)["errors"])
        self.assertEqual(self.decidir(version, aprobar() | {"referenciaOperacion": source["referenciaOperacion"]},
                                      409)["code"], "CONFLICTO_IDEMPOTENCIA")

    def comprobar_referencia(self, v1, v2, data):
        op = {"referenciaOperacion": data["referenciaOperacion"]}
        for patch in ({"motivo": "Distinto"}, {"revisionEsperada": 2}, {"accion": "Publicar"}):
            self.assertEqual(self.decidir(v2, data | patch, 409)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.decidir(v1, data, 409)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.consolidar(self.nueva() | op, 409)["code"], "CONFLICTO_IDEMPOTENCIA")
        restore = op | {"versionActualId": v2, "revisionEsperada": 2, "revisionPeriodo": 1, "motivo": "Corte"}
        self.assertEqual(self.request(ADMIN, 409, self.versions + f"/{v1}/recuperar", "POST", restore)["code"],
                         "CONFLICTO_IDEMPOTENCIA")

    def limitar_a(self, permission):
        user = f"{USERS}/{self.users[OTRO]}"
        revision = self.request(ADMIN, 200, user)["revision"]
        self.request(ADMIN, 200, user + "/permisos", "PUT", {
            "rol": "autoridad", "permisos": ["planes.consultar", permission], "revisionEsperada": revision})

    def validar_revocacion(self, db, version, data):
        receipt = self.acciones(version) + "/" + data["referenciaOperacion"]
        # Los dos HTTP ya pasaron el control de la sesión cuando se retira el permiso.
        revoke = CONTEXT + f"""
            SELECT pacc.asignar_permisos(101,usuario_id,'admin-a',revision,'autoridad',
                ARRAY['planes.consultar','planes.aprobar'])
            FROM pacc.usuario WHERE tenant_id=101 AND usuario_id={self.users[OTRO]};"""
        results = self.compete(db, self.acciones(version), publicar(), publicar(), OTRO, revoke)
        self.assertEqual([status for status, _ in results], [403, 403])
        self.decidir(version, publicar(), 403)
        self.limitar_a("planes.publicar")
        self.request(OTRO, 403, receipt)
        self.decidir(version, data, 403)
        self.perfil(OTRO, "autoridad")
        self.perfil(PRESUPUESTO, "autoridad")
        self.request(PRESUPUESTO, 404, receipt)
        self.assertEqual(self.decidir(version, data, 409, PRESUPUESTO)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.perfil(PRESUPUESTO, "presupuesto")

    def verificar_eventos(self, db, version):
        self.assertEqual(db.sql(f"""SELECT d.revision,d.accion,a.anterior->>'estado',a.posterior->>'estado'
            FROM pacc.decision_plan d JOIN pacc.evento_auditoria a
                ON a.tenant_id=d.tenant_id AND a.clave=d.version_id::text AND a.entidad='version_plan'
                AND a.revision=d.revision AND a.sujeto=d.sujeto AND a.accion=d.accion
            WHERE d.tenant_id=101 AND d.version_id={version} AND d.sujeto='{self.subjects[OTRO]}'
              AND a.posterior->>'referenciaOperacion'=d.operacion::text
              AND (a.posterior->>'total')::numeric=70.09 ORDER BY d.revision""").splitlines(),
            ["2|AprobarVersion|consolidado|aprobado_autoridad", "3|Publicar|aprobado_autoridad|publicado"])


class CanalDeshabilitado(EscenarioPublicacion):
    server_config = {"Planes__PublicacionInterna": "false"}

    def test_canal(self):
        self.ejecutar("030_publicacion", self.check_canal)

    def check_canal(self, db):
        self.aprobar_dos()
        version = self.consolidar(self.nueva())["version"]["versionId"]
        self.perfil(OTRO, "autoridad")
        self.decidir(version, aprobar())
        self.assertEqual(self.decidir(version, publicar(), 409)["code"], "PUBLICACION_DESHABILITADA")
        self.publicada(404)
        [approved] = self.request(ADMIN, 200, self.acciones(version))
        self.assertEqual(approved["estado"], "aprobado_autoridad")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='Publicar'"), "0")


if __name__ == "__main__":
    unittest.main(verbosity=2)
