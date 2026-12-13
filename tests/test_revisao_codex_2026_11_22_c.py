"""Regressões dos achados da terceira revisão, com entradas sintéticas."""
import math
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import ezdxf
import sei_calculos as C
import sei_dwg as D
import sei_manutencao as M
from jasei import cota_claude as Q, nucleo as N, rotinas as R

BASE = Path(__file__).resolve().parents[1]


class Revisao(unittest.TestCase):
    def ler(self, caminho):
        return (BASE / caminho).read_text(encoding="utf-8")

    def test_a1_despacho(self):
        comando = self.ler(".claude/commands/redigir-documento.md")
        self.assertIn("o padrão do perfil para o ato prevalece", comando)
        self.assertIn("use a estrutura habitual de despacho da unidade ativa", comando)
        self.assertIn("Na GEREST, o padrão segue os Despachos", comando)
        for exemplo in ("591", "593"):
            self.assertIn(f"despacho_{exemplo}-2026_revisado.txt", comando)
        for sigla in ("DIRPPO", "GERCON", "GERAAM"):
            with self.subTest(sigla=sigla):
                self.assertIn("prevalece sobre o padrão geral", self.ler(f"unidades/{sigla}/perfil.md"))

    def test_a2_competencia_parcial(self):
        manual = self.ler("CLAUDE.md")
        self.assertIn('Com "não", a sugestão de resposta é o encaminhamento', manual)
        self.assertIn('Com "em parte", responda a parte da unidade e encaminhe o restante', manual)
        self.assertIn("`destino_sugerido` indica a unidade competente pela parte alheia", manual)

    def test_a3_leitura_gercon(self):
        comando = self.ler(".claude/commands/analisar-caixa.md")
        self.assertIn("Nos dois ramos de triagem, na GERCON", comando)
        self.assertIn("passo 1 de `.claude/roteiros/orcamento_gercon.md`", comando)

    def test_a4_profundidade_pendentes(self):
        comando = self.ler(".claude/commands/analisar-caixa.md")
        pendentes, triagem = comando.split('**Se o argumento começar com "triagem"**')
        for ramo in (pendentes, triagem.split("**Caso contrário**")[0]):
            self.assertIn('"profundidade": "triagem"', ramo)

    def test_a5_alertas(self):
        manual = self.ler("CLAUDE.md")
        self.assertIn('`alertas` (lista opcional de textos', manual)
        self.assertIn('"alertas": [', manual)
        self.assertIn("divergências que o servidor deve ver", manual)

    def test_a6_referencia_medicao(self):
        comando = self.ler(".claude/commands/conferir-medicao.md")
        self.assertIn('seção "Conferências da unidade", parágrafo "Medição"', comando)
        perfil = self.ler("unidades/GERAAM/perfil.md")
        self.assertIn("## Conferências da unidade", perfil)
        self.assertIn("**Medição:**", perfil)

    def test_a7_inventario(self):
        inventario = self.ler("docs/inventario_instrucoes.md")
        self.assertNotIn("situacao_na_unidade.md", inventario)
        self.assertEqual(inventario.count('seção "Situação na unidade e sugestão de resposta" do `CLAUDE.md`'), 3)

    def test_a8_contexto_modelo(self):
        self.assertIn("\n## Contexto\n", self.ler("unidades/_modelo_perfil.md"))

    def test_a9_referencia_pessoal(self):
        self.assertIn('formato em "Processo de pessoal" de `.claude/regras/pedidos_especificos.md`',
                      self.ler("CLAUDE.md"))


    def test_b2_journal(self):
        for acao in ("pergunta", "texto", "outra ação", "/comando:livre"):
            with self.subTest(acao=acao):
                linha = f"prefixo AÇÃO Pessoa Sintética: {acao} · MARCADOR"
                self.assertEqual(R._journal_para_dossie(linha),
                                 f"prefixo AÇÃO Pessoa Sintética: {acao} · [texto omitido]")
        botao = "AÇÃO Pessoa: Sintética: botão · Menu"
        self.assertEqual(R._journal_para_dossie(botao), botao)

        with TemporaryDirectory() as tmp, patch.object(N, "ARQ_ATIVIDADE", Path(tmp) / "atividade.jsonl"), \
             patch.object(N.US, "nome_de", return_value="Pessoa: Sintética"), patch.object(N.US, "alertar_uso"), \
             patch("builtins.print") as log:
            N.registrar("pergunta", "MARCADOR 1\nMARCADOR 2")
        linha = log.call_args.args[0]
        self.assertEqual(R._journal_para_dossie(linha),
                         "AÇÃO Pessoa: Sintética: pergunta · [texto omitido]")



    def test_c1_tc_invalido(self):
        for tc in (-100, 0, math.inf, math.nan):
            with self.subTest(tc=tc):
                resultado, _ = C.conferir({"reservatorio": dict(area_ha=3, c_pos=.65, kc=1.2, tc_min=tc)})
                sec, = resultado["secoes"]
                self.assertEqual(sec["id"], "reservatorio")
                self.assertEqual(sec["tabela"], [])
                alerta, = sec["itens"]
                self.assertEqual(alerta["status"], "ALERTA")
                self.assertIn("Tempo de concentração", alerta["texto"])

    def test_c2_dissipador_parametros_invalidos(self):
        base = dict(tipo="bacia SAF", q_m3s=.5, v_ms=6, lamina_m=.15)
        for chave, valor, rotulo in (("q_m3s", -.5, "vazão"), ("v_ms", math.inf, "velocidade"),
                                     ("lamina_m", -.15, "lâmina"), ("dn", 0, "diâmetro")):
            with self.subTest(chave=chave):
                resultado, _ = C.conferir({"dissipadores": [base | {chave: valor}]})
                sec, = resultado["secoes"]
                self.assertEqual(sec["id"], "dissipadores")
                alerta, = sec["itens"]
                self.assertEqual(alerta["status"], "ALERTA")
                self.assertIn(rotulo, alerta["texto"])
        resultado, _ = C.conferir({"dissipadores": [base]})
        self.assertEqual(resultado["secoes"][0]["itens"][0]["status"], "OK")

    def test_c3_polilinha_classica(self):
        with TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "arco.dxf"
            doc = ezdxf.new()
            polilinha = doc.modelspace().add_polyline2d([(0, 0), (4, 0)])
            polilinha.vertices[0].dxf.bulge = -1
            doc.saveas(caminho)
            entidade, = D.do_dxf(caminho)["ents"]
            self.assertEqual(entidade["pts"], [(0, 0), (4, 0)])
            self.assertAlmostEqual(D.comprimento(entidade), 2 * math.pi)
        self.assertEqual(D.comprimento({"t": "PLINE", "pts": [(0, 0), None, (4, 0)], "fechada": False}), 0)

    def test_c4_anexo_preservado_com_estado_ilegivel(self):
        agora = datetime(2026, 11, 22, 12)
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            estado = pasta / "unidades/GERCON/estado/processo.json"
            estado.parent.mkdir(parents=True)
            anexo = pasta / "cache_anexos/12345.pdf"
            anexo.parent.mkdir()
            anexo.touch()
            antigo = (agora - timedelta(days=365)).timestamp()
            os.utime(anexo, (antigo, antigo))
            with patch.object(M, "BASE", pasta):
                for conteudo, selecionado in (('{"em_caixa":', False),
                                              ('{"em_caixa":true}', False),
                                              ('{"em_caixa":true,"ids":["12345"]}', False),
                                              ('{"em_caixa":true,"ids":[]}', True)):
                    with self.subTest(conteudo=conteudo):
                        estado.write_text(conteudo, encoding="utf-8")
                        candidatos = {arq for _, arq in M.candidatos_limpeza(agora)}
                        self.assertEqual(anexo in candidatos, selecionado)

    def test_c5_unidade_lancamento_predial(self):
        for vazao in (30, "0,03 m³/s"):
            with self.subTest(vazao=vazao):
                entrada = {"ligacao_predial": True, "lancamentos": [
                    {"tipologia": "sarjeta", "dn_mm": 100, "q_ls": vazao, "v_ms": 1,
                     "declividade": .01, "extensao": 8, "cota_tampa": 10, "cota_fundo": 9}]}
                resultado, _ = C.conferir(entrada)
                sec = resultado["secoes"][0]
                self.assertEqual(sec["tabela"][0]["Q (L/s)"], 30)
                self.assertEqual(sec["itens"][0]["status"], "INTERNO")
                self.assertEqual(resultado["pendencias"], [])
