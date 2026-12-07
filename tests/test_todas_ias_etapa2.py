import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import contextmanager, nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from jasei import analise as AN, antigravity as AG, documentos as DOC, pensar_ponto as PP, processo_novo as PN


SLOT_PERMITIDO = AN.slot_avulso_permitido


class TarefasAvulsas(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raiz = Path(tmp.name)
        self.perfis = {}
        for slot in ("agy", "codex2"):
            perfil = dict(AG.CONTAS[slot])
            perfil["estado_cli"] = self.raiz / slot
            perfil["estado_cli"].mkdir()
            binario = (self.raiz / ".codex/packages/standalone/releases/v/bin/codex"
                       if slot == "codex2" else self.raiz / "bin/agy")
            binario.parent.mkdir(parents=True)
            perfil["bin"] = binario
            self.perfis[slot] = perfil
        remendo = patch.dict(AG.CONTAS, self.perfis)
        remendo.start()
        self.addCleanup(remendo.stop)
        self.mock(AG, "HOME", self.raiz)
        self.mock(AN, "slot_avulso_permitido", return_value=True)
        self.mock(AN.CC, "atualizar_gemini")
        self.mock(AG, "disponivel", return_value=True)
        self.mock(AG, "modelo", return_value="modelo-falso")
        self.mock(AG.N, "evento")
        self.mock(AG.ADM, "chamada", side_effect=lambda *a, **kw: nullcontext())
        self.mock(AG.N, "vez_do_claude", side_effect=lambda *a: nullcontext(True))
        base = self.raiz / "app"
        base.mkdir()
        (base / ".claude").symlink_to(Path(__file__).resolve().parents[1] / ".claude")
        self.mock(AG.N, "BASE", base)
        self.mock(AN.CC, "restricao", return_value="")
        self.ordem = self.mock(AN.CC, "ordem")

    def mock(self, obj, nome, *args, **kw):
        remendo = patch.object(obj, nome, *args, **kw)
        self.addCleanup(remendo.stop)
        return remendo.start()

    def cotas(self, ativo="conta1", **slots):
        self.ordem.return_value = [dict(pid=k, pode=v) for k, v in slots.items()]
        self.mock(AN.CC, "ativo", return_value=ativo)
        AN.slot_avulso_permitido.side_effect = lambda pid, previsto=None, *, regra_manha=True: slots.get(pid, False)

    def test_escolha(self):
        self.cotas(conta1=False, codex2=False)
        self.assertIsNone(AN.escolher_slot_avulso())
        self.cotas(conta1=False, agy=True, conta2=True)
        self.assertEqual(AN.escolher_slot_avulso(), "agy")
        self.assertEqual(AN.escolher_slot_avulso(("agy",)), "conta2")
        self.assertTrue(self.ordem.call_args.kwargs["incluir_gemini"])
        # Vez do Claude: fica na conta ativa se ela pode, sem trocar o perfil do robô.
        self.cotas(ativo="conta1", conta2=True, conta1=True)
        self.assertEqual(AN.escolher_slot_avulso(), "conta1")
        self.cotas(ativo="conta1", conta2=True, conta1=False)
        self.assertEqual(AN.escolher_slot_avulso(), "conta2")

    def falso(self, slot, script):
        binario = self.perfis[slot]["bin"]
        binario.write_text("#!/usr/bin/python3\nimport json, sys\nfrom pathlib import Path\n" + script)
        binario.chmod(0o700)

    def bwrap_sem_scope(self):
        montar = AG._comando_avulso

        def sem_scope(*args):
            cmd = montar(*args)
            return cmd[cmd.index("bwrap"):]

        self.mock(AG, "_comando_avulso", side_effect=sem_scope)

    def imitar_montagens(self):
        # Executa os mesmos argv dos CLIs, mesmo em hosts sem namespaces.
        def montar(conta, area, prompt, prazo, modelo, entradas, texto):
            for origem, relativo in entradas:
                destino = area / relativo
                destino.parent.mkdir(exist_ok=True, parents=True)
                if origem.is_dir():
                    shutil.copytree(origem, destino)
                else:
                    shutil.copyfile(origem, destino)
            return AG._argumentos(conta, self.perfis[conta]["bin"], area, prompt, prazo, modelo, texto_final=texto)
        self.mock(AG, "_comando_avulso", side_effect=montar)

    def test_modelo_indisponivel_passa_para_codex_uma_vez(self):
        self.imitar_montagens()
        self.cotas(conta1=False, agy=True, codex2=True)
        entrada = self.raiz / "texto"
        entrada.write_text("conclusão do arquivo")
        self.falso("agy", 'print("model unavailable", file=sys.stderr)\nsys.exit(1)')
        self.falso("codex2", 'p = Path(sys.argv[sys.argv.index("--output-last-message") + 1])\n'
                   'p.write_text(Path("recorte").read_text())\nprint("diagnóstico")')
        texto, _ = AN.executar_avulsa(AN.escolher_slot_avulso(), lambda slot:
            AG.executar_tarefa(slot, "123", "conferencia", "pedido", [(entrada, "recorte")], texto_final=True))
        self.assertEqual(texto, "conclusão do arquivo")
        self.assertEqual([c.kwargs["conta"] for c in AG.N.evento.call_args_list], ["agy", "codex2"])

    def test_documento_so_publica_json_desta_tentativa(self):
        self.imitar_montagens()
        pasta = self.raiz / "processo"
        docs = pasta / "documentos"
        docs.mkdir(parents=True)
        for nome in ("1.txt", "1.png", "2.png", "3.png", "outro.txt"):
            (docs / nome).write_text(nome)
        (pasta / "dados.json").write_text(json.dumps({"documentos": [
            dict(ordem=1, arquivo="1.txt", imagens=["1.png", "2.png", "3.png"])]}))
        saida = pasta / "analises_docs/001.json"
        saida.parent.mkdir()
        saida.write_text('{"resumo":"anterior"}')
        for script in ('pass', 'Path("001.json").write_text("{")', 'Path("001.json").symlink_to("dados.json")'):
            self.falso("agy", script)
            with self.subTest(script=script), self.assertRaises((ValueError, OSError)):
                DOC._documento_avulso("agy", pasta, "123", 1, None)
            self.assertEqual(json.loads(saida.read_text()), {"resumo": "anterior"})
        self.falso("agy", 'assert json.loads(Path("dados.json").read_text())["documentos"][0]["imagens"] == ["1.png","2.png"]\n'
                   'assert sorted(p.name for p in Path("documentos").iterdir()) == ["1.png","1.txt","2.png"]\n'
                   'Path("001.json").write_text(json.dumps({"resumo":Path("documentos/1.txt").read_text()}))')
        with patch.object(DOC.US, "pode_ver_processo", return_value=True):
            DOC._documento_avulso("agy", pasta, "123", 1, None)
        self.assertEqual(json.loads(saida.read_text()), {"resumo": "1.txt"})

    def test_classificacao_importa_so_campos_do_anexo(self):
        self.imitar_montagens()
        self.mock(PN, "PASTA_NOVOS", self.raiz)
        arq = PN.caminho_novo("1")
        pasta = arq.parent / "arquivos"
        pasta.mkdir(parents=True)
        arquivo = pasta / "a.txt"
        arquivo.write_text("Ofício")
        anterior = {"id": "1", "arquivos": [{"arquivo": arquivo.name, "caminho": str(arquivo)}],
                    "classificacao": [{"tipo_sei": "Anexo"}]}
        arq.write_text(json.dumps(anterior))
        self.falso("agy", 'pass')
        with self.assertRaises(ValueError):
            PN._classificar_com_slot("agy", "1", anterior, None)
        self.assertEqual(json.loads(arq.read_text()), anterior)
        self.falso("agy", 'p = Path("novo.json")\nn = json.loads(p.read_text())\na = n["arquivos"][0]\n'
                   'n["classificacao"] = [dict(arquivo=a["caminho"], caminho="/falso", lixo="x", '
                   'tipo_sei=Path(a["caminho"]).read_text())]\nn["etapa"]="alterada"\np.write_text(json.dumps(n))')
        PN._classificar_com_slot("agy", "1", anterior, None)
        novo = json.loads(arq.read_text())
        self.assertNotIn("etapa", novo)
        classificacao, = novo["classificacao"]
        self.assertNotIn("lixo", classificacao)
        self.assertEqual((classificacao["tipo_sei"], classificacao["caminho"]), ("Ofício", str(arquivo)))

    def test_classificacao_externa_e_pelo_nome_preservam_edicao_concorrente(self):
        self.imitar_montagens()
        self.mock(PN, "PASTA_NOVOS", self.raiz)
        arq = PN.caminho_novo("2")
        pasta = arq.parent / "arquivos"
        pasta.mkdir(parents=True)
        arquivo = pasta / "b.txt"
        arquivo.write_text("Memorial")
        anterior = {"id": "2", "arquivos": [{"arquivo": arquivo.name, "caminho": str(arquivo)}]}
        arq.write_text(json.dumps(dict(anterior, etapa="nova")))   # outra parte do robô mexeu durante a IA
        self.falso("agy", 'p = Path("novo.json")\nn = json.loads(p.read_text())\n'
                   'n["classificacao"] = [dict(tipo_sei="Memorial")]\np.write_text(json.dumps(n))')
        PN._classificar_com_slot("agy", "2", anterior, None)
        novo = json.loads(arq.read_text())
        self.assertEqual((novo["etapa"], novo["classificacao"][0]["tipo_sei"]), ("nova", "Memorial"))
        arq.write_text(json.dumps(dict(anterior, etapa="nova")))
        self.assertTrue(PN._classificar_pelo_nome("2", anterior, "teste"))
        novo = json.loads(arq.read_text())
        self.assertEqual(novo["etapa"], "nova")
        self.assertTrue(novo["classificacao"])

    def test_esgota_slots_e_cancelamento_encerra(self):
        self.cotas(agy=True, codex2=True, conta2=True)
        self.mock(AN, "achar_claude", return_value="simulado")
        chamadas = []

        def indisponivel(slot):
            chamadas.append(slot)
            raise AG.SlotIndisponivel("modelo indisponível " + slot)

        with self.assertRaisesRegex(ValueError, "modelo indisponível conta2"):
            AN.executar_avulsa("agy", indisponivel)
        self.assertEqual(chamadas, ["agy", "codex2", "conta2"])
        with patch.object(AN.N, "tarefa_interrompida", return_value=True), self.assertRaises(ValueError):
            AN.executar_avulsa("agy", indisponivel)
        self.assertEqual(len(chamadas), 3)

    def test_previsto_filtra_claude_e_limite_com_sucesso_troca(self):
        self.cotas(conta1=True, agy=True)
        AN.slot_avulso_permitido.side_effect = SLOT_PERMITIDO
        self.mock(AN.CC, "avaliar", return_value={"pode": True})
        cota = self.mock(AN.Q, "cota_permite", return_value=(False, "Sem margem."))
        self.assertEqual(AN.escolher_slot_avulso(previsto=3), "agy")
        cota.assert_called_once_with(previsto=3, perfil="conta1", regra_manha=True)
        self.mock(AN.Q, "explicar_claude", return_value="Cota esgotada.")
        with self.assertRaisesRegex(AG.SlotIndisponivel, "Cota esgotada"):
            AN.verificar_claude_avulso(0, "session limit")

    def test_troca_claude_dentro_da_vez_inclusive_leitura(self):
        dentro = False

        @contextmanager
        def vez(*args):
            nonlocal dentro
            self.assertFalse(dentro)
            dentro = True
            try:
                yield True
            finally:
                dentro = False

        def trocar(slot, por):
            self.assertTrue(dentro)
            return True, ""

        self.mock(AN.N, "vez_do_claude", side_effect=vez)
        self.mock(AN.CC, "ativo", return_value="conta1")
        usar = self.mock(AN.CC, "usar", side_effect=trocar)
        self.mock(AN, "achar_claude", return_value="falso")
        self.mock(AN.Q, "cota_permite", return_value=(True, ""))
        self.mock(AN, "_executar_claude", return_value=(0, "", None))
        AN.executar_avulsa("conta2", lambda _: AN._rodar_claude("instrução"))
        self.mock(AN, "proteger_claude", side_effect=RuntimeError("fim simulado"))
        def leitura():
            return PP.PG.rodar_leitura([], self.raiz, None, "", set(), lambda: True,
                                       slot_avulso="conta2", previsto=1)
        leitura()
        self.assertEqual(usar.call_count, 2)
        AN.slot_avulso_permitido.return_value = False
        self.assertEqual(leitura()["codigo"], -3)
        self.assertEqual(usar.call_count, 2)

    @unittest.skipUnless(shutil.which("bwrap"), "bwrap ausente")
    def test_estado_so_devolve_credencial(self):
        self.bwrap_sem_scope()
        for slot, sub, credencial, config in [
                ("codex2", ".codex", "auth.json", "config.toml"),
                ("agy", ".gemini/antigravity-cli", "antigravity-oauth-token", "settings.json")]:
            with self.subTest(slot=slot):
                estado = self.perfis[slot]["estado_cli"]
                if slot == "agy":
                    estado /= "antigravity-cli"
                    estado.mkdir()
                (estado / credencial).write_text('{"teste":1}')
                (estado / config).write_text("original")
                (estado / "AGENTS.md").write_text("privado")
                self.falso(slot, f"""p = Path.home() / {sub!r}
assert (p / {config!r}).read_text() == "original"
assert not (p / "AGENTS.md").exists()
(p / {credencial!r}).write_text('{{"teste":2}}')
(p / {config!r}).write_text("alterado")
(p / "AGENTS.md").write_text("alterado")
""")
                AG.executar_tarefa(slot, "123", "triagem", "pedido", [])
                self.assertEqual((estado / credencial).read_text(), '{"teste":2}')
                self.assertEqual((estado / config).read_text(), "original")
                self.assertEqual((estado / "AGENTS.md").read_text(), "privado")
                self.falso(slot, f"""p = Path.home() / {sub!r} / {credencial!r}
p.unlink()
p.symlink_to({config!r})""")
                with self.assertRaises(ValueError):
                    AG.executar_tarefa(slot, "123", "triagem", "pedido", [])
                self.assertEqual((estado / credencial).read_text(), '{"teste":2}')

    @unittest.skipUnless(shutil.which("bwrap"), "bwrap ausente")
    def test_conferencia_bwrap_oculta_processo_mesmo_presente_na_base(self):
        self.bwrap_sem_scope()
        base = self.raiz / "base"
        unidade = PP.sei_unidades.ativa()
        processos = {}
        relacionado = "25180000030750"
        for chave in ("123", "456", relacionado):
            pasta = base / unidade / "dia" / chave
            pasta.mkdir(parents=True)
            (pasta / "resumo.txt").write_text(chave)
            processos[chave] = pasta
        self.mock(PP.PG, "_base_pronta", return_value=(base, {}, {unidade: processos}, {"456"}))
        self.mock(PP.PJ, "_regra_competencias", return_value="regra")
        self.mock(AN, "pasta_consulta", return_value=self.raiz)
        (PP.N.BASE / "normas").mkdir()
        self.falso("agy", f"""autos = Path("autos") / {unidade!r} / "dia"
assert (autos / "123/resumo.txt").read_text() == "123"
assert (autos / {relacionado!r} / "resumo.txt").read_text() == {relacionado!r}
assert not (autos / "456/resumo.txt").exists()
assert not Path({str(processos["456"] / "resumo.txt")!r}).exists()
print(json.dumps(dict(procede="não", motivo="verificado")))""")
        pontos = [{"fala": relacionado}]
        self.assertEqual(PP._conferir("123", "123", processos["123"], pontos, "agy")["motivo"], "verificado")

    def test_claude_classificacao_nova_oficial_e_preserva_edicao(self):
        self.mock(PN, "PASTA_NOVOS", self.raiz)
        arq = PN.caminho_novo("1")
        arq.parent.mkdir()
        anterior = dict(id="1", arquivos=[dict(arquivo="a", caminho="a")],
                        classificacao=[dict(tipo_sei="Antiga")], aviso_classificacao="pelo nome")
        arq.write_text(json.dumps(anterior))
        tipos = PN.N.BASE / "estado/_tipos_externo.json"
        tipos.parent.mkdir()
        tipos.write_text('{"tipos":["Ofício"]}')
        def gerar(tipo):
            def rodar(*args, **kwargs):
                candidato, = arq.parent.glob("*/novo.json")
                novo = json.loads(candidato.read_text())
                self.assertNotIn("classificacao", novo)
                novo["etapa"] = "ignorada"
                if tipo:
                    novo["classificacao"] = [dict(tipo_sei=tipo)]
                candidato.write_text(json.dumps(novo))
                PN.alterar_novo("1", etapa="edição concorrente")
                return 0, ""
            return rodar
        for tipo in (None, "Inexistente"):
            with patch.object(AN, "rodar_claude", side_effect=gerar(tipo)), self.assertRaises(ValueError):
                PN._classificar_com_slot("conta1", "1", anterior, None)
            self.assertEqual(PN.ler_novo("1")["aviso_classificacao"], "pelo nome")
        with patch.object(AN, "rodar_claude", side_effect=gerar("Ofício")):
            PN._classificar_com_slot("conta1", "1", anterior, None)
        atual = PN.ler_novo("1")
        self.assertEqual(atual["classificacao"][0]["tipo_sei"], "Ofício")
        self.assertEqual(atual["etapa"], "edição concorrente")
        self.assertNotIn("aviso_classificacao", atual)

    def test_documento_sem_arquivo_usa_texto_e_saida_na_subpasta(self):
        self.imitar_montagens()
        pasta = self.raiz / "processo"
        pasta.mkdir()
        (pasta / "dados.json").write_text('{"documentos":[{"ordem":1,"arquivo":"ausente.pdf"}]}')
        with self.assertRaisesRegex(ValueError, "Nenhum texto"):
            DOC._documento_avulso("agy", pasta, "123", 1, None)
        (pasta / "para_analise.txt").write_text("pedido")
        self.falso("agy", 'Path("analises_docs/001.json").write_text(json.dumps('
                   '{"resumo":Path("para_analise.txt").read_text()}))')
        with patch.object(DOC.US, "pode_ver_processo", return_value=True):
            DOC._documento_avulso("agy", pasta, "123", 1, None)
        self.assertEqual(json.loads((pasta / "analises_docs/001.json").read_text())["resumo"], "pedido")

    def test_painel_documento_traduz_falhas_de_arquivo(self):
        painel = self.mock(DOC.N, "Painel").return_value
        self.mock(DOC.US, "pode_ver_processo", return_value=True)
        self.mock(AN, "pasta_do_processo", return_value=self.raiz)
        self.mock(DOC.N, "modulo_resumo")
        self.mock(DOC.N, "em_thread", side_effect=lambda alvo, **kw: alvo())
        self.mock(DOC.N, "tarefa", Mock())
        self.mock(AN, "escolher_slot_avulso", return_value="agy")
        for erro in (FileNotFoundError("/tmp/privado"), OSError("/tmp/privado"),
                     KeyError("documentos"), json.JSONDecodeError("JSON inválido", "", 0)):
            with self.subTest(erro=erro), patch.object(DOC, "_documento_avulso", side_effect=erro):
                DOC.analisar_documento.__wrapped__("123", 1)
                mensagem, icone = painel.concluir.call_args.args
                self.assertIn("Confira a coleta", mensagem)
                self.assertNotIn("/tmp/", mensagem)
                self.assertEqual(icone, "⚠️")

    def test_tokens_codex_registra_cota_sem_total_de_tokens(self):
        sessoes = self.raiz / "sessions"
        pasta = sessoes / "2026/12/07"
        pasta.mkdir(parents=True)
        eventos = [dict(type="session_meta", payload={"cwd": str(self.raiz)}),
                   dict(type="event_msg", payload=dict(type="token_count", rate_limits={"primary": {}}))]
        (pasta / "sessao.jsonl").write_text("\n".join(map(json.dumps, eventos)))
        self.mock(AG, "interpretar_uso_codex", return_value={"sessao_pct": 0.3})
        guardar = self.mock(AN.CC, "guardar_uso")
        self.assertEqual(AG._tokens_codex("codex2", self.raiz, 0, sessoes), {})
        guardar.assert_called_once_with("codex2", {"sessao_pct": 0.3})

    def test_diagnostico_avulsa_antes_de_retornar(self):
        chamar = self.mock(AN, "_rodar_claude", return_value=(1, "falha", None))
        self.mock(AN.Q, "registrar_uso_claude")
        memoria = self.mock(AN, "corte_de_memoria", side_effect=[{"mb": 1}, None])
        rede = self.mock(AN.RT, "falha_de_conexao", return_value=True)
        with AN.usar_claude_pedido({"slot": "conta1", "avulsa": True}):
            self.assertIn("memória", AN.rodar_claude("teste")[1])
            rede.assert_not_called()
            self.assertIn("conexão", AN.rodar_claude("teste")[1])
        self.assertEqual(chamar.call_count, 2)
        self.assertEqual(memoria.call_count, 2)
        rede.assert_called_once()

    def test_ponto_le_so_conclusao_do_stdout(self):
        self.imitar_montagens()
        self.cotas(agy=True)
        base = self.raiz / "autos"
        base.mkdir()
        unidade = PP.sei_unidades.ativa()
        pasta = base / unidade / "dia/123"
        pasta.mkdir(parents=True)
        (pasta / "resumo.txt").touch()
        self.mock(PP.PG, "_base_pronta", return_value=(base, {}, {unidade: {"123": pasta}}, set()))
        self.mock(PP.PJ, "_regra_competencias", return_value="regra")
        self.mock(AN, "pasta_consulta", return_value=self.raiz)
        self.mock(PP.N, "BASE", self.raiz)
        (self.raiz / "normas").mkdir()
        self.falso("agy", """print(json.dumps(dict(procede="não", motivo="stderr")), file=sys.stderr)
print("jetski:", json.dumps(dict(procede="não", motivo="log")))
print(json.dumps(dict(procede="não", motivo="autos")))""")
        self.assertEqual(PP._conferir("123", "123", base / "dia/123", [], "agy")["motivo"], "autos")
        self.assertFalse(PP.PG._base_pronta.call_args.kwargs["incluir_analises"])

    @unittest.skipUnless(shutil.which("bwrap"), "bwrap ausente")
    def test_codex_falso_com_sessoes_descartaveis_e_saida_limitada(self):
        self.bwrap_sem_scope()
        estado = self.perfis["codex2"]["estado_cli"]
        (estado / "sessions").mkdir()
        (estado / "sessions/anterior").touch()
        entrada = self.raiz / "leia"
        entrada.write_text("dados")
        self.falso("codex2", 'import os\ns = Path(os.environ["CODEX_HOME"]) / "sessions"\n'
                   'assert not list(s.iterdir())\n(s / "nova").touch()\n'
                   'p = Path(sys.argv[sys.argv.index("--output-last-message") + 1])\n'
                   'p.write_text(Path("entrada").read_text())\nPath("resultado").write_text("ok")')
        for _ in range(2):
            self.assertEqual(AG.executar_tarefa("codex2", "123", "documento", "pedido", [(entrada, "entrada")],
                                                saidas=["resultado"], texto_final=True), ("dados", {"resultado": "ok"}))
        self.assertEqual([p.name for p in (estado / "sessions").iterdir()], ["anterior"])
        with patch.object(AG, "LIMITE_SAIDA", 3), self.assertRaisesRegex(ValueError, "inválida"):
            AG.executar_tarefa("codex2", "123", "documento", "pedido", [(entrada, "entrada")], texto_final=True)

    @unittest.skipUnless(shutil.which("bwrap"), "bwrap ausente")
    def test_bwrap_real_le_apenas_recorte(self):
        self.falso("agy", "pass")
        raiz = self.raiz / "tentativa"
        area = raiz / "trabalho"
        area.mkdir(parents=True)
        (raiz / "home").mkdir()
        entrada = self.raiz / "visivel"
        entrada.write_text("recorte")
        casa = Path("/home/gustavo")
        with patch.object(AG, "HOME", casa):
            cmd = AG._comando_avulso("agy", area, "pedido", 20, "falso", [(entrada, "entrada")], False)
        cmd = cmd[cmd.index("bwrap"):cmd.index(str(self.perfis["agy"]["bin"]), cmd.index("--chdir"))]
        def rodar(*args):
            return subprocess.run(cmd + list(map(str, args)), capture_output=True, timeout=10)
        r = rodar("/bin/cat", "entrada")
        self.assertEqual((r.returncode, r.stdout), (0, b"recorte"), r.stderr)
        for caminho in (casa / "sei_coleta/CLAUDE.md", casa / ".config/sei_coleta/telegram.json", entrada):
            # Se a máscara regredir, detecta a presença antes de abrir qualquer arquivo privado.
            self.assertEqual(rodar("/usr/bin/test", "!", "-e", caminho).returncode, 0)

        self.assertNotEqual(rodar("/bin/sh", "-c", "echo alterado > entrada").returncode, 0)
        self.assertEqual(entrada.read_text(), "recorte")


class CodexSemCreditos(unittest.TestCase):
    def test_sem_creditos_e_cota(self):
        saida = "ERROR: Your workspace is out of credits. Ask your workspace owner to refill in order to continue."
        self.assertEqual(AG.classificar(1, saida, "codex2"), ("cota", 12 * 3600))
