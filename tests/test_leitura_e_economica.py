"""Leitura periódica e análise econômica sem executar os CLIs."""
import json
import tempfile
import threading
import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_resumo
import sei_unidades
from jasei import analise as AN, contas_claude as CC, nucleo as N, rotinas as RT
from jasei.ia import catalogo, cotas, historico, seletor


AGORA = datetime(2026, 12, 8, 14)
NUMERO = "26.18.000000001-1"
OUTRO = "26.18.000000002-2"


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


class EconomicaTests(unittest.TestCase):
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

    def preparar_seletor(self):
        cfg = self.enterContext(patch.object(catalogo, "ler", return_value=deepcopy(catalogo.PADRAO)))
        self.enterContext(patch.object(cotas, "leituras", return_value={}))
        self.enterContext(patch.object(CC, "ativo", return_value="conta1"))
        escolher = self.enterContext(patch.object(seletor, "escolher"))
        executar = self.enterContext(patch.object(AN, "analisar_processo_agora"))
        registrar = self.enterContext(patch.object(historico, "registrar"))
        return cfg.return_value, escolher, executar, registrar

    def test_agenda_sem_repetir_e_mantem_a_ordem(self):
        AN.agendar_economica([NUMERO, NUMERO])
        primeiro, = AN.ler_fila_economica()
        AN.agendar_economica(["26180000000011", OUTRO, NUMERO])
        fila = AN.ler_fila_economica()
        self.assertEqual([NUMERO, OUTRO], [a["numero"] for a in fila])
        self.assertEqual(primeiro, fila[0])
        self.assertEqual(sei_unidades.ativa(), fila[1]["unidade"])
        self.assertIsInstance(datetime.fromisoformat(fila[1]["em"]), datetime)

    def test_relogio_so_dispara_de_dia_com_robo_livre_na_unidade_com_fila(self):
        with sei_unidades.usar("GERCON"):
            AN.agendar_economica([NUMERO])
        unidades = []
        with patch.object(RT, "ROTINA", {"em_curso": True}), patch.object(N, "ANALISE_ATIVA", True), \
                patch.object(N, "ANALISE_ECONOMICA", True), \
                patch.object(RT.R, "varredura_em_curso", return_value=False) as varredura, \
                patch.object(N, "em_thread", side_effect=lambda f: unidades.append(sei_unidades.ativa())) as thread:
            RT.economica_relogio(AGORA)
            RT.ROTINA["em_curso"] = False
            RT.economica_relogio(AGORA.replace(hour=23))
            self.assertTrue(N.tarefa.ocupar("outra tarefa"))
            RT.economica_relogio(AGORA)
            N.tarefa.liberar()
            varredura.return_value = True
            RT.economica_relogio(AGORA)
            thread.assert_not_called()
            varredura.return_value = False
            RT.economica_relogio(AGORA)
            thread.assert_called_once_with(AN.analise_economica_proxima)
            self.assertEqual(["GERCON"], unidades)
            self.assertEqual(sei_unidades.PADRAO, sei_unidades.ativa())

    def test_seletor_codex_publica_marca_e_mantem_pendencia_noturna(self):
        _, escolher, executar, registrar = self.preparar_seletor()
        escolher.return_value = {"ok": True, "conta": "codex2", "modelo": "terra", "id_cli": "gpt-6.1-terra"}

        def concluir(*args, **kwargs):
            self.gravar_analise({"profundidade": "completa", "pedido": "Pedido completo"})
            AN.agendar_economica([OUTRO])
            return True, ""

        executar.side_effect = concluir
        AN.agendar_economica([NUMERO])
        fila_noite = AN.guardar_para_a_noite([NUMERO])
        AN.analise_economica_proxima()
        escolher.assert_called_once()
        self.assertEqual(("analise_economica",), escolher.call_args.args)
        opcoes = escolher.call_args.kwargs
        self.assertFalse(opcoes["interativo"])
        self.assertEqual("economica", opcoes["cfg"]["tarefas"]["analise_economica"])
        self.assertIsInstance(opcoes["inventario"], dict)   # 2026-12-08: o inventário lido (ou {})
        with patch.object(historico, "ler", return_value=[]):
            self.assertEqual({"janela": 0.03, "semana": 0.006},
                             opcoes["custo"]("terra", "analise_economica", "codex2"))
        executar.assert_called_once_with(
            NUMERO, None, comando="analisar-processo.md", processo_travado=True,
            pedido_ia=dict(conta="codex2", slot="codex2", modelo="gpt-6.1-terra", esforco=None))
        a = json.loads(self.arq.read_text(encoding="utf-8"))
        self.assertEqual("Pedido completo", a["pedido"])
        self.assertEqual("terra", a["economica"]["modelo"])
        self.assertEqual("codex2", a["economica"]["conta"])
        self.assertIsInstance(datetime.fromisoformat(a["economica"]["em"]), datetime)
        registrar.assert_called_once_with({"tarefa": "analise_economica", "conta": "codex2", "modelo": "terra",
                                           "processo": NUMERO, "resultado": "ok", "decisao": "nova"})
        self.assertEqual([OUTRO], [a["numero"] for a in AN.ler_fila_economica()])
        self.assertEqual(fila_noite, AN.ler_fila_da_noite())
        self.assertEqual(fila_noite, AN.pendentes_da_noite())
        self.assertFalse(N.tarefa.ocupada())

    def test_refaz_seletor_quando_claude_escolhido_nao_e_ativo(self):
        cfg, escolher, executar, _ = self.preparar_seletor()
        escolher.side_effect = [
            {"ok": True, "conta": "conta2", "modelo": "haiku", "id_cli": "haiku"},
            {"ok": True, "conta": "conta1", "modelo": "haiku", "id_cli": "haiku"},
        ]
        executar.return_value = False, "falhou"
        AN.agendar_economica([NUMERO])
        AN.analise_economica_proxima()
        self.assertEqual(2, escolher.call_count)
        primeira, segunda = [c.kwargs["cfg"]["contas"] for c in escolher.call_args_list]
        self.assertTrue(primeira["conta2"]["ligada"])
        self.assertTrue(cfg["contas"]["conta3"]["ligada"])
        self.assertFalse(segunda["conta2"]["ligada"])
        self.assertFalse(segunda["conta3"]["ligada"])
        self.assertTrue(segunda["conta1"]["ligada"])
        self.assertEqual(dict(conta="claude", slot="conta1", modelo="haiku", esforco=None),
                         executar.call_args.kwargs["pedido_ia"])
        self.evento.assert_called_once_with("analise_economica", processo=NUMERO, erro="falhou")
        self.assertEqual([], AN.ler_fila_economica())

    def test_sem_oferta_mantem_o_item(self):
        _, escolher, executar, _ = self.preparar_seletor()
        escolher.return_value = {"ok": False}
        AN.agendar_economica([NUMERO])
        antes = AN.ler_fila_economica()
        AN.analise_economica_proxima()
        executar.assert_not_called()
        self.assertEqual(antes, AN.ler_fila_economica())
        self.assertFalse(N.tarefa.ocupada())

    def test_descarta_item_que_deixou_de_ser_triagem(self):
        _, escolher, executar, _ = self.preparar_seletor()
        self.gravar_analise({"profundidade": "completa", "pedido": "Já analisado"})
        AN.agendar_economica([NUMERO])
        AN.analise_economica_proxima()
        escolher.assert_not_called()
        executar.assert_not_called()
        self.assertEqual([], AN.ler_fila_economica())

    def test_descarta_item_que_saiu_da_caixa(self):
        _, escolher, executar, _ = self.preparar_seletor()
        N._gravar_json_atomico(self.pasta / "dados.json", {"em_caixa": False})
        AN.agendar_economica([NUMERO])
        AN.analise_economica_proxima()
        escolher.assert_not_called()
        executar.assert_not_called()
        self.assertEqual([], AN.ler_fila_economica())

    def test_sucesso_sem_arquivo_novo_nao_carimba(self):
        _, escolher, executar, registrar = self.preparar_seletor()
        escolher.return_value = {"ok": True, "conta": "agy", "modelo": "hydrogen", "id_cli": "Gemini 4 Hydrogen (High)"}
        executar.return_value = True, ""
        AN.agendar_economica([NUMERO])
        AN.analise_economica_proxima()
        self.assertEqual("agy", executar.call_args.kwargs["pedido_ia"]["slot"])
        registrar.assert_not_called()
        self.evento.assert_called_once_with("analise_economica", processo=NUMERO, erro="análise não gravada")
        self.assertNotIn("economica", json.loads(self.arq.read_text(encoding="utf-8")))
        self.assertEqual([], AN.ler_fila_economica())

    def test_carimbo_da_analise_nova_remove_a_marca_economica(self):
        self.gravar_analise({"profundidade": "completa", "pedido": "Pedido",
                             "economica": {"modelo": "haiku", "conta": "conta1"}})
        with patch.object(AN.R, "avisar_pessoal_da_analise"), patch.object(AN, "aprender_exigencias"):
            depois = self.arq.stat().st_mtime + 1
            AN.carimbar_arquivo(self.arq, inicio_lote=depois)
            self.assertIn("economica", json.loads(self.arq.read_text(encoding="utf-8")))
            AN.carimbar_arquivo(self.arq)
        self.assertNotIn("economica", json.loads(self.arq.read_text(encoding="utf-8")))

    def test_falha_no_carimbo_restaura_a_triagem_para_a_noite(self):
        _, escolher, executar, registrar = self.preparar_seletor()
        escolher.return_value = {"ok": True, "conta": "codex", "modelo": "terra", "id_cli": "gpt-6.1-terra"}

        def concluir(*args, **kwargs):
            self.gravar_analise({"profundidade": "completa", "pedido": "Pedido completo"})
            return True, ""

        gravar = N._gravar_json_atomico

        def falhar_ao_marcar(caminho, dados, **kwargs):
            if caminho == self.arq:
                raise OSError("falhou a gravação")
            gravar(caminho, dados, **kwargs)

        executar.side_effect = concluir
        AN.agendar_economica([NUMERO])
        fila_noite = AN.guardar_para_a_noite([NUMERO])
        with patch.object(N, "_gravar_json_atomico", side_effect=falhar_ao_marcar):
            AN.analise_economica_proxima()
        registrar.assert_not_called()
        self.evento.assert_called_once_with("analise_economica", processo=NUMERO, erro="OSError('falhou a gravação')")
        self.assertTrue(AN.so_triagem(NUMERO))
        self.assertEqual(fila_noite, AN.pendentes_da_noite())
        self.assertEqual([], AN.ler_fila_economica())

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
        self.assertIn("so_destravado(economica_relogio)", fonte)
