"""Testes da Fase 5 B1: relógios, sombra, migração de gemini_desligadas e bloqueio por identidade."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import sei_bot  # noqa: F401
import sei_unidades
from jasei import admissao as ADM, antigravity as AG, contas_claude as CC, cota_claude as Q, nucleo as N
from jasei.ia import catalogo, cotas, descoberta, historico, piloto


AGORA = datetime(2026, 12, 9, 14, 0)
NOITE = datetime(2026, 12, 9, 23, 0)


class _PararRelogio(BaseException):
    pass


class B1ContasTests(unittest.TestCase):
    def mock(self, obj, nome, *args, **kwargs):
        return self.enterContext(patch.object(obj, nome, *args, **kwargs))

    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.casa = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.base / "estado").mkdir(parents=True)
        for p in (".claude", ".claude-conta2", ".claude-conta3"):
            (self.casa / p).mkdir()

        self.mock(N, "BASE", new=self.base)
        self.mock(N, "PRIVADO", new=self.base / "privado")
        self.mock(sei_unidades, "BASE", new=self.base)
        self.mock(N, "ATUAL", new=threading.local())
        self.enterContext(patch.dict(N.KILL, ativo=False))
        self.mock(N, "evento")
        self.mock(N, "enviar", return_value=1)
        self.mock(N, "editar", return_value=1)
        self.mock(cotas, "MARGEM_EXTRA", new=0.0)

        self.mock(CC.Path, "home", return_value=self.casa)
        self.mock(CC, "arq", lambda: self.base / "privado" / "contas_claude.json")
        self.mock(CC, "trocou_em", new=0.0)
        self.mock(CC, "_ultima_tentativa", new=0.0)
        self.mock(CC, "_revisto", new=0.0)
        self.mock(CC, "arq_aviso_ia", lambda: self.casa / "_aviso_ia.json")

        self.mock(Q, "AVISAR_CLAUDE", new=False)
        self.enterContext(patch.dict(Q.PLANO, ultima="", ok=None, motivo="", dados={}, rodando=False, avisou="", ts=0.0))

        for nome in ("_RESERVAS", "_DEBITOS", "_POR_IDENT", "_BLOQUEIOS",
                     "_GRUPOS_VERIFICADOS", "_SONDAS_ATIVAS", "_PROXIMA_SONDA"):
            self.mock(piloto, nome, new=getattr(piloto, nome).copy())
        self.mock(piloto, "_DEBITOS_ID", new=0)
        self.mock(piloto, "_DECIDIR", new=None)
        piloto.marcar_reinicio()

        for nome in ("_RESERVAS", "_RECUSAS"):
            self.mock(ADM, nome, new=getattr(ADM, nome).copy())
        self.mock(ADM, "_FALHAS", new={})

        self.mock(descoberta, "ler_inventario", return_value={"contas": {}})
        self.mock(historico, "custo_previsto", return_value={"janela": 0.05, "semana": 0.01})

    def _gravar_contas(self, **extra):
        dados = {
            "perfis": [
                {"id": "conta1", "dir": str(self.casa / ".claude")},
                {"id": "conta2", "dir": str(self.casa / ".claude-conta2")},
                {"id": "conta3", "dir": str(self.casa / ".claude-conta3")},
            ],
            "ativo": "conta1",
            "auto": True,
            "uso": {},
            **extra,
        }
        N._gravar_json_atomico(CC.arq(), dados)
        return dados

    def _uso_valido(self, agora, sessao=0.10, semana=0.10):
        return {
            "sessao_pct": sessao,
            "semana_pct": semana,
            "sessao_reinicia": (agora + timedelta(hours=3)).isoformat(),
            "semana_reinicia": (agora + timedelta(days=4)).isoformat(),
            "lido_em": agora.isoformat(),
        }

    def test_chave_ligada_relogios_nao_chamam_cc_usar_e_mantem_releitura(self):
        piloto.ligar(True)
        self._gravar_contas(uso={
            "conta1": self._uso_valido(AGORA, sessao=0.50),
            "conta2": self._uso_valido(AGORA, sessao=0.0),
        })
        usar = self.mock(CC, "usar")
        atualizar = self.mock(CC, "atualizar_leituras")
        self.mock(CC, "atualizar_gemini")
        self.mock(CC, "esgotada", return_value="limite de 5 h")
        self.mock(Q, "ler_plano_auto", return_value=True)
        self.mock(CC, "ordem", return_value=[{"pid": "conta2", "pode": True, "reta": True}])
        self.mock(CC, "_chave", return_value=(False, datetime.max, datetime.max, 0.0))

        self.assertIsNone(CC.trocar_se_esgotada(AGORA))
        self.assertEqual(CC.plano_dia(AGORA, ler_agora=True), "conta1")
        self.assertEqual(CC.plano_noite(NOITE, ler_agora=True), [])
        with patch.object(Q, "periodo_atual", return_value="noturna"):
            self.assertIsNone(CC.rever_noite(NOITE))
        self.assertEqual(Q.reta_de_alguma_conta(AGORA), "Conta 2")

        trocar = self.mock(CC, "trocar_se_esgotada")
        self.mock(Q, "assinatura_login", return_value=(0, ""))
        self.mock(Q, "conferir_conta")
        self.mock(CC, "virada_5h_relogio")
        self.mock(CC, "plano_dia_relogio")
        self.mock(Q.time, "sleep", side_effect=_PararRelogio)
        with self.assertRaises(_PararRelogio):
            Q.relogio_conta()

        usar.assert_not_called()
        trocar.assert_not_called()
        self.assertEqual(atualizar.call_count, 3)

    def test_chave_ligada_sombra_nao_grava(self):
        piloto.ligar(True)
        self._gravar_contas()
        with ADM.chamada("chamada_claude", "analise", "conta1", previsto=0.2):
            pass
        ADM.observar("chamada_claude", "analise", False, "conta1", "teto", previsto=0.2)
        ADM.marcar_leitura("conta1", falhou=True)
        CC.guardar_uso("conta1", {"sessao_pct": 0.1})

        self.assertFalse((self.base / "estado" / "_admissao_sombra.jsonl").exists())
        self.assertEqual(ADM._FALHAS, {})

    def test_chave_desligada_preserva_comportamento_antigo(self):
        piloto.ligar(False)
        self._gravar_contas(uso={
            "conta1": self._uso_valido(AGORA, sessao=0.50),
            "conta2": self._uso_valido(AGORA, sessao=0.0),
        })

        def usar_sim(pid, por=""):
            d = CC.ler()
            d["ativo"] = pid
            CC._gravar(d)
            return True, ""

        usar = self.mock(CC, "usar", side_effect=usar_sim)
        self.mock(CC, "esgotada", side_effect=lambda *a, **k: "cheia" if CC.ativo() == "conta1" else "")
        self.mock(Q, "ler_plano_auto", return_value=True)
        self.mock(CC, "_bloqueada_salva", return_value=False)
        self.mock(CC, "ler_todas")
        self.mock(Q, "periodo_atual", return_value="geral")
        self.assertEqual(CC.trocar_se_esgotada(AGORA), "conta2")
        usar.assert_called_once()

        usar.reset_mock()
        reg = CC.ler()
        reg["uso"]["conta1"]["sessao_pct"] = 0.0
        reg["uso"]["conta2"]["sessao_pct"] = 0.50
        CC._gravar(reg)
        self.mock(CC, "identidade", return_value={"email": "a@x.com"})
        self.mock(CC, "leitura_vale", return_value=True)
        self.mock(N, "AGY_MODO", new="desligado")
        self.assertEqual(CC.plano_dia(AGORA, ler_agora=False), "conta1")
        usar.assert_called_once_with("conta1", por="plano do dia")

        trocar = self.mock(CC, "trocar_se_esgotada")
        self.mock(Q, "assinatura_login", return_value=(0, ""))
        self.mock(Q, "conferir_conta")
        self.mock(CC, "virada_5h_relogio")
        self.mock(CC, "plano_dia_relogio")
        self.mock(Q.time, "sleep", side_effect=_PararRelogio)
        with self.assertRaises(_PararRelogio):
            Q.relogio_conta()
        trocar.assert_called_once()

        with patch.object(ADM, "_contas", return_value={}):
            with ADM.chamada("chamada_claude", "analise", "conta1", previsto=0.2):
                pass
            ADM.observar("chamada_claude", "analise", False, "conta1", "teto", previsto=0.2)
        ADM.marcar_leitura("conta1", falhou=True)
        self.assertTrue((self.base / "estado" / "_admissao_sombra.jsonl").exists())
        self.assertIn("conta1", ADM._FALHAS)

    def test_legado_preserva_teto_e_rele_virada_com_identidade_divergente(self):
        self.mock(CC, "identidade", return_value={"email": "atual@example.test"})
        uso = {**self._uso_valido(AGORA - timedelta(hours=4), semana=0.80), "email": "anterior@example.test"}
        self._gravar_contas(uso={"conta1": uso}, restricoes={
            "conta1": {"ate": (AGORA + timedelta(hours=1)).isoformat(), "semana_max": 0.50}})
        self.assertIn("regra temporária", CC.restricao("conta1", AGORA))
        self.mock(CC, "_ultima_virada_lida", new=0)
        self.mock(CC, "_VIRADA_TENTADA", new={})
        rele = self.mock(CC, "ler_todas", return_value=True)
        self.assertTrue(CC.virada_5h_relogio(AGORA))
        rele.assert_called_once_with(notificar=False)

    def test_legado_com_perfil_usa_cota_ativa_ou_secundaria_sem_grupo(self):
        self._gravar_contas()
        ler_cota = self.mock(Q, "ler_cota", return_value={"bloqueado_ate": (AGORA + timedelta(hours=1)).isoformat()})
        salva = self.mock(CC, "_cota_salva", return_value={})
        self.assertFalse(Q.cota_permite(AGORA, so_limite_real=True, regra_manha=False, perfil="conta1")[0])
        ler_cota.assert_called_once_with()
        self.assertTrue(Q.cota_permite(AGORA, so_limite_real=True, regra_manha=False, perfil="conta2")[0])
        salva.assert_called_once_with("conta2")

    def test_migracao_na_ativacao_preserva_escolha_explicita(self):
        self._gravar_contas(gemini_desligadas=["agy", "agy2"])
        N._gravar_json_atomico(self.base / "estado" / "gestao_ia.json", {"contas": {"agy": {"ligada": True}}})
        piloto.ligar(True)
        cfg = catalogo.ler()
        self.assertTrue(cfg["gemini_desligadas_migradas"])
        self.assertTrue(cfg["contas"]["agy"]["ligada"])
        self.assertFalse(cfg["contas"]["agy2"]["ligada"])

    def test_migracao_usa_estado_legado_da_primeira_ativacao(self):
        self._gravar_contas(gemini_desligadas=["agy"])
        piloto.ligar(False)
        catalogo.ler_piloto()
        self.assertFalse(catalogo.ler().get("gemini_desligadas_migradas"))
        self._gravar_contas(gemini_desligadas=[])
        piloto.ligar(True)
        cfg = catalogo.ler()
        self.assertTrue(cfg["gemini_desligadas_migradas"])
        self.assertTrue(cfg["contas"]["agy"]["ligada"])

    def test_migracao_incompleta_nao_admite_conta_externa(self):
        self._gravar_contas(gemini_desligadas=["agy"])
        self.mock(CC, "_ler_registro", side_effect=ValueError("registro ilegível"))
        piloto.ligar(True)
        self.assertFalse(catalogo.ler().get("gemini_desligadas_migradas"))
        self.mock(AG, "volta_cota", return_value=None)
        self.assertFalse(AG.disponivel("agy"))
        self.assertTrue(piloto.validar_claude("conta1"))
        cfg = catalogo.ler()
        self.assertFalse(piloto._ofertas_candidatas(cfg, "analise", {}, {"contas": ["agy"]}, AGORA, None))

    def test_bloqueio_ativo_sem_registro_de_login_e_transicao_para_legado(self):
        self._gravar_contas()
        c1 = {"email": "c1@example.test", "org": "Org1", "plano": "max"}
        self.mock(CC, "identidade", return_value=c1)
        ate = datetime.now() + timedelta(hours=2)
        Q.gravar_cota({"bloqueado_ate": ate.isoformat(), "bloqueio": "janela"})
        piloto.ligar(True)
        self.assertFalse(Q.cota_permite(so_limite_real=True, regra_manha=False, perfil="conta1")[0])
        Q._arq_conta().write_text("ilegível", encoding="utf-8")
        Q._arq_cota_do_perfil("conta1").unlink()
        self.assertFalse(Q.cota_permite(so_limite_real=True, regra_manha=False, perfil="conta1")[0])

        novo = ate + timedelta(hours=2)
        arq = Q._arq_cota_do_perfil("conta1")
        N._gravar_json_atomico(arq, {"bloqueado_ate": novo.isoformat(), "bloqueio": "semana"})
        piloto.ligar(False)
        self.assertEqual(Q.ler_cota()["bloqueado_ate"], novo.isoformat())

    def test_troca_de_login_nao_sobrescreve_bloqueio_do_piloto(self):
        self._gravar_contas()
        c1 = {"email": "c1@example.test", "org": "Org1", "plano": "max"}
        c2 = {"email": "c2@example.test", "org": "Org2", "plano": "max"}
        N._gravar_json_atomico(Q._arq_conta(), c1)
        self.mock(CC, "identidade", side_effect=lambda pid: c1 if pid == "conta1" else c2)
        self.mock(Q, "ARQ_CLAUDE", new=self.base / "claude.json")
        self.mock(Q, "conta_logada", return_value=c2)
        self.mock(Q, "ler_plano_auto")
        piloto.ligar(True)
        Q.gravar_cota({"fim": "global antiga"})
        ate = (datetime.now() + timedelta(hours=3)).isoformat()
        N._gravar_json_atomico(Q.arq_cota_de(c1), {"bloqueado_ate": ate, "bloqueio": "semana"})
        Q.conferir_conta(silencioso=True)
        self.assertEqual(Q.cota_por_identidade("conta1")["bloqueado_ate"], ate)

    def test_migracao_gemini_desligadas_idempotente_e_piloto_respeita_catalogo(self):
        perfil = self.casa / ".claude-conta2"
        (perfil / ".claude.json").write_text('{"oauthAccount":{"emailAddress":"c2@example.test"}}')
        (perfil / ".credentials.json").write_text('{"claudeAiOauth":{"accessToken":"simulado"}}')
        self._gravar_contas(gemini_desligadas=["conta2", "agy2"])
        self.assertTrue(catalogo.migrar_desligamentos())

        cfg = catalogo.ler()
        self.assertTrue(cfg["gemini_desligadas_migradas"])
        self.assertFalse(cfg["contas"]["conta2"]["ligada"])
        self.assertFalse(cfg["contas"]["agy2"]["ligada"])
        self.assertTrue(cfg["contas"]["conta1"]["ligada"])

        # Admin reabilita conta2 e desabilita conta3 no catálogo; segunda migração não sobrescreve.
        cfg["contas"]["conta2"]["ligada"] = True
        cfg["contas"]["conta3"]["ligada"] = False
        catalogo.gravar(cfg)
        self.assertFalse(catalogo.migrar_desligamentos())
        cfg2 = catalogo.ler()
        self.assertTrue(cfg2["contas"]["conta2"]["ligada"])
        self.assertFalse(cfg2["contas"]["conta3"]["ligada"])

        piloto.ligar(True)
        self.mock(cotas, "leituras", return_value={
            "conta2": {"janela": 0.10, "janela_vira": AGORA + timedelta(hours=3),
                       "semana": 0.10, "semana_vira": AGORA + timedelta(days=4),
                       "lido_em": AGORA, "valida": True, "motivo": ""},
            "conta3": {"janela": 0.10, "janela_vira": AGORA + timedelta(hours=3),
                       "semana": 0.10, "semana_vira": AGORA + timedelta(days=4),
                       "lido_em": AGORA, "valida": True, "motivo": ""},
        })
        d2 = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes={"contas": ["conta2"]})
        self.assertTrue(d2["ok"], d2)
        piloto.liberar(d2["ident"])
        self.assertEqual(piloto.validar_claude("conta2"), "")

        d3 = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes={"contas": ["conta3"]})
        self.assertFalse(d3["ok"])
        self.assertFalse(AG.disponivel("agy2"))

    def test_bloqueio_de_conta_nao_ativa_e_respeitado_e_escrita_independe_da_ativa(self):
        for p in (".claude", ".claude-conta2", ".claude-conta3"):
            (self.casa / p / ".credentials.json").write_text('{"claudeAiOauth":{"accessToken":"simulado"}}')
        (self.casa / ".claude.json").write_text(json.dumps(
            {"oauthAccount": {"emailAddress": "c1@example.test", "organizationName": "Org1"}}), encoding="utf-8")
        (self.casa / ".claude-conta2" / ".claude.json").write_text(json.dumps(
            {"oauthAccount": {"emailAddress": "c2@example.test", "organizationName": "Org2"}}), encoding="utf-8")
        (self.casa / ".claude-conta3" / ".claude.json").write_text(json.dumps(
            {"oauthAccount": {"emailAddress": "c3@example.test", "organizationName": "Org3"}}), encoding="utf-8")
        self._gravar_contas(restricoes={"conta3": {"ate": (AGORA + timedelta(hours=5)).isoformat(), "so_noite": True}})
        piloto.ligar(True)

        class Relogio(datetime):
            @classmethod
            def now(cls, tz=None):
                return AGORA if tz is None else AGORA.astimezone(tz)

        self.mock(Q, "datetime", new=Relogio)
        self.mock(cotas, "leituras", return_value={
            c: {"janela": 0.10, "janela_vira": AGORA + timedelta(hours=3),
                "semana": 0.10, "semana_vira": AGORA + timedelta(days=4),
                "lido_em": AGORA, "valida": True, "motivo": ""}
            for c in ("conta1", "conta2", "conta3")
        })

        # Conta2 (não ativa) atinge o limite real: grava no arquivo de identidade e não suja ARQ_COTA.
        Q.registrar_uso_claude(
            AGORA.timestamp(), "You've hit your limit · resets 18:00",
            limite=True, custo=0.1, tipo="analise", perfil="conta2",
        )
        self.assertFalse(Q._arq_cota().exists())
        pode2, _ = Q.cota_permite(AGORA, so_limite_real=True, regra_manha=False, perfil="conta2")
        self.assertFalse(pode2)
        self.assertTrue(piloto.validar_claude("conta2"))

        d_bloq = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes={"contas": ["conta2"]})
        self.assertFalse(d_bloq["ok"])
        self.assertEqual(d_bloq["espera_ate"], datetime(2026, 12, 9, 18, 0))

        # Conta1 (ativa) continua admitida normalmente.
        d1 = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes={"contas": ["conta1"]})
        self.assertTrue(d1["ok"], d1)
        piloto.liberar(d1["ident"])

        # Conta1 registra limite via perfil="conta1": grava por identidade e segue bloqueada mesmo se CC.ativo() mudar.
        Q.registrar_uso_claude(
            AGORA.timestamp(), "You've hit your limit · resets 17:00",
            limite=True, custo=0.1, tipo="analise", perfil="conta1",
        )
        reg = CC.ler()
        reg["ativo"] = "conta2"
        CC._gravar(reg)
        pode1, _ = Q.cota_permite(AGORA, so_limite_real=True, regra_manha=False, perfil="conta1")
        self.assertFalse(pode1)

        # Restrição temporária (so_noite=True) em conta3 (não ativa) também é respeitada.
        pode3, motivo3 = Q.cota_permite(AGORA, so_limite_real=True, regra_manha=False, perfil="conta3")
        self.assertFalse(pode3)
        self.assertIn("regra temporária", motivo3)
        d3 = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes={"contas": ["conta3"]})
        self.assertFalse(d3["ok"])
        self.assertEqual(d3["espera_ate"], AGORA + timedelta(hours=5))


if __name__ == "__main__":
    unittest.main()
