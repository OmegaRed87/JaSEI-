"""2026-12-03.1 (dono): a noite de 02/12 gastou só a conta 3, acima do teto da semana. A rotina agora para no teto
semanal da conta (antes só o fundo olhava a semana) e, quando nenhuma conta serve, fica na de menor excesso."""
from datetime import datetime
from unittest.mock import patch

from tests.test_contas_claude import _Base
from tests.test_plano_noite import _Noite
import jasei.contas_claude as CC
import jasei.cota_claude as Q

DIA = datetime(2026, 11, 27, 14, 0)   # sexta: as três já passaram da última noite de rotina (qui) → teto 80 % (2026-12-04.10)


class MenosAcimaTests(_Noite):
    @patch.multiple("jasei.nucleo", ROTINA_DIAS=(6, 0, 1, 2, 3), ROTINA_FERIADOS=False)   # calendário antigo (dom–qui)
    def test_escolhe_a_de_maior_folga_e_empate_fica(self):
        self.uso({"conta1": 0.835, "conta2": 0.95, "conta3": 0.82}, lido="2026-11-27T13:50:00")
        self.assertEqual("conta3", CC.menos_acima_do_teto(DIA, "conta2"))   # folgas -0,035 / -0,15 / -0,02
        self.assertEqual("conta1", CC.menos_acima_do_teto(DIA, "conta1"))   # diferença ≤ MARGEM_FOLGA: fica

    def test_troca_sem_conta_que_sirva_vai_para_a_de_menor_excesso(self):
        self.uso({"conta1": 0.45, "conta2": 0.83, "conta3": 0.30}, lido="2026-11-27T13:50:00")
        d = CC.ler()
        d["ativo"] = "conta2"
        CC._gravar(d)

        def usar(pid, por=""):
            d = CC.ler()
            d["ativo"] = pid
            CC._gravar(d)
            return True, ""
        with patch.object(CC, "esgotada", return_value="teto do dia"), patch.object(CC, "usar", side_effect=usar), \
                patch.object(Q, "ler_plano_auto", return_value=True), patch.object(CC.N, "enviar"):
            self.assertIsNone(CC.trocar_se_esgotada(DIA))
        self.assertEqual("conta3", CC.ativo())
        self.assertEqual(("conta2", "conta3"), (CC.ler()["trocas"][-1]["de"], CC.ler()["trocas"][-1]["para"]))


class RotinaParaNoTetoTests(_Base):
    def _rodar(self, na_thread_da_rotina):
        import jasei.analise as AN
        CC.ler(criar=True)
        AN.N.ATUAL.rotina = na_thread_da_rotina
        self.addCleanup(setattr, AN.N.ATUAL, "rotina", False)
        with patch.object(AN.Q, "cota_permite", return_value=(True, "")), patch.object(AN.Q, "custo_previsto", return_value=0), \
                patch.dict(AN.RT.ROTINA, {"em_curso": True}), \
                patch.object(CC, "esgotada", return_value="teto do dia (usado 56 %, teto 51 %)"), \
                patch.object(CC, "trocar_se_esgotada", return_value=None), \
                patch.object(AN, "_rodar_claude", return_value=(0, "ok", None)) as rc, \
                patch.object(AN.Q, "registrar_uso_claude"), patch.object(AN.N, "evento"):
            codigo, saida = AN.rodar_claude("instrucao teste", tipo="analise")
        return codigo, saida, rc.call_count

    def test_rotina_acima_do_teto_semanal_nao_chama(self):
        codigo, saida, chamadas = self._rodar(True)
        self.assertEqual((-3, 0), (codigo, chamadas))
        self.assertIn("teto do dia", saida)

    def test_pedido_de_usuario_durante_a_rotina_segue(self):
        """A fila de pedidos roda em outra thread (também como N.tarefa): não leva a marca da rotina."""
        self.assertEqual(1, self._rodar(False)[2])


class JanelaNoTetoTests(_Noite):
    def test_conta_com_5h_no_teto_fica_fora_do_equilibrio(self):
        self.uso({"conta1": 0.435, "conta2": 0.83, "conta3": 0.30}, sessao={"conta3": 0.95},
                 sessao_fim="2026-11-27T16:00", lido="2026-11-27T13:50:00")
        self.assertEqual("conta1", CC.menos_acima_do_teto(DIA, "conta2"))


class PisoNoRodizioTests(_Base):
    """2026-12-03.2 (dono): com várias contas, o piso (noites que faltam só para a conta) não sobe o teto."""
    C = {"reset_semanal": "seg 04:00", "pp_janela_obs": {"x": 0.089}}
    QUINTA = datetime(2026, 12, 3, 4, 10)          # conta vira seg 04:00: só 4 janelas de noite até lá → piso 68 %

    @patch.multiple("jasei.nucleo", ROTINA_DIAS=(6, 0, 1, 2, 3), ROTINA_FERIADOS=False)   # calendário antigo (dom–qui)

    def test_conta_sozinha_tem_piso_e_em_rodizio_so_a_tabela(self):
        with patch.object(CC, "em_rodizio", return_value=False):
            self.assertAlmostEqual(0.68, Q.piso_semana(self.QUINTA, self.C), places=2)
            self.assertAlmostEqual(0.68, Q.teto_efetivo(self.QUINTA, self.C), places=2)
        with patch.object(CC, "em_rodizio", return_value=True):
            self.assertIsNone(Q.piso_semana(self.QUINTA, self.C))
            self.assertEqual(0.64, Q.teto_efetivo(self.QUINTA, self.C))   # 2026-12-04.10: falta só a noite de quinta

    def test_rodizio_precisa_de_duas_contas_conectadas_e_troca_ligada(self):
        CC.ler(criar=True)
        with patch.object(CC, "identidade", side_effect=lambda pid: {"email": "a@b.c"} if pid != "conta3" else {}):
            self.assertTrue(CC.em_rodizio())
        with patch.object(CC, "identidade", side_effect=lambda pid: {"email": "a@b.c"} if pid == "conta1" else {}):
            self.assertFalse(CC.em_rodizio())
