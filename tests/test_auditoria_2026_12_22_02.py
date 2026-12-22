import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot  # noqa: F401
import sei_resumo as S
from dados_analise import cartao
from jasei import analise as A, documentos as D, minutas as M

NUMERO = "26.18.000000001-1"
DIGITOS = A.so_digitos(NUMERO)
DECISAO = dict(conta="agy", fabricante="google", id_cli="neon")
MEDICAO = dict(situacao="CONFORME", encaminhamento="Prosseguir", valores=[], cronologia=[],
               signatarios=[], certidoes=[], art19=[], pecas_contrato=[], achados=[])


class Auditoria02(unittest.TestCase):
    def mock(self, obj, nome, **opcoes):
        return self.enterContext(patch.object(obj, nome, **opcoes))

    def setUp(self):
        self.enterContext(A.N.usar_tarefa(A.N.Tarefa()))
        self.p = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.dados = self.p / "dados.json"
        self.dados.write_text(json.dumps(dict(numero=NUMERO, documentos=[])))
        self.mock(A, "pasta_do_processo", return_value=self.p)
        self.mock(A.N, "evento")
        self.mock(A.N, "enviar")
        self.mock(A.US, "pode_ver_processo", return_value=True)

    def analisar(self):
        self.mock(A, "instrucao_de", return_value="pedido")
        return A.analisar_processo_agora(NUMERO, interativo=True, decisao_piloto=DECISAO)

    def test_01_releitura_restrita(self):
        self.dados.write_text('{"acesso_restrito":"Restrito"}')
        rodar = self.mock(A.AG, "rodar", return_value=(-3, "", None))
        self.assertFalse(self.analisar()[0])
        rodar.assert_not_called()

    def test_02_correcao_restrita(self):
        self.dados.write_text('{"acesso_restrito":"Restrito"}')
        global_ = self.p / "aprendizados.md"
        global_.write_text("anterior")
        self.mock(A, "ARQ_APRENDIZADOS", new=global_)
        self.mock(A.N, "registrar")
        A.salvar_correcao(DIGITOS, "contrato")
        self.assertIn("contrato", (self.p / "correcao.json").read_text())
        self.assertEqual(global_.read_text(), "anterior")

    def test_03_fonte_revogada(self):
        outro = "26.18.000000002-1"
        self.dados.write_text(json.dumps({"relacionados_sei": [{"processo": outro}]}))
        (self.p / "para_analise.txt").write_text("texto")
        destino = self.p / "relacionados_contexto.md"
        achar = self.mock(A, "achar_pasta_relacionada", return_value=self.p)
        self.mock(A, "executar_arquivos_avulsos", return_value={destino.name: outro + " contrato"})
        with A.piloto.decisao_simulada(conta="agy", modelo="neon"):
            A.preparar_contexto_relacionados(self.p)
        self.assertTrue(destino.exists())
        achar.return_value = None
        A.preparar_contexto_relacionados(self.p)
        self.assertFalse(destino.exists())

    def test_04_boletim_alterado(self):
        boletim = self.p / "para_analise.txt"
        boletim.write_text("850")
        parcial = self.p / A.MEDICAO_PARCIAL
        parcial.touch()
        arq = self.p / "medicao.json"
        self.mock(A, "arquivo_medicoes", return_value=self.p)
        self.mock(A.sei_unidades, "raiz", return_value=self.p)
        self.mock(A, "_confirmar_passada_medicao")
        self.mock(A.etapas, "encerrar")
        dados = dict(final=MEDICAO.copy(), conferido_em="hoje", assinatura_insumos=A._assinatura_medicao(self.p))
        A._publicar_medicao(NUMERO, arq, parcial, dados)
        mid = A._id_minuta_medicao(DIGITOS, A.ler_json(arq))
        self.assertTrue(A._medicao_para_minuta(NUMERO, DIGITOS, mid))
        boletim.write_text("750")
        self.assertIsNone(A._medicao_para_minuta(NUMERO, DIGITOS, mid))
        with self.assertRaises(ValueError):
            A._publicar_medicao(NUMERO, arq, parcial, dados)

    def test_05_conclusao_incompativel(self):
        for campos in (dict(itens=[{"situacao": "diverge"}]), dict(pendencias=["Corrigir"]),
                       dict(achados=[{"tipo": "Pendência"}])):
            with self.subTest(campos=campos):
                self.assertFalse(A.apta_para_minuta({**MEDICAO, "situacao": "CONFORME", **campos}))
        ressalva = {**MEDICAO, "situacao": "CONFORME COM RESSALVAS", "itens": [{"situacao": "diverge"}]}
        self.assertFalse(A.apta_para_minuta({**ressalva, "achados": []}))
        self.assertTrue(A.apta_para_minuta({**ressalva, "achados": [{"tipo": "Ressalva"}]}))

    def test_06_entrada_arquivada(self):
        area = self.p / "area"
        destino = area / A.AG._nome(NUMERO)
        destino.mkdir(parents=True)
        (destino / "analise.json").write_text(json.dumps(cartao()))
        (self.p / "calculos_entrada.json").write_text("{}")
        (self.p / "conferencia_calculos.json").write_text('{"pendencias":["antiga"]}')
        self.mock(A.AG, "rodar", return_value=(0, "", area))
        self.mock(A, "carimbar_modelo")
        self.assertEqual(self.analisar(), (True, ""))
        self.assertTrue((self.p / "calculos_entrada.anterior.json").exists())
        self.assertEqual(A.ler_json(self.p / "analise.json")["pendencias"], [])

    def test_07_hidden_booleano(self):
        html = '<p><span title="a>b" hidden>Não </span>autorizar.</p>'
        self.assertFalse(M.html_compativel("Não autorizar.", html))

    def test_08_falha_no_cartao(self):
        (self.p / "analise.json").write_text(json.dumps(cartao()))
        (self.p / "conferencia_calculos.json").write_text('{"pendencias":["nova"]}')
        self.mock(A.N, "_gravar_json_atomico", side_effect=OSError("disco"))
        self.assertIsNone(A.aplicar_calculos(NUMERO, pasta=self.p))

    def test_09_documento_editado(self):
        doc = dict(ordem=3, id="15", nome="Despacho", versao_texto="v1", arquivo="3.txt")
        reg = dict(numero=NUMERO, documentos=[doc])
        self.dados.write_text(json.dumps(reg))
        (self.p / "documentos").mkdir()
        (self.p / "documentos/3.txt").write_text("30 dias")
        self.mock(A, "executar_arquivos_avulsos", return_value={"003.json": '{"resumo":"Prazo antigo"}'})
        D._documento_avulso(self.p, NUMERO, 3, None, decisao=DECISAO)
        self.mock(S, "carregar", return_value=(self.p, reg, {}, None))
        self.assertIn("Prazo antigo", S.documento_cartao(NUMERO, 3)["texto"])
        doc["versao_texto"] = "v2"
        self.assertNotIn("Prazo antigo", S.documento_cartao(NUMERO, 3)["texto"])
        doc.update(id="16", versao_texto="v1")
        self.assertFalse(S.documento_cartao(NUMERO, 3)["tem_analise"])

    def test_10_correcao_ilegivel(self):
        arq = self.p / "correcao.json"
        arq.write_text("[")
        self.assertFalse(A.salvar_correcao_do_processo(DIGITOS, "nova", "Servidor"))
        self.assertEqual(arq.read_text(), "[")
        A.N.evento.assert_called_once()

    def test_11_indice_ausente_ou_antigo(self):
        self.mock(A.CM, "pasta_mais_recente", return_value=self.p)
        produtor = self.mock(A.CM.subprocess, "run")
        indice = self.p / "_sem_analise.txt"
        produtor.return_value.returncode = 0
        with self.assertRaises(OSError):
            A.contar_sem_analise()
        indice.write_text("# lista anterior\n1\n")
        produtor.return_value.returncode = 1
        with patch.object(A.N, "evento") as evento:
            self.assertEqual(A.contar_sem_analise(), 1)
        self.assertEqual(evento.call_args.args[0], "erro")
