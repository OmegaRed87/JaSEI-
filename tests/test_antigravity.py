import json
import os
import subprocess
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

import sei_resumo
from jasei import analise as AN, antigravity as AG, nucleo as N, usuarios as US

NUMERO = "26.18.000000001-1"
NOME = "26_18_000000001-1"
OUTRO = "26_18_000000002-2"
ROTEIRO = "analisar-processo.md"
COTA = 'AGY_ERROR: {"status":"RESOURCE_EXHAUSTED","error_code":429,"short_error":"Resets in 2h28m29s."}'
ANALISE = dict(pedido="novo", classificacao="A", prioridade="média", provavel_resposta="", pendencias=[])


class DiagnosticoTests(unittest.TestCase):
    def test_classificar(self):
        for rc, saida, esperado in (
            (0, "Análise gravada.", "ok"),
            (3, COTA, "cota"),
            (0, 'no output produced — a tool required the "read_file" permission (auto-denied)', "negado"),
            (3, 'AGY_ERROR: {"status":"UNAUTHENTICATED","error_code":401}', "auth"),
            (1, "Authentication failed", "auth"),
            (2, "bwrap: operação não permitida", "erro"),
        ):
            with self.subTest(esperado=esperado):
                self.assertEqual(AG.classificar(rc, saida)[0], esperado)
        self.assertEqual(AG.classificar(3, COTA), ("cota", 8909))


class AreaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.raiz = Path(temp.name)
        self.base = self.raiz / "repo"
        self.caixa = self.base / "caixa"
        self.pasta = self.caixa / "2026-12-03" / NOME
        self.outra = self.pasta.with_name(OUTRO)
        self.areas = self.raiz / "sei_coleta_arquivo" / "agy_areas"

    def gravar(self, caminho, texto="teste"):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(texto, encoding="utf-8")

    def test_comando_isola_dados_e_remonta_area(self):
        privados = (".config/sei_coleta", ".ssh", ".claude", ".claude-conta2", ".claude-conta3",
                    "perfis", ".config/gmail-conta", "sei_coleta", "sei_coleta_arquivo", ".agy-conta2",
                    ".config/sei_chrome_agente", ".var", ".config/google-chrome", ".config/chromium",
                    ".config/perfil-chromium-beta", ".config/google-chrome-dev")
        for rel in privados:
            (self.raiz / rel).mkdir(parents=True, exist_ok=True)
        arquivo_chrome = self.raiz / ".config/chrome.conf"
        self.gravar(arquivo_chrome)
        area = self.areas / NOME
        estado = self.raiz / ".gemini"
        with patch.multiple(AG, HOME=self.raiz, AREAS=self.areas,
                            CONTAS={"agy": {"home": self.raiz, "bin": self.raiz / "agy", "estado_cli": estado,
                                             "modelo": "Gemini 4 Hydrogen (XHigh)"},
                                    "agy2": {"home": self.raiz / ".agy-conta2",
                                             "estado_cli": self.raiz / ".agy-conta2/.gemini"}}), \
                patch.multiple(N, BASE=self.raiz / "sei_coleta", PRIVADO=self.raiz / ".config/sei_coleta",
                               AGY_COMANDOS=("grep", "cat")):
            cmd = AG.comando("agy", area, "pedido", 123)
            with patch.object(N, "AGY_COMANDOS", ()):
                sem_terminal = AG.comando("agy", area, "pedido", 123)
        self.assertEqual(cmd[:9], ["systemd-run", "--user", "--scope", "--quiet", "-p", "MemoryMax=2G",
                                  "-p", "TasksMax=256", "--"])
        self.assertIn("123s", cmd)
        self.assertIn("-p=pedido", cmd)
        allow = json.loads(cmd[cmd.index("--settings") + 1])["permissions"]["allow"]
        self.assertEqual(allow, ["read_file(*)", "command(grep)", "command(cat)"])
        self.assertNotIn("command(*)", allow)
        self.assertEqual(json.loads(sem_terminal[sem_terminal.index("--settings") + 1]),
                         {"model": "Gemini 4 Hydrogen (XHigh)", "permissions": {"allow": ["read_file(*)"]}})
        for rel in privados:
            pos = cmd.index(str(self.raiz / rel))
            self.assertEqual(cmd[pos - 1], "--tmpfs")
        pos = cmd.index(str(arquivo_chrome))
        self.assertEqual(cmd[pos - 2:pos], ["--ro-bind", "/dev/null"])
        self.assertEqual(cmd[cmd.index("--bind"):cmd.index("--bind") + 9],
                         ["--bind", str(area), str(area), "--bind", str(estado), str(estado),
                          "--ro-bind", str(self.raiz / "sei_coleta/normas"), str(area / "normas")])
        self.assertLess(cmd.index(str(self.areas.parent)), cmd.index(str(area)))
        self.assertEqual(cmd.count(str(self.raiz / ".config/sei_coleta")), 1)

    def test_preparar_snapshot_e_limpar_areas_antigas(self):
        self.gravar(self.pasta / "analise.json", '{"pedido":"vigente"}')
        self.gravar(self.pasta / "calculos_entrada.json", "{}")
        self.gravar(self.pasta / "calculos_entrada.anterior.json", "{}")
        self.gravar(self.pasta / "resumo.txt")
        self.gravar(self.outra / "resumo.txt")
        self.gravar(self.outra / "documentos/secreto.pdf")
        self.gravar(self.caixa / "_mapa.tsv")
        self.gravar(self.base / "normas/norma")
        self.gravar(self.base / ".claude/settings.local.json")
        self.gravar(self.base / ".claude/worktrees/arquivo")
        self.gravar(self.base / ".claude/commands" / ROTEIRO, "Analise $ARGUMENTS")
        for arquivo in ("CLAUDE.md", "siglas.md", "aprendizados.md", "unidades/GEREST/perfil.md"):
            self.gravar(self.base / arquivo)
        antiga = self.areas / f"20000101-000000_{NOME}"
        antiga.mkdir(parents=True)
        os.utime(antiga, (1, 1))
        atalho = self.areas / f"20000102-000000_{NOME}"
        atalho.symlink_to(self.pasta, target_is_directory=True)
        resumo = Mock()
        resumo.caixa_dir.return_value = self.caixa
        resumo.gerar_mapa.return_value = self.caixa / "_mapa.tsv"
        resumo.pastas_da_caixa.return_value = [self.pasta, self.outra]
        with patch.object(AG, "AREAS", self.areas), patch.object(N, "BASE", self.base), \
                patch.object(N, "modulo_resumo", return_value=resumo), \
                patch.object(AG.sei_unidades, "PERFIS_DIR", self.base / "unidades"):
            area = AG.preparar_area(NUMERO, self.pasta, ROTEIRO, "GEREST")
        self.assertFalse(antiga.exists())
        self.assertTrue(atalho.is_symlink())
        self.assertTrue((self.pasta / "analise.json").exists())
        self.assertFalse((area / NOME / "analise.json").exists())
        self.assertFalse((area / NOME / "calculos_entrada.json").exists())
        self.assertFalse((area / NOME / "calculos_entrada.anterior.json").exists())
        self.assertEqual((area / NOME / "analise_anterior.json").read_text(), '{"pedido":"vigente"}')
        self.assertFalse(list((area / "caixa").rglob(NOME)))
        self.assertEqual([p.name for p in (area / "caixa").rglob("resumo.txt")], ["resumo.txt"])
        self.assertFalse(list((area / "caixa").rglob("*.pdf")))
        self.assertTrue((area / "caixa/_mapa.tsv").is_file())
        self.assertFalse(list((area / "normas").iterdir()))
        self.assertFalse((area / ".claude/settings.local.json").exists())
        self.assertFalse((area / ".claude/worktrees").exists())
        self.assertIn(f"Analise {NUMERO}", AG.pedido(NUMERO, ROTEIRO, area))

    def test_importar_valida_e_carimba(self):
        area = self.areas / NOME
        arq = area / NOME / "analise.json"
        anterior = self.pasta / "analise.json"
        self.gravar(anterior, '{"pedido":"vigente"}')
        for texto in ("[", "[]", '{"pedido":"  "}', '{"pedido":42}'):
            self.gravar(arq, texto)
            self.assertFalse(AG.importar(area, NUMERO, self.pasta))
        arq.unlink()
        arq.symlink_to(anterior)
        self.assertFalse(AG.importar(area, NUMERO, self.pasta))
        arq.unlink()
        self.gravar(arq, json.dumps(dict(ANALISE, motor="claude", modelo="incorreto")))
        calc = arq.with_name("calculos_entrada.json")
        calc.symlink_to(anterior)
        self.assertFalse(AG.importar(area, NUMERO, self.pasta))
        self.assertEqual(anterior.read_text(), '{"pedido":"vigente"}')
        calc.unlink()
        for dados in ({}, [], None):
            self.gravar(calc, json.dumps(dados))
            self.assertFalse(AG.importar(area, NUMERO, self.pasta))
            self.assertEqual(anterior.read_text(), '{"pedido":"vigente"}')
        self.gravar(calc, '{"secoes":[]}')
        self.assertTrue(AG.importar(area, NUMERO, self.pasta, conta="agy"))
        analise = json.loads(anterior.read_text())
        self.assertEqual((analise["pedido"], analise["motor"], analise["modelo"]),
                         ("novo", "agy", "Gemini 4 Hydrogen (XHigh)"))
        self.assertEqual(json.loads((self.pasta / calc.name).read_text()), {"secoes": []})

    def test_prancha_sem_imagem_nao_conta(self):
        area = self.areas / NOME
        docs = area / NOME / "documentos"
        docs.mkdir(parents=True, exist_ok=True)
        pr = [{"folha": f"0{i}/02", "conferido": "texto vetorial"} for i in (1, 2)]
        a = dict(ANALISE, pranchas=pr, cobertura={"pranchas_total": 2, "pranchas_conferidas": 2})
        AG.pranchas_sem_imagem(a, area, NUMERO)
        self.assertEqual(a["cobertura"]["pranchas_conferidas"], 0)
        self.assertTrue(a["pranchas"][0]["conferido"].startswith("não verificada"))
        (docs / "004_img_p1.png").write_bytes(b"x")
        (docs / "004_img_p1_q1.png").write_bytes(b"x")  # recorte não é prancha
        a = dict(ANALISE, pranchas=[{"conferido": "ok"}, {"conferido": "ok"}],
                 cobertura={"pranchas_total": 2, "pranchas_conferidas": 2})
        AG.pranchas_sem_imagem(a, area, NUMERO)
        self.assertEqual(a["cobertura"]["pranchas_conferidas"], 1)
        self.assertEqual(a["pranchas"][0]["conferido"], "ok")

    def test_valida_campos_da_analise(self):
        area = self.areas / NOME
        arq = area / NOME / "analise.json"
        for campo, valor in (("pedido", " "), ("classificacao", 1), ("prioridade", "normal"),
                             ("prioridade", []), ("provavel_resposta", None), ("pendencias", {})):
            for dados in (dict(ANALISE, **{campo: valor}), {k: v for k, v in ANALISE.items() if k != campo}):
                with self.subTest(campo=campo, dados=dados):
                    self.gravar(arq, json.dumps(dados))
                    with self.assertRaises(ValueError):
                        AG.ler_analise(area, NUMERO)
                    self.assertFalse(AG.importar(area, NUMERO, self.pasta))
        for extras in ({}, {"profundidade": "minuciosa", "cobertura": []},
                       {"profundidade": "minuciosa parcial", "cobertura": {}}):
            self.gravar(arq, json.dumps(dict(ANALISE, **extras)))
            with self.assertRaises(ValueError):
                AG.ler_analise(area, NUMERO, minuciosa=True)
            self.assertFalse(AG.importar(area, NUMERO, self.pasta, minuciosa=True))
        self.gravar(arq, json.dumps(dict(ANALISE, profundidade="minuciosa", cobertura={})))
        self.pasta.mkdir(parents=True)
        self.assertTrue(AG.importar(area, NUMERO, self.pasta, minuciosa=True, conta="agy"))

    def test_importar_sem_calculos_arquiva_entrada_antiga(self):
        area = self.areas / NOME
        self.gravar(area / NOME / "analise.json", json.dumps(ANALISE))
        entrada = self.pasta / "calculos_entrada.json"
        anterior = entrada.with_name("calculos_entrada.anterior.json")
        self.gravar(entrada, '{"versao":2}')
        self.gravar(anterior, '{"versao":1}')
        with patch.object(N, "_gravar_json_atomico", side_effect=OSError):
            self.assertFalse(AG.importar(area, NUMERO, self.pasta, conta="agy"))
        self.assertEqual(entrada.read_text(), '{"versao":2}')
        self.assertEqual(anterior.read_text(), '{"versao":1}')
        self.assertTrue(AG.importar(area, NUMERO, self.pasta, conta="agy"))
        self.assertFalse(entrada.exists())
        self.assertEqual(anterior.read_text(), '{"versao":2}')

    def test_rodar_registra_cota_sem_executar_cli(self):
        area = self.areas / NOME
        area.mkdir(parents=True)
        proc = Mock(returncode=3)
        proc.communicate.return_value = (COTA, None)
        proc.poll.return_value = 3
        with patch.object(N, "BASE", self.base), N.usar_tarefa(N.Tarefa()), \
                patch.object(AG, "preparar_area", return_value=area), patch.object(AG, "pedido", return_value="pedido"), \
                patch.object(N, "vez_do_claude", return_value=nullcontext(True)), \
                patch.object(AG.subprocess, "Popen", return_value=proc) as popen:
            codigo, mensagem, destino = AG.rodar(NUMERO, self.pasta, ROTEIRO)
            self.assertEqual(codigo, 3)
            self.assertIn("Cota", mensagem)
            self.assertEqual(destino, area)
            self.assertFalse(AG.disponivel("agy"))
            self.assertFalse(AG.disponivel("agy2"))
        self.assertEqual((area / "agy.saida").read_text(), COTA)
        self.assertEqual(popen.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(popen.call_args.kwargs["cwd"], area)

    def test_rodar_encerra_grupo_quando_tarefa_para(self):
        area = self.areas / NOME
        area.mkdir(parents=True)
        tarefa = N.Tarefa()
        proc = Mock(pid=123, returncode=-9)

        def comunicar(timeout):
            if not tarefa.parar:
                tarefa.parar = True
                raise subprocess.TimeoutExpired("mock", timeout)
            return "saída parcial", None

        proc.communicate.side_effect = comunicar
        with N.usar_tarefa(tarefa), patch.object(N, "BASE", self.base), \
                patch.object(AG, "preparar_area", return_value=area), patch.object(AG, "pedido", return_value="pedido"), \
                patch.object(N, "vez_do_claude", return_value=nullcontext(True)), \
                patch.object(AG.subprocess, "Popen", return_value=proc), patch.object(AG.os, "killpg") as matar:
            codigo, _, _ = AG.rodar(NUMERO, self.pasta, ROTEIRO)
        self.assertEqual(codigo, -3)
        matar.assert_called_once_with(123, AG.signal.SIGKILL)
        self.assertIsNone(tarefa.proc)
        self.assertEqual((area / "agy.saida").read_text(), "saída parcial")


class IntegracaoTests(unittest.TestCase):
    def test_escolher_motor(self):
        for modo, disponivel, esgotada, troca, esperado in (
            ("desligado", True, "cota", None, "claude"),
            ("sempre", True, "", None, "agy"),
            ("sempre", False, "", None, "claude"),
            ("reserva", True, "", None, "claude"),
            ("reserva", True, "cota", "conta2", "claude"),
            ("reserva", True, "cota", None, "agy"),
        ):
            with self.subTest(modo=modo, esgotada=esgotada, troca=troca), \
                    patch.object(AG, "disponivel", return_value=disponivel), \
                    patch.object(AN.CC, "esgotada", return_value=esgotada), \
                    patch.object(AN.CC, "trocar_se_esgotada", return_value=troca):
                self.assertEqual(AN.escolher_motor(False, False, modo, "agy2"), esperado)

    def test_fallback_unico_quando_agy_falha_no_modo_sempre(self):
        for modo, codigo, chamadas in (("sempre", 3, 1), ("reserva", 3, 0), ("sempre", -3, 0)):
            def rodar(*args, **kwargs):
                N.AGY_MODO = "reserva" if modo == "sempre" else "sempre"
                return codigo, "erro de cota", None

            with self.subTest(modo=modo, codigo=codigo), tempfile.TemporaryDirectory() as d, \
                    N.usar_tarefa(N.Tarefa()), patch.object(N, "AGY_MODO", modo), \
                    patch.object(AN, "escolher_motor", return_value="agy"), \
                    patch.object(AN, "achar_claude", return_value="claude"), \
                    patch.object(AN, "pasta_do_processo", return_value=Path(d)), \
                    patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                    patch.object(AN, "instrucao_de", return_value="instrução"), \
                    patch.object(AG, "rodar", side_effect=rodar) as agy, \
                    patch.object(AN, "rodar_claude", return_value=(1, "erro de execução")) as claude:
                self.assertFalse(AN.analisar_processo_agora(NUMERO)[0])
                agy.assert_called_once()
                self.assertEqual(claude.call_count, chamadas)

    def test_agy_sem_analise_aponta_log_em_ambos_os_roteiros(self):
        for roteiro in (ROTEIRO, "analisar-minucioso.md"):
            with self.subTest(roteiro=roteiro), tempfile.TemporaryDirectory() as d, \
                    N.usar_tarefa(N.Tarefa()), patch.object(N, "AGY_MODO", "reserva"), \
                    patch.object(AN, "escolher_motor", return_value="agy"), \
                    patch.object(AN, "pasta_do_processo", return_value=Path(d)), \
                    patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                    patch.object(AN, "instrucao_de", return_value="instrução"), \
                    patch.object(AG, "rodar", return_value=(0, "", Path(d))), \
                    patch.object(AN.RT, "cobertura_suficiente") as cobertura:
                self.assertEqual(AN.analisar_processo_agora(NUMERO, comando=roteiro, manual=True),
                                 (False, f"o Gemini terminou sem gravar analise.json; veja {d}/agy.saida"))
                cobertura.assert_not_called()

    def test_analise_publicada_preserva_carimbo_e_aplica_calculos(self):
        with tempfile.TemporaryDirectory() as d:
            pasta = Path(d) / "coleta"
            pasta.mkdir()
            area = Path(d) / "area"
            origem = area / NOME
            origem.mkdir(parents=True)
            (origem / "analise.json").write_text(json.dumps(dict(ANALISE, profundidade="completa")))
            def rodar(*args, **kwargs):
                N.AGY_CONTA = "agy2"
                return 0, "", area

            with N.usar_tarefa(N.Tarefa()), patch.object(AN, "escolher_motor", return_value="agy"), \
                    patch.object(N, "AGY_CONTA", "agy"), \
                    patch.object(AN, "pasta_do_processo", return_value=pasta), \
                    patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                    patch.object(AN, "instrucao_de", return_value="instrução"), \
                    patch.object(AG, "rodar", side_effect=rodar) as agy, \
                    patch.object(AN, "rodar_claude") as claude, patch.object(AN, "aplicar_calculos") as calcular, \
                    patch.object(AN, "USO_MODELO", Mock(nome="opus")), \
                    patch.object(AN.R, "avisar_pessoal_da_analise"), patch.object(AN, "aprender_exigencias"):
                self.assertEqual(AN.analisar_processo_agora(NUMERO), (True, ""))
            resultado = json.loads((pasta / "analise.json").read_text())
        claude.assert_not_called()
        self.assertEqual(agy.call_args.kwargs["conta"], "agy")
        calcular.assert_called_once_with(NUMERO, processo_travado=True)
        self.assertEqual(resultado["modelo"], "Gemini 4 Hydrogen (XHigh)")
        self.assertEqual(resultado["motor"], "agy")
        self.assertIn("analisado_em", resultado)

    def test_opus_explicito_passa_direto_para_claude(self):
        with tempfile.TemporaryDirectory() as d, N.usar_tarefa(N.Tarefa()), \
                patch.object(AN, "OPUS_PEDIDO", {(AN.sei_unidades.ativa(), NUMERO)}), \
                patch.object(AN, "escolher_motor", return_value="agy") as escolher, \
                patch.object(AN, "achar_claude", return_value="claude"), \
                patch.object(AN, "pasta_do_processo", return_value=Path(d)), \
                patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                patch.object(AN, "instrucao_de", return_value="instrução"), \
                patch.object(AG, "rodar") as agy, \
                patch.object(AN, "rodar_claude", return_value=(1, "erro")) as claude:
            AN.analisar_processo_agora(NUMERO, comando="analisar-minucioso.md", manual=True)
        escolher.assert_not_called()
        agy.assert_not_called()
        claude.assert_called_once()

    def test_espelho_compara_sem_importar(self):
        atual = {"classificacao": "A", "prioridade": "alta", "pendencias": ["x"],
                 "relacionados": [{"processo": OUTRO}]}
        candidata = {"classificacao": "B", "prioridade": "normal", "pendencias": [],
                     "relacionados": [{"processo": "26.18.000000002-2"}],
                     "cobertura": {"documentos_total": 1, "documentos_lidos": 1}}
        with tempfile.TemporaryDirectory() as d, patch.object(N, "tarefa_atual", return_value=Mock()), \
                patch.object(AN, "pasta_do_processo", return_value=Path(d)), \
                patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                patch.object(N, "em_thread", side_effect=lambda alvo, **kwargs: alvo()), \
                patch.object(N, "Painel"), patch.object(N, "enviar") as enviar, \
                patch.object(N, "modulo_resumo", return_value=sei_resumo), \
                patch.object(sei_resumo, "analise_de", return_value=(atual, "")), \
                patch.object(N, "AGY_CONTA", "agy2"), patch.object(AG, "disponivel", return_value=True), \
                patch.object(AG, "rodar", return_value=(0, "", Path(d))) as rodar, \
                patch.object(AG, "ler_analise", return_value=candidata), patch.object(AG, "importar") as importar:
            AN.cmd_agy.__wrapped__(f"/agy {NUMERO}")
        importar.assert_not_called()
        self.assertEqual(rodar.call_args.kwargs["conta"], "agy2")
        texto = enviar.call_args.args[0]
        for trecho in ("A → B", "alta → normal", "1 → 0", "1/1 documentos", "26.18.000000002-2", "Tempo do espelho"):
            self.assertIn(trecho, texto)

    def test_espelho_sem_cota_nao_ocupa_tarefa(self):
        tarefa = Mock()
        with patch.object(N, "tarefa_atual", return_value=tarefa), \
                patch.object(AN, "pasta_do_processo", return_value=Path("/tmp")), \
                patch.object(N, "AGY_CONTA", "agy"), patch.object(AG, "disponivel", return_value=False), \
                patch.object(AG, "_cotas", return_value={"agy": "2099-01-01T14:30:00"}), \
                patch.object(N, "enviar") as enviar:
            AN.cmd_agy.__wrapped__(f"/agy {NUMERO}")
        tarefa.ocupar.assert_not_called()
        enviar.assert_called_once_with("Cota do Antigravity esgotada. Tente após 14:30.")

    def test_espelho_conclui_painel_em_caso_de_falha(self):
        for codigo, candidata, mensagem in (
            (-3, ANALISE, "Análise interrompida."),
            (0, [], "O Gemini terminou sem gravar uma análise válida."),
            (0, ANALISE, "Falha no espelho do Antigravity (RuntimeError)."),
        ):
            with self.subTest(codigo=codigo, candidata=candidata), \
                    patch.object(N, "tarefa_atual", return_value=Mock()), \
                    patch.object(AN, "pasta_do_processo", return_value=Path("/tmp")), \
                    patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                    patch.object(N, "em_thread", side_effect=lambda alvo, **kwargs: alvo()), \
                    patch.object(N, "Painel") as painel, patch.object(N, "enviar") as enviar, \
                    patch.object(N, "modulo_resumo", return_value=Mock(analise_de=Mock(return_value=({}, "")))), \
                    patch.object(AG, "disponivel", return_value=True), \
                    patch.object(AG, "rodar", return_value=(codigo, "", Path("/tmp"))), \
                    patch.object(AG, "ler_analise", return_value=candidata), \
                    patch.object(AN, "_comparar_espelho", side_effect=RuntimeError):
                AN.cmd_agy.__wrapped__(f"/agy {NUMERO}")
                painel.return_value.concluir.assert_called_once_with(mensagem, "⚠️")
                enviar.assert_not_called()

    def test_cartao_mostra_o_motor(self):
        reg = {"numero": NUMERO, "em_caixa": True, "documentos": []}
        for motor, modelo, rotulo in (("agy", None, "Gemini Hydrogen"), ("agy2", None, "Gemini Orchestrator"),
                                      (None, "opus", "Claude Opus"), (None, "sonnet", "Claude Sonnet")):
            a = {"pedido": "x", "profundidade": "minuciosa", "motor": motor, "modelo": modelo,
                 "analisado_em": "2026-12-03 14:00"}
            with patch.object(sei_resumo, "carregar", return_value=(Path("/tmp/x"), reg, a, "")):
                texto = sei_resumo.cartao_processo(NUMERO)["texto"]
            self.assertIn(f"({rotulo}) · 03/12", texto)

    def test_espelho_so_admin(self):
        self.assertTrue(US.permitido("admin", "/agy", f"/agy {NUMERO}"))
        for nivel in ("servidor", "diretor", "observador"):
            self.assertFalse(US.permitido(nivel, "/agy", f"/agy {NUMERO}"))
