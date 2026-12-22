import json
import tempfile
import unittest
import unittest.mock
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import sei_resumo as resumo
import sei_unidades as U
from ferramentas import mensagem_do_dia_modelos as modelos
from jasei import mensagem_do_dia as MD, nucleo as N, usuarios as US


AGORA = datetime(2026, 11, 30, 7)
ALTA = "26.18.000000001-1"
CEDO = "26.18.000000002-2"
SEM_PRAZO = "26.18.000000003-3"
OUTRO = "26.18.000000004-4"


def linha(numero, prioridade="baixa", prazo=None, matricula="m123"):
    return {"Processo": numero, "_prio": prioridade, "_prazo": {"_data": prazo} if prazo else None,
            "Atribuído a": f"Ana Silva ({matricula})", "Pedido": "Conferir <projeto>",
            resumo.CHAVE_SITUACAO_UNIDADE: "Em construção", "Classificação": "Estudo",
            "Pendências": "Conferir projeto", "_resp": "Nome Interno"}


class MensagemDoDiaTests(unittest.TestCase):
    def setUp(self):
        pasta = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base = pasta
        antes = dict(vars(N.ATUAL))          # o código grava ATUAL.chat = CHAT_ID (999 aqui) e vazava para outros testes
        self.addCleanup(lambda: (vars(N.ATUAL).clear(), vars(N.ATUAL).update(antes)))
        self.cadastro = {"usuarios": {
            "101": {"nivel": "servidor", "nome": "Ana Silva", "matricula": "m123", "lotacao": "GEREST"},
            "102": {"nivel": "gerente", "nome": "Gerente Real", "lotacao": "GERCON", "extras": ["GEREST"]},
            "103": {"nivel": "diretor", "nome": "Diretor Real", "lotacao": "DIRPPO"},
            "104": {"nivel": "observador", "lotacao": "GEREST"},
            "105": {"nivel": "servidor", "suspenso": True, "lotacao": "GEREST"},
        }}
        for objeto, nome, valor in ((U, "BASE", pasta), (N, "BASE", pasta), (N, "CHAT_ID", 999),
                                    (N, "BOT_NOME", "TesteBot"), (US, "filtro_processos", lambda _: lambda n: n != OUTRO),
                                    (US, "filtro_exportacao", lambda _: lambda n: n != OUTRO)):
            self.enterContext(patch.object(objeto, nome, valor))
        self.enterContext(patch.object(US, "ler_usuarios", return_value=self.cadastro))
        self.enterContext(patch.object(N, "modulo_resumo", return_value=resumo))
        self.enviar = self.enterContext(patch.object(N, "enviar", return_value=42))
        self.api = self.enterContext(patch.object(N, "api", side_effect=AssertionError("Rede proibida")))
        self.caixa = self.enterContext(patch.object(resumo, "processos_na_caixa", return_value=[]))
        self.enterContext(patch.object(N, "campos_assunto_processo", return_value=("Estudo", "Ponte")))
        self.diario = self.enterContext(patch.object(MD.R, "modulo_relatorio_diario")).return_value
        self.diario.janela.return_value = ({}, {})
        self.diario.dados.return_value = {
            "chegadas": [{"numero": ALTA, "prioridade": "alta", "usuario_nome": "Nome Privado"}],
            "saidas": [{}], "totais": {"gerados": 2}, "dias": [date(2026, 11, 27)],
            "por_servidor": {"Nome Privado": {"gerados": ["Documento do servidor"]}},
        }
        self.diario.titulo_dos_dias.return_value = "Sexta-feira, 27/11/2026"

    def test_servidor_reusa_atribuicao_e_ordena_por_alta_e_prazo(self):
        self.caixa.return_value = [linha(SEM_PRAZO), linha(OUTRO, "alta", matricula="m456"),
                                   linha(CEDO, prazo=date(2026, 11, 30)), linha(ALTA, "alta")]
        msg, = MD.montar(101, AGORA)
        self.assertLess(msg.index(ALTA), msg.index(CEDO))
        self.assertLess(msg.index(CEDO), msg.index(SEM_PRAZO))
        self.assertNotIn(OUTRO, msg)
        for trecho in ("Atribuídos a você (3)", '?start=p_26180000000011"><b>26.18.000000001-1</b></a>\n\nEstudo - Ponte', "Estudo - Ponte", "┈", "Prazo hoje",
                       "Conferir &lt;projeto&gt;", "Em construção"):
            self.assertIn(trecho, msg)

    def test_video_e_figurinha_so_no_dia_marcado_depois_da_mensagem(self):
        import jasei.midia as MI
        for quando, esperado in ((AGORA, 1), (AGORA.replace(day=1, month=12), 0)):
            with patch.object(N, "MENSAGEM_DO_DIA_ATIVA", True), patch.object(N, "MIDIA_JUNTO_NO_DIA", "2026-11-30"), \
                    patch.object(US, "ler_usuarios", return_value={"usuarios": {"101": self.cadastro["usuarios"]["101"]}}), \
                    patch.object(MD, "montar", return_value=["oi"]), \
                    patch.object(MI, "enviar_video") as video, patch.object(MI, "enviar_figurinha") as fig:
                MD.enviar_mensagens(quando)
            self.assertEqual(video.call_args_list, [unittest.mock.call(999), unittest.mock.call(101)] * esperado)   # dono + usuário
            self.assertEqual(fig.call_count, 2 * esperado)

    def test_relatorio_diario_espera_o_bom_dia(self):
        with patch.object(N, "dia_com_expediente", return_value=True):
            self.assertFalse(MD.concluida_hoje(AGORA))                       # 07:00, bom dia ainda não saiu
            with patch.object(N, "BOT_NOME", ""):
                self.assertFalse(MD.concluida_hoje(AGORA))                   # robô recém-reiniciado, sem nome: segura
            (self.base / "estado").mkdir(exist_ok=True)
            (self.base / "estado" / "_mensagem_do_dia.json").write_text(json.dumps({"dia": "2026-11-30", "chats": {}}))
            self.assertFalse(MD.concluida_hoje(AGORA))
            (self.base / "estado" / "_mensagem_do_dia.json").unlink()
            self.assertTrue(MD.concluida_hoje(datetime(2026, 11, 30, 8, 1)))  # janela do bom dia passou: não segura

    def test_relatorio_semanal_espera_o_bom_dia(self):
        from types import SimpleNamespace
        import jasei.relatorios as R
        segunda = datetime(2026, 11, 30, 5, 30)
        for pronto, esperado in ((False, 0), (True, 1)):
            with patch.object(N, "RELATORIO_ATIVO", True), patch.object(N, "RELATORIO_DIA", 0), \
                    patch.object(R, "modulo_relatorio", return_value=SimpleNamespace(proximo_dia_util=lambda d: d)), \
                    patch.object(MD, "concluida_hoje", return_value=pronto), \
                    patch.object(R, "_caixas_de_envio", return_value=["GEREST"]), \
                    patch.object(R, "ler_relatorio_semanal", return_value=[]), patch.object(R, "_espera", return_value=False), \
                    patch.object(N, "em_thread") as thread:
                R.relatorio_relogio(segunda)
            self.assertEqual(thread.call_count, esperado)

    def test_comunicacao_com_nao_admin_espera_o_bom_dia(self):
        pdf = self.base / "r.pdf"
        pdf.write_bytes(b"%PDF")
        with patch.object(MD, "concluida_hoje", return_value=False):
            self.assertFalse(N._adiar_ate_o_bom_dia("sendMessage", {"chat_id": 999}))        # administrador: na hora
            self.assertFalse(N._adiar_ate_o_bom_dia("sendChatAction", {"chat_id": 101}))
            self.assertTrue(N._adiar_ate_o_bom_dia("sendMessage", {"chat_id": 101}))          # aviso automático: espera
            N.ATUAL.chat = 101
            try:
                self.assertFalse(N._adiar_ate_o_bom_dia("sendMessage", {"chat_id": 101}))     # quem está usando agora
            finally:
                N.ATUAL.chat = None
            N._guardar_adiada("sendMessage", {"chat_id": 101, "text": "um"}, None, 30, "document")
            N._guardar_adiada("sendDocument", {"chat_id": 101}, pdf, 70, "document")
        pdf.unlink()                                                                         # temporário apagado: a cópia fica
        enviados = []
        with patch.object(N, "api", side_effect=lambda m, d, **k: enviados.append((m, d, Path(k["arquivo"]).read_bytes()
                                                                                       if k["arquivo"] else None)) or {"ok": True}):
            N.enviar_adiadas()
        self.assertEqual(enviados, [("sendMessage", {"chat_id": 101, "text": "um"}, None),
                                    ("sendDocument", {"chat_id": 101}, b"%PDF")])
        self.assertFalse(N._arq_adiadas().exists())
        self.assertEqual(list((self.base / "estado" / "_adiadas_bom_dia").iterdir()), [])

    def test_proximo_bom_dia_segura_mesmo_depois_do_de_hoje(self):
        # 12/12 (dono): tabela de preços nova vai à gerência junto com o próximo bom dia; o admin recebe na hora
        with patch.object(MD, "concluida_hoje", return_value=True):
            self.assertFalse(N._adiar_ate_o_bom_dia("sendMessage", {"chat_id": 101}))
            N.ATUAL.proximo_bom_dia = True
            try:
                self.assertTrue(N._adiar_ate_o_bom_dia("sendMessage", {"chat_id": 101}))
                self.assertFalse(N._adiar_ate_o_bom_dia("sendMessage", {"chat_id": 999}))
            finally:
                N.ATUAL.proximo_bom_dia = False

    def test_aviso_de_norma_vai_com_o_bom_dia_so_para_a_caixa_afetada(self):
        import jasei.avisos_norma as AV
        pdf = self.base / "in.pdf"
        pdf.write_bytes(b"%PDF")
        self.assertTrue(AV.adicionar("in4", ["GERCON"], "📢 IN 4", [pdf], "IN 4"))
        self.assertFalse(AV.adicionar("in4", ["GERCON"], "de novo"))                      # uma vez só
        textos, docs = [], []
        caixas = {101: ["GEREST"], 102: ["GERCON"]}
        with patch.object(US, "unidades_do_chat", side_effect=lambda c: caixas[c]), \
                patch.object(N, "enviar", side_effect=lambda t, chat=None, **k: textos.append((chat, t)) or 1), \
                patch.object(N, "api", side_effect=lambda m, d, **k: docs.append(d["chat_id"]) or {"ok": True}):
            self.assertEqual(AV.enviar_para(101, AGORA.date()), 0)
            self.assertEqual(AV.enviar_para(102, AGORA.date()), 1)
            self.assertEqual(AV.enviar_para(102, AGORA.date()), 0)                        # já entregue
        self.assertEqual(textos, [(102, "📢 IN 4")])
        self.assertEqual(docs, [102])

    def test_servidor_sem_atribuidos(self):
        msg, = MD.montar(101, AGORA)
        self.assertIn("Nenhum processo da caixa está atribuído a você.", msg)

    def test_cabecalho_com_primeiro_nome_e_funcao_por_nivel(self):
        self.cadastro["usuarios"]["101"]["nome"] = "  Carla & Silva  "
        for chat, nome, funcao in (
            (101, "Carla", "Servidor(a) da GEREST"),
            (102, "Gerente", "Gerente da GERCON"),
            (103, "Diretor", "Diretor(a) da DIRPPO · " + ", ".join(U.gerencias_da_diretoria("DIRPPO"))),
        ):
            with self.subTest(chat=chat):
                msg, = MD.montar(chat, AGORA)
                self.assertEqual(msg.splitlines()[:2], [f"☀️ <b>Bom dia, {nome}!</b>", funcao])

    def test_cabecalho_sem_nome_usa_saudacao_neutra(self):
        for chat, nome in ((101, None), (102, ""), (103, "   ")):
            with self.subTest(chat=chat):
                self.cadastro["usuarios"][str(chat)]["nome"] = nome
                msg, = MD.montar(chat, AGORA)
                self.assertEqual(msg.splitlines()[0], "☀️ <b>Bom dia!</b>")
                self.assertNotIn(str(chat), msg)

    def test_gerente_so_lotacao_sem_dados_por_servidor(self):
        self.caixa.return_value = [linha(ALTA, prazo=AGORA.date()), linha(OUTRO, prazo=AGORA.date())]
        msg, = MD.montar(102, AGORA)
        self.assertIn("GERCON", msg)
        self.assertNotIn("GEREST", msg)
        self.assertNotIn("Nome Privado", msg)
        self.assertNotIn("Nome Interno", msg)
        self.assertNotIn(OUTRO, msg)
        self.assertIn("Prazos vencidos ou vencendo · <b>1</b>", msg)
        self.assertIn("Documentos produzidos · <b>2</b>", msg)
        self.assertFalse(self.diario.dados.call_args.kwargs["pode_ver"](OUTRO))

    def test_diretor_e_admin_subordinadas_e_total(self):
        for chat in (103, 999):
            with self.subTest(chat=chat):
                msg, = MD.montar(chat, AGORA)
                for sigla in ("GEREST", "GERCON", "GERAAM"):
                    self.assertIn(sigla, msg)
                self.assertNotIn(f"<b>{U.rotulo('DIRPPO')}</b>", msg)
                self.assertIn("<b>Total</b>", msg)
                self.assertIn("Documentos produzidos · <b>6</b>", msg)

    def test_sem_varreduras_informa_a_falta_de_dados(self):
        self.diario.janela.return_value = None
        msg, = MD.montar(102, AGORA)
        self.assertIn("Ainda não há duas varreduras para comparar.", msg)
        self.assertNotIn("Entraram", msg)
        self.diario.dados.assert_not_called()

    def test_chefia_explicita_respeita_as_caixas_autorizadas(self):
        self.cadastro["usuarios"]["103"]["chefia"] = ["DIRPPO", "GERCON", "CAIXA_INEXISTENTE"]
        self.assertEqual(MD.escopo(103), ("diretor", ("GERCON",)))

    def test_envia_uma_vez_por_dia_e_persiste_por_chat(self):
        with patch.object(N, "MENSAGEM_DO_DIA_ATIVA", True):
            MD.enviar_mensagens(AGORA)
            MD.enviar_mensagens(AGORA)
            MD.enviar_mensagens(AGORA.replace(day=29))
        self.assertEqual([c.kwargs["chat"] for c in self.enviar.call_args_list], [999, 101, 102, 103] * 2)
        self.assertTrue(all(c.kwargs["html"] and c.kwargs["previa"] is False for c in self.enviar.call_args_list))
        arq = self.base / "estado" / "_mensagem_do_dia.json"
        self.assertEqual(json.loads(arq.read_text())["chats"]["101"], "enviada")

    def test_repete_so_parte_que_falhou(self):
        self.cadastro["usuarios"] = {"101": self.cadastro["usuarios"]["101"]}
        self.enviar.side_effect = [1, None, 2]
        with patch.object(N, "MENSAGEM_DO_DIA_ATIVA", True), patch.object(
            MD, "montar", side_effect=lambda chat, _: ["Parte 1", "Parte 2"] if chat == 101 else []
        ):
            for _ in range(3):
                MD.enviar_mensagens(AGORA)
        self.assertEqual([c.args[0] for c in self.enviar.call_args_list], ["Parte 1", "Parte 2", "Parte 2"])

    def test_desligada_nao_envia_nem_agenda(self):
        with patch.object(N, "MENSAGEM_DO_DIA_ATIVA", False), patch.object(N, "em_thread") as thread:
            MD.mensagem_do_dia_relogio(AGORA)
            MD.enviar_mensagens(AGORA)
        thread.assert_not_called()
        self.enviar.assert_not_called()
        self.assertFalse((self.base / "estado").exists())

    def test_relogio_dias_uteis_janela_e_relatorio_diario(self):
        with patch.object(N, "MENSAGEM_DO_DIA_ATIVA", True), patch.object(N, "em_thread") as thread, \
                patch.object(N, "dia_com_expediente", side_effect=lambda d: d == AGORA.date()), \
                patch.object(MD.R, "_espera", return_value=False), patch.object(MD.R, "varredura_em_curso", return_value=False):
            MD.mensagem_do_dia_relogio(AGORA.replace(day=29))
            MD.mensagem_do_dia_relogio(AGORA.replace(hour=6))
            MD.mensagem_do_dia_relogio(AGORA.replace(hour=8))
            with MD.R.RELATORIO_DIARIO_TRAVA:
                MD.mensagem_do_dia_relogio(AGORA)
            thread.assert_not_called()
            MD.mensagem_do_dia_relogio(AGORA)
        thread.assert_called_once_with(MD.enviar_mensagens, AGORA)

    def test_modelos_com_bot_falso_so_para_admin(self):
        self.api.side_effect = None
        self.api.return_value = {"result": {"username": "TesteBot"}}
        modelos.main()
        self.assertEqual([c.kwargs["chat"] for c in self.enviar.call_args_list], [999] * 3)
        for call, papel in zip(self.enviar.call_args_list, ("servidor", "gerente", "diretor")):
            self.assertTrue(call.args[0].startswith(f"<b>MODELO — {papel} ("))
        self.api.assert_called_once_with("getMe", {}, timeout=15)


if __name__ == "__main__":
    unittest.main()
