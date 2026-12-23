import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import sei_caixa as C
import sei_preparar as P
import sei_unidades as U
from jasei import despacho_medicao as D


NUMERO = "26.18.000003136-0"
BASE = "25.18.000003075-0"
RELACIONADO = {"processo": BASE, "tipo": "Contratação", "especificacao": "Licenças"}


def medicao():
    return {
        "situacao": "PENDENTE DE SANEAMENTO",
        "medicao": "Medição Única – 01/09/2026",
        "numero_contrato": "070/2026",
        "processo_base": BASE,
        "contratada": "Empresa <X>",
        "valor_bruto": "R$ 850.680,00",
        "encaminhamento": "Restituição à gestão e à fiscalização.",
        "valores": [{"documento": "Boletim", "sei": "11705982", "valor": "850.680,00", "conferencia": "Confere"}],
        "cronologia": [], "signatarios": [], "certidoes": [], "art19": [], "pecas_contrato": [],
        "achados": [
            {"tipo": "Ressalva", "titulo": "FGTS", "sei": "11634670", "descricao": "Sem cobertura.",
             "providencia": "Juntar CRF.", "responsavel": "Contratada."},
            {"tipo": "Pendência", "titulo": "Declaração vencida", "sei": "SEI nº 11634397",
             "descricao": "Vencida na entrega.", "providencia": "Juntar declaração.", "responsavel": "Fiscal."},
        ],
    }


class HtmlMinutaTests(unittest.TestCase):
    def test_escolhe_html_e_preserva_atributos_e_matricula(self):
        docs = {"11634397": "123", "11634670": "456"}
        html = '<table data-id="11634397>11634670"><tr><td>11634397 e matr. 1234567</td></tr></table>'
        self.assertEqual(P.html_da_minuta({"html": html}, "Texto alternativo", docs),
                         P.html_do_texto("Texto alternativo", docs=docs))
        saida = P.html_da_minuta({"html": html}, "11634397 e matr. 1234567", docs)
        self.assertIn('<table data-id="11634397>11634670">', saida)
        self.assertIn('id="lnkSei123"', saida)
        self.assertNotIn('id="lnkSei456"', saida)
        self.assertIn("matr. 1234567", saida)
        self.assertEqual(P.link_sei(saida, docs), saida)
        self.assertEqual(P.html_da_minuta({}, "Texto alternativo", docs), P.html_do_texto("Texto alternativo", docs=docs))


class LinkProcessoTests(unittest.TestCase):
    def test_processo_citado_vira_link_e_partes_dele_nao(self):
        docs = {"23.18.000004264-1": "3720995", "4264": "9", "3535785": "77"}
        saida = P.link_sei("medições (23.18.000004264-1) e Despacho 216/2024 (3535785)", docs)
        self.assertIn('id="lnkSei3720995" style="text-indent:0;">23.18.000004264-1</a>', saida)
        self.assertIn('id="lnkSei77"', saida)
        self.assertNotIn('lnkSei9"', saida)


class ArvoreMinutaTests(unittest.IsolatedAsyncioTestCase):
    async def test_documentos_externos_exigem_a_arvore_correta(self):
        arvore = SimpleNamespace(evaluate=AsyncMock(return_value=[("123", BASE), ("456", "Contrato (11634397)")]))
        self.assertEqual(await P.documentos_da_arvore(arvore, BASE), {BASE: "123", "11634397": "456"})
        self.assertEqual(await P.documentos_da_arvore(arvore, NUMERO), {})


class RelacionadosTests(unittest.IsolatedAsyncioTestCase):
    async def test_parse_e_ausencia_do_quadro(self):
        itens = [{"processo": " 26.18.000000194-1 ", "tipo": " Requerimento (1)", "especificacao": "requerimento "},
                 None, {"processo": "inválido"}]
        self.assertEqual(C.parse_relacionados_sei(itens), [
            {"processo": "26.18.000000194-1", "tipo": "Requerimento", "especificacao": "requerimento"}])
        with patch.object(C, "avaliar", AsyncMock(side_effect=RuntimeError)):
            self.assertEqual(await C.ler_relacionados_sei(None), [])

    def test_secao_com_analise_resumo_e_sem_coleta(self):
        outro = dict(RELACIONADO, processo="26.18.000000194-1")
        reg = {"relacionados_sei": [RELACIONADO, outro]}
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta / "resumo.txt").write_text("Resumo local\n", encoding="utf-8")
            achar = lambda numero: pasta if numero == BASE else None
            self.assertIn("Resumo local", C.secao_relacionados_sei(reg, pasta, achar=achar))
            (pasta / "analise.json").write_text(json.dumps({"pedido": "Licenças", "provavel_resposta": "Encaminhar"}),
                                                encoding="utf-8")
            secao = C.secao_relacionados_sei(reg, pasta, achar=achar)
            self.assertIn("PROCESSOS RELACIONADOS NO SEI", secao)
            self.assertIn("Pedido: Licenças", secao)
            self.assertIn("Provável resposta: Encaminhar", secao)
            self.assertIn("não lido pelo robô", secao)


class DespachoTests(unittest.TestCase):
    def test_modelo_3136(self):
        corpo = D.corpo_html(NUMERO, medicao())
        self.assertEqual(corpo.count("<table "), 8)
        self.assertIn(f"<b>Processo-base:</b> {BASE}</p>", corpo)
        self.assertIn("<b>Contrato:</b> nº 070/2026, decorrente da Concorrência nº 1/2026</p>", D.corpo_html(
            NUMERO, {**medicao(), "modalidade_licitacao": "Concorrência nº 1/2026"}))
        self.assertIn('style="text-align:center; margin:0; text-indent:0"><b>2. Conferência dos valores</b>', corpo)
        self.assertIn('style="text-align:center">11705982', corpo)
        self.assertIn("<b>5.1. [Pendência] Declaração vencida</b> (11634397).", corpo)
        self.assertIn("5.2. [Ressalva] FGTS", corpo)
        self.assertIn("Empresa &lt;X&gt;", corpo)
        self.assertIn("Empresa <X>", D.texto_do_corpo(corpo))
        self.assertIn("Boletim | 11705982 | 850.680,00 | Confere", D.texto_do_corpo(corpo))

    def test_so_oferece_minuta_na_geraam(self):
        from jasei import analise as A

        with patch.object(A.US, "nivel_de", return_value="admin"):
            with U.usar("GERAAM"):
                botao = A.botao_minuta_medicao("26180000031360", medicao())
                self.assertTrue(botao["callback_data"].startswith("mds:26180000031360_"))
                self.assertIsNone(A.botao_minuta_medicao("26180000031360", {"resumo": "Antigo"}))
            with U.usar("GERCON"):
                self.assertIsNone(A.botao_minuta_medicao("26180000031360", medicao()))

    def test_grava_minuta_e_reaproveita_confirmacao(self):
        from jasei import analise as A

        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta / "medicao.json").write_text(json.dumps(medicao()), encoding="utf-8")
            mid = A._id_minuta_medicao("26180000031360", medicao())
            with U.usar("GERAAM"), patch.object(A, "pasta_do_processo", return_value=pasta), \
                    patch.object(A.RD, "ler_minuta", return_value=None), patch.object(A.US, "nome_de", return_value="Teste"), \
                    patch.object(A.RD, "gravar_minuta") as gravar, patch.object(A.RD, "mostrar_minuta") as mostrar:
                A.minuta_da_medicao(mid, 42)
            minuta = gravar.call_args.args[0]
            self.assertEqual(minuta["tipo"], "Despacho")
            self.assertEqual(minuta["processos_link"], [BASE])
            self.assertIn("<table ", minuta["html"])
            self.assertIn("5.1.", minuta["texto"])
            mostrar.assert_called_once_with(mid, 42)      # o texto antes do botão de criar


class ContextoTests(unittest.TestCase):
    def test_chama_so_se_faltar_ou_estiver_desatualizado(self):
        from jasei import analise as A

        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            local = pasta / "local"
            local.mkdir()
            (pasta / "dados.json").write_text(json.dumps({"relacionados_sei": [RELACIONADO]}), encoding="utf-8")
            (pasta / "para_analise.txt").write_text("Texto da coleta\n", encoding="utf-8")
            fonte = local / "resumo.txt"
            fonte.write_text("Resumo da contratação", encoding="utf-8")
            destino = pasta / "relacionados_contexto.md"

            def gerar(_numero, _instrucao, _tarefa, _entradas, _saidas, **kwargs):
                self.assertIn("Resumo da contratação", str(kwargs["insumos_json"]))
                self.assertEqual(kwargs["modelo_pedido"], "sonnet")
                return {destino.name: f"{BASE}\nResumo\nProvidências\n"}

            with patch.object(A.N, "BASE", Path(__file__).resolve().parents[1]), \
                    patch.object(A, "achar_pasta_relacionada", return_value=local), \
                    A.piloto.decisao_simulada(conta="conta1", modelo="sonnet"), \
                    patch.object(A, "executar_arquivos_avulsos", side_effect=gerar) as rodar:
                A.preparar_contexto_relacionados(pasta)
                self.assertEqual(rodar.call_count, 1)
                self.assertIn("relacionados_contexto.md", (pasta / "para_analise.txt").read_text(encoding="utf-8"))
                A.preparar_contexto_relacionados(pasta)
                self.assertEqual(rodar.call_count, 1)
                os.utime(destino, (1, 1))
                A.preparar_contexto_relacionados(pasta)
                self.assertEqual(rodar.call_count, 2)
                (local / "analise.json").write_text("{}", encoding="utf-8")
                os.utime(destino, (1, 1))
                A.preparar_contexto_relacionados(pasta)
                self.assertEqual(rodar.call_count, 2)
