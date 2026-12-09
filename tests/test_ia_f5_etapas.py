"""Testes do manifesto de retomada por etapas (jasei/ia/etapas.py)."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

import sei_bot  # noqa: F401
import sei_unidades
from jasei import nucleo as N
from jasei.ia import etapas


NUMERO = "26.18.000000001-1"
DIGITOS = "26180000000011"


class EtapasTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(sei_unidades, "BASE", self.base))
        self.enterContext(patch.object(N, "BASE", self.base))
        self.enterContext(sei_unidades.usar("GEREST"))

    def test_abrir_confirmar_e_reabrir_mantem_confirmado(self):
        self.assertIsNone(etapas.ler(NUMERO, "minuciosa"))

        m = etapas.abrir(NUMERO, "minuciosa", assinatura="sig-1", pendentes=["doc1", "doc2"])
        self.assertEqual(m["versao"], 1)
        self.assertEqual(m["unidade"], "GEREST")
        self.assertEqual(m["processo"], NUMERO)
        self.assertEqual(m["tarefa"], "minuciosa")
        self.assertEqual(m["assinatura_insumos"], "sig-1")
        self.assertEqual(m["etapa"], "em_andamento")
        self.assertEqual(m["pendentes"], ["doc1", "doc2"])
        self.assertEqual(m["concluidos"], {})
        self.assertEqual(etapas.faltam(NUMERO, "minuciosa"), ["doc1", "doc2"])
        self.assertFalse(etapas.concluido(NUMERO, "minuciosa"))

        etapas.confirmar(NUMERO, "minuciosa", "doc1", ref="itens/doc1.json", conta="conta2", modelo="opus")
        self.assertEqual(etapas.faltam(NUMERO, "minuciosa"), ["doc2"])
        self.assertFalse(etapas.concluido(NUMERO, "minuciosa"))

        reaberto = etapas.abrir(NUMERO, "minuciosa", assinatura="sig-1", pendentes=["doc1", "doc2"])
        self.assertEqual(reaberto["pendentes"], ["doc2"])
        self.assertEqual(reaberto["concluidos"]["doc1"]["ref"], "itens/doc1.json")
        self.assertEqual(reaberto["concluidos"]["doc1"]["conta"], "conta2")
        self.assertEqual(reaberto["concluidos"]["doc1"]["modelo"], "opus")
        self.assertTrue(reaberto["concluidos"]["doc1"]["em"])

        etapas.confirmar(NUMERO, "minuciosa", "doc2", ref="itens/doc2.json", conta="agy", modelo="neon")
        self.assertEqual(etapas.faltam(NUMERO, "minuciosa"), [])
        self.assertTrue(etapas.concluido(NUMERO, "minuciosa"))
        lido = etapas.ler(NUMERO, "minuciosa")
        self.assertEqual(lido["etapa"], "concluido")

        etapas.encerrar(NUMERO, "minuciosa")
        self.assertIsNone(etapas.ler(NUMERO, "minuciosa"))
        self.assertFalse(sei_unidades.estado(f"ia_etapas/{DIGITOS}/minuciosa.json").exists())

    def test_assinatura_nova_invalida_so_o_que_mudou(self):
        etapas.abrir(NUMERO, "minuciosa", assinatura="v1", pendentes=["doc1", "doc2", "doc3"])
        etapas.confirmar(NUMERO, "minuciosa", "doc1", ref="itens/doc1.json", conta="conta1", modelo="opus")
        etapas.confirmar(NUMERO, "minuciosa", "doc2", ref="itens/doc2.json", conta="conta1", modelo="opus")
        etapas.registrar_tentativa(NUMERO, "minuciosa", avancou=False, motivo="parcial")

        reaberto = etapas.abrir(NUMERO, "minuciosa", assinatura="v2", pendentes=["doc1", "doc3", "doc4"])
        self.assertEqual(reaberto["assinatura_insumos"], "v2")
        self.assertEqual(list(reaberto["concluidos"]), ["doc1"])
        self.assertEqual(reaberto["pendentes"], ["doc3", "doc4"])
        self.assertEqual(reaberto["sem_avanco"], 0)

    def test_importa_parcial_antiga_na_primeira_leitura(self):
        arq_antigo = sei_unidades.estado(f"minuciosas_parciais/{DIGITOS}.json")
        arq_antigo.parent.mkdir(parents=True, exist_ok=True)
        arq_antigo.write_text(json.dumps({
            "ids": ["100", "200", "300"],
            "continuada": 1,
            "pendentes": ["200/pág. 2"],
            "sem_avanco": 1,
        }), encoding="utf-8")

        self.assertIsNone(etapas.ler(NUMERO, "minuciosa"))
        self.assertFalse(sei_unidades.estado(f"ia_etapas/{DIGITOS}/minuciosa.json").exists())

        m = etapas.abrir(NUMERO, "minuciosa", assinatura="s1", pendentes=["100", "200/pág. 2", "300"])
        self.assertEqual(m["pendentes"], ["100", "200/pág. 2", "300"])
        self.assertEqual(m["concluidos"], {})
        self.assertEqual(m["sem_avanco"], 1)

        etapas.confirmar(NUMERO, "minuciosa", "200/pág. 2", ref="itens/200_p2.json", conta="codex2", modelo="sol")
        reaberto = etapas.abrir(NUMERO, "minuciosa", assinatura="s1", pendentes=["100", "200/pág. 2", "300"])
        self.assertEqual(reaberto["pendentes"], ["100", "300"])
        self.assertEqual(list(reaberto["concluidos"]), ["200/pág. 2"])

    def test_confirmacao_idempotente(self):
        etapas.abrir(NUMERO, "medicao", assinatura="m1", pendentes=["item1", "item2"])
        m1 = etapas.confirmar(NUMERO, "medicao", "item1", ref="itens/1.json", conta="conta1", modelo="opus")
        m2 = etapas.confirmar(NUMERO, "medicao", "item1", ref="itens/1.json", conta="conta1", modelo="opus")
        self.assertEqual(m1, m2)
        self.assertEqual(etapas.faltam(NUMERO, "medicao"), ["item2"])
        self.assertEqual(list(m2["concluidos"]), ["item1"])

    def test_concorrencia_duas_threads_nao_perdem_confirmacoes(self):
        chaves = [f"k{i:02d}" for i in range(20)]
        etapas.abrir(NUMERO, "minuciosa", assinatura="conc", pendentes=chaves)
        barreira = Barrier(2)

        def confirmar_metade(indice_inicial):
            barreira.wait(timeout=5)
            for i in range(indice_inicial, 20, 2):
                etapas.confirmar(
                    NUMERO, "minuciosa", chaves[i],
                    ref=f"itens/{chaves[i]}.json", conta=f"conta{indice_inicial + 1}", modelo="sonnet",
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(confirmar_metade, 0)
            f2 = pool.submit(confirmar_metade, 1)
            f1.result(timeout=5)
            f2.result(timeout=5)

        self.assertEqual(etapas.faltam(NUMERO, "minuciosa"), [])
        self.assertTrue(etapas.concluido(NUMERO, "minuciosa"))
        lido = etapas.ler(NUMERO, "minuciosa")
        self.assertEqual(sorted(lido["concluidos"]), chaves)
        for k in chaves:
            self.assertEqual(lido["concluidos"][k]["ref"], f"itens/{k}.json")

    def test_sem_avanco_nao_muda_em_espera_de_cota(self):
        etapas.abrir(NUMERO, "minuciosa", assinatura="s1", pendentes=["doc1"])
        m = etapas.registrar_tentativa(NUMERO, "minuciosa", avancou=False, motivo="sem redução")
        self.assertEqual(m["sem_avanco"], 1)

        espera = datetime(2026, 12, 9, 18, 0)
        m_espera = etapas.registrar_tentativa(
            NUMERO, "minuciosa", avancou=None, espera_ate=espera, motivo="aguardando cota",
        )
        self.assertEqual(m_espera["sem_avanco"], 1)
        self.assertEqual(m_espera["espera_ate"], "2026-12-09T18:00:00")
        self.assertEqual(m_espera["motivo"], "aguardando cota")
        self.assertTrue(m_espera["ultima_tentativa"])

        m2 = etapas.registrar_tentativa(NUMERO, "minuciosa", avancou=False, motivo="ainda sem redução")
        self.assertEqual(m2["sem_avanco"], 2)

        m_ok = etapas.registrar_tentativa(NUMERO, "minuciosa", avancou=True, motivo="concluiu doc1")
        self.assertEqual(m_ok["sem_avanco"], 0)


if __name__ == "__main__":
    unittest.main()
