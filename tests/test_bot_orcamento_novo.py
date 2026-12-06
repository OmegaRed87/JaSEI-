"""Entradas do robô para Orçar recapeamento, Preços de projetos e Abrir composição (GERCON).
Os módulos de conta são substituídos por dublês: aqui só se confere o formulário, as respostas e a permissão."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_composicoes
import sei_projetos_preco
import sei_recape
import sei_tabelas
import sei_unidades as U


class Base(unittest.TestCase):
    def setUp(self):
        self.msgs, self.arquivos = [], []
        self.ctx = [U.usar("GERCON"),
                    patch.object(sei_bot.N, "enviar", side_effect=lambda t, **k: self.msgs.append((t, k))),
                    patch.object(sei_bot.N, "editar", side_effect=lambda mid, t, **k: self.msgs.append((t, k))),
                    patch.object(sei_bot.N, "enviar_arquivo",
                                 side_effect=lambda c, legenda="": self.arquivos.append(Path(c))),
                    patch.object(sei_bot.N, "registrar"),
                    patch.object(sei_bot.N, "em_thread", side_effect=lambda f, *a, _entregar_tarefa=False, **k: f(*a, **k))]
        for c in self.ctx:
            c.__enter__()
        sei_bot.N.ESPERAS.pop(sei_bot.N.chat_atual(), None)

    def tearDown(self):
        for c in reversed(self.ctx):
            c.__exit__(None, None, None)
        sei_bot.N.ESPERAS.pop(sei_bot.N.chat_atual(), None)

    def texto(self):
        return "\n".join(t for t, _ in self.msgs)

    def espera(self):
        return (sei_bot.N.ESPERAS.get(sei_bot.N.chat_atual()) or {}).get("acao")


class TestFormularioRecape(unittest.TestCase):
    def test_valido(self):
        d, erros = sei_bot.G.ler_form_recape("área: 1.500,5\nsolução: fresagem e recape\ndata-base: 08/2026\n"
                                           "regime: desonerado\nEspessura da fresagem: 4\n"
                                           "Distância até a jazida: 12,5")
        self.assertEqual(erros, [])
        self.assertEqual((d["area_m2"], d["solucao"], d["mes"], d["regime"]),
                         (1500.5, "fresagem_recape", "2026-08", "desonerado"))
        self.assertEqual(d["premissas"], {"fresagem_cm": 4.0, "dt_jazida_km": 12.5})

    def test_padroes(self):
        d, erros = sei_bot.G.ler_form_recape("area: 300\nsolucao: lama\ndata-base:")
        self.assertEqual(erros, [])
        self.assertEqual((d["solucao"], d["mes"], d["regime"], d["premissas"]), ("lama", None, "onerado", {}))

    def test_campo_faltando(self):
        _, erros = sei_bot.G.ler_form_recape("solução: micro")
        self.assertEqual(len(erros), 1)
        self.assertIn("área", erros[0])
        _, erros = sei_bot.G.ler_form_recape("área: 10")
        self.assertIn("solução", erros[0])

    def test_campo_invalido(self):
        _, erros = sei_bot.G.ler_form_recape("área: abc\nsolução: asfalto\ndata-base: 13/2026\nregime: x\n"
                                           "Espessura da fresagem: -2\nnada: 1")
        for trecho in ("área", "solução", "data-base", "regime", "fresagem", "nada"):
            self.assertTrue(any(trecho in e for e in erros), trecho)
        self.assertTrue(any("MM/AAAA" in e for e in erros))
        self.assertTrue(any("reconstrução" in e for e in erros))


class TestNumeros(unittest.TestCase):
    def test_milhar_e_decimal(self):
        n = sei_bot.G._numero_br
        self.assertEqual([n("1.500"), n("1.250.000"), n("1500"), n("1.500,5"), n("12,5")],
                         [1500.0, 1250000.0, 1500.0, 1500.5, 12.5])

    def test_recusados(self):
        for t in ("1.5", "1.50", "1_000", "1e3", "0", "-3", "abc", "1.5.5", "1,5,5", "1.5000"):
            self.assertIsNone(sei_bot.G._numero_br(t), t)

    def test_area_com_ponto_decimal_pede_virgula(self):
        _, erros = sei_bot.G.ler_form_recape("área: 1.5\nsolução: lama")
        self.assertIn("vírgula", erros[0])
        d, erros = sei_bot.G.ler_form_recape("área: 1.500\nsolução: lama")
        self.assertEqual((d["area_m2"], erros), (1500.0, []))


class TestLinhasPesquisa(unittest.TestCase):
    def test_linha_valida_e_prefixo_da_fonte(self):
        it, erro = sei_bot.G.ler_linha_pesquisa(
            "Projeto geométrico | km | 3 | SUDECAP 62.03.01 | goinfra_projetos 45831")
        self.assertIsNone(erro)
        self.assertEqual((it["servico"], it["unidade"], it["quantidade"]), ("Projeto geométrico", "km", 3.0))
        self.assertEqual(it["refs"], [("SUDECAP_CONSULTORIA", "62.03.01"), ("GOINFRA_PROJETOS", "45831")])

    def test_linha_com_erro(self):
        for linha in ("só o nome", "x | km | 1.5 | SUDECAP 1",
                      "x | km | zero | SUDECAP 1", "x | km | 2 | PLANETA 1", "x | km | 2 | UNIDADE 1"):
            self.assertIsNotNone(sei_bot.G.ler_linha_pesquisa(linha)[1], linha)


class TestFontesAmbiguas(unittest.TestCase):
    def test_ambigua_lista_as_chaves(self):
        _, erro = sei_bot.G.ler_linha_pesquisa("x | km | 2 | UNIDADE 1")
        self.assertIn("UNIDADE_R0_CIVIL", erro)
        self.assertIn("ambígua", erro)

    def test_fonte_repetida(self):
        _, erro = sei_bot.G.ler_linha_pesquisa("x | km | 2 | SUDECAP 1 | SUDECAP_CONSULTORIA 2")
        self.assertIn("mais de uma vez", erro)


class TestPedidoComposicao(unittest.TestCase):
    def test_pedidos(self):
        ler = lambda t: sei_bot.G.ler_pedido_composicao(t)[0]
        self.assertEqual(ler("SINAPI 92824 desonerado"), ("SINAPI", "92824", "desonerado", None, None))
        self.assertEqual(ler("sicro 4011463 09/2026"), ("SICRO", "4011463", "onerado", "2026-09", None))
        self.assertEqual(ler("SEINFRA 20-005 onerado"), ("SEINFRA", "20-005", "onerado", None, "SINAPI"))
        self.assertEqual(ler("SEINFRA 20-005 desonerado goinfra 08/2026"),
                         ("SEINFRA", "20-005", "desonerado", "2026-08", "GOINFRA"))

    def test_pedido_invalido(self):
        for t in ("SINAPI", "TCU 123", "SINAPI 1 xx", "SICRO 1 GOINFRA"):
            self.assertIsNotNone(sei_bot.G.ler_pedido_composicao(t)[1], t)


class TestRecape(Base):
    RES = {"titulo": "x"}

    def test_botao_pede_o_formulario(self):
        sei_bot.G.tratar_botao_orcar("op", "rec", 1)
        self.assertEqual(self.espera(), "orc_recape")
        self.assertIn("área:", self.texto())

    def test_resposta_e_planilha(self):
        visto = {}

        def orcar(area, sol, mes, regime, **p):
            visto.update(area=area, sol=sol, mes=mes, regime=regime, p=p)
            return self.RES

        def planilha(res, destino):
            Path(destino).write_bytes(b"x")
            return destino

        with patch.object(sei_tabelas, "meses_no_indice", return_value=["2026-05", "2026-08"]), \
                patch.object(sei_recape, "orcar", side_effect=orcar), \
                patch.object(sei_recape, "texto", return_value="RESUMO"), \
                patch.object(sei_recape, "planilha", side_effect=planilha):
            self.assertTrue(sei_bot.G.responder_orcamento_novo(
                "orc_recape", "área: 100\nsolução: micro\nDistância até a jazida (km): 9"))
        self.assertEqual((visto["area"], visto["sol"], visto["mes"], visto["regime"]),
                         (100.0, "micro", "2026-08", "onerado"))
        self.assertEqual(visto["p"], {"dt_jazida_km": 9.0})
        self.assertIn("RESUMO", self.texto())
        self.assertEqual(len(self.arquivos), 1)

    def test_erro_no_formulario_mantem_o_texto(self):
        sei_bot.G.responder_orcamento_novo("orc_recape", "área: abc\nsolução: lama")
        self.assertEqual(self.espera(), "orc_recape")          # continua esperando
        self.assertIn("área: abc", self.texto())               # o que foi digitado volta
        self.assertEqual(self.arquivos, [])

    def test_erro_do_modulo_vira_mensagem_simples(self):
        with patch.object(sei_tabelas, "meses_no_indice", return_value=["2026-08"]), \
                patch.object(sei_recape, "orcar", side_effect=RuntimeError("boom")):
            sei_bot.G.responder_orcamento_novo("orc_recape", "área: 100\nsolução: lama")
        self.assertIn("Não consegui", self.texto())
        self.assertNotIn("Traceback", self.texto())

    def test_sem_tabela_no_robo(self):
        with patch.object(sei_tabelas, "meses_no_indice", return_value=[]):
            sei_bot.G.responder_orcamento_novo("orc_recape", "área: 100\nsolução: lama")
        self.assertIn("tabela", self.texto())


class TestPrecosProjetos(Base):
    ITENS = [{"fonte": "SUDECAP_CONSULTORIA", "codigo": f"62.0{i}", "descricao": "PROJETO GEOMETRICO", "unidade": "KM",
              "preco": 10.0 + i, "data_base": "2026-07", "rascunho": False} for i in range(10)] + [
        {"fonte": "UNIDADE_R1_INFRA", "codigo": "166", "descricao": "PROJETO", "unidade": "M2", "preco": 5.0,
         "data_base": "2024", "rascunho": True}]

    def test_busca_limita_por_fonte_e_avisa(self):
        with patch.object(sei_projetos_preco, "buscar", return_value=self.ITENS):
            sei_bot.G.responder_orcamento_novo("orc_preco_busca", "projeto geométrico")
        t = self.texto()
        self.assertIn("62.00", t)
        self.assertNotIn("62.09", t)
        self.assertIn("mais 2", t)
        self.assertIn("rascunho", t)
        self.assertIn("Belo Horizonte", t)

    def test_busca_sem_resultado(self):
        with patch.object(sei_projetos_preco, "buscar", return_value=[]):
            sei_bot.G.responder_orcamento_novo("orc_preco_busca", "xyz")
        self.assertIn("Não achei", self.texto())

    def test_pesquisa_monta_texto_e_planilha(self):
        capt = {}

        def pesquisa(itens):
            capt["itens"] = itens
            return {"linhas": [], "total": 0, "alertas": []}

        def planilha(res, destino):
            Path(destino).write_bytes(b"x")
            return destino

        with patch.object(sei_projetos_preco, "carregar", return_value={"itens": self.ITENS}), \
                patch.object(sei_projetos_preco, "pesquisa", side_effect=pesquisa), \
                patch.object(sei_projetos_preco, "texto", return_value="PESQUISA"), \
                patch.object(sei_projetos_preco, "planilha", side_effect=planilha):
            sei_bot.G.responder_orcamento_novo("orc_preco_pesq", "Projeto | km | 2 | SUDECAP 62.01 | UNIDADE_R1 166")
        self.assertEqual(capt["itens"][0]["precos"],
                         {"SUDECAP_CONSULTORIA": ("62.01", 11.0), "UNIDADE_R1_INFRA": ("166", 5.0)})
        self.assertIn("PESQUISA", self.texto())
        self.assertEqual(len(self.arquivos), 1)

    def test_pesquisa_sem_indice_de_projetos(self):
        with patch.object(sei_projetos_preco, "carregar", return_value=None):
            sei_bot.G.responder_orcamento_novo("orc_preco_pesq", "Projeto | km | 2 | SUDECAP 62.01")
        self.assertIn("ainda não foi montado", self.texto())
        self.assertNotIn("não achei o código", self.texto())

    def test_pesquisa_codigo_inexistente_ou_linha_ruim(self):
        with patch.object(sei_projetos_preco, "carregar", return_value={"itens": self.ITENS}):
            sei_bot.G.responder_orcamento_novo("orc_preco_pesq", "Projeto | km | 2 | SUDECAP 99.99")
        self.assertEqual(self.espera(), "orc_preco_pesq")
        self.assertIn("99.99", self.texto())
        self.assertEqual(self.arquivos, [])


class DubleComposicoes:
    """Mesma assinatura de sei_composicoes depois da integração: abrir(fonte, mes, codigo, regime, base=None)."""
    FONTES = ("SINAPI", "SICRO", "GOINFRA", "SEINFRA")

    def __init__(self, existentes=None, meses=None):
        self.chamadas, self.existentes, self._meses = [], existentes if existentes is not None else True, meses or {}

    def abrir(self, fonte, mes, codigo, regime, base=None):
        if fonte not in self.FONTES:
            raise ValueError(fonte)
        self.chamadas.append((fonte, mes, codigo, regime, base, U.ativa()))
        return {"codigo": codigo} if self.existentes else None

    def meses(self, fonte):
        return self._meses.get(fonte, [])

    def texto(self, comp):
        return "COMPOSICAO"


class TestComposicao(Base):
    def rodar(self, texto, duble):
        with patch.multiple(sei_composicoes, create=True, abrir=duble.abrir, texto=duble.texto, meses=duble.meses):
            sei_bot.G.responder_orcamento_novo("orc_comp", texto)

    def test_abre_com_o_mes_mais_novo_do_indice_de_composicoes(self):
        d = DubleComposicoes(meses={"SINAPI": ["2026-07", "2026-08"]})
        self.rodar("SINAPI 92824 desonerado", d)
        self.assertEqual(d.chamadas, [("SINAPI", "2026-08", "92824", "desonerado", None, "GERCON")])
        self.assertIn("COMPOSICAO", self.texto())

    def test_seinfra_leva_a_base_e_diz_qual(self):
        d = DubleComposicoes(meses={"SEINFRA": ["2026-08"]})
        self.rodar("SEINFRA 20-005 onerado GOINFRA", d)
        self.assertEqual(d.chamadas[0][:5], ("SEINFRA", "2026-08", "20-005", "onerado", "GOINFRA"))
        self.rodar("SEINFRA 20-005", d)
        self.assertEqual(d.chamadas[1][4], "SINAPI")
        self.assertIn("base SINAPI", self.texto())

    def test_goinfra_com_mes_informado(self):
        d = DubleComposicoes()
        self.rodar("GOINFRA 41811 10/2024", d)
        self.assertEqual(d.chamadas[0][:5], ("GOINFRA", "2024-10", "41811", "onerado", None))

    def test_nao_existe(self):
        self.rodar("SICRO 1 09/2026", DubleComposicoes(existentes=False))
        self.assertIn("Não achei", self.texto())

    def test_sem_indice_de_composicoes_nao_usa_o_de_precos(self):
        d = DubleComposicoes()
        with patch.object(sei_tabelas, "meses_no_indice", return_value=["2026-09"]):
            self.rodar("SINAPI 92824", d)
        self.assertEqual(d.chamadas, [])
        self.assertIn("atualização da noite", self.texto())

    def test_sem_itens_e_sem_total_mostra_so_o_aviso(self):
        d = DubleComposicoes(meses={"SEINFRA": ["2026-08"]})
        vazio = {"codigo": "20-005", "itens": [], "total": None, "alertas": ["tabela SEINFRA ainda não indexada"]}
        d.abrir = lambda *a, **k: vazio
        self.rodar("SEINFRA 20-005", d)
        self.assertIn("tabela SEINFRA ainda não indexada", self.texto())
        self.assertNotIn("COMPOSICAO", self.texto())

    def test_pedido_invalido_continua_esperando(self):
        sei_bot.G.responder_orcamento_novo("orc_comp", "TCU 1")
        self.assertEqual(self.espera(), "orc_comp")

    def test_erro_do_modulo(self):
        with patch.object(sei_composicoes, "abrir", side_effect=RuntimeError("boom"), create=True), \
                patch.object(sei_composicoes, "meses", return_value=["2026-09"], create=True):
            sei_bot.G.responder_orcamento_novo("orc_comp", "SICRO 4011463")
        self.assertIn("Não consegui", self.texto())

    def test_texto_chega_com_outra_caixa_ativa_e_roda_na_gercon(self):
        d = DubleComposicoes(meses={"SICRO": ["2026-09"]})
        sei_bot.G.tratar_botao_orcar("op", "cmp", 1)
        self.assertEqual(sei_bot.N.ESPERAS[sei_bot.N.chat_atual()]["unidade"], "GERCON")
        with U.usar("GEREST"), patch.multiple(sei_composicoes, create=True, abrir=d.abrir, texto=d.texto,
                                              meses=d.meses):
            self.assertTrue(sei_bot.MN.responder_pergunta("SICRO 4011463"))
        self.assertEqual(d.chamadas[0][5], "GERCON")


class TestMenuEPermissao(Base):
    def test_botoes_so_na_gercon_e_so_para_quem_trabalha(self):
        for cb in ("op:rec", "op:prc", "op:cmp"):
            self.assertFalse(sei_bot.US.permitido("observador", botao=cb))
            self.assertTrue(sei_bot.US.permitido("servidor", botao=cb))
        digitos = "26180000000011"
        menu = f"op:menu:{digitos}"
        acoes = {f"op:ini:{digitos}", "op:rec", "op:prc", "op:cmp"}

        def callbacks(teclado):
            return {x["callback_data"] for linha in teclado["inline_keyboard"] for x in linha}

        with patch.object(sei_bot.US, "nivel_de", return_value="servidor"):
            mais = callbacks(sei_bot.CM.botoes_mais_acoes(digitos, False))
            self.assertIn(menu, mais)
            self.assertFalse(acoes & mais)
            submenu = callbacks(sei_bot.CM.teclado_orcamento(digitos))
            self.assertEqual(submenu, acoes | {f"pm:{digitos}", "aj:inicio"})
        with U.usar("GEREST"), patch.object(sei_bot.US, "nivel_de", return_value="servidor"):
            self.assertNotIn(menu, callbacks(sei_bot.CM.botoes_mais_acoes(digitos, False)))
        self.assertFalse(sei_bot.US.permitido("observador", botao=menu))

    def test_orcamento_abre_o_submenu_pelo_callback(self):
        digitos = "26180000000011"
        mensagem = {"chat": {"id": sei_bot.N.chat_atual()}, "message_id": 8}
        with patch.object(sei_bot.N, "api"), patch.object(sei_bot.N, "ATUAL", type(sei_bot.N.ATUAL)()), \
                patch.object(sei_bot.RT, "avisar_rotina_em_curso"), \
                patch.object(sei_bot.US, "pode_ver_processo", return_value=True), \
                patch.object(sei_bot.CM, "trocar_botoes") as trocar:
            sei_bot.RO.tratar_botao({"id": "1", "data": f"op:menu:{digitos}", "message": mensagem})
        trocar.assert_called_once_with(8, sei_bot.CM.teclado_orcamento(digitos))

    def test_cancelar_orcamento_volta_ao_cartao(self):
        digitos = "26180000000011"
        mensagem = {"chat": {"id": sei_bot.N.chat_atual()}, "message_id": 8,
                    "reply_markup": sei_bot.CM.teclado_orcamento(digitos)}
        with patch.object(sei_bot.N, "api"), patch.object(sei_bot.N, "ATUAL", type(sei_bot.N.ATUAL)()), \
                patch.object(sei_bot.RT, "avisar_rotina_em_curso"), \
                patch.object(sei_bot.US, "pode_ver_processo", return_value=True), \
                patch.object(sei_bot.CM, "enviar_cartao") as cartao:
            for dado in ("op:rec", "op:prc", "op:cmp", f"op:inf:{digitos}"):
                with self.subTest(dado=dado):
                    sei_bot.RO.tratar_botao({"id": "1", "data": dado, "message": mensagem})
                    self.assertIsNotNone(self.espera())
                    cancelar = self.msgs[-1][1]["botoes"]["inline_keyboard"][0][0]
                    self.assertEqual(cancelar["text"], "✖️ Cancelar")
                    sei_bot.RO.tratar_botao({"id": "2", "data": cancelar["callback_data"], "message": mensagem})
                    self.assertIsNone(self.espera())
                    cartao.assert_called_with(digitos, buscar_no_sei=False)
                    cartao.reset_mock()

    def test_fora_da_gercon_nao_abre(self):
        with U.usar("GEREST"):
            sei_bot.G.tratar_botao_orcar("op", "rec", 1)
        self.assertIsNone(self.espera())
        self.assertIn("GERCON", self.texto())

    def test_botoes_abrem_as_esperas(self):
        for sub, acao in (("prc", "orc_preco_busca"), ("cmp", "orc_comp")):
            sei_bot.G.tratar_botao_orcar("op", sub, 1)
            self.assertEqual(self.espera(), acao)


if __name__ == "__main__":
    unittest.main()
