import unittest
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jasei import cota_claude as Q, dom as D


class TestRegraRecortes(unittest.TestCase):
    def test_a1_excecao_no_paragrafo_dos_recortes(self):
        regra = Path(__file__).resolve().parents[1] / ".claude/regras/desenhos_e_imagens.md"
        paragrafo = next(linha for linha in regra.read_text(encoding="utf-8").splitlines()
                         if "Os recortes contam" in linha)
        self.assertRegex(paragrafo.split("Os recortes contam", 1)[1],
                         r"exceto os necessários para preencher `calculos_entrada\.json` "
                         r"na completa \(e na rápida que vira completa\)")


class TestLimiteRealDiario(unittest.TestCase):
    def setUp(self):
        self.agora = datetime(2026, 11, 24, 14)
        self.estado = {"reset_semanal": "qui 16:00"}
        tmp = self.enterContext(TemporaryDirectory())
        relogio = self.enterContext(patch.object(Q, "datetime", wraps=datetime))
        relogio.now.return_value = self.agora
        self.enterContext(patch.object(Q, "ler_cota", side_effect=lambda: self.estado.copy()))
        self.enterContext(patch.object(Q, "gravar_cota", side_effect=lambda c: self.estado.update(c) or True))
        self.enterContext(patch.multiple(Q.N, PROTEGER_COTA=True, LIMITE_SEMANAL=True))
        self.enterContext(patch.object(Q.N, "enviar"))
        self.enterContext(patch.object(Q.N, "evento"))
        self.enterContext(patch.object(Q, "linhas_cota", return_value=[]))
        self.enterContext(patch.object(Q, "linhas_tokens", return_value=[]))
        self.enterContext(patch.object(Q, "registrar_uso_claude"))
        self.enterContext(patch.object(D, "PASTA_DOM_CLAUDE", Path(tmp)))
        self.enterContext(patch.dict(D.DOM, parar=False))
        self.enterContext(patch.dict(D.N.KILL, ativo=False))
        self.enterContext(patch.object(D.AN, "achar_claude", return_value="simulado"))
        self.enterContext(patch.object(D.AN, "ambiente_claude", return_value={}))
        self.enterContext(patch.object(D.AN, "tokens_ultimos", return_value={}))
        self.enterContext(patch.object(D.AN, "resultado_claude", return_value=("Resultado fictício", 0)))
        self.enterContext(patch.object(D.AN.USO_MODELO, "nome", "", create=True))
        oferta = {"ok": True, "conta": "conta1", "fabricante": "claude", "id_cli": "sonnet", "_simulada": True}
        self.enterContext(patch.object(D.piloto, "chamada", return_value=nullcontext(oferta)))
        self.enterContext(patch.object(D.CC, "pasta", return_value=Path(tmp)))
        self.enterContext(patch.object(D.CC, "ativo", return_value="conta1"))
        self.enterContext(patch.object(D.CC, "ligado", return_value=True))
        self.abrir = self.enterContext(patch.object(D.subprocess, "Popen"))
        self.abrir.return_value.communicate.return_value = ("{}", None)
        self.abrir.return_value.returncode = 0

    def test_b2_janela_100_recusa_antes_do_subprocesso(self):
        Q.cmd_cota("/cota 16:00 100%")
        ok, motivo = D.dom_claude("Instrução", "Texto fictício")
        self.abrir.assert_not_called()
        self.assertFalse(ok)
        self.assertIn("limite de 5 h do Claude", motivo)
        self.assertIn("16:00", motivo)

    def test_b2_semana_100_recusa_antes_do_subprocesso(self):
        Q.cmd_cota("/cota semana 100%")
        ok, motivo = D.dom_claude("Instrução", "Texto fictício")
        self.abrir.assert_not_called()
        self.assertFalse(ok)
        self.assertIn("limite semanal do Claude", motivo)
        self.assertIn("em 26/11 às 16:00", motivo)

    def test_b2_janela_80_libera(self):
        Q.cmd_cota("/cota 16:00 80%")
        self.assertEqual(D.dom_claude("Instrução", "Texto fictício"), (True, "Resultado fictício"))
        self.abrir.assert_called_once()

    def test_b2_reinicios_passados_liberam(self):
        Q.cmd_cota("/cota 16:00 100%")
        Q.cmd_cota("/cota semana 100%")
        for dias, esperado in ((0, False), (2, True)):
            with self.subTest(dias=dias):
                depois = self.agora + timedelta(days=dias, hours=2, minutes=1)
                pode, motivo = Q.cota_permite(depois, ignorar_janela=True, regra_manha=False)
                self.assertEqual(pode, esperado)
                if not esperado:
                    self.assertIn("limite semanal", motivo)

    def test_b2_leituras_do_plano_com_reinicios_distintos(self):
        Q.registrar_leitura_plano({"semana_pct": 1, "semana_reinicia": "2026-11-26T16:00"})
        Q.registrar_leitura_plano({"sessao_pct": 1, "sessao_reinicia": "2026-11-24T16:00"})
        for dias, limite in ((0, "semanal"), (2, "")):
            with self.subTest(dias=dias):
                depois = self.agora + timedelta(days=dias, hours=2, minutes=1)
                pode, motivo = Q.cota_permite(depois, ignorar_janela=True, regra_manha=False)
                self.assertEqual(pode, not limite)
                if limite:
                    self.assertIn(f"limite {limite}", motivo)
