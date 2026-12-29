"""História, visibilidade e arquivos internos com coletas fictícias."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_historia as H
import sei_resumo as R
import sei_unidades as U
import sei_visibilidade as V
from jasei import analise as AN, antigravity as AG, arquivos_servidor as AS, comandos as CM, nucleo as N
from jasei import processo_novo as PN, redacao as RD, roteador as RO, usuarios as US

A, B, C, X = (f"26.18.00000000{i}-{i}" for i in (1, 2, 3, 9))
D = R.so_digitos(A)


def gravar(arq, dados):
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(dados), encoding="utf-8")


class Historia(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(U, "BASE", Path(tmp)))
        self.enterContext(U.usar("GEREST"))
        self.enterContext(patch.object(V, "inspecionar_coletas", return_value=({R.so_digitos(X)}, set())))
        self.enterContext(patch.object(N, "identificacao_processo", side_effect=lambda n: n))
        self.pasta = self.coleta(A, "GEREST", data_chegada="20/12/2026 13:17",
                                 relacionados_sei=[{"processo": X}, {"processo": B}],
                                 atribuicao={"atribuido_a": "Ana Reis", "atribuido_desde": "21/12/2026"})
        self.analise = {"pedido": "Conferir <obra>", "documento_pedido": "Ofício 5/2026 (1000001), de 18/12/2026",
                        "relacionados": [{"processo": C}], "pendencias": ["Falta certidão", "Sigilo " + X],
                        "arquivos_necessarios": [{"caminho": r"\\srv\ponte\a&b.pdf", "motivo": "Conferir faixa"}]}
        gravar(self.pasta / "analise.json", self.analise)
        gravar(self.pasta / "servidor_arquivos.json", {"itens": [{"caminho": "ponte"}, {"caminho": X}]})
        gravar(U.estado("_cruzamento.json"), {"servidor": {A: [{"caminho": "ponte2"}]}})
        self.coleta(B, "GERCON", producao_unidade={"anteriores": [{"nome": "Nota 8 (1000002)", "assinado": True,
                     "situacao": "assinado por Beto Reis", "data": "22/12/2026"}]})
        self.coleta(C, "DIRPPO", data_chegada="01/01/2026")
        self.coleta(X, "GERAAM", atribuido_a="Nome Oculto", data_chegada="01/01/2026")
        with U.usar("GERCON"):
            gravar(R._arquivo_estado_processo(B), {"em_caixa": False, "saida": {
                "acao": "Enviado", "data": "23/12/2026", "usuario_nome": "Caio Reis", "documento": "Nota 8 (1000002)"}})

    def coleta(self, n, sigla, dia="2026-12-28", **dados):
        p = U.raiz(sigla) / "caixa" / dia / n.replace(".", "_")
        gravar(p / "dados.json", {"numero": n, **dados})
        return p

    def test_historia(self):
        caso = H.historia(D)
        self.assertEqual(set(caso["ligados"]), {B, C, X})
        self.assertEqual(caso["eventos"][0]["tipo"], "saida")
        self.assertEqual(caso["eventos"][1]["sei"], "1000002")
        self.assertEqual(caso["eventos"][1]["quem"], "Beto Reis")
        self.assertEqual(U.ativa(), "GEREST")
        self.assertIn("Nome Oculto", H.texto(A))
        html = H.texto(D, pode_ver=lambda n: n != X)
        for trecho in ("&lt;obra&gt;", "Pedido", "Ana Reis", "DIRPPO", "ponte2", "Preciso deste arquivo", "a&amp;b.pdf"):
            self.assertIn(trecho, html)
        ia = H.para_ia(A)
        self.assertTrue(ia.startswith(H.CABECALHO))
        self.assertTrue(ia.endswith(H.REGRA))
        for t in (ia, html):
            for segredo in (X, "Nome Oculto", "Sigilo"):
                self.assertNotIn(segredo, t)
            self.assertIn("Nota 8 (1000002) · " + B, t)
        self.assertEqual(H.historia(A, pode_ver=lambda _: False), {})
        self.assertEqual(H.para_ia("26.18.000000000-0"), "")

    def test_limites(self):
        auto = [{"processo": f"26.18.0000000{i}-1", "tipo": "mesmo caso", "pontos": 100 - i} for i in range(10, 25)]
        gravar(R.caixa_dir() / "_relacionados.json", {A: [dict(auto[0], tipo="mesmo local"), *auto[1:]]})
        self.coleta(B, "GERCON", producao_unidade={"atual": [
            {"data": "12/12/2026", "nome": f"Nota {i} (1234567)", "assinado": True} for i in range(200)]})
        ligados = H.historia(D)["ligados"]
        self.assertEqual(len(ligados), 8)
        self.assertIn(auto[1]["processo"], ligados)
        self.assertNotIn(auto[0]["processo"], ligados)
        for t, limite in ((H.para_ia(A), 3500), (H.texto(D), 3800)):
            self.assertLessEqual(len(t), limite)
            self.assertIn("e mais", t)

    def test_arquivo_e_coleta_seguinte(self):
        antes = RD._versao_evidencias(self.pasta)
        with patch.object(AS, "_extrair", return_value="conteúdo"):
            AS.guardar(D, "../../a.PDF", b"pdf")
        self.assertNotEqual(antes, RD._versao_evidencias(self.pasta))
        self.assertEqual((self.pasta / "arquivos_servidor/a.pdf").read_bytes(), b"pdf")
        self.assertEqual((U.estado("arquivos_servidor") / D / "a.txt").read_text(), "conteúdo")
        outra = self.coleta(A, "GEREST", "2026-12-29")
        versao = RD._versao_evidencias(outra)
        with patch.object(AN, "acesso_processo_avulso", return_value=True):
            entradas = AN.entradas_processo_avulso(A, outra)
        self.assertEqual(versao, RD._versao_evidencias(outra))
        self.assertIn((outra / "arquivos_servidor", Path("processo/arquivos_servidor")), entradas)
        self.assertEqual((outra / "arquivos_servidor/a.txt").read_text(), "conteúdo")
        AS.guardar(D, "a.txt", b"outra")
        self.assertEqual((outra / "arquivos_servidor/a_2.txt").read_bytes(), b"outra")

    def test_recusas(self):
        for nome, dados in (("a.exe", b"x"), ("a.txt", X.encode()), ("a.pdf", bytes(20 * 1048576 + 1))):
            with self.assertRaises(ValueError):
                AS.guardar(D, nome, dados)
        with patch.object(US, "nivel_de", return_value="servidor"), patch.object(PN, "baixar_do_telegram") as baixar:
            AS.receber({"document": {"file_id": "1", "file_name": "a.pdf"}}, D)
            baixar.assert_not_called()
        (self.pasta / "arquivos_servidor").symlink_to(self.pasta)
        with self.assertRaises(ValueError):
            AS.guardar(D, "a.txt", b"texto")

    def test_cartao(self):
        c = R.cartao_processo(A)
        self.assertIn("Preciso deste arquivo", c["texto"])
        with patch.object(US, "sem_caixa", return_value=False), patch.object(CM, "minuta_com_justificativas", return_value=""):
            for nivel in ("admin", "servidor", "observador"):
                with patch.object(US, "nivel_de", return_value=nivel):
                    teclado = CM.botoes_processo(D, True, pede_arquivo=c["pede_arquivo"])
                    acoes = [b["callback_data"] for l in teclado["inline_keyboard"] for b in l]
                    self.assertIn(f"hc:{D}:GEREST", acoes)
                    self.assertEqual(f"ha:{D}:GEREST" in acoes, nivel == "admin")

    def test_roteador_e_envio_na_caixa_da_pergunta(self):
        chat = N.CHAT_ID
        enviar = self.enterContext(patch.object(N, "enviar"))
        self.enterContext(patch.object(N, "ESPERAS", {}))
        self.enterContext(patch.object(N, "em_thread", side_effect=lambda f, *args: f(*args)))
        self.enterContext(patch.object(N, "api"))
        self.enterContext(patch.object(N, "registrar"))
        self.enterContext(patch.object(RO.RT, "avisar_rotina_em_curso"))
        self.enterContext(patch.object(RO.MN, "garantir_teclado"))
        self.enterContext(patch.object(US, "nivel_de", return_value="admin"))
        self.enterContext(patch.object(US, "pode_ver_processo", return_value=True))
        self.enterContext(patch.object(PN, "baixar_do_telegram", return_value=b"arquivo"))
        msg = {"chat": {"id": chat}}
        RO.tratar_botao({"id": "0", "message": msg, "data": "hc:" + D})
        self.assertIn("pc:" + D, str(enviar.call_args))
        self.assertIn("ha:" + D, str(enviar.call_args))
        RO.tratar_botao({"id": "0", "message": msg, "data": "ha:" + D})
        self.assertEqual(N.ESPERAS[chat]["unidade"], "GEREST")
        with U.usar("GERCON"):
            RO.tratar({**msg, "document": {"file_id": "1", "file_name": "planilha.txt"}})
            self.assertFalse(U.estado("arquivos_servidor").exists())
        self.assertIn("anl:" + D, str(enviar.call_args))
        self.assertNotIn(chat, N.ESPERAS)
        self.assertEqual((U.estado("arquivos_servidor") / D / "planilha.txt").read_bytes(), b"arquivo")

    def test_cartao_antigo_volta_para_a_caixa_dele(self):
        trocas, ativas = [], []
        with patch.object(N, "enviar"), patch.object(N, "api"), patch.object(RO.RT, "avisar_rotina_em_curso"), \
                patch.object(US, "nivel_de", return_value="admin"), patch.object(US, "unidades_do_chat", return_value=["GEREST", "GERCON"]), \
                patch.object(RO.MN, "ativar_caixa", trocas.append), patch.object(AS, "pedir", lambda d: ativas.append((U.ativa(), d))):
            RO.tratar_botao({"id": "0", "message": {"chat": {"id": N.CHAT_ID}}, "data": f"ha:{D}:GERCON"})
            RO.tratar_botao({"id": "0", "message": {"chat": {"id": N.CHAT_ID}}, "data": f"ha:{D}:GEREST"})
        self.assertEqual((trocas, ativas), (["GERCON"], [("GERCON", D), ("GEREST", D)]))

    def test_reinicio_espera_o_arquivo_ser_guardado(self):
        with patch.object(AS, "_receber", lambda *_: self.assertEqual(len(AS.RECEBENDO), 1)):
            AS.receber({}, D)
        self.assertFalse(AS.RECEBENDO)

    def test_instrucoes(self):
        self.enterContext(patch.object(R, "gerar_mapa"))
        self.enterContext(patch.object(AN, "preparar_cad", return_value=""))
        self.enterContext(patch.object(AN, "_rodar_preparo")).return_value.stdout = ""
        self.enterContext(patch.object(AN.RT, "_documentos_da_pasta", return_value=({}, [])))
        self.enterContext(patch.object(AN, "instrucao_relacionados", return_value=""))
        with patch.object(H, "para_ia", return_value="História fictícia") as montar:
            AN.instrucao_de("triar-processo.md", A, self.pasta)
            montar.assert_not_called()
            for modo in ("analisar-processo.md", "analisar-minucioso.md"):
                t = AN.instrucao_de(modo, A, self.pasta, por_etapas=True)
                self.assertEqual(t.count("História fictícia"), 1)
        with patch.object(H, "para_ia", side_effect=ValueError("teste")):
            self.assertTrue(AN.instrucao_de("analisar-processo.md", A, self.pasta))

    def test_planilha_pelo_extrator_da_coleta(self):
        from io import BytesIO
        from openpyxl import Workbook

        arquivo = BytesIO()
        planilha = Workbook()
        planilha.active.append(["Largura", 15])
        planilha.save(arquivo)
        planilha.close()
        self.assertTrue(AS.guardar(D, "medidas.xlsx", arquivo.getvalue()))
        self.assertIn("Largura | 15", (self.pasta / "arquivos_servidor/medidas.txt").read_text())

    def test_documento_cancelado_e_minuta(self):
        self.coleta(A, "GEREST", producao_unidade={"atual": [
            {"data": "28/12/2026", "nome": "Parecer 5 (1234567)", "cancelado": True},
            {"data": "27/12/2026", "nome": "Nota 3 (1234568)", "assinado": False}]})
        ia = H.para_ia(A)
        self.assertNotIn("1234567", ia)
        self.assertIn("sem assinatura", ia)
        self.assertNotIn("1234568", next(l for l in ia.splitlines() if "já foi feito" in l))

    def test_recorte_com_mapa_e_arquivos(self):
        outra = self.coleta(X, "GEREST")
        (outra / "resumo.txt").write_text("Nome Oculto")
        mapa = R.caixa_dir() / "_mapa.tsv"
        mapa.write_text(f"Processo\n{X}\tNome Oculto\n{B}\tNota\n")
        AS.guardar(D, "obra.txt", b"texto")
        self.enterContext(patch.object(AG, "AREAS", U.BASE / "areas"))
        self.enterContext(patch.object(N, "evento"))
        self.enterContext(patch.object(N, "modulo_resumo", return_value=R))
        self.enterContext(patch.object(R, "gerar_mapa", return_value=mapa))
        self.enterContext(patch.object(R, "pastas_da_caixa", return_value=[self.pasta, outra]))
        area = AG.preparar_area(A, self.pasta, "analisar-processo.md", "GEREST")
        self.assertFalse(list((area / "caixa").rglob("resumo.txt")))
        self.assertEqual((area / "caixa/_mapa.tsv").read_text(), f"Processo\n{B}\tNota\n")
        self.assertTrue((area / self.pasta.name / "arquivos_servidor/obra.txt").is_file())
        triagem = AG.preparar_area(A, self.pasta, "triar-processo.md", "GEREST")
        self.assertFalse(list(triagem.rglob("obra.txt")))
