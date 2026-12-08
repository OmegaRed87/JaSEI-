import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jasei import analise as AN, antigravity as AG, nucleo as N, rotinas as RT

NUMERO = "26.18.000000001-1"
NOME = "26_18_000000001-1"
ROTEIRO = "analisar-minucioso.md"
DIARIO = "pranchas_conferidas.md"


class HarnessUnicoTests(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.base = self.raiz / "sei_coleta"
        self.unidade = self.base / "unidades/GERCON"
        self.relativa = Path("caixa/2026-12-08") / NOME
        self.pasta = self.unidade / self.relativa
        self.pasta.mkdir(parents=True)
        self.area = self.raiz / "area"
        self.copia = self.area / NOME
        self.copia.mkdir(parents=True)

    def test_pedido_reaproveita_instrucao_e_traduz_caminhos(self):
        continuacao = "\nContinuação: leia o memorial."
        with (patch.object(N, "BASE", self.base), patch.object(AG.sei_unidades, "raiz", return_value=self.unidade),
              patch.object(AN, "pasta_do_processo", return_value=self.pasta),
              patch.object(AN.PN, "ler_modelos", return_value=[])):
            resposta = AG._instrucao_resposta(ROTEIRO)
            instrucao = (
                f"Roteiro pelo tipo. Leia `{self.pasta}/`, `{self.relativa}/dados.json` e "
                f"`./{self.relativa}/resumo.txt`. Use `{self.unidade}/caixa/_mapa.tsv`, "
                f"`{self.base}/normas/` e `{self.base}/.claude/roteiros/r.md`. "
                f"O identificador `{self.unidade}-vizinha` é diferente.\n{resposta}{continuacao}"
            )
            pedido = AG.pedido(NUMERO, ROTEIRO, self.area, continuacao=continuacao, instrucao=instrucao)
        for trecho in ("Roteiro pelo tipo.", f"`{NOME}/dados.json`", f"`{NOME}/resumo.txt`",
                       "`./caixa/_mapa.tsv`", "`./normas/`", "`./.claude/roteiros/r.md`",
                       "`CLAUDE.md`, `perfil.md`", ".claude/agy/complemento.md",
                       f"{NOME}/analise_anterior.json", f"Grave apenas `{NOME}/analise.json`",
                       f"`{NOME}/{DIARIO}`", ", ".join(N.AGY_COMANDOS), "`./unidades/GERCON-vizinha`"):
            self.assertIn(trecho, pedido)
        self.assertNotIn(str(self.pasta), pedido)
        self.assertNotIn(str(self.relativa), pedido)
        self.assertEqual(pedido.count(resposta), 1)
        self.assertEqual(pedido.count(continuacao), 1)

    def test_pedido_sem_instrucao_le_roteiro_e_acrescenta_resposta(self):
        roteiro = self.area / ".claude/commands" / ROTEIRO
        roteiro.parent.mkdir(parents=True)
        roteiro.write_text("Analise $ARGUMENTS.", encoding="utf-8")
        with patch.object(AG, "_instrucao_resposta", return_value="Resposta automática."):
            pedido = AG.pedido(NUMERO, ROTEIRO, self.area, continuacao="Retome a leitura.")
        self.assertIn(f"Analise {NUMERO}.\nRetome a leitura.\nResposta automática.", pedido)
        self.assertIn("Ao terminar, responda em português em até cinco linhas.", pedido)

    def test_regras_comuns_sao_lidas_pelos_motores(self):
        repo = Path(__file__).resolve().parents[1]
        regra = ".claude/regras/analise_comum.md"
        comum = (repo / regra).read_text(encoding="utf-8")
        complemento = (repo / ".claude/agy/complemento.md").read_text(encoding="utf-8")
        self.assertIn(regra, (repo / "CLAUDE.md").read_text(encoding="utf-8"))
        for trecho in ("Processos relacionados", "Cobranças e reiterações", "Diligência de órgão de controle",
                       "Pranchas: só marque", "Antes de gravar, releia o pedido"):
            self.assertIn(trecho, comum)
            self.assertNotIn(trecho, complemento)
        self.assertNotIn("Antigravity", comum)
        self.assertIn("calculos_entrada.json", complemento)
        self.assertIn("Na triagem ou na atualização", complemento)

    def gravar_candidata(self):
        cobertura = dict(documentos_total=2, documentos_lidos=1, pranchas_total=1, pranchas_conferidas=1,
                         nao_lidos=[dict(documento="Memorial", motivo="leitura pendente")])
        analise = dict(pedido="novo", classificacao="A", prioridade="média", provavel_resposta="",
                       pendencias=[], profundidade="minuciosa", cobertura=cobertura)
        (self.copia / "analise.json").write_text(json.dumps(analise), encoding="utf-8")
        (self.copia / DIARIO).write_text("Folha 1 conferida.\n", encoding="utf-8")

    def test_gemini_recebe_instrucao_e_publica_parcial_com_diario(self):
        self.gravar_candidata()
        parcial = self.raiz / "estado/rodada.json"
        instrucao = "Roteiro expandido e tempo disponível."
        with (N.usar_tarefa(N.Tarefa()), patch.dict(N.KILL, ativo=False), patch.object(N, "AGY_CONTA", "agy"),
              patch.object(AN, "escolher_motor", return_value="agy"),
              patch.object(AN, "pasta_do_processo", return_value=self.pasta),
              patch.object(AN, "instrucao_de", return_value=instrucao),
              patch.object(AN, "preparar_contexto_relacionados"),
              patch.object(AG, "rodar", return_value=(0, "", self.area)) as rodar,
              patch.object(AN, "rodar_claude") as claude,
              patch.object(RT, "arq_parcial", return_value=parcial),
              patch.object(RT, "cobertura_suficiente", return_value=False)):
            resultado = AN._analisar_processo_agora(NUMERO, None, ROTEIRO, True, False, None, {})
            self.assertEqual(resultado, (False, "parcial"))
            self.assertEqual(RT.estado_parcial(NUMERO, []), "continuar")
        rodar.assert_called_once()
        self.assertEqual(rodar.call_args.kwargs["instrucao"], instrucao)
        claude.assert_not_called()
        atual = json.loads((self.pasta / "analise.json").read_text(encoding="utf-8"))
        self.assertEqual((atual["profundidade"], atual["motor"]), ("minuciosa parcial", "agy"))
        self.assertEqual((self.pasta / DIARIO).read_text(encoding="utf-8"), "Folha 1 conferida.\n")

    def test_falha_na_publicacao_restaura_diario_e_analise(self):
        self.gravar_candidata()
        analise = self.pasta / "analise.json"
        diario = self.pasta / DIARIO
        analise.write_text('{"pedido": "vigente"}', encoding="utf-8")
        diario.write_text("Diário anterior.\n", encoding="utf-8")
        with patch.object(N, "_gravar_json_atomico", side_effect=OSError):
            self.assertFalse(AG.importar(self.area, NUMERO, self.pasta, conta="agy", minuciosa=True))
        self.assertEqual(analise.read_text(encoding="utf-8"), '{"pedido": "vigente"}')
        self.assertEqual(diario.read_text(encoding="utf-8"), "Diário anterior.\n")
