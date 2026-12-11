"""2026-11-26.11: plano das contas para a noite — a que vira a semana primeiro antes, cada uma até o próprio teto."""
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from tests.test_contas_claude import _Base
import jasei.contas_claude as CC
import jasei.cota_claude as Q

NOITE = datetime(2026, 11, 27, 23, 50)        # sexta: conta3 vira sáb 17:00, conta2 dom 20:00, conta1 seg 04:00;
VIRADAS = {"conta1": "2026-11-30T04:00",      # 2026-12-04.10: as três já passaram da última noite de rotina (qui) → 80 %
           "conta2": "2026-11-29T20:00", "conta3": "2026-11-28T17:00"}


class _Noite(_Base):
    def setUp(self):
        super().setUp()
        for p in (patch.object(CC, "identidade", return_value={"email": "a@b.c", "org": "o"}),
                  patch.object(CC, "_bloqueada_salva", return_value=False),
                  patch.object(CC, "_cota_salva", return_value={}),
                  patch.object(CC, "PULAR", {}),
                  patch.object(CC, "_revisto", 0.0),
                  patch.object(CC, "ler_uso")):          # nunca chama o Claude de verdade
            p.start()
            self.addCleanup(p.stop)
        CC.ler(criar=True)

    def uso(self, semana, sessao=None, sessao_fim="2026-11-28T03:00", lido="2026-11-27T23:50:00", viradas=VIRADAS):
        d = CC.ler()
        d["uso"] = {pid: {"semana_pct": semana[pid], "semana_reinicia": viradas[pid], "lido_em": lido,
                          "sessao_pct": (sessao or {}).get(pid, 0.1), "sessao_reinicia": sessao_fim,
                          "email": "a@b.c", "org": "o"} for pid in semana}
        CC._gravar(d)


class OrdemTests(_Noite):
    @patch.multiple("jasei.nucleo", ROTINA_DIAS=(6, 0, 1, 2, 3), ROTINA_FERIADOS=False)   # calendário antigo (dom–qui)
    def test_exemplo_do_dono_vira_primeiro_antes_e_cada_uma_ate_o_teto(self):
        self.uso({"conta1": 0.07, "conta2": 0.55, "conta3": 0.50})
        avs = CC.ordem(NOITE)
        self.assertEqual(["conta3", "conta2", "conta1"], [a["pid"] for a in avs if a["pode"]])
        teto = {a["pid"]: a["limite"] for a in avs}
        self.assertEqual({"conta1": 0.80, "conta2": 0.80, "conta3": 0.80}, teto)

    def test_conta_no_teto_da_semana_fica_de_fora(self):
        self.uso({"conta1": 0.07, "conta2": 0.80, "conta3": 0.50})
        avs = {a["pid"]: a for a in CC.ordem(NOITE)}
        self.assertFalse(avs["conta2"]["pode"])
        self.assertIn("teto", avs["conta2"]["motivo"])

    def test_reta_final_vai_na_frente_90_e_depois_100(self):
        for hora, reta, limite, pode in ((6, False, 0.8, False),   # 11 h antes da virada da conta3: 80 %
                                         (9, True, 0.9, True),      # 8 h antes: 1ª janela da reta final
                                         (13, True, 1.0, True)):    # últimas 5 h
            agora = datetime(2026, 11, 28, hora, 0)
            self.uso({"conta1": 0.07, "conta2": 0.55, "conta3": 0.85}, lido=f"{agora:%Y-%m-%dT%H:%M}:00")
            avs = CC.ordem(agora)
            a = next(a for a in avs if a["pid"] == "conta3")
            self.assertEqual((reta, limite, pode), (a["reta"], a["limite"], a["pode"]), hora)
            if pode:
                self.assertEqual("conta3", avs[0]["pid"])

    def test_janela_de_5h_no_teto_da_noite_fica_de_fora_ate_virar(self):
        self.uso({"conta1": 0.07, "conta2": 0.55, "conta3": 0.50}, sessao={"conta3": 0.95})
        self.assertEqual(["conta2", "conta1"], [a["pid"] for a in CC.ordem(NOITE) if a["pode"]])
        depois = datetime(2026, 11, 28, 3, 5)         # a janela de 5 h da conta3 virou às 03:00
        self.assertEqual("conta3", CC.ordem(depois)[0]["pid"])

    def test_semana_que_virou_nao_e_suposta_a_conta_e_lida_de_novo(self):
        """A virada vem da leitura de cada conta: se a lida passou, nada de somar 7 dias; relê e segue a data nova."""
        self.uso({"conta1": 0.07, "conta2": 0.55, "conta3": 0.99}, lido="2026-11-28T16:50:00")
        depois = datetime(2026, 11, 28, 17, 30)
        a = CC.avaliar("conta3", depois)
        self.assertFalse(a["pode"])
        self.assertIn("não lido", a["motivo"])

        def ler_uso(pid):                        # o plano mudou a virada para quarta 09:00
            if pid == "conta3":
                d = CC.ler()
                d["uso"]["conta3"].update(semana_pct=0.02, semana_reinicia="2026-12-02T09:00", lido_em=depois.isoformat())
                CC._gravar(d)
        with patch.object(CC, "ler_uso", side_effect=ler_uso) as lu:
            CC.atualizar_leituras(depois)
        self.assertEqual(["conta3"], [c.args[0] for c in lu.call_args_list])   # só a vencida
        a = CC.avaliar("conta3", depois)
        self.assertTrue(a["pode"])
        self.assertEqual(datetime(2026, 12, 2, 9, 0), a["virada"])

    def test_perfil_com_outro_login_nao_usa_a_leitura_antiga(self):
        self.uso({"conta1": 0.07, "conta2": 0.55, "conta3": 0.50})
        with patch.object(CC, "identidade", side_effect=lambda pid: {"email": "novo@x.y" if pid == "conta2" else "a@b.c",
                                                                      "org": "o"}):
            self.assertFalse(CC.leitura_vale("conta2", NOITE))
            self.assertEqual(["conta3", "conta1"], [a["pid"] for a in CC.ordem(NOITE) if a["pode"]])

    def test_leitura_velha_e_refeita(self):
        self.uso({"conta1": 0.07, "conta2": 0.55, "conta3": 0.50}, lido="2026-11-27T10:00:00")
        self.assertFalse(CC.leitura_vale("conta1", NOITE))
        with patch.object(CC, "ler_uso") as lu:
            CC.atualizar_leituras(NOITE)
        self.assertEqual(3, lu.call_count)


class PlanoNoiteTests(_Noite):
    def rodar(self, auto=True):
        d = CC.ler()
        d["auto"] = auto
        CC._gravar(d)
        usadas = []

        def usar(pid, por=""):
            usadas.append(pid)
            d = CC.ler()
            d["ativo"] = pid
            CC._gravar(d)
            return True, ""
        with patch.object(CC, "ler_uso") as lu, patch.object(CC, "usar", side_effect=usar), \
                patch.object(CC.N, "enviar") as env:
            ordem = CC.plano_noite(NOITE)
        return ordem, usadas, lu, env

    def test_le_todas_escolhe_a_primeira_sem_mensagem(self):
        self.uso({"conta1": 0.07, "conta2": 0.55, "conta3": 0.50})
        ordem, usadas, lu, env = self.rodar()
        self.assertEqual(["conta3", "conta2", "conta1"], ordem)
        self.assertEqual(3, lu.call_count)                 # leu as três, mesmo válidas (e abriu a janela de 5 h de cada uma)
        self.assertEqual(["conta3"], usadas)
        self.assertEqual("conta3", CC.ativo())
        env.assert_not_called()                            # 2026-11-27.6 (dono): o plano vai para o relatório de uso
        self.assertEqual("2026-11-27", CC.ler()["noite"]["data"])

    def test_troca_automatica_desligada_nao_mexe(self):
        self.uso({"conta1": 0.07, "conta2": 0.55, "conta3": 0.50})
        ordem, usadas, lu, env = self.rodar(auto=False)
        self.assertEqual(([], []), (ordem, usadas))
        lu.assert_not_called()

    def test_relogio_roda_uma_vez_por_noite_so_no_horario(self):
        with patch.object(CC, "plano_noite") as pn, patch.object(Q, "noite_de_rotina",
                                                                side_effect=lambda a, h: a.date() if a.hour == 23 else None):
            CC.plano_noite_relogio(datetime(2026, 11, 27, 22, 0))
            pn.assert_not_called()
            CC.plano_noite_relogio(NOITE)
            pn.assert_called_once()
            d = CC.ler()
            d["noite"] = {"data": "2026-11-27"}
            CC._gravar(d)
            CC.plano_noite_relogio(NOITE + timedelta(minutes=5))
            pn.assert_called_once()


class NoiteTrocaTests(_Noite):
    MADRUGADA = datetime(2026, 11, 28, 1, 0)

    def test_troca_da_noite_segue_o_plano_e_nao_a_ordem_dos_numeros(self):
        self.uso({"conta1": 0.07, "conta2": 0.55, "conta3": 0.50})
        usadas = []

        def usar(pid, por=""):
            usadas.append(pid)
            d = CC.ler()
            d["ativo"] = pid
            CC._gravar(d)
            return True, ""
        with patch.object(CC, "esgotada", side_effect=lambda *a, **k: "teto" if CC.ativo() == "conta1" else ""), \
                patch.object(CC, "usar", side_effect=usar), patch.object(Q, "ler_plano_auto", return_value=True), \
                patch.object(CC.N, "enviar"), patch.object(CC, "ler_todas"):
            self.assertEqual("conta3", CC.trocar_se_esgotada(self.MADRUGADA))
        self.assertEqual(["conta3"], usadas)               # pela ordem dos números seria a conta2
        self.assertGreater(CC.PULAR["conta1"], time.time())

    def test_noite_nao_ativa_conta_reprovada_pelo_plano(self):
        # 2026-12-07: antes ativava as reprovadas e voltava ("volta (nenhuma serviu)") a cada 20 min
        self.uso({"conta1": 0.07, "conta2": 0.95, "conta3": 0.95})
        usadas = []
        with patch.object(CC, "esgotada", return_value="teto"), patch.object(CC, "usar", side_effect=lambda pid, por="": usadas.append(pid) or (True, "")), \
                patch.object(CC, "menos_acima_do_teto", side_effect=lambda agora, original: original), \
                patch.object(CC, "avisar_pausa_ia"), patch.object(Q, "ler_plano_auto", return_value=True), \
                patch.object(CC.N, "enviar"), patch.object(CC, "_ultima_tentativa", 0.0):
            self.assertIsNone(CC.trocar_se_esgotada(self.MADRUGADA))
        self.assertEqual([], usadas)

    def test_rever_volta_para_a_da_frente_e_espera_10_min(self):
        self.uso({"conta1": 0.07, "conta2": 0.55, "conta3": 0.50})
        d = CC.ler()
        d["ativo"] = "conta1"
        CC._gravar(d)

        def usar(pid, por=""):
            d = CC.ler()
            d["ativo"] = pid
            CC._gravar(d)
            return True, ""
        with patch.object(CC, "usar", side_effect=usar), patch.object(Q, "ler_plano_auto", return_value=True), \
                patch.object(CC, "esgotada", return_value=""), patch.object(CC.N, "enviar") as env:
            self.assertEqual("conta3", CC.rever_noite(self.MADRUGADA))
            env.assert_not_called()                        # 2026-11-27.6: troca registrada, sem mensagem
            self.assertEqual("conta3", CC.ler()["trocas"][-1]["para"])
            d = CC.ler()
            d["ativo"] = "conta1"
            CC._gravar(d)
            self.assertIsNone(CC.rever_noite(self.MADRUGADA))   # dentro dos 10 min: não reavalia

    def test_rever_nao_insiste_se_a_leitura_nova_discorda(self):
        self.uso({"conta1": 0.07, "conta2": 0.55, "conta3": 0.50})
        d = CC.ler()
        d["ativo"] = "conta1"
        CC._gravar(d)

        def usar(pid, por=""):
            d = CC.ler()
            d["ativo"] = pid
            CC._gravar(d)
            return True, ""
        with patch.object(CC, "usar", side_effect=usar), patch.object(Q, "ler_plano_auto", return_value=True), \
                patch.object(CC, "esgotada", return_value="teto"), patch.object(CC.N, "enviar"):
            self.assertIsNone(CC.rever_noite(self.MADRUGADA))
        self.assertEqual("conta1", CC.ativo())
        self.assertGreater(CC.PULAR["conta3"], time.time())

    def test_de_dia_nao_reve(self):
        self.uso({"conta1": 0.07, "conta2": 0.55, "conta3": 0.50})
        self.assertIsNone(CC.rever_noite(datetime(2026, 11, 28, 14, 0)))


if __name__ == "__main__":
    unittest.main()
