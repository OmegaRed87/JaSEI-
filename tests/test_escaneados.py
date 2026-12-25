"""24/12/2026 (dono): páginas escaneadas lidas de dia, fora da varredura e sem atrapalhar pedidos e análises."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot  # noqa: F401
import sei_unidades
from jasei import analise as AN, nucleo as N, rotinas as RT

A = "26.18.000000001-1"


class Escaneados(unittest.TestCase):
    def trocar(self, alvo, nome, *args, **kwargs):
        return self.enterContext(patch.object(alvo, nome, *args, **kwargs))

    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.trocar(N, "BASE", base)
        self.trocar(sei_unidades, "BASE", base)
        self.trocar(N, "KILL", {"ativo": False})
        self.evento = self.trocar(N, "evento")
        self.rotina = self.trocar(RT, "ROTINA", {"em_curso": False})
        self.trocar(RT.CM, "unidades_coletadas", return_value=["GEREST"])
        self.trocar(RT, "_pode_ler_escaneados", return_value=True)
        self.guardar = self.trocar(AN, "guardar_para_a_noite")
        self.rodar = self.trocar(RT, "_rodar_escaneados")

    def ler(self, profundidade, *faltam):
        self.rodar.side_effect = [[{"numero": A, "paginas": 9, "profundidade": profundidade}], *faltam]
        RT.ler_escaneados()

    def test_continua_ate_acabar_e_refaz_so_a_geral(self):
        self.ler("completa", 4, 0)
        self.guardar.assert_called_once_with([A])
        self.guardar.reset_mock()
        self.ler("minuciosa", 0)
        self.guardar.assert_not_called()

    def test_sem_avanco_para_na_terceira_rodada(self):
        self.ler("completa", 9, 9, 9)
        self.guardar.assert_not_called()

    def test_nao_disputa_processo_com_uma_analise(self):
        with sei_unidades.usar("GEREST"):
            trava = RT.trava_processo(A)
        with trava:
            self.ler("completa")
        self.guardar.assert_not_called()

    def test_detalhada_pela_metade_fica_como_esta(self):
        with sei_unidades.usar("GEREST"):
            RT.EtapasMinuciosa.caminhos(A)[0].mkdir(parents=True)
        with patch.object(AN.etapas, "ler", return_value={"concluidos": {"doc/1": {}}}):
            self.ler("minuciosa")
        self.assertEqual(1, self.rodar.call_count)

    def test_para_quando_a_rotina_da_noite_comeca(self):
        self.rotina["em_curso"] = True
        self.ler("completa")
        self.rodar.assert_not_called()


if __name__ == "__main__":
    unittest.main()
