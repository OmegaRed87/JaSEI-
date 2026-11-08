import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_unidades as U

GERCON_CLASSES = [
    "Orçamento: elaboração a partir de projeto",
    "Orçamento: análise/aprovação",
    "Orçamento: atualização de data-base / revisão",
    "TR / ETP / ECO / Projeto Básico / instrução de licitação",
    "Licitação: diligência de instrução (SEMAD, SECAP, PGM, Comitê de Gastos)",
    "Licitação: esclarecimento ou impugnação de licitante",
    "Licitação: análise de proposta de preços / qualificação técnica",
    "Aditivo / reajuste / reequilíbrio / reprogramação",
    "Convênio/repasse: boletim de medição e desbloqueio",
    "Convênio/repasse: tarifas, prorrogação, Plano de Ação, aditivo ou prestação de contas",
    "Acompanhamento de contrato",
    "Adesão a ata / contratação direta / emergencial",
    "Órgão de controle (TCU, CGM, CGU, TCM-GO, Câmara)",
    "Emenda parlamentar impositiva",
    "Não é competência da unidade (encaminhar)",
    "Ciência / arquivamento",
    "Outros"
]


class UnidadesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.p = patch.object(U, "BASE", self.base)
        self.p.start()
        os.environ.pop("SEI_UNIDADE", None)

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()
        os.environ.pop("SEI_UNIDADE", None)

    def test_gerest_raiz_e_base(self):
        self.assertEqual(U.raiz("GEREST"), self.base)

    def test_outra_unidade_raiz_em_unidades(self):
        r = U.raiz("GERCON")
        self.assertEqual(r, self.base / "unidades" / "GERCON")
        for sub in ("caixa", "estado", "envios", "minutas", "relatorios"):
            self.assertTrue((r / sub).is_dir(), sub)

    def test_usar_restaura_unidade(self):
        self.assertEqual(U.ativa(), "GEREST")
        with U.usar("GERCON"):
            self.assertEqual(U.ativa(), "GERCON")
            with U.usar("GERAAM"):
                self.assertEqual(U.ativa(), "GERAAM")
            self.assertEqual(U.ativa(), "GERCON")
        self.assertEqual(U.ativa(), "GEREST")

    def test_unidade_nao_vaza_entre_threads(self):
        visto = {}
        dentro, pronto = threading.Event(), threading.Event()

        def a():
            with U.usar("GERCON"):
                dentro.set()
                pronto.wait(5)

        def b():
            dentro.wait(5)
            visto["b"] = U.ativa()
            pronto.set()

        ta, tb = threading.Thread(target=a), threading.Thread(target=b)
        ta.start(); tb.start(); ta.join(); tb.join()
        self.assertEqual(visto["b"], "GEREST")

    def test_env_define_unidade_padrao(self):
        os.environ["SEI_UNIDADE"] = "GERCON"
        self.assertEqual(U.ativa(), "GERCON")

    def test_estado_global_fica_na_base(self):
        self.assertEqual(U.estado("_cota_claude.json", "GERCON").parent, self.base / "estado")

    def test_estado_da_unidade(self):
        self.assertEqual(U.estado("_ordem_caixa.json", "GERCON").parent, U.raiz("GERCON") / "estado")

    def test_usuario_sem_unidades_e_gerest(self):
        self.assertEqual(U.unidades_de({"nome": "x", "gerencia": "SEINFRA/GERSOV"}), ["GEREST"])
        self.assertEqual(U.unidades_de({"unidades": ["GERCON", "XYZ", "GEREST"]}), ["GEREST", "GERCON"])

    def test_perfis_tem_as_quatro_unidades(self):
        p = U.perfis()
        self.assertEqual(set(p), {"DIRPPO", "GERCON", "GEREST", "GERAAM"})
        self.assertEqual(p["GERCON"]["classificacoes"], GERCON_CLASSES)
        self.assertEqual(p["GERCON"]["artigo"], 22)
        self.assertEqual(U.rotulo("GERCON"), "💰 GERCON")


if __name__ == "__main__":
    unittest.main()
