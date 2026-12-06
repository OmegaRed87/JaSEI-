import json
import shutil
import socket
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

import sei_painel_dados as painel
import sei_planilha as planilha
import sei_relatorio_diario as diario
import sei_resumo as resumo
import sei_unidades as unidades
from jasei import analise, mensagem_do_dia, nucleo, pergunte, relatorios, usuarios


NUMERO = "26.18.000000001-1"
INICIO = datetime(2026, 11, 26, 20)
FIM = datetime(2026, 11, 27, 20)
DONO, ADMIN, GERENTE, DIRETOR = 101, 102, 103, 104
PRIVADO = "Pessoa Exclusiva"
OCORRENCIA = {"servidor": PRIVADO, "como": "Responde pela fiscalização.",
              "documento": "Despacho 7 (SEI 12345678)", "matricula": "9988776"}


class ServidoresDonoTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(socket.socket, "connect", side_effect=AssertionError("Rede proibida")))
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(unidades, "raiz", return_value=self.base))
        self.enterContext(unidades.usar("GEREST"))
        self.enterContext(patch.object(nucleo, "CHAT_ID", DONO))
        self.enterContext(patch.object(nucleo, "BOT_NOME", "bot_teste"))
        self.enterContext(patch.object(usuarios, "ARQ_USUARIOS", self.base / "usuarios.json"))
        self.cadastro = {"usuarios": {
            str(ADMIN): {"nome": "Outro administrador", "nivel": "admin"},
            str(GERENTE): {"nome": "Ana Silva", "nivel": "gerente", "lotacao": "GEREST"},
            str(DIRETOR): {"nome": "Ana Silva", "nivel": "diretor", "lotacao": "DIRPPO", "chefia": ["GEREST"]},
        }}
        usuarios.gravar_usuarios(self.cadastro)
        self.pasta = self.base / "caixa" / "2026-11-27" / NUMERO
        self.pasta.mkdir(parents=True)
        (self.pasta.parent / "_indice.tsv").write_text("Processo\n", encoding="utf-8")
        self.gravar(self.pasta / "dados.json", {"numero": NUMERO, "especificacao": "Assunto público"})
        self.analise = {"analisado_em": "2026-11-27 10:00", "profundidade": "triagem", "prioridade": "alta",
                        "pedido": "Pedido público", "servidores_afetados": [OCORRENCIA]}
        self.gravar(self.pasta / "analise.json", self.analise)

    def gravar(self, arquivo, dados):
        arquivo.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")

    def dados_diario(self):
        return {
            "ini": INICIO, "fim": FIM, "ini_v": {"de": 1}, "fim_v": {"de": 1},
            "dias": [FIM.date()], "gerado": FIM, "nomes": {}, "aviso_coleta": "",
            "respostas": dict.fromkeys(("correta", "ressalvas", "incorreta", "nao_revisada"), 0),
            "chegadas": [], "saidas": [], "sobrestados": [], "retomados": [],
            "termos": [], "ausentes": [], "por_servidor": {}, "totais": {}, "atribuicoes": {},
        }

    def test_genero_no_cabecalho_para_os_tres_niveis(self):
        for genero, rotulos in (
            ("f", ("Servidora", "Diretora", "Gerente")),
            ("m", ("Servidor", "Diretor", "Gerente")),
            (None, ("Servidor(a)", "Diretor(a)", "Gerente")),
        ):
            for nivel, rotulo in zip(("servidor", "diretor", "gerente"), rotulos):
                with self.subTest(genero=genero, nivel=nivel):
                    cadastro = {"nome": "Ana Silva", "nivel": nivel, "lotacao": "GEREST"}
                    if genero:
                        cadastro["genero"] = genero
                    self.cadastro["usuarios"][str(GERENTE)] = cadastro
                    usuarios.gravar_usuarios(self.cadastro)
                    mensagem = mensagem_do_dia.cabecalho(GERENTE, nivel, ("GEREST",))
                    self.assertEqual(mensagem.splitlines()[1].split()[0], rotulo)

    def test_admin_altera_e_limpa_genero_no_cadastro(self):
        with patch.object(nucleo, "editar") as editar:
            usuarios.cmd_usuarios(1, detalhe=str(GERENTE), grupo="dados")
            teclado = editar.call_args.kwargs["botoes"]["inline_keyboard"]
            botoes = {b["callback_data"]: b["text"] for linha in teclado for b in linha}
            self.assertEqual(botoes[f"ug:{GERENTE}:f"], "Feminino")
            self.assertEqual(botoes[f"ug:{GERENTE}:m"], "Masculino")
            self.assertEqual(botoes[f"ug:{GERENTE}:-"], "✅ Não informado")
        with patch.object(usuarios, "cmd_usuarios") as tela:
            for escolha, esperado in (("f", "f"), ("m", "m"), ("-", None)):
                usuarios.tratar_botao_admin("ug", f"{GERENTE}:{escolha}", 1)
                registro = usuarios.ler_usuarios()["usuarios"][str(GERENTE)]
                self.assertEqual(registro.get("genero"), esperado)
                self.assertEqual(registro["lotacao"], "GEREST")
            self.assertNotIn("genero", registro)
            tela.assert_called_with(1, detalhe=str(GERENTE), grupo="dados", aviso="✅ Gênero: não informado")
        self.assertIn("ug:", usuarios.BOTOES_ADMIN)

    def test_leitura_da_janela_e_dados_pessoais(self):
        anterior = self.pasta.parent.parent / "2026-11-20" / NUMERO
        anterior.mkdir(parents=True)
        self.gravar(anterior / "analise.json", self.analise)
        self.gravar(self.pasta / "analise.json", {**self.analise, "servidores_afetados": [
            OCORRENCIA, {"servidor": "Nome com CPF 123.456.789-10", "como": "Férias", "documento": "Ofício"},
            {"servidor": "Nome", "como": "contato nome@dominio.test", "documento": "Ofício"},
        ]})
        self.assertEqual(diario.servidores_na_janela(INICIO, FIM), [
            (NUMERO, "SEINFRA/GEREST", [(PRIVADO, OCORRENCIA["como"], OCORRENCIA["documento"])])])
        self.assertEqual(diario.servidores_na_janela(INICIO, datetime(2026, 11, 27, 10)), [])

    def test_gravacao_da_analise_remove_dados_pessoais_extras(self):
        arquivo = self.pasta / "analise.json"
        item_invalido = {**OCORRENCIA, "como": "CPF 123.456.789-10"}
        self.gravar(arquivo, {**self.analise, "servidores_afetados": [OCORRENCIA, item_invalido]})
        with patch.object(analise.R, "avisar_pessoal_da_analise"), patch.object(analise, "aprender_exigencias"):
            analise.carimbar_arquivo(arquivo, profunda=False)
        dados = json.loads(arquivo.read_text())
        esperado = {k: v for k, v in OCORRENCIA.items() if k != "matricula"}
        self.assertEqual(dados["servidores_afetados"], [esperado])

    def test_entrega_texto_e_pdf_somente_ao_dono(self):
        textos, pdfs = {}, {}
        caminho_modelo = Path(__file__).resolve().parents[1] / "modelos" / "relatorio_gerest.tex"

        def compilar(tex, destino):
            destino.write_text(tex, encoding="utf-8")
            return True, ""

        def enviar(texto, *, chat, **_):
            textos.setdefault(chat, []).append(texto)
            return True

        def enviar_pdf(chat, arquivo, legenda):
            pdfs[chat] = arquivo.read_text(encoding="utf-8")
            return True

        def filtro(numero):
            return bool(numero)

        filtro.visiveis = {resumo.so_digitos(NUMERO)}

        with (
            patch.object(relatorios, "ler_relatorio_diario", return_value={}),
            patch.object(relatorios, "modulo_relatorio_diario", return_value=diario),
            patch.object(relatorios, "enviar_gestao_tokens"),
            patch.object(relatorios, "pode_entregar_relatorio", return_value=True),
            patch.object(usuarios, "filtro_exportacao", side_effect=lambda chat: None if chat in (DONO, ADMIN) else filtro),
            patch.object(nucleo, "evento"),
            patch.object(nucleo, "modulo_resumo", return_value=resumo),
            patch.object(resumo, "alerta_prazos", return_value=""),
            patch.object(nucleo, "enviar", side_effect=enviar),
            patch.object(relatorios, "enviar_pdf", side_effect=enviar_pdf),
            patch.object(diario, "janela", return_value=({"corte": INICIO}, {"corte": FIM})),
            patch.object(diario, "dados", return_value=self.dados_diario()),
            patch.object(diario.S, "MODELO_LATEX", caminho_modelo),
            patch.object(diario.S, "compilar", side_effect=compilar),
        ):
            self.assertEqual(usuarios.nivel_de(ADMIN), "admin")
            self.assertTrue(relatorios.gerar_e_enviar_relatorio_diario([DONO, ADMIN, GERENTE, DIRETOR]))
        self.assertEqual(set(pdfs), {DONO, ADMIN, GERENTE, DIRETOR})
        for chat in pdfs:
            html = "\n".join(textos[chat])
            for saida in (html, pdfs[chat]):
                self.assertEqual(diario.TITULO_SERVIDORES in saida, chat == DONO)
                self.assertEqual(PRIVADO in saida, chat == DONO)
                self.assertNotIn("9988776", saida)
            if chat == DONO:
                self.assertIn("👤 <b>Servidores (só para você)</b>", html)
                self.assertIn('start=p_26180000000011"><b>26.18.000000001-1</b></a>', html)
                self.assertIn(r"\href{https://t.me/bot_teste?start=p_26180000000011}", pdfs[chat])
        self.assertNotIn(PRIVADO, next((self.base / "relatorios").rglob("*.tex")).read_text())

    @unittest.skipUnless(shutil.which("pdflatex"), "pdflatex indisponível")
    def test_pdf_do_dono_compila_com_link(self):
        modelos = Path(__file__).resolve().parents[1] / "modelos"
        janela = ({"corte": INICIO}, {"corte": FIM})
        with (
            patch.object(diario, "janela", return_value=janela),
            patch.object(diario, "dados", return_value=self.dados_diario()),
            patch.object(diario.S, "MODELO_LATEX", modelos / "relatorio_gerest.tex"),
            patch.object(diario.S, "MARCA", modelos / "marca_prefeitura.png"),
        ):
            _, _, pdf = diario.gerar(destinatario=DONO, diretorio=self.base)
        self.assertIsNotNone(pdf)
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))

    def test_interruptor_e_janela_sem_ocorrencias(self):
        janela = ({"corte": INICIO}, {"corte": FIM})
        with patch.object(diario, "janela", return_value=janela), patch.object(diario, "dados", return_value=self.dados_diario()):
            with patch.object(nucleo, "SERVIDORES_DONO_ATIVO", False), patch.object(diario, "servidores_na_janela") as ler:
                msgs, _, _ = diario.gerar(pdf=False, destinatario=DONO)
                ler.assert_not_called()
            self.assertNotIn(diario.TITULO_SERVIDORES, "\n".join(texto for texto, _ in msgs))
            (self.pasta / "analise.json").unlink()
            msgs, _, _ = diario.gerar(pdf=False, destinatario=DONO)
            self.assertNotIn(diario.TITULO_SERVIDORES, "\n".join(texto for texto, _ in msgs))

    def test_campo_privado_fora_do_cartao_pergunte_planilha_e_painel(self):
        self.gravar(self.pasta / "analise_anterior.json", self.analise)
        cartao = resumo.cartao_processo(NUMERO)
        self.assertTrue(cartao["tem_analise"])
        self.assertIn("Pedido público", cartao["texto"])
        self.assertNotIn(PRIVADO, cartao["texto"])

        consulta = self.base / "consulta"
        pergunte._preparar_caixa(consulta, {resumo.so_digitos(NUMERO): self.pasta}, set())
        for nome in ("analise.json", "analise_anterior.json"):
            copia = (consulta / self.pasta.parent.name / NUMERO / nome).read_text()
            self.assertIn("Pedido público", copia)
            self.assertNotIn(PRIVADO, copia)
            self.assertNotIn("servidores_afetados", copia)
            self.assertIn(PRIVADO, (self.pasta / nome).read_text())

        with patch("sei_busca.carregar_indice", return_value={}), patch("sei_busca.atualizar_indice", return_value={}):
            self.assertEqual(planilha.main(argv=[], diretorio=self.base, pode_ver=bool), 0)
        wb = load_workbook(next(self.base.glob("*.xlsx")))
        celulas = repr([list(aba.values) for aba in wb])
        wb.close()
        self.assertIn("Pedido público", celulas)
        self.assertNotIn(PRIVADO, celulas)

        with patch.object(painel, "_serie", return_value=[]), patch.object(painel, "_afastamentos", return_value=[]):
            dados = painel.unidade("GEREST", True, agora=FIM)
        self.assertEqual(dados["prioritarios"][0]["processo"], NUMERO)
        self.assertNotIn(PRIVADO, str(dados))


if __name__ == "__main__":
    unittest.main()
