import io
import json
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import sei_caixa
import sei_calculos
import sei_resumo
from jasei import analise as AN, cota_claude as Q, nucleo as N, rotinas as RT


BASE = Path(__file__).resolve().parents[1]
NUMERO = "00.00.000000001-0"


class RevisaoCodex(unittest.TestCase):
    def test_a1_minuciosa_segue_o_inventario_do_robo(self):
        # 21/12/2026 (dono, regra B): a minuciosa por etapas lê só o lote pendente; o resto é reaproveitado.
        for nome in ("CLAUDE.md", ".claude/regras/incremental.md",
                     ".claude/commands/analisar-minucioso.md"):
            with self.subTest(nome=nome):
                regra = (BASE / nome).read_text(encoding="utf-8")
                self.assertIn("reaproveit", regra)
                self.assertIn("pendente", regra)
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta / "analise_anterior.json").write_text('{"profundidade": "completa"}', encoding="utf-8")
            reg = {"numero": NUMERO, "_novidades_analise": {"desde": "2026-11-20"}}
            with patch.object(sei_caixa, "texto_resumo", return_value="resumo"), \
                    patch.object(sei_caixa, "producao_da_unidade", return_value={"atual": [], "anteriores": [], "desde": ""}):
                sei_caixa.gravar_processo(pasta, reg)
            aviso = (pasta / "para_analise.txt").read_text(encoding="utf-8")
            self.assertIn("Na minuciosa, use a anterior como base da síntese", aviso)
            self.assertIn("o inventário do robô prevalece", aviso)

    @unittest.skipUnless(sei_caixa.fitz, "PyMuPDF indisponível")
    def test_a2_todas_as_paginas_do_digitalizado_na_minuciosa(self):
        regra = (BASE / ".claude/regras/desenhos_e_imagens.md").read_text()
        comando = (BASE / ".claude/commands/analisar-minucioso.md").read_text()
        self.assertNotIn("até 20 imagens", regra)
        self.assertNotIn("até 6 documentos", comando)
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta / "documentos").mkdir()
            original = pasta / "sintetico.pdf"
            with sei_caixa.fitz.open() as pdf:
                for _ in range(21):
                    pdf.new_page(width=36, height=36)
                pdf.save(original)
            doc = {"id": "1", "ordem": 1, "tipo": "digitalizado", "arquivo": "digitalizado.txt",
                   "original": str(original)}
            (pasta / "documentos" / doc["arquivo"]).touch()
            reg = {"documentos": [doc]}
            sei_caixa.gerar_imagens(reg, pasta)
            self.assertEqual(len(doc["imagens"]), 8)
            sei_caixa.gerar_imagens(reg, pasta, integral=True)
            self.assertEqual(len(doc["imagens"]), 21)


    def test_b2_executor_comum_e_dossie_omitem_resposta_livre(self):
        marca = "CONTEUDO_SINTETICO"
        proc = Mock(returncode=0)
        proc.communicate.return_value = (json.dumps({"result": marca}), "")
        log = io.StringIO()
        with patch.object(AN, "comando_claude"), patch.object(AN, "ambiente_claude"), \
                patch.object(N, "cwd_claude"), patch.object(N, "tarefa", N.Tarefa()), \
                patch.object(AN.subprocess, "Popen", return_value=proc), redirect_stdout(log), \
                patch.object(AN.piloto, "validar_claude", return_value=""), \
                AN.usar_claude_pedido({"slot": "conta1", "piloto": {"conta": "conta1", "id_cli": "sonnet", "_simulada": True}}):
            self.assertEqual(AN._rodar_claude("Faça a análise MINUCIOSA")[1], marca)
        self.assertNotIn(marca, log.getvalue())
        prefixo = "nov 23 04:04:00 dispositivo python[42]: "
        meta = f"[profunda fundo] {NUMERO} · código=0 · ok=True · limite=False · 30s"
        jornal = RT._journal_para_dossie(prefixo + marca + "\n" + prefixo + meta)
        self.assertNotIn(marca, jornal)
        self.assertIn(meta, jornal)
        evento = RT._evento_para_dossie(dict(tipo="rotina", etapa="minuciosa", erro=marca, codigo=1, tk_saida=20))
        self.assertNotIn("erro", evento)
        self.assertEqual((evento["codigo"], evento["tk_saida"]), (1, 20))

    def test_c1_recobrimento_sem_cota_de_terreno_nas_duas_pontas(self):
        dados = dict(pv_mont="PV1", pv_jus="PV2", extensao=40, cota_fundo_mont=100,
                     cota_fundo_jus=99, dn=600, area_ha=.1, fora_da_via=False, n=.013)
        resultado, _ = sei_calculos.conferir({"rede": [dados]})
        rede = next(s for s in resultado["secoes"] if s["id"] == "rede")
        self.assertIsNone(rede["tabela"][0]["Recobrimento (m)"])
        self.assertTrue(any(i["status"] == "ALERTA" and "Recobrimento não verificado nas duas pontas" in i["texto"]
                            for i in rede["itens"]))

    def test_revisao_rotina_repete_apos_corte_dentro_da_trava(self):
        eventos = []
        tarefa = N.Tarefa()
        tarefa.nome = "[GEREST] rotina"

        def analisar(*args, **kwargs):
            self.assertTrue(RT.trava_processo(NUMERO).locked())
            self.assertFalse(RT.FUNDO_TRAVA.locked())
            self.assertTrue(AN.PROFUNDA_AUTO.ativa)
            eventos.append("análise")
            return (True, "") if len(eventos) == 3 else (False, "interrompida")

        def aguardar(*args):
            self.assertTrue(RT.trava_processo(NUMERO).locked())
            self.assertFalse(RT.FUNDO_TRAVA.locked())
            eventos.append("espera")
            return True

        with (
            patch.object(RT, 'candidatos_minuciosa', return_value=[('GEREST', NUMERO)]),
            patch.object(RT, '_candidato_profunda_ainda_pendente', return_value=True),
            patch.object(AN, 'dentro_da_rotina', return_value=True),
            patch.object(AN, 'analisar_processo_agora', side_effect=analisar),
            patch.object(AN, 'corte_de_memoria', return_value=object()),
            patch.object(AN, 'aguardar_memoria', side_effect=aguardar),
            patch.object(N, 'tarefa', tarefa),
            patch.object(N, 'evento'),
            patch.object(Q, 'janela_atual'),
        ):
            self.assertEqual(RT.aprofundar_ate_o_fim(Mock()), (1, 1))
            self.assertEqual(N.tarefa.nome, "[GEREST] rotina")
        self.assertEqual(eventos, ["análise", "espera", "análise"])

    def test_revisao_journal_preserva_linhas_operacionais(self):
        prefixo = "nov 23 04:04:00 dispositivo python3[42]: "
        operacionais = [
            "(DWG: baixando 1 arquivo(s) de processo)",
            f"[profunda fundo] {NUMERO} · código=1 · ok=False · limite=False · 30s",
            'Traceback (most recent call last):', '  File "sintetico.py", line 5, in executar',
            "ValueError: erro sintético", "modulo.TesteException: erro sintético",
            "falha ao enviar mensagem: mensagem sintética", "Telegram indisponível no início: teste",
            "Coleta concluída: coleta sintética", "      OCR de arquivo: 1 de 1 página(s) sem texto lidas",
            "3 processo(s) para coletar.", "ETAPA: etapa sintética", "      3 andamentos, 2 documentos",
        ]
        livre = "RESPOSTA LIVRE SINTÉTICA"
        acao = "AÇÃO Pessoa Sintética: texto · LIVRE_DA_ACAO"
        antigo = f"[profunda fundo] {NUMERO}: "
        entrada = [livre, acao, *operacionais, antigo + "a" * 365, "[CONTINUAÇÃO OMITIDA]" + "x" * 15]
        entrada.append("ETAPA: depois da saída antiga")
        esperado = ["AÇÃO Pessoa Sintética: texto · [texto omitido]", *operacionais,
                    antigo + "[saída omitida]"]
        self.assertEqual(RT._journal_para_dossie("\n".join(prefixo + l for l in entrada)).splitlines(),
                         [prefixo + l for l in esperado])


    def test_revisao_falhas_sem_gravacao_preservam_continuacao(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            arq = pasta / "analise.json"
            parcial = pasta / "parcial.json"
            anterior = {"profundidade": "minuciosa parcial"}
            arq.write_text(json.dumps(anterior))
            parcial.write_text('{"ids": ["1"], "continuada": false}')
            vigente = RT.AnaliseVigente(arq)
            with patch.object(RT, "arq_parcial", return_value=parcial), patch.object(N, "enviar") as enviar:
                for causa, codigo, parada in (("limite", 1, False), ("conexão", 1, False),
                                             ("memória", -9, False), ("⏹️", 0, True), ("🛑", -3, True)):
                    with self.subTest(causa=causa):
                        self.assertEqual(RT.resultado_minuciosa(vigente, NUMERO, "continuar", ["1"], codigo,
                                                               interrompida=parada), "erro")
                        self.assertEqual(RT.estado_parcial(NUMERO, ["1"]), "continuar")
                        self.assertEqual(json.loads(arq.read_text()), anterior)
                enviar.assert_not_called()

    def test_revisao_cobertura_aceita_indisponibilidade_e_confere_contagem(self):
        with TemporaryDirectory() as tmp:
            for motivo in ("indisponível: PDF corrompido", "INDISPONIVEL: página em branco",
                           "indisponível: download falhou durante a coleta"):
                with self.subTest(motivo=motivo):
                    cobertura = dict(documentos_total=1, documentos_lidos=0, pranchas_total=0, pranchas_conferidas=0,
                                     nao_lidos=[{"documento": "PDF 1", "motivo": motivo}])
                    analise = {"cobertura": cobertura}
                    self.assertTrue(RT.cobertura_suficiente(analise, Path(tmp)))
                    cobertura["nao_lidos"] = []        # documento em aberto sem entrada: parcial
                    self.assertFalse(RT.cobertura_suficiente(analise, Path(tmp)))

    def test_2026_11_27_entrada_cobre_documento_e_prancha_e_lacuna_dentro_de_lido(self):
        ind = lambda nome: {"documento": nome, "motivo": "indisponível: sem imagem na coleta"}
        with TemporaryDirectory() as tmp, patch.object(RT.CM, "modulo_conferencia", return_value=Mock(
                pranchas_a_reabrir=Mock(return_value=[]), pranchas_faltando=Mock(return_value=[]))):
            c = dict(documentos_total=3, documentos_lidos=2, pranchas_total=2, pranchas_conferidas=1,
                     nao_lidos=[ind("Desenho pdf (1), folha 1/1")])          # 26.18.000000091-0
            self.assertTrue(RT.cobertura_suficiente({"cobertura": c, "pranchas": [{}, {}]}, Path(tmp)))
            c.update(documentos_lidos=3, pranchas_conferidas=2)                # 26.18.000003866-7
            self.assertTrue(RT.cobertura_suficiente({"cobertura": c, "pranchas": [{}, {}]}, Path(tmp)))
            c.update(documentos_lidos=1)                                       # 2 documentos em aberto, 1 entrada
            self.assertFalse(RT.cobertura_suficiente({"cobertura": c, "pranchas": [{}, {}]}, Path(tmp)))

    def test_2026_11_27_folha_a_reabrir_casa_pelo_numero_e_pagina(self):
        ind = {"projeto (6930588), folha 1/4 (01/04, pág. 14)"}
        self.assertTrue(RT._mesma_folha("Projeto (6930588), folha 01/04 (pág. 14)", ind))
        self.assertFalse(RT._mesma_folha("Projeto (6930588), folha 02/04 (pág. 15)", ind))
        self.assertFalse(RT._mesma_folha("Projeto (6930589), folha 01/04 (pág. 14)", ind))


    def test_2026_11_27_continuacao_que_mantem_rotulo_parcial_nao_perde_a_rodada(self):
        with TemporaryDirectory() as tmp, patch.object(RT, "arq_parcial", lambda _: Path(tmp) / "p.json"), \
                patch.object(N, "enviar", Mock()):
            arq = Path(tmp) / "analise.json"
            cob = {"documentos_total": 0, "documentos_lidos": 0, "nao_lidos": [], "pranchas_total": 0, "pranchas_conferidas": 0}
            arq.write_text(json.dumps({"profundidade": "minuciosa parcial", "pedido": "P", "cobertura": cob}))
            (Path(tmp) / "p.json").write_text(json.dumps({"ids": [], "continuada": 1}))
            vigente = Mock(arq=arq, mudou=Mock(return_value=True))
            self.assertEqual(RT.resultado_minuciosa(vigente, NUMERO, "continuar", [], 0), "ok")
            self.assertEqual(json.loads(arq.read_text())["profundidade"], "minuciosa")
            vigente.restaurar.assert_not_called()

    def test_c2_escape_com_quantidade_ou_capacidade_invalida(self):
        dados = dict(pv_mont="PV1", pv_jus="PV2", area_ha=8, declividade_pct=2,
                     tc=10, decl_transv_pct=3, n_bl=2, cap_bl_ls="0,06 m³/s")
        for mudanca in ({"cap_bl_ls": -60}, {"cap_bl_ls": float("inf")}, {"cap_bl_ls": float("nan")},
                        {"n_bl": -1}, {"n_bl": 1.5}, {}):
            with self.subTest(mudanca=mudanca):
                resultado, _ = sei_calculos.conferir({"sarjetas": [dados | mudanca]})
                sarjeta = next(s for s in resultado["secoes"] if s["id"] == "sarjetas")
                if mudanca:
                    self.assertTrue(any(i["status"] == "ALERTA" and "Escape por captação não verificado" in i["texto"]
                                        for i in sarjeta["itens"]))
                    self.assertFalse(any("Vazão que passa" in i["texto"] for i in sarjeta["itens"]))
                else:
                    self.assertEqual(sarjeta["tabela"][0]["Capac. BL (L/s)"], 60)
                    self.assertTrue(any("1.268,1 L/s" in i["texto"] for i in sarjeta["itens"]))
