import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sei_bot  # noqa: F401

from datetime import datetime, timedelta
import json
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from jasei import antigravity as AG
from jasei import nucleo as N
from jasei.ia import descoberta, historico


SAIDA_AGY_MODELS = """Fetching available models...
gemini-4-hydrogen-high\tGemini 4 Hydrogen (High)
gemini-4-hydrogen-xhigh\tGemini 4 Hydrogen (XHigh)
gemini-4-hydrogen-medium\tGemini 4 Hydrogen (Medium)
gemini-4-hydrogen-low\tGemini 4 Hydrogen (Low)
"""


class TestDescoberta(unittest.TestCase):
    def test_claude_lista_fixa(self):
        for conta in ("conta1", "conta2", "conta3"):
            self.assertEqual(descoberta.descobrir(conta), ["opus", "sonnet", "haiku"])

    def test_codex_com_models_cache_temporario(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "models_cache.json"
            cache.write_text(
                json.dumps({
                    "models": [
                        {"slug": "gpt-6.2-astra", "display_name": "GPT 6.2 Astra", "visibility": "list"},
                        {"slug": "gpt-6.2-sol", "visibility": "list"},
                        {"slug": "gpt-interno", "visibility": "hide"},
                    ]
                }),
                encoding="utf-8",
            )
            with patch.dict(AG.CONTAS["codex"], {"estado_cli": Path(tmp)}):
                modelos = descoberta.descobrir("codex")
        self.assertEqual(modelos, ["gpt-6.2-astra", "gpt-6.2-sol"])

    def test_gemini_com_saida_exemplo_e_falha_preserva_anterior(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(N, "BASE", Path(tmp)):
            cfg = {
                "contas": {
                    "conta1": {"fabricante": "claude", "capacidade": 1.0, "ligada": True},
                    "agy2": {"fabricante": "gemini", "capacidade": 1.0, "ligada": True},
                    "codex": {"fabricante": "codex", "capacidade": 0.5, "ligada": True},
                },
                "modelos": {
                    "opus": {"fabricante": "claude", "id_cli": "opus", "ligado": True},
                    "sonnet": {"fabricante": "claude", "id_cli": "sonnet", "ligado": True},
                    "haiku": {"fabricante": "claude", "id_cli": "haiku", "ligado": True},
                    "carbon": {"fabricante": "gemini", "id_cli": "Gemini 4 Carbon (Medium)", "ligado": True},
                    "neon": {"fabricante": "gemini", "id_cli": "Gemini 4 Neon (High)", "ligado": True},
                    "hydrogen": {"fabricante": "gemini", "id_cli": "Gemini 4 Hydrogen (High)", "ligado": True},
                    "astra": {"fabricante": "codex", "id_cli": "gpt-6.2-astra", "ligado": True},
                },
            }

            ok_proc = subprocess.CompletedProcess(["agy", "models"], 0, stdout=SAIDA_AGY_MODELS, stderr="")
            with patch.object(AG.subprocess, "run", return_value=ok_proc):
                modelos_agy = descoberta.descobrir("agy2")
            self.assertEqual(
                modelos_agy,
                [
                    "Gemini 4 Hydrogen (High)",
                    "Gemini 4 Hydrogen (XHigh)",
                    "Gemini 4 Hydrogen (Medium)",
                    "Gemini 4 Hydrogen (Low)",
                ],
            )

            def listar_primeira_vez(conta):
                if conta == "agy2":
                    return modelos_agy
                if conta == "codex":
                    return ["gpt-6.2-astra", "gpt-7-experimental"]
                return []

            agora1 = datetime(2026, 12, 8, 19, 30, 0)
            res1 = descoberta.atualizar_inventario(
                contas=["conta1", "agy2", "codex"],
                agora=agora1,
                listar=listar_primeira_vez,
                cfg=cfg,
            )

            inv_path = Path(tmp) / "estado" / "gestao_ia_inventario.json"
            self.assertTrue(inv_path.exists())
            salvo1 = json.loads(inv_path.read_text(encoding="utf-8"))

            # 2026-12-08 (dono): só o que o /model lista; Neon e Carbon não entram à mão
            self.assertEqual(salvo1["contas"]["agy2"]["modelos"], modelos_agy)
            self.assertNotIn("cadastrados", salvo1["contas"]["agy2"])
            self.assertEqual(
                res1["novos"],
                [
                    "Gemini 4 Hydrogen (XHigh)",
                    "Gemini 4 Hydrogen (Medium)",
                    "Gemini 4 Hydrogen (Low)",
                    "gpt-7-experimental",
                ],
            )

            # Segunda rodada: agy2 falha (retorna []); inventário bom anterior deve ser preservado.
            def listar_com_falha(conta):
                if conta == "agy2":
                    return []
                if conta == "codex":
                    return ["gpt-6.2-astra"]
                return []

            agora2 = datetime(2026, 12, 8, 20, 0, 0)
            descoberta.atualizar_inventario(
                contas=["conta1", "agy2", "codex"],
                agora=agora2,
                listar=listar_com_falha,
                cfg=cfg,
            )
            salvo2 = json.loads(inv_path.read_text(encoding="utf-8"))
            self.assertEqual(salvo2["contas"]["agy2"], salvo1["contas"]["agy2"])
            self.assertEqual(salvo2["contas"]["codex"]["modelos"], ["gpt-6.2-astra"])
            self.assertEqual(salvo2["contas"]["codex"]["lido_em"], "2026-12-08T20:00:00")


class TestHistorico(unittest.TestCase):
    def test_faixas_grandes_respeitam_piso_e_normalizam_os_dois_fallbacks(self):
        agora = datetime(2026, 12, 13)
        with tempfile.TemporaryDirectory() as tmp, patch.object(N, "BASE", Path(tmp)):
            for faixa, delta in [("P", .03)] * 20 + [("GG", .45)] * 2:
                historico.registrar(dict(t=agora.isoformat(), tarefa="analise", modelo="sonnet",
                                         conta="conta1", capacidade=1, faixa=faixa, resultado="ok",
                                         antes={"janela": 0, "semana": 0},
                                         depois={"janela": delta, "semana": delta / 5}))
            for modelo, arquivos, janela, semana in [
                ("sonnet", 100, .32, .064), ("sonnet", 250, 1.125, .225),   # 13/12: GG não fica abaixo das 2 medições (0,45 × 1,25 ÷ 0,5)
                ("haiku", 100, .30, .06), ("haiku", 250, .45, .09),
            ]:
                with self.subTest(modelo=modelo, arquivos=arquivos):
                    previsto = historico.custo_previsto(modelo, "analise", "conta3", .5, agora=agora,
                                                        tamanho={"arquivos": arquivos})
                    self.assertEqual(previsto, {"janela": janela, "semana": semana})

    def test_fallback_converte_o_porte_de_origem_antes_de_reescalar(self):
        agora = datetime(2026, 12, 13)
        with tempfile.TemporaryDirectory() as tmp, patch.object(N, "BASE", Path(tmp)):
            for _ in range(3):
                historico.registrar(dict(t=agora.isoformat(), tarefa="analise", modelo="sonnet",
                                         conta="conta1", capacidade=1, faixa="M", resultado="ok",
                                         antes={"janela": 0, "semana": 0},
                                         depois={"janela": .12, "semana": .024}))
            self.assertEqual(historico.custo_previsto("sonnet", "analise", "conta1", 1, agora=agora,
                                                      tamanho={"arquivos": 100}),
                             {"janela": .3, "semana": .06})

    def test_indice_normaliza_tarefas_do_jsonl_antigo(self):
        agora = datetime(2026, 12, 13)
        aliases = {"diario": "dom", "analise_economica": "analise",
                   "analise_empreendimento": "analise", "plano": "melhoria"}
        with tempfile.TemporaryDirectory() as tmp, patch.object(N, "BASE", Path(tmp)):
            arquivo = historico._caminho_historico()
            arquivo.parent.mkdir()
            for antiga, atual in aliases.items():
                with self.subTest(tarefa=antiga):
                    ev = dict(t=agora.isoformat(), tarefa=antiga, modelo="opus", conta="conta1",
                              resultado="ok", antes={"janela": 0}, depois={"janela": .28})
                    arquivo.write_text((json.dumps(ev) + "\n") * 3)
                    previsto = historico.custo_previsto("opus", atual, "conta1", 1, agora=agora)
                    self.assertEqual(previsto["janela"], .35)

    def test_varredura_para_ao_encher_as_amostras(self):
        ev = dict(modelo="sonnet", fabricante="claude", faixa="M", capacidade=1,
                  antes={"janela": 0, "semana": 0}, depois={"janela": .2, "semana": .04})

        def amostras(*_):
            yield from [ev] * 50
            self.fail("A previsão leu além das 50 amostras em cada grupo")

        with patch.object(historico, "_amostras_recentes", side_effect=amostras):
            self.assertEqual(historico.custo_previsto("sonnet", "analise", "conta1", 1,
                                                      tamanho={"arquivos": 30}),
                             {"janela": .25, "semana": .05})

    def test_registrar_e_ler_e_falha_disco_nao_levanta(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(N, "BASE", Path(tmp)):
            historico.registrar({
                "t": "2026-12-08T10:00:00",
                "tarefa": "analise",
                "conta": "conta1",
                "modelo": "sonnet",
                "resultado": "ok",
            })
            historico.registrar({
                "t": "2026-12-08T12:00:00",
                "tarefa": "minuciosa",
                "conta": "conta1",
                "modelo": "opus",
                "resultado": "ok",
            })

            todos = historico.ler()
            self.assertEqual(len(todos), 2)
            filtrados = historico.ler(desde=datetime(2026, 12, 8, 11, 0, 0))
            self.assertEqual(len(filtrados), 1)
            self.assertEqual(filtrados[0]["modelo"], "opus")

            with patch.object(Path, "open", side_effect=OSError("disco cheio")):
                historico.registrar({"t": "2026-12-08T13:00:00", "modelo": "haiku"})

    def test_semente_por_capacidade(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(N, "BASE", Path(tmp)):
            c1 = historico.custo_previsto("opus", "minuciosa", "conta1", 1.0)
            c3 = historico.custo_previsto("opus", "minuciosa", "conta3", 0.5)
            self.assertEqual(c1, {"janela": 0.19, "semana": 0.038})
            self.assertEqual(c3, {"janela": 0.38, "semana": 0.076})

            h1 = historico.custo_previsto("haiku", "triagem", "conta1", 1.0)
            self.assertEqual(h1, {"janela": 0.01, "semana": 0.01})

    def test_calibracao_normaliza_capacidade_aplica_p75_folga_e_piso(self):
        agora = datetime(2026, 12, 8, 13)
        with tempfile.TemporaryDirectory() as tmp, patch.object(N, "BASE", Path(tmp)):
            def registrar(conta, janela, semana, **extras):
                historico.registrar({
                    "t": agora.isoformat(), "tarefa": "minuciosa", "modelo": "opus", "conta": conta,
                    "antes": {"janela": 0, "semana": 0}, "depois": {"janela": janela, "semana": semana},
                    "resultado": "ok", **extras,
                })

            registrar("conta1", 0.02, 0)
            registrar("conta3", 0.08, 0.008)
            registrar("conta1", 0.90, 0.90, virada=True)
            registrar("conta1", 0.90, 0.90, concorrente=True)
            registrar("conta1", -0.01, -0.01)
            prev = historico.custo_previsto("opus", "minuciosa", "conta1", 1.0, agora=agora)
            self.assertEqual(prev, {"janela": 0.19, "semana": 0.038})

            # A terceira amostra invalida o cache e ganha precedência para a capacidade registrada.
            registrar("conta1", 0.06, 0.008, capacidade=0.5)
            # P75 dos deltas unitários de janela [0,02, 0,03, 0,04] = 0,035.
            prev = historico.custo_previsto("opus", "minuciosa", "conta3", 0.5, agora=agora)
            self.assertEqual(prev, {"janela": 0.0875, "semana": 0.01})

    def test_fallback_de_fabricante_independente_por_periodo(self):
        agora = datetime(2026, 12, 8, 13)
        with tempfile.TemporaryDirectory() as tmp, patch.object(N, "BASE", Path(tmp)):
            for modelo, conta, janela, semana in [
                ("sonnet", "conta1", 0.04, 0.02),
                ("sonnet", "conta1", 0.04, None),
                ("sonnet", "conta1", 0.04, None),
                ("haiku", "conta1", 0.90, 0.02),
                ("opus", "conta2", 0.90, 0.02),
                ("sol", "codex2", 0.90, 0.90),
            ]:
                historico.registrar({
                    "t": agora.isoformat(), "tarefa": "analise", "faixa": "M", "modelo": modelo,
                    "conta": conta, "resultado": "ok", "antes": {"janela": 0, "semana": 0},
                    "depois": {"janela": janela, "semana": semana},
                })
            prev = historico.custo_previsto("sonnet", "analise", "conta1", 1.0, agora=agora,
                                            tamanho={"arquivos": 40})
            self.assertEqual(prev, {"janela": 0.05, "semana": 0.025})

    def test_janela_de_amostragem_usa_as_chamadas_mais_recentes(self):
        agora = datetime(2026, 12, 8, 13)
        with (tempfile.TemporaryDirectory() as tmp, patch.object(N, "BASE", Path(tmp)),
              patch.object(historico, "_MAX_AMOSTRAS", 3)):
            for dias, delta in [(0, 0.04), (2, 0.04), (1, 0.04), (31, 0.90), (3, 0.90), (-1, 0.90)]:
                historico.registrar({
                    "t": (agora - timedelta(days=dias)).isoformat(), "tarefa": "analise", "modelo": "sonnet",
                    "conta": "conta1", "resultado": "ok", "antes": {"janela": 0, "semana": 0},
                    "depois": {"janela": delta, "semana": delta},
                })
            prev = historico.custo_previsto("sonnet", "analise", "conta1", 1.0, agora=agora)
            self.assertEqual(prev, {"janela": 0.05, "semana": 0.05})

    def test_cache_le_apenas_a_cauda_e_reaproveita_a_leitura(self):
        agora = datetime(2026, 12, 8, 13)
        amostra = {"t": agora.isoformat(), "tarefa": "analise", "modelo": "sonnet", "resultado": "ok",
                   "antes": {"janela": 0, "semana": 0}, "depois": {"janela": 0.04, "semana": 0.04}}
        linha = json.dumps(amostra) + "\n"
        with (tempfile.TemporaryDirectory() as tmp, patch.object(N, "BASE", Path(tmp)),
              patch.object(historico, "_MAX_BYTES_CAUDA", 3 * len(linha) + 16)):
            historico.registrar({**amostra, "depois": {"janela": 0.90, "semana": 0.90}})
            caminho = historico._caminho_historico()
            with caminho.open("a", encoding="utf-8") as arq:
                arq.write(linha * 3)
            antes = historico._ler_cauda.cache_info()
            for _ in range(2):
                prev = historico.custo_previsto("sonnet", "analise", "conta1", 1.0, agora=agora)
                self.assertEqual(prev, {"janela": 0.05, "semana": 0.05})
            depois = historico._ler_cauda.cache_info()
            self.assertEqual(depois.misses - antes.misses, 1)
            self.assertEqual(depois.hits - antes.hits, 1)


if __name__ == "__main__":
    unittest.main()


class ModeloForaDoModelTests(unittest.TestCase):
    def test_slot_e_ponta_caem_no_que_a_conta_lista(self):
        # 2026-12-08 (dono): agy2 configurado em Neon, mas o /model só lista Hydrogen
        from jasei import antigravity as AG
        inv = ["Gemini 4 Hydrogen (High)", "Gemini 4 Hydrogen (XHigh)"]
        with patch.object(AG, "_inventario_da_conta", return_value=inv):
            self.assertEqual(AG._disponivel_ou_padrao("agy2", "Gemini 4 Neon (High)"), "Gemini 4 Hydrogen (High)")
            self.assertEqual(AG._disponivel_ou_padrao("agy2", "Gemini 4 Hydrogen (XHigh)"), "Gemini 4 Hydrogen (XHigh)")
        with patch.object(AG, "_inventario_da_conta", return_value=[]):
            self.assertEqual(AG._disponivel_ou_padrao("agy2", "Gemini 4 Neon (High)"), "Gemini 4 Neon (High)")
