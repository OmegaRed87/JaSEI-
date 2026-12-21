import json
from tests.dados_analise import cartao
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch
from zipfile import ZipFile

import sei_calculos
from jasei import redacao as rd, rotinas as rt


PROCESSO = "00180000000001"
NID = "20261123_123456"


class Revisao24(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(self.enterContext(TemporaryDirectory()))

    def test_a1_folha_so_em_dwg_na_avulsa(self):
        comando = Path(__file__).resolve().parents[1] / ".claude/commands/conferir-calculos.md"
        self.assertRegex(comando.read_text(), r"Na conferência avulsa[^\n]+NNN_dwg_pN\.png[^\n]+já estiver na pasta"
                         r'[^\n]+"não verificada"[^\n]+"indisponível: folha só em DWG, não lido nesta conferência"')

    def preparar_revisao(self, modelos):
        for alvo, nome, args in (
            (rd.AN, "pasta_do_processo", {"return_value": self.pasta}),
            (rd.US, "nome_de", {"return_value": "Servidor fictício"}),
            (rd.PN, "ler_modelos", {"return_value": modelos}),
            (rd.N, "editar", {}),
            (rd.CM, "_filtrar", {"side_effect": lambda linhas: {"inline_keyboard": linhas}}),
        ):
            self.enterContext(patch.object(alvo, nome, **args))
        self.enviar = self.enterContext(patch.object(rd.N, "enviar"))
        self.publicar("Prancha A")
        rd.produzir_analise(PROCESSO, NID)

    def publicar(self, texto):
        (self.pasta / "analise.json").write_text(json.dumps(cartao(pendencias=[texto])))

    def botao(self, prefixo):
        return next(b["callback_data"] for c in reversed(self.enviar.call_args_list)
                    for linha in c.kwargs.get("botoes", {}).get("inline_keyboard", [])
                    for b in linha if b["callback_data"].startswith(prefixo))

    def test_b1_revisao_concorrente_com_botao_e_justificativa(self):
        self.preparar_revisao([])
        for digitada in (False, True):
            with self.subTest(digitada=digitada):
                self.publicar("Prancha A")
                rd.produzir_analise(PROCESSO, NID)
                chave = rd.chave_revisao(rd.ler_revisao(PROCESSO))
                validado, prosseguir, iniciou, aberta = Event(), Event(), Event(), Event()
                marcar = rd.marcar_pendencia

                def pausar(*args, **kwargs):
                    validado.set()
                    self.assertTrue(prosseguir.wait(5))
                    return marcar(*args, **kwargs)

                def abrir():
                    iniciou.set()
                    rd.produzir_analise(PROCESSO, NID)
                    aberta.set()

                with patch.object(rd, "marcar_pendencia", side_effect=pausar), ThreadPoolExecutor(2) as pool:
                    if digitada:
                        acao = pool.submit(rd.PN.responder_novo, "novo_justif", f"{PROCESSO}:{chave}:0",
                                           "Justificativa fictícia")
                    else:
                        acao = pool.submit(rd.tratar_botao_pend, f"d:{PROCESSO}:{chave}:0", 1)
                    try:
                        self.assertTrue(validado.wait(5))
                        self.publicar("Cálculo B")
                        abertura = pool.submit(abrir)
                        self.assertTrue(iniciou.wait(5))
                        self.assertFalse(aberta.wait(0.2))
                    finally:
                        prosseguir.set()
                    acao.result(timeout=5)
                    abertura.result(timeout=5)
                item, = rd.ler_revisao(PROCESSO)["itens"]
                self.assertEqual((item["texto"], item["status"]), ("Cálculo B", "pendente"))
                # A revalidação no fechamento também impede publicar a exclusão antiga de A.
                self.assertFalse((self.pasta / "correcao.json").exists())

    def test_b2_saneia_as_tres_fontes_de_texto_livre(self):
        contatos = "ficticio@example.invalid, +55 (62) 99999-0000 e 000.000.000-00"
        hoje = datetime.now()
        aprendizados = self.pasta / "aprendizados.md"
        aprendizados.write_text(f"{hoje:%d/%m/%Y} Aprendizado técnico {contatos}")
        processo = self.pasta / "caixa" / "dia" / PROCESSO
        processo.mkdir(parents=True)
        correcao = processo / "correcao.json"
        correcao.write_text(json.dumps([{"texto": f"Correção técnica {contatos}"}], ensure_ascii=False))
        minuta = self.pasta / "minuta.json"
        minuta.write_text(json.dumps({"id": "ficticia", "ajuste": f"Ajuste técnico {contatos}"}))
        with (patch.object(rt.N, "BASE", self.pasta), patch.object(rt.sei_unidades, "raiz", return_value=self.pasta),
              patch.object(rd, "pasta_minutas", return_value=self.pasta)):
            dossie = rt.dossie_qualidade(hoje - timedelta(days=1))
        for arq, trecho in ((aprendizados, "Aprendizado técnico"), (correcao, "Correção técnica"), (minuta, "Ajuste técnico")):
            self.assertIn(contatos, arq.read_text())
            self.assertIn(trecho, dossie)
        for dado in ("ficticio@example.invalid", "99999-0000", "000.000.000-00"):
            self.assertNotIn(dado, dossie)

    def test_b3_callback_de_dois_digitos_expira_com_a_revisao(self):
        modelos = [{"id": f"modelo{i}", "nome": f"Modelo {i}", "arquivo": "modelo.md"} for i in range(10)]
        modelos.append({"id": "at_aprovacao", "nome": "Aprovação", "arquivo": "aprovacao.md"})
        self.preparar_revisao(modelos)
        rd.tratar_botao_pend(self.botao("pa:d:")[3:], 1)
        antigo = self.botao(f"pt:{PROCESSO}:10")
        self.assertLessEqual(len(antigo.encode("utf-8")), 64)
        self.assertRegex(antigo, rf"^pt:{PROCESSO}:10:{NID}:[0-9a-f]{{12}}$")
        rd.produzir_analise(PROCESSO)
        rd.tratar_botao_pend(self.botao("pa:rs:")[3:], 2)
        rd.tratar_botao_pend(self.botao("pa:k:")[3:], 3)
        vigente = self.botao(f"pt:{PROCESSO}:10")
        with patch.object(rd, "nova_minuta") as nova, patch.object(rd, "gravar_minuta"), patch.object(rd, "pedir_numero_peca"):
            nova.side_effect = lambda *args: {}
            rd.PN.tratar_botao_novo("pt", antigo[3:], 4)
            nova.assert_not_called()
            rd.PN.tratar_botao_novo("pt", vigente[3:], 5)
            nova.assert_called_once()

    def test_b4_semana_feita_so_com_pdf_confirmado(self):
        zip_path = self.pasta / "entrada.zip"
        with ZipFile(zip_path, "w") as arquivo:
            arquivo.writestr("resumo.md", "Dossiê fictício")
        pdf = self.pasta / "teste.pdf"
        pdf.write_bytes(b"%PDF")
        instalacao = self.pasta / "instalacao"
        instalacao.mkdir()
        atalho = self.pasta / "atalho"
        atalho.symlink_to(instalacao, target_is_directory=True)
        resultado = {"semana": "Semana fictícia", "resumo": "Resumo", "saude": [], "sugestoes": []}

        with (
            patch.object(rt.N, "BASE", atalho),
            patch.object(rt, "PASTA_MELHORIAS", atalho / "melhorias"),
            patch.object(rt, "ARQ_MELHORIA", self.pasta / "estado.json"),
            patch.object(rt, "gerar_log_estudo", return_value=zip_path),
            patch.object(rt, "dossie_qualidade", return_value="Dossiê fictício"),
            patch.object(rt.AN, "instrucao_de", return_value="Avaliação fictícia"),
            rt.AN.piloto.decisao_simulada(conta="codex2", modelo="sol"),
            patch.object(rt.AN, "executar_arquivos_avulsos",
                         return_value={"sugestoes.json": json.dumps(resultado)}),
            patch.object(rt.N, "tarefa", rt.N.Tarefa()),
            patch.object(rt.N, "KILL", {"ativo": False}),
            patch.object(rt.N, "ATUAL", Mock()),
            patch.object(rt.N, "Painel"),
            patch.object(rt.N, "evento"),
            patch.object(rt.N, "enviar"),
            patch.object(rt.N, "api", side_effect=[{"ok": False}, {"ok": True}]) as api,
            patch.object(rd, "html_para_pdf", side_effect=[RuntimeError("Falha fictícia"), pdf, pdf]),
        ):
            argumentos = {"semana": "2026-W47", "chave": "teste-reset"}
            rt.avaliar_agentes(**argumentos)
            self.assertFalse(rt.ler_melhoria().get("feitas"))
            api.assert_not_called()
            rt.avaliar_agentes(**argumentos)
            self.assertFalse(rt.ler_melhoria().get("feitas"))
            rt.avaliar_agentes(**argumentos)
            self.assertEqual(rt.ler_melhoria()["feitas"], ["2026-W47", "teste-reset"])
            self.assertEqual(api.call_count, 2)
            self.assertEqual(list(instalacao.glob("melhorias/*/anteriores.json")), [])

    def test_c1_vazao_desconhecida_e_zero_conhecido(self):
        trecho = {"pv_mont": "A", "pv_jus": "B", "dn": 400, "extensao": 10,
                  "cota_fundo_mont": 20, "cota_fundo_jus": 19.9, "n": 0.013}
        for base in ({}, {"area_ha": 0}, {"area_acum_ha": 0}, {"q_proj_ls": 0}):
            with self.subTest(base=base):
                resultado, _ = sei_calculos.conferir({"rede": [trecho | base]})
                rede = next(s for s in resultado["secoes"] if s["id"] == "rede")
                linha, = rede["tabela"]
                self.assertEqual(linha["Q plena (L/s)"], 208.3)
                self.assertEqual(linha["Declividade (%)"], 1)
                esperado = 0 if base else None
                for coluna in ("Q norma (L/s)", "Q parâmetros do projeto (L/s)", "V (m/s)"):
                    self.assertEqual(linha[coluna], esperado)
                alerta = any(i["status"] == "ALERTA" and "Falta base para calcular a vazão" in i["texto"]
                             for i in rede["itens"])
                self.assertEqual(alerta, not base)
