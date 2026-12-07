import shutil
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from jasei import analise as AN, antigravity as AG, pensar as PJ, pergunte as PG


CHAT = 125
UNIDADE = "GERCON"
VISIVEL = "26.18.000000001-0"
OCULTO = "26.18.000000002-8"
DIGITOS = "26180000000010"


class ConversasAvulsas(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = self.raiz / "app"
        (self.app / "normas").mkdir(parents=True)
        (self.app / "normas/_indice.txt").write_text("Norma de teste")
        self.consulta = self.app / "consulta"
        self.base = self.consulta / "pergunta-base-teste"
        self.processos = {}
        for numero in (VISIVEL, OCULTO):
            pasta = self.base / UNIDADE / "dia" / numero
            pasta.mkdir(parents=True)
            (pasta / "resumo.txt").write_text(numero)
            self.processos[numero.replace(".", "").replace("-", "")] = pasta
        self.principal = self.processos[DIGITOS]
        self.perfis = {}
        for slot, binario in (("agy", "bin/agy"), ("codex2", ".codex/packages/standalone/releases/v/bin/codex")):
            estado = self.raiz / slot
            estado.mkdir()
            binario = self.raiz / binario
            binario.parent.mkdir(parents=True, exist_ok=True)
            self.perfis[slot] = dict(AG.CONTAS[slot], bin=binario, estado_cli=estado)
        self.enterContext(patch.dict(AG.CONTAS, self.perfis))
        self.enterContext(patch.dict(vars(PG.N.ATUAL), chat=CHAT))
        self.enterContext(PJ.sei_unidades.usar(UNIDADE))
        self.mock(AG, "HOME", self.raiz)
        self.mock(AG, "disponivel", return_value=True)
        self.mock(AG, "modelo", side_effect=lambda slot: self.perfis[slot]["modelo"])
        self.mock(AN.CC, "atualizar_gemini")
        self.ordem = self.mock(AN.CC, "ordem", return_value=[dict(pid="agy", pode=True)])
        self.mock(AN, "slot_avulso_permitido", return_value=True)
        self.mock(AN, "achar_claude", side_effect=AssertionError("Claude inesperado"))
        self.mock(AN, "pasta_consulta", return_value=self.consulta)
        self.mock(AG.ADM, "chamada", side_effect=lambda *a, **kw: nullcontext())
        self.mock(PG.N, "vez_do_claude", side_effect=lambda *a: nullcontext(True))
        self.mock(PG.N, "BASE", self.app)
        self.mock(PG.N, "registrar")
        self.mock(PG.N, "conversa")
        self.evento = self.mock(PG.N, "evento")
        self.enviar = self.mock(PG.N, "enviar", return_value=42)
        self.editar = self.mock(PG.N, "editar")
        self.mock(PG.US, "nivel_de", return_value="servidor")
        self.unidades = self.mock(PG.US, "unidades_do_chat", return_value=[UNIDADE])
        self.mock(PJ.US, "pode_ver_processo", return_value=True)
        self.mock(PG.N, "com_assunto", side_effect=lambda texto, **kw: texto)
        self.mock(PG.Q, "custo_previsto", return_value=1)
        self.mock(PG.Q, "horario_para_tentar", return_value=None)
        self.uso_claude = self.mock(PG.Q, "registrar_uso_claude")
        ocultos = {OCULTO.replace(".", "").replace("-", "")}
        self.mock(PG, "restritos_ocultos", return_value=ocultos)
        self.mock(PG, "_base_pronta", return_value=(
            self.base, {UNIDADE: self.base / UNIDADE}, {UNIDADE: self.processos}, ocultos,
        ))

    def mock(self, obj, nome, *args, **kwargs):
        return self.enterContext(patch.object(obj, nome, *args, **kwargs))

    def falso(self, slot, script):
        binario = self.perfis[slot]["bin"]
        binario.write_text("#!/usr/bin/python3\nimport sys\nfrom pathlib import Path\n" + script)
        binario.chmod(0o700)

    def imitar_montagens(self):
        def montar(conta, area, prompt, prazo, modelo, entradas, texto):
            for origem, relativo in entradas:
                shutil.copytree(origem, area / relativo)
            return AG._argumentos(conta, self.perfis[conta]["bin"], area, prompt, prazo, modelo, texto_final=texto)

        self.mock(AG, "_comando_avulso", side_effect=montar)

    def resposta_codex(self, texto, verificacoes=""):
        self.falso("codex2", verificacoes + f"""
p = Path(sys.argv[sys.argv.index("--output-last-message") + 1])
p.write_text({texto!r})
print("diagnóstico do Codex")
""")

    def test_pergunte_gemini_entrega_so_texto_final_formatado(self):
        self.imitar_montagens()
        self.falso("agy", """
assert Path("normas/_indice.txt").is_file()
assert "autos/GERCON" in sys.argv[-1]
print("diagnóstico do stderr", file=sys.stderr)
print("jetski: diagnóstico do stdout")
print("**Conclusão** <trecho>")
""")
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        progresso, final = [chamada.args[1] for chamada in self.editar.call_args_list]
        self.assertIn("Consultando", progresso)
        self.assertNotIn("Conclusão", progresso)
        self.assertIn("<b>Conclusão</b> &lt;trecho&gt;", final)
        self.assertIn("Gemini", final)
        self.assertNotIn("diagnóstico", final)
        self.uso_claude.assert_not_called()

    def test_numero_oculto_invalida_a_resposta_inteira(self):
        self.imitar_montagens()
        self.falso("agy", f'print("O processo {OCULTO} tem dado reservado.")')
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        mensagens = str(self.enviar.call_args_list + self.editar.call_args_list)
        self.assertNotIn(OCULTO, mensagens)
        self.assertNotIn("dado reservado", mensagens)
        self.assertIn("não são suficientes", mensagens)

    @unittest.skipUnless(shutil.which("bwrap"), "bwrap ausente")
    def test_bwrap_rejeita_processo_oculto_mesmo_quando_presente_na_base(self):
        montar = AG._comando_avulso

        def sem_scope(*args):
            cmd = montar(*args)
            return cmd[cmd.index("bwrap"):]

        self.mock(AG, "_comando_avulso", side_effect=sem_scope)
        oculto = self.base / UNIDADE / "dia" / OCULTO / "resumo.txt"
        self.assertTrue(oculto.is_file())
        self.falso("agy", f"""
assert Path("autos/{UNIDADE}/dia/{VISIVEL}/resumo.txt").read_text() == {VISIVEL!r}
assert not Path("autos/{UNIDADE}/dia/{OCULTO}").exists()
assert not Path({str(oculto)!r}).exists()
assert Path("normas/_indice.txt").is_file()
print("Recorte verificado")
""")
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        self.assertIn("Recorte verificado", self.editar.call_args.args[1])

    def test_so_normas_roda_com_autos_vazios(self):
        self.imitar_montagens()
        self.falso("agy", """
assert not list(Path("autos").iterdir())
assert Path("normas/_indice.txt").is_file()
print("Consulte o Regimento.")
""")
        PG._responder_ja_sei("O que diz o Regimento da SEINFRA?")
        PG._base_pronta.assert_not_called()
        self.assertIn("Consulte o Regimento", self.editar.call_args.args[1])

    def test_sem_ia_envia_aviso_de_cota(self):
        self.ordem.return_value = []
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        aviso = self.enviar.call_args.args[0]
        self.assertIn("Sem IA disponível agora", aviso)
        self.assertIn("Atingimos o limite de uso das IAs", aviso)
        self.editar.assert_not_called()

    def test_modelo_indisponivel_tenta_segundo_slot(self):
        self.imitar_montagens()
        self.ordem.return_value += [dict(pid="codex2", pode=True)]
        self.falso("agy", 'print("model unavailable", file=sys.stderr)\nsys.exit(1)')
        self.resposta_codex("Resposta do segundo slot.")
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        final = self.editar.call_args.args[1]
        self.assertIn("Resposta do segundo slot", final)
        self.assertIn("Codex", final)
        self.assertNotIn("diagnóstico", str(self.editar.call_args_list))
        chamadas = [c.kwargs["conta"] for c in self.evento.call_args_list if c.args == ("chamada_ia",)]
        self.assertEqual(chamadas, ["agy", "codex2"])

    def test_revogacao_durante_a_pergunta_impede_entrega(self):
        self.imitar_montagens()
        self.falso("agy", 'print("Resposta que não deve sair")')
        self.unidades.side_effect = [[UNIDADE], []]
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        self.assertIn("acesso às caixas consultadas mudou", self.editar.call_args.args[1])
        self.assertNotIn("Resposta que não deve sair", str(self.editar.call_args_list))

    def test_pensar_codex_grava_um_turno_e_separa_o_ponto(self):
        self.imitar_montagens()
        self.ordem.return_value = [dict(pid="codex2", pode=True)]
        self.mock(PJ.sei_unidades, "raiz", return_value=self.app)
        self.mock(PJ, "_turno_ainda_vale", return_value=True)
        self.mock(PJ, "_regra_competencias", return_value="Regra de teste")
        self.mock(AN, "pasta_do_processo", return_value=self.principal)
        self.mock(PG.N.tarefa, "ocupar", return_value=True)
        self.mock(PG.N.tarefa, "liberar")
        PJ.acrescentar(CHAT, DIGITOS, "pessoa", "Histórico anterior", set())
        self.resposta_codex("A análise precisa de revisão.\nPONTO_CONTESTADO: competência",
                            'assert "Histórico anterior" in sys.argv[-1]\n'
                            'assert not Path("estado/pensar").exists()\n'
                            'assert not Path("autos/GERCON/dia/26.18.000000002-8").exists()\n'
                            'assert "--resume" not in sys.argv\n')
        PJ._executar_turno(CHAT, DIGITOS, "Qual é o ponto?", None, None, None)
        hist = PJ.carregar(CHAT, DIGITOS)
        self.assertEqual([t["texto"] for t in hist["turnos"]],
                         ["Histórico anterior", "Qual é o ponto?", "A análise precisa de revisão."])
        self.assertEqual([p["ponto"] for p in hist["pontos"]], ["competência"])
        final = self.editar.call_args.args[1]
        self.assertIn("Codex", final)
        self.assertNotIn("PONTO_CONTESTADO", final)
        self.uso_claude.assert_not_called()
