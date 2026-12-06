"""Regressões da 7ª revisão, com arquivos e chamadas externas simulados."""
import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import jasei.analise as AN
import jasei.nucleo as N
import jasei.rotinas as RT
import sei_caixa
import sei_calculos
import sei_unidades

BASE = Path(__file__).resolve().parents[1]
NUMERO = "26.18.000000001-1"


class RegrasTests(unittest.TestCase):
    def test_a1_minuciosa_de_outra_unidade(self):
        regra = (BASE / ".claude/regras/analise_de_outra_unidade.md").read_text()
        minuciosa = next((linha for linha in regra.splitlines() if linha.startswith("- **Minuciosa.**")), "")
        self.assertIn("Leia o processo inteiro", minuciosa)
        self.assertIn("minuciosa com cobertura completa", minuciosa)
        self.assertIn('"profundidade": "minuciosa"', minuciosa)
        self.assertIn("efetivamente reaproveitou", minuciosa)
        rapida = next(linha for linha in regra.splitlines() if linha.startswith("- **Rápida ou completa.**"))
        self.assertIn("Mantenha a profundidade da anterior", rapida)
        self.assertNotIn("está cumprida pela análise da outra unidade", regra)

    def test_a2_conformidade_da_minuta_segue_perfil(self):
        comando = (BASE / ".claude/commands/redigir-documento.md").read_text()
        conformidade = next(linha for linha in comando.splitlines() if linha.lstrip().startswith('- "conformidade_seinfra"'))
        self.assertIn("use o artigo do perfil", conformidade)
        self.assertIn("modelo do perfil ativo", conformidade)
        self.assertIn("somente na GEREST", conformidade)
        self.assertNotIn("art. 23", conformidade)


class ProgramacaoTests(unittest.TestCase):
    def test_b1_fila_preserva_unidade_e_chat(self):
        from jasei import fila_pedidos as fila

        vistos = []

        def analisar(*args, **kwargs):
            vistos.append((sei_unidades.ativa(), N.chat_atual()))
            return True, ""

        with TemporaryDirectory() as pasta, contextlib.ExitStack() as pilha:
            for ajuste in (
                patch.object(N, "BASE", Path(pasta)),
                patch.object(N, "tarefa", N.Tarefa()), patch.dict(N.KILL, ativo=False),
                patch.dict(vars(N.ATUAL)), patch.object(N, "enviar"), patch.object(N, "api"),
                patch.object(N, "evento"), patch.object(N, "Painel"),
                patch.object(AN.US, "nivel_de", return_value="admin"),
                patch.object(AN.US, "unidades_do_chat", return_value=["GERCON", "GEREST"]),
                patch.object(AN.US, "pode_ver_processo", return_value=True),
                patch.object(AN, "achar_claude", return_value="claude"),
                patch.object(AN, "pasta_do_processo", return_value=Path(pasta)),
                patch.object(AN, "reler_antes_de_analisar"),
                patch.object(AN, "analisar_processo_agora", side_effect=analisar),
                patch.object(N, "PLANO_APOS_ANALISE", False),
                patch.object(RT.CM, "enviar_resumo"),
                patch.object(RT.CM, "enviar_relatorio_conferencia"),
                patch.object(RT.CM, "avisar_pranchas"),
            ):
                pilha.enter_context(ajuste)
            N.tarefa.ocupar("rotina")
            for unidade, chat in (("GERCON", 2), ("GERCON", 3), ("GEREST", 4)):
                with sei_unidades.usar(unidade):
                    N.ATUAL.chat = chat
                    AN.analise_minuciosa(NUMERO)
            worker = fila.worker
            N.tarefa.liberar()
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())
            with fila.trava:
                self.assertTrue(fila.trava.wait_for(lambda: not N.tarefa.ocupada(), timeout=3))
        self.assertEqual(vistos, [("GERCON", 2), ("GERCON", 3), ("GEREST", 4)])

    @contextlib.contextmanager
    def tentativa(self):
        with TemporaryDirectory() as tmp, contextlib.ExitStack() as pilha:
            pasta = Path(tmp)
            arq = pasta / "analise.json"
            estado = pasta / "parcial.json"
            arq.write_bytes(b'{ "profundidade": "minuciosa", "resumo": "sintese" }\n')
            (pasta / "dados.json").write_text('{"documentos": [{"id": "1"}]}')
            for obj, valores in (
                (AN, {"achar_claude": Mock(return_value=True), "pasta_do_processo": lambda _: pasta,
                      "instrucao_de": Mock(return_value="Minuciosa"), "carimbar_modelo": Mock(),
                      "aplicar_calculos": Mock(), "comando_claude": Mock(), "ambiente_claude": Mock()}),
                (N, {"tarefa": Mock(parar=False), "enviar": Mock(), "evento": Mock()}),
                (RT, {"arq_parcial": lambda _: estado, "falha_de_conexao": Mock(return_value=False)}),
                (RT.Q, {"cota_permite": Mock(return_value=(True, "")), "registrar_uso_claude": Mock()}),
            ):
                for nome, valor in valores.items():
                    pilha.enter_context(patch.object(obj, nome, valor))
            for d in (N.KILL, RT.FUNDO, RT.MINUC):
                pilha.enter_context(patch.dict(d))
            N.KILL["ativo"] = False
            yield arq, estado

    def test_b2_saida_zero_sem_nova_gravacao_preserva_analise_e_estado(self):
        with self.tentativa() as (arq, estado), patch.object(AN, "rodar_claude", return_value=(0, "")):
            original = arq.read_bytes()
            for continuacao in (None, b'{"ids":["1"], "continuada":false}'):
                if continuacao:
                    estado.write_bytes(continuacao)
                ok, erro = AN.analisar_processo_agora(NUMERO, comando="analisar-minucioso.md")
                self.assertFalse(ok)
                self.assertIn("terminou sem resultado", erro)
                self.assertEqual(arq.read_bytes(), original)
                self.assertEqual(estado.read_bytes() if estado.exists() else None, continuacao)
            N.enviar.assert_not_called()

    def test_b3_rascunhos_interrompidos_sao_descartados(self):
        casos = (("queda", -9, False, "erro"), ("parada", 0, True, "parado"),
                 ("limite", 0, False, "limite"), ("teto", 1, False, "erro"))
        for causa, codigo, parado, esperado in casos:
            with self.subTest(causa=causa), self.tentativa() as (arq, estado):
                original = arq.read_bytes()
                continuacao = b'{"ids":["1"], "continuada":false}'
                estado.write_bytes(continuacao)
                proc = Mock(returncode=codigo)
                def resposta(**kwargs):
                    arq.write_text('{"profundidade":"minuciosa","resumo":"rascunho"}')
                    if parado:
                        RT.FUNDO["parado"] = True
                    texto = {"limite": "usage limit reached", "teto": "budget exceeded"}.get(causa, "sintético")
                    return json.dumps({"result": texto, "total_cost_usd": 1}), ""
                proc.communicate.side_effect = resposta
                with (patch.object(RT.Q.CC, "arq", return_value=arq.parent / "contas_claude.json"),
                      patch.object(RT.Q, "ler_cota", return_value={}), patch.dict(RT.Q.PLANO, {"dados": {}, "ts": 0, "ok": None, "rodando": False}, clear=True),
                      patch.object(RT.subprocess, "Popen", return_value=proc), patch.object(AN, "marcar_interrompida")):
                    self.assertEqual(RT._minuciosa_de_fundo(None, NUMERO, "continua", arq.parent), esperado)
                self.assertEqual(arq.read_bytes(), original)
                self.assertEqual(estado.read_bytes(), continuacao)
                N.enviar.assert_not_called()

    def test_b4_motivo_exige_prefixo_e_causa(self):
        with TemporaryDirectory() as tmp:
            for motivo, aceito in (("não está indisponível: será lido", False), ("indisponível:  ", False),
                                   ("ilegível mesmo com OCR", False), ("INDISPONIVEL: PDF corrompido", True)):
                with self.subTest(motivo=motivo):
                    cobertura = dict(documentos_total=1, documentos_lidos=0, pranchas_total=0, pranchas_conferidas=0,
                                     nao_lidos=[{"documento": "Anexo A", "motivo": motivo}])
                    self.assertEqual(RT.cobertura_suficiente({"cobertura": cobertura}, Path(tmp)), aceito)

    def test_b7_journal_preserva_evento_apos_resposta_antiga(self):
        prefixo = "nov 23 04:04:00 dispositivo python[42]: "
        antiga = f"[profunda fundo] {NUMERO}: "
        evento = f"[profunda fundo] {NUMERO} · código=0 · ok=True · limite=False · 30s"
        entrada = ["(texto livre)", "[texto livre]", antiga + "Resposta curta", "(continuação da resposta)", evento]
        log = RT._journal_para_dossie("\n".join(prefixo + linha for linha in entrada))
        self.assertEqual(log.splitlines(), [prefixo + antiga + "[saída omitida]", prefixo + evento])


@unittest.skipIf(sei_caixa.fitz is None, "PyMuPDF indisponível")
class ImagensTests(unittest.TestCase):
    def pdf(self, caminho, n, lado=100):
        with sei_caixa.fitz.open() as pdf:
            for _ in range(n):
                pdf.new_page(width=lado, height=lado)
            pdf.save(caminho)

    def anexo(self, pasta):
        previa = pasta / "previa.pdf"
        (pasta / "documentos").mkdir(parents=True)
        self.pdf(previa, 8)
        (pasta / "documentos/001_anexo.txt").write_text("[PDF de 12 página(s) com pouco ou nenhum texto]\n")
        return {"id": "A", "ordem": 1, "tipo": "digitalizado", "arquivo": "001_anexo.txt",
                "previa": str(previa), "nome": "Anexo sintético"}

    def test_b5_previa_cortada_pelo_total_explicito(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            d = self.anexo(pasta)
            self.assertEqual(sei_caixa.previas_cortadas({"documentos": [d]}, pasta, integral=True), ["A"])

    def test_b6_quadrantes_por_folha_grande(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta / "documentos").mkdir()
            pdf = pasta / "prancha.pdf"
            self.pdf(pdf, 2, 1500)
            d = {"id": "B", "ordem": 1, "tipo": "pdf", "arquivo": "001_prancha.txt",
                 "original": str(pdf), "desenho": True}
            for _ in range(2):
                sei_caixa.gerar_imagens({"documentos": [d]}, pasta, integral=True)
                self.assertEqual(d["imagens"], ["001_img_p1.png", "001_img_p2.png"] +
                                 [f"001_img_p{p}_q{q}.png" for p in (1, 2) for q in range(1, 5)])
            self.assertTrue(all((pasta / "documentos" / x).is_file() for x in d["imagens"]))

    def test_b8_segundo_preparo_usa_original_recuperado(self):
        with TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            pasta = raiz / "caixa" / "2026-11-23" / sei_caixa.slug(NUMERO)
            d = self.anexo(pasta)
            (pasta / "documentos" / d["arquivo"]).write_text("\n".join(f"--- página {i} do PDF ---" for i in range(1, 13)))
            reg = {"numero": NUMERO, "unidade": "SEINFRA/GEREST", "documentos": [d], "andamentos": []}
            (pasta / "dados.json").write_text(json.dumps(reg))
            with patch.object(sei_caixa, "BASE", raiz), patch.object(sei_unidades, "raiz", return_value=raiz):
                with contextlib.redirect_stdout(io.StringIO()) as log:
                    self.assertEqual(sei_caixa.mais_imagens(NUMERO, integral=True), 8)
                self.assertIn("CORTADAS: A", log.getvalue())
                original = raiz / "original.pdf"
                self.pdf(original, 12)
                (raiz / "cache_docs").mkdir()
                (raiz / "cache_docs/A.json").write_text(json.dumps({"original": str(original)}))
                with contextlib.redirect_stdout(io.StringIO()) as log:
                    self.assertEqual(sei_caixa.mais_imagens(NUMERO, integral=True), 12)
                self.assertNotIn("CORTADAS", log.getvalue())
                gravado = json.loads((pasta / "dados.json").read_text())["documentos"][0]
                self.assertEqual(gravado["original"], str(original))
                self.assertEqual(len(gravado["imagens"]), 12)


class TecnicaTests(unittest.TestCase):
    def itens(self, entrada, secao):
        resultado, _ = sei_calculos.conferir(entrada)
        return next(s["itens"] for s in resultado["secoes"] if s["id"] == secao)

    def test_c1_ok_agregado_exige_dn_e_q_validos(self):
        for dados, ok in (({}, False), ({"dn_mm": 100}, False), ({"q_ls": 20}, False),
                          ({"dn_mm": -1, "q_ls": 10}, False), ({"dn_mm": 50, "q_ls": -1}, False),
                          ({"dn_mm": 100, "q_ls": "0,02 m³/s"}, True)):
            with self.subTest(dados=dados):
                itens = self.itens({"ligacao_predial": True, "lancamentos": [{"tipologia": "sarjeta"} | dados]},
                                   "lancamentos")
                self.assertEqual(any(i["status"] == "OK" for i in itens), ok)

    def test_c2_espessuras_normalizadas_para_cm(self):
        estacas = [{"estaca": str(i), "dist_m": i * 20, "cota_terreno": 100, "cota_greide": 100.85}
                   for i in range(2)]
        for esp in (40, "0,40 m", "400 mm"):
            with self.subTest(esp=esp):
                via = {"via": "Via sintética", "estacas": estacas, "espessura_pavimento_cm": esp}
                pav = {"via": via["via"], "camadas": [{"tipo": "base", "espessura_cm": "400 mm"}]}
                itens = self.itens({"terraplenagem": {"vias": [via]}, "pavimento": [pav]}, "terraplenagem")
                self.assertFalse(any("acima de 50 cm" in i["texto"] or "diferente da seção tipo" in i["texto"]
                                     for i in itens))

    def test_c3_captacao_ausente_no_inventario_pede_confirmacao(self):
        estacas = [{"estaca": str(i), "dist_m": i * 20, "cota_terreno": g, "cota_greide": g}
                   for i, g in enumerate((100.2, 100, 100.2))]
        for captacao, status, trecho in (({}, "VERIFICAR", "existente ou projetada"),
                                         ({"captacao": False}, "VERIFICAR", "obrigatório locar"),
                                         ({"captacao": True}, "OK", "com captação")):
            with self.subTest(captacao=captacao):
                via = {"estacas": estacas, "cruzamentos": [{"estaca": "1", "via": "Via B"} | captacao]}
                item = next(i for i in self.itens({"terraplenagem": {"vias": [via]}}, "terraplenagem")
                            if "Ponto baixo" in i["texto"])
                self.assertEqual(item["status"], status)
                self.assertIn(trecho, item["texto"])
