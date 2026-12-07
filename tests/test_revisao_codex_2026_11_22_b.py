import json
import math
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import ANY, patch
from zipfile import ZipFile

import openpyxl
import sei_bot
import sei_calculos as C
import sei_desenho as S
import sei_dwg as D
import sei_manutencao as M
import sei_orcamento as O
import sei_tubos
from jasei import analise as AN, cota_claude as Q, pergunte as P, rotinas as R, roteador as A


def trecho(mont, jus, **dados):
    return {"pv_mont": mont, "pv_jus": jus, "extensao": 50, "dn": 600,
            "cota_fundo_mont": 10, "cota_fundo_jus": 9, "cota_terreno_mont": 12,
            "cota_terreno_jus": 11, **dados}


def secao(chave, entrada):
    return next(s for s in C.conferir({chave: entrada})[1].secoes if s["id"] == chave)


class Tecnica(unittest.TestCase):
    def test_continuidade_vazoes_sem_area(self):
        s = secao("rede", [trecho("A", "C", q_proj_ls=100), trecho("B", "C", q_proj_ls=200),
                           trecho("C", "D", q_proj_ls=100)])
        self.assertEqual(s["tabela"][-1]["Q norma (L/s)"], 300)
        self.assertTrue(any(i["status"] == "VERIFICAR" and "diferença de 200,0" in i["texto"] for i in s["itens"]))

    def test_unidade_vazao_declarada(self):
        s = secao("rede", [trecho("A", "B", q_proj_ls="0,10 m³/s")])
        self.assertEqual(s["tabela"][0]["Q declarada (L/s)"], 100)
        self.assertEqual(s["tabela"][0]["Q norma (L/s)"], 100)

    def test_pontas_igualmente_rasas(self):
        for via, status in ((False, "VERIFICAR"), (True, "ALERTA"), (None, "ALERTA")):
            s = secao("rede", [trecho("A", "LANÇAMENTO", cota_terreno_mont=11, cota_terreno_jus=10, fora_da_via=via)])
            itens = [i["status"] for i in s["itens"] if "recobrimento estimado" in i["texto"].lower()]
            self.assertEqual(itens, [status])

    def test_recobrimento_zero(self):
        prof = .6 + sei_tubos.parede(.6)
        dados = {"rede": [trecho("A", "LANÇAMENTO", cota_terreno_jus=9 + prof)]}
        _, conf = C.conferir(dados)
        self.assertEqual(conf.secoes[0]["tabela"][0]["Recobrimento (m)"], 0.0)
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "calculos.xlsx"
            C.gravar_xlsx(conf, arq, dados)
            ws = openpyxl.load_workbook(arq)["Rede"]
            col = next(c.column for c in ws[1] if c.value == "Recobrimento (m)")
            self.assertEqual(ws.cell(2, col).value, 0)
            self.assertEqual(ws.cell(2, col).number_format, "0.00")

    def test_descarga_invalida(self):
        for dados in ({"qs_proj": -1}, {"d_orificio": -300, "profundidade_util": 2},
                      {"d_orificio": 300, "profundidade_util": 2, "cd_orificio": -1}):
            s = secao("reservatorio", {"area_ha": 20, "c_pos": .6, "tc_min": 15, "kc": 1.1, **dados})
            self.assertIsNone(s["tabela"][0]["Q saída (m³/s)"])
            self.assertTrue(any("inválid" in i["texto"] for i in s["itens"]))
            self.assertFalse(any(i["ref"] == "Vazão de saída" and i["status"] == "OK" for i in s["itens"]))

    def test_coeficiente_pre_ocupacao_citado(self):
        s = secao("reservatorio", {"area_ha": 20, "c_pos": .6, "tc_min": 15, "kc": 1.1, "volume_proj": 99999})
        alerta = next(i for i in s["itens"] if "descarga não verificada" in i["texto"])
        self.assertIn("alínea a (coeficiente antes da ocupação)", alerta["base"])
        self.assertIn("premissa", alerta["texto"])
        self.assertFalse(any("máximo que a lei admite" in i["texto"] or "máxima da lei" in i["texto"] for i in s["itens"]))

    def test_cd_vazio_no_orificio_e_na_soleira(self):
        dados = {"area_ha": 20, "c_pos": .6, "tc_min": 15, "kc": 1.1, "d_orificio": "300 mm",
                 "profundidade_util": 2, "qs_proj": .5, "cd_orificio": "", "vertedouro_largura": 1,
                 "vertedouro_carga": 1, "q_vertedouro_proj": .5, "vertedouro_cd": " "}
        s = secao("reservatorio", dados)
        self.assertEqual([i["status"] for i in s["itens"] if "não confere" in i["texto"] and i["ref"] in ("Vazão de saída", "Vertedouro")], ["ALERTA", "ALERTA"])

    def test_saf_sem_froude_ou_vazao(self):
        s = secao("dissipadores", [{"tipo": "bacia SAF", "v_ms": 3}])
        self.assertIsNone(s["tabela"][0]["Froude"])
        self.assertEqual([i["status"] for i in s["itens"]], ["ALERTA"])
        self.assertIn("número de Froude, vazão", s["itens"][0]["texto"])

    def test_tabela_7_confere_tipo(self):
        for N, material, status in ((2e6, "TSD", "ALERTA"), (2e6, "CBUQ", "OK"), (5e5, "CBUQ", "OK"), (5e5, "TSD", "OK")):
            s = secao("pavimento", [{"N": N, "camadas": [
                {"camada": "revestimento", "material": material, "espessura_cm": 5}]}])
            self.assertEqual([i["status"] for i in s["itens"] if "Tabela 7" in i["ref"]], [status])

    def test_dner_subleito_abaixo_de_2_exige_um_metro(self):
        s = secao("pavimento", [{"cbr_subleito": 1.5, "cbr_substituicao": 8, "espessura_substituicao_cm": 90}])
        self.assertTrue(any(i["status"] == "VERIFICAR" and "manda substituir pelo menos" in i["texto"] for i in s["itens"]))

    def test_figura_greide_decrescente(self):
        est = [{"estaca": str(i), "dist_m": 20 * i, "cota_terreno": 100, "cota_greide": 99 + i / 10} for i in range(2)]
        esperado = S.greide({"estacas": est})
        self.assertTrue(esperado)
        self.assertEqual(S.greide({"estacas": est[::-1]}), esperado)

    def test_secoes_coincidentes(self):
        for area, esperado in ((2, 60), (8, None)):
            est = [{"dist_m": d, "area_corte_m2": a} for d, a in [(0, 0), (20, 2), (20, area), (60, 0)]]
            for ordem in (est, est[::-1]):
                s = secao("terraplenagem", {"vias": [{"estacas": ordem}]})
                self.assertEqual(s["tabela"][0]["Corte semi-distância (m³)"], esperado)
                self.assertEqual(any("Seções conflitantes" in i["texto"] for i in s["itens"]), esperado is None)

    def test_json_dwg_truncado(self):
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "dwg.json"
            for fim in ("", "]"):
                arq.write_text('{"HEADER":{},"OBJECTS":[{"entity":"LINE"}' + fim)
                with self.assertRaisesRegex(RuntimeError, "truncado"):
                    D.ler_json_grande(arq)
            arq.write_text('{"HEADER":{},"OBJECTS":[{"entity":"LINE"}],"OUTRO":1}')
            self.assertEqual(D.ler_json_grande(arq), ({}, [{"entity": "LINE"}]))

    def test_dxf_bulge_no_segmento_e_no_fechamento(self):
        import ezdxf
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "arco.dxf"
            doc = ezdxf.new()
            for fechar in (False, True):
                doc.modelspace().add_lwpolyline([(0, 0, 1), (2000, 0, -1)], format="xyb", close=fechar)
            doc.saveas(arq)
            compr = [D.comprimento(e) for e in D.do_dxf(arq)["ents"]]
            self.assertEqual(compr, [1000 * math.pi, 2000 * math.pi])

    def test_cache_misto_reporta_celula_pendente(self):
        with TemporaryDirectory() as tmp:
            wb = openpyxl.Workbook()
            ws = wb.active
            for col, v in zip("ABCDEG", ("ITEM", "TABELA", "CÓD", "DISCRIMINAÇÃO", "UN", "QUANT.")):
                ws[f"{col}7"] = v
            for col, v in zip("HIJK", ("UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL")):
                ws[f"{col}8"] = v
            for col, v in zip("ABCDEGHIJ", ("1.1", "COMP.", "CP01", "SERVIÇO", "M", 2, 100, "=H9*1.2", "=I9*G9")):
                ws[f"{col}9"] = v
            original, misto = Path(tmp) / "original.xlsx", Path(tmp) / "misto.xlsx"
            wb.save(original)
            with ZipFile(original) as fonte, ZipFile(misto, "w") as alvo:
                for nome in fonte.namelist():
                    conteudo = fonte.read(nome)
                    if nome == "xl/worksheets/sheet1.xml":
                        for vazio in (b"<v />", b"<v></v>"):
                            conteudo = conteudo.replace(b"<f>I9*G9</f>" + vazio, b"<f>I9*G9</f><v>240</v>")
                    alvo.writestr(nome, conteudo)
            self.assertEqual(openpyxl.load_workbook(misto, data_only=True).active["J9"].value, 240)
            with patch.object(O, "rodar_em_grupo", side_effect=FileNotFoundError) as recalc:
                s = O.conferir(misto)
            recalc.assert_called_once()
            self.assertTrue(any(a["celula"] == "I9" and "fórmula sem resultado" in a["texto"] for a in s["achados"]))

    def test_data_base_abas_e_conflito(self):
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "Onerado.xlsx"
            wb = openpyxl.Workbook()
            wb.active.merge_cells("C5:G5")
            wb.active["C5"] = "DATA BASE: SINAPI - AGOSTO/2026"
            segunda = wb.create_sheet("SEGUNDA")
            segunda["C5"] = "DATA BASE: SICRO - JULHO/2026"
            wb.save(arq)
            self.assertEqual(O.data_base_da_planilha(arq), ({"SINAPI": "2026-08", "SICRO": "2026-07"}, "onerado"))
            segunda["C6"] = "DATA BASE: SINAPI - JULHO/2026"
            wb.save(arq)
            self.assertTrue(any("SINAPI: datas-base conflitantes" in a["texto"] for a in O.conferir(arq)["achados"]))


class Programacao(unittest.TestCase):
    def test_pdf_compartilhado_com_estado_ilegivel(self):
        with TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            agora = datetime.now()
            for local, texto in (("estado", '{"em_caixa":false}'), ("unidades/GERCON/estado", '{"em_caixa":')):
                d = raiz / local
                d.mkdir(parents=True)
                arq = d / "teste.json"
                arq.write_text(texto)
                antigo = (agora - timedelta(days=M.LIMPEZA_PDF_DIAS + 2)).timestamp()
                os.utime(arq, (antigo, antigo))
            pdf = raiz / "cache_pdf/teste.pdf"
            pdf.parent.mkdir()
            pdf.touch()
            with patch.object(M, "BASE", raiz), patch("builtins.print") as aviso:
                self.assertNotIn(pdf, [p for _, p in M.candidatos_limpeza(agora)])
                aviso.assert_any_call("Limpeza de PDF adiada: estado ilegível em GERCON.")

    def test_tetos_janela_por_periodo_e_leitura_velha(self):
        agora = datetime(2026, 11, 23, 14)
        fim = agora + timedelta(hours=3)
        for periodo, pct, minutos, permite in (
                ("diurna", .70, 0, False), ("noturna", .89, 1, True),
                ("noturna", .90, 30, False), ("geral", .75, 31, False)):
            c = {"fim": fim.isoformat(), "leituras_janela": [
                {"em": (agora - timedelta(minutes=minutos)).isoformat(), "pct": pct}]}
            with patch.object(Q, "ler_cota", return_value=c), patch.object(Q, "periodo_atual", return_value=periodo), \
                 patch.object(Q, "_janela_sem_leitura_avisada", None), \
                 patch.object(Q.N, "PROTEGER_COTA", True), patch.object(Q.N, "evento") as evento:
                ok, motivo = Q.cota_permite(agora, regra_manha=False)
                self.assertEqual(ok, permite)
                if not permite:
                    self.assertIn("17:00", motivo)
                    self.assertEqual(Q.cota_batida(agora, c)[1], fim)
                if minutos > 30:
                    evento.assert_called_once_with("cota", etapa="teto_janela_sem_leitura_recente", conta=ANY)

    def test_teto_chega_as_entradas_diretas(self):
        motivo = "teto de 5 h; a janela reinicia às 17:00"
        with TemporaryDirectory() as tmp, patch.object(Q.CC, "arq", return_value=Path(tmp) / "contas_claude.json"), \
             patch.object(Q, "ler_cota", return_value={}), patch.dict(Q.PLANO, {"dados": {}, "ts": 0, "ok": None, "rodando": False}, clear=True), \
             patch.object(Q, "permite_janela", return_value=(False, motivo)), \
             patch.object(R.subprocess, "Popen") as abrir, patch.object(Q.subprocess, "run") as rodar, \
             patch.object(R.N, "enviar") as enviar, patch.object(Q.CC, "atualizar_gemini"), \
             patch.object(Q.CC, "ordem", return_value=[]):
            self.assertEqual(R._minuciosa_de_fundo(None, "teste", "fundo", None), "reservada")
            P._responder_ja_sei("pergunta")
            self.assertIn("17:00", enviar.call_args.args[0])
        abrir.assert_not_called()
        rodar.assert_not_called()

    def test_falha_escrita_cota_sinalizada(self):
        with patch.object(Q.N, "_gravar_json_atomico", side_effect=OSError("privado")), patch.object(Q.N, "evento") as evento:
            Q.gravar_cota({})                    # registra e segue: não derruba quem chamou
        evento.assert_called_once_with("erro", onde="gravar_cota", erro="falha_gravacao_cota")

    def test_corte_memoria_antes_da_queda_de_rede(self):
        with patch.object(AN, "_rodar_claude", return_value=(-9, "", 0)), \
             patch.object(AN, "tokens_ultimos", return_value={}), patch.object(Q, "cota_permite", return_value=(True, "")), \
             patch.object(Q, "registrar_uso_claude"), patch.object(R.N, "evento"), patch.object(R.N.tarefa, "parar", False), \
             patch.object(AN, "corte_de_memoria", return_value={"mb": 4000}), \
             patch.object(AN, "aguardar_memoria", return_value=True) as memoria, \
             patch.object(R, "tem_internet", return_value=False), patch.object(R, "aguardar_conexao", return_value=False) as rede, \
             patch.object(R, "falha_de_conexao", return_value=True) as falha:
            self.assertEqual(AN.rodar_claude("analisar-minucioso.md teste"), (-9, ""))
        memoria.assert_called_once()
        rede.assert_called_once()
        falha.assert_not_called()

    def test_dossie_saneia_excecoes_e_journal(self):
        privado = "MARCADOR_PRIVADO"
        with patch.object(A, "tratar", side_effect=ValueError(privado)), patch.object(R.N, "enviar"), \
             patch.object(R.N, "evento") as evento:
            A.atender_update({"message": {"text": "teste"}})
            self.assertEqual(evento.call_args.kwargs["erro"], "falha_atendimento")
        with TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            t = datetime.now().isoformat(timespec="seconds")
            (raiz / "eventos.jsonl").write_text(json.dumps(
                {"t": t, "tipo": "erro", "onde": "tratar mensagem", "erro": privado}) + "\n")
            with patch.multiple(R.N, BASE=raiz, PASTA_LOGS=raiz, ARQ_ATIVIDADE=raiz / "ausente"), \
                 patch.object(R.subprocess, "run", return_value=type("Journal", (), {"stdout": f"AÇÃO Fulano: texto · {privado}\nERRO timeout no SEI"})()), \
                 patch.object(R.Q, "ler_cota", return_value={}), patch.object(R.Q, "linhas_tokens", return_value=[]):
                destino = R.gerar_log_estudo()
            with ZipFile(destino) as z:
                for nome in z.namelist():
                    self.assertNotIn(privado.encode(), z.read(nome))
                self.assertIn(b"falha_atendimento", z.read("eventos_7dias.jsonl"))
                self.assertIn(b"timeout no SEI", z.read("journal_72h.txt"))   # erros seguem legíveis


class TestRecalculoSoNasPendentes(unittest.TestCase):
    def test_valor_gravado_pelo_excel_sobrevive_ao_recalculo(self):
        import openpyxl
        from unittest.mock import patch as _patch
        import sei_orcamento as O
        with TemporaryDirectory() as tmp:
            wf = openpyxl.Workbook(); wf.active.title = "ORC"
            wf["ORC"]["A3"], wf["ORC"]["A4"] = "=[1]Tab!B2", "=A1*2"      # vínculo externo e fórmula sem cache
            wv = openpyxl.Workbook(); wv.active.title = "ORC"
            wv["ORC"]["A3"] = 240                                         # gravado pelo Excel
            (Path(tmp) / "recalculada").mkdir()
            lo = openpyxl.Workbook(); lo.active.title = "ORC"
            lo["ORC"]["A3"], lo["ORC"]["A4"] = "#REF!", 6                  # o LibreOffice não acha o vínculo
            lo.save(Path(tmp) / "recalculada" / "p.xlsx")
            with _patch.object(O, "rodar_em_grupo"):
                v, aviso = O.recalcular_se_preciso(Path(tmp) / "p.xlsx", wf, wv, tmp)
            self.assertEqual((v["ORC"]["A3"].value, v["ORC"]["A4"].value), (240, 6))
            self.assertIn("1 fórmula", aviso)
