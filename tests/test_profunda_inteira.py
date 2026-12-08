"""2026-12-08.5 (dono): profunda vai até o processo inteiro sozinha; teto de tempo cresce com os arquivos."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot

AN = sei_bot.AN


class TetoPorArquivosTests(unittest.TestCase):
    def _pasta(self, n):
        d = Path(tempfile.mkdtemp())
        (d / "documentos").mkdir()
        for i in range(n):
            (d / "documentos" / f"{i:04d}.png").touch()
        return d

    def test_minimo_fixo_em_processo_pequeno(self):
        self.assertEqual(AN.teto_profunda_min(self._pasta(5)), sei_bot.N.TIMEOUT_PROFUNDA_MIN)

    def test_cresce_com_os_arquivos_ate_o_maximo(self):
        self.assertEqual(AN.teto_profunda_min(self._pasta(1208)), 1208 * 10 // 60)
        self.assertEqual(AN.teto_profunda_min(self._pasta(3000)), AN.TETO_PROFUNDA_MAX_MIN)

    def test_sem_pasta_documentos(self):
        self.assertEqual(AN.teto_profunda_min(Path("/nao/existe")), sei_bot.N.TIMEOUT_PROFUNDA_MIN)


class EncadeamentoTests(unittest.TestCase):
    def _rodar(self, resultados, estados, pendentes=None):
        chamadas = []
        pendentes = list(pendentes or [[str(i) for i in range(9 - n)] for n in range(len(resultados))])
        arq = Path(tempfile.mkdtemp()) / "parcial.json"

        def parcial(_):
            arq.write_text(json.dumps({"pendentes": pendentes.pop(0)}))
            return arq

        def uma(*a, **k):
            chamadas.append(1)
            return resultados.pop(0)

        with patch.object(AN, "_analisar_e_registrar", side_effect=uma), \
                patch.object(AN, "pasta_do_processo", return_value=Path("/tmp")), \
                patch.object(AN.RT, "_documentos_da_pasta", return_value=({}, ["1"])), \
                patch.object(AN.RT, "arq_parcial", side_effect=parcial), \
                patch.object(AN.RT, "estado_parcial", side_effect=lambda *a: estados.pop(0)):
            r = AN.analisar_processo_agora("26.18.000003840-3", None, comando="analisar-minucioso.md", manual=True)
        return r, len(chamadas)

    def test_parcial_continua_ate_completar(self):
        r, n = self._rodar([(False, "parcial"), (False, "parcial"), (True, "")], ["continuar", "continuar"])
        self.assertEqual((r, n), ((True, ""), 3))

    def test_para_quando_esgota_sem_avanco(self):
        r, n = self._rodar([(False, "parcial"), (False, "parcial")], ["continuar", "esgotada"])
        self.assertEqual((r, n), ((False, "parcial"), 2))

    def test_pendencias_que_vao_e_voltam_nao_prendem(self):
        r, n = self._rodar([(False, "parcial")] * 4, ["continuar"] * 4, [["a", "b"], ["a"], ["a", "b"], ["a"]])
        self.assertEqual((r, n), ((False, "parcial"), 4))   # parou: 2 rodadas sem baixar o mínimo

    def test_rotina_nao_encadeia(self):
        with patch.object(AN, "_analisar_e_registrar", return_value=(False, "parcial")) as m:
            AN.analisar_processo_agora("x", None, comando="analisar-minucioso.md")
        self.assertEqual(m.call_count, 1)

    def test_analise_comum_nao_encadeia(self):
        with patch.object(AN, "_analisar_e_registrar", return_value=(False, "parcial")) as m:
            AN.analisar_processo_agora("x", None, comando="analisar-processo.md")
        self.assertEqual(m.call_count, 1)


if __name__ == "__main__":
    unittest.main()
