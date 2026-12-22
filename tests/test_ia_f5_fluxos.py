"""Fluxos de gestão de IA da fase 5."""
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import sei_bot  # noqa: F401
from jasei import analise as AN, dom as D, nucleo as N, redacao as RD, rotinas as RT, roteador as RO
from jasei.ia import piloto

DIGITOS = "26180000000011"


class FluxosF5(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(vars(N.ATUAL)))

    def mock(self, alvo, nome, **opcoes):
        return self.enterContext(patch.object(alvo, nome, **opcoes))

    def test_domteste_exige_oferta_do_modelo_explicito(self):
        oferta = {"ok": True, "fabricante": "claude", "conta": "conta2", "id_cli": "opus"}
        chamada = self.mock(piloto, "chamada", side_effect=lambda *a, **k: nullcontext(oferta))
        executar = self.mock(D, "_dom_claude", return_value=(True, "resultado"))
        pedido = self.mock(AN, "usar_claude_pedido", return_value=nullcontext())
        self.assertEqual(D.dom_claude("leia", "parte", "opus", chat=1), (True, "resultado"))
        chamada.assert_called_once_with("dom", interativo=True, restricoes={"modelos": ["opus"]})
        pedido.assert_called_once_with({"slot": "conta2", "piloto": oferta})
        executar.assert_called_once_with("leia", "parte", "opus", None, chat=1, decisao_piloto=oferta)

        oferta = {"ok": False, "motivo": "catálogo sem modelo disponível"}
        executar.reset_mock()
        self.assertEqual(D.dom_claude("leia", "parte", "haiku", chat=1),
                         (False, "Sem oferta autorizada para o modelo haiku. catálogo sem modelo disponível"))
        executar.assert_not_called()

    def test_roteador_encaminha_o_modelo_de_domteste(self):
        self.mock(RO.US, "nivel_de", return_value="admin")
        self.mock(RO.US, "permitido", return_value=True)
        self.mock(RO.US, "precisa_aprovacao", return_value=False)
        self.mock(RO.MN, "garantir_teclado")
        self.mock(RO.MN, "cancelar_senha_assinatura")
        self.mock(RO.US, "tem_ferramenta", return_value=False)
        self.mock(N, "marcar_ultima_msg")
        self.mock(N, "registrar")
        self.mock(RT, "avisar_rotina_em_curso")
        chamar = self.mock(N, "em_thread")
        RO.tratar({"text": "/domteste haiku opus", "chat": {"id": 1, "type": "private"}})
        chamar.assert_called_once_with(D.dom_teste_modelos, ("haiku", "opus"))

    def test_botao_ao_restringe_ofertas_a_opus(self):
        ativa = self.mock(AN.CC, "ativo", return_value="conta3")
        tarefa = self.mock(AN, "tarefa_claude")
        self.mock(RO.US, "nivel_de", return_value="admin")
        self.mock(RO.US, "permitido", return_value=True)
        self.mock(RO.US, "pode_ver_processo", return_value=True)
        self.mock(RO.US, "precisa_aprovacao", return_value=False)
        self.mock(N, "api")
        self.mock(N, "registrar")
        self.mock(RT, "avisar_rotina_em_curso")
        self.mock(AN, "analise_minuciosa", new=AN.analise_minuciosa.__wrapped__)
        botao = {"id": "botao", "data": f"ao:{DIGITOS}", "message": {"chat": {"id": 1}}}
        RO.tratar_botao(botao)
        self.assertEqual(tarefa.call_args.kwargs["pedido_ia"], {"restricoes": {"modelos": ["opus"]}})
        ativa.assert_not_called()

    def test_medicao_sem_classificacao_independe_da_politica_de_modelo(self):
        pasta = Path(self.enterContext(tempfile.TemporaryDirectory()))
        N._gravar_json_atomico(pasta / "analise.json", {})
        N._gravar_json_atomico(pasta / "dados.json", {"especificacao": "Medição de obra"})
        self.mock(AN, "pasta_do_processo", return_value=pasta)
        self.mock(RD.sei_unidades, "ativa", return_value="GERAAM")
        medicao = self.mock(AN, "responder_medicao")
        RD.responder_automatico(DIGITOS, 4)
        medicao.assert_called_once_with(DIGITOS, 4)

    def test_predicados_de_elegibilidade_e_instrucao(self):
        self.mock(N, "BASE", new=Path(__file__).resolve().parents[1])
        self.mock(AN, "aviso_injecao", return_value="")
        self.mock(AN, "aviso_roteiro", return_value="")
        self.mock(AN, "instrucao_resposta", return_value="")
        self.mock(AN, "pasta_do_processo", return_value=None)
        self.mock(N.modulo_resumo(), "gerar_mapa")
        com_oferta = AN.instrucao_de("analisar-minucioso.md", DIGITOS, recorte=True, decisao_piloto={"id_cli": "sol"})
        sem_oferta = AN.instrucao_de("analisar-minucioso.md", DIGITOS, recorte=True)
        self.assertEqual(com_oferta, sem_oferta)



if __name__ == "__main__":
    unittest.main()
