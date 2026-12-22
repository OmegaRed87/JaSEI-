import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from ferramentas import gabarito as G
from jasei import antigravity as AG, nucleo as N


def _criar_repo_falso(raiz: Path):
    repo = raiz / "repo"
    (repo / ".claude" / "commands").mkdir(parents=True)
    (repo / ".claude" / "regras").mkdir(parents=True)
    (repo / ".claude" / "agy").mkdir(parents=True)
    (repo / "normas").mkdir(parents=True)
    (repo / "unidades" / "GEREST").mkdir(parents=True)
    (repo / "unidades" / "DIRPPO").mkdir(parents=True)
    (repo / "unidades" / "GERCON").mkdir(parents=True)
    (repo / "CLAUDE.md").write_text("# Instruções\n", encoding="utf-8")
    (repo / "siglas.md").write_text("# Siglas\n", encoding="utf-8")
    (repo / "aprendizados.md").write_text(
        "# Aprendizados\n- 26.18.000001001-1 -> correção antiga\n",
        encoding="utf-8",
    )
    (repo / ".claude" / "commands" / "analisar-processo.md").write_text(
        "Analise o processo $ARGUMENTS.\n",
        encoding="utf-8",
    )
    (repo / ".claude" / "agy" / "complemento.md").write_text("Complemento.\n", encoding="utf-8")
    (repo / ".claude" / "regras" / "caso_1001.md").write_text(
        "Regra específica citando 26.18.000001001-1 e NÃO PROCEDE.\n",
        encoding="utf-8",
    )
    (repo / "unidades" / "GEREST" / "perfil.md").write_text("# Perfil GEREST\n", encoding="utf-8")
    (repo / "unidades" / "DIRPPO" / "perfil.md").write_text("# Perfil DIRPPO\n", encoding="utf-8")
    (repo / "unidades" / "GERCON" / "perfil.md").write_text("# Perfil GERCON\n", encoding="utf-8")
    return repo


def _criar_processo(
    origem: Path,
    unidade: str,
    data: str,
    proc: str,
    *,
    classificacao: str,
    correcoes: list,
    modelo: str = "sonnet",
    com_incremental: bool = False,
):
    if unidade == "GEREST":
        pasta = origem / "caixa" / data / proc
    else:
        pasta = origem / "unidades" / unidade / "caixa" / data / proc
    (pasta / "documentos").mkdir(parents=True, exist_ok=True)
    (pasta / "documentos" / "001_despacho.txt").write_text("Despacho inicial.", encoding="utf-8")
    (pasta / "dados.json").write_text(
        json.dumps({"numero": G.formatar_numero(proc), "unidade": unidade}),
        encoding="utf-8",
    )
    (pasta / "andamentos.txt").write_text("2026-12-01 | Recebido", encoding="utf-8")
    (pasta / "resumo.txt").write_text("Resumo do processo.", encoding="utf-8")
    para = "##### RESUMO\nTexto do processo.\n"
    if com_incremental:
        para = (
            "##### ANÁLISE INCREMENTAL: há uma análise anterior\n"
            "Há correção do servidor em correcao.json: ela prevalece.\n\n"
            + para
        )
    (pasta / "para_analise.txt").write_text(para, encoding="utf-8")
    (pasta / "analise.json").write_text(
        json.dumps(
            {
                "classificacao": classificacao,
                "provavel_resposta": "Responder ao interessado.",
                "competencia": "GEREST",
                "competencia_gerest": "sim",
                "destino_sugerido": None,
                "pendencias": ["Pendência antiga"],
                "confianca": "alta",
                "modelo": modelo,
                "unidade": unidade,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (pasta / "analise_anterior.json").write_text('{"classificacao": "antiga"}', encoding="utf-8")
    (pasta / "calculos_entrada.json").write_text('{"trecho": 1}', encoding="utf-8")
    (pasta / "revisao_1.json").write_text('{"ok": true}', encoding="utf-8")
    (pasta / "correcao.json").write_text(json.dumps(correcoes, ensure_ascii=False), encoding="utf-8")
    return pasta


def _criar_saida(origem, unidade, proc, iddoc="12345678", texto="Despacho 123\nEncaminho à GERCON."):
    raiz = origem if unidade == "GEREST" else origem / "unidades" / unidade
    pasta = raiz / "estado" / "saidas"
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / f"{proc}_{iddoc}.txt").write_text(texto, encoding="utf-8")
    G._gravar_json(pasta / f"{proc}_andamentos.json", [
        {"data": "05/12/2026 12:00", "unidade": "SEINFRA/OUTRA",
         "descricao": "Processo remetido pela unidade SEINFRA/GERCON"},
        {"data": "04/12/2026 14:00", "unidade": f"SEINFRA/{unidade}",
         "descricao": "Conclusão automática de processo na unidade"},
        {"data": "04/12/2026 14:00", "unidade": "SEINFRA/GERCON",
         "descricao": f"Processo remetido pela unidade SEINFRA/{unidade}"},
        {"data": "04/12/2026 13:30", "unidade": f"SEINFRA/{unidade}",
         "descricao": f"Assinado Documento {iddoc} (Despacho 123) por servidor"},
        {"data": "04/12/2026 13:00", "unidade": f"SEINFRA/{unidade}",
         "descricao": f"Gerado documento público {iddoc} (Despacho 123)"},
        {"data": "01/12/2026 17:00", "unidade": "SEINFRA/DIRADM",
         "descricao": f"Processo remetido pela unidade SEINFRA/{unidade}"},
    ])


class MontarTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(self.tmp.name)
        self.repo = _criar_repo_falso(self.raiz)
        self.origem = self.raiz / "coleta"
        self.saida = self.raiz / "gabarito"

    def test_estratificacao_deduplicacao_congelamento_e_vazamento(self):
        # Mesmo processo em duas datas: deve escolher a mais recente (2026-12-03)
        _criar_processo(
            self.origem,
            "GEREST",
            "2026-11-20",
            "26_18_000001001-1",
            classificacao="Análise/aprovação de projeto",
            correcoes=[{"texto": "antiga"}],
        )
        _criar_processo(
            self.origem,
            "GEREST",
            "2026-12-03",
            "26_18_000001001-1",
            classificacao="Análise/aprovação de projeto",
            correcoes=[
                {
                    "texto": (
                        "Pendências revisadas:\n"
                        "- NÃO PROCEDE: Capacidade da rede pública existente a jusante não demonstrada.\n"
                        "- NÃO PROCEDE: Licença Ambiental de Instalação ausente no protocolo."
                    )
                }
            ],
            com_incremental=True,
        )
        # Caso trivial na mesma unidade e classificação (não deve ganhar da substantiva se n limitar)
        _criar_processo(
            self.origem,
            "GEREST",
            "2026-12-03",
            "26_18_000001002-2",
            classificacao="Análise/aprovação de projeto",
            correcoes=[{"texto": "ok"}],
        )
        # Outra classificação na GEREST
        _criar_processo(
            self.origem,
            "GEREST",
            "2026-12-03",
            "26_18_000001003-3",
            classificacao="Vistoria / laudo técnico",
            correcoes=[{"texto": "- NÃO PROCEDE: Cobrar relatório fotográfico da vistoria."}],
        )
        # Outras unidades
        _criar_processo(
            self.origem,
            "DIRPPO",
            "2026-12-03",
            "26_18_000002001-1",
            classificacao="Manifestação técnica / informação",
            correcoes=[{"texto": "- NÃO PROCEDE: Encaminhar para GERCON analisar orçamento."}],
        )
        _criar_processo(
            self.origem,
            "GERCON",
            "2026-12-03",
            "26_18_000003001-1",
            classificacao="Aditivo / reprogramação contratual",
            correcoes=[{"texto": "Verificar planilha orçamentária com BDI atualizado e cronograma."}],
        )

        # Seleciona 4 casos: deve cobrir todas as 3 unidades e preferir o caso substantivo na GEREST
        casos = G.montar(n=4, origem=self.origem, saida=self.saida, repo_base=self.repo)
        self.assertEqual(len(casos), 4)
        unidades_sel = {c["unidade"] for c in casos}
        self.assertEqual(unidades_sel, {"GEREST", "DIRPPO", "GERCON"})
        procs_sel = {c["processo"] for c in casos}
        self.assertIn("26_18_000001001-1", procs_sel)
        self.assertNotIn("26_18_000001002-2", procs_sel)

        # Verifica pasta congelada e gold.json do 1001-1
        caso_1001 = self.saida / "casos" / "26_18_000001001-1"
        gold = json.loads((caso_1001 / "gold.json").read_text(encoding="utf-8"))
        self.assertEqual(gold["data_coleta"], "2026-12-03")
        self.assertEqual(len(gold["nao_procede"]), 2)
        arqs_regra = {r["arquivo"] for r in gold["vazamento_retirado"]["regras_e_aprendizados"]}
        self.assertIn("aprendizados.md", arqs_regra)
        self.assertIn(".claude/regras/caso_1001.md", arqs_regra)

        pasta_proc = caso_1001 / "processo"
        self.assertFalse((pasta_proc / "analise.json").exists())
        self.assertFalse((pasta_proc / "correcao.json").exists())
        self.assertFalse((pasta_proc / "analise_anterior.json").exists())
        self.assertFalse((pasta_proc / "calculos_entrada.json").exists())
        self.assertFalse((pasta_proc / "revisao_1.json").exists())
        self.assertTrue((pasta_proc / "dados.json").is_file())
        self.assertTrue((pasta_proc / "documentos" / "001_despacho.txt").is_file())
        para_limpo = (pasta_proc / "para_analise.txt").read_text(encoding="utf-8")
        self.assertNotIn("ANÁLISE INCREMENTAL", para_limpo)
        self.assertIn("Texto do processo.", para_limpo)

        # Idempotência: rodar de novo não falha e mantém o resultado
        casos2 = G.montar(n=4, origem=self.origem, saida=self.saida, repo_base=self.repo)
        self.assertEqual([c["processo"] for c in casos2], [c["processo"] for c in casos])

    def test_saida_usa_coleta_anterior_e_extrai_destino_da_remessa(self):
        proc = "26_18_000001001-1"
        for dia in ("01", "02", "03", "04", "05"):
            pasta = _criar_processo(
                self.origem, "DIRPPO", f"2026-12-{dia}", proc, classificacao=f"Classe {dia}", correcoes=[],
            )
            if dia == "03":
                (pasta / "analise.json").unlink()
        _criar_saida(self.origem, "DIRPPO", proc, texto="Despacho 123\n" + "A" * 8100)
        _criar_saida(self.origem, "GEREST", proc)
        casos = G.montar(origem=self.origem, saida=self.saida, repo_base=self.repo)
        self.assertEqual(len(casos), 1)
        self.assertEqual(casos[0]["unidade"], "DIRPPO")
        self.assertEqual(casos[0]["data_coleta"], "2026-12-02")
        self.assertEqual(casos[0]["classificacao"], "Classe 02")
        self.assertEqual(casos[0]["destino_real"], "GERCON")
        pasta_caso = self.saida / "casos" / casos[0]["caso_id"]
        gold = G._ler_json(pasta_caso / "gold.json")
        self.assertEqual(gold["tipo"], "saida")
        self.assertEqual(gold["data_documento_final"], "2026-12-04")
        self.assertEqual(gold["tipo_documento_final"], "Despacho")
        self.assertEqual(len(gold["texto_documento_final"]), 8000)
        self.assertEqual(set(gold["analise_original"]), {
            "provavel_resposta", "resposta", "destino_sugerido", "competencia", "documento_gerest", "modelo",
        })
        indice = G._ler_json(self.saida / "casos" / "_indice.json")
        self.assertEqual(indice["saidas_descartadas"], {"sem coleta anterior com análise": 1})

    def test_congelamento_de_saida_retira_documentos_e_referencias(self):
        proc = "26_18_000001001-1"
        pasta = _criar_processo(
            self.origem, "GEREST", "2026-12-03", proc, classificacao="Classe",
            correcoes=[{"texto": "NÃO PROCEDE: teste de correção."}], com_incremental=True,
        )
        _criar_saida(self.origem, "GEREST", proc)
        documentos = [
            {"ordem": 1, "nome": "Despacho inicial", "arquivo": "001_despacho.txt", "data": "03/12/2026"},
            {"ordem": 2, "nome": "Despacho 123 (12345678)", "arquivo": "002_final.txt", "data": "03/12/2026"},
            {"ordem": 3, "nome": "Ofício (12345679)", "arquivo": "003_depois.txt", "data": "05/12/2026",
             "imagens": ["003_img_p1.png"]},
        ]
        secoes = (
            "001 Despacho inicial\n002 Despacho 123 (12345678)\n003 Ofício (12345679)\n"
            "##### DOCUMENTO 001: Despacho inicial\nTexto anterior.\n"
            "##### DOCUMENTO 002: Despacho 123 (12345678)\nTexto final.\n"
            "##### DOCUMENTO 003: Ofício (12345679)\nTexto posterior.\n"
        )
        andamentos = [
            {"data": "05/12/2026 12:00", "descricao": "Tramitação posterior"},
            {"data": "03/12/2026 12:00", "descricao": "Tramitação anterior"},
        ]
        G._gravar_json(pasta / "dados.json", {"numero": G.formatar_numero(proc), "documentos": documentos, "andamentos": andamentos})
        G._gravar_json(pasta / "documentos" / "_imagens.json", {"3": "imagem do ofício"})
        for nome in ("002_final.txt", "003_depois.txt", "003_img_p1.png"):
            (pasta / "documentos" / nome).write_text("Conteúdo excluído.", encoding="utf-8")
        for nome in ("para_analise.txt", "processo_completo.txt"):
            (pasta / nome).write_text(secoes, encoding="utf-8")
        (pasta / "andamentos.txt").write_text(
            "05/12/2026 12:00 | Tramitação posterior\n03/12/2026 12:00 | Tramitação anterior\n",
            encoding="utf-8",
        )

        casos = G.montar(origem=self.origem, saida=self.saida, repo_base=self.repo)
        self.assertEqual({c["tipo"] for c in casos}, {"saida", "correcao"})
        self.assertEqual(len(G._carregar_casos(self.saida, filtro_caso=proc)), 2)
        caso = next(c for c in casos if c["tipo"] == "saida")
        congelada = self.saida / "casos" / caso["caso_id"] / "processo"
        self.assertEqual({p.name for p in (congelada / "documentos").iterdir()},
                         {"001_despacho.txt", "_imagens.json"})
        self.assertEqual(G._ler_json(congelada / "documentos" / "_imagens.json"), {})
        self.assertEqual(G._ler_json(congelada / "dados.json"),
                         {"numero": G.formatar_numero(proc), "documentos": documentos[:1], "andamentos": andamentos[1:]})
        for nome in ("para_analise.txt", "processo_completo.txt"):
            texto = (congelada / nome).read_text(encoding="utf-8")
            self.assertIn("Texto anterior.", texto)
            for vazamento in ("Texto final.", "Texto posterior.", "12345678", "12345679"):
                self.assertNotIn(vazamento, texto)
        self.assertNotIn("posterior", (congelada / "andamentos.txt").read_text(encoding="utf-8"))
        self.assertFalse((congelada / "analise.json").exists())
        self.assertFalse((congelada / "correcao.json").exists())
        self.assertTrue((pasta / "documentos" / "002_final.txt").is_file())


class RodarMockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(self.tmp.name)
        self.repo = _criar_repo_falso(self.raiz)
        self.origem = self.raiz / "coleta"
        self.saida = self.raiz / "gabarito"
        _criar_processo(
            self.origem,
            "GEREST",
            "2026-12-03",
            "26_18_000001001-1",
            classificacao="Análise/aprovação de projeto",
            correcoes=[{"texto": "- NÃO PROCEDE: Capacidade da rede pública existente."}],
        )
        _criar_processo(
            self.origem,
            "DIRPPO",
            "2026-12-03",
            "26_18_000002001-1",
            classificacao="Vistoria / laudo técnico",
            correcoes=[{"texto": "- NÃO PROCEDE: Relatório fotográfico pendente."}],
        )
        G.montar(n=10, origem=self.origem, saida=self.saida, repo_base=self.repo)
        self.mem_ok = self.raiz / "meminfo_ok"
        self.mem_ok.write_text("MemTotal:        8000000 kB\nMemAvailable:    4000000 kB\n", encoding="utf-8")
        self.mem_baixa = self.raiz / "meminfo_baixa"
        self.mem_baixa.write_text("MemTotal:        8000000 kB\nMemAvailable:    1500000 kB\n", encoding="utf-8")

    def test_recusa_quando_mem_available_menor_que_2_5_gb(self):
        with patch.object(G.subprocess, "run") as run:
            rc = G.rodar("agy", saida=self.saida, repo_base=self.repo, meminfo_path=self.mem_baixa)
        self.assertEqual(rc, 2)
        run.assert_not_called()

    def test_rodar_agy_com_mock_e_sanitizacao(self):
        observado = {}

        def fake_run(cmd, cwd=None, **kwargs):
            area = Path(cwd)
            observado["cmd"] = cmd
            observado["aprendizados_existe"] = (area / "aprendizados.md").exists()
            observado["regra_vazamento_existe"] = (area / ".claude" / "regras" / "caso_1001.md").exists()
            proc_area = area / "26_18_000001001-1"
            observado["correcao_existe"] = (proc_area / "correcao.json").exists()
            (proc_area / "analise.json").write_text(
                json.dumps(
                    {
                        "pedido": "Analisar drenagem",
                        "classificacao": "Análise/aprovação de projeto",
                        "prioridade": "baixa",
                        "provavel_resposta": "Aprovar projeto.",
                        "profundidade": "completa",
                        "resposta": {"tipo_sei": "Despacho", "modelo_id": "", "motivo": "Responder", "destinatario": "GERCON"},
                        "pendencias": [],
                    }
                ),
                encoding="utf-8",
            )
            return Mock(returncode=0, stdout="Análise gravada.", stderr="")

        with patch.object(AG, "comando", return_value=["bwrap", "--", "agy", "-p=teste"]) as mock_cmd, \
                patch.object(G.subprocess, "run", side_effect=fake_run):
            rc = G.rodar(
                "agy",
                caso="26_18_000001001-1",
                saida=self.saida,
                repo_base=self.repo,
                meminfo_path=self.mem_ok,
            )
        self.assertEqual(rc, 0)
        mock_cmd.assert_called_once()
        self.assertFalse(observado["aprendizados_existe"])
        self.assertFalse(observado["regra_vazamento_existe"])
        self.assertFalse(observado["correcao_existe"])

        res_dir = self.saida / "resultados" / "agy" / "26_18_000001001-1"
        self.assertTrue((res_dir / "analise.json").is_file())
        meta = json.loads((res_dir / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["motor"], "agy")
        self.assertEqual(meta["codigo_saida"], 0)
        self.assertTrue(meta["analise_valida"])
        self.assertRegex(meta["versao_entrada"], "^[0-9a-f]{64}$")
        self.assertRegex(meta["versao_referencia"], "^[0-9a-f]{64}$")

    def test_entrada_identifica_conteudo_e_regra_sem_registrar_evento_real(self):
        caso, gold = G._carregar_casos(self.saida)[0]
        with patch.object(N, "evento") as evento:
            pastas = [G.preparar_area_isolada(caso, gold, self.saida, self.repo) for _ in range(2)]
        evento.assert_not_called()
        versao = G._versao_entrada(pastas[0], G.ROTEIRO_PADRAO)
        self.assertEqual(versao, G._versao_entrada(pastas[1], G.ROTEIRO_PADRAO))
        self.assertNotEqual(versao, G._versao_entrada(pastas[0], "analisar-minucioso.md"))
        (pastas[0] / "perfil.md").write_text("Regras diferentes")
        self.assertNotEqual(versao, G._versao_entrada(pastas[0], G.ROTEIRO_PADRAO))

    def test_rodar_claude_opus_com_mock(self):
        observado = {}

        def fake_run(cmd, cwd=None, **kwargs):
            observado["cmd"] = cmd
            proc_area = Path(cwd) / "26_18_000002001-1"
            (proc_area / "analise.json").write_text(
                json.dumps(
                    {
                        "pedido": "Vistoria técnica",
                        "classificacao": "Vistoria / laudo técnico",
                        "prioridade": "média",
                        "provavel_resposta": "Realizar vistoria.",
                        "profundidade": "completa",
                        "resposta": {"tipo_sei": "Laudo", "modelo_id": "", "motivo": "Responder", "destinatario": "GERCON"},
                        "pendencias": [],
                    }
                ),
                encoding="utf-8",
            )
            saida_json = json.dumps(
                {
                    "result": "Concluído.",
                    "total_cost_usd": 0.42,
                    "num_turns": 4,
                    "usage": {"input_tokens": 100, "output_tokens": 50},
                }
            )
            return Mock(returncode=0, stdout=saida_json, stderr="")

        with patch.object(G.subprocess, "run", side_effect=fake_run):
            rc = G.rodar(
                "claude-opus",
                caso="26.18.000002001-1",
                limite=1,
                saida=self.saida,
                repo_base=self.repo,
                meminfo_path=self.mem_ok,
            )
        self.assertEqual(rc, 0)
        cmd = observado["cmd"]
        self.assertIn("-p", cmd)
        self.assertIn("opus", cmd)
        for flag in N.CLAUDE_ENXUTO:
            self.assertIn(flag, cmd)
        idx_tools = cmd.index("--tools") + 1
        self.assertEqual(cmd[idx_tools], ",".join(N.FERRAMENTAS_CLAUDE))
        idx_dis = cmd.index("--disallowedTools") + 1
        self.assertIn("Bash", cmd[idx_dis])

        res_dir = self.saida / "resultados" / "claude-opus" / "26_18_000002001-1"
        meta = json.loads((res_dir / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["custo_usd"], 0.42)
        self.assertEqual(meta["tokens"]["tk_entrada"], 100)
        self.assertEqual(meta["tokens"]["tk_saida"], 50)
        self.assertEqual(meta["tokens"]["turnos"], 4)


class AvaliarTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(self.tmp.name)
        self.saida = self.raiz / "gabarito"
        caso_dir = self.saida / "casos" / "26_18_000001001-1"
        caso_dir.mkdir(parents=True)
        G._gravar_json(caso_dir / "processo" / "dados.json", {"numero": "26.18.000001001-1"})
        self.gold = {
            "origem_pasta": str(caso_dir / "processo"),
            "processo": "26_18_000001001-1",
            "numero": "26.18.000001001-1",
            "unidade": "GEREST",
            "classificacao": "Análise/aprovação de projeto",
            "modelo_original": "opus",
            "textos_correcao": [
                "- NÃO PROCEDE: Capacidade da rede pública existente a jusante não demonstrada.\n"
                "- NÃO PROCEDE: Licença Ambiental de Instalação ausente no protocolo."
            ],
            "nao_procede": [
                "Capacidade da rede pública existente a jusante não demonstrada.",
                "Licença Ambiental de Instalação ausente no protocolo.",
            ],
            "indicacao_competencia": "não",
            "indicacao_destino": "GERCON",
        }
        (caso_dir / "gold.json").write_text(json.dumps(self.gold, ensure_ascii=False), encoding="utf-8")

    def test_casamento_nao_procede_sem_acento_e_competencia(self):
        nova = {
            "competencia_gerest": "não",
            "destino_sugerido": "SEINFRA/GERCON",
            "competencia": "Atribuição da GERCON.",
            "pendencias": [
                "Demonstrar a capacidade da rede publica existente a jusante do lancamento.",
                "Apresentar comprovante de pagamento de taxa.",
            ],
        }
        det = G.avaliar_caso_deterministico(self.gold, nova)
        self.assertEqual(det["falsos_positivos_repetidos"], 1)
        self.assertEqual(det["nao_procede_total"], 2)
        self.assertTrue(det["competencia_ok"])
        self.assertTrue(det["destino_ok"])

    def test_avaliar_com_juiz_mockado_e_relatorio(self):
        res_agy = self.saida / "resultados" / "agy" / "26_18_000001001-1"
        res_agy.mkdir(parents=True)
        (res_agy / "analise.json").write_text(
            json.dumps(
                {
                    "motor": "agy",
                    "modelo": "Gemini Hydrogen (XHigh)",
                    "profundidade": "completa",
                    "classificacao": "Análise/aprovação de projeto",
                    "prioridade": "baixa",
                    "pedido": "Analisar drenagem",
                    "provavel_resposta": "Encaminhar à GERCON.",
                    "competencia": "Competência da GERCON.",
                    "competencia_gerest": "não",
                    "destino_sugerido": "SEINFRA/GERCON",
                    "pendencias": ["Capacidade da rede publica existente a jusante."],
                    "confianca": "alta",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (res_agy / "meta.json").write_text(json.dumps({"segundos": 12.5}), encoding="utf-8")

        prompts = []

        def fake_juiz(cmd, **kwargs):
            prompts.append(cmd[-1])
            self.assertIn("read-only", cmd)
            return Mock(
                returncode=0,
                stdout=json.dumps(
                    {
                        "acertos": 3,
                        "falsos_positivos": 1,
                        "omissoes": 0,
                        "nota": 8.5,
                        "motivo": "Boa análise, repetiu um falso positivo.",
                    }
                ),
                stderr="",
            )

        with patch.object(G.subprocess, "run", side_effect=fake_juiz):
            res = G.avaliar(juiz=True, saida=self.saida, codex_bin="/usr/bin/codex")

        self.assertEqual(len(prompts), 1)
        self.assertNotIn("agy", prompts[0].lower())
        self.assertNotIn("hydrogen", prompts[0].lower())
        self.assertNotIn("opus", prompts[0].lower())

        rel_md = (self.saida / "relatorio.md").read_text(encoding="utf-8")
        self.assertIn("| agy | 1/1 | 1/2 | 2/2 | 8.50 | 12.50 |", rel_md)
        self.assertEqual(res["motores"][0]["nota_media_juiz"], 8.5)

    def test_somente_leitura_compara_so_mesma_entrada_e_referencia(self):
        from tests.dados_analise import cartao
        caso = self.gold["processo"]
        raiz = self.saida / "resultados"
        meta = {"codigo_saida": 0, "versao_entrada": "a" * 64, "versao_referencia": G._versao_referencia(self.gold)}
        for motor in ("agy", "codex"):
            G._gravar_json(raiz / motor / caso / "analise.json", cartao(competencia_gerest="não", destino_sugerido="GERCON"))
            G._gravar_json(raiz / motor / caso / "meta.json", meta)
        with (patch.object(G, "executar_juiz") as juiz, patch.object(G, "gravar_atomico") as gravar):
            r = G.avaliar(saida=self.saida, somente_leitura=True)
            with self.assertRaises(ValueError):
                G.avaliar(saida=self.saida, somente_leitura=True, juiz=True)
        juiz.assert_not_called()
        gravar.assert_not_called()
        self.assertNotIn("detalhes", r)
        self.assertNotIn(caso, json.dumps(r))
        self.assertEqual(r["pares"][0]["acertos"]["destino_ok"], {"total": 1, "acertos": [1, 1]})
        self.assertEqual(r["pares"][0]["por_unidade"], {"GEREST": 1})
        for mudanca, motivo in (({"versao_entrada": "b" * 64}, "divergentes"),
                                ({"versao_referencia": "c" * 64}, "divergentes"),
                                ({"versao_entrada": None}, "sem_versao")):
            G._gravar_json(raiz / "agy" / caso / "meta.json", dict(meta, **mudanca))
            r = G.avaliar(saida=self.saida, somente_leitura=True)
            self.assertEqual(r["pares"][0][motivo], 1)
            self.assertEqual(r["pares"][0]["acertos"]["destino_ok"]["total"], 0)
            if "versao_referencia" in mudanca:
                self.assertEqual(r["motores"][0]["falhas_entrega"], 1)

    def test_consumo_por_entrega_inclui_falhas_e_nao_inventa_tokens(self):
        casos = [{"segundos": 10, "custo_usd": 0.3, "tk_entrada": 30, "tk_saida": 5, "entrega_valida": True,
                  "juiz": None, "tipo_documento_ok": True, "destino_ok": None},
                 {"segundos": 13, "custo_usd": 0.1, "tk_entrada": 10, "entrega_valida": False}]
        resumo = G._resumo_avaliacao("agy", "saida", casos)
        self.assertEqual(resumo["segundos_por_entrega"], 23)
        self.assertEqual(resumo["tempo_medio_s"], 10)
        self.assertEqual(resumo["custo_usd_por_entrega"], 0.4)
        self.assertEqual(resumo["tk_entrada_por_entrega"], 40)
        self.assertIsNone(resumo["tk_saida_por_entrega"])
        self.assertIsNone(G._por_entrega(casos, "segundos", 0))
        for valor in (-1, False, float("inf"), float("nan"), "100"):
            self.assertIsNone(G._medida(valor))

    def test_avaliar_saida_compara_destino_e_tipo_e_mantem_juiz_cego(self):
        caso_id = "26_18_000001001-1__saida_GEREST_12345678"
        gold = {
            "tipo": "saida", "numero": "26.18.000001001-1", "unidade": "GEREST",
            "texto_documento_final": "Análise Técnica nº 42", "tipo_documento_final": "Análise Técnica",
            "destino_real": " GERCON ", "analise_original": {"modelo": "modelo-original"},
        }
        nova = {
            "modelo": "modelo-novo", "destino_sugerido": "Outra",
            "classificacao": "Outros", "pedido": "Analisar", "pendencias": [], "prioridade": "média",
            "profundidade": "completa", "provavel_resposta": "Emitir despacho.",
            "resposta": {"modelo_id": "", "tipo_sei": "Análise Técnica", "destinatario": "SEINFRA / gercon ",
                         "motivo": "Emitir análise."},
            "documento_gerest": {"tipo": "AT"}, "competencia": "GERCON",
        }
        self.assertEqual(G.avaliar_caso_deterministico(gold, nova),
                         {"destino_ok": True, "tipo_documento_ok": True})
        divergente = dict(nova, destino_sugerido="GERCON",
                          resposta=dict(nova["resposta"], tipo_sei="Despacho", destinatario="GEREST"))
        self.assertEqual(G.avaliar_caso_deterministico(gold, divergente),
                         {"destino_ok": False, "tipo_documento_ok": False})
        sugestao = dict(divergente, provavel_resposta="Elaborar uma nova Análise Técnica.")
        sugestao.pop("resposta")
        self.assertIsNone(G.avaliar_caso_deterministico(gold, sugestao)["destino_ok"])
        self.assertTrue(G.avaliar_caso_deterministico(gold, sugestao)["tipo_documento_ok"])
        G._gravar_json(self.saida / "casos" / caso_id / "gold.json", gold)
        resultados = self.saida / "resultados" / "agy"
        G._gravar_json(resultados / caso_id / "analise.json", nova)
        G._gravar_json(resultados / "26_18_000001001-1" / "analise.json", {})
        relatorio = G.avaliar(saida=self.saida)
        self.assertEqual([r["tipo"] for r in relatorio["motores"]], ["correcao", "saida"])
        self.assertIn("## Saídas", relatorio["relatorio"])
        self.assertIn("| agy | 1/1 | 1/1 | 1/1 | - | - |", relatorio["relatorio"])
        correcao = relatorio["motores"][0]
        self.assertEqual((correcao["casos"], correcao["falhas_entrega"]), (1, 1))
        self.assertEqual(correcao["entregas_validas"], 0)
        self.assertIn('"destinatario": "SEINFRA / gercon "', G.prompt_juiz(gold, nova))
        self.assertEqual(G._resumir_analise_original(nova, "saida")["resposta"], nova["resposta"])
        G._gravar_json(resultados / caso_id / "meta.json", {"codigo_saida": 1, "analise_valida": True})
        (resultados / "26_18_000001001-1" / "analise.json").unlink()
        with patch.object(G, "executar_juiz") as julgar:
            invalida = G.avaliar(juiz=True, saida=self.saida)
        julgar.assert_not_called()
        self.assertEqual(sum(x["falhas_entrega"] for x in invalida["motores"]), 2)
        prompt = G.prompt_juiz(gold, nova)
        self.assertIn("Análise Técnica nº 42", prompt)
        self.assertIn('"tipo": "AT"', prompt)
        self.assertIn('"omissoes": <int>', prompt)
        self.assertNotIn("modelo-original", prompt)
        self.assertNotIn("modelo-novo", prompt)


if __name__ == "__main__":
    unittest.main()


class TestAssinaturaSemHistorico(unittest.TestCase):
    def test_primeira_data_de_assinatura(self):
        import ferramentas.gabarito as G
        txt = ("Documento assinado eletronicamente por Fulano, Analista, em 29/10/2026, às 13:00\n"
               "Documento assinado eletronicamente por Beltrano,\nDiretor, em 28/10/2026, às 13:09")
        self.assertEqual(sorted(G.RE_ASSINATURA.findall(txt)), ["28/10/2026", "29/10/2026"])
