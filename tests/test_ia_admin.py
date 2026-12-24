"""Testes da tela do administrador (/ia) e rotas gia:."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import sei_bot  # noqa: F401
from jasei import menu as MN, nucleo as N, roteador as RO, usuarios as US
from jasei.ia import admin, catalogo, cotas, descoberta


AGORA = datetime(2026, 12, 8, 14, 0)


class AdminIATests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.base = Path(t.name)
        (self.base / "estado").mkdir(parents=True)
        for p in (
            patch.object(N, "BASE", self.base),
            patch.object(N, "CHAT_ID", 1001),
            patch.object(N, "ATUAL", SimpleNamespace(chat=1001, msg_id=None)),
            patch.object(N, "enviar", return_value=50),
            patch.object(N, "editar", return_value=50),
            patch.object(N, "api", return_value={"ok": True}),
            patch.object(N, "registrar"),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_ia_e_callback_gia_negados_a_nao_admin(self):
        self.assertFalse(US.permitido("servidor", comando="/ia"))
        self.assertFalse(US.permitido("gerente", botao="gia:ver"))
        self.assertTrue(US.permitido("admin", comando="/ia"))
        self.assertTrue(US.permitido("admin", botao="gia:ver"))

        N.ATUAL.chat = 9999
        with (
            patch.object(US, "nivel_de", return_value="servidor"),
            patch.object(US, "unidades_do_chat", return_value=["GEREST"]),
            patch.object(US, "avisar_bloqueio") as avisar,
            patch.object(MN, "garantir_teclado"),
            patch.object(RO.RT, "avisar_rotina_em_curso"),
            patch.object(admin, "tela") as tela_mock,
            patch.object(admin, "tratar_botao") as botao_mock,
        ):
            RO.tratar({"chat": {"id": 9999, "type": "private"}, "text": "/ia"})
            RO.tratar_botao({
                "id": "cb1",
                "data": "gia:ver",
                "message": {"chat": {"id": 9999}, "message_id": 10},
                "from": {},
            })
            self.assertEqual(2, avisar.call_count)
            tela_mock.assert_not_called()
            botao_mock.assert_not_called()

        with (
            patch.object(US, "nivel_de", return_value="servidor"),
            patch.object(US, "avisar_bloqueio") as avisar,
        ):
            admin.tela()
            admin.tratar_botao("ver", 10)
            self.assertEqual(2, avisar.call_count)

    @patch.multiple("jasei.nucleo", ROTINA_DIAS=(6, 0, 1, 2, 3), ROTINA_FERIADOS=False)   # calendário antigo (dom–qui)

    def test_situacao_mostra_uso_e_viradas_em_linhas_proprias(self):
        from jasei import cota_claude as Q

        def uso(janela, semana):
            return {"janela": janela, "janela_vira": AGORA + timedelta(hours=2), "semana": semana,
                    "semana_vira": AGORA + timedelta(days=2), "valida": True}

        with patch.object(cotas, "leituras", return_value={"conta1": uso(.34, .11), "conta2": uso(.5, .49), "conta3": uso(.89, .9)}):
            linhas = [N.sem_tags(l) for l in Q.linhas_uso_por_conta(AGORA)]
        i = linhas.index("Claude 1")
        self.assertEqual(["🟢 34% 5 horas / 🟢 11% semana", "🕒 16:00 / 10/12 14:00", ""], linhas[i + 1:i + 4])
        self.assertIn("🟡 50% 5 horas / 🟢 49% semana", linhas)
        self.assertIn("🟡 89% 5 horas / 🔴 90% semana", linhas)
        self.assertTrue(any("sem leitura" in l for l in linhas))

    def test_quadro_com_as_7_contas_mostrando_pct_e_virada(self):
        leituras_sim = {}
        for idx, conta in enumerate(("conta1", "conta2", "conta3", "agy", "agy2", "codex", "codex2")):
            leituras_sim[conta] = {
                "janela": 0.10 * (idx + 1),
                "janela_vira": AGORA + timedelta(hours=2, minutes=15),
                "semana": 0.05 * (idx + 1),
                "semana_vira": AGORA + timedelta(days=2),
                "lido_em": AGORA,
                "valida": conta != "conta3",
                "motivo": "leitura velha" if conta == "conta3" else "",
            }
        with (
            patch.object(cotas, "leituras", return_value=leituras_sim),
            patch.object(N, "enviar", return_value=50) as enviar,
        ):
            admin.tela(agora=AGORA)
        texto = enviar.call_args.args[0]
        for conta in ("Claude 1", "Claude 2", "Claude 3", "Codex 1", "Codex 2", "Gemini 1", "Gemini 2"):
            self.assertIn(conta, texto)
        self.assertIn("10%", texto)
        self.assertIn("16:15", texto)
        self.assertIn("10/12 às 14:00", texto)
        self.assertIn("Tetos automáticos agora · 5 h 40% · semana 68.2%", texto)
        self.assertIn("leitura velha", texto)
        self.assertIn("capacidade 50 %", texto)

    def test_administrador_pode_observar_ativar_e_reverter_sem_sondar(self):
        with patch.object(cotas, "leituras") as ler, patch.object(N, "editar") as editar:
            self.assertEqual(admin.consultas.modo(), "observar")
            for modo in ("economizar", "normal", "observar"):
                admin.tratar_botao("sondas:" + modo, 20)
                self.assertEqual(admin.consultas.modo(), modo)
                self.assertIn(admin.consultas.MODOS[modo], editar.call_args.args[1])
            with patch.object(US, "nivel_de", return_value="servidor"), patch.object(US, "avisar_bloqueio"):
                admin.tratar_botao("sondas:economizar", 20)
            self.assertEqual(admin.consultas.modo(), "observar")
            ler.assert_not_called()

    def test_liga_e_desliga_oferta_e_grava(self):
        with (
            patch.object(cotas, "leituras", return_value={}),
            patch.object(N, "editar", return_value=50) as editar,
        ):
            admin.tratar_botao("cam:ponta", 50)
            cbs = [b["callback_data"] for linha in editar.call_args.kwargs["botoes"]["inline_keyboard"] for b in linha]
            cb_oferta = f"gia:of:ponta:{admin._token('conta1/opus')}"
            self.assertIn(cb_oferta, cbs)

            admin.tratar_botao(cb_oferta.removeprefix("gia:"), 50)
            self.assertIn("conta1/opus", catalogo.ler()["ofertas_desligadas"])

            admin.tratar_botao(cb_oferta.removeprefix("gia:"), 50)
            self.assertNotIn("conta1/opus", catalogo.ler()["ofertas_desligadas"])

    def test_aprovar_modelo_novo_poe_oferta_na_camada(self):
        inv = {"contas": {"agy": {"modelos": ["Gemini 5 Ultra (High)"], "lido_em": AGORA.isoformat()}}}
        descoberta._gravar_atomico(self.base / "estado" / "gestao_ia_inventario.json", inv)
        h = admin._token("Gemini 5 Ultra (High)")
        with (
            patch.object(cotas, "leituras", return_value={}),
            patch.object(N, "editar", return_value=50) as editar,
        ):
            admin.tela(50, agora=AGORA)
            texto = editar.call_args.args[1]
            self.assertIn("Gemini 5 Ultra (High)", texto)
            cbs = [b["callback_data"] for linha in editar.call_args.kwargs["botoes"]["inline_keyboard"] for b in linha]
            self.assertIn(f"gia:apr:{h}", cbs)

            admin.tratar_botao(f"apr:{h}", 50)
            cbs_cam = [b["callback_data"] for linha in editar.call_args.kwargs["botoes"]["inline_keyboard"] for b in linha]
            self.assertIn(f"gia:aprl:{h}:ponta", cbs_cam)

            admin.tratar_botao(f"aprl:{h}:ponta", 50)

        cfg = catalogo.ler()
        chave = next(k for k, m in cfg["modelos"].items() if m["id_cli"] == "Gemini 5 Ultra (High)")
        self.assertIn(chave, cfg["camadas"]["ponta"])
        self.assertIn(("agy", chave), catalogo.ofertas(cfg, "minuciosa", inv))


    def test_ler_uso_agora_chama_atualizar_uso_em_thread(self):
        class ThreadSincrona:
            def __init__(self, target=None, daemon=None):
                self._target = target

            def start(self):
                self._target()

        with (
            patch.object(admin.threading, "Thread", ThreadSincrona),
            patch.object(admin.CC, "atualizar_uso_periodico") as atualizar_uso,
            patch.object(descoberta, "atualizar_inventario", return_value={"contas": {}, "novos": []}),
            patch.object(cotas, "leituras", return_value={}),
            patch.object(N, "editar", return_value=50),
        ):
            admin.tratar_botao("ler", 50)
        atualizar_uso.assert_called_once_with(intervalo_min=0.01, forcar=True)


if __name__ == "__main__":
    unittest.main()
