import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import openpyxl

import sei_bot
import sei_planilha
import sei_resumo
import sei_unidades as U

RAIZ = Path(__file__).resolve().parent.parent
OPCAO = "--append-system-prompt-file"
CLASSES_COMUNS = [
    "Análise/aprovação de projeto", "Aditivo / reprogramação contratual",
    "Elaboração de estudo, projeto ou termo de referência", "Diligência de órgão de controle",
    "Vistoria / laudo técnico", "Manifestação técnica / informação",
    "Não é competência da unidade (encaminhar)", "Ciência / arquivamento", "Outros",
]


class InstrucoesPorUnidadeTests(unittest.TestCase):
    def test_comando_anexa_perfil_de_cada_unidade(self):
        for sigla in U.perfis():
            with self.subTest(sigla=sigla), U.usar(sigla), patch.object(sei_bot.AN, "achar_claude", return_value="claude"):
                cmd = sei_bot.AN.comando_claude("Analise o processo")
                self.assertEqual(cmd.count(OPCAO), 1)
                self.assertEqual(Path(cmd[cmd.index(OPCAO) + 1]), RAIZ / "unidades" / sigla / "perfil.md")

    def test_perfil_ausente_registra_evento_e_preserva_comando(self):
        with tempfile.TemporaryDirectory() as pasta, U.usar("GERCON"), \
                patch.object(U, "PERFIS_DIR", Path(pasta)), \
                patch.object(sei_bot.AN, "achar_claude", return_value="claude"), \
                patch.object(sei_bot.N, "evento") as evento:
            cmd = sei_bot.AN.comando_claude("Analise o processo")
            self.assertEqual(cmd[:3], ["claude", "-p", "Analise o processo"])
            self.assertNotIn(OPCAO, cmd)
            evento.assert_called_once_with("erro", onde="perfil_claude", erro="perfil da unidade ausente",
                                            caminho=str(Path(pasta) / "GERCON" / "perfil.md"))

    def test_toda_unidade_tem_perfil_e_so_a_raiz_tem_manual(self):
        for sigla in U.perfis():
            with self.subTest(sigla=sigla):
                pasta = RAIZ / "unidades" / sigla
                self.assertTrue((pasta / "perfil.md").is_file())
                self.assertFalse((pasta / "CLAUDE.md").exists())
        self.assertEqual(U.raiz("GEREST"), U.BASE)
        self.assertEqual(sei_bot.N.cwd_claude("GEREST"), sei_bot.N.BASE)

    def test_manual_comum_tem_classificacoes_e_modelo(self):
        texto = (RAIZ / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertNotRegex(texto, r'(?i)\ba unidade["”]?\s+é\s+a\s+GEREST')
        self.assertIn("A unidade ativa vem do perfil anexado pelo robô", texto)
        classes = texto.split("## Classificação", 1)[1].split("\n## ", 1)[0]
        self.assertEqual(re.findall(r"^- (.+)$", classes, re.M), CLASSES_COMUNS)
        modelo = json.loads(texto.split("```json\n", 1)[1].split("```", 1)[0])
        self.assertEqual(set(modelo), {
            "documento_pedido", "classificacao", "prioridade", "prioridade_motivo", "prazo_externo",
            "pedido", "pedido_curto", "provavel_resposta", "resposta", "fundamentacao", "competencia", "pendencias", "alertas",
            "confianca", "atendimento_anteriores", "competencia_gerest", "destino_sugerido",
            "documento_gerest", "palavras_chave", "relacionados", "historico", "profundidade",
            "cobertura", "analisado_em", "arquivos_lidos",
        })
        for campo in ("pessoal", "verificacoes", "conferencia_tecnica"):
            self.assertIn(f"`{campo}`", texto)

    def test_rotulo_do_resumo_preserva_chave_dos_relatorios(self):
        reg = {"numero": "26.18.000001234-5"}
        analise = {"documento_gerest": {"situacao": "nada produzido"}}
        for sigla in U.perfis():
            with self.subTest(sigla=sigla), U.usar(sigla), \
                    patch.object(sei_resumo, "carregar", return_value=(Path("/tmp"), reg, analise, "")), \
                    patch.object(sei_resumo, "chaves_da_pasta", return_value=[]):
                card = "\n".join(sei_resumo.resumo_mensagens(reg["numero"]))
                self.assertIn(f"Situação na {sigla}", card)
                valores = sei_resumo.valores_das_colunas(reg, analise, "")
                self.assertTrue(valores["Situação na GEREST"])

    def test_planilha_exibe_rotulo_da_unidade_e_o_valor_da_coluna(self):
        with tempfile.TemporaryDirectory() as pasta, patch.object(U, "BASE", Path(pasta)), U.usar("DIRPPO"), \
                patch.object(sys, "argv", ["sei_planilha.py"]), \
                patch("sei_busca.atualizar_indice", return_value={}), contextlib.redirect_stdout(io.StringIO()):
            dia = U.raiz() / "caixa" / "2026-11-22"
            proc = dia / "26180000012345"
            proc.mkdir(parents=True)
            (proc / "dados.json").write_text(json.dumps({"numero": "26.18.000001234-5"}), encoding="utf-8")
            analise = {"documento_gerest": {"situacao": "em construção", "tipo": "Despacho", "documento": "Despacho 1/2026"}}
            (proc / "analise.json").write_text(json.dumps(analise), encoding="utf-8")
            self.assertEqual(sei_planilha.main(), 0)
            wb = openpyxl.load_workbook(sei_planilha.localizar_planilha(dia, "DIRPPO"))
            try:
                linhas = list(wb["Caixa"].values)
                pos = linhas[0].index("Situação na DIRPPO")
                self.assertIn("Despacho", linhas[1][pos])
                self.assertIn("Competência da DIRPPO", linhas[0])
                self.assertNotIn("Competência da GEREST", linhas[0])
                self.assertNotIn("Situação na GEREST", linhas[0])
                competencia = wb["Caixa"].cell(1, linhas[0].index("Competência da DIRPPO") + 1).column_letter
                painel = list(wb["Painel"].values)
                linha = next(l for l in painel if "Fora da competência da DIRPPO (encaminhar)" in l)
                self.assertTrue(any(isinstance(v, str) and f"Caixa!{competencia}" in v for v in linha), linha)
            finally:
                wb.close()


class AtualizadorTests(unittest.TestCase):
    def executar(self, home, texto):
        raiz = Path(home) / "sei_coleta"
        raiz.mkdir()
        arq = raiz / "CLAUDE.md"
        arq.write_text(texto, encoding="utf-8")
        antes = arq.stat().st_mtime_ns
        r = subprocess.run([sys.executable, str(RAIZ / "atualizar_claude_md.py")],
                           env={**os.environ, "HOME": home}, check=True, capture_output=True, text=True)
        return r.stdout, arq, antes

    def test_manual_comum_sai_sem_escrever(self):
        with tempfile.TemporaryDirectory() as home:
            texto = (RAIZ / "CLAUDE.md").read_text(encoding="utf-8")
            saida, arq, antes = self.executar(home, texto)
            self.assertIn("Nada a fazer", saida)
            self.assertEqual(arq.read_text(encoding="utf-8"), texto)
            self.assertEqual(arq.stat().st_mtime_ns, antes)
            self.assertFalse(arq.with_name("CLAUDE.md.antes-atualizacao").exists())

    def test_manual_legado_atualiza_e_guarda_copia(self):
        with tempfile.TemporaryDirectory() as home:
            texto = "# Caixa da GEREST\n\n## Saída por processo\n"
            saida, arq, _ = self.executar(home, texto)
            self.assertIn("CLAUDE.md atualizado", saida)
            self.assertIn("## Situação na GEREST", arq.read_text(encoding="utf-8"))
            self.assertEqual(arq.with_name("CLAUDE.md.antes-atualizacao").read_text(encoding="utf-8"), texto)
