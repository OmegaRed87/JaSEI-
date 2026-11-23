import json
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sei_calculos
from jasei import analise, rotinas


class Revisao20261123G(unittest.TestCase):
    def itens(self, dados):
        resultado, _ = sei_calculos.conferir(dados)
        return resultado["secoes"][0]["itens"]

    def test_a1_cbr_original_dispara_um_metro_independentemente_do_dimensionamento(self):
        via = {
            "via": "Via sintética", "cbr_subleito": 1.5, "cbr_substituicao": 8,
            "cbr_dimensionamento": 6, "espessura_substituicao_cm": 90, "N": 1_000_000,
            "camadas": [{"camada": "revestimento", "material": "CBUQ", "espessura_cm": 5},
                        {"camada": "base", "material": "BGS", "espessura_cm": 25}],
        }
        rel, _ = sei_calculos.conferir({"pavimento": [via]})
        secao = rel["secoes"][0]
        self.assertEqual(secao["tabela"][0]["CBR de projeto (%)"], 6)
        self.assertTrue(any("DNER 667" in i["ref"] and i["status"] == "VERIFICAR"
                            for i in secao["itens"]))
        via.pop("cbr_dimensionamento")
        itens = self.itens({"pavimento": [via]})
        # sem o CBR adotado declarado, vale o da troca que leva o subleito a 8% ou mais (como antes da 12ª)
        self.assertTrue(any(i["ref"] == "Via sintética: Hm" and "CBR 8%" in i["texto"] for i in itens))
        self.assertTrue(any(i["ref"] == "Via sintética: H20" for i in itens))
        via.pop("cbr_subleito")
        itens = self.itens({"pavimento": [via]})
        self.assertTrue(any(i["ref"] == "Via sintética: subleito" and "original" in i["texto"]
                            and i["status"] == "ALERTA" for i in itens))
        self.assertFalse(any("DNER 667" in i["ref"] for i in itens))
        comando = (Path(__file__).resolve().parents[1] / ".claude" / "commands" / "conferir-calculos.md").read_text()
        self.assertIn('"cbr_subleito" o CBR do subleito original', comando)
        self.assertIn('"cbr_dimensionamento" o CBR adotado', comando)

    def test_b1_consulta_descarta_aplicacao_quando_publicacao_troca_analise_e_conferencia(self):
        numero = "26.18.000000001-4"
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            arq = pasta / "analise.json"
            cache = pasta / "conferencia_calculos.json"
            arq.write_text(json.dumps({"profundidade": "completa", "pendencias": ["original"]}))
            cache.write_text(json.dumps({"pendencias": ["🧮 antiga"], "gerado_em": "antiga"}))

            @contextmanager
            def publicar_antes_de_entregar_trava(_):
                arq.write_text(json.dumps({"profundidade": "minuciosa", "pendencias": ["nova análise"]}))
                cache.write_text(json.dumps({
                    "pendencias": ["🧮 nova"], "gerado_em": "nova", "contagem": {"VERIFICAR": 1},
                    "secoes": [{"itens": [{"status": "INTERNO", "ref": "Interno", "texto": "novo"}]}],
                }))
                analise.aplicar_calculos(numero, processo_travado=True)
                publicado = arq.read_bytes()
                yield
                self.assertEqual(arq.read_bytes(), publicado)

            with patch.object(analise, "pasta_do_processo", return_value=pasta), \
                    patch.object(rotinas, "trava_processo", side_effect=publicar_antes_de_entregar_trava):
                self.assertIsNone(analise.aplicar_calculos(numero))
            final = json.loads(arq.read_text())
            self.assertEqual(final["pendencias"], ["nova análise", "🧮 nova"])
            self.assertEqual(final["avisos_internos"], ["Interno: novo"])
            self.assertEqual(final["calculos"], {"conferido_em": "nova", "contagem": {"VERIFICAR": 1}})

    def test_c1_volume_sem_tr_so_tem_estimativa_e_deficiencia_no_minimo(self):
        r = {"area_ha": 20, "c_pos": .60, "tc_min": 15, "kc": 1.10, "qs_proj": .15, "volume_proj": 12000}
        for tr, declarado, status in ((None, 12000, "ALERTA"), (None, 10000, "VERIFICAR"),
                                       (20, 12000, "OK"), (50, 12000, "VERIFICAR")):
            with self.subTest(tr=tr, declarado=declarado):
                itens = self.itens({"reservatorio": dict(r, T=tr, volume_proj=declarado)})
                volume = next(i for i in itens if i["ref"] == "Volume")
                self.assertEqual(volume["status"], status)
                if tr is None:
                    self.assertIn("20 anos", volume["texto"])
