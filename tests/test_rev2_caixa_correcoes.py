"""Revisão 2 (2026-11-15) do sei_caixa/sei_manutencao: histórico que não carrega, histórico parcial, pasta da árvore
fechada, imagens de outro documento, erro na coleta nas novidades, atribuição na varredura rápida, log por unidade,
_sairam.json do dia, _usuarios.json, downloads só em sei_pdf, erro no pós-processamento e anexos na caixa."""
import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import sei_caixa as c
import sei_manutencao as m
import sei_unidades as u


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        for alvo in (patch.object(c, "BASE", self.tmp), patch.object(u, "BASE", self.tmp),
                     patch.object(m, "BASE", self.tmp), patch.object(c, "PAUSA", 0)):
            alvo.start()
            self.addCleanup(alvo.stop)
        os.environ.pop("SEI_UNIDADE", None)
        self.addCleanup(self._tmp.cleanup)


ANDAM = [{"data": f"0{i}/11/2026 10:00", "unidade": "SEINFRA/GEREST", "usuario": "m1",
          "descricao": f"Gerado documento 1234567{i}"} for i in range(1, 4)]
DOCS = [{"id": "11", "texto": "Despacho 1 (12345671)", "riscado": False}]


def preparar_coleta(test, historico, com_estado=True):
    raiz = test.tmp
    (raiz / "estado").mkdir(parents=True, exist_ok=True)
    ant = raiz / "caixa/2026-11-13/26_18_000000001-0"
    (ant / "documentos").mkdir(parents=True, exist_ok=True)
    (ant / "dados.json").write_text(json.dumps({"numero": "26.18.000000001-0", "andamentos": ANDAM,
                                                "documentos": [{"id": "11", "tipo": "html"}]}))
    arq_est = raiz / "estado" / "26_18_000000001-0.json"
    if com_estado:
        arq_est.write_text(json.dumps({"chaves": c.chaves_andamentos(ANDAM), "ids": ["11"], "pasta": str(ant),
                                       "coletado_em": "2026-11-13T10:00"}))
    for nome, valor in (("abrir_processo", AsyncMock()), ("listar_documentos", AsyncMock(return_value=("r", [dict(d) for d in DOCS]))),
                        ("detectar_restricao", AsyncMock(return_value=None)), ("voltar_controle", AsyncMock()), ("fechar_avisos", AsyncMock()),
                        ("ler_andamentos", AsyncMock(return_value=historico)),
                        ("obter_textos", AsyncMock(return_value=(None, {})))):
        p = patch.object(c, nome, valor)
        p.start()
        test.addCleanup(p.stop)
    return arq_est


# 1 ------------------------------------------------------------------------------------------------
class HistoricoVazioTests(Base):
    def test_historico_vazio_com_chaves_anteriores_e_erro_e_mantem_estado(self):
        arq_est = preparar_coleta(self, [])
        antes = arq_est.read_text()
        reg = {"numero": "26.18.000000001-0", "unidade": "SEINFRA/GEREST", "coluna": "Recebidos"}
        hoje = self.tmp / "caixa/2026-11-14/26_18_000000001-0"
        with self.assertRaisesRegex(RuntimeError, "histórico não carregou"):
            asyncio.run(c.coletar_processo(None, reg, {}, hoje, True))
        self.assertEqual(antes, arq_est.read_text())
        self.assertNotIn("data_chegada", reg)
        self.assertFalse((hoje / "dados.json").exists())

    def test_coleta_recupera_estado_truncado_e_confirma_acesso_apos_gravar(self):
        arq_est = preparar_coleta(self, ANDAM)
        arq_est.write_text("{", encoding="utf-8")
        reg = {"numero": "26.18.000000001-0", "unidade": "SEINFRA/GEREST", "coluna": "Recebidos"}
        hoje = self.tmp / "caixa/2026-11-14/26_18_000000001-0"
        with patch.object(c, "detectar_restricao", AsyncMock(return_value="")):
            asyncio.run(c.coletar_processo(None, reg, {}, hoje, True))
        self.assertIsNone(json.loads(arq_est.read_text())["acesso_coletado"])
        self.assertFalse((hoje / "dados.json").exists())
        c.gravar_processo(hoje, reg)
        self.assertEqual(json.loads(arq_est.read_text())["acesso_coletado"], "publico")
        self.assertTrue((hoje / "dados.json").is_file())

    def test_processo_novo_sem_historico_segue_como_antes(self):
        arq_est = preparar_coleta(self, [], com_estado=False)
        reg = {"numero": "26.18.000000001-0", "unidade": "SEINFRA/GEREST", "coluna": "Recebidos"}
        asyncio.run(c.coletar_processo(None, reg, {}, self.tmp / "caixa/2026-11-14/26_18_000000001-0", True))
        self.assertTrue(arq_est.exists())


# 2 ------------------------------------------------------------------------------------------------
class Loc:
    first = property(lambda self: self)

    async def count(self):
        return 1


class Arvore:
    def locator(self, sel):
        return Loc()


def linhas(n):
    return [{"data": "01/11/2026 10:00", "unidade": "U", "usuario": "m", "descricao": f"d{i}"} for i in range(n)]


class HistoricoParcialTests(Base):
    def ler(self, lidas, total):
        with patch.object(c, "clicar", AsyncMock()), patch.object(c, "urls_vis", lambda p: ()), \
                patch.object(c, "esperar_troca", AsyncMock(return_value=True)), \
                patch.object(c, "procurar", AsyncMock(return_value=None)), \
                patch.object(c, "historico_nos_quadros", AsyncMock(return_value=linhas(lidas))), \
                patch.object(c, "total_do_historico", AsyncMock(return_value=total)):
            return asyncio.run(c.ler_andamentos(None, Arvore(), {}))

    def test_menos_que_o_total_do_sei_e_erro(self):
        with self.assertRaisesRegex(RuntimeError, "histórico incompleto"):
            self.ler(100, 150)          # a 2ª página não veio

    def test_total_bate_ou_desconhecido(self):
        self.assertEqual(30, len(self.ler(30, 30)))
        self.assertEqual(100, len(self.ler(100, None)))

    def test_pagina_seguinte_que_nao_veio_e_erro_mesmo_sem_o_total_no_fim(self):
        # 22/12/2026: 23.17.000001578-7 tinha 161 andamentos e ficou com 100, sem aviso
        estado = {}
        with patch.object(c, "clicar", AsyncMock()), patch.object(c, "urls_vis", lambda p: ()), \
                patch.object(c, "esperar_troca", AsyncMock(return_value=True)), \
                patch.object(c, "procurar", AsyncMock(side_effect=[None, None])), \
                patch.object(c, "historico_nos_quadros", AsyncMock(return_value=linhas(100))), \
                patch.object(c, "total_do_historico", AsyncMock(side_effect=[161, None])):
            with self.assertRaisesRegex(RuntimeError, "100 de 161"):
                asyncio.run(c.ler_andamentos(None, Arvore(), estado))

    def test_pagina_que_o_sei_nao_entrega_guarda_os_andamentos_novos(self):
        # 23/12/2026: 22.16.000000289-5 (100 de 575) perdia também os andamentos novos da 1ª página
        def ler(anteriores, estado):
            with patch.object(c, "clicar", AsyncMock()), patch.object(c, "urls_vis", lambda p: ()), \
                    patch.object(c, "esperar_troca", AsyncMock(return_value=True)), \
                    patch.object(c, "procurar", AsyncMock(return_value=None)), \
                    patch.object(c, "historico_nos_quadros", AsyncMock(return_value=linhas(100))), \
                    patch.object(c, "total_do_historico", AsyncMock(return_value=575)):
                return asyncio.run(c.ler_andamentos(None, Arvore(), estado, anteriores=anteriores))
        antigos = [{"data": "01/01/2020 10:00", "unidade": "U", "usuario": "u", "descricao": f"antigo {i}"} for i in range(50)]
        estado = {}
        juntos = ler(linhas(100)[3:] + antigos, estado)
        self.assertEqual(linhas(100) + antigos, juntos)
        self.assertFalse(estado["historico_confirmado"])
        agora = {"andamentos": juntos, "historico_incompleto": estado["historico_incompleto"]}
        self.assertTrue(c.historico_cortado(agora))
        self.assertFalse(c.reler_cortado(agora))
        self.assertTrue(c.reler_cortado({**agora, "historico_incompleto": "2026-12-01T10:00:00"}))
        with self.assertRaisesRegex(RuntimeError, "100 de 575"):      # sem ligação com a coleta anterior: não troca
            ler(antigos, {})

    def test_historico_cortado_e_relido(self):
        cortado = {"andamentos": linhas(200)}
        self.assertTrue(c.historico_cortado(cortado))
        self.assertFalse(c.historico_cortado({**cortado, "historico_confirmado": True}))
        self.assertFalse(c.historico_cortado({"andamentos": linhas(199)}))
        self.assertFalse(c.historico_cortado({"andamentos": linhas(99) + [{"descricao": "Processo público gerado"}]}))

    def test_historico_completo_lento_espera_carregar(self):
        # 2026-11-30.5: 26.18.000002235-3 (415 andamentos) saía com os 15 do resumo; espera a página completa
        completo = AsyncMock()
        leituras = AsyncMock(side_effect=[linhas(15), linhas(15), linhas(30)])
        with patch.object(c, "clicar", AsyncMock()), patch.object(c, "urls_vis", lambda p: ()), \
                patch.object(c, "esperar_troca", AsyncMock(return_value=True)), \
                patch.object(c, "procurar", AsyncMock(return_value=completo)), \
                patch.object(c, "historico_nos_quadros", leituras), patch.object(c, "checar_sessao", lambda *a: None), \
                patch.object(c.asyncio, "sleep", AsyncMock()), \
                patch.object(c, "total_do_historico", AsyncMock(return_value=30)):
            self.assertEqual(30, len(asyncio.run(c.ler_andamentos(None, Arvore(), {}))))


# 3 ------------------------------------------------------------------------------------------------
class ArvorePastas:
    """Árvore falsa: cada pasta abre depois de `cliques[pasta]` cliques (None = nunca abre)."""
    def __init__(self, abre_em):
        self.abre_em, self.cliques = abre_em, {k: 0 for k in abre_em}

    async def evaluate(self, js, *a):
        if "innerText" in js:
            return ""
        return [k for k, n in self.abre_em.items() if n is None or self.cliques[k] < n]

    def locator(self, sel):
        return sel[1:]


class ExpandirPastasTests(Base):
    def rodar(self, arv):
        async def clicar(pasta, timeout=0):
            arv.cliques[pasta] += 1
        with patch.object(c, "clicar", clicar):
            return asyncio.run(c.expandir_pastas(arv))

    def test_pasta_que_abre_no_segundo_clique(self):
        arv = ArvorePastas({"joinPASTA1": 1, "joinPASTA2": 2})
        self.rodar(arv)
        self.assertEqual({"joinPASTA1": 1, "joinPASTA2": 2}, arv.cliques)

    def test_pasta_que_nunca_abre_e_devolvida(self):
        arv = ArvorePastas({"joinPASTA1": 1, "joinPASTA2": None})
        self.assertEqual(["joinPASTA2"], self.rodar(arv))
        self.assertEqual(3, arv.cliques["joinPASTA2"])

    def test_coleta_com_pasta_fechada_e_erro_do_processo(self):
        arq_est = preparar_coleta(self, ANDAM)
        antes = arq_est.read_text()

        async def abre(page, numero, estado):
            estado["pastas_fechadas"] = ["joinPASTA2"]
        reg = {"numero": "26.18.000000001-0", "unidade": "SEINFRA/GEREST", "coluna": "Recebidos"}
        with patch.object(c, "abrir_processo", abre), self.assertRaisesRegex(RuntimeError, "pasta da árvore não abriu"):
            asyncio.run(c.coletar_processo(None, reg, {}, self.tmp / "caixa/2026-11-14/26_18_000000001-0", True))
        self.assertEqual(antes, arq_est.read_text())


# 4 ------------------------------------------------------------------------------------------------
@unittest.skipIf(c.fitz is None, "sem PyMuPDF")
class ImagensDeOutroDocumentoTests(Base):
    def preparar(self, registro=None, txt_velho=None):
        pp = self.tmp / "caixa/2026-11-15/p"
        docs = pp / "documentos"
        docs.mkdir(parents=True)
        ontem = self.tmp / "ontem_005_img_p1.png"
        ontem.write_bytes(b"IMAGEM-DO-DOCUMENTO-ANTIGO")
        os.link(ontem, docs / "005_img_p1.png")               # copiar_documentos liga por hardlink
        if registro is not None:
            (docs / "_imagens.json").write_text(json.dumps(registro))
        if txt_velho:
            (docs / txt_velho).write_text("texto do documento que estava na ordem 5")
        (docs / "005_planta.txt").write_text("pouco ou nenhum texto")
        pdf = c.fitz.open()
        pdf.new_page()
        (self.tmp / "cache_anexos").mkdir()
        pdf.save(str(self.tmp / "cache_anexos/99.pdf"))
        reg = {"numero": "N", "documentos": [{"ordem": 5, "id": "99", "nome": "Planta (999)", "tipo": "pdf",
                                               "arquivo": "005_planta.txt", "original": str(self.tmp / "cache_anexos/99.pdf"),
                                               "desenho": True}]}
        c.gerar_imagens(reg, pp)
        return docs, ontem

    def test_registro_de_outro_documento_refaz(self):
        docs, ontem = self.preparar(registro={"5": "88"})
        self.assertEqual(b"IMAGEM-DO-DOCUMENTO-ANTIGO", ontem.read_bytes())       # o link do dia anterior fica
        self.assertTrue((docs / "005_img_p1.png").read_bytes().startswith(b"\x89PNG"))
        self.assertEqual("99", json.loads((docs / "_imagens.json").read_text())["5"]["id"])

    def test_sem_registro_e_ordem_mudou_refaz(self):
        docs, ontem = self.preparar(txt_velho="005_oficio_antigo.txt")
        self.assertTrue((docs / "005_img_p1.png").read_bytes().startswith(b"\x89PNG"))
        self.assertEqual(b"IMAGEM-DO-DOCUMENTO-ANTIGO", ontem.read_bytes())

    def test_sem_registro_e_mesma_ordem_refaz(self):
        docs, ontem = self.preparar()
        self.assertTrue((docs / "005_img_p1.png").read_bytes().startswith(b"\x89PNG"))
        self.assertEqual(b"IMAGEM-DO-DOCUMENTO-ANTIGO", ontem.read_bytes())
        self.assertEqual("99", json.loads((docs / "_imagens.json").read_text())["5"]["id"])


# 5 ------------------------------------------------------------------------------------------------
class ErroNasNovidadesTests(Base):
    def preparar(self):
        ontem = self.tmp / "caixa/2026-11-13/26_18_000000001-0"
        ontem.mkdir(parents=True)
        (ontem / "dados.json").write_text(json.dumps({"numero": "26.18.000000001-0", "documentos": []}))
        dia = self.tmp / "caixa/2026-11-14"
        dia.mkdir()
        return dia, {"numero": "26.18.000000001-0", "em_caixa": True, "observacao": "Erro na coleta: Timeout"}

    def test_erro_nao_entra_em_com_andamento(self):
        dia, reg = self.preparar()
        c.comparar_com_anterior(dia, [reg])
        n = json.loads((dia / "_novidades.json").read_text())
        self.assertEqual([], n["com_andamento"])
        self.assertEqual(1, n["sem_mudanca"])

    def test_erro_mantem_classificacao_da_lista_do_dia(self):
        dia, reg = self.preparar()
        (dia / "_novidades.json").write_text(json.dumps({"com_andamento": [{"numero": reg["numero"], "novidade": "1 doc"}],
                                                         "novos": [], "sairam": []}))
        c.comparar_com_anterior(dia, [reg], mesclar=True)
        n = json.loads((dia / "_novidades.json").read_text())
        self.assertEqual([("26.18.000000001-0", "1 doc")], [(x["numero"], x["novidade"]) for x in n["com_andamento"]])


# 6 ------------------------------------------------------------------------------------------------
class AtribuicaoNaRapidaTests(Base):
    def test_lista_vazia_substitui_atribuicao_e_restricao(self):
        ant = self.tmp / "caixa/2026-11-13/x"
        ant.mkdir(parents=True)
        prev = {"numero": "N", "atribuido_a": "m999", "marcadores": "Urgente", "restrito": True}
        reg = c.registro_basico({"numero": "N", "linha": "N  Despacho", "coluna": "Recebidos"}, "SEINFRA/GEREST")
        c.reaproveitar_sem_abrir(reg, self.tmp / "caixa/2026-11-14/x", (ant, prev, 40, "2026-11-10T00:00"))
        self.assertEqual("", reg["atribuido_a"])
        self.assertEqual(reg["marcadores"], c.registro_basico({"numero": "N", "linha": "N"}, "U")["marcadores"])
        self.assertFalse(reg["restrito"])


# 7 ------------------------------------------------------------------------------------------------
class LogPorUnidadeTests(Base):
    def test_linha_leva_a_unidade(self):
        (self.tmp / "logs").mkdir()
        with u.usar("SEINFRA/GERCON"):
            c.gravar_log("processos.jsonl", {"processo": "N"})
        self.assertEqual({"processo": "N", "unidade": "SEINFRA/GERCON"},
                         json.loads((self.tmp / "logs/processos.jsonl").read_text()))


# 8 ------------------------------------------------------------------------------------------------
class SairamDoDiaTests(Base):
    def test_segunda_varredura_mescla_sairam(self):
        dia = self.tmp / "caixa/2026-11-14"
        dia.mkdir(parents=True)
        s = lambda n, acao: {"numero": n, "acao": acao, "usuario": "u", "data": "01/01"}
        c.gravar_novidades_do_dia(dia, [], [s("X", "Enviado"), s("Y", "Enviado")])
        c.gravar_novidades_do_dia(dia, [], [s("Y", "Concluído"), s("Z", "Enviado")])
        sairam = json.loads((dia / "_sairam.json").read_text())
        self.assertEqual([("X", "Enviado"), ("Y", "Concluído"), ("Z", "Enviado")], [(x["numero"], x["acao"]) for x in sairam])


# 9 ------------------------------------------------------------------------------------------------
class UsuariosTests(Base):
    AND = [{"usuario": "m1", "usuario_nome": "Maria"}]

    def test_ilegivel_nao_e_regravado(self):
        arq = self.tmp / "estado/_usuarios.json"
        arq.parent.mkdir()
        arq.write_text('{"m0": "Jo')
        c.nomes_usuarios(self.AND)
        self.assertEqual('{"m0": "Jo', arq.read_text())

    def test_gravacao_atomica(self):
        arq = self.tmp / "estado/_usuarios.json"
        arq.parent.mkdir()
        arq.write_text('{"m0": "Jo"}')
        os.link(arq, self.tmp / "link.json")
        c.nomes_usuarios(self.AND)
        self.assertEqual({"m0": "Jo", "m1": "Maria"}, json.loads(arq.read_text()))
        self.assertEqual('{"m0": "Jo"}', (self.tmp / "link.json").read_text())


# 10 -----------------------------------------------------------------------------------------------
class DownloadsTests(Base):
    def test_so_olha_sei_pdf(self):
        pdf, dl = self.tmp / "Downloads/sei_pdf", self.tmp / "Downloads"
        pdf.mkdir(parents=True)
        with patch.object(c, "PASTA_PDF", pdf), patch.object(c, "PASTAS_DOWNLOAD", [pdf, dl]), \
                patch.object(c.time, "sleep", lambda s: None):
            antes, inicio = c.pdfs_nas_pastas(), time.time()
            (dl / "do_usuario.pdf").write_bytes(b"%PDF-1.4 do usuario")
            self.assertIsNone(c.download_novo(antes, inicio))
            self.assertTrue((dl / "do_usuario.pdf").exists())
            (pdf / "processo.pdf").write_bytes(b"%PDF-1.4 do SEI")
            self.assertEqual(b"%PDF-1.4 do SEI", c.download_novo(antes, inicio))


# 11 -----------------------------------------------------------------------------------------------
class PosColetaTests(Base):
    def reg(self):
        return {"numero": "N", "unidade": "SEINFRA/GEREST", "em_caixa": True, "andamentos": ANDAM, "observacao": ""}

    def test_erro_vira_erro_do_processo(self):
        reg = self.reg()
        with patch.object(c, "anotar_origem", side_effect=ValueError("quebrou")):
            c.pos_coleta(reg, self.tmp / "p", "SEINFRA/GEREST")
        self.assertIn("Erro na coleta: quebrou", reg["observacao"])

    def test_sessao_perdida_sobe(self):
        for erro in (c.SessaoPerdida("x"), c.SemConexao("x"), c.ListaIncompleta("x"), KeyboardInterrupt()):
            with patch.object(c, "anotar_origem", side_effect=erro), self.assertRaises(type(erro)):
                c.pos_coleta(self.reg(), self.tmp / "p", "SEINFRA/GEREST")


# 12 -----------------------------------------------------------------------------------------------
class AnexosNaCaixaTests(Base):
    def velho(self, nome):
        arq = self.tmp / "cache_anexos" / nome
        arq.parent.mkdir(exist_ok=True)
        arq.write_bytes(b"x")
        t = time.time() - 90 * 86400
        os.utime(arq, (t, t))
        return arq

    def test_manutencao_nao_apaga_anexo_de_processo_na_caixa(self):
        (self.tmp / "estado").mkdir()
        (self.tmp / "unidades/SEINFRA_GERCON/estado").mkdir(parents=True)
        (self.tmp / "estado/a.json").write_text(json.dumps({"numero": "A", "em_caixa": True, "ids": ["1"]}))
        (self.tmp / "estado/b.json").write_text(json.dumps({"numero": "B", "em_caixa": False, "ids": ["2"]}))
        (self.tmp / "unidades/SEINFRA_GERCON/estado/c.json").write_text(json.dumps({"numero": "C", "em_caixa": True, "ids": ["3"]}))
        for n in ("1.pdf", "1_previa.pdf", "2.pdf", "3.dwg", "4.pdf"):
            self.velho(n)
        apagar = sorted(p.name for cat, p in m.candidatos_limpeza() if cat == "anexos antigos guardados")
        self.assertEqual(["2.pdf", "4.pdf"], apagar)

    def test_manutencao_apaga_so_copia_pesada_repetida_e_antiga(self):
        from datetime import datetime
        (self.tmp / "estado").mkdir()
        for dia, procs in (("2026-10-01", ("P", "Q")), ("2026-10-02", ("P",)), ("2026-12-07", ("P",))):
            for proc in procs:
                pasta = self.tmp / "caixa" / dia / f"1_{proc}"
                (pasta / "documentos").mkdir(parents=True)
                for arq in ("processo_completo.txt", "analise.json"):
                    (pasta / arq).write_text("x")
                (pasta / "dados.json").write_text("{}")
        apagar = sorted(str(p.relative_to(self.tmp)) for cat, p in m.candidatos_limpeza(datetime(2026, 12, 8))
                        if cat.startswith("cópias antigas"))
        self.assertEqual(["caixa/2026-10-01/1_P/documentos", "caixa/2026-10-01/1_P/processo_completo.txt",
                          "caixa/2026-10-02/1_P/documentos", "caixa/2026-10-02/1_P/processo_completo.txt"], apagar)

    def test_reaproveitar_do_cache_renova_a_data(self):
        arq = self.velho("7.pdf")
        (self.tmp / "cache_docs").mkdir()
        (self.tmp / "cache_docs/7.json").write_text(json.dumps({"tipo": "pdf", "texto": "texto", "original": str(arq)}))
        asyncio.run(c.ler_um_a_um(None, None, "N", [{"id": "7", "riscado": False}], {}))
        self.assertLess(time.time() - arq.stat().st_mtime, 60)


if __name__ == "__main__":
    unittest.main()
