"""Leitura periódica e compatibilidade com registros de análise econômica."""
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_resumo
import sei_unidades
from jasei import analise as AN, contas_claude as CC, nucleo as N, rotinas as RT
from jasei.ia import historico
from jasei.uso_noite import finalidade


AGORA = datetime(2026, 12, 8, 14)
NUMERO = "26.18.000000001-1"


class LeituraPeriodicaTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(N, "BASE", self.base))

    def test_le_apenas_contas_ligadas_sem_leitura_recente_do_login(self):
        velha = {"lido_em": (AGORA - timedelta(minutes=30)).isoformat()}
        recente = {"lido_em": (AGORA - timedelta(minutes=29)).isoformat()}
        registro = {
            "perfis": [{"id": pid} for pid in ("conta1", "conta2", "conta3")],
            "gemini_desligadas": ["conta3", "agy2"],
            "uso": {
                "conta1": velha, "conta2": recente, "conta3": velha,
                "agy": dict(recente, email="antigo@example.com"), "agy2": velha,
                "codex": dict(velha, email="codex@example.com", semana_pct=1,
                              semana_reinicia=(AGORA + timedelta(days=1)).isoformat()),
                "codex2": dict(velha, email="codex2@example.com"),
            },
        }
        with patch("jasei.ia.catalogo.conta_ligada", side_effect=lambda cfg, pid: pid not in registro["gemini_desligadas"]), \
                patch.object(CC, "ler", return_value=registro), patch.object(CC, "identidade", return_value={}), \
                patch.object(CC.AG, "identidade", side_effect=lambda pid: (
                    {"email": "atual@example.com", "org": "Google"} if pid == "agy" else {"email": f"{pid}@example.com"})), \
                patch.object(CC, "ler_uso", side_effect=RuntimeError("falhou")) as claude, \
                patch.object(CC.AG, "ler_uso", return_value=velha) as externas, \
                patch.object(N, "KILL", {"ativo": False}), patch.object(N, "LEITURA_USO_MIN", 30), \
                patch.object(N, "evento") as evento, patch("builtins.print") as imprimir:
            self.assertEqual(["agy", "codex2"], CC.atualizar_uso_periodico(AGORA))
            claude.assert_called_once_with("conta1")
            self.assertEqual(["agy", "codex2"], [c.args[0] for c in externas.call_args_list])
            evento.assert_any_call("leitura_uso", conta="conta1", erro="RuntimeError('falhou')")
            imprimir.assert_called_once()

    def test_forcar_le_recente_e_codex_esgotado(self):
        # 09/12 (dono): no pedido do admin, nenhuma conta fica de fora
        recente = {"lido_em": (AGORA - timedelta(minutes=1)).isoformat()}
        registro = {"perfis": [], "uso": {
            "codex": dict(recente, email="codex@example.com", semana_pct=1,
                          semana_reinicia=(AGORA + timedelta(days=1)).isoformat()),
            "codex2": dict(recente, email="codex2@example.com")}}
        with patch("jasei.ia.catalogo.conta_ligada", return_value=True), \
                patch.object(CC, "ler", return_value=registro), patch.object(CC, "_slots", return_value=["codex", "codex2"]), \
                patch.object(CC.AG, "identidade", side_effect=lambda pid: {"email": f"{pid}@example.com"}), \
                patch.object(CC.AG, "ligada", return_value=True), \
                patch.object(CC.AG, "ler_uso", return_value=recente) as externas, \
                patch.object(N, "KILL", {"ativo": False}), patch.object(N, "LEITURA_USO_MIN", 30):
            self.assertEqual([], CC.atualizar_uso_periodico(AGORA))
            self.assertEqual(["codex", "codex2"], CC.atualizar_uso_periodico(AGORA, intervalo_min=0.01, forcar=True))
            self.assertEqual(["codex", "codex2"], [c.args[0] for c in externas.call_args_list])

    def test_desliga_a_leitura(self):
        with patch.object(CC, "ler") as ler, patch.object(N, "KILL", {"ativo": True}):
            self.assertEqual([], CC.atualizar_uso_periodico(AGORA, intervalo_min=30))
            N.KILL["ativo"] = False
            self.assertEqual([], CC.atualizar_uso_periodico(AGORA, intervalo_min=0))
            ler.assert_not_called()

    def test_relogio_respeita_intervalo_e_espera_a_rodada_anterior(self):
        with patch.object(RT, "_ultima_leitura_uso", None), \
                patch.object(RT, "LEITURA_USO_TRAVA", threading.Lock()), \
                patch.object(N, "KILL", {"ativo": False}), patch.object(N, "LEITURA_USO_MIN", 30), \
                patch.object(N, "em_thread") as thread, patch.object(CC, "atualizar_uso_periodico") as ler:
            RT.leitura_uso_relogio(AGORA)
            RT.leitura_uso_relogio(AGORA + timedelta(minutes=30))
            self.assertEqual(1, thread.call_count)
            thread.call_args.args[0]()
            ler.assert_called_once_with()
            RT.leitura_uso_relogio(AGORA + timedelta(minutes=29))
            self.assertEqual(1, thread.call_count)
            RT.leitura_uso_relogio(AGORA + timedelta(minutes=30))
            self.assertEqual(2, thread.call_count)
            thread.call_args.args[0]()
            with patch.object(N, "LEITURA_USO_MIN", 0):
                RT.leitura_uso_relogio(AGORA + timedelta(hours=1))
            self.assertEqual(2, thread.call_count)




if __name__ == "__main__":
    unittest.main()


class RelogiosLigadosTests(unittest.TestCase):
    def test_relogios_entram_na_lista_do_robo(self):
        # 2026-12-08: a .18 escreveu os relógios mas não os pôs na lista do relogio_da_rotina.
        import inspect
        from jasei import rotinas
        fonte = inspect.getsource(rotinas.relogio_da_rotina)
        self.assertIn("so_destravado(leitura_uso_relogio)", fonte)
        self.assertNotIn("economica_relogio", fonte)
