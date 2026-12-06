import re
import unittest
from unittest.mock import DEFAULT, patch

from jasei import redacao as RD
from jasei import menu as MN, nucleo as N, roteador as RO, usuarios as US


class MenusVisuaisTests(unittest.TestCase):
    def test_emojis_e_tamanho_dos_rotulos_estaticos(self):
        inicial = re.compile(r"^[\u2190-\u2bff\U0001f000-\U0001faff]\ufe0f?")
        for nome, (_, teclado) in MN.MENUS.items():
            for linha in teclado:
                for botao in linha:
                    rotulo = botao["text"]
                    with self.subTest(menu=nome, rotulo=rotulo):
                        emoji = inicial.match(rotulo)
                        if emoji:
                            self.assertIn(emoji[0], MN.EMOJIS_PERMITIDOS)
                            rotulo = rotulo[emoji.end():].lstrip()
                        self.assertLessEqual(len(rotulo), 20)

    def test_montador_filtra_antes_de_parear_e_reserva_navegacao(self):
        primeira = N.b("Primeira", "go:caixa")
        segunda = N.b("Segunda", "go:meus")
        terceira = N.b("Terceira", "go:novidades")
        restrito = N.b("Um processo", "ask:varrer")
        parada = N.b("🛑 Parar TUDO", "ks:pedir")
        voltar = N.b("◀️ Admin", "aj:admin")
        inicio = N.b("🏠 Início", "aj:inicio")
        acoes = [primeira, restrito, segunda, terceira]
        with patch.object(US, "sem_caixa", return_value=False), patch.object(US, "nivel_de") as nivel:
            nivel.return_value = "admin"
            self.assertEqual(MN.montar_teclado(acoes, isolados=[parada], rodape=[voltar, inicio]),
                             [[primeira, restrito], [segunda, terceira], [parada], [voltar, inicio]])
            nivel.return_value = "servidor"
            self.assertEqual(MN.montar_teclado(acoes, isolados=[parada], rodape=[voltar, inicio]),
                             [[primeira, segunda], [terceira, inicio]])

    def test_linhas_dos_menus_admin_e_servidor(self):
        esperados = {
            "inicio": ([], []),
            "estatisticas": ([2, 2], [2, 2]),
            "caixa": ([2, 2, 2, 2], [2, 2, 2, 2]),
            "acompanhar": ([2, 1, 2], [2, 2]),
            "desempenho": ([2, 1, 2], [2, 1]),
            # Sete ações comuns antecedem a parada isolada e o rodapé.
            "admin": ([2, 2, 2, 1, 1, 1], [1]),
            "sistema": ([2, 2, 2, 1, 2], None),
            "ajuda": ([2, 2, 1], [2, 2, 1]),
            "acoes": ([2, 2, 2, 2], [2, 2, 2]),
            "comandos": ([2], [2]),
            "sistema:ajuda": ([2, 2, 2], None),
        }
        self.assertEqual(set(esperados), set(MN.MENUS) - {"guia1", "guia2", "guia3"} | {"sistema:ajuda"})
        with (patch.object(US, "sem_caixa", return_value=False),
              patch.object(US, "multiunidade", return_value=False) as multiunidade,
              patch.object(US, "unidades_do_chat", return_value=[]),
              patch.object(US, "nivel_de") as nivel,
              patch.object(MN.R, "ler_acomp", return_value={"processos": {}}),
              patch.object(MN.R, "linhas_afastamentos_inicio", return_value=""),
              patch.object(MN.R, "linhas_pessoal_inicio", return_value=""),
              patch.object(MN.SC, "modo_chrome", return_value="oculto"),
              patch.object(N, "editar") as editar):
            for nome, por_nivel in esperados.items():
                for perfil, tamanhos in zip(("admin", "servidor"), por_nivel):
                    with self.subTest(menu=nome, nivel=perfil):
                        nivel.return_value = perfil
                        editar.reset_mock()
                        MN.mostrar_menu(nome, 1)
                        if tamanhos is None:
                            editar.assert_not_called()
                            continue
                        linhas = editar.call_args.kwargs["botoes"]["inline_keyboard"]
                        self.assertEqual([len(linha) for linha in linhas], tamanhos)
                        if linhas:
                            self.assertEqual(linhas[-1][-1]["callback_data"], "aj:inicio")
                        if nome == "admin" and perfil == "admin":
                            self.assertEqual(linhas[-2], [N.b("🛑 Parar TUDO", "ks:pedir")])
            multiunidade.return_value = True
            for perfil in ("admin", "servidor"):
                nivel.return_value = perfil
                MN.mostrar_menu("caixa", 1)
                linhas = editar.call_args.kwargs["botoes"]["inline_keyboard"]
                self.assertEqual([len(linha) for linha in linhas], [2, 2, 2, 2, 1])
                self.assertEqual([b["callback_data"] for b in linhas[-2]], ["aj:acompanhar", "sx:?"])

    def test_sistema_alterna_navegador_e_exige_admin(self):
        with patch.object(N, "chat_atual", return_value=42), patch.object(US, "multiunidade", return_value=False), \
                patch.object(US, "sem_caixa", return_value=False), patch.object(N, "editar") as editar, \
                patch.object(MN.SC, "modo_chrome") as modo, patch.object(US, "nivel_de") as nivel:
            nivel.return_value = "servidor"
            MN.mostrar_menu("sistema", 1)
            editar.assert_not_called()
            modo.assert_not_called()
            nivel.return_value = "admin"
            for atual, rotulo, destino in (("oculto", "🔑 Mostrar navegador", "go:chrome_visivel"),
                                          ("visivel", "🔑 Ocultar navegador", "go:chrome_oculto")):
                modo.return_value = atual
                MN.mostrar_menu("sistema", 1)
                linhas = editar.call_args.kwargs["botoes"]["inline_keyboard"]
                alternador = [b for linha in linhas for b in linha if b["callback_data"].startswith("go:chrome_")]
                self.assertEqual(alternador, [N.b(rotulo, destino)])
                self.assertEqual(linhas[-1], [N.b("◀️ Admin", "aj:admin"), N.b("🏠 Início", "aj:inicio")])

    def _abrir_ficha(self, grupo):
        with patch.object(N, "ATUAL", type(N.ATUAL)()), patch.object(N, "api"), patch.object(N, "registrar"), \
                patch.object(RO.RT, "avisar_rotina_em_curso"), patch.object(US, "nivel_de", return_value="admin"), \
                patch.object(US, "ler_usuarios", return_value={"usuarios": {"7": {"nome": "Ana", "nivel": "diretor", "lotacao": "DIRPPO"}}}), \
                patch.object(US, "ultima_atividade", return_value={}), patch.object(US, "pode_assinar", return_value=False), \
                patch.object(N, "editar") as editar:
            RO.tratar_botao({"id": "1", "data": f"ufi:7:{grupo}",
                            "message": {"chat": {"id": 42}, "message_id": 1}})
            linhas = editar.call_args.kwargs["botoes"]["inline_keyboard"]
        with patch.object(US, "sem_caixa", return_value=False):
            self.assertFalse(US.permitido("servidor", botao=f"ufi:7:{grupo}"))
        self.assertEqual(linhas[-1], [N.b("◀️ Voltar à ficha", "um:7"), N.b("🏠 Início", "aj:inicio")])
        return {botao["callback_data"] for linha in linhas for botao in linha}

    def test_acesso_e_caixas_preserva_acoes(self):
        botoes = self._abrir_ficha("acesso")
        self.assertTrue({"un:7:diretor", "ut:7:DIRPPO", "uy:7:GEREST", "uq:7", "ud:7", "ue:7:chefia"} <= botoes)
        self.assertNotIn("ue:7:nome", botoes)

    def test_editar_dados_preserva_acoes(self):
        botoes = self._abrir_ficha("dados")
        self.assertTrue({"ue:7:nome", "ue:7:gerencia", "ue:7:matricula", "ue:7:orgao", "ug:7:f"} <= botoes)
        self.assertNotIn("ut:7:DIRPPO", botoes)

    def test_lista_de_usuarios_pareia_atalhos_de_gestao(self):
        with (patch.object(US, "ler_usuarios", return_value={"usuarios": {}}),
              patch.object(US, "ultima_atividade", return_value={}),
              patch.object(US.PEDIDOS, "copia", return_value={}),
              patch.object(US, "nivel_de", return_value="admin"),
              patch.object(N, "editar") as editar):
            US.cmd_usuarios(1)
        linhas = editar.call_args.kwargs["botoes"]["inline_keyboard"]
        self.assertEqual([[b["callback_data"] for b in linha] for linha in linhas],
                         [["uc:", "ub:0"], ["at:all:1", "uv:all:1"], ["aj:admin", "aj:inicio"]])

    def test_diario_junta_inicio_as_palavras_so_quando_sobram(self):
        dom = MN.D
        with (patch.object(dom, "modulo_dom") as modulo,
              patch.object(dom, "dom_foco", return_value=(None, [1])),
              patch.object(dom, "dom_situacao_hoje", return_value=""),
              patch.object(dom, "dom_palavras_de", return_value=[]),
              patch.object(dom, "dom_palavras_padrao", return_value=True),
              patch.object(dom, "destinatarios_dom", return_value=[]),
              patch.object(US, "ler_usuarios", return_value={"usuarios": {"42": {"dom_auto": True}}}),
              patch.object(US, "sem_caixa", return_value=False),
              patch.object(US, "nivel_de") as nivel,
              patch.object(N, "chat_atual", return_value=42),
              patch.object(N, "editar") as editar):
            modulo.return_value.rotulo_dia.return_value = "hoje"
            modulo.return_value.resumo_edicoes.return_value = "1 edição"
            for perfil, ultima in (("admin", [["dmp:lista", "aj:inicio"]]),
                                   ("servidor", [["dmp:lista", "dm:auto"], ["aj:inicio"]])):
                with self.subTest(nivel=perfil):
                    nivel.return_value = perfil
                    dom.dom_tela(1)
                    linhas = editar.call_args.kwargs["botoes"]["inline_keyboard"]
                    self.assertEqual([[b["callback_data"] for b in linha] for linha in linhas],
                                     [["dml:ler", "dmr:geral"], ["dm:ult", "dm:data"],
                                      ["dm:busca", "dm:pdf"], *ultima])

    def test_produzir_preserva_permissoes_da_peca_e_do_pacote(self):
        digitos = "26180000000011"
        with patch.object(N, "modulo_resumo"), patch.object(N, "identificacao_processo", return_value=digitos), \
                patch.object(RD.AN, "pasta_do_processo", return_value=None), \
                patch.object(RD.PN, "ler_modelos", return_value=[]), patch.object(N, "editar") as editar, \
                patch.object(US, "sem_caixa", return_value=False), patch.object(US, "nivel_de", return_value="servidor"), \
                patch.object(US, "tem_ferramenta") as ferramenta:
            for tem_licitacao in (True, False):
                ferramenta.return_value = tem_licitacao
                RD.menu_produzir(digitos, 1)
                botoes = editar.call_args.kwargs["botoes"]["inline_keyboard"]
                callbacks = {x["callback_data"] for linha in botoes for x in linha}
                self.assertIn(f"pp:{digitos}", callbacks)
                self.assertEqual(f"lp:{digitos}" in callbacks, tem_licitacao)
                self.assertEqual(botoes[-2][-1]["callback_data"], f"rd:{digitos}")
                if tem_licitacao:
                    self.assertEqual([b["callback_data"] for b in botoes[-3]], [f"pp:{digitos}", f"lp:{digitos}"])


class FluxosCadastroTests(unittest.TestCase):
    def setUp(self):
        self.usuario = {"nome": "Ana & Bia", "nivel": "servidor", "lotacao": "DIRPPO"}
        d = {"usuarios": {"7": self.usuario}}
        for objeto, metodos in (
            (N, {"chat_atual": DEFAULT, "ESPERAS": type(N.ESPERAS)(), "editar": DEFAULT, "enviar": DEFAULT}),
            (US, {"ler_usuarios": DEFAULT, "gravar_usuarios": DEFAULT, "_apagar_conversas": DEFAULT,
                  "ultima_atividade": DEFAULT, "pode_assinar": DEFAULT}),
        ):
            contexto = patch.multiple(objeto, **metodos)
            contexto.start()
            self.addCleanup(contexto.stop)
        N.chat_atual.return_value = 42
        US.ler_usuarios.return_value = d
        US.ultima_atividade.return_value = {}
        US.pode_assinar.return_value = False

    def test_edicoes_permanecem_no_submenu_com_aviso(self):
        for acao, valor, titulo, aviso in (
            ("un", "gerente", "Acesso e caixas", "Nível: Gerente"),
            ("ut", "GEREST", "Acesso e caixas", "Lotação: GEREST"),
            ("uy", "GERCON", "Acesso e caixas", "Caixa GERCON adicionada"),
            ("uy", "GERCON", "Acesso e caixas", "Caixa GERCON retirada"),
            ("ug", "f", "Editar dados", "Gênero: feminino"),
        ):
            with self.subTest(acao=acao, valor=valor, aviso=aviso):
                US.tratar_botao_admin(acao, f"7:{valor}", 1)
                texto = N.editar.call_args.args[1]
                self.assertTrue(texto.startswith(f"✅ {aviso}\n"))
                self.assertIn(f"<b>{titulo}</b>", texto)
                linhas = N.editar.call_args.kwargs["botoes"]["inline_keyboard"]
                self.assertEqual(linhas[-1][0]["callback_data"], "um:7")

    def test_suspender_so_depois_de_confirmar(self):
        US.tratar_botao_admin("uz", "7", 1)
        US.gravar_usuarios.assert_not_called()
        US._apagar_conversas.assert_not_called()
        N.enviar.assert_not_called()
        self.assertIn("Ana &amp; Bia", N.editar.call_args.args[1])
        confirmar, voltar = N.editar.call_args.kwargs["botoes"]["inline_keyboard"][0]
        self.assertEqual(voltar["callback_data"], "um:7")

        acao, resto = confirmar["callback_data"].split(":", 1)
        US.tratar_botao_admin(acao, resto, 1)
        self.assertTrue(self.usuario["suspenso"])
        US._apagar_conversas.assert_called_once()
        self.assertTrue(N.editar.call_args.args[1].startswith("🔒 Acesso de Ana &amp; Bia suspenso."))
        US.tratar_botao_admin(acao, resto, 1)
        self.assertTrue(self.usuario["suspenso"])
        US.gravar_usuarios.assert_called_once()

    def test_cancelar_edicao_volta_a_ficha_e_preserva_outro_chat(self):
        outra_espera = {"acao": "pergunta"}
        N.ESPERAS[43] = outra_espera
        US.tratar_botao_admin("ue", "7:nome", 1)
        cancelar = N.enviar.call_args.kwargs["botoes"]["inline_keyboard"][0][0]
        acao, resto = cancelar["callback_data"].split(":", 1)
        US.tratar_botao_admin(acao, resto, 2)
        self.assertEqual(N.ESPERAS, {43: outra_espera})
        self.assertIn("<b>Editar dados</b>", N.editar.call_args.args[1])
        US.gravar_usuarios.assert_not_called()

    def test_cancelar_numero_da_peca_volta_ao_cartao(self):
        digitos = "26180000000011"
        m = {"id": f"{digitos}_1_abcd", "tipo": "Análise Técnica"}
        RD.pedir_numero_peca(m)
        sem_numero, cancelar = N.enviar.call_args.kwargs["botoes"]["inline_keyboard"][0]
        self.assertEqual(sem_numero["callback_data"], f"pn:{m['id']}:orientacao")
        acao, resto = cancelar["callback_data"].split(":", 1)
        with patch.object(RO.CM, "enviar_cartao") as cartao:
            RO.PN.tratar_botao_novo(acao, resto, 1)
        self.assertNotIn(42, N.ESPERAS)
        cartao.assert_called_once_with(digitos, buscar_no_sei=False)
