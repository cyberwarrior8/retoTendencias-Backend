"""FE-06-03. Resolución de la imagen local sin iniciar servicios."""
import os
import unittest
from unittest.mock import patch

from escenario_documentos import ROOT, dev, imagen_minio


class ImagenMinio(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, PACC_MINIO_TEST_IMAGE=""))
        self.env = self.enterContext(patch.object(dev, "ENV"))
        self.env.is_file.return_value = True
        self.docker = self.enterContext(patch("escenario_documentos.subprocess"))

    def test_preferencia_explicita(self):
        os.environ["PACC_MINIO_TEST_IMAGE"] = "prueba/minio:v1"
        self.assertEqual(imagen_minio(), "prueba/minio:v1")
        self.docker.run.assert_not_called()
        self.docker.check_output.assert_not_called()

    def test_etiqueta_existente(self):
        self.docker.run.return_value.returncode = 0
        self.assertEqual(imagen_minio(), "pacc-local/minio:20251015")
        self.docker.check_output.assert_not_called()

    def test_desde_el_portal_con_imagen_de_compose(self):
        self.docker.run.return_value.returncode = 1
        self.docker.check_output.return_value = "pacc-ensayo-minio\r\n"
        self.assertEqual(imagen_minio(), "pacc-ensayo-minio")
        self.docker.check_output.assert_called_once_with(
            [*dev.COMPOSE, "config", "--images", "minio"], cwd=ROOT, text=True)

    def test_sin_configuracion_de_desarrollo(self):
        self.env.is_file.return_value = False
        self.assertEqual(imagen_minio(), "pacc-local/minio:20251015")
        self.docker.check_output.assert_not_called()

    def test_servicio_ambiguo(self):
        self.docker.run.return_value.returncode = 1
        for salida in ("", "minio\npostgres\n"):
            with self.subTest(salida=salida), self.assertRaises(RuntimeError):
                self.docker.check_output.return_value = salida
                imagen_minio()


if __name__ == "__main__":
    unittest.main()
