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
        with patch.object(CC, "ler", return_value=registro), patch.object(CC, "identidade", return_value={}), \
                patch.object(CC.AG, "identidade", side_effect=lambda pid: (
                    {"email": "atual@example.com", "org": "Google"} if pid == "agy" else {"email": f"{pid}@example.com"})), \
                patch.object(CC, "ler_uso", side_effect=RuntimeError("falhou")) as claude, \
                patch.object(CC.AG, "ler_uso", return_value=velha) as externas, \
                patch.object(N, "KILL", {"ativo": False}), patch.object(N, "LEITURA_USO_MIN", 30), \
                patch.object(N, "evento") as evento, patch("builtins.print") as imprimir:
            self.assertEqual(["agy", "codex2"], CC.atualizar_uso_periodico(AGORA))
            claude.assert_called_once_with("conta1")
            self.assertEqual(["agy", "codex2"], [c.args[0] for c in externas.call_args_list])
            evento.assert_called_once_with("leitura_uso", conta="conta1", erro="RuntimeError('falhou')")
            imprimir.assert_called_once()

    def test_forcar_le_recente_e_codex_esgotado(self):
        # 09/12 (dono): no pedido do admin, nenhuma conta fica de fora
        recente = {"lido_em": (AGORA - timedelta(minutes=1)).isoformat()}
        registro = {"perfis": [], "uso": {
            "codex": dict(recente, email="codex@example.com", semana_pct=1,
                          semana_reinicia=(AGORA + timedelta(days=1)).isoformat()),
            "codex2": dict(recente, email="codex2@example.com")}}
        with patch.object(CC, "ler", return_value=registro), patch.object(CC, "_slots", return_value=["codex", "codex2"]), \
                patch.object(CC.AG, "identidade", side_effect=lambda pid: {"email": f"{pid}@example.com"}), \
                patch.object(CC.AG, "ligada", return_value=True), \
                patch.object(CC.AG, "ler_uso", return_value=recente) as externas, \
                patch("jasei.ia.piloto.ligado", return_value=False), \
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


class EconomicaLegadaTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(sei_unidades, "BASE", base))
        self.enterContext(sei_unidades.usar(sei_unidades.PADRAO))
        self.enterContext(patch.object(N, "KILL", {"ativo": False}))
        self.enterContext(patch.object(N, "tarefa", N.Tarefa()))
        self.evento = self.enterContext(patch.object(N, "evento"))
        self.pasta = base / "processo"
        self.pasta.mkdir()
        self.arq = self.pasta / "analise.json"
        self.gravar_analise({"profundidade": "triagem", "pedido": "Pedido inicial"})
        self.enterContext(patch.object(AN, "pasta_do_processo", return_value=self.pasta))
        self.enterContext(patch.object(N, "modulo_resumo", return_value=sei_resumo))

    def gravar_analise(self, a):
        self.arq.write_text(json.dumps(a), encoding="utf-8")

    def test_analise_legada_continua_pendente_na_fila_da_noite(self):
        fila = AN.guardar_para_a_noite([NUMERO])
        self.gravar_analise({"profundidade": "completa", "pedido": "Pedido",
                             "economica": {"modelo": "haiku", "conta": "conta1"}})
        self.assertEqual(AN.pendentes_da_noite(), fila)
        self.assertEqual(AN.retirar_resolvidos_da_fila(fila), set())

    def test_historico_e_relatorio_entendem_tarefas_antigas(self):
        caminho = self.pasta / "historico.jsonl"
        antigas = {"analise_economica": "analise", "analise_empreendimento": "analise", "plano": "melhoria"}
        caminho.write_text("".join(json.dumps({"tarefa": tarefa}) + "\n" for tarefa in antigas))
        with patch.object(historico, "_caminho_historico", return_value=caminho):
            self.assertEqual([e["tarefa"] for e in historico.ler()], list(antigas.values()))
        for antiga, nova in antigas.items():
            self.assertEqual(finalidade({"finalidade": antiga}), nova)
        self.assertEqual(finalidade({"tipo": "chamada_ia", "finalidade": "plano", "modelo": "haiku"}),
                         "leitura_plano")

    def test_carimbo_da_analise_nova_remove_a_marca_economica(self):
        self.gravar_analise({"profundidade": "completa", "pedido": "Pedido",
                             "economica": {"modelo": "haiku", "conta": "conta1"}})
        with patch.object(AN.R, "avisar_pessoal_da_analise"), patch.object(AN, "aprender_exigencias"):
            depois = self.arq.stat().st_mtime + 1
            AN.carimbar_arquivo(self.arq, inicio_lote=depois)
            self.assertIn("economica", json.loads(self.arq.read_text(encoding="utf-8")))
            AN.carimbar_arquivo(self.arq)
        self.assertNotIn("economica", json.loads(self.arq.read_text(encoding="utf-8")))

    def test_cartao_mostra_o_selo_e_o_botao_existente(self):
        dados = {"numero": NUMERO, "em_caixa": True, "documentos": []}
        a = {"profundidade": "completa", "pedido": "Pedido", "economica": {"modelo": "haiku", "conta": "conta1"}}
        with patch.object(sei_resumo, "carregar", return_value=(self.pasta, dados, a, "")):
            texto = sei_resumo.cartao_processo(NUMERO)["texto"]
        self.assertIn("🪙 <b>Tipo de análise:</b> econômica", texto)
        self.assertIn("🪙 Análise econômica concluída.", texto)
        self.assertIn("segue na fila da noite para nova análise.", texto)
        self.assertIn("toque em 🔬 Análise aprofundada", texto)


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
