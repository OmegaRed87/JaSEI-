"""27/12/2026 (dono): 23.18.000003671-4 ficou noites sem leitura, porque o SEI não entregava o histórico inteiro."""
import asyncio
import json
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, Mock, patch

import sei_caixa as c
import sei_manutencao as m
from tests.test_rev2_caixa_correcoes import ANDAM, Base, preparar_coleta


def andamento(dia, descricao):
    return {"data": f"{dia:02d}/11/2026 10:00", "unidade": "U", "usuario": "m", "descricao": descricao}


class HistoricoQueOSeiNaoEntrega(unittest.TestCase):
    def ler(self, quadros, anteriores, erro=True, total=785):
        estado = {}
        with patch.multiple(c, contar_na_tela=AsyncMock(return_value=1), clicar=AsyncMock(), urls_vis=lambda p: (),
                            esperar_troca=AsyncMock(return_value=True), checar_sessao=Mock(),
                            procurar=AsyncMock(side_effect=[None, "link"]), historico_com_erro_do_sei=AsyncMock(return_value=erro),
                            historico_nos_quadros=AsyncMock(side_effect=quadros),
                            total_do_historico=AsyncMock(return_value=total if quadros[0] else None)), \
                patch.object(c.asyncio, "sleep", AsyncMock()):
            return asyncio.run(c.ler_andamentos(None, Mock(), estado, anteriores=anteriores)), estado

    def setUp(self):
        self.meio = [andamento(20, f"d{i}") for i in range(97)]
        self.antigos = [andamento(5, "a1"), andamento(4, "a2")]

    def test_documento_excluido_nao_impede_a_leitura(self):
        # a exclusão tira o nome do documento da linha antiga: as 3 linhas de ligação deixam de ser iguais
        anteriores = [andamento(21, "Gerado documento público 1 (Despacho 316)"), *self.meio, *self.antigos]
        novas = [andamento(23, "Conclusão do processo na unidade"), andamento(23, "Exclusão do documento 1"),
                 andamento(21, "Gerado documento público 1"), *self.meio]
        lido, estado = self.ler([novas, []], anteriores)
        self.assertEqual(novas + self.antigos, lido)
        self.assertTrue(estado["historico_incompleto"])
        self.assertFalse(estado["historico_confirmado"])

    def test_primeira_leitura_guarda_o_que_o_sei_entregou(self):
        novas = [andamento(21, "x"), *self.meio, *self.antigos]
        lido, estado = self.ler([novas, []], None)
        self.assertEqual(novas, lido)
        self.assertTrue(estado["historico_incompleto"])

    def test_erro_sem_o_total_na_tela_tambem_guarda(self):
        novas = [andamento(21, "x"), andamento(21, "y"), andamento(21, "z"), *self.meio]
        lido, estado = self.ler([novas, []], [andamento(21, "outro"), *self.meio, *self.antigos], total=None)
        self.assertEqual(novas + self.antigos, lido)
        self.assertTrue(estado["historico_incompleto"])

    def test_erro_ja_na_abertura_fica_marcado(self):
        lido, estado = self.ler([[]], None)
        self.assertEqual([], lido)
        self.assertTrue(estado["historico_incompleto"])


class ChegadaSemHistorico(unittest.TestCase):
    def test_historico_nao_lido_nao_vira_processo_gerado_na_unidade(self):
        # 01/01/2027: 6 processos da GERAAM sem andamento lido saíam como "gerado ou iniciado na unidade"
        for andamentos, incompleto in (([], True), ([], False), ([andamento(5, "x")], True)):
            with self.subTest(andamentos=andamentos, incompleto=incompleto):
                obs = c.calcular_datas(andamentos, "U", incompleto)["obs_datas"]
                self.assertIn("não confirmada", obs)
                self.assertNotIn("gerado", obs)
        self.assertIn("gerado", c.calcular_datas([andamento(5, "x")], "U")["obs_datas"])


class DepoisDaLeitura(Base):
    def test_historico_que_volta_a_abrir_e_lido(self):
        arq = preparar_coleta(self, ANDAM)
        ant = self.tmp / "caixa/2026-11-13/26_18_000000001-0/dados.json"
        ant.write_text(json.dumps({"numero": "26.18.000000001-0", "andamentos": [],
                                   "historico_incompleto": datetime.now().isoformat(), "documentos": [{"id": "11", "tipo": "html"}]}))
        arq.write_text(json.dumps({**json.loads(arq.read_text()), "chaves": []}))
        reg = {"numero": "26.18.000000001-0", "unidade": "SEINFRA/GEREST", "coluna": "Recebidos"}
        asyncio.run(c.coletar_processo(None, reg, {}, self.tmp / "caixa/2026-11-14/26_18_000000001-0", True))
        self.assertEqual(3, len(reg["andamentos"]))
        self.assertIsNot(False, reg.get("houve_andamento"))

    def test_releitura_sem_novidade_vale_no_lugar_da_antiga(self):
        arq = preparar_coleta(self, ANDAM)
        ant = self.tmp / "caixa/2026-11-13/26_18_000000001-0/dados.json"
        ant.write_text(json.dumps({**json.loads(ant.read_text()), "historico_incompleto": "2026-11-13T10:00:00"}))
        reg = {"numero": "26.18.000000001-0", "unidade": "SEINFRA/GEREST", "coluna": "Recebidos"}
        hoje = self.tmp / "caixa/2026-11-14/26_18_000000001-0"
        asyncio.run(c.coletar_processo(None, reg, {"historico_parada": {"pagina": 1}}, hoje, True))
        self.assertFalse(reg["houve_andamento"])
        self.assertTrue(c.historico_cortado(reg))       # emendado sem o total: segue marcado…
        self.assertFalse(c.reler_cortado(reg))          # …mas com a data de hoje, para não reabrir toda noite
        self.assertEqual(str(hoje), json.loads(arq.read_text())["pasta"])

    def test_analise_e_avisada(self):
        for andamentos, trecho in ((ANDAM, "3 lidos"), ([], "nenhum foi lido")):
            reg = {"numero": "26.18.000000001-0", "unidade": "SEINFRA/GEREST", "em_caixa": True, "andamentos": andamentos,
                   "documentos": [], "historico_incompleto": "2026-12-27T08:00:00"}
            c.gravar_processo(self.tmp / "p", reg)
            texto = (self.tmp / "p/para_analise.txt").read_text()
            self.assertIn("HISTÓRICO INCOMPLETO", texto)
            self.assertIn(trecho, texto)

    def test_resumo_da_noite_lista_quem_ficou_sem_leitura(self):
        def estado(pasta, numero, **campos):
            pasta.mkdir(parents=True, exist_ok=True)
            (pasta / f"{numero}.json").write_text(json.dumps({"numero": numero, **campos}))
        geraam = self.tmp / "unidades/GERAAM/estado"
        estado(geraam, "23.18.1", em_caixa=True, sem_coleta="erro na coleta")
        estado(geraam, "23.18.2", em_caixa=False, sem_coleta="erro na coleta")
        estado(self.tmp / "estado", "23.18.3", em_caixa=True, sem_coleta="não visualizado")
        estado(self.tmp / "estado", "23.18.4", em_caixa=True, sem_coleta="")
        self.assertEqual(["23.18.1 (GERAAM)"], m.sem_leitura())


if __name__ == "__main__":
    unittest.main()
