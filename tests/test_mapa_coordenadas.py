"""Coordenadas escritas nos documentos: formato brasileiro não pode derrubar o mapa.

O levantamento topográfico escreve UTM como "E= 686.300,000" — ponto de milhar e vírgula
decimal. Trocar a vírgula por ponto gera "686.300.000", que o float() recusa, e a localização
do processo inteiro se perde.
"""
import importlib.util
import sys
import unittest
from pathlib import Path

BASE = Path(__file__).parents[1]

_spec = importlib.util.spec_from_file_location("sei_mapa", BASE / "sei_mapa.py")
sei_mapa = importlib.util.module_from_spec(_spec)
sys.modules["sei_mapa"] = sei_mapa
_spec.loader.exec_module(sei_mapa)


class CoordenadasTests(unittest.TestCase):
    def test_utm_no_formato_brasileiro(self):
        """Como o topógrafo escreve: milhar com ponto, decimal com vírgula."""
        for texto, esperado in (
            ("686.300,000", 686300.0),    # o caso real que quebrava
            ("686.300", 686300.0),        # só milhar: valia 686,3 e caía fora do fuso
            ("686300", 686300.0),
            ("686300,00", 686300.0),
            ("686300.00", 686300.0),
            ("8.163.625,00", 8163625.0),
            ("8163625", 8163625.0),
        ):
            with self.subTest(texto=texto):
                self.assertAlmostEqual(esperado, sei_mapa._f_utm(texto), places=2)

    def test_geografica_mantem_o_ponto_decimal(self):
        """Em grau decimal o ponto é decimal, não milhar: -16.6869 não pode virar -166869."""
        self.assertAlmostEqual(-16.6869, sei_mapa._f("-16.6869"), places=4)
        self.assertAlmostEqual(-16.6869, sei_mapa._f("-16,6869"), places=4)
        self.assertAlmostEqual(-49.2648, sei_mapa._f("-49,2648"), places=4)

    def test_documento_com_utm_brasileira_localiza_o_processo(self):
        """Antes levantava ValueError e o processo ficava sem ponto no mapa."""
        texto = ("Levantamento topográfico, fuso 22S.\n"
                 "Vértice 1: E= 686.300,000  N= 8.163.625,000\n"
                 "Vértice 2: E=686500 N=8163700\n")
        achado = sei_mapa.coordenadas_do_texto(texto)
        self.assertIsNotNone(achado, "coordenada em formato brasileiro não foi lida")
        lat, lon, fonte = achado
        self.assertTrue(sei_mapa.dentro(lat, lon), f"({lat}, {lon}) caiu fora de Goiânia")
        self.assertIn("UTM", fonte)

    def test_coordenada_impossivel_nao_vira_ponto_no_mapa(self):
        """Valor fora do fuso é descartado, não plotado em lugar errado."""
        self.assertIsNone(sei_mapa.coordenadas_do_texto("E= 686.300,000  N= 123,45"))


if __name__ == "__main__":
    unittest.main()
