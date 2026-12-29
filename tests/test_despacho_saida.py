"""Despacho de saída após a criação de uma peça da GEREST."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

from jasei import redacao as RD, sei_chrome as SC


class TestDespachoSaida(unittest.TestCase):
    digitos = "26180000000001"
    mid_origem = f"{digitos}_1"

    def setUp(self):
        self.pasta = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(RD, "pasta_minutas", return_value=self.pasta))
        self.enterContext(patch.object(RD.US, "pode_ver_processo", return_value=True))
        self.enterContext(patch.object(RD.N, "chat_atual", return_value=RD.N.CHAT_ID))
        self.enterContext(patch.object(SC.N, "Painel"))
        self.enterContext(patch.object(SC.N, "tarefa", Mock(ocupar=Mock(return_value=True))))
        self.enterContext(patch.object(SC.N, "identificacao_processo", return_value="Processo fictício"))
        self.enterContext(patch.object(SC.US, "pode_assinar", return_value=True))
        self.enterContext(patch.object(SC.CM, "_filtrar", side_effect=lambda linhas: {"inline_keyboard": linhas}))
        self.coletar = self.enterContext(patch.object(SC, "coletar_processo", return_value=0))
        self.enterContext(patch.object(SC.DC, "sei_docs", return_value={"achados": [{"ordem": 4, "numsei": "12345843"}]}))
        self.orientar = self.enterContext(patch.object(RD, "pedir_orientacao"))
        self.pedir_numero = self.enterContext(patch.object(RD, "pedir_numero_peca"))
        self.chamadas = Mock()
        self.enterContext(patch.object(SC.N, "enviar", self.chamadas.enviar))
        self.enterContext(patch.object(SC.N, "em_thread", self.chamadas.em_thread))
        self.enterContext(patch.object(RD, "processar_minuta", self.chamadas.processar))

    def criar_origem(self, modelo_id, **campos):
        RD.gravar_minuta({"id": self.mid_origem, "numero": self.digitos, "status": "no_sei",
                         "modelo_id": modelo_id, "numero_sei": "12345843", **campos})

    def reler_processo(self):
        SC.depois_de_criar.__wrapped__(self.digitos, self.mid_origem)

    def abrir_despacho(self):
        self.reler_processo()
        self.chamadas.em_thread.assert_called_once_with(SC.RT.depois_da_tarefa, RD.abrir_despacho_de_saida,
                                                        self.digitos, self.mid_origem)
        cartao, thread = self.chamadas.mock_calls[:2]
        self.assertEqual((cartao[0], thread[0]), ("enviar", "em_thread"))
        acoes = [b["callback_data"] for linha in cartao.kwargs["botoes"]["inline_keyboard"] for b in linha]
        self.assertIn(f"dl:{self.digitos}:4", acoes)
        self.assertIn(f"sg:{self.digitos}:12345843", acoes)

        RD.abrir_despacho_de_saida(self.digitos, self.mid_origem)
        origem = RD.ler_minuta(self.mid_origem)
        mid = origem["despacho_saida"]
        self.assertEqual(self.chamadas.mock_calls[-2:], [
            call.enviar("📤 Preparo agora o despacho de saída à SUPOSI."),
            call.processar(mid, "Despacho de saída", depois=RD.responder_depois_de_redigir),
        ])
        self.orientar.assert_not_called()
        self.pedir_numero.assert_not_called()
        m = RD.ler_minuta(mid)
        self.assertTrue(m["automatica"])
        self.assertFalse(m.get("escolher_tipo"))
        self.assertEqual(m["tipo_sei"], "Despacho")
        return m

    def test_correcoes_abrem_despacho_com_referencia_da_at(self):
        self.criar_origem("at_correcoes", numero_peca="120/2026", documento_sei="Análise Técnica 120/2026")
        m = self.abrir_despacho()
        self.assertEqual(m["modelo_id"], "desp_corr")
        self.assertEqual(Path(m["modelo"]).name, "despacho_correcoes.txt")
        self.assertIn("Análise Técnica 120/2026 (SEI 12345843)", m["pedido_usuario"])
        self.assertIn("[CONFERIR: e-mail do interessado]", m["pedido_usuario"])

    def test_termo_abre_despacho_de_aprovacao(self):
        self.criar_origem("termo", documento_sei="Termo 12345843")
        m = self.abrir_despacho()
        self.assertEqual(m["modelo_id"], "desp_aprovacao")
        self.assertEqual(m["tipo"], "Despacho · envio da aprovação")
        self.assertEqual(Path(m["modelo"]).name, "despacho_aprovacao.txt")
        self.assertTrue(Path(m["modelo"]).is_file())
        for trecho in ("Termo de Aprovação de Projeto (SEI 12345843)", "Termo 12345843",
                       "Projeto ... - Assinado", "Análise Técnica mais recente"):
            self.assertIn(trecho, m["pedido_usuario"])

    def test_outro_modelo_ou_erro_na_releitura_nao_abrem_despacho(self):
        for modelo_id, codigo in (("desp_mov", 0), ("desp_mov", 1), ("termo", 1)):
            with self.subTest(modelo_id=modelo_id, codigo=codigo):
                self.criar_origem(modelo_id)
                self.coletar.return_value = codigo
                self.reler_processo()
                self.chamadas.em_thread.assert_not_called()
                self.chamadas.processar.assert_not_called()
                self.assertNotIn("despacho_saida", RD.ler_minuta(self.mid_origem))

    def test_reprovacao_abre_despacho_mesmo_sem_reler_o_processo(self):
        for codigo, vaga in ((1, True), (0, False)):
            with self.subTest(codigo=codigo, vaga=vaga):
                self.chamadas.reset_mock()
                self.criar_origem("at_correcoes")
                self.coletar.return_value = codigo
                SC.N.tarefa.ocupar.return_value = vaga
                self.reler_processo()
                self.chamadas.em_thread.assert_called_once_with(
                    SC.RT.depois_da_tarefa, RD.abrir_despacho_de_saida, self.digitos, self.mid_origem)

    def test_reprovacao_abre_despacho_quando_a_releitura_quebra(self):
        self.criar_origem("at_correcoes")
        self.coletar.side_effect = RuntimeError("SEI fora")
        with self.assertRaises(RuntimeError):
            self.reler_processo()
        self.chamadas.em_thread.assert_called_once_with(
            SC.RT.depois_da_tarefa, RD.abrir_despacho_de_saida, self.digitos, self.mid_origem)

    def test_ressalva_avisa_e_nao_conforme_ou_numero_errado_seguram(self):
        self.criar_origem("at_correcoes", numero_peca="124/2026")
        m = self.abrir_despacho()
        (self.pasta / "dados.json").write_text('{"numero":"26180000000001","restrito":true}', encoding="utf-8")
        tipos = self.pasta / "tipos.json"
        tipos.write_text('{"tipos": ["Despacho"]}', encoding="utf-8")
        for situacao, texto, cria in (("com ressalvas", "AT 124/2026 (12345843)", True),
                                      ("não conforme", "AT 124/2026 (12345843)", False),
                                      ("sem avaliar", "AT 124/2026 (12345843)", False),
                                      ("com ressalvas", "AT 124/2026 (123458430)", False)):
            with self.subTest(situacao=situacao, texto=texto), patch.object(RD, "mostrar_minuta"), \
                    patch.object(RD.AN, "pasta_do_processo", return_value=self.pasta), \
                    patch.object(RD, "ARQ_TIPOS_DOCUMENTO", tipos):
                self.chamadas.reset_mock()
                minuta = {**m, "texto": texto, "conformidade_seinfra": {
                    "situacao": "com ressalvas", "itens": [{"criterio": "Dados", "situacao": situacao}]}}
                RD.MI.avaliar(minuta)
                RD.gravar_minuta(minuta)
                RD.responder_depois_de_redigir(m["id"])
                self.assertEqual(self.chamadas.em_thread.called, cria)
                self.assertIn("Há ressalvas" if cria else "Não criei sozinho", self.chamadas.enviar.call_args.args[0])

    def test_mesma_origem_abre_um_so_despacho(self):
        self.criar_origem("at_correcoes", numero_peca="120/2026")
        m = self.abrir_despacho()
        self.reler_processo()
        RD.abrir_despacho_de_saida(self.digitos, self.mid_origem)
        self.chamadas.em_thread.assert_called_once()
        self.chamadas.processar.assert_called_once()
        self.assertEqual(RD.ler_minuta(self.mid_origem)["despacho_saida"], m["id"])
        self.assertCountEqual(self.pasta.glob("*.json"), [RD.caminho_minuta(x) for x in (self.mid_origem, m["id"])])

    def test_falha_ao_vincular_despacho_permite_nova_tentativa(self):
        self.criar_origem("at_correcoes")
        gravar = RD.gravar_minuta

        def falhar_ao_vincular(m):
            if m.get("despacho_saida"):
                raise OSError("Falha simulada ao gravar a origem")
            gravar(m)

        with patch.object(RD, "gravar_minuta", side_effect=falhar_ao_vincular), self.assertRaises(OSError):
            RD.abrir_despacho_de_saida(self.digitos, self.mid_origem)

        self.chamadas.processar.assert_not_called()
        self.assertCountEqual(self.pasta.glob("*.json"), [RD.caminho_minuta(self.mid_origem)])
        self.abrir_despacho()

    def test_redacao_pronta_cria_automaticamente_ou_pede_conferencia(self):
        self.criar_origem("termo")
        m = self.abrir_despacho()
        (self.pasta / "dados.json").write_text('{"numero":"26180000000001","restrito":false}', encoding="utf-8")
        tipos = self.pasta / "tipos.json"
        tipos.write_text('{"tipos": ["Despacho"]}', encoding="utf-8")
        for texto in ("Ao interessado ([CONFERIR: e-mail do interessado]).", "Ao interessado (teste@example.invalid), o Termo (12345843)."):
            with self.subTest(texto=texto), patch.object(RD, "mostrar_minuta") as mostrar, \
                    patch.object(RD.AN, "pasta_do_processo", return_value=self.pasta), \
                    patch.object(RD, "ARQ_TIPOS_DOCUMENTO", tipos):
                self.chamadas.reset_mock()
                minuta = {**m, "texto": texto, "conformidade_seinfra": {
                    "situacao": "conforme", "itens": [{"criterio": "Dados", "situacao": "conforme"}]}}
                RD.MI.avaliar(minuta)
                RD.gravar_minuta(minuta)

                RD.responder_depois_de_redigir(m["id"])

                mostrar.assert_called_once_with(m["id"])
                if "[CONFERIR:" in texto:
                    self.chamadas.em_thread.assert_not_called()
                    self.assertIn("itens marcados para conferir", self.chamadas.enviar.call_args.args[0])
                else:
                    self.chamadas.em_thread.assert_called_once_with(RD.RT.depois_da_tarefa, RD.preparar_no_sei,
                                                                    "criar", self.digitos, m["id"],
                                                                    RD.ler_minuta(m["id"])["confirmacao_criar"]["token"])
                    self.assertEqual(RD.ler_minuta(m["id"])["status"], "aprovada")
