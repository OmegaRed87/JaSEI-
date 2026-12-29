import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_resumo as R
import sei_unidades as U
from jasei import minha_fila as F, menu as MN, nucleo as N, usuarios as US

HOJE = date(2026, 12, 29)


def linha(n, dono="", motivo="cobranca", prazo=None, prio="alta", chegada="01/12/2026"):
    return {"Processo": str(n), "_atribuido_a": dono, "_prioridade_motivo": motivo, "_prazo_externo": prazo,
            "_prazo": None, "_prio": prio, "Chegada na unidade": chegada, "_pedido": "Pedido <a>\n& b"}


class MinhaFila(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        (self.base / "estado").mkdir()
        self.enterContext(patch.object(U, "BASE", self.base))
        self.enterContext(U.usar("GEREST"))
        self.enterContext(patch.object(N, "CHAT_ID", 42))
        self.enterContext(patch.object(N, "chat_atual", return_value=42))
        self.enterContext(patch.object(US, "quem_sou", return_value={"matricula": "m123"}))
        self.enterContext(patch.object(MN, "ESCOLHEU_CAIXA", set()))

    def test_grupos_e_atribuicao_atual(self):
        caixas = {"GERAAM": [linha(5), linha(1, "Ana (M123)", "normal")],
                  "GERCON": [linha(4, motivo="multa_diaria"), linha(6, "m1234", prazo=HOJE)],
                  "GEREST": [linha(3, motivo="normal", prazo=HOJE), linha(7, motivo="externo_sem_prazo")],
                  "DIRPPO": [linha(2), linha(1), {**linha(8, "m444"), "Atribuído a": "m123"},
                             {**linha(9), R.CHAVE_SITUACAO_UNIDADE: "Despacho pronto, assinado e enviado"}]}
        self.assertEqual([x.dig for x in F.ordenar(caixas, "m123")], list("12345"))

    def test_prazo_prioridade_e_chegada(self):
        itens = [linha(5, prio="baixa"), linha(4, prio="média"), linha(3, chegada="02/12/2026"),
                 linha(2), linha(1, prazo=HOJE, prio="baixa"),
                 {**linha(0, motivo="normal"), "_prazo": {"_data": HOJE - timedelta(days=1)}}]
        itens.append(linha(9, prazo=HOJE - timedelta(days=900)))
        itens.append(linha(8, prazo=HOJE + timedelta(days=3)))
        # a vencer (o mais próximo antes), vencidos (o mais recente antes), sem prazo
        self.assertEqual([x.dig for x in F.ordenar({"GEREST": itens}, "", HOJE)], list("18092345"))

    def test_pular_voltar_novidade_e_amanha(self):
        v = linha(2)
        fila = F.ordenar({"GERCON": [linha(1), v, linha(3)]}, "m123")

        def escolher(acao="", dia=HOJE):
            return F.filtrar_pulados(fila, 42, acao, dia)

        pular = "pular:GERCON:2"
        self.assertEqual(escolher(pular), ([fila[0], fila[2]], 1, True))
        v["_coletado"] = "outra leitura"
        with U.usar("GERCON"):
            self.assertEqual(len(escolher()[0]), 2)
        self.assertEqual(escolher("voltar"), (fila, 0, False))
        escolher(pular)
        v["_ult_and"] = {"descricao": "Novidade"}
        self.assertEqual(escolher()[0], fila)
        escolher(pular)
        self.assertEqual(escolher(dia=HOJE + timedelta(days=1))[0], fila)

    def test_tela_troca_caixa_e_fila_vazia(self):
        US.definir_unidade_ativa(42, "GEREST")
        def caixa(*, rapido):
            self.assertTrue(rapido)
            return [linha(123, prazo=date(2000, 1, 1))] if U.ativa() == "DIRPPO" else []

        with patch.object(R, "processos_na_caixa", side_effect=caixa), \
                patch.object(N, "identificacao_processo", side_effect=lambda n: U.ativa() + n), \
                patch.object(N, "editar") as editar:
            F.mostrar("", 7)
            texto = editar.call_args.args[1]
            self.assertIn("Caixa trocada para DIRPPO", texto)
            self.assertIn("DIRPPO123", texto)
            self.assertIn("Pedido &lt;a&gt; &amp; b", texto)
            self.assertIn("Vencido", texto)
            self.assertEqual(US.unidade_ativa_de(42), "DIRPPO")
            botoes = [b["callback_data"] for l in editar.call_args.kwargs["botoes"]["inline_keyboard"] for b in l]
            self.assertEqual(botoes, ["rg:123:DIRPPO", "pc:123", "hc:123:DIRPPO", "er:123:DIRPPO", "mf2:pular:DIRPPO:123",
                                       "mf2:resp", "aj:inicio"])
            F.mostrar("pular:DIRPPO:123", 7)
            self.assertIn("fila está vazia", editar.call_args.args[1])
            self.assertIn("mf2:voltar", str(editar.call_args.kwargs))

    def test_saidas_e_periodos(self):
        def saida(dias, **campos):
            return {"data": (HOJE - timedelta(days=dias)).strftime("%d/%m/%Y 10:00"),
                    "como": "Enviado", "documento": "Despacho 123456", **campos}

        def gravar(n, atual, anterior=None, voltou=False):
            estado = {"em_caixa": voltou, "saida": atual, "ultima_saida": anterior}
            (R.estado_dir() / f"{n}.json").write_text(json.dumps(estado))

        gravar(1, saida(0), saida(0))
        gravar(2, saida(0), saida(1, como="Concluído"), True)
        gravar(3, saida(6), saida(7))
        gravar(4, saida(13), saida(14))
        gravar(5, saida(29), saida(30))
        gravar(6, saida(59), saida(60))
        gravar(7, saida(-1), saida(0, como="Sobrestado"))
        gravar(8, saida(0, documento="123456"), saida(7, sem_documento=True))
        c, fora = F.respondidos(HOJE)
        self.assertNotIn("2", fora)
        self.assertEqual(F.resumo(c), "✅ Respondidos: 1 hoje · 3 em 7 dias · 7 em 30 dias")
        self.assertEqual([c[d, True, False] for d in F.PERIODOS], [1, 2, 2])
        self.assertIn("7 dias · ✅ 3 (2) · saíram sem documento assinado: 1 (1)", F.painel({"GEREST": c}))
        with U.usar("DIRPPO"):
            self.assertFalse(F.respondidos(HOJE)[0])

    def test_despacho_sem_assinatura_nao_conta(self):
        pasta = self.base / "caixa" / "2026-12-29" / "9"
        pasta.mkdir(parents=True)
        for assinado in (False, True):
            (pasta / "dados.json").write_text(json.dumps({"producao_unidade": {"atual": [
                {"nome": "Despacho 5 (123456)", "assinado": assinado}]}}))
            (R.estado_dir() / "9.json").write_text(json.dumps({"em_caixa": False, "pasta": str(pasta), "saida": {
                "data": HOJE.strftime("%d/%m/%Y 10:00"), "como": "Enviado", "documento": "Despacho 5 (123456)"}}))
            with patch.object(F, "_ASSINADOS", {}):
                self.assertEqual(F.respondidos(HOJE)[0][1, False, False], int(assinado))

    def test_permissao_e_menu(self):
        self.assertEqual(MN.botao_do_rotulo("▶️ Minha fila"), "mf2:")
        for nivel in ("admin", "gerente", "servidor", "diretor", "observador"):
            self.assertEqual(US.permitido(nivel, comando="/fila"), nivel == "admin")
            self.assertEqual(US.permitido(nivel, botao="mf2:resp"), nivel == "admin")
            self.assertEqual("mf2:" in str(MN.botoes_inicio(nivel)), nivel == "admin")

    def processo(self, n):
        numero = f"26.00.{n:09d}-0"
        arq = R._arquivo_estado_processo(numero)
        pasta = R.caixa_dir() / "2026-12-29" / arq.stem
        pasta.mkdir(parents=True)
        arq.write_text(json.dumps({"numero": numero, "pasta": str(pasta), "em_caixa": True}))
        dados = {"numero": numero, "atribuido_a": "m123", "atribuicao": {"atribuido_a": "m999"}}
        (pasta / "dados.json").write_text(json.dumps(dados))
        analise = {"pedido": "Teste", "prioridade_motivo": "normal", "prazo_externo": {"prazo": "2026-12-29"}}
        (pasta / "analise.json").write_text(json.dumps(analise))
        return arq

    def test_lista_rapida_e_saida_recente(self):
        arq = self.processo(1)
        linha, = R.processos_na_caixa(rapido=True)
        self.assertEqual(linha["_atribuido_a"], "m123")
        self.assertEqual(linha["_prazo_externo"], HOJE)
        arq.write_text(json.dumps({"em_caixa": False}))
        with patch.object(R, "processos_na_caixa", side_effect=lambda rapido: [linha] if U.ativa() == "GEREST" else []), \
                patch.object(N, "enviar") as enviar:
            F.mostrar()
            self.assertIn("fila está vazia", enviar.call_args.args[0])

    def test_roteador(self):
        msg = {"chat": {"id": 42}, "text": "/fila"}
        with (patch.dict(vars(N.ATUAL)), patch.object(N, "api"), patch.object(N, "enviar"),
              patch.object(N, "registrar"), patch.object(MN, "garantir_teclado"), patch.object(F, "mostrar") as mostrar):
            sei_bot.RO.tratar(msg)
            mostrar.assert_called_once_with()
            sei_bot.RO.tratar_botao({"id": "1", "data": "mf2:resp", "message": {**msg, "message_id": 7}})
            mostrar.assert_called_with("resp", 7)

    def test_navegacao_e_filtro_por_pessoa(self):
        itens = [linha(123), linha(124), linha(125)]
        with (patch.object(US, "filtro_processos", return_value=lambda n: n != "124"),
              patch.object(R, "processos_na_caixa", side_effect=lambda rapido: itens if U.ativa() == "GEREST" else []),
              patch.object(N, "identificacao_processo", side_effect=str), patch.object(N, "editar") as editar):
            F.mostrar("", 7)
            self.assertIn("1 de 2", editar.call_args.args[1])
            self.assertIn("mf2:1", str(editar.call_args.kwargs))
            F.mostrar("1", 7)
            self.assertIn("2 de 2", editar.call_args.args[1])
            self.assertIn("pc:125", str(editar.call_args.kwargs))
            self.assertIn("mf2:0", str(editar.call_args.kwargs))
