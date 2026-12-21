"""Recebimento dos pedidos do portal do empreendedor (sei_portal): requerimento, arquivos em partes e envio."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from unittest.mock import patch
from urllib.parse import quote

import asyncio
import fitz
from unittest.mock import AsyncMock

from tests.http_em_memoria import requisitar

import sei_bot
import sei_portal
import sei_preparar

REQ = {"natureza": "juridica", "nome": "Construtora Exemplo Ltda", "doc": "12.345.678/0001-90", "endereco": "Rua 1, Goiânia",
       "representante": "Fulano de Tal", "docRep": "123.456.789-09", "email": "fulano@exemplo.com",
       "empreendimento": "Novos Ares: Luar", "tipo": "loteamento", "modalidade": "aberto", "projetos": ["galeria"],
       "licenca": "instalacao", "declarou": True}
def gerar_pdf(acao=None):
    with fitz.open() as doc:
        doc.new_page()
        if acao:
            doc.xref_set_key(doc.pdf_catalog(), "OpenAction", acao)
        return doc.tobytes()


PDF, DWG = gerar_pdf(), b"AC1032 desenho"


def disco_com_espaco():
    return patch.object(sei_portal.shutil, "disk_usage", return_value=SimpleNamespace(free=40 * 2**30))


class PortalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pasta = Path(self.tmp.name) / "portal"
        self.remendos = [patch.object(sei_portal, "PASTA", self.pasta), patch.dict(sei_portal._novos, clear=True),
                         patch.object(sei_portal, "BASE", self.pasta.parent), disco_com_espaco()]
        for r in self.remendos:
            r.start()

    def tearDown(self):
        for r in self.remendos:
            r.stop()
        self.tmp.cleanup()

    def pedir(self, metodo, caminho, corpo=b"", token=None, origem=None, de=None):
        dados = json.dumps(corpo).encode() if isinstance(corpo, dict) else corpo
        cab = {"X-Pedido-Token": token} if token else {}
        if de:
            cab["X-Forwarded-For"] = de
        if origem:
            cab["Origin"] = origem
        with requisitar(sei_portal.Atendente, metodo, caminho, dados, cab) as resposta:
            return resposta.status, json.loads(resposta.read() or b"{}"), resposta.headers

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
            self.assertTrue({f"memorial-{k}", f"dwg-{k}", f"pdf-{k}", f"art-{k}"} <= set(ids))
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
        self.assertEqual(self.subir({**p, "token": "errado"}, "licenca", PDF, "a.pdf")[0], 404)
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
        codigo, r, _ = self.pedir("POST", f"/pedidos/{p['id']}/enviar", token=p["token"])
        self.assertEqual((codigo, r["pendencias"]), (422, ["ART ou RRT (ao menos uma)"]))                 # nenhuma ART ainda
        self.assertEqual(self.subir(p, "art-galeria", PDF[:6], "art.pdf", total=len(PDF))[1], {"recebido": 6})   # em duas partes
        self.assertEqual(self.subir(p, "art-galeria", PDF[6:], "art.pdf", pos=6, total=len(PDF))[0], 200)
        self.assertEqual(self.subir(p, "dwg-galeria", DWG, "prancha 2.dwg", n=1)[0], 200)
        codigo, r, _ = self.pedir("POST", f"/pedidos/{p['id']}/enviar", token=p["token"])
        self.assertEqual((codigo, r["protocolo"]), (200, p["id"].upper()))
        fila = self.pasta / "fila" / p["id"]
        nomes = {a.name for a in fila.iterdir()}
        self.assertTrue({"pedido.json", "Licença Ambiental de Instalação - Novos Ares Luar.pdf", "Projeto de GAP - Novos Ares Luar.dwg",
                         "Projeto de GAP - Novos Ares Luar.pdf", "ART de GAP - Novos Ares Luar.pdf", "Projeto de GAP - Novos Ares Luar 2.dwg"} <= nomes)
        self.assertEqual((fila / "ART de GAP - Novos Ares Luar.pdf").read_bytes(), PDF)
        pedido = json.loads((fila / "pedido.json").read_text(encoding="utf-8"))
        self.assertEqual(pedido["estado"], "aguardando_admin")
        self.assertTrue(pedido["arquivos"]["identificacao/0"]["restrito"])
        self.assertFalse(pedido["arquivos"]["licenca/0"]["restrito"])
        self.assertEqual(self.pedir("POST", f"/pedidos/{p['id']}/enviar", token=p["token"])[0], 404)   # não envia duas vezes

    def test_limite_por_endereco_e_origem_permitida(self):
        with patch.object(sei_portal, "MAX_POR_HORA", 2):
            self.assertEqual([self.pedir("POST", "/pedidos", REQ)[0] for _ in range(3)], [200, 200, 429])
            self.assertEqual(self.pedir("POST", "/pedidos", REQ, de="203.0.113.7, 10.0.0.1")[0], 200)   # outro endereço, pelo túnel
            # o primeiro item é de quem pede: trocá-lo não dribla o limite do mesmo endereço real
            self.assertEqual(self.pedir("POST", "/pedidos", REQ, de="198.51.100.1, 10.0.0.1")[0], 200)
            self.assertEqual(self.pedir("POST", "/pedidos", REQ, de="198.51.100.2, 10.0.0.1")[0], 429)
        anterior = self.pasta / "fila" / "20200101-aaaaaaaa"
        anterior.mkdir(parents=True)
        sei_portal._gravar(anterior, {"recebido_em": sei_portal.datetime.now().isoformat()})
        with patch.object(sei_portal, "MAX_POR_DIA", 1):
            self.assertEqual(self.pedir("POST", "/pedidos", REQ, de="203.0.113.8")[0], 429)                 # teto do dia
        _, _, cab = self.pedir("OPTIONS", "/pedidos", origem="https://omegared87.github.io")
        self.assertEqual(cab["Access-Control-Allow-Origin"], "https://omegared87.github.io")
        _, _, cab = self.pedir("OPTIONS", "/pedidos", origem="https://outro.exemplo")
        self.assertIsNone(cab["Access-Control-Allow-Origin"])


class NivelDoExternoTests(unittest.TestCase):
    def test_rotulo_sem_marcacao_confirmada_impede_gravacao(self):
        label = SimpleNamespace(evaluate=AsyncMock(side_effect=[False, None, True]))
        pagina = SimpleNamespace(frames=[])
        with patch.object(sei_preparar, "procurar", AsyncMock(return_value=label)), \
                patch.object(sei_preparar, "clicar", AsyncMock()):
            for _ in range(2):
                with self.assertRaises(sei_preparar.Parou):
                    asyncio.run(sei_preparar.nivel_do_externo(pagina, {"nivel": "Restrito"}))
            asyncio.run(sei_preparar.nivel_do_externo(pagina, {"nivel": "Restrito"}))
            self.assertEqual(label.evaluate.await_count, 3)

    def test_nivel_sempre_conferido_e_sem_padrao_implicito(self):
        with patch.object(sei_preparar, "marcar_nivel", AsyncMock()) as marcar, \
                patch.object(sei_preparar, "procurar", AsyncMock(return_value="radio")) as procurar, \
                patch.object(sei_preparar, "clicar", AsyncMock()) as clicar:
            asyncio.run(sei_preparar.nivel_do_externo("pagina", {"nivel": "Restrito"}))
            marcar.assert_awaited_once_with("pagina", "Restrito")
            clicar.assert_not_awaited()
            marcar.reset_mock()
            asyncio.run(sei_preparar.nivel_do_externo("pagina", {"nivel": "Público"}))
            marcar.assert_awaited_once_with("pagina", "Público")
            with self.assertRaises(sei_preparar.Parou):
                asyncio.run(sei_preparar.nivel_do_externo("pagina", {}))
            procurar.assert_not_awaited()
            clicar.assert_not_awaited()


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
        for campo, restrito in (("art-galeria", False), ("identificacao", True), ("dwg-galeria", False)):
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
                         [("Requerimento", "Restrito"), ("identificacao", "Restrito"), ("dwg-galeria", "Público"), ("art-galeria", "Público")])
        self.assertTrue((d / novo["classificacao"][0]["arquivo"]).read_bytes().startswith(b"%PDF"))
        self.assertEqual([(c["tipo_sei"], c["nome_arvore"]) for c in novo["classificacao"]],
                         [("Requerimento", ""), ("Documentação", "de Identificação do Proponente"),
                          ("Projeto", "de Galeria de Águas Pluviais"), ("Anotação de Responsabilidade Técnica-ART", "")])
        self.assertTrue(all(Path(c["caminho"]).exists() for c in novo["classificacao"]))

    def test_tipo_e_nome_na_arvore_como_a_gerest_cadastra(self):
        p = {"outro_projeto": "Ciclovia"}
        casos = {("licenca", 0, "Licença Ambiental Prévia - X.pdf"): ("Documentação", "de Licença Ambiental"),
                 ("terreno", 0, "Comprovante de Propriedade - X.pdf"): ("Certidão", "de Matrícula do Imóvel"),
                 ("memorial-galeria", 0, "Memorial Descritivo de GAP - X.pdf"): ("Memorial", "Descritivo de Galeria de Águas Pluviais"),
                 ("dwg-galeria", 0, "Projeto de GAP - X.dwg"): ("Projeto", "de Galeria de Águas Pluviais"),
                 ("dwg-galeria", 1, "Projeto de GAP - X 2.dwg"): ("Projeto", "de Galeria de Águas Pluviais 2"),
                 ("pdf-galeria", 0, "Projeto de GAP - X.pdf"): ("Projeto", "de Galeria de Águas Pluviais (PDF)"),
                 ("pdf-outro", 0, "Projeto de Ciclovia - X.pdf"): ("Projeto", "de Ciclovia (PDF)"),
                 ("planta", 0, "Planta Urbanística Aprovada - X.pdf"): ("Projeto", "Urbanístico Aprovado"),
                 ("topografia", 0, "Levantamento Topográfico - X.dwg"): ("Projeto", "do Levantamento Topográfico"),
                 ("ensaios", 0, "Relatório de Ensaios - X.pdf"): ("Relatório", "de Ensaios"),
                 ("dimensionamento", 1, "Memória de Cálculo - X 2.xlsx"): ("Memorial", "de Cálculo 2"),
                 ("art-galeria", 0, "ART de GAP - X.pdf"): ("Anotação de Responsabilidade Técnica-ART", "")}
        for entrada, esperado in casos.items():
            self.assertEqual(sei_portal.nome_no_sei(*entrada, p), esperado, entrada)
        self.assertEqual(sei_portal.nome_no_sei("art-pavimentacao", 0, "ART de Pavimentação - X.pdf", p, varias_art=True),
                         ("Anotação de Responsabilidade Técnica-ART", "de Pavimentação Asfáltica"))

    def test_fila_pula_reaprovacao_e_pedido_que_ja_falhou_demais(self):
        self.pedido("20261110-bbbbbbbb", reaprovacao=True, processo="26.18.1-0")
        falhou = self.pedido("20261110-cccccccc")
        sei_portal.anotar(falhou, tentativas=sei_portal.MAX_TENTATIVAS)
        self.assertIsNone(sei_portal.proximo_da_fila())
        bom = self.pedido("20261110-dddddddd")
        self.assertEqual(sei_portal.proximo_da_fila(), bom)

    def test_concluir_anota_e_move_com_a_mesma_trava(self):
        pasta = self.pedido("20261110-dddddddd")
        numero = "26.18.000009999-9"
        destino = self.pasta / "abertos" / pasta.name
        replace = os.replace

        def substituir(origem, alvo):
            if alvo == destino:
                self.assertTrue(sei_portal._trava.locked())
                pedido = sei_portal.ler_pedido(pasta)
                self.assertEqual((pedido["estado"], pedido["processo_sei"]), ("aberto", numero))
            return replace(origem, alvo)

        with patch.object(sei_portal.os, "replace", side_effect=substituir) as mover:
            self.assertEqual(sei_portal.concluir(pasta, numero), destino)
        mover.assert_any_call(pasta, destino)
        self.assertFalse(pasta.exists())
        self.assertEqual(sei_portal.ler_pedido(destino)["processo_sei"], numero)

    def abrir(self, d, respostas):
        """Roda abrir_pedido_do_portal com o sei_preparar simulado: respostas = {"iniciar": {...}, "externo": {...}}."""
        chamadas = []
        from jasei import anexos
        if not sei_portal.ler_pedido(d).get("versao_aprovada"):
            sei_portal.anotar(d, estado="aguardando_admin")
            arq = sei_portal.preparar_abertura(d)
            versao = json.loads(arq.read_text())["versao_portal"][:20]
            self.assertTrue(sei_portal.aprovar(d.name, 123, versao))

        def preparar(args, painel, de=0.0, ate=1.0):
            chamadas.append(args[0])
            r = respostas[args[0]]
            arq = Path(args[-1])
            novo = json.loads(arq.read_text(encoding="utf-8"))
            if args[0] == "iniciar" and r.get("ok"):
                anexos.atualizar_recibo(arq, novo)
                anexos.atualizar_recibo(arq, novo, resultado=r)
            if args[0] == "externo" and r.get("ok"):
                for i, c in enumerate(novo["classificacao"]):
                    anexos.atualizar_recibo(arq, novo, doc=c)
                    anexos.atualizar_recibo(arq, novo, doc=c, resultado={"ok": True, "numero_sei": str(1000000+i)})
            return r
        with patch.object(sei_bot.N, "verificar_sessao", return_value=0), patch.object(sei_bot.PN, "rodar_preparar", preparar), \
                patch.object(sei_bot.N, "Painel") as painel, patch.object(sei_bot.N, "registrar"), patch.object(sei_bot.N, "enviar"), \
                patch.object(sei_bot.SC, "avisar_erro_admin"), patch.object(sei_bot.N, "evento"), \
                patch("sei_correio.enviar") as correio:
            sei_bot.E.abrir_pedido_do_portal(d)
        self.assertFalse(sei_bot.N.tarefa.ocupada())
        return chamadas, correio, painel.return_value.concluir.call_args.args

    def test_abre_inclui_manda_email_e_tira_da_fila(self):
        d = self.pedido()
        chamadas, correio, fim = self.abrir(d, {"iniciar": {"ok": True, "numero": "26.18.000009999-9"},
                                               "externo": {"ok": True, "documentos": []}})
        self.assertEqual(chamadas, ["iniciar", "externo"])
        self.assertEqual(correio.call_args.args[0], "fulano@exemplo.com")
        self.assertIn("26.18.000009999-9", correio.call_args.args[1])
        self.assertIn(sei_portal.PESQUISA_PUBLICA, correio.call_args.args[2])                  # texto simples: endereço inteiro
        self.assertIn('acompanhe por <a href="' + sei_portal.PESQUISA_PUBLICA.replace("&", "&amp;") + '">aqui</a>',
                      correio.call_args.kwargs["html"])
        self.assertFalse(d.exists())
        pedido = sei_portal.ler_pedido(self.pasta / "abertos" / d.name)
        self.assertEqual((pedido["estado"], pedido["processo_sei"], pedido["email"]), ("aberto", "26.18.000009999-9", "enviado"))
        self.assertEqual(fim[1], "✅")

    def test_documento_de_fora_nao_manda_email_e_a_nova_tentativa_nao_cria_outro_processo(self):
        d = self.pedido()
        chamadas, correio, fim = self.abrir(d, {"iniciar": {"ok": True, "numero": "26.18.000009999-9"},
                                               "externo": {"ok": False, "seguro_retomar": True, "mensagem": "parei no 2º"}})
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

    def test_esgotar_tentativas_leva_para_conferencia(self):
        d = self.pedido()
        sei_portal.anotar(d, tentativas=sei_portal.MAX_TENTATIVAS - 1)
        _, correio, _ = self.abrir(d, {"iniciar": {"ok": False, "sem_gravacao": True}})
        correio.assert_not_called()
        self.assertEqual(sei_portal.ler_pedido(d)["estado"], "conferir")
        self.assertIsNone(sei_portal.proximo_da_fila())

    def test_erro_sem_indicacao_de_fase_nao_repete_abertura_nem_anexo(self):
        for etapa, ident in (("iniciar", "20261110-aaaaaaaa"), ("externo", "20261110-bbbbbbbb")):
            with self.subTest(etapa=etapa):
                d = self.pedido(ident)
                respostas = {"iniciar": {"ok": True, "numero": "26.18.000009999-9"}}
                respostas[etapa] = {"ok": False, "mensagem": "Erro inesperado: TimeoutError"}
                _, correio, _ = self.abrir(d, respostas)
                correio.assert_not_called()
                self.assertEqual(sei_portal.ler_pedido(d)["estado"], "conferir")
                self.assertIsNone(sei_portal.proximo_da_fila())
                with patch.object(sei_bot.PN, "rodar_preparar") as preparar:
                    sei_bot.E.abrir_pedido_do_portal(d)
                    preparar.assert_not_called()


class RelerAntesDeAnalisarTests(unittest.TestCase):
    """Análise pedida por alguém: o robô lê o processo de novo no SEI antes, salvo se a coleta for de agora há pouco."""

    def rodar(self, idade_min, sessao=0, codigo=0):
        with tempfile.TemporaryDirectory() as d:
            dados = Path(d) / "dados.json"
            dados.write_text("{}")
            quando = time.time() - idade_min * 60
            os.utime(dados, (quando, quando))
            with patch.object(sei_bot.AN, "pasta_do_processo", return_value=Path(d)), patch.object(sei_bot.N, "verificar_sessao", return_value=sessao), \
                    patch.object(sei_bot.subprocess, "run", return_value=mock.Mock(returncode=codigo)) as rodou, \
                    patch.object(sei_bot.N, "enviar") as enviar, patch.object(sei_bot.N, "evento"):
                sei_bot.AN.reler_antes_de_analisar("26.18.000003628-1", None)
        return rodou, enviar

    def test_coleta_antiga_e_relida_no_sei(self):
        rodou, enviar = self.rodar(idade_min=140)
        self.assertEqual(rodou.call_args.args[0][1:], ["sei_caixa.py", "26.18.000003628-1"])
        enviar.assert_not_called()

    def test_coleta_de_agora_ha_pouco_nao_e_relida(self):
        rodou, _ = self.rodar(idade_min=3)
        rodou.assert_not_called()

    def test_sem_sessao_ou_com_falha_a_pessoa_e_avisada(self):
        rodou, enviar = self.rodar(idade_min=140, sessao=2)
        rodou.assert_not_called()
        self.assertIn("Não consegui ler o processo no SEI", enviar.call_args.args[0])
        _, enviar = self.rodar(idade_min=140, codigo=6)
        self.assertIn("ocupado", enviar.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
