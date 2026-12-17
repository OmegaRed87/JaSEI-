"""17/12/2026 (dono): juntada por relacionamento — portões, ✅ preso à proposta, aprovação do executor, tela real."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_bot  # noqa: F401
import sei_preparar as SP
import sei_resumo as R
import sei_unidades
import jasei.juntada as JT
import jasei.juntada_chave as JC
from jasei import nucleo as N, usuarios as US

ORIGEM = "23.18.000000311-5"
DESTINO = "22.17.000004439-0"
CAPTURA = (Path(__file__).resolve().parent.parent / "diagnostico" / "captura_telas_20261217_114440"
           / "23180000003115_relacionar_frame4_ifrVisualizacao.html")


class Base(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.pasta / "documentos").mkdir()
        (self.pasta / "estado").mkdir()
        (self.pasta / "documentos" / "007_Despacho_16.txt").write_text(
            f"Cumprimento de sentença em deliberação no processo {DESTINO}.", encoding="utf-8")
        (self.pasta / "documentos" / "009_Despacho_6062.txt").write_text(
            "À SEINFRA/DIRPPO\nPara juntada dos documentos  anexos, conforme Despacho No 16/2025/DIRSO (3957814).",
            encoding="utf-8")
        self.docs = [
            {"nome": "Memorando 8 (1030295)", "arquivo": "", "assinado": True, "situacao_arvore": "normal"},
            {"nome": "Anexo PRAD (1030510)", "arquivo": "", "situacao_arvore": "normal"},
            {"nome": "Anexo (1056815)", "arquivo": "", "situacao_arvore": "cancelado"},
            {"nome": "Despacho 16 (3957814)", "arquivo": "007_Despacho_16.txt", "assinado": True},
            {"nome": "Despacho 6062 (7611241)", "arquivo": "009_Despacho_6062.txt", "assinado": True},
        ]
        self.juntada = {"ordem": "Despacho 6062/2025 (7611241)", "ordem_sei": "7611241",
                        "trecho": "Para juntada dos documentos anexos", "para_unidade": "SEINFRA/DIRPPO",
                        "destino": DESTINO, "documentos": []}
        self.enterContext(patch.object(R, "achar_pasta", return_value=self.pasta))
        self.enterContext(patch.object(R, "arquivo_distribuicao", return_value=self.pasta / "_dist.json"))
        self.enterContext(patch.object(sei_unidades, "ativa", return_value="DIRPPO"))
        self.enterContext(patch.object(sei_unidades, "estado", side_effect=lambda nome, *_: self.pasta / "estado" / nome))

    def gravar(self, juntada=None, dados=None):
        (self.pasta / "analise.json").write_text(json.dumps(
            {"confianca": "média — x", "juntada": juntada if juntada is not None else self.juntada}), encoding="utf-8")
        (self.pasta / "dados.json").write_text(json.dumps({"documentos": self.docs, **(dados or {})}), encoding="utf-8")


class Proposta(Base):
    def test_caso_311_5_pede_escolha_sem_o_cancelado(self):
        self.gravar()
        p, motivo = JT.proposta(ORIGEM)
        self.assertEqual(motivo, "")
        self.assertTrue(p["escolher"])                   # "documentos anexos": o servidor escolhe
        self.assertEqual([x["sei"] for x in p["documentos"]], ["1030295", "1030510", "3957814"])

    def test_lista_explicita_nao_pede_escolha(self):
        self.gravar({**self.juntada, "documentos": [{"sei": "1030510"}]})
        p, _ = JT.proposta(ORIGEM)
        self.assertFalse(p["escolher"])
        self.assertEqual([x["sei"] for x in p["documentos"]], ["1030510"])

    def test_portoes_recusam(self):
        casos = {
            "trecho": ({**self.juntada, "trecho": "juntar tudo ao processo do vizinho"}, None),
            "destino fora dos autos": ({**self.juntada, "destino": "22.17.000009999-9"}, None),
            "destino igual": ({**self.juntada, "destino": ORIGEM}, None),
            "outra unidade": ({**self.juntada, "para_unidade": "SEINFRA/GEREST"}, None),
            "sem unidade": ({**self.juntada, "para_unidade": ""}, None),
            "ordem inexistente": ({**self.juntada, "ordem_sei": "1"}, None),
            "doc cancelado": ({**self.juntada, "documentos": [{"sei": "1056815"}]}, None),
            "restrito": (None, {"restrito": True}),
        }
        for nome, (juntada, dados) in casos.items():
            with self.subTest(nome):
                self.gravar(juntada, dados)
                p, motivo = JT.proposta(ORIGEM)
                self.assertIsNone(p)
                self.assertTrue(motivo)

    def test_assinatura_desconhecida_recusa(self):
        self.docs[-1].pop("assinado")
        self.gravar()
        self.assertIsNone(JT.proposta(ORIGEM)[0])

    def test_citacao_do_sei_nao_casa_parte_de_numero_maior(self):
        (self.pasta / "documentos" / "009_Despacho_6062.txt").write_text(
            "Para juntada dos documentos anexos, ver protocolo 139578140.", encoding="utf-8")
        self.gravar()
        self.assertIsNone(JT.proposta(ORIGEM)[0])      # 3957814 dentro de 139578140 não é citação

    def test_documento_sem_acesso_fica_fora(self):
        self.docs[1]["tipo"] = "sem_acesso"
        self.gravar()
        self.assertNotIn("1030510", [x["sei"] for x in JT.proposta(ORIGEM)[0]["documentos"]])

    def test_destino_so_em_documento_cancelado_recusa(self):
        self.docs[3]["situacao_arvore"] = "cancelado"
        self.gravar()
        self.assertIsNone(JT.proposta(ORIGEM)[0])

    def test_etapas_retomam_so_o_despacho(self):
        self.gravar()
        chave = JT._chave(ORIGEM, "7611241", DESTINO)
        JT._gravar_etapa(chave, vinculo={"em": "x"})
        self.assertEqual(JT.proposta(ORIGEM)[0]["etapa"], "despacho")
        with patch.object(JT, "_minuta_da_juntada", return_value={"id": "m1", "texto": ""}):
            self.assertEqual(JT.proposta(ORIGEM)[0]["etapa"], "despacho")   # minuta sem texto: retoma
        with patch.object(JT, "_minuta_da_juntada", return_value={"id": "m1", "texto": "Despacho…"}):
            self.assertIsNone(JT.proposta(ORIGEM)[0])

    def test_instrucao_do_despacho_cita_so_os_escolhidos(self):
        self.gravar()
        p, _ = JT.proposta(ORIGEM)
        texto = JT.instrucao_despacho({**p, "selecionados": ["1030510"]}, "Cumprimento de Sentença")
        for trecho in (DESTINO, "1030510", "linkados", "Não diga que houve cópia"):
            self.assertIn(trecho, texto)
        self.assertNotIn("1030295", texto)


class Confirmacao(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(N, "chat_atual", return_value=7))
        self.enterContext(patch.object(US, "pode_juntar", return_value=True))
        self.enviar = self.enterContext(patch.object(N, "enviar"))
        self.enterContext(patch.object(N, "editar"))
        self.enterContext(patch.object(N, "identificacao_processo", return_value="processo"))   # recarrega o sei_resumo
        self.enterContext(patch.object(N, "evento"))
        self.thread = self.enterContext(patch.object(N, "em_thread"))
        self.enterContext(patch.object(N, "Painel"))
        self.gravar()

    def token(self, abrir=True):
        if abrir:
            JT.tratar_botao(f"ver:{R.so_digitos(ORIGEM)}")
        return next((self.pasta / "estado" / "_juntadas").glob("pendente_*.json")).stem.removeprefix("pendente_")

    def escolher(self, token, indice):
        JT.tratar_botao(f"sel:{token}:{indice}", msg_id=5)
        novo = self.token(abrir=False)
        self.assertNotEqual(novo, token)                 # cada escolha troca o token
        return novo

    def test_sem_escolha_nao_ha_ok_e_escolha_libera(self):
        token = self.token()
        botoes = str(self.enviar.call_args.kwargs["botoes"])
        self.assertNotIn("jtd:ok:", botoes)
        antigo, token = token, self.escolher(token, 1)
        JT.tratar_botao(f"ok:{antigo}")                  # botão de antes da escolha não confirma
        self.thread.assert_not_called()
        JT.tratar_botao(f"ok:{token}")
        s = self.thread.call_args.args[1]
        self.assertEqual(s["selecionados"], ["1030510"])
        self.assertEqual(s["destino"], DESTINO)

    def test_ok_e_de_uso_unico(self):
        token = self.escolher(self.token(), 0)
        JT.tratar_botao(f"ok:{token}")
        JT.tratar_botao(f"ok:{token}")
        self.assertEqual(self.thread.call_count, 1)

    def test_proposta_que_mudou_nao_executa(self):
        token = self.escolher(self.token(), 0)
        self.gravar({**self.juntada, "destino": "22.17.000004440-1"})
        (self.pasta / "documentos" / "007_Despacho_16.txt").write_text("processo 22.17.000004440-1", encoding="utf-8")
        JT.tratar_botao(f"ok:{token}")
        self.thread.assert_not_called()
        self.assertIn("mudou", self.enviar.call_args.args[0])

    def test_outro_chat_nao_usa_o_token(self):
        token = self.token()
        with patch.object(N, "chat_atual", return_value=8):
            JT.tratar_botao(f"ok:{token}")
        self.thread.assert_not_called()


class AprovacaoDoExecutor(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.pasta / "_juntadas").mkdir()
        self.enterContext(patch.object(sei_unidades, "ativa", return_value="DIRPPO"))
        self.enterContext(patch.object(sei_unidades, "estado", side_effect=lambda nome, *_: self.pasta / nome))
        self.enterContext(patch.object(JC, "ARQ", self.pasta / "chave"))

    def aprov(self, assinar=True, pasta=None, **mudar):
        dados = {"origem": ORIGEM, "destino": DESTINO, "unidade": "DIRPPO", "chat": 7, "token": "a" * 32,
                 "expira": (datetime.now() + timedelta(minutes=5)).isoformat()}
        assinatura = JC.assinar(dados) if assinar else "x"
        dados.update(mudar)
        arq = (pasta or self.pasta / "_juntadas") / f"aprovacao_{'a' * 32}.json"
        arq.write_text(json.dumps({**dados, "assinatura": assinatura}))
        return arq

    def test_aprovacao_valida_e_consumida(self):
        arq = self.aprov()
        self.assertEqual(SP._consumir_aprovacao(arq, ORIGEM, DESTINO), "")
        self.assertFalse(arq.exists())
        self.assertTrue(SP._consumir_aprovacao(arq, ORIGEM, DESTINO))          # segunda vez: não há aprovação

    def test_recusas(self):
        for nome, kw, args in (("sem assinatura", {"assinar": False}, (ORIGEM, DESTINO)),
                               ("destino trocado depois de assinar", {"destino": "22.17.000004440-1"}, (ORIGEM, "22.17.000004440-1")),
                               ("outro destino", {}, (ORIGEM, "22.17.000004440-1")),
                               ("outra unidade", {"unidade": "GEREST"}, (ORIGEM, DESTINO))):
            with self.subTest(nome):
                assinar = kw.pop("assinar", True)
                arq = self.aprov(assinar=assinar, **kw)
                self.assertTrue(SP._consumir_aprovacao(arq, *args))
                self.assertTrue(arq.exists())                                  # recusada: não apaga

    def test_copia_da_aprovacao_nao_vale_de_novo(self):
        arq = self.aprov()
        copia = arq.read_text()
        self.assertEqual(SP._consumir_aprovacao(arq, ORIGEM, DESTINO), "")
        arq.write_text(copia)
        self.assertIn("já foi usada", SP._consumir_aprovacao(arq, ORIGEM, DESTINO))

    def test_registro_de_usados_ilegivel_bloqueia(self):
        (self.pasta / "_juntadas" / "consumidos.json").write_text("{quebrado")
        self.assertIn("ilegível", SP._consumir_aprovacao(self.aprov(), ORIGEM, DESTINO))

    def test_usado_vencido_sai_do_registro(self):
        usados = self.pasta / "_juntadas" / "consumidos.json"
        usados.write_text(json.dumps({"velho": "2020-01-01T00:00:00"}))
        self.assertEqual(SP._consumir_aprovacao(self.aprov(), ORIGEM, DESTINO), "")
        self.assertEqual(list(json.loads(usados.read_text())), ["a" * 32])

    def test_total_anunciado_pelos_grupos(self):
        self.assertEqual(SP._total_anunciado(["Regularização Fundiária (1)", "Obras (2) "]), 3)
        self.assertEqual(SP._total_anunciado([]), 0)

    def test_token_do_nome_tem_que_ser_o_assinado(self):
        arq = self.aprov()
        outro = arq.with_name(f"aprovacao_{'b' * 32}.json")
        arq.rename(outro)
        self.assertIn("token trocado", SP._consumir_aprovacao(outro, ORIGEM, DESTINO))

    def test_fora_da_pasta_do_robo_nem_le_nem_apaga(self):
        fora = self.pasta / "outra"
        fora.mkdir()
        arq = self.aprov(pasta=fora)
        self.assertIn("fora da pasta", SP._consumir_aprovacao(arq, ORIGEM, DESTINO))
        self.assertTrue(arq.exists())

    def test_expirada(self):
        dados = {"origem": ORIGEM, "destino": DESTINO, "unidade": "DIRPPO", "chat": 7, "token": "a" * 32,
                 "expira": "2020-01-01T00:00:00"}
        arq = self.pasta / "_juntadas" / f"aprovacao_{'a' * 32}.json"
        arq.write_text(json.dumps({**dados, "assinatura": JC.assinar(dados)}))
        self.assertIn("expirou", SP._consumir_aprovacao(arq, ORIGEM, DESTINO))


class CampoPreservado(unittest.TestCase):
    def test_juntada_aplicada_volta_na_analise_nova(self):
        self.assertIn("juntada_aplicada", R.CAMPOS_DISTRIBUICAO)


@unittest.skipUnless(CAPTURA.exists(), "captura da tela fora deste Pi")
class TelaReal(unittest.TestCase):
    def test_seletores_usados_existem_na_tela_capturada(self):
        html = CAPTURA.read_text(encoding="utf-8")
        for seletor in ("frmProcedimentoListarRelacionamentos", 'id="txtProtocolo"', 'id="btnPesquisar"',
                        'id="sbmAdicionar"', 'id="hdnIdProtocolo"', 'id="txtIdentificacaoProtocolo"',
                        "id_procedimento=1211362"):
            self.assertIn(seletor, html)

    def test_arvore_tem_bloco_de_relacionados_e_anchor_com_id(self):
        import re
        arvore = CAPTURA.with_name("23180000003115_relacionar_frame1_ifrArvore.html").read_text(encoding="utf-8")
        self.assertIn('<div id="divRelacionados">', arvore)       # vazio, mas presente (Astra 17/12)
        self.assertRegex(arvore, r'id="anchor1211362"[^>]*href="[^"]*id_procedimento=1211362')
        self.assertRegex(arvore, r'id="anchorImg1211362"[^>]*href="#"')   # o 1º anchor não serve


if __name__ == "__main__":
    unittest.main()
