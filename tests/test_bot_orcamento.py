"""💰 Quando uma planilha mandada ao robô vai para a conferência (sei_bot.planilha_para_conferir)."""
import unittest
from unittest.mock import patch

import sei_bot
import sei_unidades as U


def msg(nome, legenda=""):
    return {"document": {"file_name": nome, "file_id": "x"}, "caption": legenda}


class DesvioPlanilhaTests(unittest.TestCase):
    def test_regras(self):
        with patch.object(sei_bot.N, "chat_atual", return_value=1), patch.dict(sei_bot.PN.NOVO_ATIVO, {}, clear=True):
            with U.usar("GERCON"):
                self.assertTrue(sei_bot.G.planilha_para_conferir(msg("Orçamento R03.xls"), "analista"))
                self.assertFalse(sei_bot.G.planilha_para_conferir(msg("projeto.pdf"), "analista"))
            with U.usar("GEREST"):
                self.assertFalse(sei_bot.G.planilha_para_conferir(msg("orc.xlsx"), "admin"))
                self.assertTrue(sei_bot.G.planilha_para_conferir(msg("orc.xlsx", "conferir"), "admin"))

    def test_admin_montando_processo_novo_continua_recebendo(self):
        with patch.object(sei_bot.N, "chat_atual", return_value=1), patch.dict(sei_bot.PN.NOVO_ATIVO, {1: "n1"}), \
             patch.object(sei_bot.PN, "ler_novo", return_value={"etapa": "arquivos"}), U.usar("GERCON"):
            self.assertFalse(sei_bot.G.planilha_para_conferir(msg("orc.xlsx"), "admin"))
            self.assertTrue(sei_bot.G.planilha_para_conferir(msg("orc.xlsx"), "analista"))


class BancoExigenciasTests(unittest.TestCase):
    def test_exigencia_nova_entra_uma_vez(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp, patch.object(U, "BASE", Path(tmp)), U.usar("GERCON"):
            arq = U.raiz() / "caixa" / "2026-11-07" / "26_18_000000001-0" / "analise.json"
            arq.parent.mkdir(parents=True)
            a = {"exigencias_novas": [{"exigencia": "Índices econômicos definidos e justificados",
                                       "quem": "SEMAD/GERELA", "documento": "Diligência 251/2026",
                                       "fundamento": "Lei 14.133/2021, art. 69, § 5º"}]}
            self.assertEqual(sei_bot.AN.aprender_exigencias(arq, a), 1)
            self.assertEqual(sei_bot.AN.aprender_exigencias(arq, a), 0)
            txt = U.estado("banco_exigencias_aprendidas.md").read_text(encoding="utf-8")
            self.assertIn("art. 69", txt)
            self.assertIn("26_18_000000001-0", txt)


class ReavaliarPlanilhasTests(unittest.TestCase):
    def test_avisa_uma_vez_por_edicao_nova(self):
        import json, tempfile
        from pathlib import Path
        import sei_orcamento
        idx = {"onerado": {"composicao": {"95875": [2.75, "", ""]}}}
        ref = lambda f, m: {**idx, "_mes": m}
        enviados = []
        with tempfile.TemporaryDirectory() as tmp, patch.object(U, "BASE", Path(tmp)), \
                patch.object(sei_orcamento, "referencias_padrao", return_value=(ref, {"SINAPI": "2026-09"})), \
                patch.object(sei_bot.US, "unidades_do_chat", return_value=["GERCON"]), \
                patch.object(sei_bot.N, "enviar", side_effect=lambda t, **k: enviados.append(("txt", k.get("chat"))) or 1), \
                patch.object(sei_bot.N, "enviar_arquivo", side_effect=lambda c, l="": enviados.append(("arq", sei_bot.N.chat_atual())) or True), \
                patch("importlib.reload", side_effect=lambda m: m):
            with U.usar("GERCON"):
                pasta = U.raiz() / "envios" / "orcamentos" / "20261107_120000"
            pasta.mkdir(parents=True)
            (pasta / "conferencia.json").write_text(json.dumps({
                "arquivo": str(pasta / "orc.xlsx"), "regime": "onerado", "chat": 555,
                "declarados": {"SINAPI": ["2026-08"]},
                "lista": [{"aba": "PAV", "item": "1", "tabela": "SINAPI REF.", "codigo": "95875", "descricao": "",
                           "un": "", "dt": None, "quant": 10, "unit": 2.71, "fator": 1.22, "parcial": 33.1}]}),
                encoding="utf-8")
            self.assertEqual(sei_bot.G.reavaliar_planilhas(), 1)
            self.assertIn(("arq", 555), enviados)
            self.assertTrue((pasta / "comparativo_R+1_orc.xlsx").exists())
            self.assertEqual(sei_bot.G.reavaliar_planilhas(), 0)


if __name__ == "__main__":
    unittest.main()
