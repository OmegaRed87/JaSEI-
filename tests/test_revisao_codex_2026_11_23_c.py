import os
import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import sei_caixa as caixa
import sei_calculos as C
import sei_desenho as D
import sei_unidades
from jasei import analise as AN, rotinas as RT

NUMERO = "26.18.000000001-1"
RAIZ = Path(caixa.__file__).resolve().parent


class RevisaoTests(unittest.TestCase):
    def test_a1_gercon_redige_tipo_sem_acervo_pelo_padrao_geral(self):
        perfil = (RAIZ / "unidades/GERCON/perfil.md").read_text()
        redacao = perfil.split("## Redação")[1].split("## Acervo próprio")[0]
        self.assertNotIn("guia_<tipo>.md", redacao)
        self.assertIn("Demais atos sem padrão próprio", redacao)
        self.assertIn("Comunicação Interna", redacao)
        for guia in (RAIZ / "modelos/gercon/guias").glob("guia_*.md"):
            self.assertIn(guia.name, redacao)

    def test_b1_preserva_publicacao_concorrente_e_continuacao(self):
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "analise.json"
            parcial = Path(tmp) / "continua.json"
            parcial.write_text('{"ids":["A"],"continuada":false}')
            with patch.object(RT, "arq_parcial", return_value=parcial):
                for profundidade in ("completa", "triagem", "rápida"):
                    with self.subTest(profundidade=profundidade):
                        arq.write_text('{"profundidade":"triagem","resumo":"anterior"}')
                        vigente = RT.AnaliseVigente(arq)
                        arq.write_text('{"profundidade":"minuciosa"}')
                        publicado = json.dumps({"profundidade": profundidade, "resumo": "novo", "pedido": "Pedido sintético"})
                        arq.write_text(publicado)
                        self.assertEqual(RT.resultado_minuciosa(vigente, NUMERO, "continuar", [], -9), "erro")
                        self.assertEqual(arq.read_text(), publicado)
                        self.assertEqual(parcial.read_text(), '{"ids":["A"],"continuada":false}')

    def test_b2_pedidos_em_outros_processos_entram_na_fila_durante_a_espera(self):
        entrou, liberar = threading.Event(), threading.Event()

        def aguardar(_):
            entrou.set()
            liberar.wait(5)
            return False

        def fundo():
            with sei_unidades.usar("GEREST"):
                RT.minuciosa_de_fundo(NUMERO)

        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta / "analise.json").write_text('{"profundidade":"triagem"}')
            with patch.object(AN, "pasta_do_processo", return_value=pasta), \
                    patch.object(RT, "_documentos_da_pasta", return_value=(None, [])), \
                    patch.object(RT, "estado_parcial", return_value=""), \
                    patch.object(RT, "_minuciosa_de_fundo", return_value="conexao"), \
                    patch.object(RT, "aguardar_conexao", side_effect=aguardar), \
                    patch.object(AN, "achar_claude", return_value=True), \
                    patch.object(AN, "reler_antes_de_analisar"), \
                    patch.object(AN.N, "Painel"), patch.object(AN.N, "tarefa", AN.N.Tarefa()), \
                    patch.object(AN.N, "analise_de_fundo", AN.N.Tarefa()), patch.dict(AN.N.KILL, ativo=False), \
                    patch.object(AN.N, "em_thread", side_effect=lambda alvo, _entregar_tarefa=False: alvo()), \
                    patch.object(AN.N, "BASE", pasta), patch.object(AN.N, "enviar"), \
                    patch.object(AN.FP, "_autorizado", return_value=True), \
                    patch.object(AN, "analisar_processo_agora", return_value=(False, "teste")) as analisar:
                thread = threading.Thread(target=fundo, daemon=True)
                thread.start()
                pedidos = []
                try:
                    self.assertTrue(entrou.wait(2))

                    def pedir(unidade, numero):
                        with sei_unidades.usar(unidade):
                            AN.tarefa_claude("Teste", "", numero, "analisar-minucioso.md", "analise.json", Mock())

                    for unidade, numero in (("GERCON", NUMERO), ("GEREST", "26.18.000000002-1")):
                        pedido = threading.Thread(target=pedir, args=(unidade, numero), daemon=True)
                        pedidos.append(pedido)
                        pedido.start()
                        pedido.join(1)
                        self.assertFalse(pedido.is_alive())
                    analisar.assert_not_called()
                    with AN.FP.trava:
                        self.assertEqual([p.unidade for p in AN.FP.pendentes], ["GERCON", "GEREST"])
                        worker = AN.FP.worker
                    with sei_unidades.usar("GEREST"):
                        self.assertTrue(RT.trava_processo(NUMERO).locked())
                    self.assertTrue(RT.FUNDO_TRAVA.locked())
                    liberar.set()
                    worker.join(timeout=3)
                    self.assertFalse(worker.is_alive())
                    self.assertEqual([c.args[0] for c in analisar.call_args_list],
                                     [NUMERO, "26.18.000000002-1"])
                finally:
                    liberar.set()
                    thread.join(timeout=5)
                    for pedido in pedidos:
                        pedido.join(timeout=5)
                    AN.FP.esvaziar()
                    with AN.FP.trava:
                        worker = AN.FP.worker
                    if worker:
                        worker.join(timeout=3)
                        self.assertFalse(worker.is_alive())
                    self.assertFalse(thread.is_alive())
                    self.assertFalse(any(pedido.is_alive() for pedido in pedidos))

    def test_b5_journal_omite_aviso_ate_evento_estruturado(self):
        prefixo = "nov 23 04:04:00 dispositivo python[42]: "
        cabecalho = f"[profunda fundo] {NUMERO}: "
        evento = f"[profunda fundo] {NUMERO} · código=0 · ok=True · limite=False · 30s"
        linhas = [prefixo + cabecalho + "resposta", prefixo + "aviso: RESPOSTA SINTÉTICA",
                  "nov 23 04:04:00 dispositivo outro[43]: mensagem", prefixo + evento]
        self.assertEqual(RT._journal_para_dossie("\n".join(linhas)).splitlines(),
                         [prefixo + cabecalho + "[saída omitida]", *linhas[2:]])
        for data in ("nov 23 04:05:01", "nov 24 04:04:00"):
            retomada = f"{data} dispositivo python[42]: aviso: evento posterior"
            self.assertIn(retomada, RT._journal_para_dossie("\n".join([*linhas[:2], retomada])))

    def test_c1_desenho_normaliza_espessura_no_greide_e_nas_camadas(self):
        estacas = [dict(dist_m=20*k, cota_terreno=100, cota_greide=100.85) for k in range(2)]
        desenho = dict(estacas=estacas, espessura_cm="0,40 m")
        self.assertEqual(D.greide(desenho), D.greide(dict(desenho, espessura_cm=40)))
        camadas = lambda esp: D.camadas({"secoes": [{"camadas": [{"camada": "base", "espessura_cm": esp}]}]})
        self.assertEqual(camadas("400 mm"), camadas(40))

    def test_c2_volume_nao_comprova_vazao(self):
        for entrada, esperado in (("0,03 m³", None), ("0,03 m/s", None), ("0,03 m³/s", 30),
                                   ("30 L/s", 30), ("30", 30), (30, 30)):
            with self.subTest(entrada=entrada):
                lancamento = dict(tipologia="sarjeta", dn_mm=100, q_ls=entrada)
                sec = C.conferir_lancamentos(C.Conferencia(), {"ligacao_predial": True, "lancamentos": [lancamento]})
                self.assertEqual(sec["tabela"][0]["Q (L/s)"], esperado)
                if esperado is None:
                    self.assertFalse(any(i["status"] == "OK" for i in sec["itens"]))
                    self.assertTrue(any(i["status"] == "INTERNO" and "unidade" in i["texto"] for i in sec["itens"]))

    def test_c3_cruzamento_interno_exige_greide_nos_dois_lados(self):
        for jusante, esperado in ((None, "ALERTA"), (99.8, None), (100.2, "OK")):
            with self.subTest(jusante=jusante):
                estacas = [dict(estaca=str(k), dist_m=20*k, cota_terreno=100, cota_greide=g)
                           for k, g in enumerate((100.2, 100, jusante))]
                via = dict(via="Rua Alfa", estacas=estacas, cruzamentos=[dict(estaca="1", via="Rua Beta", captacao=True)])
                conf = C.Conferencia()
                C.conferir_terraplenagem(conf, {"terraplenagem": {"vias": [via]}})
                self.assertEqual([i["status"] for i in conf.secoes[0]["itens"] if "Ponto baixo no cruzamento" in i["texto"]],
                                 [esperado] if esperado else [])


@unittest.skipIf(caixa.fitz is None, "PyMuPDF indisponível")
class ImagensTests(unittest.TestCase):
    def test_b3_vista_e_recortes_da_mesma_folha_com_cache(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            docs = pasta / "documentos"
            docs.mkdir()
            pdf = pasta / "prancha.pdf"
            with caixa.fitz.open() as fonte:
                for rgb in ((1, 0, 0), (0, 0, 1)):
                    pg = fonte.new_page(width=1400, height=1400)
                    pg.draw_rect(pg.rect, color=rgb, fill=rgb)
                fonte.save(pdf)
            texto = docs / "001_prancha.txt"
            texto.write_text("--- página 1 do PDF ---\n--- página 2 do PDF ---\n")
            d = dict(id="A", ordem=1, tipo="pdf", arquivo=texto.name, original=str(pdf), desenho=True)
            reg = {"documentos": [d]}
            caixa.gerar_imagens(reg, pasta, maximo=1)
            texto.write_text("--- página 1 do PDF ---\n--- página 2 do PDF (OCR) ---\n")
            caixa.gerar_imagens(reg, pasta, integral=True)

            def cor(nome):
                pix = caixa.fitz.Pixmap(str(docs / nome))
                return pix.pixel(pix.width // 2, pix.height // 2)[:3]

            self.assertEqual(cor(d["imagens"][0]), (0, 0, 255))
            self.assertEqual(cor(d["imagens"][2]), (0, 0, 255))
            self.assertEqual(d["imagens"][:2], ["001_img_p2.png", "001_img_p1.png"])
            novo_pdf = pasta / "substituto.pdf"
            with caixa.fitz.open() as fonte:
                pg = fonte.new_page(width=1400, height=1400)
                pg.draw_rect(pg.rect, color=(0, 1, 0), fill=(0, 1, 0))
                fonte.save(novo_pdf)
            novo_pdf.replace(pdf)
            caixa.gerar_imagens(reg, pasta, integral=True)
            self.assertEqual([cor(nome) for nome in d["imagens"]], [(0, 255, 0)] * 5)

    def test_hardlink_da_fonte_nao_refaz_imagens(self):
        # revisão do Claude: ctime/inode mudam com hardlink entre unidades; as imagens devem ser reaproveitadas
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            docs = pasta / "documentos"
            docs.mkdir()
            pdf = pasta / "prancha.pdf"
            with caixa.fitz.open() as fonte:
                fonte.new_page(width=600, height=800)
                fonte.save(pdf)
            texto = docs / "001_prancha.txt"
            texto.write_text("--- página 1 do PDF ---\n")
            d = dict(id="A", ordem=1, tipo="pdf", arquivo=texto.name, original=str(pdf), desenho=True)
            caixa.gerar_imagens({"documentos": [d]}, pasta, integral=True)
            png = docs / d["imagens"][0]
            antes = png.stat().st_ino
            os.link(pdf, pasta / "outra_unidade.pdf")
            caixa.gerar_imagens({"documentos": [d]}, pasta, integral=True)
            self.assertEqual(antes, (docs / d["imagens"][0]).stat().st_ino)

    def test_b4_original_valido_substitui_previa_corrompida(self):
        with TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            pasta = raiz / "caixa" / "2026-11-23" / caixa.slug(NUMERO)
            docs = pasta / "documentos"
            docs.mkdir(parents=True)
            previa = raiz / "previa.pdf"
            previa.write_text("PDF sintético interrompido")
            original = raiz / "original.pdf"
            with caixa.fitz.open() as pdf:
                for _ in range(2):
                    pdf.new_page(width=100, height=100)
                pdf.save(original)
            (docs / "001_anexo.txt").write_text("[PDF de 2 página(s) com pouco ou nenhum texto]\n")
            d = dict(id="A", ordem=1, tipo="digitalizado", arquivo="001_anexo.txt",
                     previa=str(previa), nome="Anexo sintético")
            reg = {"numero": NUMERO, "unidade": "SEINFRA/GEREST", "andamentos": [], "documentos": [d]}
            (pasta / "dados.json").write_text(json.dumps(reg))
            cache = raiz / "cache_docs"
            cache.mkdir()
            (cache / "A.json").write_text(json.dumps({"original": str(original)}))
            with patch.object(caixa, "BASE", raiz), patch.object(caixa.sei_unidades, "raiz", return_value=raiz):
                self.assertEqual(caixa.mais_imagens(NUMERO, integral=True), 2)
            gravado = json.loads((pasta / "dados.json").read_text())
            self.assertEqual(gravado["documentos"][0]["original"], str(original))
