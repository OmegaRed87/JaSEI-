"""Do pedido local ao recibo. Navegador, pessoas, dados e credenciais são fictícios."""
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import sei_preparar as P
import sei_unidades as U
from jasei import assinaturas as AS, minutas as MI, redacao as RD, usuarios as US

NUM = "26.18.000000001-1"
DIG = "26180000000011"
DOC = "12345678"
CHAT = 123
UNIDADE = "GEREST"


class Navegador(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.saida = self.base / "saida.json"
        self.enterContext(U.usar(UNIDADE))
        self.enterContext(patch.dict(os.environ, SEI_UNIDADE=UNIDADE))
        self.enterContext(patch.object(US, "nivel_de", return_value="admin"))
        self.acesso = self.enterContext(patch.object(US, "pode_ver_processo", return_value=True))
        self.enterContext(patch.object(P, "travar", return_value=True))
        self.enterContext(patch.object(P, "etapa"))
        self.enterContext(patch("builtins.print"))
        self.mock_async(P.asyncio, "sleep")
        self.pagina = MagicMock()
        self.pagina.context.pages = [self.pagina]
        self.pw = MagicMock()
        self.pw.__aenter__.return_value.chromium.connect_over_cdp = AsyncMock(return_value=Mock())
        self.enterContext(patch.object(P, "async_playwright", return_value=self.pw))
        self.mock_async(P, "pagina_sei", self.pagina)
        self.mock_async(P.sei_caixa, "entrar_na_unidade", 0)
        self.mock_async(P.sei_caixa, "voltar_para_padrao")
        self.mock_async(P, "diagnostico", "")
        self.mock_async(P, "voltar_controle")
        self.arvore = MagicMock()
        self.raiz = self.arvore.locator.return_value
        self.raiz.count = AsyncMock(return_value=1)
        self.raiz.inner_text = AsyncMock(return_value=NUM)
        self.mock_async(P, "abrir_processo", self.arvore)
        self.doc = {"id": "55", "texto": f"Despacho ({DOC})"}
        self.arquivos = self.mock_async(P.sei_caixa, "listar_documentos", ("123", [self.doc]))
        self.campos = self.mock_async(P, "achar_em_quadros")
        self.cliques = self.mock_async(P, "clicar")
        self.enterContext(patch.object(P, "clicar_para_gravar", self.cliques))
        self.procurar = self.mock_async(P, "procurar")

    def mock_async(self, obj, nome, retorno=None):
        return self.enterContext(patch.object(obj, nome, AsyncMock(return_value=retorno)))

    async def executar(self, acao, ref, entrada):
        with patch.object(P.sys, "stdin", io.StringIO(json.dumps(entrada))):
            codigo = await P.principal([acao, NUM, str(ref), str(self.saida)])
        r = json.loads(self.saida.read_text())
        self.assertEqual(r["ok"], codigo == 0)
        self.assertEqual(r["acao"], acao)
        self.assertEqual(self.saida.stat().st_mode & 0o777, 0o600)
        return r


class Criacao(Navegador):
    def setUp(self):
        super().setUp()
        self.arq = self.base / (DIG + "_1.json")
        self.m = {"id": self.arq.stem, "numero": NUM, "tipo_sei": "Despacho", "nivel_acesso": "Restrito",
                  "modo": "redigir", "texto": "Solicito a leitura do anexo."}
        MI.aprovar(self.m)
        self.entrada = {"token": MI.preparar_confirmacao(self.m, CHAT), "chat": CHAT}
        self.arq.write_text(json.dumps(self.m))
        self.editor = AsyncMock()
        self.editor.title.return_value = f"Despacho {DOC}"
        self.html = P.html_da_minuta(self.m, self.m["texto"], {})
        self.editor.evaluate.side_effect = ["ok", [{"html": self.html}], [{"html": self.html}]]
        self.mock_async(P, "documentos_da_arvore", {})
        self.arquivos.return_value = ("123", [])
        self.mock_async(P, "_arvore_externos", ("123", {"55": self.doc}))
        self.mock_async(P, "link_do_tipo", "tipo")
        self.nivel = self.mock_async(P, "marcar_nivel")
        self.mock_async(P, "pagina_do_editor", self.editor)
        self.salvar = self.mock_async(P, "salvar_editor", (True, "confirmado"))
        self.procurar.side_effect = lambda page, sels, *a: AsyncMock() if sels[0] == "#txtDescricao" else None
        self.campos.side_effect = lambda page, sels: sels[0]

    async def criar(self):
        return await self.executar("criar", self.arq, self.entrada)

    def cadastros(self):
        return sum(c.args[0] == "#btnSalvar" for c in self.cliques.await_args_list)

    async def test_unico_documento_com_texto_nivel_e_numero_conferidos(self):
        r = await self.criar()
        self.assertTrue(r["ok"], r.get("mensagem"))
        self.assertEqual(r["numero_sei"], DOC)
        self.assertEqual(self.editor.evaluate.await_count, 3)
        self.nivel.assert_awaited_once_with(self.pagina, "Restrito")
        self.assertEqual(MI.recuperar(self.arq, self.m.copy())["numero_sei"], DOC)
        self.assertFalse((await self.criar())["ok"])
        self.assertEqual(self.cadastros(), 1)
        self.salvar.assert_awaited_once()

    async def test_perda_de_acesso_imediatamente_antes_do_cadastro(self):
        self.acesso.side_effect = [True, False]
        r = await self.criar()
        self.assertFalse(r["ok"])
        self.assertNotIn("incerto", r)
        self.assertEqual(self.cadastros(), 0)
        self.assertNotIn("criacao_incerta", MI.recuperar(self.arq, self.m.copy()))

    async def test_editor_divergente_apos_salvar_nao_repete_a_criacao(self):
        self.editor.evaluate.side_effect = ["ok", [{"html": self.html}], [{"html": "<p>Outro texto</p>"}]]
        r = await self.criar()
        self.assertFalse(r["ok"])
        self.assertTrue(r["incerto"])
        self.assertTrue(MI.recuperar(self.arq, self.m.copy())["criacao_incerta"])
        self.assertFalse((await self.criar())["ok"])
        self.assertEqual(self.cadastros(), 1)

    async def test_perda_da_conexao_no_cadastro_deixa_recibo_pendente(self):
        async def clicar(botao):
            if botao == "#btnSalvar":
                raise ConnectionError
        self.cliques.side_effect = clicar
        self.assertTrue((await self.criar())["incerto"])
        self.assertFalse((await self.criar())["ok"])
        self.assertEqual(self.cadastros(), 1)
        self.salvar.assert_not_called()


class Assinatura(Navegador):
    def setUp(self):
        super().setUp()
        self.identidade = {"usuario": "m1234", "cargo": "", "orgao": "SEINFRA", "guardada": False}
        self.cadastro = self.enterContext(patch.object(RD, "_dados_assinante", return_value=self.identidade))
        self.enterContext(patch.object(US, "matricula_de", return_value="m1234"))
        self.enterContext(patch.object(US, "pode_assinar", return_value=True))
        self.mock_async(P, "abrir_documento")
        self.frame = Mock(url="https://exemplo.invalid/?id_documento=55")
        self.enterContext(patch.object(P.sei_caixa, "achar_frame", return_value=self.frame))
        self.ler = self.mock_async(P.sei_caixa, "avaliar", "Texto revisado.")
        self.contagem = self.mock_async(P, "contar_assinaturas")
        self.contagem.side_effect = [0, 0, 1]
        self.mock_async(P, "assinantes_no_documento", ["Pessoa"])
        self.sugestao = AsyncMock()
        self.sugestao.inner_text.return_value = "Pessoa (m1234)"
        self.mock_async(P, "sugestao_do_assinante", self.sugestao)
        self.oculto = AsyncMock()
        self.oculto.input_value.return_value = "123"
        self.mock_async(P, "campo_escondido", self.oculto)
        self.senha = AsyncMock()
        self.campos.side_effect = ["abrir", AsyncMock(), self.senha, "assinar"]

    async def assinar(self):
        r = await self.executar("previa-assinatura", DOC, {})
        self.assertTrue(r["ok"], r.get("mensagem"))
        p = AS.Previa(chat=CHAT, unidade=r["unidade"], processo=r["processo"], numsei=DOC,
                      id_documento=r["id_documento"], nome=r["documento"], texto=r["texto"],
                      coassinatura=r["coassinatura"], vence=int(time.time()) + 300, **self.identidade)
        pedido = dict(self.identidade, chat=CHAT, senha="senha-ficticia", confirmacao=p.confirmacao())
        resultado = await self.executar("assinar", DOC, pedido)
        self.assertNotIn("senha-ficticia", self.saida.read_text())
        return resultado

    def assinaturas(self):
        return sum(c.args[0] == "assinar" for c in self.cliques.await_args_list)

    async def test_previa_e_assinatura_rele_o_documento(self):
        r = await self.assinar()
        self.assertTrue(r["ok"], r.get("mensagem"))
        self.assertEqual(self.assinaturas(), 1)
        self.assertEqual(self.ler.await_count, 4)
        self.assertEqual(r["numsei"], DOC)

    async def test_outro_documento_ou_sem_identidade_na_previa(self):
        for url in ("https://exemplo.invalid/", "https://exemplo.invalid/?id_documento=56"):
            self.frame.url = url
            r = await self.executar("previa-assinatura", DOC, {})
            self.assertFalse(r["ok"])
        self.ler.assert_not_called()

    async def test_matricula_parecida_nao_recebe_senha(self):
        self.sugestao.inner_text.return_value = "Outra pessoa (m12345)"
        self.assertFalse((await self.assinar())["ok"])
        self.senha.fill.assert_not_called()
        self.assertEqual(self.assinaturas(), 0)

    async def test_troca_do_assinante_durante_preenchimento(self):
        self.oculto.input_value.side_effect = ["123", "456"]
        self.assertFalse((await self.assinar())["ok"])
        self.assertEqual(self.assinaturas(), 0)

    async def test_mudanca_do_cargo_durante_preenchimento(self):
        self.cadastro.side_effect = [self.identidade, {**self.identidade, "cargo": "Outro cargo"}]
        self.assertFalse((await self.assinar())["ok"])
        self.assertEqual(self.assinaturas(), 0)

    async def test_cargo_do_formulario_muda_antes_do_clique(self):
        self.identidade["cargo"] = "Gerente"
        cargo = AsyncMock()
        cargo.evaluate.side_effect = [["Gerente", "Diretor"], "Diretor"]
        self.procurar.side_effect = [None, cargo]
        self.assertFalse((await self.assinar())["ok"])
        self.assertEqual(self.assinaturas(), 0)

    async def test_orgao_do_formulario_muda_antes_do_clique(self):
        orgao = AsyncMock()
        orgao.evaluate.return_value = "Outro"
        self.procurar.side_effect = [orgao, None]
        self.assertFalse((await self.assinar())["ok"])
        self.assertEqual(self.assinaturas(), 0)

    async def test_cargo_parcial_ambiguo_ou_ausente_nao_libera_senha(self):
        self.identidade["cargo"] = "Gerente"
        with self.assertRaises(P.Parou):
            P.escolher_cargo(["Gerente A", "Gerente B"], "Gerente")
        self.assertEqual(P.escolher_cargo(["Gerente A", "Gerente"], "gerente"), "Gerente")
        self.assertFalse((await self.assinar())["ok"])
        self.senha.fill.assert_not_called()
        self.assertEqual(self.assinaturas(), 0)

    async def test_texto_mudou_no_ultimo_instante(self):
        self.ler.side_effect = ["Texto revisado.", "Texto revisado.", "Texto alterado."]
        self.assertFalse((await self.assinar())["ok"])
        self.assertEqual(self.assinaturas(), 0)
