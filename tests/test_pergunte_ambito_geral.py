import json
import tempfile
import time
import unittest
from contextlib import nullcontext
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import sei_afastamentos
import sei_bot
import sei_unidades as U


PG, US, N = sei_bot.PG, sei_bot.US, sei_bot.N
ABERTO = "26.18.000000001-0"
FECHADO = "26.18.000000002-0"
OUTRA_CAIXA = "26.18.000000003-0"
MAIS_NOVO = "26.18.000000004-0"


class PergunteAmbitoGeral(unittest.TestCase):
    def setUp(self):
        contexto = ExitStack()
        self.addCleanup(contexto.close)
        self.base = Path(contexto.enter_context(tempfile.TemporaryDirectory()))
        self.consulta = self.base / "consulta" / "pergunta-teste"
        self.consulta.mkdir(parents=True)
        self.cadastro = self.base / "usuarios.json"
        self.usuarios = {"123": {"nivel": "gerente", "lotacao": "GERCON", "extras": ["DIRPPO"]},
                         "124": {"nivel": "servidor", "lotacao": "GERAAM"},
                         "125": {"nivel": "servidor", "lotacao": "GEREST"},
                         "126": {"nivel": "diretor", "lotacao": "DIRPPO"},
                         "127": {"nivel": "observador"}}
        self.gravar_usuarios()
        for ajuste in (patch.object(U, "BASE", self.base), patch.object(N, "BASE", self.base),
                       patch.object(sei_afastamentos, "ARQ", self.base / "estado" / "_afastamentos.json"),
                       patch.object(N, "api", side_effect=AssertionError("Telegram em teste")),
                       patch.object(US, "ARQ_USUARIOS", self.cadastro), patch.object(N, "CHAT_ID", 999),
                       patch.dict(vars(N.ATUAL), chat=123)):
            contexto.enter_context(ajuste)

    def gravar_usuarios(self):
        self.cadastro.write_text(json.dumps({"usuarios": self.usuarios}), encoding="utf-8")

    def processo(self, sigla, numero, dia="2026-11-25", restrito=False, em_caixa=True, unidade=None, assunto="Documento"):
        raiz = U.raiz(sigla)
        pasta = raiz / "caixa" / dia / numero.replace(".", "_")
        pasta.mkdir(parents=True)
        dados = {"numero": numero, "acesso_restrito": restrito, "em_caixa": em_caixa,
                 "unidade": unidade or U.perfis()[sigla]["sei"], "andamentos": [],
                 "especificacao": assunto}
        (pasta / "dados.json").write_text(json.dumps(dados), encoding="utf-8")
        (pasta / "para_analise.txt").write_text(assunto, encoding="utf-8")
        (pasta / "documentos").mkdir()
        (pasta / "documentos" / "001_documento.txt").write_text(assunto, encoding="utf-8")
        return pasta

    def comando(self, pergunta="Quais processos tratam do Corredor T-7?"):
        cwd, instrucao, atuais, ocultos = PG._preparar_pergunta(pergunta, self.consulta)
        cmd = PG.comando_leitura(instrucao, cwd, self.consulta, claude="claude", modelo="sonnet")
        self.consulta = cwd
        visiveis = {sigla: {n for n in processos if PG.so_digitos(n) not in ocultos}
                    for sigla, processos in atuais.items()}
        regras = cmd[cmd.index("--disallowedTools") + 1].split(",")
        return cmd, cmd[cmd.index("-p") + 1], regras, visiveis

    def assertBloqueado(self, regras, caminho):
        for ferramenta in ("Read", "Grep", "Glob"):
            self.assertIn(f"{ferramenta}(/{caminho})", regras)
            self.assertIn(f"{ferramenta}(/{caminho}/**)", regras)

    def test_admin_consulta_as_quatro_caixas_em_ordem_sem_perfil_unico(self):
        with patch.dict(vars(N.ATUAL), chat=999), U.usar("GEREST"):
            cmd, prompt, _, visiveis = self.comando()
        self.assertIn("assistente da SEINFRA", prompt)
        self.assertIn("DIRPPO, GEREST, GERCON, GERAAM", prompt)
        self.assertIn("sem presumir uma caixa principal", prompt)
        self.assertNotIn("--append-system-prompt-file", cmd)
        self.assertEqual(list(visiveis), ["DIRPPO", "GEREST", "GERCON", "GERAAM"])

    def test_recorte_real_nega_caixa_alheia_e_artefatos_para_leitura_busca_e_listagem(self):
        permitido = self.processo("GERCON", ABERTO)
        negado = self.processo("GERAAM", OUTRA_CAIXA, assunto="CAIXA-ALHEIA")
        caixa = U.raiz("GERCON") / "caixa"
        (caixa / "2026-11-25" / "planilha_caixa_2026-11-25.xlsx").write_bytes(b"PLANILHA")
        (permitido / "documentos" / "_interno.txt").write_text("INDICE-ANINHADO", encoding="utf-8")
        for sub in ("indice_busca", "novos", "cache_docs", "cache_anexos", "cache_pdf"):
            pasta = U.raiz("GERCON") / sub
            pasta.mkdir()
            (pasta / "artefato.json").write_text(sub, encoding="utf-8")
        (permitido / "documentos" / "002_outro.txt").symlink_to(negado / "para_analise.txt")
        anterior = self.consulta.parent / "pergunta-orfa"
        anterior.mkdir()
        (anterior / "arquivo.txt").write_text("SESSAO-ANTERIOR", encoding="utf-8")
        with U.usar("GERAAM"):
            cmd, prompt, regras, visiveis = self.comando()
        self.assertEqual(list(visiveis), ["DIRPPO", "GERCON"])
        self.assertNotIn("GERAAM:", prompt)
        self.assertEqual(cmd[cmd.index("--add-dir") + 1:cmd.index("--disallowedTools")], [str(self.base / "normas")])
        self.assertTrue((self.consulta / "GERCON" / permitido.relative_to(caixa) / "dados.json").is_file())
        self.assertFalse((self.consulta / "GERCON" / permitido.relative_to(caixa) / "documentos").exists())   # 30/11: texto no processo_completo
        for padrao in ("*.xlsx", "_interno.txt", "002_outro.txt", "artefato.json"):
            self.assertEqual(list(self.consulta.rglob(padrao)), [])
        self.assertFalse((self.consulta / "GERAAM").exists())
        for caminho in (caixa, U.raiz("GERAAM") / "caixa", U.raiz("GERAAM") / "consulta" / "caixa",
                        anterior, *(U.raiz("GERCON") / sub for sub in
                                    ("indice_busca", "novos", "cache_docs", "cache_anexos", "cache_pdf"))):
            self.assertBloqueado(regras, caminho)

    def test_historico_restrito_e_indices_reais_mesmo_com_varredura_parcial(self):
        self.processo("DIRPPO", FECHADO, "2026-11-22", restrito=True, em_caixa=False, assunto="SEGREDO")
        self.processo("DIRPPO", FECHADO, "2026-11-24", em_caixa=False, assunto="COPIA-PUBLICA")
        self.processo("GERCON", FECHADO, "2026-11-24", em_caixa=False, assunto="COPIA-EM-OUTRA-CAIXA")
        self.processo("DIRPPO", ABERTO, "2026-11-24", assunto="VISIVEL")
        self.processo("DIRPPO", MAIS_NOVO, "2026-11-26")
        caixa = U.raiz("DIRPPO") / "caixa"
        nomes = ("_mapa.tsv", "2026-11-24/_indice.tsv", "2026-11-25/_novidades.txt", "2026-11-24/_sem_analise.txt")
        for nome in nomes:
            arquivo = caixa / nome
            arquivo.parent.mkdir(exist_ok=True)
            arquivo.write_text("SEM ANDAMENTO DESDE A ÚLTIMA COLETA: 998 processo(s)\n"
                               f"{ABERTO}\tVISIVEL\n{FECHADO}\tSEGREDO\n{OUTRA_CAIXA}\tNAO-VERIFICADO\n",
                               encoding="utf-8")
        _, _, _, visiveis = self.comando()
        for nome in nomes:
            conteudo = (self.consulta / "DIRPPO" / nome).read_text(encoding="utf-8")
            self.assertIn("VISIVEL", conteudo)
            self.assertNotIn("SEGREDO", conteudo)
            self.assertNotIn("NAO-VERIFICADO", conteudo)
            self.assertNotIn("998 processo(s)", conteudo)
        self.assertFalse(list(self.consulta.rglob(FECHADO.replace(".", "_"))))
        self.assertTrue(list(self.consulta.rglob(MAIS_NOVO.replace(".", "_"))))
        self.assertNotIn("26180000000020", visiveis["GERCON"])

    def test_restrito_na_caixa_autorizada_com_tramitacao_continua_disponivel(self):
        processo = self.processo("DIRPPO", FECHADO, restrito=True, em_caixa=False)
        (processo / "andamentos.txt").write_text("26/11 | SEINFRA/GERCON | servidor | Recebido\n", encoding="utf-8")
        self.comando()
        self.assertTrue((self.consulta / "DIRPPO" / processo.parent.name / processo.name / "dados.json").is_file())

    def test_melhor_coleta_define_o_acesso_ao_restrito_historico_da_mesma_caixa(self):
        casos = (
            (ABERTO, True, False, ("antiga", "recente")),
            (FECHADO, True, False, ("recente", "antiga")),
            (OUTRA_CAIXA, False, False, ("antiga", "recente")),
            (MAIS_NOVO, True, True, ("recente", "antiga")),
        )
        for numero, completa, restrita, ordem in casos:
            with self.subTest(numero=numero, completa=completa, restrita=restrita, ordem=ordem):
                for coleta in ordem:
                    recente = coleta == "recente"
                    pasta = self.processo("GERCON", numero, "2026-11-25" if recente else "2026-11-24",
                                          restrito=restrita if recente else not restrita,
                                          em_caixa=recente)
                    if not completa:
                        arquivo = pasta / "dados.json"
                        reg = json.loads(arquivo.read_text())
                        reg.pop("andamentos")
                        arquivo.write_text(json.dumps(reg))
                    if not recente:
                        (pasta / "andamentos.txt").write_text("24/11 | SEINFRA/GEREST | u | Recebido\n")
                self.processo("GERAAM", numero, em_caixa=False, assunto="Cópia pública sem trâmite na caixa")
                # 30/12/2026 (dono): GERCON tem o processo; GEREST o teve (andamento); GERAAM só leu a cópia.
                for chat, permitido in ((123, True), (125, True), (124, False)):
                    self.assertEqual(US.pode_ver_processo(chat, numero), permitido)
                    self.assertEqual(US.filtro_exportacao(chat)(numero), permitido)

    def test_coleta_publica_fora_da_caixa_autoriza_pelo_tramite_atual(self):
        velha = self.processo("GERCON", FECHADO, "2026-11-24", restrito=True, em_caixa=False)
        atual = self.processo("GERCON", FECHADO, em_caixa=False)
        (velha / "andamentos.txt").write_text("24/11 | SEINFRA/GEREST | u | Recebido\n")
        (atual / "andamentos.txt").write_text("25/11 | SEINFRA/GERAAM | u | Recebido\n")
        self.assertFalse(US.pode_ver_processo(123, FECHADO))
        self.assertTrue(US.pode_ver_processo(124, FECHADO))
        self.assertFalse(US.pode_ver_processo(125, FECHADO))

    def test_caixa_mantem_o_acesso_depois_que_o_processo_sai_e_vira_restrito(self):
        """30/12/2026 (dono): entrou na GERCON, foi para a GEREST e lá ficou restrito. A GERCON continua com acesso."""
        self.processo("GERCON", FECHADO, "2026-11-23")
        saiu = self.processo("GERCON", FECHADO, em_caixa=False)
        self.processo("GEREST", FECHADO, "2026-11-26", restrito=True)
        for andamentos in ("", "24/11 | SEINFRA/GEREST | u | Processo recebido na unidade\n"
                               "23/11 | SEINFRA/GERCON | u | Processo recebido na unidade\n"):
            (saiu / "andamentos.txt").write_text(andamentos, encoding="utf-8")
            with self.subTest(andamentos=bool(andamentos)):
                self.assertEqual([US.pode_ver_processo(c, FECHADO) for c in (123, 125, 124)], [True, True, False])

    def test_analise_da_caixa_que_ja_teve_o_restrito_nao_e_barrada(self):
        """A última coleta restrita não traz a passagem; uma anterior prova. Sem prova, segue barrado."""
        self.processo("GERCON", FECHADO, "2026-11-23")
        self.processo("GERCON", FECHADO, restrito=True, em_caixa=False)
        self.processo("GERCON", OUTRA_CAIXA, restrito=True, em_caixa=False)
        with U.usar("GERCON"), patch.dict(vars(N.ATUAL), chat=999):
            self.assertTrue(sei_bot.AN.acesso_processo_avulso(FECHADO))
            self.assertFalse(sei_bot.AN.acesso_processo_avulso(OUTRA_CAIXA))

    def test_processo_restrito_de_outra_caixa_nega_cartao_e_busca_no_sei(self):
        self.processo("GERAAM", FECHADO, restrito=True, assunto="SEGREDO")
        with U.usar("GERCON"):
            self.assertFalse(US.pode_ver_processo(123, FECHADO))
            self.processo("GERCON", FECHADO, em_caixa=False, assunto="Cópia pública")
            self.assertFalse(US.pode_ver_processo(123, FECHADO))
            with patch.object(N, "enviar") as enviar, patch.object(sei_bot.CM.SC, "procurar_no_sei") as procurar:
                sei_bot.CM.enviar_cartao(FECHADO)
        enviar.assert_called_once_with(US.NEGADO_RESTRITO)
        procurar.assert_not_called()

    def test_inspecao_reutiliza_leituras_e_invalida_coleta_e_estado(self):
        pasta = self.processo("GERCON", FECHADO, em_caixa=False)
        dados = pasta / "dados.json"
        leituras = []
        ler = Path.read_text

        def contar(arq, *args, **kwargs):
            if arq.name == "dados.json" or arq.parent.name == "estado":
                leituras.append(arq)
            return ler(arq, *args, **kwargs)

        with patch.object(Path, "read_text", contar):
            self.assertTrue(US.pode_ver_processo(125, FECHADO))
            self.assertTrue(US.pode_ver_processo(123, FECHADO))
            inicio = time.monotonic()
            for _ in range(100):
                self.assertTrue(US.pode_ver_processo(125, FECHADO))
                self.assertTrue(US.filtro_processos(123)(FECHADO))
            self.assertLess(time.monotonic() - inicio, 2)
            self.assertEqual(leituras, [dados])

            # A sobrescrita no mesmo inode não altera o mtime do diretório.
            mtime = pasta.stat().st_mtime_ns
            dados.write_text(json.dumps({"numero": FECHADO, "acesso_restrito": True, "em_caixa": False}))
            self.assertEqual(pasta.stat().st_mtime_ns, mtime)
            self.assertFalse(US.pode_ver_processo(125, FECHADO))
            andamentos = pasta / "andamentos.txt"
            andamentos.write_text("26/11 | SEINFRA/GERCON | servidor | Recebido\n")
            self.assertTrue(US.pode_ver_processo(123, FECHADO))
            andamentos.write_text("26/11 | SEINFRA/GERAAM | servidor | Recebido\n")
            self.assertFalse(US.pode_ver_processo(123, FECHADO))
            self.assertTrue(US.pode_ver_processo(124, FECHADO))

            # Nova coleta e publicação atômica de prova no estado.
            self.processo("GERCON", ABERTO, dia="2026-11-26")
            estado = U.raiz("GERCON") / "estado" / (ABERTO.replace(".", "_") + ".json")
            self.assertTrue(US.pode_ver_processo(125, ABERTO))
            tmp = estado.with_suffix(".tmp")
            tmp.write_text(json.dumps({"numero": ABERTO, "acesso_coletado": "restrito"}))
            tmp.replace(estado)
            self.assertFalse(US.filtro_processos(125)(ABERTO))
            self.assertIn(estado, leituras)
            self.assertEqual(leituras.count(dados), 2)

    def test_cache_descarta_inspecao_se_coleta_muda_durante_leitura(self):
        pasta = self.processo("GERCON", FECHADO)
        ler = Path.read_text

        def restringir(arq, *args, **kwargs):
            conteudo = ler(arq, *args, **kwargs)
            if arq == pasta / "dados.json":
                reg = json.loads(conteudo)
                reg["acesso_restrito"] = True
                arq.write_text(json.dumps(reg))
            return conteudo

        with patch.object(Path, "read_text", restringir):
            self.assertFalse(US.pode_ver_processo(125, FECHADO))
        self.assertFalse(US.pode_ver_processo(125, FECHADO))
        self.assertTrue(US.pode_ver_processo(123, FECHADO))

    def test_estado_corrompido_recupera_sem_publicar_ate_coleta_completa(self):
        import sei_caixa

        for numero, bruto in ((ABERTO, b"{"), (FECHADO, b"[]"), (OUTRA_CAIXA, b"\xff")):
            with self.subTest(numero=numero), U.usar("GERCON"):
                pasta = self.processo("GERCON", numero)
                dados = pasta / "dados.json"
                reg = json.loads(dados.read_text())
                arq = U.raiz() / "estado" / f"{pasta.name}.json"
                arq.write_bytes(bruto)
                self.assertFalse(US.filtro_exportacao(123)(numero))
                sei_caixa.marcar_estado(numero, em_caixa=False, pasta=str(pasta))
                estado = json.loads(arq.read_text())
                self.assertFalse(estado["em_caixa"])
                self.assertIsNone(estado["acesso_coletado"])
                self.assertFalse(US.filtro_exportacao(123)(numero))
                reg.update(acesso_restrito="", andamentos=[{"unidade": reg["unidade"],
                           "data": "25/11/2026 10:00", "usuario": "teste", "descricao": "Recebido"}])
                sei_caixa.gravar_processo(pasta, reg)
                self.assertEqual(json.loads(arq.read_text())["acesso_coletado"], "publico")
                self.assertTrue(US.filtro_exportacao(123)(numero))

        with U.usar("GERCON"):
            arq.write_bytes(b"{")
            sei_caixa.gravar_processo(pasta, reg)
            self.assertEqual(json.loads(arq.read_text())["acesso_coletado"], "publico")

    def test_recuperacao_de_estado_preserva_restricao_historica(self):
        import sei_caixa

        self.processo("GERCON", FECHADO, restrito=True, dia="2026-11-24")
        pasta = self.processo("GERCON", FECHADO)
        arq = U.raiz("GERCON") / "estado" / f"{pasta.name}.json"
        arq.write_text("{", encoding="utf-8")
        reg = json.loads((pasta / "dados.json").read_text())
        reg.update(acesso_restrito="", andamentos=[{"data": "25/11/2026 10:00", "unidade": reg["unidade"],
                                                   "usuario": "teste", "descricao": "Recebido"}])
        with U.usar("GERCON"):
            sei_caixa.marcar_estado(FECHADO, pasta=str(pasta))
            sei_caixa.gravar_processo(pasta, reg)
        self.assertIsNone(json.loads(arq.read_text())["acesso_coletado"])
        self.assertFalse(US.filtro_exportacao(125)(FECHADO))

    def test_planilha_preserva_observacoes_e_omite_atribuicao_para_nao_admin(self):
        import openpyxl
        import sei_planilha

        for numero, coluna in ((ABERTO, "Gerados"), (OUTRA_CAIXA, "Recebidos")):
            pasta = self.processo("GERCON", numero)
            dados = pasta / "dados.json"
            reg = json.loads(dados.read_text())
            reg.update(coluna=coluna, atribuido_a="Alice Reservada (M12345)",
                       observacao="Observação da coleta.", obs_datas="Data estimada.",
                       andamentos=[{"unidade": reg["unidade"]}])
            dados.write_text(json.dumps(reg))
        (pasta.parent / "_indice.tsv").touch()

        with U.usar("GERCON"):
            for filtro in (US.filtro_exportacao(123), None):
                with tempfile.TemporaryDirectory() as destino:
                    destino = Path(destino)
                    self.assertEqual(sei_planilha.main(pode_ver=filtro, diretorio=destino, argv=[]), 0)
                    wb = openpyxl.load_workbook(next(destino.glob("*.xlsx")))
                    try:
                        cabecalho, *linhas = wb["Caixa"].values
                        observacoes = {l[cabecalho.index("Processo")]: l[cabecalho.index("Observações")] for l in linhas}
                        self.assertEqual(set(observacoes), {ABERTO, OUTRA_CAIXA})
                        self.assertTrue(observacoes[ABERTO].startswith("Gerado na unidade."))
                        for obs in observacoes.values():
                            self.assertEqual("M12345" in obs, filtro is None)
                            for texto in ("Observação da coleta.", "Data estimada.", "sem análise"):
                                self.assertIn(texto, obs)
                        painel = str(list(wb.worksheets[0].values))
                        self.assertIn("Ainda sem análise", painel)
                        self.assertEqual("Alice Reservada" in str(linhas), filtro is None)
                    finally:
                        wb.close()

    def test_planilha_ocupada_so_revela_tarefa_ao_admin(self):
        for chat in (123, 999):
            with (self.subTest(chat=chat), patch.dict(vars(N.ATUAL)), U.usar("GERCON"),
                  patch.object(N.tarefa, "_nome", f"[GEREST] análise de {FECHADO}"),
                  patch.object(sei_bot.RT, "avisar_rotina_em_curso"),
                  patch.object(N, "enviar") as enviar,
                  patch.object(sei_bot.CM, "gerar_e_enviar_planilha") as gerar):
                sei_bot.RO.tratar({"chat": {"id": chat}, "text": "/planilha_ja"})
                gerar.assert_called_once()
                aviso = enviar.call_args.args[0]
                self.assertIn("pode sair incompleta", aviso)
                self.assertEqual(FECHADO in aviso, chat == 999)
                self.assertEqual("GEREST" in aviso, chat == 999)

    def test_exportacao_repete_inspecao_e_planilha_recusa_se_revalidacao_falha(self):
        import sei_visibilidade as V

        self.processo("GERCON", ABERTO).parent.joinpath("_indice.tsv").touch()
        assinar = V._assinatura_coletas
        chamadas = 0

        def falhar_uma_vez(raizes):
            nonlocal chamadas
            chamadas += 1
            if chamadas == 1:
                raise OSError("mudança concorrente")
            return assinar(raizes)

        with patch.object(V, "_assinatura_coletas", side_effect=falhar_uma_vez):
            filtro = US.filtro_exportacao(123)
        self.assertTrue(filtro(ABERTO))
        self.assertGreater(chamadas, 1)

        exportar = US.filtro_exportacao

        def falhar_na_revalidacao(chat):
            if buscar.call_count == 1:
                return exportar(chat)
            with patch.object(V, "_assinatura_coletas", side_effect=OSError("mudança concorrente")) as falha:
                try:
                    return exportar(chat)
                finally:
                    self.assertEqual(falha.call_count, 2)

        with (U.usar("GERCON"), patch.object(US, "filtro_exportacao", side_effect=falhar_na_revalidacao) as buscar,
              patch.object(N, "enviar") as enviar, patch.object(N, "enviar_arquivo") as arquivo):
            sei_bot.CM.gerar_e_enviar_planilha()
        self.assertEqual(buscar.call_count, 2)
        arquivo.assert_not_called()
        self.assertIn("Tente de novo em instantes", enviar.call_args.args[0])

    def test_planilha_avisa_se_o_acesso_muda_durante_a_geracao(self):
        import sei_planilha

        self.processo("GERCON", ABERTO).parent.joinpath("_indice.tsv").touch()
        self.processo("GERCON", FECHADO, em_caixa=False)
        gerar = sei_planilha.main
        for mudanca in ("visibilidade", "lotacao"):
            with self.subTest(mudanca=mudanca):
                def gerar_e_mudar_acesso(**kwargs):
                    resultado = gerar(**kwargs)
                    self.assertEqual(resultado, 0)
                    self.assertEqual(len(list(kwargs["diretorio"].glob("Caixa *.xlsx"))), 1)
                    if mudanca == "visibilidade":
                        self.processo("GERAAM", FECHADO, restrito=True)
                    else:
                        self.usuarios["123"].update(lotacao="GEREST", extras=[])
                        self.gravar_usuarios()
                    return resultado

                with (U.usar("GERCON"), patch.object(sei_planilha, "main", side_effect=gerar_e_mudar_acesso),
                      patch.object(N, "enviar") as enviar, patch.object(N, "enviar_arquivo") as arquivo):
                    sei_bot.CM.gerar_e_enviar_planilha()
                arquivo.assert_not_called()
                enviar.assert_called_once()
                self.assertIn("mudou durante a geração", enviar.call_args.args[0])

    def test_paineis_gerenciais_omitem_nomes_e_botoes_nominais(self):
        from datetime import datetime, timedelta
        from sei_texto import so_digitos

        pasta = self.processo("GERCON", ABERTO)
        agora = datetime.now()
        desde = (agora - timedelta(days=20)).isoformat()
        with U.usar("GERCON"):
            estado = U.raiz() / "estado"
            (estado / f"{pasta.name}.json").write_text(json.dumps({"pasta": str(pasta), "em_caixa": True}))
            (estado / "_prazos.json").write_text(json.dumps({
                so_digitos(ABERTO): {"data": agora.date().isoformat(), "motivo": "Revisão urgente"}}))
            (estado / "_gestao.json").write_text(json.dumps({so_digitos(ABERTO): {
                "etapa": "chefia", "etapa_desde": desde, "responsavel": "Alice Reservada",
                "historico": [{"em": agora.isoformat(), "de": "triagem", "para": "chefia",
                               "por": "Bruno Reservado", "obs": "Mudança registrada"}]}}))
            for chat in (123, 999):
                with (self.subTest(chat=chat), patch.dict(vars(N.ATUAL), chat=chat),
                      patch.object(N, "enviar") as enviar):
                    sei_bot.GS.cmd_gargalos()
                    gargalos = str(enviar.call_args_list)
                    enviar.reset_mock()
                    sei_bot.GS.cmd_reuniao()
                    reuniao = str(enviar.call_args_list)
                    enviar.reset_mock()
                    sei_bot.RO.tratar({"chat": {"id": chat}, "text": "/pendencias"})
                    pendencias = str(enviar.call_args_list)
                self.assertIn("Estoque por etapa", gargalos)
                self.assertIn("Mudança registrada", reuniao)
                self.assertEqual("Alice Reservada" in gargalos, chat == 999)
                self.assertEqual("Alice Rese (" in gargalos, chat == 999)
                self.assertEqual("Alice Reservada" in reuniao, chat == 999)
                self.assertEqual("Bruno Reservado" in reuniao, chat == 999)
                self.assertIn("Revisão urgente", pendencias)
                self.assertEqual("Alice Reservada" in pendencias, chat == 999)

    def test_gravacoes_de_profundas_publicam_com_temporarios_distintos(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        rotinas = sei_bot.RT
        destino = self.base / "_profundas.json"
        anterior = {"anterior": {"ids": ["0"]}}
        versoes = [{"um": {"ids": ["1"]}}, {"dois": {"ids": ["2"]}}]
        destino.write_text(json.dumps(anterior))
        barreira = Barrier(2, timeout=5)
        substituir = N.os.replace

        def publicar(tmp, alvo):
            barreira.wait()
            self.assertEqual(tmp.parent, destino.parent)
            self.assertIn(json.loads(tmp.read_text()), versoes)
            self.assertEqual(json.loads(destino.read_text()), anterior)
            barreira.wait()
            return substituir(tmp, alvo)

        with patch.object(rotinas, "arq_profundas", return_value=destino):
            with patch.object(N.os, "replace", publicar), ThreadPoolExecutor(max_workers=2) as executor:
                trabalhos = [executor.submit(rotinas._gravar_profundas, versao) for versao in versoes]
                for trabalho in trabalhos:
                    trabalho.result()
            self.assertIn(json.loads(destino.read_text()), versoes)
            with patch.object(N.os, "replace", side_effect=OSError("falha na publicação")):
                antes = destino.read_bytes()
                with self.assertRaises(OSError):
                    rotinas._gravar_profundas(anterior)
                self.assertEqual(destino.read_bytes(), antes)
        self.assertFalse(list(self.base.glob("*.tmp")))

    def test_sem_caixa_autorizada_nao_abre_a_caixa_selecionada(self):
        with patch.dict(vars(N.ATUAL), chat=127), U.usar("GEREST"):
            _, prompt, regras, visiveis = self.comando()
        self.assertIn("Nenhuma caixa autorizada.", prompt)
        self.assertFalse(visiveis)
        self.assertBloqueado(regras, self.base / "caixa")
        self.assertBloqueado(regras, self.base / "consulta" / "caixa")

    def test_enriquecimento_busca_apenas_caixas_e_processos_do_recorte(self):
        for sigla, numero, assunto in (("GERCON", ABERTO, "Assunto permitido"),
                                       ("GERAAM", OUTRA_CAIXA, "Assunto alheio")):
            pasta = self.processo(sigla, numero, assunto=assunto)
            (U.raiz(sigla) / "estado" / f"{pasta.name}.json").write_text(
                json.dumps({"pasta": str(pasta)}), encoding="utf-8")
        with U.usar("GERAAM"):
            _, _, _, visiveis = self.comando()
            resposta = " ".join(PG.formatar_resposta(f"{ABERTO} e {OUTRA_CAIXA}", caixas=visiveis))
        self.assertIn("Assunto permitido", resposta)
        self.assertNotIn("Assunto alheio", resposta)

    def test_desempenho_so_no_admin_e_teclado_sem_buraco(self):
        with U.usar("GERCON"):
            for callback in US.BOTOES_DESEMPENHO:
                self.assertFalse(US.permitido("gerente", botao=callback))
                self.assertTrue(US.permitido("admin", botao=callback))
            self.assertFalse(US.permitido("gerente", "/desempenho"))
            self.assertTrue(US.permitido("gerente", botao="pg:meu"))
            teclado = sei_bot.MN.teclado_fixo(123)["keyboard"]
        self.assertTrue(teclado and all(len(linha) == 3 for linha in teclado[:-1]))
        self.assertNotIn("Desempenho", str(teclado))
        self.assertIn("📊 Estatísticas", str(teclado))      # 30/11: as próprias e as da caixa, sem comparar pessoas
        self.assertIn("aj:desempenho", str(sei_bot.MN.MENUS["admin"][1]))
        self.assertNotIn("desempenho", str(sei_bot.MN.MENUS["comandos"]).lower())
        with (U.usar("GERCON"), patch.object(N, "api"), patch.object(N, "enviar"),
              patch.object(sei_bot.MN, "garantir_teclado"), patch.object(N, "registrar"),
              patch.object(sei_bot.CM, "cmd_desempenho") as equipe,
              patch.object(sei_bot.CM, "cmd_meu_desempenho") as proprio,
              patch.object(N, "em_thread") as iniciar):
            msg = {"chat": {"id": 123}, "text": "/desempenho"}
            sei_bot.RO.tratar(msg)
            for dado in ("ds:30", "dp:30:m123", "dr:2026-11:m123", "dq:2026-11:m123"):
                sei_bot.RO.tratar_botao({"id": "1", "data": dado, "message": {"chat": {"id": 123}}})
            equipe.assert_not_called()
            proprio.assert_not_called()
            iniciar.assert_not_called()
            sei_bot.RO.tratar_botao({"id": "1", "data": "md:30", "message": {"chat": {"id": 123}}})
            proprio.assert_called_once()                    # 30/11: as próprias estatísticas são de todos com caixa


    def test_fila_revalida_suspensao_e_caixa_e_prossegue_se_o_aviso_falhar(self):
        atendidos = []

        def responder(pergunta):
            atendidos.append((N.chat_atual(), U.ativa(), pergunta))
            if pergunta == "primeira":
                raise ValueError("falha de resposta")

        def enviar(texto, **_):
            if texto.startswith("⚠️"):
                raise OSError("falha de envio")

        fila = sei_bot.FP
        with (patch.object(N, "tarefa", N.Tarefa()), patch.dict(N.KILL, ativo=False),
              patch.object(sei_bot.RT, "_memoria_livre_mb", return_value=0),
              patch.object(PG, "_pergunta_bloqueada", return_value=False),
              patch.object(PG.AN, "achar_claude", return_value="claude"),
              patch.object(PG, "_responder_ja_sei", side_effect=responder),
              patch.object(N, "enviar", side_effect=enviar), patch.object(N, "api"), patch.object(N, "evento")):
            N.tarefa.ocupar("rotina")
            for chat, sigla, texto in ((123, "DIRPPO", "primeira"), (124, "GERAAM", "suspensa"),
                                       (125, "GEREST", "mudou"), (126, "DIRPPO", "última")):
                with patch.dict(vars(N.ATUAL), chat=chat), U.usar(sigla):
                    PG.responder_ja_sei(texto)
            self.usuarios["124"]["suspenso"] = True
            self.usuarios["125"]["lotacao"] = "GERAAM"
            self.gravar_usuarios()
            worker = fila.worker
            N.tarefa.liberar()
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())
        self.assertEqual(atendidos, [(123, "DIRPPO", "primeira"), (126, "DIRPPO", "última")])
        self.assertEqual(N.chat_atual(), 123)

    def test_espera_de_acao_revogada_nao_abre_a_caixa_antiga(self):
        espera = {"acao": "prazo", "extra": ABERTO, "ate": time.time() + 60, "unidade": "GERAAM"}
        with (patch.dict(N.ESPERAS, {123: espera}), patch.object(N, "enviar"),
              patch.object(sei_bot.MN.GS, "gravar_prazo") as gravar):
            self.assertTrue(sei_bot.MN.responder_pergunta("30"))
            self.assertNotIn(123, N.ESPERAS)
        gravar.assert_not_called()

    def test_relatorios_de_outra_caixa_nao_enviam_a_gestor_sem_chefia_nela(self):
        relatorios = sei_bot.R
        gerente = {"nivel": "gerente", "lotacao": "GEREST", "relatorio": True, "relatorio_diario": True}
        self.usuarios["128"] = gerente
        self.gravar_usuarios()
        with U.usar("GEREST"):
            self.assertIn(128, relatorios.destinatarios_relatorio())
        # Conceder leitura da caixa por extra não transforma a pessoa em gestora dela.
        gerente["extras"] = ["GERCON"]
        self.gravar_usuarios()
        with U.usar("GERCON"):
            self.assertNotIn(128, relatorios.destinatarios_relatorio())
            self.assertNotIn(128, relatorios.destinatarios_relatorio_diario())
            self.assertNotIn(128, relatorios.destinatarios_relatorio_periodo("anual"))

    def test_restrito_gercon_ausente_para_gerest_e_disponivel_para_gercon(self):
        protegido = self.processo("GERCON", FECHADO, restrito=True, assunto="RELATO-GERCON")
        publico = self.processo("GEREST", ABERTO)
        (publico / "documentos" / "002_relacao.txt").write_text(f"Parte pública\n\nOutro assunto: SEI/{FECHADO}/2026 RELATO-GERCON", encoding="utf-8")
        (publico / "processo_completo.txt").write_text(   # o coletor junta o texto dos documentos aqui
            f"##### DOCUMENTO 002\nParte pública\n\nOutro assunto: SEI/{FECHADO}/2026 RELATO-GERCON", encoding="utf-8")
        indice = publico.parent / "_indice.tsv"
        indice.write_text(f"{ABERTO}\tVisível 12.345.678/0001-99 12345678000199\n{FECHADO}\tRELATO-GERCON\n", encoding="utf-8")
        with patch.dict(vars(N.ATUAL), chat=125), U.usar("GEREST"):
            _, prompt, _, visiveis = self.comando("O que foi tratado na estação?")
            self.assertFalse(US.pode_ver_processo(125, FECHADO))
        self.assertEqual(list(visiveis), ["GEREST"])
        self.assertNotIn(FECHADO, prompt)
        textos = "".join(p.read_text() for p in self.consulta.rglob("*.txt"))
        self.assertNotIn("RELATO-GERCON", textos)
        self.assertIn("Parte pública", textos)
        indice_filtrado = self.consulta / "GEREST" / publico.parent.name / "_indice.tsv"
        self.assertIn("12.345.678/0001-99 12345678000199", indice_filtrado.read_text(encoding="utf-8"))
        self.assertNotIn(FECHADO, indice_filtrado.read_text(encoding="utf-8"))
        self.consulta = self.consulta.with_name("pergunta-gercon")
        self.consulta.mkdir()
        with U.usar("GERCON"):
            self.comando("O que foi tratado na estação?")
            self.assertTrue(US.pode_ver_processo(123, FECHADO))
        self.assertEqual((self.consulta / "GERCON" / protegido.parent.name / protegido.name / "para_analise.txt")
                         .read_text(encoding="utf-8"), "RELATO-GERCON")

    def test_historico_parcial_protege_e_recupera_coleta_completa(self):
        velha = self.processo("DIRPPO", FECHADO, "2026-11-21", restrito=True, em_caixa=False,
                              assunto="INTEIRO")
        (velha / "andamentos.txt").write_text("25/11 | SEINFRA/GERCON | u | Recebido\n", encoding="utf-8")
        parcial = self.processo("DIRPPO", FECHADO, "2026-11-26")
        (parcial / "dados.json").write_text(json.dumps({"numero": FECHADO, "nao_visualizado": True}), encoding="utf-8")
        quebrada = self.processo("DIRPPO", FECHADO, "2026-11-20")
        (quebrada / "dados.json").write_text("{", encoding="utf-8")
        self.assertFalse(US.pode_ver_processo(125, FECHADO))
        self.assertTrue(US.pode_ver_processo(123, FECHADO))
        self.comando()
        self.assertEqual((self.consulta / "DIRPPO" / velha.parent.name / velha.name / "para_analise.txt")
                         .read_text(encoding="utf-8"), "INTEIRO")
        self.consulta = self.consulta.with_name("pergunta-admin")
        self.consulta.mkdir()
        with patch.dict(vars(N.ATUAL), chat=999):
            self.comando()
        self.assertTrue((self.consulta / "DIRPPO" / velha.parent.name / velha.name / "dados.json").is_file())

    def test_espera_doc_revalida_revogacao_e_guarda_historica(self):
        digitos = FECHADO.replace(".", "").replace("-", "")
        with U.usar("GERCON"), patch.dict(N.ESPERAS, {}, clear=True), patch.object(N, "enviar") as enviar:
            sei_bot.MN.perguntar("doc", digitos)
            self.assertEqual(N.ESPERAS[123]["unidade"], "GERCON")
            self.usuarios["123"]["lotacao"] = "GEREST"
            self.gravar_usuarios()
            with patch.object(sei_bot.DC, "sei_docs") as consulta:
                self.assertTrue(sei_bot.MN.responder_pergunta("despacho"))
                consulta.assert_not_called()
            self.assertIn("acesso à caixa", enviar.call_args.args[0])
            self.processo("GERCON", FECHADO, restrito=True)
            N.ESPERAS[123] = {"acao": "doc", "extra": digitos, "ate": time.time() + 60}
            with patch.object(sei_bot.DC, "sei_docs") as consulta:
                self.assertTrue(sei_bot.MN.responder_pergunta("despacho"))
                sei_bot.DC.cmd_doc(f"/doc {FECHADO} despacho")
                consulta.assert_not_called()
            self.assertEqual(enviar.call_args.args[0], US.NEGADO_RESTRITO)

    def test_espera_minuta_e_assinatura_revalidam_o_processo(self):
        digitos = FECHADO.replace(".", "").replace("-", "")
        with U.usar("GERCON"), patch.dict(N.ESPERAS, {}, clear=True), patch.object(N, "enviar") as enviar:
            minuta = sei_bot.RD.nova_minuta(digitos, "Despacho", "redigir")
            sei_bot.RD.pedir_orientacao(minuta)
            self.assertEqual(N.ESPERAS[123]["unidade"], "GERCON")
            self.processo("GERAAM", FECHADO, restrito=True)
            with patch.object(sei_bot.RD, "iniciar_redacao") as redigir, patch.object(sei_bot.DC, "sei_docs") as docs:
                self.assertTrue(sei_bot.MN.responder_pergunta("Não divulgar"))
                sei_bot.RD.assinar(digitos, 1, "senha-teste")
                redigir.assert_not_called()
                docs.assert_not_called()
            self.assertEqual(enviar.call_args.args[0], US.NEGADO_RESTRITO)
            arquivo = sei_bot.RD.caminho_minuta(minuta["id"])
            self.assertEqual(json.loads(arquivo.read_text(encoding="utf-8"))["pedido_usuario"], "")

    def test_gerente_recebe_relatorio_da_gercon_e_extra_nao_recebe_da_gerest(self):
        self.usuarios["123"].update(extras=["GEREST"], relatorio=True, relatorio_diario=True)
        self.gravar_usuarios()
        R = sei_bot.R
        with U.usar("GERCON"):
            self.assertIn(123, R.destinatarios_relatorio())
            self.assertIn(123, R.destinatarios_relatorio_periodo("mensal"))
            self.assertTrue(R.pode_entregar_relatorio(123, "GERCON"))
        with U.usar("GEREST"):
            self.assertNotIn(123, R.destinatarios_relatorio())
            self.assertNotIn(123, R.destinatarios_relatorio_diario())
            self.assertFalse(R.pode_entregar_relatorio(123, "GEREST"))
        self.processo("GERCON", FECHADO, restrito=True, em_caixa=False)
        self.assertTrue(R.pode_entregar_relatorio(123, "GERCON"))
        self.assertFalse(US.filtro_exportacao(123)(FECHADO))

    def test_caixa_novidades_e_planilha_nao_expoem_restrito_historico(self):
        caixa = self.processo("GEREST", FECHADO, "2026-11-26", em_caixa=False, assunto="SIGILO-FORA-DA-CAIXA").parent
        self.processo("GERCON", FECHADO, "2026-11-22", restrito=True)
        aberto = self.processo("GEREST", ABERTO, "2026-11-26", assunto="PUBLICO")
        (caixa / "_indice.tsv").touch()
        (caixa / "_novidades.json").write_text(json.dumps({
            "dia": caixa.name, "comparado_com": "2026-11-25", "na_caixa": 2,
            "novos": [{"numero": FECHADO}, {"numero": ABERTO, "especificacao": "PUBLICO"}]}), encoding="utf-8")
        for pasta in (aberto, caixa / FECHADO.replace(".", "_")):
            (self.base / "estado").mkdir(exist_ok=True)
            (self.base / "estado" / f"{pasta.name}.json").write_text(
                json.dumps({"pasta": str(pasta), "em_caixa": True}), encoding="utf-8")
        with patch.dict(vars(N.ATUAL), chat=125), U.usar("GEREST"):
            resumo = N.modulo_resumo()
            filtro = US.filtro_processos(125)
            textos = resumo.caixa_pagina(pode_ver=filtro)["texto"] + " ".join(resumo.novidades_mensagens(pode_ver=filtro))
            self.assertIn(ABERTO, textos)
            self.assertNotIn(FECHADO, textos)
            self.assertNotIn("SIGILO-FORA-DA-CAIXA", textos)
            import openpyxl
            def verificar(arquivo, _):
                wb = openpyxl.load_workbook(arquivo)
                try:
                    texto = str([list(aba.values) for aba in wb])
                    self.assertIn(ABERTO, texto)
                    self.assertNotIn(FECHADO, texto)
                    self.assertNotIn("SIGILO-FORA-DA-CAIXA", texto)
                finally:
                    wb.close()

            with patch.object(N, "enviar_arquivo", side_effect=verificar) as enviar:
                sei_bot.CM.gerar_e_enviar_planilha()
            enviar.assert_called_once()
            self.assertFalse(list(caixa.glob("planilha_caixa_*.xlsx")) + list(caixa.glob("Caixa *.xlsx")))


    def test_cartao_publico_omite_numero_e_motivo_de_relacionado_restrito(self):
        pub = self.processo("GEREST", ABERTO)
        self.processo("GERCON", FECHADO, restrito=True)
        (pub / "analise.json").write_text(json.dumps({
            "profundidade": "minuciosa", "relacionados": [{"processo": FECHADO, "motivo": "MOTIVO-RESTRITO"}],
        }), encoding="utf-8")
        with patch.dict(vars(N.ATUAL), chat=125), U.usar("GEREST"), patch.object(N, "enviar") as enviar:
            sei_bot.CM.enviar_cartao(ABERTO, buscar_no_sei=False)
        texto = enviar.call_args.args[0]
        self.assertIn(ABERTO, texto)
        self.assertNotIn(FECHADO, texto)
        self.assertNotIn("MOTIVO-RESTRITO", texto)

    def test_resposta_do_subprocesso_nao_cita_restrito_da_gercon_para_gerest(self):
        self.processo("GERCON", FECHADO, restrito=True, assunto="TEXTO-PROTEGIDO")
        executavel = self.base / "claude-sintetico"
        evento = json.dumps({"type": "result", "result": f"Existe SEI/{FECHADO}/2026 com TEXTO-PROTEGIDO."})
        executavel.write_text(f"#!/bin/sh\ncat <<'EVENTO'\n{evento}\nEVENTO\n", encoding="utf-8")
        executavel.chmod(0o700)
        oferta = {"ok": True, "conta": "conta1", "fabricante": "claude", "id_cli": "sonnet", "_simulada": True}
        with (patch.dict(vars(N.ATUAL), chat=125), U.usar("GEREST"),
              patch.object(PG.AN, "achar_claude", return_value=str(executavel)),
              patch.object(PG.AN, "pasta_consulta", return_value=self.consulta.parent),
              patch.object(PG.AN, "proteger_claude"), patch.object(PG.AN, "ambiente_claude", return_value=None),
              patch.object(PG.piloto, "chamada", return_value=nullcontext(oferta)),
              patch.object(PG.piloto, "validar_claude", return_value=""), patch.object(PG.Q, "registrar_uso_claude"),
              patch.object(N, "registrar"), patch.object(N, "evento"), patch.object(N, "enviar", return_value=1) as enviar,
              patch.object(N, "editar") as editar, patch.object(PG, "_suporta_parciais", return_value=False)):
            PG._responder_ja_sei(f"O que há sobre {FECHADO}?")
        mensagens = str(enviar.call_args_list + editar.call_args_list)
        self.assertNotIn(FECHADO, mensagens)
        self.assertNotIn("TEXTO-PROTEGIDO", mensagens)
        self.assertIn("não são suficientes", mensagens)

    def test_aprendizados_e_aliases_bloqueados_para_as_tres_ferramentas(self):
        original = self.base / "aprendizados.md"
        original.write_text("AJUSTE-PROTEGIDO", encoding="utf-8")
        apelidos = [U.raiz(s) / original.name for s in ("DIRPPO", "GERCON", "GERAAM")]
        for caminho in apelidos:
            caminho.symlink_to(original)
        _, _, regras, _ = self.comando()
        for caminho in [original, *apelidos]:
            self.assertBloqueado(regras, caminho)
        self.assertFalse(list(self.consulta.rglob(original.name)))

    def test_perfis_claude_e_destinos_bloqueados_para_as_tres_ferramentas(self):
        perfil = self.base / "perfil-externo"
        alias = self.base / "conta-configurada"
        perfil.mkdir()
        alias.symlink_to(perfil, target_is_directory=True)
        with patch.object(PG.CC, "ler", return_value={"perfis": [{"dir": str(alias)}]}):
            _, _, regras, _ = self.comando()
        for caminho in (perfil, alias, *(Path.home() / nome for nome in
                                        (".claude", ".claude-conta2", ".claude-conta3", ".claude.json"))):
            self.assertBloqueado(regras, caminho)

    def test_teclado_por_nivel_e_texto_legado_pelo_roteador(self):
        self.usuarios.update({
            "131": {"nivel": "servidor", "lotacao": "GERCON"},
            "132": {"nivel": "observador", "lotacao": "GERCON"},
            "133": {"nivel": "observador"},
        })
        self.gravar_usuarios()
        for chat in (999, 123, 131, 132, 133):
            with self.subTest(chat=chat), patch.dict(vars(N.ATUAL), chat=chat):
                teclado = sei_bot.MN.teclado_fixo(chat)["keyboard"]
                if chat == 999:
                    self.assertEqual([len(linha) for linha in teclado], [3, 3, 3, 1])
                    self.assertEqual(teclado[-1], [{"text": "▶️ Minha fila"}])
                elif chat != 133:
                    self.assertTrue(teclado and all(len(linha) == 3 for linha in teclado[:-1]))
                    self.assertIn("Estatísticas", str(teclado))
                else:
                    self.assertTrue(all(len(linha) <= 3 for linha in teclado))
                    self.assertNotIn("Pendências", str(teclado))
                self.assertNotIn("Desempenho", str(teclado))
        with (patch.dict(vars(N.ATUAL), chat=131), patch.object(N, "api"), patch.object(N, "enviar") as enviar,
              patch.object(sei_bot.MN, "garantir_teclado"), patch.object(N, "registrar"),
              patch.object(sei_bot.MN, "mostrar_menu") as menu):
            sei_bot.RO.tratar({"chat": {"id": 131}, "text": "📊 desempenho"})
        menu.assert_called_once_with("estatisticas", None)   # rótulo antigo leva às estatísticas dele

    def test_entrega_relatorios_filtrados_com_pdf_real(self):
        import shutil
        import subprocess
        from datetime import date
        import sei_relatorio as semanal
        import sei_relatorio_diario as diario

        if not all(shutil.which(p) for p in ("pdflatex", "pdftotext")):
            self.skipTest("requer LaTeX e pdftotext")
        for numero, assunto in ((ABERTO, "OBRAVISIVEL"), (FECHADO, "OBRAOCULTA")):
            pasta = self.processo("GERCON", numero, "2026-11-26", em_caixa=numero == ABERTO, assunto=assunto)
            registro = pasta / "dados.json"
            dados = json.loads(registro.read_text())
            dados["data_chegada"] = "25/11/2026"
            dados["andamentos"] = [{"data": "25/11/2026 12:00", "unidade": "SEINFRA/GERCON",
                                    "descricao": "Processo público gerado", "usuario": "m1",
                                    "usuario_nome": "Agente Reservado"},
                                   {"data": "25/11/2026 15:00", "unidade": "SEINFRA/GERCON",
                                    "descricao": "Conclusão do processo na unidade", "usuario": "m1",
                                    "usuario_nome": "Agente Reservado"}]
            (pasta / "revisao.json").write_text(json.dumps({"revisado_em": "2026-11-26", "itens": [
                {"eixo": semanal.EIXO_RESPOSTA, "item": "Responde ao pedido", "status": "nao_conforme", "comentario": assunto}
            ]}), encoding="utf-8")
            registro.write_text(json.dumps(dados), encoding="utf-8")
        self.processo("GEREST", FECHADO, restrito=True)
        caixa = U.raiz("GERCON") / "caixa" / "2026-11-26"
        (caixa / "_indice.tsv").write_text(f"Processo\n{ABERTO}\n{FECHADO}\n", encoding="utf-8")
        (caixa / "_novidades.json").write_text('{"na_caixa": 2}', encoding="utf-8")
        logs = self.base / "logs"
        logs.mkdir()
        registros = []
        fins = []
        for data_log, numeros in (("2026-11-25", [FECHADO]), ("2026-11-26", [ABERTO, FECHADO])):
            registros.extend({"unidade": "GERCON", "varredura": data_log + "T08:00:00", "de": len(numeros),
                               "processo": n} for n in numeros)
            fins.append({"unidade": "GERCON", "fim": data_log + "T08:05:00", "total_min": 5, "completa": True})
        for nome, itens in (("processos", registros), ("varreduras", fins)):
            (logs / f"{nome}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in itens), encoding="utf-8")
        enviados = []

        def capturar(chat, arquivo, legenda):
            self.assertEqual(chat, 123)
            self.assertNotIn(str(U.raiz("GERCON") / "relatorios"), str(arquivo))
            conteudo = subprocess.run(["pdftotext", str(arquivo), "-"], check=True, capture_output=True, text=True).stdout
            self.assertIn(ABERTO, conteudo)
            self.assertNotIn(FECHADO, conteudo)
            self.assertNotIn("OBRAOCULTA", conteudo)
            self.assertNotIn("Agente Reservado", conteudo)
            self.assertNotIn("Saídas por servidor", conteudo)
            enviados.append(arquivo.name)
            return True

        rel = sei_bot.R
        with (U.usar("GERCON"), patch.object(semanal, "BASE", self.base),
              patch.object(diario, "BASE", self.base), patch.object(diario, "VARREDURA_MIN", 1),
              patch.object(rel, "modulo_relatorio", return_value=semanal),
              patch.object(rel, "modulo_relatorio_diario", return_value=diario),
              patch.object(rel, "enviar_pdf", side_effect=capturar), patch.object(N, "evento") as evento,
              patch.object(N, "enviar", return_value=1) as enviar):
            for entregar, args in (
                (rel.gerar_e_enviar_relatorio, (date(2026, 11, 23), [123])),
                (rel.gerar_e_enviar_relatorio_diario, ([123],)),
                (rel.gerar_e_enviar_relatorio_periodo, ("mensal", date(2026, 11, 1), [123])),
                (rel.gerar_e_enviar_relatorio_periodo, ("anual", date(2026, 1, 1), [123])),
            ):
                self.assertTrue(entregar(*args), evento.call_args_list[-3:])
        self.assertEqual(len(enviados), 4)
        self.assertNotIn(FECHADO, str(enviar.call_args_list))
        self.assertNotIn("Agente Reservado", str(enviar.call_args_list))
        with (U.usar("GERCON"), patch.dict(vars(N.ATUAL), chat=999), patch.object(N, "enviar") as admin):
            sei_bot.CM.cmd_desempenho_mes("m1", "2026-11")
        self.assertIn("Agente Reservado", str(admin.call_args_list))

    def test_acervo_preserva_saida_publica_provada_apos_expurgo(self):
        import shutil
        import sei_caixa
        import sei_planilha
        import sei_relatorio

        with U.usar("GERCON"):
            for numero, acesso in ((ABERTO, ""), (FECHADO, "restrito"), (OUTRA_CAIXA, None)):
                pasta = self.processo("GERCON", numero)
                reg = json.loads((pasta / "dados.json").read_text())
                reg.update(acesso_restrito=acesso, andamentos=[{"unidade": "SEINFRA/GERCON"}])
                sei_caixa.registrar_visibilidade_coletada(reg)
                sei_caixa.marcar_estado(numero, em_caixa=False, saida={
                    "data": "26/11/2026 12:00", "usuario": "m1", "como": "Enviado", "especificacao": numero})
                shutil.rmtree(pasta)
            filtro = US.filtro_exportacao(123)
            self.assertEqual([reg["numero"] for _, reg, *_ in sei_relatorio.processos(pode_ver=filtro)], [ABERTO])
            self.assertEqual([r["numero"] for r in sei_planilha.historico_de_saidas() if filtro(r["numero"])], [ABERTO])
            self.assertFalse(US.pode_ver_processo(125, FECHADO))

    def test_semanal_conta_agregados_da_caixa_e_filtra_eventos_individuais(self):
        from datetime import date
        import sei_relatorio

        self.processo("GERCON", ABERTO)
        self.processo("GEREST", FECHADO, restrito=True)
        logs = self.base / "logs"
        logs.mkdir()
        eventos = [
            {"unidade": "GERCON", "tipo": "claude", "chamada": "caixa"},
            {"unidade": "GERCON", "tipo": "tarefa", "nome": "varredura completa"},
            {"unidade": "GERCON", "tipo": "claude", "chamada": "analise", "processo": ABERTO},
            {"unidade": "GERCON", "tipo": "claude", "chamada": "analise", "processo": FECHADO},
            {"unidade": "GEREST", "tipo": "claude", "chamada": "caixa"},
            {"unidade": "GEREST", "tipo": "tarefa", "nome": "varredura completa"},
        ]
        (logs / "eventos.jsonl").write_text("".join(
            json.dumps(dict(e, t="2026-11-25T12:00:00", codigo=0)) + "\n" for e in eventos))
        with U.usar("GERCON"), patch.object(sei_relatorio, "BASE", self.base):
            d = sei_relatorio.dados_da_semana(date(2026, 11, 23), date(2026, 11, 29),
                                              pode_ver=US.filtro_exportacao(123))
        self.assertEqual(d["robo"]["analises"], 2)
        self.assertEqual(d["robo"]["varreduras"], 1)

    def test_pdf_diario_filtrado_exige_destino_e_num_tex_mascara_antes_do_escape(self):
        import sei_relatorio_diario as diario
        import sei_relatorio

        pasta = self.processo("GERCON", ABERTO, assunto=f"Referência SEI/{FECHADO.replace('.', '_')}/2026")
        (U.raiz("GERCON") / "estado" / f"{pasta.name}.json").write_text(
            json.dumps({"pasta": str(pasta)}), encoding="utf-8")
        self.processo("GEREST", FECHADO, restrito=True)
        with U.usar("GERCON"):
            filtro = US.filtro_exportacao(123)
            with self.assertRaisesRegex(ValueError, "diretório próprio"):
                diario.gerar(pode_ver=filtro)
            self.assertNotIn(r"26\_18\_000000002", sei_relatorio.num_tex(ABERTO, pode_ver=filtro))
            self.assertIn(r"26\_18\_000000002", sei_relatorio.num_tex(ABERTO))
            self.assertIn("Referência SEI", sei_relatorio.num_tex(ABERTO, pode_ver=filtro))

    def test_varrer_revalida_restrito_novo_antes_de_analisar_ou_mostrar_tramite(self):
        cm = sei_bot.CM
        from unittest.mock import Mock

        painel = Mock()

        def coletar(_, args, fim, **opcoes):
            self.assertIn(FECHADO, args)
            self.processo("GEREST", FECHADO, restrito=True)
            opcoes["ao_ler"]("      erro: não passou pela unidade SIGILO")
            fim(0, [])

        with (U.usar("GERCON"), patch.object(N, "Painel", return_value=painel),
              patch.object(N, "rodar_em_segundo_plano", side_effect=coletar),
              patch.object(cm.AN, "analisar_processo_agora") as analisar,
              patch.object(cm, "enviar_resumo") as resumo,
              patch.object(cm.SC, "sessao_para_tarefa", return_value=0)):
            cm.cmd_varrer(f"/varrer {FECHADO}")
        painel.concluir.assert_called_once_with(US.NEGADO_RESTRITO, "🔒")
        analisar.assert_not_called()
        resumo.assert_not_called()
        self.assertNotIn("SIGILO", str(painel.mock_calls))

    def test_relatorios_automaticos_enumeram_caixas_de_chefia_sem_usar_extras(self):
        from datetime import datetime
        from types import SimpleNamespace
        R = sei_bot.R
        self.usuarios["123"].update(relatorio=True, relatorio_diario=True, extras=["GEREST"])
        self.usuarios["126"].update(relatorio=True, relatorio_diario=True)
        self.gravar_usuarios()
        capturados = []

        def capturar(tipo):
            return lambda *args: capturados.append((tipo, U.ativa(), R.destinatarios_relatorio()))

        with (patch.object(R, "modulo_relatorio", return_value=SimpleNamespace(
                    dia_util=lambda _: True, proximo_dia_util=lambda d: d)),
              patch.object(N, "RELATORIO_ATIVO", True), patch.object(N, "RELATORIO_DIARIO_ATIVO", True),
              patch.object(N, "RELATORIO_DIA", 0),
              patch.object(N, "em_thread", side_effect=lambda f, *args: f(*args)),
              patch.object(R, "ler_relatorio_semanal", return_value=[]),
              patch.object(R, "ler_relatorio_diario", return_value={}),
              patch.object(R, "_espera", return_value=False),
              patch.object(R, "gerar_e_enviar_relatorio", side_effect=capturar("semanal")),
              patch.object(R, "gerar_e_enviar_relatorio_diario", side_effect=capturar("diario")),
              patch.object(R, "relatorios_de_periodo_devidos", side_effect=capturar("periodo"))):
            data = datetime(2026, 11, 30, 23)
            R.relatorio_relogio(data)
            R.relatorio_diario_relogio(data)
        for tipo in ("semanal", "diario", "periodo"):
            caixas = {caixa: chats for t, caixa, chats in capturados if t == tipo}
            self.assertEqual(list(caixas), ["DIRPPO", "GEREST", "GERCON", "GERAAM"])
            self.assertTrue(all(126 in c for c in caixas.values()))
            self.assertEqual([caixa for caixa, chats in caixas.items() if 123 in chats], ["GERCON"])
