import json
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import sei_caixa as CX
import sei_calculos as C
import sei_desenho as D
import sei_unidades
from jasei import analise as AN, cota_claude as Q, rotinas as RT


NUMERO = "26.18.000000001-1"


class Programacao(unittest.TestCase):
    def test_a1_comando_explica_os_tres_estados_da_posicao(self):
        caminho = Path(C.__file__).resolve().parent / ".claude/commands/conferir-calculos.md"
        regra = next(linha for linha in caminho.read_text().splitlines() if "grave `\"fora_da_via\"" in linha)
        self.assertIn('`"fora_da_via": true`', regra)
        self.assertIn('`"fora_da_via": false`', regra)
        self.assertIn("omita a chave", regra)
        trecho = dict(pv_mont="PV A", pv_jus="LANÇAMENTO", dn=600, extensao=20, cota_fundo_mont=99,
                      cota_fundo_jus=98.8, cota_terreno_mont=101, cota_terreno_jus=99.8, q_proj_ls=10)
        for local, esperado in (({}, "ALERTA"), ({"fora_da_via": True}, "ALERTA"), ({"fora_da_via": False}, "VERIFICAR")):
            conf = C.Conferencia()
            C.conferir_rede(conf, {"rede": [trecho | local]})
            self.assertEqual([i["status"] for i in conf.secoes[0]["itens"]
                              if "na chegada ao lançamento" in i["texto"]], [esperado])

    def test_a2_comando_avulso_pede_imagens_integrais(self):
        with TemporaryDirectory() as tmp, patch.object(AN, "aviso_roteiro", return_value=""), \
             patch.object(AN, "aviso_injecao", return_value=""), \
             patch.object(AN.subprocess, "run", return_value=SimpleNamespace(stdout="IMAGENS: 81")) as preparo:
            AN.instrucao_de("conferir-calculos.md", NUMERO, Path(tmp))
            self.assertEqual(preparo.call_args.args[0][2:], ["--mais-imagens", NUMERO, "--integral"])
            preparo.reset_mock()
            AN.instrucao_de("analisar-processo.md", NUMERO, Path(tmp))
            preparo.assert_not_called()

    def test_b1_restaura_ausente_ou_raiz_invalida_e_revalida(self):
        anterior = b'{"profundidade":"completa","resumo":"publicada"}'
        novo = b'{"profundidade":"rapida","resumo":"concorrente"}'
        with TemporaryDirectory() as tmp, RT.trava_processo(NUMERO):
            arq = Path(tmp) / "analise.json"
            for rascunho in (None, b"[]", b"17", b"null"):
                with self.subTest(rascunho=rascunho):
                    arq.write_bytes(anterior)
                    vigente = RT.AnaliseVigente(arq)
                    if rascunho is None:
                        arq.unlink()
                    else:
                        arq.write_bytes(rascunho)
                    self.assertEqual(RT.resultado_minuciosa(vigente, NUMERO, "", [], -9), "erro")
                    self.assertTrue(arq.exists())
                    self.assertEqual(arq.read_bytes(), anterior)
            arq.unlink()

            def publicar(versao):
                arq.write_bytes(novo)
                return revalidar(versao)

            revalidar = vigente._ainda_e
            with patch.object(vigente, "_ainda_e", side_effect=publicar) as checagem:
                vigente.restaurar()
            checagem.assert_called_once_with(None)
            self.assertEqual(arq.read_bytes(), novo)

    @unittest.skipIf(CX.fitz is None, "PyMuPDF indisponível")
    def test_b2_troca_fonte_refaz_vista_e_quadrantes(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            docs = pasta / "documentos"
            docs.mkdir()
            previa, original = pasta / "previa.pdf", pasta / "original.pdf"
            for caminho, cor in ((previa, (1, 0, 0)), (original, (0, 0, 1))):
                with CX.fitz.open() as pdf:
                    folha = pdf.new_page(width=1400, height=1300)
                    folha.draw_rect(folha.rect, fill=cor)
                    pdf.save(caminho)
            (docs / "001.txt").write_text("Prancha")
            doc = dict(id="A", ordem=1, tipo="pdf", desenho=True, arquivo="001.txt", previa=str(previa))
            reg = dict(numero=NUMERO, documentos=[doc])
            CX.gerar_imagens(reg, pasta, integral=True)
            imagens = {p.name: p.read_bytes() for p in docs.glob("001_img_*.png")}
            self.assertTrue(any("_q" in nome for nome in imagens))
            doc["original"] = str(original)
            CX.gerar_imagens(reg, pasta, integral=True)
            self.assertEqual(imagens.keys(), {p.name for p in docs.glob("001_img_*.png")})
            for nome, antiga in imagens.items():
                self.assertNotEqual((docs / nome).read_bytes(), antiga, nome)
            inodes = {nome: (docs / nome).stat().st_ino for nome in imagens}
            alias = pasta / "original_de_outra_unidade.pdf"
            os.link(original, alias)
            doc["original"] = str(alias)
            CX.gerar_imagens(reg, pasta, integral=True)
            self.assertEqual({nome: (docs / nome).stat().st_ino for nome in imagens}, inodes)

    def test_b3_teto_persiste_na_janela_e_sonda_pode_renovar(self):
        agora = datetime(2026, 11, 23, 14)
        fim = agora + timedelta(hours=2)
        cota = {"fim": fim.isoformat(), "leituras_janela": [
            {"em": (agora - timedelta(minutes=31)).isoformat(), "pct": .75, "fim": fim.isoformat()},
            {"em": agora.isoformat(), "pct": "inválida", "fim": fim.isoformat()}]}
        with patch.object(Q, "ler_cota", return_value=cota), patch.object(Q.N, "PROTEGER_COTA", True), \
             patch.object(Q, "_janela_sem_leitura_avisada", None), \
             patch.object(Q.N, "evento") as evento, patch.object(Q, "ler_uso_pelo_claude_code",
             return_value={"ok": True, "sessao_pct": .69}) as sonda, \
             patch.object(Q, "registrar_leitura_plano", return_value=True), patch.dict(Q.PLANO, rodando=False):
            self.assertFalse(Q.cota_permite(agora, regra_manha=False)[0])
            self.assertTrue(Q.ler_plano_auto(forcar=True))
            sonda.assert_called_once()
            self.assertTrue(Q.cota_permite(fim, regra_manha=False)[0])
            cota["leituras_janela"].append({"em": agora.isoformat(), "pct": .69, "fim": fim.isoformat()})
            self.assertTrue(Q.cota_permite(agora, regra_manha=False)[0])
            cota["leituras_janela"].clear()
            for minutos in (1, 6, 11):
                self.assertTrue(Q.cota_permite(agora + timedelta(minutes=minutos), regra_manha=False)[0])
            aviso = "teto_janela_sem_leitura_recente"
            self.assertEqual(sum(c.kwargs.get("etapa") == aviso for c in evento.call_args_list), 1)
            cota["fim"] = (fim + timedelta(hours=5)).isoformat()
            self.assertTrue(Q.cota_permite(fim, regra_manha=False)[0])
            self.assertEqual(sum(c.kwargs.get("etapa") == aviso for c in evento.call_args_list), 2)

    def test_b4_candidatas_por_unidade_e_numero_em_ambos_os_planos(self):
        with TemporaryDirectory() as tmp, sei_unidades.usar("GERCON"):
            pasta = Path(tmp)
            (pasta / "analise.json").write_text('{"profundidade":"triagem","classificacao":"Análise/aprovação de projeto"}')
            (pasta / "dados.json").write_text(json.dumps({"numero": NUMERO, "em_caixa": True}))
            resumo = SimpleNamespace(pastas_da_caixa=lambda: [pasta],
                                     profundidade_de=lambda a: a.get("profundidade"),
                                     prioridade_de=lambda a, reg=None: "", ORDEM_PRIORIDADE={})
            tarefa = RT.N.Tarefa()
            digitos = RT.so_digitos(NUMERO)
            with patch.multiple(RT, correcoes_pendentes=lambda: set(), ler_profundas=lambda: {},
                                pastas_recentes=lambda: {}, estado_parcial=lambda *a: "",
                                dias_sem_andamento=lambda reg: 1), \
                 patch.object(AN, "ler_interrompidas", return_value=set()), \
                 patch.object(RT.N, "modulo_resumo", return_value=resumo), patch.object(RT.N, "tarefa", tarefa):
                for unidade, esperado in (("GEREST", [NUMERO]), ("GERCON", [])):
                    with patch.dict(RT.FUNDO, atual=NUMERO, chave=(unidade, digitos)):
                        self.assertEqual(RT._candidatos_da_unidade(), esperado)
                    with sei_unidades.usar(unidade):
                        tarefa.nome = f"análise de {digitos}"
                    self.assertEqual(RT._candidatos_da_unidade(), esperado)
                    tarefa.liberar()
                with patch.object(sei_unidades, "perfis", return_value={"GERCON": {}}):
                    tarefa.nome = f"análise de {digitos}"
                    self.assertEqual(RT._candidatos_da_unidade(), [])


class Tecnica(unittest.TestCase):
    def test_c1_dn_incompativel_ou_nao_positivo_sem_ok(self):
        for dn, esperado in (("80 mm", 80), ("80 m²", None), ("80 L/s", None), (-1, None), (0, None)):
            with self.subTest(dn=dn):
                sec = C.conferir_lancamentos(C.Conferencia(), {"ligacao_predial": True, "lancamentos": [
                    {"tipologia": "sarjeta", "dn_mm": dn, "q_ls": "0,01 m³/s"}]})
                self.assertEqual(sec["tabela"][0]["DN (mm)"], esperado)
                self.assertEqual(any(i["status"] == "OK" for i in sec["itens"]), esperado is not None)
                if esperado is None:
                    self.assertTrue(any("DN não verificado" in i["texto"] for i in sec["itens"]))

    def test_c2_cruzamento_em_patamar_minimo_e_bordas(self):
        for cotas, esperados in (([101, 100, 101, 102], ["VERIFICAR"]), ([101, 100, 100, 101], ["VERIFICAR"]),
                                 ([101, 100, 100, 99], []), ([101, 100, 100, None], ["ALERTA"]),
                                 ([101, 100, 100], ["ALERTA"])):
            with self.subTest(cotas=cotas):
                conf = C.Conferencia()
                estacas = [dict(estaca=str(i), dist_m=i * 20, cota_greide=g, cota_terreno=100)
                           for i, g in enumerate(cotas)]
                via = dict(via="Rua Alfa", estacas=estacas,
                           cruzamentos=[dict(estaca="1", via="Rua Beta", captacao=False)])
                C.conferir_terraplenagem(conf, {"terraplenagem": {"vias": [via]}})
                self.assertEqual([i["status"] for i in conf.secoes[0]["itens"] if "Ponto baixo" in i["texto"]],
                                 esperados)

    def test_c3_espessura_invalida_sem_ok_agregado_e_sem_escala(self):
        for valor in ("400 mm", "0,4 m", 40):
            self.assertEqual(C.espessura_cm(valor), 40)
        for valor in ("40 m²", -40, 0, float("inf"), True):
            with self.subTest(valor=valor):
                self.assertIsNone(C.espessura_cm(valor))
                camadas = [dict(camada="revestimento", material="CBUQ", espessura_cm=10),
                           dict(camada="base", material="brita graduada", espessura_cm=40),
                           dict(camada="base", material="brita graduada", espessura_cm=valor)]
                conf = C.Conferencia()
                C.conferir_pavimento(conf, {"pavimento": [dict(via="Rua Alfa", N=1e6, cbr_subleito=10,
                                                             camadas=camadas)]})
                itens = conf.secoes[0]["itens"]
                self.assertTrue(any("Espessura inválida" in i["texto"] for i in itens))
                self.assertFalse(any(i["status"] == "OK" and "inequação" in i["texto"] for i in itens))
                self.assertIn("espessura inválida", D.camadas({"secoes": [{"camadas": camadas}]}))
                estacas = [dict(estaca=str(i), dist_m=i * 20, cota_greide=100, cota_terreno=99)
                           for i in range(2)]
                conf = C.Conferencia()
                C.conferir_terraplenagem(conf, {"terraplenagem": {"vias": [
                    dict(via="Rua Alfa", estacas=estacas, espessura_pavimento_cm=valor)]}})
                self.assertTrue(any("Espessura do pavimento inválida" in i["texto"] for i in conf.secoes[0]["itens"]))
                svg = D.greide(dict(via="Rua Alfa", estacas=estacas, espessura_cm=valor))
                self.assertIn("Espessura do pavimento inválida", svg)
                self.assertNotIn("stroke-dasharray", svg)

    def test_c4_litros_por_segundo_e_entrada_invalida(self):
        def conferir(valor):
            return C.conferir_bueiros(C.Conferencia(), {"bueiros": [
                dict(tipo="celular", base_m=1, altura_m=1, q_m3s=valor, hw_montante_m=1)]})

        controle = conferir(1)
        self.assertEqual(controle["tabela"][0]["Carga necessária (m)"], 0.13)
        self.assertEqual(conferir("1000 L/s"), controle)
        for valor in (-1, 0, float("inf"), float("nan"), "80 m²", True):
            with self.subTest(valor=valor):
                sec = conferir(valor)
                self.assertFalse(sec["tabela"])
                self.assertTrue(any("Vazão de projeto inválida" in i["texto"] for i in sec["itens"]))
