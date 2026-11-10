"""Recebimento dos pedidos do portal do empreendedor (sei_portal): requerimento, arquivos em partes e envio."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

import asyncio
from unittest.mock import AsyncMock

import sei_bot
import sei_portal
import sei_preparar

REQ = {"natureza": "juridica", "nome": "Construtora Exemplo Ltda", "doc": "12.345.678/0001-90", "endereco": "Rua 1, Goiânia",
       "representante": "Fulano de Tal", "docRep": "123.456.789-09", "email": "fulano@exemplo.com",
       "empreendimento": "Novos Ares: Luar", "tipo": "loteamento", "modalidade": "aberto", "projetos": ["galeria"],
       "licenca": "instalacao", "declarou": True}
PDF, DWG = b"%PDF-1.7 conteudo", b"AC1032 desenho"


class PortalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pasta = Path(self.tmp.name) / "portal"
        self.remendos = [patch.object(sei_portal, "PASTA", self.pasta), patch.dict(sei_portal._novos, clear=True)]
        for r in self.remendos:
            r.start()
        self.servidor = sei_portal.servir(0)
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.servidor.server_address[1]}"

    def tearDown(self):
        self.servidor.shutdown()
        self.servidor.server_close()
        for r in self.remendos:
            r.stop()
        self.tmp.cleanup()

    def pedir(self, metodo, caminho, corpo=b"", token=None, origem=None):
        dados = json.dumps(corpo).encode() if isinstance(corpo, dict) else corpo
        cab = {"X-Pedido-Token": token} if token else {}
        if origem:
            cab["Origin"] = origem
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + caminho, data=dados, method=metodo, headers=cab)) as r:
                return r.status, json.loads(r.read() or b"{}"), r.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), e.headers

    def subir(self, p, doc, conteudo, nome, n=0, pos=0, total=None):
        return self.pedir("PUT", f"/pedidos/{p['id']}/arquivos/{doc}/{n}?pos={pos}&total={total or len(conteudo)}&nome={quote(nome)}",
                          conteudo, p["token"])

    def test_requerimento_incompleto_e_recusado_com_a_lista(self):
        codigo, r, _ = self.pedir("POST", "/pedidos", {**REQ, "email": "sem-arroba", "projetos": [], "declarou": False})
        self.assertEqual(codigo, 422)
        self.assertEqual(len(r["pendencias"]), 3)
        self.assertFalse((self.pasta / "recebendo").exists() and any((self.pasta / "recebendo").iterdir()))

    def test_documentos_seguem_os_projetos_marcados(self):
        _, p, _ = self.pedir("POST", "/pedidos", {**REQ, "projetos": ["galeria", "pavimentacao"], "outro_projeto": "Ciclovia"})
        ids = [d["id"] for d in p["documentos"]]
        for k in ("galeria", "pavimentacao", "outro"):
            self.assertTrue({f"memorial-{k}", f"dwg-{k}", f"pdf-{k}"} <= set(ids))
        self.assertIn("planta", ids)
        _, predial, _ = self.pedir("POST", "/pedidos", {**REQ, "tipo": "predial", "reaprovacao": True, "processo": "26.18.1-0"})
        docs = {d["id"]: d for d in predial["documentos"]}
        self.assertTrue({"justificativa", "alvara", "urbanistico"} <= set(docs))
        self.assertNotIn("planta", docs)
        self.assertFalse(docs["topografia"]["obrigatorio"])

    def test_arquivo_falso_token_errado_e_fora_de_ordem(self):
        _, p, _ = self.pedir("POST", "/pedidos", REQ)
        self.assertEqual(self.subir(p, "licenca", b"MZ programa", "licenca.pdf")[0], 415)        # conteúdo não é PDF
        self.assertEqual(self.subir(p, "licenca", PDF, "licenca.exe")[0], 415)                  # extensão fora da lista
        self.assertEqual(self.subir(p, "pdf-galeria", PDF, "a.pdf", n=1)[0], 400)               # campo de um arquivo só
        self.assertEqual(self.subir(p, "inventado", PDF, "a.pdf")[0], 400)
        self.assertEqual(self.subir({**p, "token": "errado"}, "licenca", PDF, "a.pdf")[0], 403)
        self.assertEqual(self.subir({**p, "id": "../../etc"}, "licenca", PDF, "a.pdf")[0], 404)
        self.assertEqual(self.subir(p, "licenca", PDF[5:], "a.pdf", pos=5, total=len(PDF))[0], 409)   # começou pelo meio
        self.assertEqual([a.name for a in (self.pasta / "recebendo" / p["id"]).iterdir()], ["pedido.json"])

    def test_envio_so_passa_completo_e_guarda_com_nome_padronizado(self):
        _, p, _ = self.pedir("POST", "/pedidos", REQ)
        codigo, r, _ = self.pedir("POST", f"/pedidos/{p['id']}/enviar", token=p["token"])
        self.assertEqual(codigo, 422)
        self.assertIn("Licença ambiental", r["pendencias"])
        for d in p["documentos"]:
            if d["obrigatorio"]:
                ext = d["ext"][0]
                self.assertEqual(self.subir(p, d["id"], DWG if ext == "dwg" else PDF, f"meu arquivo.{ext}")[0], 200, d["id"])
        self.assertEqual(self.subir(p, "art", PDF[:6], "art2.pdf", n=1, total=len(PDF))[1], {"recebido": 6})   # em duas partes
        self.assertEqual(self.subir(p, "art", PDF[6:], "art2.pdf", n=1, pos=6, total=len(PDF))[0], 200)
        codigo, r, _ = self.pedir("POST", f"/pedidos/{p['id']}/enviar", token=p["token"])
        self.assertEqual((codigo, r["protocolo"]), (200, p["id"].upper()))
        fila = self.pasta / "fila" / p["id"]
        nomes = {a.name for a in fila.iterdir()}
        self.assertTrue({"pedido.json", "Licença Ambiental de Instalação - Novos Ares Luar.pdf", "Projeto de GAP - Novos Ares Luar.dwg",
                         "Projeto de GAP - Novos Ares Luar.pdf", "ART - Novos Ares Luar.pdf", "ART - Novos Ares Luar 2.pdf"} <= nomes)
        self.assertEqual((fila / "ART - Novos Ares Luar 2.pdf").read_bytes(), PDF)
        pedido = json.loads((fila / "pedido.json").read_text(encoding="utf-8"))
        self.assertEqual(pedido["estado"], "recebido")
        self.assertTrue(pedido["arquivos"]["identificacao/0"]["restrito"])
        self.assertFalse(pedido["arquivos"]["licenca/0"]["restrito"])
        self.assertEqual(self.pedir("POST", f"/pedidos/{p['id']}/enviar", token=p["token"])[0], 404)   # não envia duas vezes

    def test_limite_por_endereco_e_origem_permitida(self):
        with patch.object(sei_portal, "MAX_POR_HORA", 2):
            self.assertEqual([self.pedir("POST", "/pedidos", REQ)[0] for _ in range(3)], [200, 200, 429])
        _, _, cab = self.pedir("OPTIONS", "/pedidos", origem="https://omegared87.github.io")
        self.assertEqual(cab["Access-Control-Allow-Origin"], "https://omegared87.github.io")
        _, _, cab = self.pedir("OPTIONS", "/pedidos", origem="https://outro.exemplo")
        self.assertIsNone(cab["Access-Control-Allow-Origin"])


class NivelDoExternoTests(unittest.TestCase):
    def test_restrito_usa_a_marcacao_conferida_e_publico_segue_como_era(self):
        with patch.object(sei_preparar, "marcar_nivel", AsyncMock()) as marcar, \
                patch.object(sei_preparar, "procurar", AsyncMock(return_value="radio")) as procurar, \
                patch.object(sei_preparar, "clicar", AsyncMock()) as clicar:
            asyncio.run(sei_preparar.nivel_do_externo("pagina", {"nivel": "Restrito"}))
            marcar.assert_awaited_once_with("pagina", "Restrito")
            clicar.assert_not_awaited()
            asyncio.run(sei_preparar.nivel_do_externo("pagina", {}))
            marcar.assert_awaited_once()
            procurar.assert_awaited_once()
            clicar.assert_awaited_once_with("radio")


class DaFilaAoProcessoTests(unittest.TestCase):
    """O robô abre o processo de um pedido da fila (SEI, correio e Telegram simulados)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pasta = Path(self.tmp.name) / "portal"
        self.remendo = patch.object(sei_portal, "PASTA", self.pasta)
        self.remendo.start()

    def tearDown(self):
        self.remendo.stop()
        self.tmp.cleanup()

    def pedido(self, ident="20261110-aaaaaaaa", **mais):
        d = self.pasta / "fila" / ident
        d.mkdir(parents=True)
        req = sei_portal.validar_pedido({**REQ, **mais})
        arquivos = {}
        for campo, restrito in (("art", False), ("identificacao", True), ("dwg-galeria", False)):
            nome = f"{campo} - Novos Ares Luar.pdf"
            (d / nome).write_bytes(PDF)
            arquivos[f"{campo}/0"] = {"documento": campo, "arquivo": nome, "tamanho": len(PDF), "restrito": restrito}
        (d / "pedido.json").write_text(json.dumps({
            "id": ident, "estado": "aguardando_analista" if req["reaprovacao"] else "recebido", "criado_em": "2026-11-10T16:00:00",
            "recebido_em": "2026-11-10T16:05:00", "requerimento": req, "arquivos": arquivos}, ensure_ascii=False), encoding="utf-8")
        return d

    def test_requerimento_primeiro_restritos_marcados_e_ordem_da_pagina(self):
        d = self.pedido()
        novo = json.loads(sei_portal.preparar_abertura(d).read_text(encoding="utf-8"))
        self.assertEqual((novo["tipo_processo"], novo["assunto"], novo["especificacao"], novo["interessado"]),
                         ("Estudos, Análise de Documentos", "02.07.03.01", "Análise de Empreendimentos - Novos Ares: Luar",
                          "Construtora Exemplo Ltda"))
        self.assertEqual([(c["arquivo"].split(" - ")[0], c["nivel"]) for c in novo["classificacao"]],
                         [("Requerimento", "Restrito"), ("identificacao", "Restrito"), ("dwg-galeria", "Público"), ("art", "Público")])
        self.assertTrue((d / novo["classificacao"][0]["arquivo"]).read_bytes().startswith(b"%PDF"))
        self.assertEqual((novo["classificacao"][0]["tipo_sei"], novo["classificacao"][0]["nome_arvore"]),
                         ("Requerimento", "de Aprovação de Projetos"))
        self.assertTrue(all(Path(c["caminho"]).exists() for c in novo["classificacao"]))

    def test_tipo_e_numero_no_sei_nao_se_repetem(self):
        nomes = [sei_portal.nome_no_sei(*x) for x in (
            ("dwg-galeria", 0, "Projeto de GAP - X.dwg"), ("dwg-galeria", 1, "Projeto de GAP - X 2.dwg"),
            ("pdf-galeria", 0, "Projeto de GAP - X.pdf"), ("memorial-galeria", 0, "Memorial Descritivo de GAP - X.pdf"),
            ("licenca", 0, "Licença Ambiental Prévia - X.pdf"), ("art", 0, "ART - X.pdf"), ("art", 1, "ART - X 2.pdf"),
            ("urbanistico", 0, "Projeto Urbanístico Aprovado - X.pdf"), ("urbanistico", 1, "Projeto Urbanístico Aprovado - X 2.dwg"))]
        self.assertEqual(nomes[:5], [("Projeto", "de GAP (DWG)"), ("Projeto", "de GAP (DWG) 2"), ("Projeto", "de GAP (PDF)"),
                                     ("Memorial Descritivo", "de GAP"), ("Anexo", "Licença Ambiental Prévia")])
        self.assertEqual(nomes[5], ("Anotação de Responsabilidade Técnica-ART", "dos Projetos"))
        self.assertEqual(len(set(nomes)), len(nomes))

    def test_fila_pula_reaprovacao_e_pedido_que_ja_falhou_demais(self):
        self.pedido("20261110-bbbbbbbb", reaprovacao=True, processo="26.18.1-0")
        falhou = self.pedido("20261110-cccccccc")
        sei_portal.anotar(falhou, tentativas=sei_portal.MAX_TENTATIVAS)
        self.assertIsNone(sei_portal.proximo_da_fila())
        bom = self.pedido("20261110-dddddddd")
        self.assertEqual(sei_portal.proximo_da_fila(), bom)

    def abrir(self, d, respostas):
        """Roda abrir_pedido_do_portal com o sei_preparar simulado: respostas = {"iniciar": {...}, "externo": {...}}."""
        chamadas = []

        def preparar(args, painel, de=0.0, ate=1.0):
            chamadas.append(args[0])
            r = respostas[args[0]]
            if args[0] == "externo" and r.get("ok"):
                arq = Path(args[2])
                novo = json.loads(arq.read_text(encoding="utf-8"))
                novo["anexados"] = [c["arquivo"] for c in novo["classificacao"]]
                arq.write_text(json.dumps(novo, ensure_ascii=False), encoding="utf-8")
            return r
        with patch.object(sei_bot, "verificar_sessao", return_value=0), patch.object(sei_bot, "rodar_preparar", preparar), \
                patch.object(sei_bot, "Painel") as painel, patch.object(sei_bot, "registrar"), patch.object(sei_bot, "enviar"), \
                patch.object(sei_bot, "avisar_erro_admin"), patch.object(sei_bot, "evento"), \
                patch("sei_correio.enviar") as correio:
            sei_bot.abrir_pedido_do_portal(d)
        self.assertFalse(sei_bot.tarefa.ocupada())
        return chamadas, correio, painel.return_value.concluir.call_args.args

    def test_abre_inclui_manda_email_e_tira_da_fila(self):
        d = self.pedido()
        chamadas, correio, fim = self.abrir(d, {"iniciar": {"ok": True, "numero": "26.18.000009999-9"},
                                               "externo": {"ok": True, "documentos": []}})
        self.assertEqual(chamadas, ["iniciar", "externo"])
        self.assertEqual(correio.call_args.args[0], "fulano@exemplo.com")
        self.assertIn("26.18.000009999-9", correio.call_args.args[1])
        self.assertFalse(d.exists())
        pedido = sei_portal.ler_pedido(self.pasta / "abertos" / d.name)
        self.assertEqual((pedido["estado"], pedido["processo_sei"], pedido["email"]), ("aberto", "26.18.000009999-9", "enviado"))
        self.assertEqual(fim[1], "✅")

    def test_documento_de_fora_nao_manda_email_e_a_nova_tentativa_nao_cria_outro_processo(self):
        d = self.pedido()
        chamadas, correio, fim = self.abrir(d, {"iniciar": {"ok": True, "numero": "26.18.000009999-9"},
                                               "externo": {"ok": False, "mensagem": "parei no 2º"}})
        correio.assert_not_called()
        self.assertTrue(d.exists())
        self.assertEqual(sei_portal.proximo_da_fila(), d)
        chamadas, correio, _ = self.abrir(d, {"externo": {"ok": True, "documentos": []}})
        self.assertEqual(chamadas, ["externo"])                      # o processo já existe: só inclui o que faltou
        correio.assert_called_once()

    def test_processo_talvez_criado_sai_da_fila_automatica(self):
        d = self.pedido()
        _, correio, fim = self.abrir(d, {"iniciar": {"ok": False, "mensagem": "não li o número do processo criado"}})
        correio.assert_not_called()
        self.assertEqual(sei_portal.ler_pedido(d)["estado"], "conferir")
        self.assertIsNone(sei_portal.proximo_da_fila())


if __name__ == "__main__":
    unittest.main()
