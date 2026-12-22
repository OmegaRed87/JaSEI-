import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

import openpyxl
import pymupdf
import sei_preparar as P
import sei_unidades
from jasei import resolucao as R, resolucao_bot as B, resolucao_arquivos as A

NUM = "26.18.000000001-1"
OUTRO = "26.18.000000002-2"
FED = "202610892001417"
ITEM = R.Item(NUM, "Inicial", "2026-12-14", "2026-12-20", "Recebidos", "=2+2", R.ABERTO,
              R.GRUPOS[0], "Conferir o projeto.", "SEINFRA/BRT", "Despacho 1 (12345678)",
              alerta="Validar minuta sem assinatura.", minuta=True)


class Resolucao(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raiz = Path(tmp.name)
        self.estado = self.raiz / "estado"
        self.estado.mkdir()

    def foto(self, dia, *nums):
        lista = dict(em=f"2026-12-{dia}T09:00", ordem=[dict(numero=n) for n in nums])
        R.registrar(self.estado, lista)
        (self.estado / "_ordem_conferida.json").write_text(json.dumps(lista))

    def test_retorno_adicional_ausencia_e_filtro(self):
        self.foto(14, NUM, OUTRO)
        self.foto(15, FED)
        self.foto(16, OUTRO)
        arq = self.estado / (NUM.replace(".", "_") + ".json")
        arq.write_text(json.dumps(dict(numero=NUM, em_caixa=False, saida=dict(
            acao="Enviado para SEINFRA/GEREST", data="14/12/2026 10:00"))))
        r = R.levantar(self.raiz, "DIRPPO", 7)
        self.assertEqual([x[1] for x in r.resumo()[:8]], [2, 1, 3, 1, 0, 1, 1, 1])
        self.assertEqual([i.numero for i in r.pauta], [OUTRO])
        self.assertEqual(r.itens[0].destino_real, "SEINFRA/GEREST")
        self.assertEqual(len(R.levantar(self.raiz, "DIRPPO", 7, lambda n: n != NUM).itens), 2)
        self.assertEqual(len(R.levantar(self.raiz, "DIRPPO", 0).itens), 1)
        self.foto(17, NUM, OUTRO, FED)
        self.assertEqual(len(R.levantar(self.raiz, "DIRPPO", 7).pauta), 3)

    def test_saida_antiga_ou_inconclusiva(self):
        for data, acao in [("11/12/2026 11:00", "Concluído"), ("15/12/2026 10:00", "Fora da caixa da unidade")]:
            self.assertFalse(R.saida(dict(em_caixa=False, saida=dict(data=data, acao=acao)),
                                     "2026-12-14T12:00", "2026-12-20T21:00"))

    def test_triagem_e_minuta(self):
        d = dict(sigla="SEINFRA/DIRPPO", nome=ITEM.documento, situacao_arvore="normal",
                 assinado_arvore=False, arquivo="minuta.txt")
        pasta = self.raiz / "documentos"
        pasta.mkdir()
        for dest, grupo in [("GEREST", 3), ("BRT", 0)]:
            (pasta / d["arquivo"]).write_text(f"DESPACHO Nº 1/2026 À SEINFRA/{dest}, Conferir o projeto.")
            info = R.triagem(dict(documentos=[d]), {}, d["sigla"], {"SEINFRA/GEREST"}, self.raiz)
            self.assertEqual(info["grupo"], R.GRUPOS[grupo])
            self.assertEqual(info["proposta"], ITEM.proposta)
        self.assertEqual(R.triagem(dict(documentos=[d, {}]), {}, d["sigla"], set(), self.raiz)["grupo"], R.GRUPOS[2])
        self.assertEqual(R.triagem({}, dict(classificacao="Ciência / arquivamento", provavel_resposta="Dar ciência"),
                                    d["sigla"], set(), self.raiz)["grupo"], R.GRUPOS[1])

    def test_data_da_minuta_e_lacuna(self):
        pasta = self.raiz / "documentos"
        pasta.mkdir()
        d = dict(sigla="SEINFRA/DIRPPO", nome=ITEM.documento, situacao_arvore="normal",
                 assinado_arvore=False, arquivo="minuta.txt")
        for final in ("", " [DONO]"):
            (pasta / d["arquivo"]).write_text("DESPACHO Nº 1/2026 À SEINFRA/BRT, Responder até 21/12/2026." + final)
            info = R.triagem(dict(documentos=[d]), {}, d["sigla"], set(), self.raiz)
            self.assertEqual(info["prazo_minuta"], "2026-12-21")
            self.assertEqual(info["grupo"], R.GRUPOS[2 if final else 0])

    def test_redacao_individual_nao_automatica(self):
        r = R.Rodada("DIRPPO", ITEM.primeira, ITEM.ultima, [replace(ITEM, documento="", minuta=False)])
        with sei_unidades.usar("DIRPPO"), patch.object(B, "N") as n, patch.object(B, "ler", return_value={"em": r.fim}), patch.object(
                B.US, "pode_ver_processo", return_value=True), patch("jasei.redacao.nova_minuta") as criar, patch(
                "jasei.redacao.pedir_orientacao") as orientar:
            n.CHAT_ID = n.chat_atual.return_value = 22
            with patch.dict(B._SESSOES, {22: ("abc", "DIRPPO", float("inf"), r, {})}):
                B.tratar("redigir:abc:0")
                B.tratar("redigir:abc:0")
            criar.assert_called_once_with("26180000000011", "Despacho", "redigir")
            orientar.assert_called_once_with(criar.return_value)

    def test_arquivos(self):
        r = R.Rodada("DIRPPO", ITEM.primeira, ITEM.ultima, [ITEM, replace(ITEM, numero=FED)])
        A.planilha(r, self.raiz / "r.xlsx")
        w = openpyxl.load_workbook(self.raiz / "r.xlsx")
        self.assertEqual(w["Reunião"]["H1"].value, "Decisão")
        self.assertEqual(w["Reunião"]["C2"].data_type, "s")
        self.assertEqual(w["Processos"]["A3"].value, FED)
        w.close()
        A.pdf(r, self.raiz / "p.pdf")
        with pymupdf.open(self.raiz / "p.pdf") as doc:
            self.assertIn(NUM, doc[1].get_text())

    def test_admin_e_somente_notas(self):
        plano = [{"numero": NUM, "nota_revisao": B.nota(ITEM)}]
        P._validar_plano_distribuicao(plano, admin=True)
        with self.assertRaises(ValueError):
            P._validar_plano_distribuicao(plano)
        with self.assertRaises(ValueError):
            P._validar_plano_distribuicao([dict(plano[0], marcador="x")], admin=True)
        self.assertFalse(B.nota(replace(ITEM, grupo=R.GRUPOS[3])))
        self.assertFalse(B.nota(replace(ITEM, minuta=False)))

    def test_confirmacao_unica(self):
        r = R.Rodada("DIRPPO", ITEM.primeira, ITEM.ultima, [ITEM])
        with sei_unidades.usar("DIRPPO"), patch.object(B, "N") as n, patch.object(B, "ler", return_value={"em": r.fim}):
            n.CHAT_ID = n.chat_atual.return_value = 22
            with patch.dict(B._SESSOES, {22: ("abc", "DIRPPO", float("inf"), r, {"x": [NUM]})}):
                B.tratar("notas:abc:x")
                B.tratar("notas:abc:x")
                self.assertEqual(n.em_thread.call_count, 1)
                n.chat_atual.return_value = 23
                B.tratar("notas:abc:x")
                self.assertEqual(n.em_thread.call_count, 1)


class Nota(IsolatedAsyncioTestCase):
    async def test_preservar_reler_e_nao_duplicar(self):
        doc = dict(sigla="SEINFRA/DIRPPO", texto=ITEM.documento, id="42", situacao="normal", assinado_arvore=False)
        tela = MagicMock(url="https://exemplo.invalid/?id_documento=42")
        campo = tela.locator.return_value
        campo.inner_text = AsyncMock(return_value="DESPACHO Nº 1/2026 À SEINFRA/BRT, Conferir o projeto.")
        nota = B.nota(ITEM)
        novo = "Anterior\n\n" + nota
        campo.input_value = AsyncMock(side_effect=["Anterior", novo, novo, novo])
        campo.fill = AsyncMock()
        campo.evaluate = AsyncMock(return_value=1000)
        campo.is_checked = AsyncMock(return_value=True)
        campo.click = AsyncMock()
        with sei_unidades.usar("DIRPPO"), patch.object(P, "_abrir_alvo_distribuicao"), patch.object(
                P, "_quadro", return_value=tela), patch.object(P.sei_caixa, "listar_documentos", return_value=("1", [doc])), patch.object(
                P, "abrir_documento"), patch.object(P, "_abrir_tela", return_value=tela), patch.object(
                P, "_conferir_raiz"), patch.object(P.sei_caixa, "detectar_unidade", return_value=doc["sigla"]), patch.object(P.asyncio, "sleep"):
            self.assertIn("gravada", await P._nota_revisao(None, {}, NUM, nota))
            self.assertIn("já havia", await P._nota_revisao(None, {}, NUM, nota))
            campo.fill.assert_awaited_once_with(novo)
            campo.click.assert_awaited_once()
