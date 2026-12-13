import json
import shutil
import tempfile
import unittest
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta
from io import StringIO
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
        self.slot = "agy"
        self.mock(PG.piloto, "no_piloto", return_value=True)
        self.mock(PG.piloto, "chamada", new=self.ofertar)
        self.mock(PG.piloto, "validar_claude", return_value="")
        self.mock(AN, "achar_claude", side_effect=AssertionError("Claude inesperado"))
        self.mock(AN, "pasta_consulta", return_value=self.consulta)
        self.mock(AG.ADM, "chamada", side_effect=lambda *a, **kw: nullcontext())
        self.mock(PG.N, "vez_do_claude", side_effect=lambda *a: nullcontext(True))
        self.mock(PG.N, "BASE", self.app)
        self.mock(PG.N.tarefa, "proc", None)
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
        self.registrar_uso_claude = PG.Q.registrar_uso_claude
        self.uso_claude = self.mock(PG.Q, "registrar_uso_claude")
        ocultos = {OCULTO.replace(".", "").replace("-", "")}
        self.mock(PG, "restritos_ocultos", return_value=ocultos)
        self.mock(PG, "_base_pronta", return_value=(
            self.base, {UNIDADE: self.base / UNIDADE}, {UNIDADE: self.processos}, ocultos,
        ))

    @contextmanager
    def ofertar(self, tarefa, **opcoes):
        if self.slot is None:
            yield {"ok": False, "motivo": "Cota em espera", "espera_ate": datetime(2026, 12, 8, 15, 45)}
            return
        fabricante, modelo = {
            "agy": ("gemini", self.perfis["agy"]["modelo"]),
            "codex2": ("codex", self.perfis["codex2"]["modelo"]),
            "conta1": ("claude", "sonnet"),
        }[self.slot]
        yield dict(ok=True, conta=self.slot, fabricante=fabricante, id_cli=modelo, _simulada=True)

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
        progresso, final = [chamada.args[1] for chamada in self.editar.call_args_list
                            if "USO DAS IAs" not in chamada.args[1]]
        self.assertIn("Consultando", progresso)
        self.assertNotIn("Conclusão", progresso)
        self.assertIn("<b>Conclusão</b> &lt;trecho&gt;", final)
        self.assertIn("Resposta do Já SEI!", final)
        self.assertNotIn("Gemini", final)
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
        self.slot = None
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        self.assertIn("Este pedido precisa esperar", self.editar.call_args.args[1])

    def test_revogacao_durante_a_pergunta_impede_entrega(self):
        self.imitar_montagens()
        self.falso("agy", 'print("Resposta que não deve sair")')
        self.unidades.side_effect = [[UNIDADE], [UNIDADE], []]
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        self.assertIn("acesso às caixas consultadas mudou", self.editar.call_args.args[1])
        self.assertNotIn("Resposta que não deve sair", str(self.editar.call_args_list))

    def test_pensar_codex_grava_um_turno_e_separa_o_ponto(self):
        self.imitar_montagens()
        self.slot = "codex2"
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

    def pensar(self):
        self.mock(PJ, "_tem_acesso", return_value=True)
        self.mock(PJ.sei_unidades, "raiz", return_value=self.app)
        self.mock(PJ, "_aviso_sem_acesso", return_value="")
        self.mock(PJ, "_regra_competencias", return_value="Regra de teste")
        PJ._responder_turno(CHAT, DIGITOS, "Qual é o ponto?", UNIDADE, VISIVEL,
                           self.principal, None)

    def executar_texto(self, texto):
        return self.mock(AG, "executar_tarefa", return_value=(texto, None))

    def test_recorte_filtra_mapa_e_indices(self):
        ocultos = PG.restritos_ocultos(CHAT, None)
        omitido = next(iter(ocultos))
        caixa = self.base / UNIDADE
        indices = [caixa / "_mapa.tsv", *(caixa / "dia" / n for n in PG.INDICES_DA_CAIXA)]
        for indice in indices:
            indice.write_text(f"Processo\tAssunto\n{VISIVEL}\tvisível\n{omitido}\tinteressado oculto\n")
        destino = self.raiz / "recorte"
        destino.mkdir()
        PG._entradas_leitura(self.base, {UNIDADE: self.processos}, ocultos, destino)
        for indice in indices:
            with self.subTest(indice=indice.name):
                self.assertEqual((destino / indice.relative_to(self.base)).read_text(),
                                 f"Processo\tAssunto\n{VISIVEL}\tvisível\n")
                self.assertIn("interessado oculto", indice.read_text())

    def test_respostas_avulsas_vazias_recebem_aviso_amigavel(self):
        explicar = self.mock(PG.Q, "explicar_claude")
        execucao = self.executar_texto(" \n ")
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        self.assertIn("Faça a pergunta de novo", self.editar.call_args.args[1])
        execucao.return_value = ("PONTO_CONTESTADO: competência", None)
        self.pensar()
        self.assertIn("Faça a pergunta de novo", self.editar.call_args.args[1])
        explicar.assert_not_called()

    def test_sucesso_do_claude_com_texto_de_limite_nao_esgota_cota(self):
        AN.achar_claude.side_effect = None
        AN.achar_claude.return_value = "claude-falso"
        self.slot = "conta1"
        self.mock(AN.CC, "ativo", return_value="conta1")
        self.mock(PG, "comando_leitura")
        self.mock(PG.Q, "limite_do_plano", return_value=True)
        self.mock(PG, "rodar_leitura", return_value={
            "resposta": "Resposta válida", "codigo": 0, "bruto": "weekly limit", "custo": 0.5,
        })
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        self.assertIs(self.uso_claude.call_args.args[2], False)
        self.assertIn("Resposta válida", self.editar.call_args.args[1])

    def test_retomada_mantem_contexto_admin_durante_execucao(self):
        agora = datetime(2026, 12, 7, 14)
        relogio = self.mock(PJ, "datetime", wraps=datetime)
        relogio.now.return_value = agora
        self.mock(PJ.N, "CHAT_ID", CHAT)
        self.mock(PJ.sei_unidades, "raiz", return_value=self.app)
        self.mock(PJ.sei_unidades, "perfis", return_value={UNIDADE: {}})
        self.enterContext(patch.dict(PJ.N.KILL, ativo=False))
        self.enterContext(patch.dict(vars(PJ.N.ATUAL), pedido_admin=False))
        self.enterContext(patch.dict(PJ.RODANDO, clear=True))
        self.mock(PJ, "_tem_acesso", return_value=True)
        self.mock(PJ.N.tarefa, "ocupada", return_value=False)
        self.mock(PJ, "_enviar_turno_pendente",
                  side_effect=lambda *_: self.assertTrue(PJ.N.pedido_do_admin()))
        PJ.guardar_pendente(CHAT, DIGITOS, "pergunta")
        PJ._retomar_pendentes(agora)
        PJ._enviar_turno_pendente.assert_called_once()
        self.assertFalse(PJ.N.pedido_do_admin())

    def test_consumo_do_claude_vai_para_perfil_da_chamada_apos_troca(self):
        q = PG.Q
        self.uso_claude.side_effect = self.registrar_uso_claude
        AN.achar_claude.side_effect = None
        AN.achar_claude.return_value = "claude-falso"
        self.slot = "conta1"
        ativo = self.mock(AN.CC, "ativo", return_value="conta1")
        self.mock(PG, "comando_leitura")
        self.mock(q, "avisar_uso_claude")
        arq = self.raiz / "cota-conta1.json"
        self.mock(q, "_arq_cota_da_conta", return_value=arq)
        self.mock(AN.CC, "_cota_salva", side_effect=AssertionError("leitura por outro caminho"))
        consumo_ativo = self.mock(q, "registrar_consumo")
        self.mock(q, "gravar_cota")

        def ler(*a, **kw):
            ativo.return_value = "conta2"
            return {"resposta": "OK", "codigo": 0, "bruto": "", "custo": 0.25}

        self.mock(PG, "rodar_leitura", side_effect=ler)
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        q._arq_cota_da_conta.assert_called_once_with("conta1")
        self.assertIn('0.25', arq.read_text())
        consumo_ativo.assert_not_called()

    def test_recorte_reescreve_caminhos_inclui_processo_e_registra_falha(self):
        alias = self.raiz / "alias"
        alias.symlink_to(self.base, target_is_directory=True)
        self.principal = self.app / "caixa" / "dia" / VISIVEL
        self.principal.mkdir(parents=True)
        (self.principal / "resumo.txt").write_text("Principal")
        (self.principal / "dados.json").write_text(json.dumps({"numero": VISIVEL}))
        PG._base_pronta.return_value = (alias, {}, {UNIDADE: {}}, set())
        montar = PJ.montar_instrucao
        self.mock(PJ, "montar_instrucao", side_effect=lambda *a: montar(*a) + f"\n{self.base.resolve()}")
        execucao = self.executar_texto("Resposta")

        def conferir(pid, numero, finalidade, prompt, entradas, **kwargs):
            self.assertNotIn(str(alias), prompt)
            self.assertNotIn(str(self.base), prompt)
            self.assertIn(f"autos/{UNIDADE}/dia/{VISIVEL}", prompt)
            recorte = entradas[0][0]
            pasta = recorte / UNIDADE / "dia" / VISIVEL
            self.assertEqual((pasta / "resumo.txt").read_text(), "Principal")
            self.assertEqual(json.loads((pasta / "dados.json").read_text())["numero"], VISIVEL)
            return "Resposta", None

        execucao.side_effect = conferir
        self.pensar()
        execucao.assert_called_once()
        self.mock(PG, "_entradas_leitura", side_effect=OSError("recorte falhou"))
        self.pensar()
        self.evento.assert_any_call("erro", onde="recorte_leitura", erro="OSError('recorte falhou')")
        self.assertIn("Faça a pergunta de novo", self.editar.call_args.args[1])

    def test_citacao_oculta_prevalece_e_interrupcao_guarda_turno(self):
        self.mock(PG.FiltroParcial, "final_de", return_value=" ")
        execucao = self.executar_texto(OCULTO)
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        self.assertIn("não são suficientes", self.editar.call_args.args[1])
        explicar = self.mock(PG.Q, "explicar_claude")
        execucao.return_value = ("Resposta filtrada", None)
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        self.assertIn("Faça a pergunta de novo", self.editar.call_args.args[1])
        explicar.assert_not_called()
        interrupcao = self.mock(PG.N, "tarefa_interrompida", return_value=True)
        self.pensar()
        interrupcao.assert_called()
        self.assertEqual(PJ._ler_pendentes(self.app / PJ.ARQ_PENDENTES)[0]["texto"], "Qual é o ponto?")

        self.assertIn("Sua mensagem ficou guardada", self.editar.call_args.args[1])

    def test_revogar_caixa_relacionada_impede_gravar_turno(self):
        outra = "OUTRA"
        atuais = {UNIDADE: self.processos, outra: {"26180000000036": self.raiz / "relacionado"}}
        PG._base_pronta.return_value = (self.base, {}, atuais, set())
        self.unidades.return_value = [UNIDADE, outra]
        execucao = self.executar_texto("Nome encontrado na caixa relacionada.")

        def responder(*args, **kwargs):
            self.assertTrue(kwargs["acesso_ok"]())
            self.unidades.return_value = [UNIDADE]
            return execucao.return_value

        execucao.side_effect = responder
        gravar = self.mock(PJ, "_gravar_turno")
        self.pensar()
        gravar.assert_not_called()
        self.assertEqual(self.editar.call_args.args[1], PG.US.NEGADO_RESTRITO)

    def test_revogacao_antes_da_execucao_impede_popen(self):
        self.imitar_montagens()
        self.falso("agy", 'print("Esta tentativa não pode iniciar.")')
        comando = AG._comando_avulso.side_effect

        def montar(conta, *args, **kwargs):
            argv = comando(conta, *args, **kwargs)
            self.unidades.return_value = []
            return argv

        AG._comando_avulso.side_effect = montar
        popen = self.mock(AG.subprocess, "Popen")
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        popen.assert_not_called()
        self.assertIn("acesso às caixas consultadas mudou", self.editar.call_args.args[1])

    def test_reinspecao_descarta_resposta_sem_numero_do_processo_agora_oculto(self):
        execucao = self.executar_texto("A interessada é Maria.")
        def responder(*args, **kwargs):
            PG.restritos_ocultos.return_value = {DIGITOS}
            return execucao.return_value

        execucao.side_effect = responder
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        self.assertIn("confirmar o acesso", self.editar.call_args.args[1])
        self.assertNotIn("Maria", str(self.editar.call_args_list))

    def test_parcial_claude_descarta_texto_de_processo_agora_oculto(self):
        self.slot = "conta1"
        self.mock(AN.CC, "ativo", return_value="conta1")
        self.mock(AN, "proteger_claude")
        self.mock(AN, "ambiente_claude", return_value={})
        self.mock(PG, "_suporta_parciais", return_value=False)
        self.mock(PG, "comando_leitura", return_value=["claude-falso"])
        AN.achar_claude.side_effect = None
        AN.achar_claude.return_value = "claude-falso"
        proc = self.mock(PG.subprocess, "Popen").return_value
        evento = {"type": "assistant", "message": {"content": [{"type": "text", "text": "A interessada é Maria."}]}}
        proc.stdout = StringIO(json.dumps(evento) + "\n")
        proc.wait.return_value = -9
        encerrar = self.mock(PG.os, "killpg")
        PG.restritos_ocultos.return_value = {DIGITOS}
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        encerrar.assert_called_once()
        self.assertIn("confirmar o acesso", self.editar.call_args.args[1])
        self.assertNotIn("Maria", str(self.editar.call_args_list))

    def test_pasta_extra_de_outra_caixa_ou_numero_fica_fora_do_prompt_e_recorte(self):
        montar = self.mock(PJ, "_ler_analise")
        execucao = self.executar_texto("Resposta")
        PG._base_pronta.return_value = (self.base, {}, {UNIDADE: {}}, set())

        def conferir(pid, numero, finalidade, prompt, entradas, **kwargs):
            self.assertNotIn("Resumo que deve ser omitido", prompt)
            self.assertFalse(list(entradas[0][0].rglob("dados.json")))
            return "Resposta", None

        execucao.side_effect = conferir
        for raiz, numero in ((self.raiz / "outra-caixa", VISIVEL), (self.app / "caixa", OCULTO)):
            with self.subTest(raiz=raiz, numero=numero):
                self.principal = raiz / "dia" / VISIVEL
                self.principal.mkdir(parents=True)
                (self.principal / "dados.json").write_text(json.dumps({"numero": numero}))
                (self.principal / "resumo.txt").write_text("Resumo que deve ser omitido")
                self.pensar()
        montar.assert_not_called()
        self.assertEqual(execucao.call_count, 2)

    def test_so_normas_filtra_referencia_oculta_na_resposta(self):
        self.executar_texto(f"O Regimento menciona {OCULTO}.")
        PG._responder_ja_sei("O que diz o Regimento da SEINFRA?")
        PG._base_pronta.assert_not_called()
        self.assertNotIn(OCULTO, self.editar.call_args.args[1])
        self.assertIn("não são suficientes", self.editar.call_args.args[1])

    def test_cota_inativa_invalida_preserva_o_proprio_arquivo(self):
        self.mock(AN.CC, "ativo", return_value="conta2")
        self.mock(PG.Q, "avisar_uso_claude")
        arq = self.raiz / "cota.json"
        self.mock(PG.Q, "_arq_cota_da_conta", return_value=arq)
        for bruto in ("{", "[]", '{"uso": null}'):
            with self.subTest(bruto=bruto):
                arq.write_text(bruto)
                self.registrar_uso_claude(PG.time.time(), custo=0.25, perfil="conta1")
                self.assertEqual(arq.read_text(), bruto)
        self.evento.assert_any_call("erro", onde="registrar_uso_claude", conta="conta1",
                                   etapa="ler_cota", erro="JSONDecodeError")

    def test_falha_ao_gravar_cota_inativa_preserva_resposta(self):
        self.uso_claude.side_effect = self.registrar_uso_claude
        self.slot = "conta1"
        AN.achar_claude.side_effect = None
        AN.achar_claude.return_value = "claude-falso"
        self.mock(AN.CC, "ativo", return_value="conta2")
        self.mock(PG.Q, "avisar_uso_claude")
        self.mock(PG.Q, "_arq_cota_da_conta", return_value=self.raiz / "cota.json")
        self.mock(PG.N, "_gravar_json_atomico", side_effect=PermissionError)
        self.mock(PG, "comando_leitura")
        self.mock(PG, "rodar_leitura", return_value=dict(resposta="Resposta válida.", codigo=0, bruto="", custo=0.25))
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        self.assertIn("Resposta válida.", self.editar.call_args.args[1])
        self.evento.assert_any_call("erro", onde="registrar_uso_claude", conta="conta1",
                                   etapa="gravar_cota", erro="PermissionError")

    def test_retomadas_sem_ia_preservam_pendente_ate_expirar(self):
        self.mock(PJ.sei_unidades, "raiz", return_value=self.app)
        self.mock(PJ, "_regra_competencias", return_value="Regra de teste")
        self.mock(AN, "pasta_do_processo", return_value=self.principal)
        self.mock(PG.N.tarefa, "ocupar", return_value=True)
        self.mock(PG.N.tarefa, "liberar")
        execucao = self.executar_texto("")
        self.slot = None
        agora = datetime(2026, 12, 7, 14)
        relogio = self.mock(PJ, "datetime")
        relogio.now.return_value = agora
        relogio.fromisoformat.side_effect = datetime.fromisoformat
        PJ.guardar_pendente(CHAT, DIGITOS, "Pergunta", avisar=False)
        caminho = self.app / PJ.ARQ_PENDENTES
        pendente = PJ._ler_pendentes(caminho)[0]
        for horas in (1, 2):
            relogio.now.return_value = agora + timedelta(hours=horas)
            PJ._executar_turno(CHAT, DIGITOS, "Pergunta", None, pendente, None)
            atualizado, = PJ._ler_pendentes(caminho)
            self.assertEqual(atualizado, {**pendente, "espera_ate": "2026-12-08 15:45:00"})
            pendente = atualizado
        relogio.now.return_value = agora + timedelta(hours=25)
        PJ._executar_turno(CHAT, DIGITOS, "Pergunta", None, pendente, None)
        self.assertEqual(PJ._ler_pendentes(caminho), [])
        execucao.assert_not_called()

    def test_pergunte_finaliza_progresso_quando_interrompido_antes_de_rodar(self):
        self.mock(PG, "ler_avulsa", return_value={"interrupcao": "antes_de_rodar"})
        PG._responder_ja_sei(f"O que consta no processo {VISIVEL}?")
        self.assertIn("Pergunta interrompida", self.editar.call_args.args[1])

    def test_conferir_conta_le_identidade_e_cota_sob_troca(self):
        q = PG.Q
        identidade = {"email": "teste@example.invalid", "org": "", "plano": ""}

        def logada():
            self.assertTrue(AN.CC.TROCA._is_owned())
            return identidade

        def cota():
            self.assertTrue(AN.CC.TROCA._is_owned())
            return {}

        self.mock(q, "conta_logada", side_effect=logada)
        self.mock(q, "ler_cota", side_effect=cota)
        self.mock(q, "ler_conta", return_value=identidade)
        self.assertFalse(q.conferir_conta())
