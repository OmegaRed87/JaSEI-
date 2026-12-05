import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from ferramentas.admissao_sombra import relatorio
from jasei import admissao as ADM, cota_claude as Q, nucleo as N


class AdmissaoSombraTest(unittest.TestCase):
    agora = datetime(2026, 12, 5, 4)

    def conta(self, sessao=0.20, semana=0.30, vira=2, **campos):
        return {"sessao_pct": sessao, "semana_pct": semana,
                "sessao_reinicia": self.agora + timedelta(hours=vira),
                "semana_reinicia": self.agora + timedelta(days=2),
                "lido_em": self.agora, **campos}

    def decidir(self, contas, previsto=0.10, tipo="analise"):
        return ADM.decidir(tipo, previsto, self.agora, contas)

    def test_cabe_e_desempata_pela_virada_curta(self):
        resultado = self.decidir({"agy": self.conta(), "codex": self.conta(vira=1)})
        self.assertTrue(resultado["admite"])
        self.assertEqual(resultado["conta"], "codex")
        self.assertIsNone(resultado["tentar_as"])

    def test_espera_primeira_virada_em_que_as_duas_janelas_cabem(self):
        resultado = self.decidir({"conta1": self.conta(0.95, 0.96, vira=1),
                                  "agy2": self.conta(0.95, vira=2)})
        self.assertFalse(resultado["admite"])
        self.assertEqual(resultado["tentar_as"], "2026-12-05T06:00:00")

    def test_leitura_velha_com_margem_e_falha_mesmo_com_leitura_recente(self):
        velha = self.conta(0.80, lido_em=self.agora - timedelta(minutes=16))
        resultado = self.decidir({"conta1": velha, "agy2": self.conta(0.80, falhou=True)})
        self.assertFalse(resultado["admite"])
        self.assertEqual(resultado["idade_leitura_min"], {"conta1": 16, "agy2": 0})
        self.assertEqual(resultado["margem"], {"conta1": 0.15, "agy2": 0.15})
        self.assertEqual(resultado["falhas_leitura"], ["agy2"])

    def test_leitura_ausente_ou_tarefa_grande_sem_virada_util(self):
        for conta, previsto in ((self.conta(lido_em=None), 0.1), (self.conta(), 1.01)):
            with self.subTest(previsto=previsto):
                resultado = self.decidir({"agy": conta}, previsto)
                self.assertFalse(resultado["admite"])
                self.assertIsNone(resultado["tentar_as"])

    def test_reserva_manha_em_uma_conta(self):
        reserva = self.conta(0.30, vira=5, reserva_manha=True)
        resultado = self.decidir({"conta1": reserva}, 0.20)
        self.assertFalse(resultado["admite"])
        self.assertEqual(resultado["motivo"], "reserva_manha")
        resultado = self.decidir({"conta1": reserva, "conta2": reserva}, 0.20)
        self.assertTrue(resultado["admite"])
        self.assertEqual((resultado["conta"], resultado["conta_reserva_manha"]), ("conta1", "conta2"))

    def test_fundo_pausa_na_conta_ativa(self):
        contas = {"conta1": self.conta(0.90, ativa=True, limites={"sessao": 0.95}),
                  "conta2": self.conta(vira=1)}
        resultado = self.decidir(contas, tipo="fundo")
        self.assertFalse(resultado["admite"])
        self.assertEqual(resultado["tentar_as"], "2026-12-05T06:00:00")

    def test_erro_na_sombra_nao_interrompe_a_chamada_real(self):
        with tempfile.TemporaryDirectory() as pasta:
            with patch.object(N, "BASE", Path(pasta)), patch.object(ADM, "_contas", return_value={}), \
                    patch.object(ADM, "decidir", side_effect=ValueError):
                rodou = []
                with ADM.chamada("chamada_claude", "analise", "conta1", previsto=0.3):
                    rodou.append(True)
                ADM.observar("chamada_claude", "analise", False, "conta1", "teto", previsto=0.3)
            self.assertEqual(rodou, [True])
            linhas = [json.loads(l) for l in (Path(pasta) / "estado/_admissao_sombra.jsonl").read_text().splitlines()]
            self.assertEqual([l["erro"] for l in linhas], ["ValueError", "ValueError"])
            self.assertEqual(linhas[1]["robo"]["admite"], False)

    def test_reserva_em_paralelo_e_recusas_seguidas_por_processo(self):
        linhas = []
        liberada = threading.Event()
        reservada = threading.Event()

        def contas(*args):
            reservado = sum(p["sessao"] for _, p in ADM._RESERVAS.values())
            return {"agy": self.conta(0.65, previsao={"sessao": 0.25, "semana": 0.25},
                                     reservado={"sessao": reservado}, elegivel=True, fonte_previsao="teste")}

        def primeira():
            with ADM.chamada("teste", "analise", "agy", agora=self.agora, previsto=0.25, processo="1"):
                reservada.set()
                liberada.wait(3)

        with tempfile.TemporaryDirectory() as pasta, patch.object(N, "BASE", Path(pasta)), \
                patch.object(ADM, "_contas", side_effect=contas), patch.object(ADM, "_anexar", side_effect=linhas.append), \
                patch.dict(ADM._RESERVAS, clear=True), patch.dict(ADM._RECUSAS, clear=True):
            thread = threading.Thread(target=primeira)
            thread.start()
            try:
                self.assertTrue(reservada.wait(3))
                for _ in range(ADM.RECUSAS_REPETIDAS):
                    ADM.observar("teste", "analise", False, "agy", "teto", previsto=0.25,
                                 agora=self.agora, processo="2")
                ADM.observar("teste", "analise", False, "agy", "teto", previsto=0.25, agora=self.agora, processo="3")
            finally:
                liberada.set()
                thread.join(4)
            ADM.observar("teste", "analise", True, "agy", "", previsto=0.25, agora=self.agora, processo="2")
        self.assertEqual([d["regra"]["admite"] for d in linhas], [True, False, False, False, False, True])
        self.assertEqual([d["recusas_seguidas"] for d in linhas], [0, 1, 2, 3, 1, 0])
        self.assertTrue(linhas[3]["sem_vaga_repetida"])

    def test_relatorio(self):
        def linha(atual, sombra, **outros):
            return {"t": self.agora.isoformat(), "robo": {"admite": atual, "conta": "conta1"},
                    "regra": {"admite": sombra, "conta": "agy"}, "tipo": "analise", **outros}

        dados = [linha(True, True), linha(True, False), linha(False, True, sem_vaga_repetida=True),
                 {"t": self.agora.isoformat(), "erro": "OSError"},
                 {**linha(False, False), "t": (self.agora - timedelta(days=8)).isoformat()}]
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "diario.jsonl"
            arquivo.write_text("inválida\n" + "\n".join(map(json.dumps, dados)), encoding="utf-8")
            resumo = relatorio(arquivo, agora=self.agora)
        self.assertEqual(resumo["decisoes"], 3)
        self.assertEqual(resumo["concordancia_pct"], 33.33)
        self.assertEqual(resumo["divergencias_por_tipo"]["analise"], {"decisoes": 3, "so_regra": 1, "so_robo": 1})
        self.assertEqual(resumo["contas_robo"], {"conta1": 2})
        self.assertEqual(resumo["contas_regra"], {"agy": 2})
        self.assertEqual(resumo["sem_vaga_repetida"]["total"], 1)
        self.assertEqual((resumo["erros_sombra"], resumo["linhas_invalidas"]), (1, 1))
