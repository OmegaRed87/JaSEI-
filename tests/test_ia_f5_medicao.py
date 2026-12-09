"""Retomada e publicação da medição com a admissão e o recorte reais."""
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
from unittest.mock import Mock, patch

from jasei.ia import etapas
from test_ia_f4_fluxos import AN, N, NUMERO, RECUSA, VOLTA, BaseF4, oferta

ANTERIOR = "26.18.000000002-1"
DIGITOS = "26180000000011"
COMANDO = "conferir-medicao.md"


def resultado(resumo, buscar=()):
    return {"resumo": resumo, "buscar": list(buscar), "itens": [], "pendencias": []}


class MedicaoF5(BaseF4):
    def setUp(self):
        super().setUp()
        self.arq = self.pasta / "medicao.json"
        self.parcial = self.pasta / AN.MEDICAO_PARCIAL
        self.arquivo = self.base / "medicoes" / f"{DIGITOS}.json"
        self.painel = Mock()
        self.locais = {NUMERO: self.pasta}
        self.mock(AN.sei_unidades, "raiz", return_value=self.base)
        self.mock(AN.sei_unidades, "ativa", return_value="GERAAM")
        self.mock(AN, "pasta_do_processo", side_effect=self.locais.get)
        self.mock(AN, "acesso_processo_avulso", return_value=True)
        self.mock(AN, "instrucao_de", side_effect=lambda _, argumento, *a, **kw: argumento)
        self.mock(AN.CC, "ler", return_value={"perfis": [{"dir": str(self.base / "conta2")}]})
        self.mock(N, "verificar_sessao", return_value=0)
        self.mock(AN, "USO_MODELO", new=SimpleNamespace(conta=None, nome=None))
        self.documento = self.pasta / "documentos" / "001.txt"
        self.documento.parent.mkdir()
        self.documento.write_text("Boletim da medição atual", encoding="utf-8")
        self.gravar("dados.json", {"documentos": [{"id": "1"}]})

    def iniciar(self):
        return AN._executar_saida_avulsa(NUMERO, COMANDO, self.arq, self.painel)

    def continuar(self):
        return AN.medicoes_anteriores(NUMERO, self.arq, self.painel)

    def simular_passadas(self, primeira, segunda):
        return self.mock(AN, "executar_arquivos_avulsos", side_effect=[
            {self.arq.name: json.dumps(primeira)}, {self.arq.name: json.dumps(segunda)},
        ])

    def test_recorte_e_retomada_da_busca_em_outro_fabricante(self):
        primeira = resultado("Achado validado sobre o boletim", [ANTERIOR])
        self.decidir.side_effect = [
            oferta("conta2", "claude", "sonnet", "claude-sonnet"),
            RECUSA,
            oferta("codex2", "codex", "sol", "codex-sol"),
        ]

        def claude(prompt, *args, **kw):
            pedido = AN.CLAUDE_PEDIDO.valor
            self.assertEqual(pedido["piloto"]["fabricante"], "claude")
            self.assertFalse((pedido["area"] / self.parcial.name).exists())
            AN.USO_MODELO.conta, AN.USO_MODELO.nome = "conta2", "claude-sonnet"
            N._gravar_json_atomico(pedido["area"] / self.arq.name, primeira)
            return 0, ""

        def ler_no_sei(numero, processos, painel):
            self.assertEqual(processos, [ANTERIOR])
            local = self.base / "caixa_anterior" / ANTERIOR
            local.mkdir(parents=True)
            (local / "dados.json").write_text(json.dumps({"andamentos": []}), encoding="utf-8")
            (local / "para_analise.txt").write_text("Boletim anterior", encoding="utf-8")
            self.locais[ANTERIOR] = local
            return 0

        def codex(conta, numero, finalidade, prompt, entradas, *, decisao_piloto, **kw):
            self.assertEqual(decisao_piloto["fabricante"], "codex")
            self.assertEqual(conta, "codex2")
            recorte = {nome: origem for origem, nome in entradas}
            parcial = json.loads(recorte[self.parcial.name].read_text())
            self.assertEqual(parcial["resumo"], primeira["resumo"])
            self.assertEqual(parcial["modelo_ia"], "claude-sonnet")
            self.assertIn('não use "buscar" de novo', prompt)
            self.assertEqual((recorte["caixa"] / ANTERIOR / "para_analise.txt").read_text(), "Boletim anterior")
            self.assertFalse(self.arq.exists())
            return "", {self.arq.name: json.dumps(resultado("Segunda passada"))}

        self.mock(AN, "rodar_claude", side_effect=claude)
        self.mock(AN.AG, "executar_tarefa", side_effect=codex)
        leitura = self.mock(AN, "_ler_medicoes_no_sei", side_effect=ler_no_sei)

        self.assertEqual(self.iniciar(), (0, ""))
        m = etapas.ler(NUMERO, "medicao")
        self.assertEqual(m["pendentes"], ["busca:" + ANTERIOR, "passada2"])
        self.assertEqual(m["concluidos"]["passada1"]["conta"], "conta2")
        self.assertEqual(m["assinatura_insumos"], AN._assinatura_medicao(self.pasta))
        self.assertIsInstance(self.continuar(), AN.EsperaIA)
        m = etapas.ler(NUMERO, "medicao")
        self.assertEqual(m["pendentes"], ["passada2"])
        self.assertEqual(m["concluidos"]["busca:" + ANTERIOR]["ref"], "caixa/")
        self.assertEqual(m["espera_ate"], VOLTA.isoformat())
        self.assertFalse(self.arq.exists())

        self.assertEqual(self.iniciar(), (0, ""))
        self.assertEqual(self.continuar(), "")
        leitura.assert_called_once()
        self.assertEqual([d["fabricante"] for d in self.historico], ["claude", "codex"])
        self.assertEqual(json.loads(self.arq.read_text())["buscar"], [])
        self.assertEqual(json.loads(self.arquivo.read_text())["resumo"], "Segunda passada")
        self.assertFalse(self.parcial.exists())
        self.assertIsNone(etapas.ler(NUMERO, "medicao"))

    def test_codex_inicia_e_claude_le_a_parcial_no_recorte_privado(self):
        # 2026-12-09 (dono): exercita a cópia e as negações reais do Claude na segunda passada.
        self.decidir.side_effect = [
            oferta("codex2", "codex", "sol", "codex-sol"),
            RECUSA,
            oferta("conta2", "claude", "sonnet", "claude-sonnet"),
        ]
        primeira = resultado("Primeira passada validada pelo Codex", [ANTERIOR])

        def codex(conta, numero, finalidade, prompt, entradas, **kw):
            self.assertNotIn(self.parcial.name, {nome for _, nome in entradas})
            return "", {self.arq.name: json.dumps(primeira)}

        def claude(prompt, *args, **kw):
            area = AN.CLAUDE_PEDIDO.valor["area"]
            comando = AN.comando_claude(prompt, modelo=kw["modelo"])
            negadas = comando[comando.index("--disallowedTools") + 1]
            self.assertIn(f"Read(/{self.base}/**)", negadas)
            self.assertIn(f"Read(/{self.base / 'conta2'}/**)", negadas)
            self.assertFalse(any(area.is_relative_to(raiz) for raiz in AN._origens_negadas_claude_avulso(True)))
            self.assertEqual(area.stat().st_mode & 0o777, 0o700)
            parcial = json.loads((area / self.parcial.name).read_text())
            self.assertEqual(parcial["resumo"], primeira["resumo"])
            self.assertEqual(parcial["modelo_ia"], "codex-sol")
            self.assertIn('não use "buscar" de novo', prompt)
            N._gravar_json_atomico(area / self.arq.name, resultado("Segunda passada pelo Claude"))
            return 0, ""

        self.mock(AN, "achar_claude", return_value="claude")
        self.mock(AN.AG, "executar_tarefa", side_effect=codex)
        self.mock(AN, "rodar_claude", side_effect=claude)
        leitura = self.mock(AN, "_ler_medicoes_no_sei", return_value=0)
        self.assertEqual(self.iniciar(), (0, ""))
        self.assertIsInstance(self.continuar(), AN.EsperaIA)
        self.assertEqual(self.iniciar(), (0, ""))
        self.assertEqual(self.continuar(), "")
        leitura.assert_called_once()
        self.assertEqual([d["fabricante"] for d in self.historico], ["codex", "claude"])
        self.assertEqual(json.loads(self.arq.read_text())["resumo"], "Segunda passada pelo Claude")

    def test_segunda_com_buscar_pendente_preserva_a_publicacao_e_repete_so_a_segunda(self):
        anterior = resultado("Publicação anterior")
        self.gravar(self.arq.name, anterior)
        primeira = resultado("Primeira", [ANTERIOR])
        executar = self.mock(AN, "executar_arquivos_avulsos", side_effect=[
            {self.arq.name: json.dumps(saida)} for saida in
            (primeira, resultado("Segunda incompleta", [ANTERIOR]), resultado("Segunda completa"))
        ])
        leitura = self.mock(AN, "_ler_medicoes_no_sei", return_value=0)

        self.assertEqual(self.iniciar(), (0, ""))
        self.assertTrue(self.continuar())
        self.assertEqual(json.loads(self.arq.read_text()), anterior)
        self.assertFalse(self.arquivo.exists())
        self.assertNotIn("final", json.loads(self.parcial.read_text()))
        self.assertEqual(etapas.faltam(NUMERO, "medicao"), ["passada2"])
        self.assertEqual(self.iniciar(), (0, ""))
        self.assertEqual(self.continuar(), "")
        self.assertEqual(executar.call_count, 3)
        leitura.assert_called_once()
        self.assertEqual(json.loads(self.arq.read_text())["resumo"], "Segunda completa")

    def test_confirmacao_antiga_da_minuta_revalida_pendencia_e_hash(self):
        anterior = resultado("Publicação anterior")
        mid = AN._id_minuta_medicao(DIGITOS, anterior)
        self.gravar(self.arq.name, anterior)
        self.mock(AN, "apta_para_minuta", return_value=True)
        self.mock(AN.US, "nivel_de", return_value="admin")
        self.mock(N, "editar")
        enviar = self.mock(N, "enviar")
        self.mock(N, "Painel")
        self.mock(AN.RD, "ler_minuta", return_value={"id": mid, "numero": NUMERO, "tipo": "Minuta",
                                                     "modo": "medicao", "nivel_acesso": "publico"})
        self.mock(AN.RD.FP, "pedir", side_effect=lambda _, executar, *args, **kw: executar(*args))
        trava = AN.RT.trava_processo(NUMERO)
        preparar = self.mock(N, "rodar_em_segundo_plano")
        self.simular_passadas(resultado("Primeira", [ANTERIOR]), resultado("Publicação atual"))
        self.mock(AN, "_ler_medicoes_no_sei", return_value=0)
        self.assertEqual(self.iniciar(), (0, ""))

        AN.RD.tratar_botao_minuta("mk", mid, 42)
        preparar.assert_not_called()
        self.assertIn("conferência mais recente", enviar.call_args.args[0])
        self.assertEqual(self.continuar(), "")
        AN.RD.tratar_botao_minuta("mk", mid, 42)
        preparar.assert_not_called()

        self.gravar(self.arq.name, anterior)
        preparar.side_effect = lambda *args, **kw: self.assertTrue(trava.locked())
        AN.RD.tratar_botao_minuta("mk", mid, 42)
        preparar.assert_called_once()

        preparar.reset_mock(side_effect=True)
        self.gravar(self.arq.name, resultado("Outra publicação"))
        self.gravar(self.parcial.name, resultado("Parcial", [ANTERIOR]))
        self.ativa.return_value = False
        with patch.object(etapas, "ler") as ler:
            AN.RD.tratar_botao_minuta("mk", mid, 42)
        ler.assert_not_called()
        preparar.assert_called_once()

    def test_espera_na_primeira_passada_bloqueia_responder_com_medicao_antiga(self):
        anterior = resultado("Publicação anterior")
        self.gravar(self.arq.name, anterior)
        self.mock(AN, "apta_para_minuta", return_value=True)
        self.mock(N, "enviar")
        tarefa = self.mock(AN, "tarefa_claude")
        minuta = self.mock(AN, "minuta_da_medicao")
        executar = self.mock(AN, "executar_arquivos_avulsos",
                             return_value={self.arq.name: json.dumps(resultado("Final"))})

        def decidir(tarefa, **kw):
            self.assertEqual(etapas.faltam(NUMERO, "medicao"), ["passada1"])
            return RECUSA

        self.decidir.side_effect = decidir
        self.assertIsInstance(self.iniciar()[1], AN.EsperaIA)
        self.assertFalse(self.parcial.exists())
        self.assertEqual(etapas.ler(NUMERO, "medicao")["espera_ate"], VOLTA.isoformat())
        AN.responder_medicao(DIGITOS)
        tarefa.assert_called_once()
        minuta.assert_not_called()
        self.decidir.side_effect = None
        self.decidir.return_value = {**oferta(), "tarefa": "medicao"}
        self.assertEqual(self.iniciar(), (0, ""))
        self.assertEqual(self.continuar(), "")
        executar.assert_called_once()

    def test_responder_abre_a_minuta_depois_da_publicacao_e_da_trava(self):
        self.mock(N, "enviar")
        self.mock(N, "Painel")
        self.mock(N, "em_thread", side_effect=lambda alvo, **kw: alvo())
        self.mock(N, "PLANO_APOS_ANALISE", new=False)
        self.mock(AN.FP, "pedir", side_effect=lambda _, executar, *args, **kw: executar(*args))
        self.mock(AN.RD, "ler_minuta", return_value=None)
        salvar = self.mock(AN.RD, "gravar_minuta")
        tratar = self.mock(AN.RD, "tratar_botao_minuta")
        final = {**resultado("Final"), "situacao": "CONFORME", "encaminhamento": "Prosseguir.",
                 **{campo: [] for campo in
                    ("valores", "cronologia", "signatarios", "certidoes", "art19", "pecas_contrato", "achados")}}
        self.gravar(self.arq.name, {**final, "resumo": "Publicação anterior"})
        self.simular_passadas(resultado("Primeira", [ANTERIOR]), final)
        self.mock(AN, "_ler_medicoes_no_sei", return_value=0)
        self.decidir.side_effect = [RECUSA, oferta(), oferta()]
        self.assertIsInstance(self.iniciar()[1], AN.EsperaIA)
        minuta = AN.minuta_da_medicao

        def abrir(mid, msg_id):
            self.assertFalse(AN.RT.trava_processo(NUMERO).locked())
            self.assertIsNone(etapas.ler(NUMERO, "medicao"))
            self.assertEqual(json.loads(self.arq.read_text())["resumo"], "Final")
            minuta(mid, msg_id)

        self.mock(AN, "minuta_da_medicao", side_effect=abrir)
        AN.responder_medicao(DIGITOS)
        salvar.assert_called_once()
        tratar.assert_called_once()

    def test_busca_aguarda_sessao_e_so_baixa_depois_do_coletor(self):
        executar = self.simular_passadas(resultado("Primeira", [ANTERIOR]), resultado("Final"))
        leitura = self.mock(AN.subprocess, "run", side_effect=[
            SimpleNamespace(returncode=codigo) for codigo in (6, 2, 0)
        ])
        N.verificar_sessao.side_effect = [6, 0, 0, 0]
        self.assertEqual(self.iniciar(), (0, ""))
        for chamadas in (0, 1, 2):
            with self.subTest(chamadas=chamadas):
                self.assertTrue(self.continuar())
                self.assertEqual(leitura.call_count, chamadas)
                self.assertEqual(etapas.faltam(NUMERO, "medicao"), ["busca:" + ANTERIOR, "passada2"])
                self.assertEqual(json.loads(self.parcial.read_text())["leitura_tentada"], {})
                self.assertEqual(executar.call_count, 1)
                self.assertFalse(self.arq.exists())
        self.assertEqual(self.continuar(), "")
        self.assertEqual(leitura.call_count, 3)

    def test_pasta_so_listada_nao_entra_no_recorte_como_lida(self):
        local = self.base / ANTERIOR
        local.mkdir()
        (local / "dados.json").write_text(json.dumps({"numero": ANTERIOR}), encoding="utf-8")
        self.locais[ANTERIOR] = local
        executar = self.simular_passadas(resultado("Primeira", [ANTERIOR]), resultado("Final"))
        leitura = self.mock(AN, "_ler_medicoes_no_sei", return_value=0)
        self.assertEqual(self.iniciar(), (0, ""))
        self.assertEqual(self.continuar(), "")
        leitura.assert_called_once()
        self.assertIn(f"Anteriores indisponíveis: {ANTERIOR}", executar.call_args.args[1])
        self.assertNotIn(local, [origem for origem, _ in executar.call_args.args[3]])

    def test_recoleta_com_mesmos_documentos_reutiliza_parcial_de_outro_dia(self):
        self.gravar("dados.json", {"documentos": [{"id": "1"}], "coletado_em": "2026-12-08T10:30"})
        for nome in ("para_analise.txt", "processo_completo.txt"):
            (self.pasta / nome).write_text("Coletado em: 2026-12-08T10:30\nMesmo boletim\n", encoding="utf-8")
        executar = self.simular_passadas(resultado("Primeira", [ANTERIOR]), resultado("Final"))
        leitura = self.mock(AN, "_ler_medicoes_no_sei", return_value=0)
        self.decidir.side_effect = [oferta(), RECUSA, oferta()]
        self.assertEqual(self.iniciar(), (0, ""))
        self.assertIsInstance(self.continuar(), AN.EsperaIA)
        assinatura = etapas.ler(NUMERO, "medicao")["assinatura_insumos"]

        self.gravar("dados.json", {"documentos": [{"id": "1"}], "coletado_em": "2026-12-09T08:12"})
        for nome in ("para_analise.txt", "processo_completo.txt"):
            (self.pasta / nome).write_text("Coletado em: 2026-12-09T08:12\nMesmo boletim\n", encoding="utf-8")
        self.assertEqual(AN._assinatura_medicao(self.pasta), assinatura)
        pasta_nova = self.base / "2026-12-09" / NUMERO
        shutil.copytree(self.pasta, pasta_nova, ignore=shutil.ignore_patterns(self.parcial.name))
        self.locais[NUMERO] = pasta_nova
        self.arq = pasta_nova / self.arq.name

        self.assertEqual(self.iniciar(), (0, ""))
        self.assertEqual(executar.call_count, 1)
        self.assertEqual(self.continuar(), "")
        leitura.assert_called_once()
        self.assertEqual(executar.call_count, 2)
        self.assertEqual(json.loads(self.arq.read_text())["resumo"], "Final")
        self.assertFalse(self.parcial.exists())

    def test_limite_na_segunda_fecha_tentativa_e_conserva_busca_indisponivel(self):
        primeira = resultado("Primeira", [ANTERIOR])
        leitura = self.mock(AN, "_ler_medicoes_no_sei", return_value=0)

        def executar(*args, decisao_piloto, **kw):
            if executar_mock.call_count == 1:
                return {self.arq.name: json.dumps(primeira)}
            if executar_mock.call_count == 2:
                decisao_piloto.update(resultado="limite", bloqueado_ate=VOLTA)
                raise ValueError("cota esgotada")
            self.assertIn(f"Anteriores indisponíveis: {ANTERIOR}", args[1])
            return {self.arq.name: json.dumps(resultado("Final"))}

        executar_mock = self.mock(AN, "executar_arquivos_avulsos", side_effect=executar)
        self.assertEqual(self.iniciar(), (0, ""))
        self.assertIsInstance(self.continuar(), AN.EsperaIA)
        self.assertEqual(self.historico[-1]["resultado"], "limite")
        self.assertEqual(etapas.ler(NUMERO, "medicao")["concluidos"]["busca:" + ANTERIOR]["ref"],
                         "leitura_tentada")
        self.assertFalse(self.arq.exists())
        self.assertEqual(self.iniciar(), (0, ""))
        self.assertEqual(self.continuar(), "")
        leitura.assert_called_once()
        self.assertEqual(self.decidir.call_count, 3)

    def test_queda_entre_as_duas_gravacoes_da_publicacao(self):
        executar = self.simular_passadas(resultado("Primeira", [ANTERIOR]), resultado("Final"))
        self.mock(AN, "_ler_medicoes_no_sei", return_value=0)
        self.gravar(self.arq.name, resultado("Publicação anterior"))
        self.assertEqual(self.iniciar(), (0, ""))
        gravar = N._gravar_json_atomico

        def falhar_no_arquivo(caminho, *args, **kwargs):
            if caminho == self.arquivo:
                raise OSError("queda durante a publicação")
            return gravar(caminho, *args, **kwargs)

        with patch.object(N, "_gravar_json_atomico", side_effect=falhar_no_arquivo):
            self.assertIn("queda", self.continuar())
        self.assertEqual(json.loads(self.arq.read_text())["resumo"], "Final")
        self.assertTrue(self.parcial.is_file())
        self.assertFalse(self.arquivo.exists())
        self.assertEqual(self.iniciar(), (0, ""))
        self.assertEqual(self.continuar(), "")
        self.assertEqual(executar.call_count, 2)
        self.assertEqual(json.loads(self.arquivo.read_text())["resumo"], "Final")
        self.assertFalse(self.parcial.exists())
        self.assertIsNone(etapas.ler(NUMERO, "medicao"))

    def test_queda_depois_de_publicar_termina_a_baixa_sem_ia(self):
        executar = self.mock(AN, "executar_arquivos_avulsos",
                              return_value={self.arq.name: json.dumps(resultado("Final"))})
        self.assertEqual(self.iniciar(), (0, ""))
        unlink = Path.unlink

        def cair_antes_da_baixa(caminho, *args, **kwargs):
            if caminho == self.parcial:
                raise OSError("queda antes da baixa")
            return unlink(caminho, *args, **kwargs)

        with patch.object(Path, "unlink", new=cair_antes_da_baixa):
            self.assertIn("queda", self.continuar())
        self.assertTrue(self.arq.is_file())
        self.assertTrue(self.arquivo.is_file())
        self.assertTrue(self.parcial.is_file())
        self.assertEqual(self.iniciar(), (0, ""))
        with patch.object(etapas, "encerrar", side_effect=OSError("queda depois da baixa")):
            self.assertIn("queda", self.continuar())
        self.assertFalse(self.parcial.exists())
        self.assertTrue(etapas.concluido(NUMERO, "medicao"))
        pasta_nova = self.base / "2026-12-09" / NUMERO
        shutil.copytree(self.pasta, pasta_nova, ignore=shutil.ignore_patterns(self.arq.name))
        self.locais[NUMERO] = pasta_nova
        self.arq = pasta_nova / self.arq.name
        self.assertEqual(self.iniciar(), (0, ""))
        self.assertEqual(self.continuar(), "")
        self.assertEqual(json.loads(self.arq.read_text())["resumo"], "Final")
        executar.assert_called_once()
        self.assertIsNone(etapas.ler(NUMERO, "medicao"))

    def test_pendente_bloqueia_responder_e_botao_antigo_de_minuta(self):
        self.mock(AN, "apta_para_minuta", return_value=True)
        self.mock(N, "enviar")
        self.mock(AN.US, "nivel_de", return_value="admin")
        self.mock(AN, "tarefa_claude")
        salvar = self.mock(AN.RD, "gravar_minuta")
        tratar = self.mock(AN.RD, "tratar_botao_minuta")
        primeira = resultado("Parcial", [ANTERIOR])
        anterior = resultado("Publicada anteriormente")
        self.simular_passadas(primeira, resultado("Final"))
        self.mock(AN, "_ler_medicoes_no_sei", return_value=0)
        self.gravar(self.arq.name, anterior)

        self.assertEqual(self.iniciar(), (0, ""))
        AN.responder_medicao(DIGITOS)
        AN.tarefa_claude.assert_called_once()
        AN.minuta_da_medicao(AN._id_minuta_medicao(DIGITOS, anterior), 42)
        AN.mostrar_medicao(DIGITOS)
        self.assertNotIn("mds:", str(N.enviar.call_args.kwargs["botoes"]))
        salvar.assert_not_called()
        tratar.assert_not_called()

        self.assertEqual(self.continuar(), "")
        AN.mostrar_medicao(DIGITOS)
        self.assertIn("mds:", str(N.enviar.call_args.kwargs["botoes"]))

    def test_chave_desligada_usa_legado(self):
        self.ativa.return_value = False
        legado = resultado("Legado")
        self.gravar(self.parcial.name, resultado("Parcial de outro pedido", [ANTERIOR]))
        executar = self.mock(AN, "executar_arquivos_avulsos",
                              return_value={self.arq.name: json.dumps(legado)})
        self.mock(AN, "metadados_ia_avulsa", return_value={})
        with patch.object(etapas, "ler") as ler:
            self.assertEqual(self.iniciar(), (0, ""))
            self.assertEqual(self.continuar(), "")
        ler.assert_not_called()
        self.decidir.assert_not_called()
        self.assertEqual(executar.call_args.args[2], "conferencia")
        self.assertNotIn("insumos_json", executar.call_args.kwargs)
        self.assertEqual(json.loads(self.arq.read_text()), legado)
        self.assertEqual(json.loads(self.arquivo.read_text())["resumo"], "Legado")
        self.assertTrue(self.parcial.is_file())

    def test_mudanca_no_documento_substitui_a_primeira_passada(self):
        executar = self.simular_passadas(resultado("Original", [ANTERIOR]), resultado("Coleta atualizada"))
        leitura = self.mock(AN, "_ler_medicoes_no_sei", return_value=0)
        self.assertEqual(self.iniciar(), (0, ""))
        assinatura_antiga = etapas.ler(NUMERO, "medicao")["assinatura_insumos"]
        self.documento.write_text("Boletim corrigido", encoding="utf-8")

        self.assertEqual(self.iniciar(), (0, ""))
        m = etapas.ler(NUMERO, "medicao")
        self.assertNotEqual(m["assinatura_insumos"], assinatura_antiga)
        self.assertEqual(m["pendentes"], ["passada2"])
        self.assertEqual(self.continuar(), "")
        leitura.assert_not_called()
        self.assertEqual(executar.call_count, 2)
        self.assertEqual(json.loads(self.arq.read_text())["resumo"], "Coleta atualizada")

    def test_refaz_parcial_legada_sem_assinatura_de_origem(self):
        self.gravar(self.parcial.name, {**resultado("Primeira legada", [ANTERIOR]), "leitura_tentada": True})
        self.documento.write_text("Boletim corrigido após a parcial legada", encoding="utf-8")
        executar = self.mock(AN, "executar_arquivos_avulsos",
                              return_value={self.arq.name: json.dumps(resultado("Final"))})
        leitura = self.mock(AN, "_ler_medicoes_no_sei", return_value=0)
        self.assertEqual(self.iniciar(), (0, ""))
        self.assertEqual(self.continuar(), "")
        leitura.assert_not_called()
        executar.assert_called_once()
        self.assertNotIn("insumos_json", executar.call_args.kwargs)
        self.assertEqual(json.loads(self.arq.read_text())["resumo"], "Final")
