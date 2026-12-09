import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sei_bot  # noqa: F401

from datetime import datetime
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
            self.assertEqual(h1, {"janela": 0.01, "semana": 0.002})

    def test_p80_ignora_virada_e_aplica_trava_ate_20_amostras(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(N, "BASE", Path(tmp)):
            # 4 amostras válidas + 1 com virada (depois < antes) + 1 com erro -> < 5 válidas -> usa semente
            for i in range(4):
                historico.registrar({
                    "t": f"2026-12-08T10:0{i}:00",
                    "tarefa": "minuciosa",
                    "conta": "conta1",
                    "modelo": "opus",
                    "antes": {"janela": 0.10, "semana": 0.20},
                    "depois": {"janela": 0.32, "semana": 0.24},
                    "resultado": "ok",
                })
            # Amostra com virada de janela no meio (depois < antes): deve ser ignorada
            historico.registrar({
                "t": "2026-12-08T10:10:00",
                "tarefa": "minuciosa",
                "conta": "conta1",
                "modelo": "opus",
                "antes": {"janela": 0.75, "semana": 0.30},
                "depois": {"janela": 0.12, "semana": 0.33},
                "resultado": "ok",
            })
            # Amostra com erro: deve ser ignorada
            historico.registrar({
                "t": "2026-12-08T10:11:00",
                "tarefa": "minuciosa",
                "conta": "conta1",
                "modelo": "opus",
                "antes": {"janela": 0.10, "semana": 0.20},
                "depois": {"janela": 0.15, "semana": 0.21},
                "resultado": "erro",
            })

            ainda_semente = historico.custo_previsto("opus", "minuciosa", "conta1", 1.0)
            self.assertEqual(ainda_semente, {"janela": 0.19, "semana": 0.038})

            # 5a amostra válida na conta3 (cap 0.5): delta 0.60 * 0.5 = 0.30 em cap 1.0.
            # P80 com 5 amostras [0.22, 0.22, 0.22, 0.22, 0.30] -> 0.236,
            # mas trava de +25% sobre semente 0.19 limita em 0.2375 (e semana 0.038 * 1.25 = 0.0475).
            historico.registrar({
                "t": "2026-12-08T10:12:00",
                "tarefa": "minuciosa",
                "conta": "conta3",
                "modelo": "opus",
                "antes": {"janela": 0.10, "semana": 0.10},
                "depois": {"janela": 0.70, "semana": 0.22},
                "resultado": "ok",
            })
            com_5 = historico.custo_previsto("opus", "minuciosa", "conta1", 1.0)
            self.assertEqual(com_5, {"janela": 0.236, "semana": 0.044})

            # Completa 20 amostras válidas com delta alto (0.30) para liberar da trava de ±25%
            for i in range(15):
                historico.registrar({
                    "t": f"2026-12-08T11:{i:02d}:00",
                    "tarefa": "minuciosa",
                    "conta": "conta1",
                    "modelo": "opus",
                    "antes": {"janela": 0.10, "semana": 0.10},
                    "depois": {"janela": 0.40, "semana": 0.16},
                    "resultado": "ok",
                })
            sem_trava_c3 = historico.custo_previsto("opus", "minuciosa", "conta3", 0.5)
            self.assertEqual(sem_trava_c3, {"janela": 0.6, "semana": 0.12})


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
