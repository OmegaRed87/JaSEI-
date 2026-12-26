"""Relógio simulado para a configuração, as cotas e a escolha de ofertas."""
import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_bot  # noqa: F401  (carrega os módulos do robô)
from jasei import nucleo as N
from jasei.ia import catalogo, cotas, seletor


AGORA = datetime(2026, 12, 7, 14)


class SeletorTests(unittest.TestCase):
    def setUp(self):
        self.agora = AGORA
        self.cfg = deepcopy(catalogo.PADRAO)
        for conta, dados in self.cfg["contas"].items():
            dados["ligada"] = conta in ("conta1", "conta3")
        self.leituras = {}
        self.custos = {}

    def leitura(self, conta, janela, **campos):
        self.leituras[conta] = {
            "janela": janela, "janela_vira": self.agora + timedelta(hours=3),
            "semana": 0.0, "semana_vira": self.agora + timedelta(days=5),
            "lido_em": self.agora, "valida": True, "motivo": "", **campos,
        }

    def escolher(self, tarefa="minuciosa", *, interativo=True, **kwargs):
        def custo(modelo, tarefa, conta):
            janela, semana = self.custos.get((conta, modelo), (0.10, 0.02))
            return {"janela": janela, "semana": semana}

        inventario = kwargs.pop("inventario", {})
        return seletor.escolher(tarefa, interativo=interativo, agora=self.agora, cfg=self.cfg,
                                leituras=self.leituras, inventario=inventario, custo=custo, **kwargs)

    def test_minuciosa_das_14h_cabe_na_team(self):
        self.leitura("conta3", 0.81)
        self.leitura("conta1", 0.48)
        self.custos["conta3", "opus"] = (0.19, 0.04)
        escolha = self.escolher()
        self.assertEqual((True, "conta1", "opus", "opus", "ponta"),
                         tuple(escolha[chave] for chave in ("ok", "conta", "modelo", "id_cli", "camada")))
        self.assertIn("janela", escolha["descartes"]["conta3/opus"])

    def test_recusa_informa_custo_e_folga_da_oferta_mais_proxima(self):
        self.leitura("conta1", 0.95, semana=0.50)
        self.leitura("conta3", 0.80, semana=0.50)
        self.custos["conta3", "opus"] = (0.20, 0.02)
        reserva = {cotas.chave_grupo(self.cfg, "conta3", "opus"): {"janela": 0.01, "semana": 0.03}}
        escolha = self.escolher(admin=True, reservas_grupo=reserva)
        self.assertFalse(escolha["ok"])
        self.assertEqual(escolha["melhor_oferta"], {
            "conta": "conta3", "modelo": "opus", "previsto": {"janela": 0.20, "semana": 0.02},
            "folga": {"janela": 0.18, "semana": 0.46},
        })

    def test_pedido_humano_ignora_pausa_gravada_e_preserva_bloqueio_real(self):
        self.leitura("conta1", 0.85, semana=0.90)
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        estado = base / "estado"
        estado.mkdir()
        (estado / "ia_pausas.json").write_text(json.dumps({
            "conta1": {"ate": (self.agora + timedelta(days=2)).isoformat(), "motivo": "semana ≥ 58%"},
        }))
        with patch.object(N, "BASE", base):
            self.assertFalse(self.escolher(interativo=False)["ok"])
            self.assertEqual(self.escolher()["conta"], "conta1")
            self.leituras["conta1"]["bloqueado_ate"] = self.agora + timedelta(hours=1)
            self.assertFalse(self.escolher()["ok"])

    def test_janela_aberta_tem_prioridade_sobre_zerada(self):
        self.leitura("conta1", 0)
        self.leitura("conta3", 0.25)
        self.assertEqual("conta3", self.escolher()["conta"])

    def test_espera_termina_na_abertura_da_rotina_antes_da_janela(self):
        self.agora = AGORA.replace(hour=19, minute=59)
        self.leitura("conta1", .60, janela_vira=self.agora.replace(hour=21, minute=0))
        escolha = self.escolher(interativo=False)
        self.assertFalse(escolha["ok"])
        self.assertEqual(escolha["espera_ate"], self.agora + timedelta(minutes=1))

    def test_espera_encontra_a_rampa_entre_as_viradas(self):
        self.leitura("conta1", 0, semana=.13, semana_vira=self.agora + timedelta(days=7),
                     janela_vira=self.agora + timedelta(hours=5))
        self.custos["conta1", "opus"] = (.10, .022)
        escolha = self.escolher(interativo=False)
        self.assertFalse(escolha["ok"])
        self.assertEqual(escolha["espera_ate"], self.agora + timedelta(minutes=30))

    def test_reta_final_tem_prioridade_sobre_janela_aberta(self):
        self.leitura("conta1", 0.25)
        self.leitura("conta3", 0, semana_vira=self.agora + timedelta(hours=8))
        self.assertEqual("conta3", self.escolher()["conta"])

    def test_lote_e_interativo_de_dia_sem_teto_no_catalogo(self):
        del self.cfg["tetos"]
        self.leitura("conta1", 0.50)
        self.assertTrue(self.escolher(interativo=False)["ok"])
        self.leitura("conta1", 0.51)
        self.assertFalse(self.escolher(interativo=False)["ok"])
        self.assertTrue(self.escolher()["ok"])

    def test_interativo_de_dia_ignora_rampa_ate_o_limite_real(self):
        self.leitura("conta1", 0.1, semana=0.96)
        self.assertFalse(self.escolher(interativo=False)["ok"])
        self.assertTrue(self.escolher()["ok"])
        self.leitura("conta1", 0.1, semana=0.98)
        self.assertIn("semana", self.escolher()["descartes"]["conta1/opus"])

    def test_teto_semanal_da_conta2_usa_o_slot_da_oferta(self):
        self.cfg["contas"]["conta2"]["ligada"] = True
        for conta in ("conta1", "conta2"):
            self.cfg["contas"][conta]["grupo_cota"] = "compartilhada"
        self.leitura("conta1", 0.10, semana=0.64, semana_vira=self.agora + timedelta(days=1))
        self.assertEqual(self.escolher(interativo=False)["conta"], "conta1")
        restricoes = {"contas": ["conta2"]}
        recusada = self.escolher(interativo=False, restricoes=restricoes)
        self.assertIn("semana", recusada["descartes"]["conta2/opus"])
        self.assertEqual(self.escolher(restricoes=restricoes)["conta"], "conta2")

    def test_perto_da_virada_semanal_a_janela_de_dia_continua_em_60(self):
        vira = self.agora + timedelta(hours=6)
        janela_vira = self.agora + timedelta(hours=3)
        self.leitura("conta1", 0.80, semana_vira=vira, janela_vira=janela_vira)
        for restricoes in ({}, {"queima_diurna": True}):
            escolha = self.escolher(interativo=False, restricoes=restricoes)
            self.assertEqual(escolha["espera_ate"], janela_vira)

    def test_terra_atende_a_dia_quando_o_claude_lota(self):
        # 2026-12-10 (dono): noite de 09/12 parou com os Codex livres; a camada padrão também oferece Codex.
        self.cfg["contas"]["codex2"]["ligada"] = True
        self.assertEqual(["padrao"], list(catalogo.camadas_da_tarefa(self.cfg, "analise")))
        self.leitura("conta1", 0.1, semana=0.97)
        self.leitura("conta3", 0.1, semana=0.97)
        self.leitura("codex2", 0.1)
        escolha = self.escolher("analise", interativo=False)
        self.assertEqual((True, "codex2", "terra", "padrao"),
                         tuple(escolha[k] for k in ("ok", "conta", "modelo", "camada")))
        self.assertIn("semana", escolha["descartes"]["conta1/sonnet"])

    def test_ordem_dos_modelos_em_cada_camada(self):
        self.assertEqual(self.cfg["camadas"], {
            "padrao": ["terra", "neon_medium", "sonnet", "helium", "hydrogen"],
            "ponta": ["astra63", "opus", "neon"],
        })

    def test_leitura_velha_descarta_a_conta(self):
        uso = {"conta1": {"sessao_pct": 0.10, "semana_pct": 0.20,
                         "lido_em": (self.agora - timedelta(hours=6, seconds=1)).isoformat()}}
        with patch.object(cotas.CC, "ler", return_value={"uso": uso}):
            self.leituras = cotas.leituras(self.agora)
        escolha = self.escolher()
        self.assertFalse(escolha["ok"])
        self.assertIn("velha", escolha["descartes"]["conta1/opus"])
        self.assertIsNone(escolha["espera_ate"])

    def test_teto_de_segunda_as_23h(self):
        self.agora = self.agora.replace(hour=23)
        self.leitura("conta1", 0.80)
        self.assertTrue(self.escolher(interativo=False)["ok"])
        self.leitura("conta1", 0.81)
        self.assertFalse(self.escolher(interativo=False)["ok"])

    @patch.multiple("jasei.nucleo", ROTINA_DIAS=(6, 0, 1, 2, 3), ROTINA_FERIADOS=False)   # calendário antigo (dom–qui)

    def test_madrugada_pertence_a_noite_anterior_ate_as_7h(self):
        sexta = datetime(2026, 12, 11, 6, 59)
        self.agora = sexta
        self.leitura("conta1", 0.79, janela_vira=sexta.replace(hour=8, minute=0))
        self.assertTrue(self.escolher(interativo=False)["ok"])
        self.agora += timedelta(minutes=1)
        self.assertFalse(self.escolher(interativo=False)["ok"])
        self.assertFalse(cotas.noite(sexta.replace(hour=23)))
        self.assertFalse(cotas.noite(datetime(2026, 12, 13, 19, 59)))
        self.assertTrue(cotas.noite(datetime(2026, 12, 13, 20)))

    def test_virada_na_abertura_da_rotina_ainda_queima_de_dia(self):
        tarde = datetime(2026, 12, 20, 15)
        for hora, minuto, queima in ((20, 0, True), (21, 59, True), (22, 0, False), (23, 0, False)):
            vira = tarde.replace(hour=hora, minute=minuto)
            self.assertEqual(cotas.virada_da_queima_diurna({"semana_vira": vira}, tarde), vira if queima else None)
        cedo = datetime(2026, 12, 20, 7, 30)
        self.assertIsNotNone(cotas.virada_da_queima_diurna({"semana_vira": cedo.replace(hour=8, minute=0)}, cedo))

    def test_modelo_e_conta_desligados(self):
        self.leitura("conta1", 0.40)
        self.leitura("conta2", 0.10)
        self.assertEqual([("conta1", "opus"), ("conta3", "opus")],
                         catalogo.ofertas(self.cfg, "minuciosa", {}))
        self.cfg["modelos"]["opus"]["ligado"] = False
        self.assertFalse(self.escolher()["ok"])

    def test_conta_fora_do_inventario_nao_oferta(self):
        # 2026-12-08 (dono): o /model é a verdade; com inventário lido, conta sem lista fica fora
        self.leitura("conta1", 0.25)
        self.leitura("conta3", 0)
        r = self.escolher(inventario={"contas": {"conta3": {"modelos": ["opus"]}}})
        self.assertEqual("conta3", r["conta"])

    def test_inventario_vazio_da_conta_impede_a_oferta(self):
        self.leitura("conta1", 0.25)
        self.leitura("conta3", 0)
        inventario = {"contas": {"conta1": {"modelos": []}, "conta3": {"modelos": ["opus"]}}}
        self.assertEqual("conta3", self.escolher(inventario=inventario)["conta"])
        inventario["contas"]["conta1"]["modelos"].append("opus")
        self.assertEqual("conta1", self.escolher(inventario=inventario)["conta"])

    def test_triagem_usa_apenas_a_camada_padrao(self):
        self.leitura("conta1", 0.995)
        self.custos["conta1", "haiku"] = (0.01, 0.01)
        escolha = self.escolher("triagem")
        self.assertFalse(escolha["ok"])
        self.assertNotIn("conta1/haiku", escolha["descartes"])
        self.leitura("conta1", 0.40)
        self.assertEqual("sonnet", self.escolher("triagem")["modelo"])

    def test_regra_temporaria_da_conta_vale_para_o_gasto_previsto(self):
        """26/12/2026 (dono): a detalhada automática respeita o limite pedido para a conta, contando o que vai gastar."""
        from jasei import contas_claude as CC
        self.leitura("conta1", 0.28)
        custo = self.escolher()
        self.assertTrue(custo["ok"])
        regra = {"ate": (self.agora + timedelta(hours=3)).isoformat(), "sessao_max": 0.285}
        with patch.object(CC, "ler", return_value={"restricoes": {"conta1": regra}}):
            self.assertFalse(self.escolher()["ok"])
            self.assertFalse(self.escolher(interativo=True)["ok"])
        regra["ate"] = self.agora.isoformat()
        with patch.object(CC, "ler", return_value={"restricoes": {"conta1": regra}}):
            self.assertTrue(self.escolher()["ok"])

    def test_limite_do_dia_vale_desde_a_virada_anterior(self):
        """26/12/2026 (dono): 60 % às 8h; a janela que vai das 4h50 às 9h50 já para nos 60 %, a anterior vai a 80 %."""
        from jasei import contas_claude as CC
        regra = {"ate": "2026-12-28T07:00:00", "sessao_max": 0.8, "dia": {"de": "08:00", "ate": "23:00", "sessao_max": 0.6}}
        casos = (("27T04:49", "27T04:50", 0.8), ("27T04:51", "27T09:50", 0.6), ("27T07:59", "27T08:00", 0.8),
                 ("27T02:30", None, 0.8), ("27T03:30", None, 0.6), ("27T03:30", "27T03:00", 0.6),
                 ("27T12:00", "27T14:50", 0.6), ("27T22:59", "28T01:00", 0.6), ("27T23:00", "28T01:00", 0.8))
        with patch.object(CC, "ler", return_value={"restricoes": {c: regra for c in ("conta3", "codex2", "agy")}}):
            for conta in ("conta3", "codex2", "agy"):
                for agora, vira, teto in casos:
                    with self.subTest(conta=conta, agora=agora, vira=vira):
                        leitura = {"conta": conta, "semana_vira": None,
                                   "janela_vira": vira and datetime.fromisoformat("2026-12-" + vira)}
                        limites = cotas.tetos(leitura, datetime.fromisoformat("2026-12-" + agora), noite=True, interativo=True)
                        self.assertEqual(limites["janela"], min(teto, N.TETO_JANELA_HUMANO))
        uso = {"sessao_pct": 0.7, "sessao_reinicia": "2026-12-27T09:50"}
        with patch.object(CC, "ler", return_value={"restricoes": {"conta3": regra}, "uso": {"conta3": uso}}), \
                patch.object(CC, "identidade", return_value={}):
            self.assertIn("vai até 60 %", CC.restricao("conta3", datetime(2026, 12, 27, 5)))
            uso["sessao_reinicia"] = "2026-12-27T06:50"
            self.assertEqual("", CC.restricao("conta3", datetime(2026, 12, 27, 5)))

    def test_empate_vai_para_a_conta_menos_usada(self):
        self.leitura("conta1", 0.30)
        self.leitura("conta3", 0.30)
        self.assertEqual("conta1", self.escolher(uso_recente={"conta1": 2, "conta3": 3})["conta"])
        self.assertEqual("conta3", self.escolher(uso_recente={"conta1": 3, "conta3": 2})["conta"])

    def test_espera_virada_que_libera_a_oferta_contando_reservas(self):
        janela_vira = self.agora + timedelta(hours=1)
        semana_vira = self.agora + timedelta(hours=2)
        self.leitura("conta1", 0.85, janela_vira=janela_vira,
                     semana=0.95, semana_vira=semana_vira)
        reservas = {"conta1": {"janela": 0.06, "semana": 0.03}}
        self.assertTrue(self.escolher()["ok"])
        self.assertEqual(semana_vira, self.escolher(reservas=reservas)["espera_ate"])
        reservas["conta1"]["semana"] = 0
        self.assertEqual(janela_vira, self.escolher(reservas=reservas)["espera_ate"])
        reservas["conta1"]["janela"] = 0.90
        self.assertIsNone(self.escolher(reservas=reservas)["espera_ate"])

    def test_janela_zera_na_virada_mesmo_com_a_leitura_anterior(self):
        virada = self.agora + timedelta(minutes=15)
        self.leitura("conta1", 0.95, janela_vira=virada)
        self.assertEqual(virada, self.escolher()["espera_ate"])
        self.agora = virada
        self.assertTrue(self.escolher()["ok"])
        self.assertEqual(0.95, self.leituras["conta1"]["janela"])

    def test_espera_primeira_virada_apta_ignora_bloqueio_sem_leitura(self):
        self.agora = datetime(2026, 12, 11, 4, 44)
        cedo = self.agora + timedelta(minutes=10)
        tarde = self.agora + timedelta(hours=1)
        self.leitura("conta1", 0.89, janela_vira=tarde)
        self.leitura("conta3", 0.89, janela_vira=cedo)
        self.cfg["contas"]["codex"]["ligada"] = True
        self.leituras["codex"] = {"valida": False, "bloqueado_ate": self.agora + timedelta(minutes=1)}
        self.assertEqual(self.escolher(interativo=False)["espera_ate"], cedo)
        del self.leituras["conta1"], self.leituras["conta3"]
        self.assertIsNone(self.escolher(interativo=False)["espera_ate"])

    def test_leitura_invalida_de_outro_slot_nao_bloqueia_grupo_compartilhado(self):
        for conta in ("conta1", "conta3"):
            self.cfg["contas"][conta]["grupo_cota"] = "mesma-cota"
        self.leitura("conta1", 0.15)
        self.leitura("conta3", None, valida=False, lido_em=self.agora + timedelta(seconds=1),
                     bloqueado_ate=self.agora + timedelta(days=2))
        self.assertTrue(self.escolher()["ok"])

    def test_teto_real_limita_janela_do_pedido_humano(self):
        self.leitura("conta1", 0.89)
        self.assertTrue(self.escolher()["ok"])
        self.leitura("conta1", 0.90)
        self.assertFalse(self.escolher()["ok"])

    def test_normaliza_viradas_e_exige_percentual_da_semana(self):
        lido = (self.agora - timedelta(hours=6)).isoformat()
        virada = self.agora.isoformat()
        uso = {
            "conta1": {"sessao_pct": 1.2, "sessao_reinicia": virada, "semana_pct": 0,
                       "semana_reinicia": virada, "lido_em": lido},
            "conta2": {"sessao_pct": 1.2, "semana_pct": 0.2, "semana_reinicia": virada, "lido_em": lido},
            "conta3": {"sessao_pct": 0.1, "lido_em": lido},
        }
        with patch.object(cotas.CC, "ler", return_value={"uso": uso}):
            leituras = cotas.leituras(self.agora)
        self.assertTrue(leituras["conta1"]["valida"])
        self.assertEqual(0, leituras["conta1"]["janela"])
        self.assertEqual(self.agora, leituras["conta1"]["janela_vira"])
        self.assertEqual(1.2, leituras["conta2"]["janela"])
        self.assertIn("já virou", leituras["conta2"]["motivo"])
        self.assertIn("sem percentual", leituras["conta3"]["motivo"])


class CatalogoTests(unittest.TestCase):
    def test_catalogo_importa_em_processo_novo(self):
        resultado = subprocess.run(
            [sys.executable, "-c", "from jasei.ia import catalogo; assert catalogo.normalizar_tarefa('plano') == 'melhoria'"],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, check=False, timeout=30)
        self.assertEqual(resultado.returncode, 0, resultado.stderr)

    def test_validar_modelo_inexistente(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["camadas"]["ponta"].append("inexistente")
        self.assertTrue(any("ponta" in erro and "inexistente" in erro for erro in catalogo.validar(cfg)))

    def test_gravacao_atomica_e_leitura_com_fallback(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["contas"]["conta3"]["ligada"] = False
        with tempfile.TemporaryDirectory() as pasta, patch.object(catalogo.N, "BASE", Path(pasta)):
            caminho = Path(pasta) / "estado" / "gestao_ia.json"
            self.assertEqual(catalogo.PADRAO, catalogo.ler())
            with patch.object(catalogo.N.os, "replace", wraps=catalogo.N.os.replace) as trocar:
                catalogo.gravar(cfg)
                trocar.assert_called_once()
                temporario, destino = trocar.call_args.args
                self.assertNotEqual(caminho, temporario)
                self.assertEqual(caminho.parent, temporario.parent)
                self.assertEqual(caminho, destino)
                self.assertFalse(temporario.exists())
            self.assertEqual(cfg, catalogo.ler())

            invalido = deepcopy(cfg)
            invalido["contas"]["conta3"]["ligada"] = "sim"
            with self.assertRaises(ValueError):
                catalogo.gravar(invalido)
            with patch.object(catalogo.N.os, "replace", side_effect=OSError("falha na troca")):
                with self.assertRaises(OSError):
                    catalogo.gravar(catalogo.PADRAO)
            self.assertEqual(cfg, catalogo.ler())
            self.assertEqual([caminho], list(caminho.parent.iterdir()))

            caminho.write_text(json.dumps({"contas": {"conta3": {"ligada": False}}}), encoding="utf-8")
            self.assertEqual(cfg, catalogo.ler())
            caminho.write_text(json.dumps(invalido), encoding="utf-8")
            self.assertEqual(catalogo.PADRAO, catalogo.ler())
            self.assertIn("ligada", catalogo.ultimo_erro)
            caminho.write_text("{", encoding="utf-8")
            self.assertEqual(catalogo.PADRAO, catalogo.ler())
            self.assertTrue(catalogo.ultimo_erro)
            catalogo.gravar(cfg)
            self.assertEqual(cfg, catalogo.ler())
            self.assertIsNone(catalogo.ultimo_erro)


class SeletorRestricoesTests(unittest.TestCase):
    def setUp(self):
        self.agora = AGORA
        self.cfg = deepcopy(catalogo.PADRAO)
        for conta, dados in self.cfg["contas"].items():
            dados["ligada"] = conta in ("conta1", "conta3")
        self.leituras = {
            conta: {
                "janela": janela,
                "janela_vira": self.agora + timedelta(hours=3),
                "semana": 0.0,
                "semana_vira": self.agora + timedelta(days=5),
                "lido_em": self.agora,
                "valida": True,
                "motivo": "",
            }
            for conta, janela in (("conta1", 0.10), ("conta3", 0.30))
        }

    def _escolher(self, tarefa="minuciosa"):
        return seletor.escolher(
            tarefa,
            interativo=True,
            agora=self.agora,
            cfg=self.cfg,
            leituras=self.leituras,
            inventario={},
            custo=lambda m, t, c: {"janela": 0.10, "semana": 0.02},
        )

    def test_configuracao_antiga_sem_campos_novos_continua_valida(self):
        antiga = deepcopy(catalogo.PADRAO)
        antiga.pop("ofertas_desligadas", None)
        self.assertEqual([], catalogo.validar(antiga))
        self.cfg.pop("ofertas_desligadas", None)
        self.assertTrue(self._escolher()["ok"])

    def test_ofertas_desligadas_sao_ignoradas(self):
        primeira = self._escolher()["conta"]
        outra = "conta3" if primeira == "conta1" else "conta1"
        self.cfg["ofertas_desligadas"] = [f"{primeira}/opus"]
        self.assertEqual([], catalogo.validar(self.cfg))
        escolha = self._escolher()
        self.assertEqual((outra, "opus"), (escolha["conta"], escolha["modelo"]))
        self.assertNotIn((primeira, "opus"), catalogo.ofertas(self.cfg, "minuciosa", {}))

        invalida = deepcopy(self.cfg)
        invalida["ofertas_desligadas"] = ["sem_barra"]
        self.assertTrue(any("oferta" in e for e in catalogo.validar(invalida)))

    def test_modelos_por_conta_limita_ofertas(self):
        self.cfg["contas"]["conta3"]["modelos"] = ["sonnet", "haiku"]
        self.assertEqual([], catalogo.validar(self.cfg))
        escolha = self._escolher("minuciosa")
        self.assertEqual(("conta1", "opus"), (escolha["conta"], escolha["modelo"]))

        invalida = deepcopy(self.cfg)
        invalida["contas"]["conta3"]["modelos"] = ["modelo_que_nao_existe"]
        self.assertTrue(any("modelo_que_nao_existe" in e for e in catalogo.validar(invalida)))

    def test_alias_diario_para_dom(self):
        self.assertEqual("ponta", catalogo.camada_da_tarefa(self.cfg, "diario"))
        self.assertEqual(["ponta"], list(catalogo.camadas_da_tarefa(self.cfg, "diario")))
        escolha = self._escolher("diario")
        self.assertEqual(("ponta", "opus"), (escolha["camada"], escolha["modelo"]))


if __name__ == "__main__":
    unittest.main()
