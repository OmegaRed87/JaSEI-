"""Testes da Fase 4 Parte A: migração, grupo de cota, porte, leitura sob demanda, repetição e restrições."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
from threading import Barrier, Event
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import sei_bot  # noqa: F401
from jasei import analise as AN, antigravity as AG, contas_claude as CC, cota_claude as Q, nucleo as N
from jasei.ia import admin, catalogo, cotas, descoberta, historico, piloto, seletor


AGORA = datetime(2026, 12, 9, 14, 0)
IDENTIDADE_CLAUDE = CC.identidade
IDENTIDADE_AG = AG.identidade
CREDENCIAL_CLAUDE = CC.tem_credencial
CREDENCIAL_AG = AG.tem_credencial_agy


class BaseF4Tests(unittest.TestCase):
    def mock(self, obj, nome, *args, **kwargs):
        return self.enterContext(patch.object(obj, nome, *args, **kwargs))

    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.base / "estado").mkdir(parents=True)
        self.mock(N, "BASE", new=self.base)
        self.mock(N, "PRIVADO", new=self.base / "privado")
        self.mock(N, "evento")
        self.mock(N, "registrar")
        self.mock(N, "enviar", return_value=1)
        self.mock(N, "editar", return_value=1)
        self.mock(N, "tarefa_interrompida", return_value=False)
        self.enterContext(patch.dict(N.KILL, ativo=False))
        self.enterContext(patch.object(piloto, "_DEBITOS", {}))
        self.enterContext(patch.object(piloto, "_RESERVAS", {}))
        self.enterContext(patch.object(piloto, "_POR_IDENT", {}))
        self.enterContext(patch.object(piloto, "_BLOQUEIOS", {}))
        piloto.marcar_reinicio()
        self.mock(CC, "arq", lambda: self.base / "privado" / "contas_claude.json")
        for provedor in (CC, AG):
            self.mock(provedor, "identidade", return_value={}, side_effect=lambda c: {"email": f"{c}@example.com"})
        self.mock(CC, "tem_credencial", return_value=True)
        self.mock(AG, "tem_credencial_agy", return_value=True)
        self.mock(AG, "ligada", return_value=True)
        self.mock(CC, "ligado", return_value=True)
        self.mock(descoberta, "ler_inventario", return_value={"contas": {}})


class MigracaoECatalogoTests(BaseF4Tests):

    def test_catalogo_migra_v2_e_preserva_as_escolhas_do_dono(self):
        arq = self.base / "estado" / "gestao_ia.json"
        antigo = {
            "versao": 2,
            "camadas": {"padrao": ["astra63", "neon", "astra", "extra", "sol", "extra"],
                        "ponta": ["opus", "extra", "carbon"]},
            "tarefas": {"revisao": "ponta", "triagem": "ponta", "minuciosa": "padrao", "customizada": "ponta",
                        "analise": "dia", "customizada_antiga": "complexa"},
            "contas": {"codex6": {"fabricante": "codex", "ligada": False, "capacidade": 0.8}},
            "modelos": {"extra": {"fabricante": "codex", "id_cli": "extra", "ligado": True},
                        "astra": {"ligado": False}},
            "ofertas_desligadas": ["codex/terra"], "novos_ignorados": ["outro"],
        }
        arq.write_text(json.dumps(antigo))
        with patch.object(N, "_gravar_json_atomico", side_effect=OSError("disco cheio")):
            migrado = catalogo.ler()
            self.assertEqual(json.loads(arq.read_text()), antigo)
        with patch.object(N, "_gravar_json_atomico", wraps=N._gravar_json_atomico) as gravar:
            self.assertEqual(catalogo.ler(), migrado)
            self.assertEqual(catalogo.ler(), migrado)
            self.assertEqual(sum(c.args[0] == arq for c in gravar.call_args_list), 1)
        salvo = json.loads(arq.read_text())
        self.assertEqual(salvo["versao"], 3)
        self.assertEqual(salvo["camadas"], {"padrao": ["terra", "neon_medium", "sonnet", "helium", "hydrogen", "extra"],
                                           "ponta": ["astra63", "opus", "neon", "extra"]})
        self.assertEqual(salvo["tarefas"], {**catalogo.PADRAO["tarefas"], "triagem": "ponta", "minuciosa": "padrao",
                                           "customizada": "ponta", "customizada_antiga": "padrao"})
        for campo in ("contas", "modelos", "ofertas_desligadas", "novos_ignorados"):
            self.assertEqual(salvo[campo], antigo[campo])

    def test_migracao_acrescenta_neon_medium_so_a_gemini_com_neon_e_inventario(self):
        arq = self.base / "estado" / "gestao_ia.json"
        arq.write_text(json.dumps({"versao": 2, "contas": {
            "agy": {"modelos": ["neon", "hydrogen"]}, "agy2": {"modelos": ["neon"]},
            "agy3": {"fabricante": "gemini", "ligada": True, "capacidade": 1, "modelos": ["hydrogen"]},
            "codex": {"modelos": ["terra"]},
        }}))
        medium = "Gemini Neon (Medium)"
        inventario = {"contas": {c: {"modelos": [medium]} for c in ("agy", "agy3", "codex")}}
        (self.base / "estado" / "gestao_ia_inventario.json").write_text(json.dumps(inventario))
        cfg = catalogo.ler()
        self.assertEqual(cfg["contas"]["agy"]["modelos"], ["neon", "hydrogen", "neon_medium"])
        self.assertEqual(cfg["contas"]["agy2"]["modelos"], ["neon"])
        self.assertEqual(cfg["contas"]["agy3"]["modelos"], ["hydrogen"])
        self.assertEqual(cfg["contas"]["codex"]["modelos"], ["terra"])
        self.assertIn(("agy", "neon_medium"), catalogo.ofertas(cfg, "analise", inventario))
        self.assertIn("neon_medium", json.loads(arq.read_text())["contas"]["agy"]["modelos"])

    def test_catalogo_migra_v1_uma_vez_preservando_ajustes(self):
        antigo = {
            "versao": 1, "modo": "ativo", "camadas": {"economica": ["haiku"], "dia": ["sonnet"]},
            "tarefas": {"triagem": "economica", "analise_empreendimento": "complexa", "plano": "planejamento"},
            "economica_liberada": ["triagem"], "tetos": {},
            "contas": {"agy2": {"capacidade": 1.5, "ligada": False}},
            "modelos": {"astra63": {"esforco": "high"},
                        "extra": {"fabricante": "codex", "id_cli": "extra", "ligado": True}},
            "ofertas_desligadas": ["codex/astra63"], "novos": ["futuro"], "novos_ignorados": ["ignorado"],
        }
        arq = self.base / "estado" / "gestao_ia.json"
        arq.write_text(json.dumps(antigo), encoding="utf-8")

        with patch.object(N, "_gravar_json_atomico", wraps=N._gravar_json_atomico) as gravar:
            lido = catalogo.ler()
            self.assertEqual(lido, catalogo.ler())
            self.assertEqual(sum(c.args[0] == arq for c in gravar.call_args_list), 1)
        salvo = json.loads(arq.read_text())
        self.assertEqual(salvo["versao"], 3)
        self.assertEqual(salvo["camadas"]["padrao"], catalogo.PADRAO["camadas"]["padrao"])   # 13/12: haiku saiu de propósito
        self.assertEqual(salvo["camadas"]["ponta"], catalogo.PADRAO["camadas"]["ponta"])
        self.assertEqual(salvo["tarefas"], catalogo.PADRAO["tarefas"])
        self.assertNotIn("economica_liberada", salvo)
        self.assertEqual(lido["modelos"]["astra63"]["id_cli"], "gpt-6.3-astra")
        self.assertEqual(lido["modelos"]["astra63"]["esforco"], "high")
        self.assertEqual(lido["modelos"]["extra"], antigo["modelos"]["extra"])
        for campo in ("modo", "ofertas_desligadas", "novos", "novos_ignorados"):
            self.assertEqual(lido[campo], antigo[campo])
        self.assertFalse(lido["contas"]["agy2"]["ligada"])
        self.assertEqual(lido["contas"]["agy2"]["capacidade"], 1.5)
        self.assertEqual(catalogo.camada_da_tarefa(lido, "analise_economica"), "padrao")
        self.assertEqual(catalogo.camada_da_tarefa(lido, "plano"), "ponta")
        lido["tetos"].pop("lote_dia", None)
        self.assertEqual(catalogo.validar(lido), [])

    def test_catalogo_reutiliza_id_cli_e_conserva_extras_e_desligamentos(self):
        chave = "gpt_6_3_astra"
        antigo = {
            "versao": 1,
            "modelos": {
                chave: {"fabricante": "codex", "id_cli": "gpt-6.3-astra", "ligado": False},
                "extra": {"fabricante": "codex", "id_cli": "extra", "ligado": True},
                "antigo": {"fabricante": "codex", "id_cli": "antigo", "ligado": False},
            },
            "camadas": {"complexa": ["extra"], "planejamento": [chave], "dia": ["antigo"]},
            "ofertas_desligadas": [f"codex/{chave}"],
        }
        arq = self.base / "estado" / "gestao_ia.json"
        arq.write_text(json.dumps(antigo))
        for cfg in (catalogo.ler(), catalogo.ler()):
            self.assertNotIn("astra63", cfg["modelos"])
            self.assertEqual(cfg["camadas"]["padrao"][0], "terra")
            self.assertEqual(cfg["camadas"]["ponta"][0], chave)
            self.assertEqual(cfg["camadas"]["ponta"][-1], "extra")
            self.assertEqual(cfg["camadas"]["padrao"][-1], "antigo")
            self.assertEqual(cfg["ofertas_desligadas"], antigo["ofertas_desligadas"])
            self.assertIn(("codex", "extra"), catalogo.ofertas(cfg, "minuciosa", {}))
            for tarefa in ("analise", "minuciosa"):
                self.assertFalse({chave, "antigo"} & {m for _, m in catalogo.ofertas(cfg, tarefa, {})})
            cfg["modelos"][chave]["ligado"] = True
            self.assertNotIn(("codex", chave), catalogo.ofertas(cfg, "minuciosa", {}))
            self.assertIn(("codex2", chave), catalogo.ofertas(cfg, "minuciosa", {}))

    def test_catalogo_em_memoria_preserva_ajustes_ate_gravar_a_migracao(self):
        antigo = {"versao": 1, "contas": {"codex": {"ligada": False}},
                  "ofertas_desligadas": ["agy/neon"]}
        arq = self.base / "estado" / "gestao_ia.json"
        arq.write_text(json.dumps(antigo))
        self.mock(catalogo, "_identidade_conta", return_value={})
        with patch.object(N, "_gravar_json_atomico", side_effect=OSError("disco cheio")) as gravar:
            primeira = catalogo.ler()
            self.assertEqual(catalogo.ler(), primeira)
            self.assertEqual(gravar.call_count, 2)
            self.assertEqual(json.loads(arq.read_text()), antigo)
            self.assertEqual(catalogo.ultimo_erro, "disco cheio")
        N.evento.assert_called_once_with("erro", onde="migracao_catalogo_ia", erro="disco cheio")
        self.assertFalse(primeira["contas"]["codex"]["ligada"])
        self.assertEqual(primeira["ofertas_desligadas"], ["agy/neon"])
        self.assertEqual(catalogo.ler(), primeira)
        self.assertEqual(json.loads(arq.read_text())["versao"], 3)
        self.assertIsNone(catalogo.ultimo_erro)


class GrupoCotaTests(BaseF4Tests):
    def _cfg_so_agy(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["gemini_desligadas_migradas"] = True
        for c, d in cfg["contas"].items():
            d["ligada"] = c in ("agy", "agy2")
        return cfg

    def test_mesmo_email_agrupa_agy_e_agy2_na_leitura_e_no_admin(self):
        cfg = self._cfg_so_agy()
        (self.base / "estado" / "gestao_ia.json").write_text(json.dumps(cfg), encoding="utf-8")
        AG.identidade.side_effect = lambda c: (
            {"email": "mesmo@gmail.com", "org": "Google"} if c in ("agy", "agy2") else {}
        )

        lido = catalogo.ler()
        self.assertEqual(catalogo.grupo_cota(lido, "agy"), "agy")
        self.assertEqual(catalogo.grupo_cota(lido, "agy2"), "agy")

        self.mock(N, "ATUAL", new=SimpleNamespace(chat=1001, msg_id=None))
        self.mock(admin.US, "nivel_de", return_value="admin")
        self.mock(cotas, "leituras", return_value={})
        admin.tela(agora=AGORA)
        texto = N.enviar.call_args.args[0]
        self.assertIn("Compartilha o limite com Gemini 1", texto)

    def test_reserva_em_uma_reduz_folga_da_outra_e_historico_registra_slot_fisico(self):
        cfg = self._cfg_so_agy()
        cfg["contas"]["agy"]["grupo_cota"] = "agy"
        cfg["contas"]["agy2"]["grupo_cota"] = "agy"
        self.mock(catalogo, "ler", return_value=cfg)

        # Só agy tem leitura; agy2 herda a leitura mais recente do grupo e capacidade continua 1.0 (não soma 2.0).
        leituras_grupo = {
            "agy": {
                "janela": 0.40,
                "janela_vira": AGORA + timedelta(hours=3),
                "semana": 0.10,
                "semana_vira": AGORA + timedelta(days=4),
                "lido_em": AGORA - timedelta(minutes=1),
                "valida": True,
                "motivo": "",
                "grupo": "Gemini Models",
            },
        }
        self.mock(cotas, "leituras", return_value=leituras_grupo)
        # inventário: agy tem só hydrogen; agy2 tem só neon -> ambas ofertam na camada dia (neon e hydrogen).
        self.mock(descoberta, "ler_inventario", return_value={
            "contas": {
                "agy": {"modelos": ["Gemini Hydrogen (High)"]},
                "agy2": {"modelos": ["Gemini Neon (Medium)"]},
            }
        })
        self.mock(historico, "custo_previsto", side_effect=lambda modelo, *a, **k: (
            {"janela": 0.10, "semana": 0.02} if modelo == "neon_medium" else {"janela": 0.04, "semana": 0.01}))
        # Neon reserva 0.10 da janela para o grupo, cujo teto interativo é 0.99.
        with piloto.chamada("analise", interativo=True, agora=AGORA, restricoes={"contas": ["agy2"]}) as d1:
            self.assertTrue(d1["ok"])
            self.assertEqual(d1["conta"], "agy2")
            self.assertEqual(d1["modelo"], "neon_medium")   # 13/12: Neon Medium na padrão
            self.assertEqual(d1["grupo_cota"], "agy")

            # Leitura 0.88 + reserva 0.10 + Hydrogen 0.04 ultrapassam 0.99.
            leituras_grupo["agy"]["janela"] = 0.88
            d2 = piloto.decidir("analise", interativo=True, agora=AGORA)
            self.assertFalse(d2["ok"], d2)
            self.assertIn("agy/hydrogen", d2["descartes"])

            d1["resultado"] = "ok"
        ev = historico.ler()[-1]
        self.assertEqual(ev["conta"], "agy2")

    def test_bloqueio_ate_virada_vale_para_as_duas_contas_do_grupo(self):
        cfg = self._cfg_so_agy()
        cfg["contas"]["agy"]["grupo_cota"] = "agy"
        cfg["contas"]["agy2"]["grupo_cota"] = "agy"
        self.mock(catalogo, "ler", return_value=cfg)
        volta = AGORA + timedelta(hours=2)
        N._gravar_json_atomico(self.base / "estado" / AG.ARQ_COTA, {"agy": volta.isoformat()})

        self.mock(cotas, "leituras", return_value={
            "agy": {
                "janela": 0.10, "janela_vira": AGORA + timedelta(hours=3),
                "semana": 0.10, "semana_vira": AGORA + timedelta(days=4),
                "lido_em": AGORA, "valida": True, "motivo": "", "grupo": "Gemini Models",
            },
        })
        self.assertEqual(AG.volta_cota("agy", AGORA), volta)
        self.assertEqual(AG.volta_cota("agy2", AGORA), volta)
        d = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes={"contas": ["agy2"]})
        self.assertFalse(d["ok"])
        self.assertEqual(d["espera_ate"], volta)

    def test_bloqueio_legado_sem_login_ou_leitura_nao_contamina_grupo(self):
        cfg = self._cfg_so_agy()
        for conta, dados in cfg["contas"].items():
            dados["ligada"] = conta in ("codex", "codex2")
        cfg["contas"]["codex2"]["grupo_cota"] = "codex"
        self.mock(catalogo, "ler", return_value=cfg)
        self.mock(AG, "datetime", wraps=datetime).now.return_value = AGORA
        volta = AGORA + timedelta(hours=2)
        caminho = self.base / "estado" / AG.ARQ_COTA
        N._gravar_json_atomico(caminho, {"codex2": volta.isoformat()})
        valida = {"janela": 0.1, "janela_vira": AGORA + timedelta(hours=3),
                  "semana": 0.1, "semana_vira": AGORA + timedelta(days=4), "lido_em": AGORA, "valida": True}
        leituras = self.mock(cotas, "leituras")
        for tem_login, leitura_vizinha in ((False, valida), (True, None), (True, {**valida, "valida": False})):
            with self.subTest(tem_login=tem_login, leitura_vizinha=leitura_vizinha):
                AG.identidade.side_effect = lambda c: (
                    {"email": f"{c}@example.com"} if c == "codex" or tem_login else {})
                leituras.return_value = {"codex": valida}
                if leitura_vizinha is not None:
                    leituras.return_value["codex2"] = leitura_vizinha
                d = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes={"contas": ["codex"]})
                self.assertTrue(d["ok"], d)
                piloto.liberar(d["ident"])
                self.assertIsNone(AG.volta_cota("codex", AGORA, cfg=cfg))
                self.assertTrue(AG.disponivel("codex", cfg=cfg))

        grupo = json.dumps(("codex", "codex", ""))
        N._gravar_json_atomico(caminho, {grupo: volta.isoformat()})
        d = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes={"contas": ["codex"]})
        self.assertFalse(d["ok"], d)
        self.assertEqual(d["espera_ate"], volta)
        self.assertFalse(AG.disponivel("codex", cfg=cfg))

    def test_login_fisico_e_exigido_tambem_do_claude_e_gemini(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["gemini_desligadas_migradas"] = True
        self.mock(catalogo, "ler", return_value=cfg)
        AG.identidade.side_effect = CC.identidade.side_effect = None
        valida = {"janela": 0.1, "semana": 0.1, "lido_em": AGORA, "valida": True}
        self.mock(cotas, "leituras", return_value={"conta1": valida, "agy": valida})
        sonda = self.mock(piloto, "_renovar_sonda")
        for conta in ("conta1", "agy"):
            with self.subTest(conta=conta):
                d = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes={"contas": [conta]})
                self.assertFalse(d["ok"], d)
                self.assertIsNone(d["espera_ate"])
        sonda.assert_not_called()

    def test_bloqueio_legado_do_claude_sem_login_nao_contamina_grupo(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["gemini_desligadas_migradas"] = True
        cfg["contas"]["conta2"]["grupo_cota"] = "conta1"
        self.mock(catalogo, "ler", return_value=cfg)
        CC.identidade.side_effect = lambda c: {"email": "conta1@example.com"} if c == "conta1" else {}
        valida = {"janela": 0.1, "janela_vira": AGORA + timedelta(hours=3),
                  "semana": 0.1, "semana_vira": AGORA + timedelta(days=4), "lido_em": AGORA, "valida": True}
        self.mock(cotas, "leituras", return_value={"conta1": valida, "conta2": valida})
        volta = AGORA + timedelta(hours=2)
        N._gravar_json_atomico(Q._arq_cota_perfil_fallback("conta2"), {"bloqueado_ate": volta.isoformat()})
        d = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes={"contas": ["conta1"]})
        self.assertTrue(d["ok"], d)
        piloto.liberar(d["ident"])
        self.assertTrue(Q.limite_real_do_perfil("conta1", AGORA)[0])

    def test_grupos_de_modelo_independentes_e_troca_de_identidade(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["gemini_desligadas_migradas"] = True
        for c, d in cfg["contas"].items():
            d["ligada"] = c == "agy"
        cfg["modelos"]["claude_agy"] = {
            "fabricante": "gemini",
            "id_cli": "Claude 4 Sonnet",
            "grupo": "Claude and GPT models",
            "ligado": True,
        }
        cfg["camadas"]["padrao"] = ["neon", "claude_agy"]
        self.mock(catalogo, "ler", return_value=cfg)

        uso_reg = {
            "uso": {
                "agy": {
                    "sessao_pct": 0.95, "sessao_reinicia": (AGORA + timedelta(hours=2)).isoformat(),
                    "semana_pct": 0.20, "semana_reinicia": (AGORA + timedelta(days=4)).isoformat(),
                    "lido_em": AGORA.isoformat(), "email": "u1@gmail.com", "org": "Google",
                    "grupo": "Gemini Models",
                },
            },
            "uso_grupos": {
                "agy": {
                    "Gemini Models": {
                        "sessao_pct": 0.95, "sessao_reinicia": (AGORA + timedelta(hours=2)).isoformat(),
                        "semana_pct": 0.20, "semana_reinicia": (AGORA + timedelta(days=4)).isoformat(),
                        "lido_em": AGORA.isoformat(), "email": "u1@gmail.com", "org": "Google",
                        "grupo": "Gemini Models",
                    },
                    "Claude and GPT models": {
                        "sessao_pct": 0.10, "sessao_reinicia": (AGORA + timedelta(hours=2)).isoformat(),
                        "semana_pct": 0.10, "semana_reinicia": (AGORA + timedelta(days=4)).isoformat(),
                        "lido_em": AGORA.isoformat(), "email": "u1@gmail.com", "org": "Google",
                        "grupo": "Claude and GPT models",
                    },
                },
            },
        }
        self.mock(CC, "ler", return_value=uso_reg)
        AG.identidade.side_effect = None
        AG.identidade.return_value = {"email": "u1@gmail.com", "org": "Google"}
        leituras = cotas.leituras(AGORA)
        r = seletor.escolher("analise", interativo=True, agora=AGORA, cfg=cfg, leituras=leituras,
                             inventario={}, custo=lambda m, t, c: {"janela": 0.05, "semana": 0.01})
        self.assertTrue(r["ok"])
        self.assertEqual(r["modelo"], "claude_agy")

        # Troca de identidade invalida a leitura anterior.
        AG.identidade.return_value = {"email": "outro@gmail.com", "org": "Google"}
        leituras_trocadas = cotas.leituras(AGORA)
        self.assertFalse(leituras_trocadas["agy"]["valida"])
        self.assertIn("identidade", leituras_trocadas["agy"]["motivo"])
        self.assertFalse(leituras_trocadas["agy"]["grupos"]["Claude and GPT models"]["valida"])


class PorteHistoricoTests(BaseF4Tests):
    def test_gg_preve_mais_que_p_e_calibra_por_faixa_com_fallback(self):
        p = historico.custo_previsto("opus", "minuciosa", "conta1", 1.0, agora=AGORA,
                                     tamanho={"arquivos": 10, "bytes": 1000, "paginas": 50})
        gg = historico.custo_previsto("opus", "minuciosa", "conta1", 1.0, agora=AGORA,
                                      tamanho={"arquivos": 250, "bytes": 50_000_000, "paginas": 1200})
        self.assertGreater(gg["janela"], p["janela"])
        self.assertGreater(gg["semana"], p["semana"])
        self.assertEqual(p["janela"], 0.19)
        self.assertEqual(gg["janela"], 0.9)  # 0.19 * 6 = 1.14 -> teto 0.9

        # Fallback por bytes quando arquivos falta.
        gg_bytes = historico.custo_previsto("sonnet", "analise", "conta1", 1.0, agora=AGORA,
                                            tamanho={"bytes": 150 * 1024 * 1024})
        p_bytes = historico.custo_previsto("sonnet", "analise", "conta1", 1.0, agora=AGORA,
                                           tamanho={"bytes": 1024 * 1024})
        self.assertGreater(gg_bytes["janela"], p_bytes["janela"])

        # Registros sem porte não entram na faixa "M", mas alimentam a referência geral.
        for i in range(6):
            historico.registrar({
                "t": (AGORA - timedelta(hours=2, minutes=i)).isoformat(),
                "modelo": "sonnet", "tarefa": "analise", "conta": "conta1", "capacidade": 1.0,
                "resultado": "ok",
                "antes": {"janela": 0.10, "semana": 0.10},
                "depois": {"janela": 0.12, "semana": 0.11},
            })
        # Sem amostras na faixa M, usa as medições do mesmo modelo e tarefa.
        m_sem_amostra = historico.custo_previsto("sonnet", "analise", "conta1", 1.0,
                                                 agora=AGORA, tamanho={"arquivos": 50})
        self.assertEqual(m_sem_amostra["janela"], 0.05)
        geral = historico.custo_previsto("sonnet", "analise", "conta1", 1.0, agora=AGORA)
        self.assertEqual(geral["janela"], 0.025)

        # Com medições na faixa M, ela ganha precedência.
        for i in range(5):
            historico.registrar({
                "t": (AGORA - timedelta(hours=1, minutes=i)).isoformat(),
                "modelo": "sonnet", "tarefa": "analise", "conta": "conta1", "capacidade": 1.0,
                "tamanho": {"arquivos": 40}, "resultado": "ok",
                "antes": {"janela": 0.10, "semana": 0.10},
                "depois": {"janela": 0.25, "semana": 0.13},  # delta 0.15 × 1.25
            })
        m_aprendido = historico.custo_previsto("sonnet", "analise", "conta1", 1.0,
                                               agora=AGORA, tamanho={"arquivos": 45})
        self.assertEqual(m_aprendido["janela"], 0.1875)

    def test_concorrente_e_virada_ficam_fora_da_calibracao(self):
        # 6 amostras concorrentes e 6 com virada não devem alterar a previsão (fica na semente 0.08 da faixa M).
        for i in range(6):
            historico.registrar({
                "t": (AGORA - timedelta(minutes=20 + i)).isoformat(),
                "modelo": "sonnet", "tarefa": "analise", "conta": "conta1", "capacidade": 1.0,
                "faixa": "M", "concorrente": True, "resultado": "ok",
                "antes": {"janela": 0.10, "semana": 0.10},
                "depois": {"janela": 0.50, "semana": 0.20},
            })
            historico.registrar({
                "t": (AGORA - timedelta(minutes=10 + i)).isoformat(),
                "modelo": "sonnet", "tarefa": "analise", "conta": "conta1", "capacidade": 1.0,
                "faixa": "M", "virada": True, "resultado": "ok",
                "antes": {"janela": 0.10, "semana": 0.10},
                "depois": {"janela": 0.50, "semana": 0.20},
            })
        prev = historico.custo_previsto("sonnet", "analise", "conta1", 1.0,
                                        agora=AGORA, tamanho={"arquivos": 40})
        self.assertEqual(prev["janela"], 0.08)

    def test_piloto_grava_campos_porte_e_marca_concorrente_no_grupo(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["gemini_desligadas_migradas"] = True
        for c, d in cfg["contas"].items():
            d["ligada"] = c in ("agy", "agy2")
        cfg["contas"]["agy"]["grupo_cota"] = "agy"
        cfg["contas"]["agy2"]["grupo_cota"] = "agy"
        self.mock(catalogo, "ler", return_value=cfg)
        self.mock(cotas, "leituras", return_value={
            "agy": {
                "janela": 0.10, "janela_vira": AGORA + timedelta(hours=3),
                "semana": 0.10, "semana_vira": AGORA + timedelta(days=4),
                "lido_em": AGORA, "valida": True, "motivo": "", "grupo": "Gemini Models",
            }
        })

        barreira = Barrier(2)

        def executar_chamada():
            with piloto.chamada("analise", interativo=True,
                                tamanho={"arquivos": 90, "bytes": 1000, "paginas": 200},
                                agora=AGORA) as d:
                barreira.wait(timeout=5)
                piloto.iniciar(d)
                d["resultado"] = "ok"

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(executar_chamada)
            f2 = pool.submit(executar_chamada)
            f1.result()
            f2.result()

        evs = historico.ler()
        self.assertEqual(len(evs), 2)
        for ev in evs:
            self.assertTrue(ev["concorrente"])
            self.assertEqual(ev["faixa"], "G")
            self.assertEqual(ev["tamanho"], {"arquivos": 90, "bytes": 1000, "paginas": 200})
            self.assertIn("esforco", ev)
            self.assertIn("custo_previsto", ev)
            self.assertIn("duracao_s", ev)


class LeituraSobDemandaTests(BaseF4Tests):
    def _cfg_so_conta1(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["gemini_desligadas_migradas"] = True
        for c, d in cfg["contas"].items():
            d["ligada"] = c == "conta1"
        return cfg

    def test_debito_de_2_pontos_provoca_releitura_e_falha_mantem_debito(self):
        cfg = self._cfg_so_conta1()
        self.mock(catalogo, "ler", return_value=cfg)

        estado_leitura = {
            "janela": 0.10, "janela_vira": AGORA + timedelta(hours=3),
            "semana": 0.10, "semana_vira": AGORA + timedelta(days=4),
            "lido_em": AGORA - timedelta(minutes=2), "valida": True, "motivo": "",
        }
        self.mock(cotas, "leituras", side_effect=lambda *a: {"conta1": dict(estado_leitura)})

        ler_cc = self.mock(CC, "ler_uso")

        # 1ª chamada (custo triagem sonnet = 0.04 >= 0.02): leitura fresca, não sonda antes.
        with piloto.chamada("triagem", interativo=False, agora=AGORA) as d:
            self.assertTrue(d["ok"])
            piloto.iniciar(d)
            d["resultado"] = "ok"
        ler_cc.assert_not_called()

        # Agora há débito acumulado de 0.04 (>= 0.02).
        # Primeiro simulamos falha na releitura: o débito deve permanecer.
        ler_cc.return_value = None
        d_falha = piloto.decidir("triagem", interativo=False, agora=AGORA + timedelta(seconds=10))
        self.assertTrue(d_falha["ok"])
        ler_cc.assert_called_once_with("conta1")
        piloto.liberar(d_falha["ident"])
        self.assertIn(("claude", "conta1", ""), piloto._DEBITOS)

        # Agora simulamos releitura bem-sucedida que atualiza lido_em para depois do fim do débito: reconcilia!
        ler_cc.reset_mock()

        def _atualiza_leitura(conta):
            estado_leitura["janela"] = 0.15
            estado_leitura["lido_em"] = AGORA + timedelta(seconds=20)
            return {"ok": True}

        ler_cc.side_effect = _atualiza_leitura
        d_ok = piloto.decidir("triagem", interativo=False, agora=AGORA + timedelta(seconds=20))
        self.assertTrue(d_ok["ok"])
        ler_cc.assert_called_once_with("conta1")
        piloto.liberar(d_ok["ident"])
        self.assertNotIn(("claude", "conta1", ""), piloto._DEBITOS)

    def test_apos_reinicio_exige_leitura_fresca_antes_da_primeira_nao_interativa(self):
        cfg = self._cfg_so_conta1()
        self.mock(catalogo, "ler", return_value=cfg)

        estado_leitura = {
            "janela": 0.10, "janela_vira": AGORA + timedelta(hours=3),
            "semana": 0.10, "semana_vira": AGORA + timedelta(days=4),
            "lido_em": AGORA - timedelta(minutes=25),  # válida (< 6h), mas não fresca (>= 10 min)
            "valida": True, "motivo": "",
        }
        self.mock(cotas, "leituras", side_effect=lambda *a: {"conta1": dict(estado_leitura)})

        # Se a sonda falhar após reinício, não admite chamada não interativa.
        ler_cc = self.mock(CC, "ler_uso", return_value=None)
        recusada = piloto.decidir("triagem", interativo=False, agora=AGORA)
        self.assertFalse(recusada["ok"])
        ler_cc.assert_called_once_with("conta1")

        # Quando a sonda traz leitura fresca (< 10 min), admite.
        def _sonda_fresca(conta):
            estado_leitura["lido_em"] = AGORA
            return {"ok": True}

        ler_cc.side_effect = _sonda_fresca
        admitida = piloto.decidir("triagem", interativo=False, agora=AGORA + timedelta(seconds=5))
        self.assertTrue(admitida["ok"])
        piloto.liberar(admitida["ident"])

    def test_folga_curta_ou_leitura_incompleta_provoca_releitura(self):
        cfg = self._cfg_so_conta1()
        self.mock(catalogo, "ler", return_value=cfg)

        # Teto diurno 0.40 e uso 0.35 deixam 0.05, abaixo do custo 0.04 mais limiar de releitura 0.02.
        estado_leitura = {
            "janela": 0.35, "janela_vira": AGORA + timedelta(hours=3),
            "semana": 0.10, "semana_vira": AGORA + timedelta(days=4),
            "lido_em": AGORA - timedelta(minutes=2), "valida": True, "motivo": "",
        }
        self.mock(cotas, "leituras", side_effect=lambda *a: {"conta1": dict(estado_leitura)})

        def _sonda(conta):
            estado_leitura["janela"] = 0.33
            estado_leitura["lido_em"] = AGORA
            return {"ok": True}

        ler_cc = self.mock(CC, "ler_uso", side_effect=_sonda)
        d = piloto.decidir("triagem", interativo=False, agora=AGORA)
        self.assertTrue(d["ok"])
        ler_cc.assert_called_once_with("conta1")
        piloto.liberar(d["ident"])


class RepeticaoComandoNegadoTests(BaseF4Tests):
    def _preparar_ambiente_ag(self):
        pasta = self.base / "proc"
        pasta.mkdir()
        (pasta / "para_analise.txt").write_text("autos", encoding="utf-8")
        area = self.base / "area_sim"
        area.mkdir()
        (area / "26_18_000000001-1").mkdir()

        self.mock(AG, "preparar_area", return_value=area)
        self.mock(AG, "pedido", return_value="prompt")
        self.mock(AG, "comando", return_value=["agy-falso"])
        self.mock(AG, "disponivel", return_value=True)
        self.mock(AG, "modelo", return_value="Gemini Hydrogen (High)")
        self.mock(AG, "_avisar_chamada")
        self.mock(N, "chat_de_ia", return_value=0)
        self.mock(AG.sei_unidades, "ativa", return_value="GEREST")
        self.mock(N, "vez_do_claude", side_effect=lambda *a: nullcontext(True))
        tarefa = SimpleNamespace(acompanhados={}, prazo_claude=None, parar=False, inicio=0.0,
                                 proc=None, trava=AG.threading.Lock())
        self.mock(N, "tarefa_atual", return_value=tarefa)
        relogio = [0.0]
        self.mock(AG.time, "monotonic", side_effect=lambda: relogio[0])
        return pasta, relogio

    def test_ultima_leitura_pode_recusar_antes_do_popen_nos_tres_executores(self):
        pasta, _ = self._preparar_ambiente_ag()
        popen = self.mock(AG.subprocess, "Popen")
        self.mock(AN, "comando_claude", return_value=["claude-falso"])
        self.mock(AN, "ambiente_claude", return_value={})
        self.mock(piloto, "no_piloto", return_value=True)
        self.mock(piloto, "_renovar_sonda")
        agora = [AGORA]

        class Relogio(datetime):
            @classmethod
            def now(cls, tz=None):
                return agora[0]

        self.mock(piloto, "datetime", new=Relogio)
        self.mock(historico, "custo_previsto", return_value={"janela": .03, "semana": .01})

        for conta, nova, interativo, motivo in (
            ("codex", {"janela": .98}, True, "acima do teto"),
            ("agy", {"valida": False, "motivo": "leitura inválida"}, True, "leitura inválida"),
            ("conta2", {"semana": 0, "semana_vira": AGORA + timedelta(days=7)}, False, "virada semanal"),
        ):
            with self.subTest(conta=conta):
                agora[0] = AGORA
                cfg = deepcopy(catalogo.PADRAO)
                cfg["gemini_desligadas_migradas"] = True
                for c, dados in cfg["contas"].items():
                    dados["ligada"] = c == conta
                leitura = {"janela": .94, "semana": .02, "lido_em": AGORA, "valida": True,
                           "janela_vira": AGORA + timedelta(hours=1),
                           "semana_vira": AGORA + (timedelta(days=3) if interativo else timedelta(minutes=1))}
                with patch.object(catalogo, "ler_piloto", return_value=cfg), \
                        patch.object(cotas, "leituras", side_effect=lambda *_: {conta: leitura.copy()}):
                    with self.assertRaises(AN.EsperaIA) as recusa:
                        with AN.admitir_ia("analise", interativo=interativo, item="item", etapa="novidades") as d:
                            self.assertTrue(d["ok"])
                            agora[0] += timedelta(minutes=2)
                            leitura.update(nova, lido_em=agora[0])
                            if conta == "conta2":
                                leitura["janela"] = .01  # cabe na nova semana, mas os tetos mudaram
                                with AN.usar_claude_pedido({"area": pasta, "piloto": d}):
                                    AN._executar_claude("Analise", None, N.tarefa_atual())
                            else:
                                AG.rodar("26.18.000000001-1", pasta, "analisar-processo.md", conta=conta,
                                         modelo_pedido=d["id_cli"], decisao_piloto=d)
                    self.assertEqual(recusa.exception.item, "item")
                    self.assertEqual(recusa.exception.etapa, "novidades")
                    self.assertIn(motivo, recusa.exception.motivo)
                    self.assertEqual(piloto._RESERVAS, {})
                    self.assertEqual(piloto._DEBITOS, {})
                    self.assertEqual(historico.ler(), [])
        popen.assert_not_called()

    def test_negado_com_tempo_e_cota_repete_uma_vez(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["gemini_desligadas_migradas"] = True
        for c, d in cfg["contas"].items():
            d["ligada"] = c == "agy"
        self.mock(catalogo, "ler", return_value=cfg)
        leitura = {
            "janela": 0.10, "janela_vira": AGORA + timedelta(hours=3),
            "semana": 0.10, "semana_vira": AGORA + timedelta(days=4),
            "lido_em": AGORA, "valida": True, "motivo": "", "grupo": "Gemini Models",
        }
        self.mock(cotas, "leituras", side_effect=lambda *a: {"agy": dict(leitura)})
        def _sonda(conta, grupo=None):
            leitura.update(janela=0.12, lido_em=AGORA + timedelta(seconds=50))
            return {
                "sessao_pct": leitura["janela"], "semana_pct": leitura["semana"],
                "lido_em": leitura["lido_em"].isoformat(),
            }

        ler_ag = self.mock(AG, "ler_uso", side_effect=_sonda)

        # timeout_s=300: início=0, tent1 gasta 50s (restam 250s >= 100s = 1/3) -> repete uma vez!
        pasta, relogio = self._preparar_ambiente_ag()

        def _comm1(*a, **kw):
            relogio[0] = 50.0
            return ('no output produced, required the "command" permission (auto-denied)', None)

        def _comm2(*a, **kw):
            relogio[0] = 60.0
            return ("ok", None)

        proc1 = MagicMock(returncode=1)
        proc1.poll.return_value = 1
        proc1.communicate.side_effect = _comm1
        proc2 = MagicMock(returncode=0)
        proc2.poll.return_value = 0
        proc2.communicate.side_effect = _comm2
        popen = self.mock(AG.subprocess, "Popen", side_effect=[proc1, proc2])

        with piloto.chamada("analise", interativo=True, agora=AGORA) as d:
            rc, saida, _ = AG.rodar("26.18.000000001-1", pasta, "analisar-processo.md",
                                    conta="agy", decisao_piloto=d, timeout_s=300)
            if rc == 0 and "resultado" in d:
                d["resultado"] = "ok"

        self.assertEqual(rc, 0)
        self.assertEqual(popen.call_count, 2)
        ler_ag.assert_called()
        # Mantém as permissões originais no comando da repetição.
        self.assertEqual(AG.comando.call_count, 2)
        self.assertEqual(piloto._RESERVAS, {})
        evs = historico.ler()
        self.assertEqual([e["resultado"] for e in evs], ["erro", "ok"])

    def test_negado_sem_tempo_nao_abre_outro_subprocesso(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["gemini_desligadas_migradas"] = True
        for c, d in cfg["contas"].items():
            d["ligada"] = c == "agy"
        self.mock(catalogo, "ler", return_value=cfg)
        leitura = {
            "janela": 0.10, "janela_vira": AGORA + timedelta(hours=3),
            "semana": 0.10, "semana_vira": AGORA + timedelta(days=4),
            "lido_em": AGORA, "valida": True, "motivo": "", "grupo": "Gemini Models",
        }
        self.mock(cotas, "leituras", side_effect=lambda *a: {"agy": dict(leitura)})
        self.mock(AG, "ler_uso", return_value={"sessao_pct": 0.12})

        # timeout_s=300: tent1 consome 250s -> restam 50s < 100s (1/3 de 300s) -> não abre 2º subprocesso.
        pasta, relogio = self._preparar_ambiente_ag()

        def _comm1(*a, **kw):
            relogio[0] = 250.0
            return ('no output produced, required the "command" permission (auto-denied)', None)

        proc1 = MagicMock(returncode=1)
        proc1.poll.return_value = 1
        proc1.communicate.side_effect = _comm1
        popen = self.mock(AG.subprocess, "Popen", return_value=proc1)

        with piloto.chamada("analise", interativo=True, agora=AGORA) as d:
            rc, saida, _ = AG.rodar("26.18.000000001-1", pasta, "analisar-processo.md",
                                    conta="agy", decisao_piloto=d, timeout_s=300)

        self.assertNotEqual(rc, 0)
        self.assertIn("comando negado; sem tempo ou cota para repetir", saida)
        self.assertEqual(popen.call_count, 1)
        self.assertEqual(piloto._RESERVAS, {})

    def test_negado_sem_cota_nao_abre_outro_subprocesso(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["gemini_desligadas_migradas"] = True
        for c, d in cfg["contas"].items():
            d["ligada"] = c == "agy"
        self.mock(catalogo, "ler", return_value=cfg)
        estado_uso = {
            "janela": 0.50, "janela_vira": AGORA + timedelta(hours=3),
            "semana": 0.10, "semana_vira": AGORA + timedelta(days=4),
            "lido_em": AGORA, "valida": True, "motivo": "", "grupo": "Gemini Models",
        }
        self.mock(cotas, "leituras", side_effect=lambda *a: {"agy": dict(estado_uso)})

        def _sonda_sem_cota(conta, grupo=None):
            estado_uso["janela"] = 0.99  # no teto após a 1ª tentativa
            estado_uso["lido_em"] = AGORA + timedelta(seconds=20)
            return {
                "sessao_pct": 0.99, "semana_pct": estado_uso["semana"],
                "lido_em": estado_uso["lido_em"].isoformat(),
            }

        self.mock(AG, "ler_uso", side_effect=_sonda_sem_cota)
        pasta, relogio = self._preparar_ambiente_ag()

        def _comm1(*a, **kw):
            relogio[0] = 20.0
            return ('no output produced, required the "command" permission (auto-denied)', None)

        proc1 = MagicMock(returncode=1)
        proc1.poll.return_value = 1
        proc1.communicate.side_effect = _comm1
        popen = self.mock(AG.subprocess, "Popen", return_value=proc1)

        with piloto.chamada("analise", interativo=True, agora=AGORA) as d:
            rc, saida, _ = AG.rodar("26.18.000000001-1", pasta, "analisar-processo.md",
                                    conta="agy", decisao_piloto=d, timeout_s=300)

        self.assertNotEqual(rc, 0)
        self.assertIn("comando negado; sem tempo ou cota para repetir", saida)
        self.assertEqual(popen.call_count, 1)
        self.assertEqual(piloto._RESERVAS, {})


class RestricoesEDecisaoSimuladaTests(BaseF4Tests):
    def test_claude_com_email_residual_e_sem_credencial_nao_e_admitido(self):
        perfil = self.base / "perfil-claude"
        perfil.mkdir()
        identidade = {"email": "claude@example.test", "org": "Org"}
        CC._gravar({"ativo": "conta1", "perfis": [{"id": "conta1", "dir": str(perfil)}],
                    "uso": {"conta1": self._uso_recente(identidade)}})
        with (patch.object(CC, "identidade", new=IDENTIDADE_CLAUDE),
              patch.object(CC, "tem_credencial", new=CREDENCIAL_CLAUDE)):
            (perfil / ".claude.json").write_text(json.dumps({"oauthAccount": {
                "emailAddress": identidade["email"], "organizationName": identidade["org"]}}))
            self.assertTrue(cotas.leituras(AGORA)["conta1"]["valida"])
            sondar = self.mock(piloto, "_renovar_sonda")
            restricoes = {"contas": ["conta1"]}
            d = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes=restricoes)
            self.assertFalse(d["ok"], d)
            self.assertIsNone(d["espera_ate"])
            sondar.assert_not_called()

            (perfil / ".credentials.json").write_text('{"claudeAiOauth":{"accessToken":"simulado"}}')
            with piloto.chamada("analise", interativo=True, agora=AGORA, restricoes=restricoes) as d:
                self.assertTrue(d["ok"], d)

    def test_gemini_apos_rotacao_usa_identidade_salva_ate_encerrar_sessao(self):
        perfil = self.base / "perfil-agy" / "antigravity-cli"
        logs = perfil / "log"
        logs.mkdir(parents=True)
        token = perfil / "antigravity-oauth-token"
        token.write_text("credencial simulada")
        antigo, novo = logs / "antigo.log", logs / "novo.log"
        identidade = {"email": "gemini@example.test", "org": "Google"}
        antigo.write_text(f"authenticated successfully as {identidade['email']}\n")
        CC._gravar({"ativo": "conta1", "perfis": [{"id": "conta1", "dir": str(self.base / "claude")}],
                    "uso": {"agy": self._uso_recente(identidade, grupo="Gemini Models")}})
        self.enterContext(patch.dict(AG.CONTAS["agy"], estado_cli=perfil.parent))
        with (patch.object(AG, "identidade", new=IDENTIDADE_AG),
              patch.object(AG, "tem_credencial_agy", new=CREDENCIAL_AG)):
            self.assertEqual(catalogo._identidade_conta("agy", "gemini"), identidade)
            novo.write_text("novo log da sessão\n")
            os.utime(antigo, ns=(1, 1))
            self.assertEqual(AG.identidade("agy"), {})
            self.assertEqual(catalogo._identidade_conta("agy", "gemini"), identidade)
            self.assertTrue(cotas.leituras(AGORA)["agy"]["valida"])

            sondar = self.mock(piloto, "_renovar_sonda")
            restricoes = {"contas": ["agy"]}
            with piloto.chamada("analise", interativo=True, agora=AGORA, restricoes=restricoes) as d:
                self.assertTrue(d["ok"], d)
                self.assertEqual(d["conta"], "agy")
            token.unlink()
            d = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes=restricoes)
            self.assertFalse(d["ok"], d)
            self.assertIsNone(d["espera_ate"])
            sondar.assert_not_called()

    def _uso_recente(self, identidade, **extra):
        return {**identidade, **extra, "sessao_pct": 0.1, "semana_pct": 0.1,
                "sessao_reinicia": (AGORA + timedelta(hours=3)).isoformat(),
                "semana_reinicia": (AGORA + timedelta(days=4)).isoformat(), "lido_em": AGORA.isoformat()}

    def test_codex_sem_login_nao_entra_na_sonda_nem_na_espera(self):
        AG.identidade.side_effect = None
        sondar = self.mock(piloto, "_renovar_sonda")
        d = piloto.decidir("analise", interativo=False, agora=AGORA, restricoes={"contas": ["codex"]})
        self.assertFalse(d["ok"])
        self.assertIsNone(d["espera_ate"])
        sondar.assert_not_called()

    def test_restricoes_limita_contas_e_modelos(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["gemini_desligadas_migradas"] = True
        self.mock(catalogo, "ler", return_value=cfg)
        leituras = {
            c: {
                "janela": 0.10, "janela_vira": AGORA + timedelta(hours=3),
                "semana": 0.10, "semana_vira": AGORA + timedelta(days=4),
                "lido_em": AGORA, "valida": True, "motivo": "",
            }
            for c in ("conta1", "conta2", "agy", "codex2")
        }
        self.mock(cotas, "leituras", return_value=leituras)

        with piloto.chamada("minuciosa", interativo=True,
                            restricoes={"contas": ["codex2"], "modelos": ["astra63"]},
                            agora=AGORA) as d:
            self.assertTrue(d["ok"])
            self.assertEqual(d["conta"], "codex2")
            self.assertEqual(d["fabricante"], "codex")
            self.assertEqual(d["modelo"], "astra63")
            self.assertEqual(d["id_cli"], "gpt-6.3-astra")
            self.assertIsNone(d["esforco"])

        # Oferta fora da tarefa ou conta sem modelo permitido retorna ok=False.
        d_vazio = piloto.decidir("minuciosa", interativo=True,
                                 restricoes={"contas": ["conta1"], "modelos": ["astra63"]},
                                 agora=AGORA)
        self.assertFalse(d_vazio["ok"])

    def test_decisao_simulada_para_parte_b(self):
        with piloto.decisao_simulada(conta="conta2", modelo="opus"):
            with piloto.chamada("minuciosa", interativo=True, agora=AGORA) as d:
                self.assertTrue(d["ok"])
                self.assertEqual(d["conta"], "conta2")
                self.assertEqual(d["fabricante"], "claude")
                self.assertEqual(d["modelo"], "opus")
                self.assertEqual(d["id_cli"], "opus")
                piloto.iniciar(d)
                d["resultado"] = "ok"
        self.assertEqual(len(historico.ler()), 1)


class RevisaoF4Tests(BaseF4Tests):
    def uso(self, momento=AGORA, sessao=0.10, semana=0.10):
        return {
            "sessao_pct": sessao, "semana_pct": semana,
            "sessao_reinicia": (momento + timedelta(hours=3)).isoformat(),
            "semana_reinicia": (momento + timedelta(days=4)).isoformat(),
            "lido_em": momento.isoformat(),
        }

    def configurar(self, *contas, grupo=False):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["gemini_desligadas_migradas"] = True
        for conta, dados in cfg["contas"].items():
            dados["ligada"] = conta in contas
        if grupo:
            for conta in ("agy", "agy2"):
                cfg["contas"][conta]["grupo_cota"] = "agy"
        self.mock(catalogo, "ler", return_value=cfg)
        if "conta1" in contas:
            self.mock(CC, "ativo", return_value="conta1")
        return cfg

    def test_fim_real_e_leitura_durante_cli(self):
        self.configurar("conta1")
        meio = AGORA + timedelta(minutes=1)
        fim = AGORA + timedelta(minutes=3)
        uso = self.uso(AGORA - timedelta(minutes=1))
        uso["sessao_reinicia"] = (AGORA + timedelta(minutes=2)).isoformat()
        self.mock(CC, "ler", return_value={"uso": {"conta1": uso}})
        class Relogio(datetime):
            hora = AGORA

            @classmethod
            def now(cls):
                return cls.hora

        self.mock(piloto, "datetime", new=Relogio)
        with piloto.chamada("triagem", interativo=True) as d:
            self.assertTrue(d["ok"])
            piloto.iniciar(d)
            uso.update(lido_em=meio.isoformat(), semana_pct=0.11)
            Relogio.hora = fim
        self.assertTrue(historico.ler()[-1]["virada"])
        self.assertEqual(historico.ler()[-1]["depois"], {})
        debitos = piloto._DEBITOS[("claude", "conta1", "")]
        self.assertTrue(all(instante == fim for _, instante, _, _ in debitos))

    def test_oferta_restrita_respeita_debito_e_frescor_do_grupo(self):
        self.configurar("agy", "agy2", grupo=True)
        momento = AGORA - timedelta(minutes=12)
        registro = {"uso": {"agy": self.uso(momento, sessao=0.40)}}
        self.mock(CC, "ler", return_value=registro)
        self.mock(AG, "ler_uso", return_value=None)
        self.mock(historico, "custo_previsto", return_value={"janela": 0.05, "semana": 0.01})
        args = dict(agora=AGORA, restricoes={"contas": ["agy2"]})
        d = piloto.decidir("analise", interativo=False, **args)
        self.assertFalse(d["ok"], d)
        registro["uso"]["agy"]["lido_em"] = AGORA.isoformat()
        piloto._DEBITOS[("gemini", "agy", "Gemini Models")] = [
            ("janela", AGORA + timedelta(seconds=1), None, 0.55),
        ]
        d = piloto.decidir("analise", interativo=True, **args)
        self.assertFalse(d["ok"], d)

    def test_recusa_com_leitura_fresca_nao_dispensa_frescor_na_primeira_admissao(self):
        self.configurar("conta1")
        uso = self.uso(sessao=0.95)
        uso["sessao_reinicia"] = (AGORA + timedelta(minutes=1)).isoformat()
        self.mock(CC, "ler", return_value={"uso": {"conta1": uso}})
        self.mock(CC, "ler_uso", return_value=None)
        self.assertFalse(piloto.decidir("triagem", interativo=False, agora=AGORA)["ok"])
        d = piloto.decidir("triagem", interativo=False, agora=AGORA + timedelta(minutes=11))
        self.assertFalse(d["ok"], d)

    def test_slot_desligado_nao_herda_oferta_do_irmao(self):
        cfg = self.configurar("agy", "agy2", grupo=True)
        cfg["contas"]["agy2"]["ligada"] = False
        self.mock(CC, "ler", return_value={"uso": {"agy": self.uso()}})
        d = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes={"contas": ["agy2"]})
        self.assertFalse(d["ok"], d)

    def test_virada_do_cache_preserva_debito_da_janela_nova(self):
        self.configurar("conta1")
        uso = self.uso(AGORA - timedelta(minutes=5), sessao=0.95)
        uso["sessao_reinicia"] = (AGORA - timedelta(minutes=1)).isoformat()
        self.mock(CC, "ler", return_value={"uso": {"conta1": uso}})
        self.mock(CC, "ler_uso", return_value=None)
        self.mock(historico, "custo_previsto", return_value={"janela": 0.50, "semana": 0.01})
        with piloto.chamada("triagem", interativo=True, agora=AGORA) as d:
            self.assertTrue(d["ok"], d)
            piloto.iniciar(d)
        d = piloto.decidir("triagem", interativo=True, agora=AGORA + timedelta(seconds=5))
        self.assertFalse(d["ok"], d)

    def test_bloqueio_sem_leitura_nao_define_hora_da_espera(self):
        self.configurar("agy", "agy2", grupo=True)
        volta = AGORA + timedelta(hours=2)
        N._gravar_json_atomico(self.base / "estado" / AG.ARQ_COTA, {"agy": volta.isoformat()})
        self.mock(CC, "ler", return_value={})
        d = piloto.decidir("analise", interativo=True, agora=AGORA)
        self.assertFalse(d["ok"])
        self.assertIsNone(d["espera_ate"])

    def test_claude_parcial_recusa_e_so_quita_semana(self):
        self.configurar("conta1")
        uso = self.uso(AGORA - timedelta(minutes=2))
        self.mock(CC, "ler", return_value={"uso": {"conta1": uso}})
        self.mock(CC, "ler_uso", return_value=None)
        fim = AGORA + timedelta(seconds=5)
        with piloto.chamada("triagem", interativo=True, agora=AGORA) as d:
            self.assertTrue(d["ok"])
            piloto.iniciar(d)
            uso.update(sessao_pct=None, lido_em=fim.isoformat(), semana_pct=0.11)
            piloto.concluir(d, agora=fim)
        self.assertEqual(historico.ler()[-1]["depois"], {"semana": 0.11})
        d = piloto.decidir("triagem", interativo=True, agora=fim)
        self.assertFalse(d["ok"], d)
        self.assertEqual([p for p, *_ in piloto._DEBITOS[("claude", "conta1", "")]], ["janela"])

    def test_identidade_salva_cobre_rotacao_de_log(self):
        identidade = {"email": "mesmo@example.com", "org": "Google"}
        self.mock(CC, "ler", return_value={"identidades": {"agy2": identidade}})
        AG.identidade.side_effect = lambda conta: identidade if conta == "agy" else {}
        cfg = catalogo.ler()
        self.assertEqual(catalogo.grupo_cota(cfg, "agy"), catalogo.grupo_cota(cfg, "agy2"))

    def test_grupo_inferido_nao_vai_ao_json_nem_sobrevive_a_relogin(self):
        identidades = dict.fromkeys(("agy", "agy2"), {"email": "mesmo@example.com", "org": "Google"})
        AG.identidade.side_effect = lambda conta: identidades.get(conta, {})
        cfg = catalogo.ler()
        cfg["contas"]["agy"]["ligada"] = False
        catalogo.gravar(cfg)
        salvo = json.loads((self.base / "estado" / "gestao_ia.json").read_text())
        self.assertNotIn("grupo_cota", salvo["contas"]["agy2"])
        # Um vínculo gravado por versões anteriores também precisa de identidades iguais.
        salvo["contas"]["agy2"]["grupo_cota"] = "agy"
        catalogo.gravar(salvo)
        identidades["agy2"] = {"email": "outro@example.com", "org": "Google"}
        cfg = catalogo.ler()
        self.assertNotEqual(catalogo.grupo_cota(cfg, "agy"), catalogo.grupo_cota(cfg, "agy2"))

    def rodar_cli(self, primeira_saida, *, sonda=True, esperar=0, modelo=None):
        pasta = self.base / "area"
        pasta.mkdir()
        self.mock(AG, "preparar_area", return_value=pasta)
        self.mock(AG, "pedido", return_value="pedido")
        self.mock(AG, "comando", return_value=["cli"])
        self.mock(AG, "disponivel", return_value=True)
        self.mock(AG, "_tokens_codex", return_value={})
        self.mock(AG, "_avisar_chamada")
        self.mock(N, "tarefa_atual", return_value=SimpleNamespace(acompanhados={}, 
            parar=False, prazo_claude=None, trava=nullcontext(), proc=None, inicio=0,
        ))
        relogio = [0.0]

        @contextmanager
        def vaga(*args):
            if relogio[0]:
                relogio[0] += esperar
            yield True

        self.mock(N, "vez_do_claude", side_effect=vaga)
        self.mock(AG.time, "monotonic", side_effect=lambda: relogio[0])
        proc1, proc2 = MagicMock(returncode=1), MagicMock(returncode=0)

        def negar(**kwargs):
            relogio[0] = 50.0
            return primeira_saida, None

        proc1.poll.return_value = 1
        proc1.communicate.side_effect = negar
        proc2.poll.return_value = 0
        proc2.communicate.return_value = ("ok", None)
        popen = self.mock(AG.subprocess, "Popen", side_effect=[proc1, proc2])

        def sondar(conta, **kwargs):
            if not sonda:
                return None
            if sonda is True:
                atual = self.uso(AGORA + timedelta(seconds=int(relogio[0])))
                CC.ler.return_value["uso"][conta].update(atual)
                return atual
            return sonda(conta)
        self.mock(AG, "ler_uso", side_effect=sondar)
        restricoes = {}
        if modelo:
            restricoes["modelos"] = ["claude_agy"]
        with piloto.chamada("analise", interativo=True, agora=AGORA, restricoes=restricoes) as d:
            self.assertTrue(d["ok"], d)
            self.assertEqual(d["conta"], "agy")
            rc, saida, _ = AG.rodar("26.18.000000001-1", pasta, "analisar-processo.md",
                                    conta="agy", decisao_piloto=d, timeout_s=300, modelo_pedido=modelo)
        return rc, saida, popen.call_count

    def negar_comando(self, **kwargs):
        return self.rodar_cli('no output produced, required the "command" permission (auto-denied)', **kwargs)

    def test_negado_com_sonda_falha_nao_repete(self):
        self.configurar("agy")
        self.mock(CC, "ler", return_value={"uso": {"agy": self.uso()}})
        rc, saida, chamadas = self.negar_comando(sonda=False)
        self.assertNotEqual(rc, 0)
        self.assertIn("sem tempo ou cota para repetir", saida)
        self.assertEqual(chamadas, 1)

    def test_negado_nao_troca_gemini_por_codex_ou_gemini_de_outra_cota(self):
        cfg = self.configurar("agy", "agy2", "codex")
        cfg["contas"]["agy2"]["ligada"] = False
        cfg["contas"]["codex"]["ligada"] = False
        cfg["camadas"]["padrao"] = ["neon", "astra63"]
        uso_agy = self.uso()
        uso_outras = self.uso()
        self.mock(CC, "ler", return_value={"uso": {"agy": uso_agy, "codex": uso_outras}})
        self.mock(historico, "custo_previsto", return_value={"janela": 0.01, "semana": 0.01})
        # Só agy está habilitada inicialmente. Depois da sonda, sobram ofertas de outros grupos.
        CC.ler.return_value["uso"]["agy2"] = dict(uso_outras)

        def sondar(conta):
            cfg["contas"]["agy2"]["ligada"] = True
            cfg["contas"]["codex"]["ligada"] = True
            uso_agy.update(self.uso(AGORA + timedelta(seconds=50), semana=0.99))
            return uso_agy

        rc, saida, chamadas = self.negar_comando(sonda=sondar)
        self.assertNotEqual(rc, 0)
        self.assertIn("sem tempo ou cota para repetir", saida)
        self.assertEqual(chamadas, 1)
        self.assertEqual(piloto._RESERVAS, {})

    def test_negado_repete_na_outra_gemini_da_mesma_cota(self):
        cfg = self.configurar("agy", "agy2", grupo=True)
        cfg["contas"]["agy2"]["ligada"] = False
        uso = self.uso()
        self.mock(CC, "ler", return_value={"uso": {"agy": uso}})

        def sondar(conta):
            cfg["contas"]["agy"]["ligada"] = False
            cfg["contas"]["agy2"]["ligada"] = True
            uso.update(self.uso(AGORA + timedelta(seconds=50)))
            CC.ler.return_value["uso"]["agy2"] = uso.copy()
            return uso

        rc, _, chamadas = self.negar_comando(sonda=sondar)
        self.assertEqual(rc, 0)
        self.assertEqual(chamadas, 2)
        self.assertEqual([evento["conta"] for evento in historico.ler()], ["agy", "agy2"])
        self.assertEqual(piloto._RESERVAS, {})

    def test_negado_rejeita_sonda_que_nao_atualiza_cache(self):
        self.configurar("agy")
        self.mock(CC, "ler", return_value={"uso": {"agy": self.uso()}})
        rc, saida, chamadas = self.negar_comando(
            sonda=lambda conta: self.uso(AGORA + timedelta(seconds=50)))
        self.assertNotEqual(rc, 0)
        self.assertIn("sem tempo ou cota para repetir", saida)
        self.assertEqual(chamadas, 1)

    def test_negado_com_vaga_tardia_nao_abre_segundo_cli(self):
        self.configurar("agy")
        self.mock(CC, "ler", return_value={"uso": {"agy": self.uso()}})
        readmitir = self.mock(piloto, "readmitir", wraps=piloto.readmitir)
        rc, saida, chamadas = self.negar_comando(esperar=175)
        readmitir.assert_called_once()
        self.assertNotEqual(rc, 0)
        self.assertIn("sem tempo ou cota para repetir", saida)
        self.assertEqual(chamadas, 1)
        self.assertEqual(piloto._RESERVAS, {})

    def test_limite_persistido_isola_grupo_de_uso_apos_reinicio(self):
        cfg = self.configurar("agy", "agy2", grupo=True)
        cfg["camadas"]["padrao"] = ["neon", "claude_agy"]
        cfg["modelos"]["claude_agy"] = {
            "fabricante": "gemini", "id_cli": "Claude 4 Sonnet", "ligado": True,
        }
        self.mock(CC, "ler", return_value={"uso_grupos": {"agy": {
            "Gemini Models": self.uso(), "Claude and GPT models": self.uso(),
        }}})
        self.mock(AG, "classificar", return_value=("cota", 7200))
        self.mock(AG, "datetime", wraps=datetime).now.return_value = AGORA
        self.rodar_cli("limite", modelo="Claude 4 Sonnet")
        piloto.marcar_reinicio()
        d = piloto.decidir("analise", interativo=True, agora=AGORA, restricoes={"contas": ["agy2"]})
        self.assertTrue(d["ok"], d)
        self.assertEqual(d["modelo"], "neon")
        piloto.liberar(d["ident"])
        d = piloto.decidir("analise", interativo=True, agora=AGORA,
                           restricoes={"contas": ["agy2"], "modelos": ["claude_agy"]})
        self.assertFalse(d["ok"], d)
        self.assertEqual(d["espera_ate"], AGORA + timedelta(hours=2))

    def test_observacao_mantem_consulta_e_detecta_retificacao(self):
        self.configurar("conta1", "conta2")
        cache = {"conta1": self.uso(AGORA - timedelta(seconds=10), sessao=1.0), "conta2": self.uso()}
        self.mock(CC, "ler", return_value={"uso": cache})
        def retificar(conta):
            cache[conta] = self.uso()
        sonda = self.mock(CC, "ler_uso", side_effect=retificar)
        self.assertEqual(piloto.consultas.modo(), "observar")
        self.assertTrue(piloto.consultar("triagem", interativo=False, agora=AGORA)["ok"])
        sonda.assert_called_once_with("conta1")
        N.evento.assert_any_call("consultas_ia", etapa="previa", tarefa="triagem", modo="observar",
                                 candidatas=1, poupadas=0, novas=1, liberadas=1, reconsultas=0)
        self.assertFalse(piloto._RESERVAS)

    def test_reversao_volta_a_sondar_sem_reservar(self):
        self.configurar("conta1", "conta2")
        self.mock(CC, "ler", return_value={"uso": {"conta1": self.uso(sessao=1.0), "conta2": self.uso()}})
        sonda = self.mock(CC, "ler_uso", return_value=None)
        for modo, chamadas in (("economizar", 0), ("normal", 1), ("observar", 1)):
            piloto.marcar_reinicio()
            sonda.reset_mock()
            piloto.consultas.definir(modo)
            self.assertTrue(piloto.consultar("analise", interativo=False, agora=AGORA)["ok"])
            self.assertEqual(sonda.call_count, chamadas)
            self.assertFalse(piloto._RESERVAS)

    def test_uso_esgotado_recente_com_alternativa_poupa_sonda_sem_reservar(self):
        piloto.consultas.definir("economizar")
        self.configurar("conta1", "conta2")
        leituras = self.mock(CC, "ler")
        sonda = self.mock(CC, "ler_uso", return_value=None)
        for periodo in ("sessao", "semana"):
            with self.subTest(periodo=periodo):
                piloto.marcar_reinicio()
                sonda.reset_mock()
                leituras.return_value = {"uso": {"conta1": self.uso(**{periodo: 1.0}), "conta2": self.uso()}}
                for segundos in (0, 6, 15, 299):
                    resposta = piloto.consultar("triagem", interativo=False, agora=AGORA + timedelta(seconds=segundos))
                    self.assertTrue(resposta["ok"], resposta)
                    self.assertNotIn("ident", resposta)
                sonda.assert_not_called()
                resposta = piloto.consultar("triagem", interativo=False, agora=AGORA + timedelta(minutes=5))
                self.assertTrue(resposta["ok"], resposta)
                sonda.assert_called_once_with("conta1")

    def test_contas_esgotadas_relidas_uma_vez_para_a_fila_inteira(self):
        # 21/12/2026: cada processo relia todas as contas antes de esperar (~200 s por processo).
        piloto.consultas.definir("economizar")
        self.configurar("conta1", "conta2")
        uso = {"conta1": self.uso(semana=1.0), "conta2": self.uso(semana=1.0)}
        self.mock(CC, "ler", return_value={"uso": uso})
        sonda = self.mock(CC, "ler_uso", return_value=None)
        for segundos in (0, 10, 60, 290):
            resposta = piloto.consultar("minuciosa", interativo=False, agora=AGORA + timedelta(seconds=segundos))
            self.assertFalse(resposta["ok"], resposta)
        self.assertEqual(sonda.call_count, 2)                 # uma vez por conta, não por processo
        uso["conta2"] = self.uso(AGORA + timedelta(seconds=295))
        self.assertTrue(piloto.consultar("minuciosa", interativo=False, agora=AGORA + timedelta(seconds=296))["ok"])
        uso["conta2"] = self.uso(semana=1.0)
        self.assertFalse(piloto.consultar("minuciosa", interativo=False, agora=AGORA + timedelta(seconds=301))["ok"])
        self.assertGreater(sonda.call_count, 2)               # vencidos os 5 min, relê

    def test_uso_esgotado_nao_silencia_o_pedido_interativo(self):
        piloto.consultas.definir("economizar")
        self.configurar("conta1", "conta2")
        self.mock(CC, "ler", return_value={"uso": {"conta1": self.uso(semana=1.0), "conta2": self.uso()}})
        sonda = self.mock(CC, "ler_uso", return_value=None)
        self.assertTrue(piloto.consultar("analise", interativo=False, agora=AGORA)["ok"])
        sonda.assert_not_called()
        resposta = piloto.decidir("analise", interativo=True, agora=AGORA)
        self.assertTrue(resposta["ok"], resposta)
        self.addCleanup(piloto.liberar, resposta["ident"])
        sonda.assert_called_once_with("conta1")

    def test_uso_esgotado_exige_virada_conhecida_e_futura(self):
        self.configurar("conta1", "conta2")
        leituras = self.mock(CC, "ler")
        sonda = self.mock(CC, "ler_uso", return_value=None)
        for virada in ("", (AGORA - timedelta(seconds=1)).isoformat()):
            with self.subTest(virada=virada):
                piloto.marcar_reinicio()
                sonda.reset_mock()
                uso = dict(self.uso(semana=1.0), semana_reinicia=virada)
                leituras.return_value = {"uso": {"conta1": uso, "conta2": self.uso()}}
                self.assertTrue(piloto.consultar("triagem", interativo=False, agora=AGORA)["ok"])
                sonda.assert_called_once_with("conta1")

    def test_preconsulta_reconfere_quando_so_ha_um_grupo(self):
        self.configurar("conta1")
        uso = {"conta1": self.uso(sessao=0.41)}
        self.mock(CC, "ler", return_value={"uso": uso})
        self.mock(historico, "custo_previsto", return_value={"janela": 0.01, "semana": 0.01})
        sonda = self.mock(CC, "ler_uso", side_effect=lambda c: uso.update({c: self.uso(sessao=0.38)}))
        resposta = piloto.consultar("triagem", interativo=False, agora=AGORA)
        self.assertTrue(resposta["ok"], resposta)
        self.assertNotIn("ident", resposta)
        sonda.assert_called_once_with("conta1")

    def test_preconsulta_reconfere_antes_de_adiar_a_fila_inteira(self):
        piloto.consultas.definir("economizar")
        self.configurar("conta1", "conta2")
        uso = {"conta1": self.uso(sessao=0.58), "conta2": self.uso(semana=1.0)}
        self.mock(CC, "ler", return_value={"uso": uso})

        def corrigir(conta):
            if conta == "conta1":
                uso[conta] = self.uso()

        sonda = self.mock(CC, "ler_uso", side_effect=corrigir)
        resposta = piloto.consultar("triagem", interativo=False, agora=AGORA)
        self.assertTrue(resposta["ok"], resposta)
        self.assertEqual(resposta["conta"], "conta1")
        self.assertNotIn("ident", resposta)
        self.assertCountEqual([c.args[0] for c in sonda.call_args_list], ["conta1", "conta2"])

    def test_preconsulta_fora_do_teto_diurno_poupa_sonda_mas_reserva_revalida(self):
        piloto.consultas.definir("economizar")
        self.configurar("conta1", "conta2")
        self.mock(CC, "ler", return_value={"uso": {"conta1": self.uso(sessao=0.58), "conta2": self.uso()}})
        sonda = self.mock(CC, "ler_uso", return_value=None)
        for segundos in range(0, 60, 6):
            resposta = piloto.consultar("triagem", interativo=False, agora=AGORA + timedelta(seconds=segundos))
            self.assertTrue(resposta["ok"], resposta)
        sonda.assert_not_called()
        resposta = piloto.decidir("triagem", interativo=False, agora=AGORA + timedelta(minutes=1))
        self.assertTrue(resposta["ok"], resposta)
        self.addCleanup(piloto.liberar, resposta["ident"])
        sonda.assert_called_once_with("conta1")

    def test_preconsulta_ainda_sonda_se_folga_for_pequena_mas_suficiente(self):
        self.configurar("conta1", "conta2")
        self.mock(CC, "ler", return_value={"uso": {"conta1": self.uso(sessao=0.35), "conta2": self.uso()}})
        self.mock(historico, "custo_previsto", return_value={"janela": 0.04, "semana": 0.01})
        sonda = self.mock(CC, "ler_uso", return_value=None)
        self.assertTrue(piloto.consultar("triagem", interativo=False, agora=AGORA)["ok"])
        sonda.assert_called_once_with("conta1")

    def test_preconsulta_com_leitura_futura_ou_incompleta_nao_dispensa_sonda(self):
        self.configurar("conta1", "conta2")
        leituras = self.mock(CC, "ler")
        sonda = self.mock(CC, "ler_uso", return_value=None)
        for uso in (self.uso(AGORA + timedelta(hours=1), semana=1.0), self.uso(sessao=None, semana=1.0)):
            with self.subTest(uso=uso):
                piloto.marcar_reinicio()
                sonda.reset_mock()
                leituras.return_value = {"uso": {"conta1": uso, "conta2": self.uso()}}
                self.assertTrue(piloto.consultar("triagem", interativo=False, agora=AGORA)["ok"])
                sonda.assert_called_once_with("conta1")

    def test_preconsulta_preserva_medicao_de_debito_e_reta_diurna(self):
        cfg = self.configurar("conta1", "conta2")
        leitura = dict(janela=0.98, semana=0.98, janela_vira=AGORA + timedelta(hours=1),
                       semana_vira=AGORA + timedelta(hours=4), valida=True, lido_em=AGORA)
        previsto = {"janela": 0.04, "semana": 0.03}
        for debito, reta in ((0.03, False), (0.0, True)):
            with self.subTest(debito=debito, reta=reta):
                self.assertTrue(piloto._precisa_renovar(
                    ("claude", "conta1", ""), leitura, {"janela": debito, "semana": 0.0}, {},
                    previsto, cfg, "conta1", AGORA, False, queima_diurna=reta, adiadas=set()))

    def test_preconsulta_sem_oferta_reconfere_uma_vez_e_preserva_o_intervalo(self):
        piloto.consultas.definir("economizar")
        self.configurar("conta1", "conta2")
        uso = {"conta1": self.uso(sessao=0.58), "conta2": self.uso(semana=1.0)}
        self.mock(CC, "ler", return_value={"uso": uso})
        sonda = self.mock(CC, "ler_uso", return_value=None)
        for segundos in (0, 1):
            d = piloto.consultar("triagem", interativo=False, agora=AGORA + timedelta(seconds=segundos))
            self.assertFalse(d["ok"], d)
            self.assertNotIn("ident", d)
        self.assertCountEqual([c.args[0] for c in sonda.call_args_list], ["conta1", "conta2"])

    def test_lote_recusado_compartilha_intervalo_entre_sondas(self):
        self.configurar("conta1")
        self.mock(CC, "ler", return_value={"uso": {"conta1": self.uso(sessao=0.98)}})
        sondar = self.mock(CC, "ler_uso", return_value=None)
        for _ in range(2):
            self.assertFalse(piloto.decidir("triagem", interativo=False, agora=AGORA)["ok"])
        sondar.assert_called_once_with("conta1")
        self.assertFalse(piloto.decidir("triagem", interativo=False, agora=AGORA + timedelta(seconds=5))["ok"])
        self.assertEqual(sondar.call_count, 2)

    def test_reinicio_forca_sonda_codex_com_cache_de_12_minutos(self):
        self.configurar("codex")
        self.mock(AG, "_hora_local", return_value=AGORA)
        uso = self.uso(AGORA - timedelta(minutes=12))
        self.mock(AG, "_uso_codex", return_value=uso)
        self.mock(CC, "ler", return_value={"uso": {"codex": uso}})
        self.mock(CC, "guardar_uso")
        self.mock(AG, "_cota_direta_codex", return_value=None)
        sonda = self.mock(AG, "_chamada_minima_codex")
        self.assertFalse(piloto.decidir("minuciosa", interativo=False, agora=AGORA)["ok"])
        sonda.assert_called_once_with("codex")



if __name__ == "__main__":
    unittest.main()
