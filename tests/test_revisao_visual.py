import re
import unittest
from unittest.mock import patch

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
        self.assertEqual(MN.MENUS["admin"][1][-2], [N.b("🛑 Parar TUDO", "ks:pedir")])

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
