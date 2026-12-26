"""A lista de segurança (_sem_analise.txt) enxerga quem voltou à caixa só com a análise antiga."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_planilha
import sei_unidades as U
from sei_resumo import tem_analise

DIA = "2026-12-25"
ANALISE = {"pedido": "Aprovar drenagem", "classificacao": "Outros", "profundidade": "completa"}


class ListaSemAnalise(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.dia = self.raiz / "caixa" / DIA
        self.dia.mkdir(parents=True)
        (self.raiz / "estado").mkdir()
        self.enterContext(patch.object(U, "raiz", return_value=self.raiz))
        self.enterContext(patch.object(U, "estado", side_effect=lambda n: self.raiz / "estado" / n))
        self.enterContext(patch("sei_busca.atualizar_indice", return_value={}))

    def processo(self, i, *, andamentos=True, nao_visualizado=False, **arquivos):
        numero = f"26.18.00000000{i}-0"
        pasta = self.dia / numero.replace(".", "_")
        pasta.mkdir()
        dados = {"numero": numero, "em_caixa": True, "houve_andamento": False, "documentos": [],
                 "nao_visualizado": nao_visualizado,
                 "data_chegada": f"0{i}/12/2026",
                 "andamentos": [{"data": "01/12/2026 09:00", "descricao": "Recebido"}] if andamentos is True else andamentos or []}
        for nome, conteudo in {"dados": dados, **arquivos}.items():
            (pasta / f"{nome}.json").write_text(json.dumps(conteudo), encoding="utf-8")
        return numero

    def listados(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, sei_planilha.main(argv=[]))
        linhas = (self.dia / "_sem_analise.txt").read_text(encoding="utf-8").splitlines()
        return [l.split("\t")[0] for l in linhas if not l.startswith("#")]

    def test_inclui_so_com_analise_antiga_e_nunca_analisado(self):
        antiga = self.processo(1, analise_anterior=ANALISE)
        outra_unidade = self.processo(2, analise_anterior={**ANALISE, "unidade": "DIRPPO"})
        nunca = self.processo(3)
        so_registro = self.processo(4, analise_anterior=ANALISE, analise={"marcador_aplicado": {"nome": "X"}})
        self.assertEqual([antiga, outra_unidade, nunca, so_registro], self.listados())

    def test_copia_da_antiga_so_falta_se_houve_andamento_depois(self):
        def caso(i, descricao, data="20/12/2026 09:00", **atual):
            return self.processo(i, andamentos=[{"data": data, "descricao": descricao}],
                                 analise_anterior=antiga, analise={**antiga, **atual})
        antiga = {**ANALISE, "analisado_em": "2026-12-10T10:00"}
        copia = caso(1, "Registro de documento externo")
        com_titulo = caso(2, "Registro de documento externo", pedido_curto="Drenagem")
        caso(3, "Processo atribuído para m111")
        caso(4, "Processo atribuído para m111", pedido_curto="Drenagem")
        caso(5, "Registro de documento externo", data="09/12/2026 09:00")
        caso(6, "Registro de documento externo", analisado_em="2026-12-21T10:00")     # refeita depois
        titulo_na_antiga = self.processo(
            7, andamentos=[{"data": "20/12/2026 09:00", "descricao": "Recebido"}],
            analise_anterior={**antiga, "pedido_curto": "Drenagem"}, analise=antiga)
        self.assertEqual([copia, com_titulo, titulo_na_antiga], self.listados())
        self.assertFalse(tem_analise(self.dia / titulo_na_antiga.replace(".", "_")))
        self.assertFalse(tem_analise(self.dia / com_titulo.replace(".", "_")))        # o lote não a pula

    def test_nao_inclui_quem_tem_analise_propria_ou_nao_abriu(self):
        self.processo(1, analise=ANALISE)
        self.processo(2, analise=ANALISE, analise_anterior=ANALISE)     # base antiga: analisado aqui
        self.processo(3, analise={**ANALISE, "versoes_texto": {"1": "a"}})   # texto lido depois
        self.processo(4, andamentos=False, analise_anterior=ANALISE)
        # Os dois abaixo o lote sempre pula: na lista, segurariam as detalhadas a cada passagem.
        self.processo(5, nao_visualizado=True, analise_anterior=ANALISE)
        for ilegivel in (self.processo(6, analise_anterior=ANALISE), self.processo(7)):
            (self.dia / ilegivel.replace(".", "_") / "analise.json").write_text("{", encoding="utf-8")
        self.assertEqual([], self.listados())

    def test_quem_ja_esta_na_fila_da_noite_espera_por_ela(self):
        numero = self.processo(1, analise_anterior=ANALISE)
        fila = self.raiz / "estado" / "_analisar_a_noite.json"
        fila.write_text(json.dumps({"processos": {numero: "2026-12-25T10:00:00"}}), encoding="utf-8")
        self.assertEqual([], self.listados())
        fila.write_text("{", encoding="utf-8")                           # fila ilegível não derruba a planilha
        self.assertEqual([numero], self.listados())


if __name__ == "__main__":
    unittest.main()
