"""12/12 (dono): o histórico do carrossel nunca gravava o uso "depois" (era o cache de antes), e a previsão de
custo ficava na semente (15 % da semana para um processo grande, contra ~1 % real)."""
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from jasei.ia import piloto


class MedirDepoisTests(unittest.TestCase):
    def test_le_a_conta_depois_da_chamada_e_grava_o_consumo(self):
        inicio = datetime.now() - timedelta(minutes=3)
        d = {"resultado": "ok", "conta": "codex", "modelo": "astra63", "id_cli": "gpt-6.3-astra",
             "tarefa": "analise", "fabricante": "codex", "_chave_cota": ("codex", "codex", ""),
             "_inicio": inicio, "_antes": {"janela": 0.10, "semana": 0.05, "lido_em": inicio}}
        lido = []

        def sonda(fab, conta, gu):
            lido.append((fab, conta, gu, datetime.now()))

        def medir(_d, agora=None):
            return {"janela": 0.18, "semana": 0.06, "valida": True, "lido_em": lido[-1][3] if lido else inicio}

        with (patch.object(piloto, "MEDIR_DEPOIS_NOS_TESTES", True),
              patch.object(piloto, "_renovar_sonda", side_effect=sonda),
              patch.object(piloto, "_medir", side_effect=medir),
              patch.object(piloto.historico, "registrar") as registrar,
              patch.object(piloto, "liberar")):
            piloto.encerrar_tentativa(d, "ok")
        self.assertEqual([x[:3] for x in lido], [("codex", "codex", "")])
        evento = registrar.call_args.args[0]
        self.assertEqual(evento["depois"], {"janela": 0.18, "semana": 0.06})
        self.assertEqual(evento["antes"], {"janela": 0.10, "semana": 0.05})

    def test_erro_nao_paga_a_sonda(self):
        d = {"resultado": "erro", "conta": "codex", "_chave_cota": ("codex", "codex", "")}
        with patch.object(piloto, "MEDIR_DEPOIS_NOS_TESTES", True), patch.object(piloto, "_renovar_sonda") as sonda:
            piloto._ler_depois(d)
        sonda.assert_not_called()

    def test_sem_a_chave_nos_testes_nao_chama_o_cli(self):
        d = {"resultado": "ok", "conta": "conta1", "_chave_cota": ("claude", "conta1", "")}
        with patch.object(piloto, "_renovar_sonda") as sonda:
            piloto._ler_depois(d)
        sonda.assert_not_called()


if __name__ == "__main__":
    unittest.main()
