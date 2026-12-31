"""Regressões da quinta revisão, com entradas e integrações simuladas."""
import io
import json
import math
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zipfile import ZipFile

import sei_calculos as C
from jasei import analise as AN, cota_claude as Q, nucleo as N, pergunte as P, rotinas as RT


def secao(**entrada):
    resultado, _ = C.conferir(entrada)
    return next(s for s in resultado["secoes"] if s["id"] == next(iter(entrada)))


class Revisao(unittest.TestCase):
    def test_a1_pranchas_na_analise_completa(self):
        pasta = Path(__file__).resolve().parent
        raiz = pasta.parent if (pasta.parent / ".claude").is_dir() else Path.cwd()
        comandos = raiz / ".claude" / "commands"
        analise = (comandos / "analisar-processo.md").read_text(encoding="utf-8")
        extracao = (comandos / "conferir-calculos.md").read_text(encoding="utf-8")
        self.assertIn("coleta limitada da análise completa", analise)
        self.assertIn("abra só as pranchas e os quadros que contêm dados de cálculo", extracao)
        self.assertIn('somente as folhas abertas no campo "pranchas"', extracao)
        self.assertIn("abra TODAS as pranchas", extracao)


    def test_b2_fila_revalida_pausa_no_chat_do_remetente(self):
        mensagens = []
        with (TemporaryDirectory() as pasta, patch.object(N, "BASE", Path(pasta)),
              patch.object(N, "tarefa", N.Tarefa()), patch.dict(vars(N.ATUAL), chat=202),
              patch.dict(N.KILL, ativo=False), patch.object(P.US, "nivel_de", return_value="servidor"),
              patch.object(P.US, "unidades_do_chat", return_value=["GEREST"]),
              patch.object(N, "evento"), patch.object(N, "api"),
              patch.object(N, "enviar", side_effect=lambda texto, **kw: mensagens.append(
                  (kw.get("chat", N.chat_atual()), texto))),
              patch.object(P.FP, "_memoria", return_value=0),  # sem memória para a vaga paralela: a pergunta vai para a fila
              patch.object(P, "_responder_ja_sei") as responder):
            N.tarefa.ocupar("rotina")
            P.responder_ja_sei("segunda")
            worker = P.FP.worker
            N.tarefa.liberar()
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())
            # 2026-12-07 (dono): a pausa semanal é do Claude; a pergunta segue para a escolha de IA com cota.
            responder.assert_called_once_with("segunda")

    def test_b3_dossie_omite_saida_historica_em_todos_os_arquivos(self):
        marca = "DADO_DOCUMENTAL_SINTETICO"
        evento = dict(t=datetime.now().isoformat(), tipo="minuciosa_continua", processo="SINTETICO",
                      codigo=1, ok=False, erro=marca)
        journal = (f"nov 22 10:00:00 host python[42]: [profunda continua] SINTETICO: Erro: {marca}\n"
                   f"nov 22 10:00:00 host python[42]: continuação {marca}\n"
                   "nov 22 10:00:01 host servico[41]: Falha operacional")
        with TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            (raiz / "eventos.jsonl").write_text(json.dumps(evento), encoding="utf-8")
            with (
                patch.object(N, 'BASE', raiz),
                patch.object(N, 'PASTA_LOGS', raiz),
                patch.object(N, 'ARQ_ATIVIDADE', raiz / 'atividade.jsonl'),
                patch.object(RT.subprocess, 'run', return_value=Mock(stdout=journal)),
                patch.object(Q, 'ler_cota', return_value={}),
                patch.object(Q, 'linhas_tetos_por_conta', return_value=[]),
                ZipFile(RT.gerar_log_estudo()) as dossie,
            ):
                for nome in ("eventos_7dias.jsonl", "journal_72h.txt", "resumo.md"):
                    with self.subTest(nome=nome):
                        self.assertNotIn(marca.encode(), dossie.read(nome))
                self.assertEqual(json.loads(dossie.read("eventos_7dias.jsonl"))["codigo"], 1)
                self.assertIn(b"Falha operacional", dossie.read("journal_72h.txt"))


    def test_c1_recobrimento_parcial_em_ambas_as_pontas(self):
        trecho = dict(pv_mont="PV1", pv_jus="Lançamento", extensao=40, cota_fundo_mont=100,
                      cota_fundo_jus=99, dn=600, area_ha=.1)
        for cotas, sob_via, status, ausente in (
                (dict(cota_terreno_mont=101), True, "VERIFICAR", "jusante"),
                (dict(cota_terreno_jus=100), True, "VERIFICAR", "montante"),
                (dict(cota_terreno_jus=100), False, "ALERTA", "montante")):
            with self.subTest(cotas=cotas, sob_via=sob_via):
                rede = secao(rede=[dict(trecho, fora_da_via=not sob_via, **cotas)])
                linha = rede["tabela"][0]
                self.assertIsNone(linha["Recobrimento (m)"])
                self.assertEqual(linha.get("Recobrimento parcial (m)"), .34)
                self.assertTrue(any(ausente in i["texto"] and "não verificado" in i["texto"] for i in rede["itens"]))
                self.assertIn(status, [i["status"] for i in rede["itens"] if "Recobrimento estimado" in i["texto"]])

    def test_c2_dner_normaliza_espessura_e_exige_um_metro(self):
        via = dict(cbr_subleito=1.5, cbr_substituicao=10)
        for espessura in (100, "1 m", "1,00 m", "100 cm", "1000 mm", "99 cm", None):
            with self.subTest(espessura=espessura):
                pav = secao(pavimento=[dict(via, espessura_substituicao_cm=espessura)])
                avisos = [i for i in pav["itens"] if "substituir pelo menos" in i["texto"]]
                self.assertEqual(bool(avisos), espessura in ("99 cm", None))
                if avisos:
                    self.assertEqual(avisos[0]["status"], "VERIFICAR")

    def test_c3_sarjeta_normaliza_capacidade_e_escape(self):
        dados = dict(pv_mont="PV1", pv_jus="PV2", via="RUA", area_ha=8,
                     declividade_pct=2, tc=10, decl_transv_pct=3, n_bl=2)
        litros = secao(sarjetas=[dict(dados, cap_bl_ls=60)])
        metros = secao(sarjetas=[dict(dados, cap_bl_ls="0,06 m³/s")])
        self.assertEqual(metros, litros)
        self.assertEqual(metros["tabela"][0]["Capac. BL (L/s)"], 60)
        escape = next(i["texto"] for i in metros["itens"] if "Vazão que passa pelas" in i["texto"])
        self.assertIn("1.268,1 L/s", escape)

    def test_c4_canal_invalido_sem_resultado_hidraulico(self):
        dados = dict(base_m=2, altura_m=1, talude_z=0, n=.02, declividade=1)
        q = (1 / 3) ** (2 / 3) * math.sqrt(.01) / .02
        self.assertEqual(secao(canais=[dict(dados, q_m3s=q)])["tabela"][0]["Lâmina Manning (m)"], .50)
        for entrada in (dict(q_m3s=-.5), dict(q_m3s=q, talude_z=-1), dict(q_m3s=q, altura_m=0)):
            with self.subTest(entrada=entrada):
                canal = secao(canais=[{**dados, **entrada}])
                self.assertFalse(canal["tabela"])
                self.assertEqual([i["status"] for i in canal["itens"]], ["ALERTA"])
                self.assertIn("inválid", canal["itens"][0]["texto"])


if __name__ == "__main__":
    unittest.main()
