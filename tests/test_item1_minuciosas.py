import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from jasei import analise as AN, rotinas as RT


class Minuciosas(unittest.TestCase):
    def test_rotina_registra_motivo_se_interrompida_ao_ceder_a_vaga(self):
        tarefa = RT.N.Tarefa()

        def ceder(tarefa, parar):
            tarefa.parar = True
            return False

        with (patch.object(RT.N, "tarefa", tarefa), patch.object(RT.N, "evento") as evento,
              patch.object(RT, "candidatos_minuciosa", return_value=[("GEREST", "sintético")]),
              patch.object(AN, "dentro_da_rotina", return_value=True), patch.object(RT.FP, "ceder", side_effect=ceder)):
            self.assertEqual(RT.aprofundar_ate_o_fim(Mock()), (0, 1))
        evento.assert_called_once_with("rotina", etapa="minuciosas_fim", feitos=0, motivo="rotina interrompida")

    def test_pedido_completo_identifica_documentos_e_paginas(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            desenho = "Projeto (7654321)"
            nomes = [f"Despacho ({1234500 + n})" for n in range(45)]
            coleta = {"documentos": [{"nome": n} for n in nomes] + [
                {"nome": desenho, "desenho": True, "imagens": ["046_img_p1.png", "046_img_p2.png"]}]}
            parcial = {"cobertura": {"documentos_conferidos": [nomes[0]],
                                    "nao_lidos": [{"documento": n, "motivo": "falta leitura"} for n in nomes[1:]]},
                       "pranchas": [{"documento": desenho, "folha": "HID-001 (pág. 1)",
                                     "resultado": "confere", "conferido": "sentido da rede"}]}
            (pasta / "dados.json").write_text(json.dumps(coleta))
            (pasta / "analise.json").write_text(json.dumps(parcial))
            (pasta / "pranchas_conferidas.md").write_text("Registro da conferência anterior")
            pedido = AN.o_que_falta_na_parcial(pasta)
            self.assertIn("Itens pendentes (46)", pedido)
            self.assertIn(f"{nomes[-1]}: falta leitura", pedido)
            self.assertIn(f"{desenho}, folha pág. 2 (046_img_p2.png)", pedido)
            self.assertNotIn("046_img_p1.png", pedido)
            self.assertIn(f"Já conferidos no analise.json (2):\n- {nomes[0]}", pedido)
            self.assertIn("HID-001 (pág. 1): sentido da rede", pedido)
            self.assertIn("Leia também pranchas_conferidas.md por inteiro", pedido)

    def test_prancha_pendente_pelo_carimbo_sem_confundir_com_pagina(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            desenho = "Projeto (7654321)"
            coleta = {"documentos": [{"nome": desenho, "desenho": True,
                                      "imagens": ["001_img_p3.png", "001_img_p7.png"]}]}
            parcial = {"cobertura": {"documentos_conferidos": [desenho]},
                       "pranchas": [{"documento": desenho, "folha": "01/02",
                                     "resultado": "confere"}]}
            (pasta / "dados.json").write_text(json.dumps(coleta))
            pendentes, conferidos = RT.itens_da_parcial(pasta, parcial)
            self.assertEqual(list(pendentes.values()), [f"{desenho}, folha 2/2: falta a linha em pranchas"])
            self.assertIn(f"{desenho}, folha 01/02: confere", conferidos.values())

    def test_avanco_exige_reducao_do_conjunto_e_esgota(self):
        with TemporaryDirectory() as tmp, patch.object(RT.N, "enviar") as aviso:
            pasta = Path(tmp)
            arq = pasta / "analise.json"
            estado = pasta / "parcial.json"
            a, b, c = ("Projeto (1234567), folha 1/3", "Projeto (1234567), folha 2/3",
                       "Projeto (1234567), folha 3/3")
            numero, ids = "sintético", ["1"]

            def rodada(itens, lidos, etapa="continuar"):
                vigente = RT.AnaliseVigente(arq)
                parcial = {"pedido": "Pedido", "profundidade": "minuciosa",
                           "cobertura": {"documentos_total": 10, "documentos_lidos": lidos,
                                         "pranchas_total": 3, "pranchas_conferidas": 0,
                                         "nao_lidos": [{"documento": n, "motivo": f"pendente na rodada {lidos}"}
                                                       for n in itens]}}
                arq.write_text(json.dumps(parcial))
                self.assertEqual(RT.resultado_minuciosa(vigente, numero, etapa, ids, 0), "parcial")
                return json.loads(estado.read_text())["sem_avanco"]

            with patch.object(RT, "arq_parcial", return_value=estado):
                self.assertEqual(rodada([a, b, c], 1, ""), 0)
                self.assertEqual(rodada([a, b, c], 2), 1)
                self.assertEqual(rodada([a, b], 2), 0)
                self.assertEqual(rodada([a, c], 3), 1)
                self.assertEqual(rodada([a, c], 4), RT.CONTINUACOES_SEM_AVANCO)
                self.assertEqual(RT.estado_parcial(numero, ids), "esgotada")
                self.assertEqual(RT.estado_parcial(numero, ids + ["2"]), "documento_novo")
                aviso.assert_called_once()

    def test_continua_adia_sem_abrir_claude_quando_nao_cabe(self):
        """Aprofundar todas segue sem os tetos do plano, mas não abre o Claude se a chamada não cabe no limite real."""
        with (TemporaryDirectory() as tmp, patch.dict(RT.MINUC), patch.dict(RT.N.KILL, ativo=False),
              patch.object(RT.CC, "arq", return_value=Path(tmp) / "contas.json"),
              patch.object(RT.Q, "custo_previsto", return_value=4),
              patch.object(RT.Q, "cota_permite", return_value=(False, "não cabe")) as cota,
              patch.object(RT.CC, "trocar_se_esgotada", return_value=None),
              patch.object(AN, "instrucao_de") as preparar, patch.object(RT.subprocess, "Popen") as abrir):
            self.assertEqual(RT._minuciosa_de_fundo(None, "sintético", "continua", Path(tmp)), "reservada")
            cota.assert_called_with(previsto=4, regra_manha=False, so_limite_real=True)
            self.assertEqual(RT.MINUC["situacao"], "não cabe")
            preparar.assert_not_called()
            abrir.assert_not_called()

    def test_limite_real_conta_a_chamada_prevista(self):
        Q = RT.Q
        agora = Q.datetime(2026, 11, 30, 10, 0)
        plano = {"dados": {"sessao_pct": 0.8, "sessao_reinicia": "2026-11-30T12:00", "semana_pct": 0.3}}
        with patch.dict(Q.PLANO, plano, clear=True), patch.object(Q, "ler_cota", return_value={}), \
                patch.object(Q, "capacidade_janela", return_value=10.0), patch.object(Q, "_limite_lido", return_value=("", None)):
            pode, motivo = Q.cota_permite(agora, previsto=3, regra_manha=False, so_limite_real=True)
            self.assertFalse(pode)
            self.assertIn("não cabe", motivo)
            self.assertTrue(Q.cota_permite(agora, previsto=1, regra_manha=False, so_limite_real=True)[0])


if __name__ == "__main__":
    unittest.main()
