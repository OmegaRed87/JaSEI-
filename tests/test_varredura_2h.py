"""2026-11-09.5: varredura leve de 2 em 2 horas e registro da caixa."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import sei_bot
import sei_caixa


class RelogioTests(unittest.TestCase):
    def disparou(self, agora):
        with tempfile.TemporaryDirectory() as d, \
                patch.object(sei_bot.RT, "arq_conferencia_leve", return_value=Path(d) / "c.json"), \
                patch.object(sei_bot.R, "varredura_em_curso", return_value=False), \
                patch.object(sei_bot.R, "modulo_relatorio", return_value=SimpleNamespace(dia_util=lambda dia: True)), \
                patch.object(sei_bot.N, "em_thread") as et:
            sei_bot.RT.ROTINA["em_curso"] = False
            sei_bot.RT.conferencia_leve_relogio(agora)
            return [c.args for c in et.call_args_list]

    def test_horarios(self):
        self.assertEqual([(sei_bot.RT.conferencia_leve, "09:00")], self.disparou(datetime(2026, 11, 9, 9, 10)))
        self.assertEqual([], self.disparou(datetime(2026, 11, 9, 12, 10)))


S = lambda n: {"numero": n, "acao": "Enviado", "usuario": "u", "data": "01/01"}


class CaixaTests(unittest.TestCase):
    def test_registrar_movimentacao_acrescenta(self):
        with tempfile.TemporaryDirectory() as d:
            dia = Path(d) / "nao_existe_ainda"
            sei_caixa.registrar_movimentacao(dia, {"em": "09:00", "modo": "leve", "na_caixa": 5,
                                                   "novos": [], "subiram": [], "sairam": []})
            sei_caixa.registrar_movimentacao(dia, {"em": "11:00", "modo": "leve", "na_caixa": 6,
                                                   "novos": ["1"], "subiram": [], "sairam": []})
            r = json.loads((dia / "_movimentacoes.json").read_text(encoding="utf-8"))
        self.assertEqual(["09:00", "11:00"], [x["em"] for x in r])
        self.assertEqual(["1"], r[1]["novos"])

    def test_leve_mescla_novidades(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            dia = base / "2026-11-09"
            dia.mkdir()
            (base / "2026-11-08" / "p").mkdir(parents=True)      # 23.2-2 já existia: vira "com andamento"
            (base / "2026-11-08" / "p" / "dados.json").write_text(json.dumps({"numero": "23.2-2", "documentos": []}),
                                                                  encoding="utf-8")
            ant = {"dia": dia.name, "comparado_com": "2026-11-08", "na_caixa": 10,
                   "novos": [{"numero": "23.1-1", "novidade": "novo na caixa"}],
                   "com_andamento": [{"numero": "23.2-2", "novidade": "antigo"}], "sem_mudanca": 8, "sairam": [S("X")]}
            (dia / "_novidades.json").write_text(json.dumps(ant), encoding="utf-8")
            regs = [{"numero": "23.2-2", "documentos": [{"id": "1", "tipo": "x"}]}, {"numero": "23.3-3", "documentos": []}]
            sei_caixa.comparar_com_anterior(dia, regs, [S("X"), S("Y")], total=12, mesclar=True)
            r = json.loads((dia / "_novidades.json").read_text(encoding="utf-8"))
            txt = (dia / "_novidades.txt").read_text(encoding="utf-8")
        self.assertEqual(12, r["na_caixa"])
        self.assertEqual(["23.1-1", "23.3-3"], [x["numero"] for x in r["novos"]])
        self.assertEqual(["23.2-2"], [x["numero"] for x in r["com_andamento"]])
        self.assertEqual(["X", "Y"], [x["numero"] for x in r["sairam"]])
        self.assertEqual(12 - 2 - 1, r["sem_mudanca"])
        self.assertIn("23.1-1", txt)


class ColetarUnidadeTests(unittest.TestCase):
    def test_devolve_dict_leve(self):
        saida = 'Unidade: GERCON\nLEVE: {"novos": ["1"], "subiram": [], "sairam": []}\nok\n'
        with patch.object(sei_bot.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout=saida)) as run:
            codigo, d = sei_bot.CM.coletar_unidade("GERCON", leve=True)
        self.assertEqual((0, ["1"]), (codigo, d["novos"]))
        self.assertIn("--leve", run.call_args.args[0])
        with patch.object(sei_bot.subprocess, "run", return_value=SimpleNamespace(returncode=7, stdout="")):
            self.assertEqual((7, None), sei_bot.CM.coletar_unidade("GERCON", leve=True))


class TriagemInicialTests(unittest.TestCase):
    """2026-11-12.4: a verificação de movimentações faz a triagem inicial de quem chegou sem análise."""

    def pastas(self, d):
        nova, antiga = Path(d) / "novo", Path(d) / "antigo"
        nova.mkdir(), antiga.mkdir()
        (antiga / "analise.json").write_text('{"profundidade": "completa"}', encoding="utf-8")
        return {"1": nova, "2": antiga}

    def test_tria_so_quem_nao_tem_analise(self):
        with tempfile.TemporaryDirectory() as d:
            pastas = self.pastas(d)

            def claude(instrucao, painel=None):
                (pastas["1"] / "analise.json").write_text(json.dumps(
                    {"profundidade": "triagem", "classificacao": "Vistoria / laudo técnico", "prioridade": "média",
                     "pedido": "Interessado: <Fulano> quer vistoria."}), encoding="utf-8")
                return 0, "ok"

            with patch.object(sei_bot.AN, "pasta_do_processo", side_effect=pastas.get), \
                    patch.object(sei_bot.AN, "achar_claude", return_value="claude"), \
                    patch.object(sei_bot.AN, "instrucao_de", side_effect=lambda arq, arg: arg) as inst, \
                    patch.object(sei_bot.AN, "rodar_claude", side_effect=claude), \
                    patch.object(sei_bot.AN, "carimbar_lote"):
                linhas, triados = sei_bot.AN.triagem_inicial(["1", "2", "3"])
            self.assertEqual(f"triagem\n1\t{pastas['1']}", inst.call_args.args[1])   # o 2 tem análise; o 3 não foi lido
            self.assertEqual(["1"], triados)
            self.assertIn("triagem inicial de 1 processo", linhas[0])
            self.assertEqual('{"profundidade": "completa"}', (pastas["2"] / "analise.json").read_text(encoding="utf-8"))

    def test_sem_cota_avisa_e_nao_quebra(self):
        with tempfile.TemporaryDirectory() as d:
            pastas = self.pastas(d)
            with patch.object(sei_bot.AN, "pasta_do_processo", side_effect=pastas.get), \
                    patch.object(sei_bot.AN, "achar_claude", return_value="claude"), \
                    patch.object(sei_bot.AN, "instrucao_de", return_value="x"), \
                    patch.object(sei_bot.AN, "rodar_claude", return_value=(-3, "COTA_RESERVADA: limite do dia")), \
                    patch.object(sei_bot.AN, "carimbar_lote"):
                linhas, triados = sei_bot.AN.triagem_inicial(["1"])
            self.assertEqual((1, []), (len(linhas), triados))
            self.assertIn("rotina da noite", linhas[0])

    def test_cartao_de_quem_chegou(self):
        with tempfile.TemporaryDirectory() as d:
            pastas = self.pastas(d)                                   # 1 = sem análise; 2 = análise completa
            (pastas["1"] / "analise.json").write_text('{"profundidade": "triagem"}', encoding="utf-8")
            with patch.object(sei_bot.AN, "pasta_do_processo", side_effect=pastas.get), \
                    patch.object(sei_bot.CM, "enviar_cartao") as cartao, patch.object(sei_bot.time, "sleep"):
                sei_bot.AN.cartoes_da_leve(["2", "9"], ["1"])
            avisos = {c.args[0]: c.kwargs["aviso"] for c in cartao.call_args_list}
            self.assertEqual(["2", "9", "1"], list(avisos))
            self.assertIn("Chegou na caixa", avisos["2"])
            self.assertIn("análise anterior", avisos["2"])
            self.assertIn("Ainda sem análise", avisos["9"])
            self.assertIn("falta o estudo completo do processo", avisos["1"])
            self.assertNotIn("Chegou", avisos["1"])

    def test_triagem_nao_tira_da_fila_da_noite(self):
        with tempfile.TemporaryDirectory() as d:
            pastas = self.pastas(d)
            (pastas["1"] / "analise.json").write_text('{"profundidade": "triagem"}', encoding="utf-8")
            with patch.object(sei_bot.AN, "pasta_do_processo", side_effect=pastas.get), \
                    patch.object(sei_bot.AN, "ler_fila_da_noite", return_value={"1": "2000-01-01T00:00:00",
                                                                             "2": "2000-01-01T00:00:00"}):
                self.assertEqual(["1"], list(sei_bot.AN.pendentes_da_noite()))   # triagem espera a completa; a completa saiu


if __name__ == "__main__":
    unittest.main()
