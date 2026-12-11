"""Decisão do dono (26/11, agy r4 A7): feriado municipal, ponto facultativo e feriado transferido lidos no Diário."""
import unittest
from unittest.mock import patch
from datetime import date

import sei_dom as D


class ExpedienteNoTextoTests(unittest.TestCase):
    def ler(self, texto):
        return D.expediente_no_texto(texto, 2026)

    def test_ponto_facultativo(self):
        sem, com = self.ler("DECRETO Nº 1.234. Art. 1º Fica declarado ponto facultativo nas repartições públicas "
                            "municipais no dia 24 de dezembro de 2026. Art. 2º Este decreto entra em vigor.")
        self.assertEqual({"2026-12-24": "ponto facultativo"}, sem)
        self.assertEqual(set(), com)

    def test_lista_de_dias_e_data_numerica(self):
        sem, _ = self.ler("Fica decretado ponto facultativo nos dias 24 e 31 de dezembro de 2026 e em 02/01/2027.")
        self.assertEqual({"2026-12-24", "2026-12-31", "2027-01-02"}, set(sem))

    def test_feriado_transferido(self):
        sem, com = self.ler("Art. 1º Fica transferido o feriado do dia 24 de outubro de 2026, Aniversário de Goiânia, "
                            "para o dia 26 de outubro de 2026.")
        self.assertEqual({"2026-10-26": "feriado transferido"}, sem)
        self.assertEqual({"2026-10-24"}, com)

    def test_nao_havera_expediente(self):
        sem, _ = self.ler("Comunica que não haverá expediente na Prefeitura no dia 30 de outubro de 2026.")
        self.assertEqual({"2026-10-30"}, set(sem))

    def test_texto_sem_relacao_nao_anota(self):
        sem, com = self.ler("Prorroga o prazo do contrato até 24 de dezembro de 2026. Ponto de ônibus na Rua 10.")
        self.assertEqual(({}, set()), (sem, com))


class FeriadosComExpedienteTests(unittest.TestCase):
    def test_data_original_volta_a_ter_expediente(self):
        f = D.feriados(2026, extras=["2026-10-26"], com_expediente=["2026-10-24"])
        self.assertNotIn(date(2026, 10, 24), f)
        self.assertIn(date(2026, 10, 26), f)

    def test_anotar_guarda_e_devolve_so_o_novo(self):
        e = {"extras": [], "com_expediente": []}
        novos = D.anotar_expediente(e, {"2026-10-26": "feriado transferido"}, {"2026-10-24"})
        self.assertEqual(2, len(novos))
        self.assertEqual(["2026-10-26"], e["extras"])
        self.assertEqual(["2026-10-24"], e["com_expediente"])
        self.assertEqual([], D.anotar_expediente(e, {"2026-10-26": "feriado transferido"}, {"2026-10-24"}))
        D.anotar_expediente(e, {"2026-10-24": "ponto facultativo"}, set())   # decreto novo desfaz o anterior
        self.assertNotIn("2026-10-24", e["com_expediente"])
        self.assertIn("2026-10-24", e["extras"])


if __name__ == "__main__":
    unittest.main()


class RotinasRespeitamExpedienteTests(unittest.TestCase):
    def test_ponto_facultativo_do_diario_tira_o_dia_util(self):
        from unittest.mock import patch
        import sei_bot  # noqa: F401
        import jasei.nucleo as N
        with patch.object(D, "ler_estado", return_value={"extras": ["2026-12-24"], "com_expediente": ["2026-10-24"]}):
            self.assertFalse(N.dia_com_expediente(date(2026, 12, 24)))    # quinta, ponto facultativo
            self.assertTrue(N.dia_com_expediente(date(2026, 12, 23)))
            self.assertTrue(N.dia_com_expediente(date(2026, 10, 23)))     # sexta comum

    @patch.multiple("jasei.nucleo", ROTINA_DIAS=(6, 0, 1, 2, 3), ROTINA_FERIADOS=False)   # calendário antigo (dom–qui)

    def test_completa_nao_roda_sem_expediente(self):
        from datetime import datetime, timedelta
        from unittest.mock import patch
        import sei_bot
        RT = sei_bot.RT
        vespera = datetime(2026, 12, 23, 22)
        with patch.dict(RT.N.KILL, ativo=False), patch.object(RT.N, "ROTINA_ATIVA", True), \
                patch.object(RT.N, "dia_com_expediente", return_value=False) as expediente, \
                patch.object(RT.AN, "dentro_da_rotina", return_value=True), \
                patch.object(RT.N, "em_thread") as dispara:
            RT.noturna_relogio(vespera)
        expediente.assert_called_once_with(vespera.date() + timedelta(days=1))
        dispara.assert_not_called()



class TextoRealDoDiarioTests(unittest.TestCase):
    TEXTO = ("{orgao}, no uso de suas atribuições, RESOLVE: Art. 1º Ficam, excepcionalmente, transferidas as "
             "comemorações do Dia do Servidor Público para o dia 30 (trinta) de outubro de 2026, sexta-feira. "
             "Parágrafo único. No dia 28 de outubro, quarta-feira, haverá expediente normal no âmbito {ambito}. "
             "Art. 2º Esta portaria entra em vigor na data de sua publicação.")

    def test_camara_municipal_nao_vale_para_a_prefeitura(self):
        """DOM 19/10/2026 (edição 8886): portaria da Câmara; antes anotava 28/10 como dia com expediente."""
        t = self.TEXTO.format(orgao="O PRESIDENTE DA CÂMARA MUNICIPAL DE GOIÂNIA", ambito="deste Poder Legislativo")
        self.assertEqual(({}, set()), D.expediente_no_texto(t, 2026))

    def test_prefeitura_transfere_o_dia_do_servidor(self):
        t = self.TEXTO.format(orgao="O PREFEITO DE GOIÂNIA", ambito="do Poder Executivo")
        sem, com = D.expediente_no_texto(t, 2026)
        self.assertEqual({"2026-10-30"}, set(sem))
        self.assertEqual({"2026-10-28"}, com)
