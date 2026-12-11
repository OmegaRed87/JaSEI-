"""Retomada da montagem e das sugestões de orçamento com falhas nas gravações."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import sei_bot  # noqa: F401
import sei_levantamento as L
import sei_montagem as M
import sei_tabelas
import sei_unidades as U
from jasei import analise as AN, nucleo as N
from jasei.ia import etapas
from jasei.unidades import gercon as G


NUM = "26.18.000000001-1"
DIG = "26180000000011"
VOLTA = datetime(2026, 12, 9, 14, 20)
RECUSA = {"ok": False, "motivo": "Limite", "espera_ate": VOLTA}


class Queda(BaseException):
    """Simula interrupção sem executar o tratamento de erros da rodada."""


def oferta(conta="codex2", fabricante="codex"):
    return {"ok": True, "ident": conta, "conta": conta, "fabricante": fabricante,
            "modelo": "modelo", "id_cli": fabricante, "tarefa": "orcamento"}


class OrcamentoF5(unittest.TestCase):
    def mock(self, obj, nome, **kw):
        return self.enterContext(patch.object(obj, nome, **kw))

    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.mock(U, "BASE", new=base)
        self.enterContext(U.usar("GERCON"))
        self.pasta = M.pasta_obra(DIG)
        self.pasta.mkdir(parents=True)
        self.projeto = self.pasta / "nota PAV.pdf"
        self.projeto.write_text("10", encoding="utf-8")
        self.mock(G, "arquivos_do_projeto", return_value=[self.projeto])
        self.mock(G, "modelos_para_orcar", return_value={p: "modelo" for p in M.PAPEIS})
        self.mock(G, "numero_do_processo", return_value=NUM)
        self.escopo = self.mock(G, "escopo_do_orcamento", return_value=("parcial", "Via A", "Escopo"))
        self.db = self.mock(G, "data_base_atual", return_value={"SINAPI": "2026-11"})
        self.mock(M, "_itens_do_modelo", return_value=[])
        self.montar = self.mock(M, "montar_orcamento", side_effect=lambda n, a, m, o, rev, **kw:
                               self.montagem(rev, o_que_entra=kw["o_que_entra"]))
        self.revisar = self.mock(M, "revisar", side_effect=lambda *a, **kw:
                                self.montagem(M.estado_obra(DIG)["rev"] + 1, o_que_entra=kw["o_que_entra"]))
        self.mock(sei_tabelas, "INDICE", new=base)
        self.mock(sei_tabelas, "indice", return_value={
            "onerado": {"composicao": {"123": [31.5, "Composição", "m"]}},
            "desonerado": {"composicao": {"123": [27.0, "Composição", "m"]}},
        })
        self.ativa = self.mock(AN.piloto, "no_piloto", return_value=True)
        self.decidir = self.mock(AN.piloto, "decidir", side_effect=lambda *a, **kw: oferta())
        for nome in ("preparar_tentativa", "concluir", "liberar"):
            self.mock(AN.piloto, nome)
        self.coleta = self.mock(AN, "pasta_do_processo", return_value=None)
        self.mock(AN, "acesso_processo_avulso", return_value=True)
        self.mock(AN, "instrucao_de", return_value="Orçamento")
        self.executar = self.mock(AN, "executar_arquivos_avulsos", side_effect=self.sugerir)
        self.consolidar = self.mock(G, "_consolidar_sugestoes", wraps=G._consolidar_sugestoes)
        self.cartao = self.mock(G, "_enviar_orcamento")
        self.mock(N, "Painel", return_value=Mock())
        self.mock(N, "tarefa_interrompida", return_value=False)
        for nome in ("enviar", "enviar_arquivo", "evento", "registrar"):
            self.mock(N, nome)

    def montagem(self, rev, *, o_que_entra="Via A"):
        pasta = self.pasta / f"R{rev}"
        planilhas = {p: str(pasta / f"{p}.xlsx") for p in M.PAPEIS}
        r = {"rev": rev, "obra": "Obra", "planilhas": planilhas}
        lev = L.levantamento([], escopo="parcial", o_que_entra=o_que_entra)
        lev["gap"]["trechos"] = [{"de": "PV1", "para": "PV2", "comp": 10}]
        lev["pav"]["trechos"] = [{"area": int(self.projeto.read_text())}]
        N._gravar_json_atomico(pasta / "levantamento.json", lev)
        for planilha in planilhas.values():
            Path(planilha).write_bytes(b"planilha")
        N._gravar_json_atomico(pasta / "resultado.json", r)
        est = dict(M.estado_obra(DIG), rev=rev, obra="Obra", numero=NUM, ultima=planilhas)
        est.pop("aprovada", None)
        M.gravar_estado_obra(DIG, est)
        return r

    def sugerir(self, *_, insumos_json, **kw):
        grupo = insumos_json["sugestoes_pedido.json"]["grupo"]
        return {"sugestoes.json": json.dumps({"itens_sugeridos": [
            {"descricao": grupo, "cod": "123", "tabela": "SINAPI REF.", "preco_onerado": 999},
            {"descricao": "Código ausente", "cod": "999", "tabela": "SINAPI"},
        ]})}

    def pedidos(self):
        return [(c.kwargs["insumos_json"]["sugestoes_pedido.json"]["grupo"], c.kwargs["slot"])
                for c in self.executar.call_args_list]

    def manifesto(self):
        return etapas.ler(DIG, "orcamento")

    def ler(self, nome, rev=1):
        return json.loads((self.pasta / f"R{rev}" / nome).read_text())

    def montagem_legada(self):
        self.montagem(1)
        est = M.estado_obra(DIG)
        est["assinatura"] = G._assinatura_orcamento([self.projeto], est, "parcial")
        M.gravar_estado_obra(DIG, est)
        return self.pasta / "R1"

    def test_fontes_da_coleta_mudaram_sem_mudar_medidas(self):
        pasta = self.pasta / "coleta"
        docs = pasta / "documentos"
        docs.mkdir(parents=True)
        (pasta / "dados.json").write_text("{}")
        analise = pasta / "analise.json"
        analise.write_text('{"premissa": "drenagem em concreto"}')
        prancha = docs / "001.txt"
        prancha.write_text("Prancha inicial")
        self.coleta.return_value = pasta
        G.orcar_projeto(DIG)
        for arquivo, novo in ((analise, '{"premissa": "drenagem em PEAD"}'),
                              (prancha, "Prancha corrigida")):
            with self.subTest(arquivo=arquivo.name):
                antes = self.ler("sugestoes.json")["_assinatura_etapas"]
                arquivo.write_text(novo)
                self.executar.reset_mock()
                G.orcar_projeto(DIG)
                self.assertIn(("drenagem", "codex2"), self.pedidos())
                self.assertNotEqual(self.ler("sugestoes.json")["_assinatura_etapas"], antes)
        self.revisar.assert_not_called()

    def test_revisao_legada_com_recorte_diferente_e_refeita(self):
        self.montagem_legada()
        self.escopo.return_value = ("parcial", "Via B", "Escopo da Via B")
        G.orcar_projeto(DIG)
        self.revisar.assert_called_once()
        self.assertEqual(self.revisar.call_args.kwargs["o_que_entra"], "Via B")
        self.assertEqual(self.cartao.call_args.args[1]["rev"], 2)

    def test_levantamento_ausente_ou_incompleto_impede_reuso(self):
        G.orcar_projeto(DIG)
        (self.pasta / "R1" / "levantamento.json").unlink()
        self.executar.reset_mock()
        G.orcar_projeto(DIG)
        self.assertEqual(self.montar.call_count, 2)
        self.assertEqual(self.cartao.call_args.args[1]["rev"], 2)
        r2 = self.pasta / "R2"
        N._gravar_json_atomico(r2 / "levantamento.json", {"gap": {"trechos": []}})
        montagem = json.loads((self.pasta / "_montagem_R2.json").read_text())
        with self.assertRaisesRegex(ValueError, "levantamento"):
            G._sugestoes_por_etapas(M, r2, self.ler("resultado.json", rev=2), montagem)

    def test_recorte_de_pavimentacao_valida_sinapi_ao_gerar_e_ao_retomar(self):
        self.decidir.side_effect = [oferta(), oferta(), RECUSA, oferta()]
        G.orcar_projeto(DIG)
        ref = next(g["ref"] for chave, g in self.manifesto()["concluidos"].items()
                   if chave.startswith("pavimentacao-"))
        dados = json.loads((self.pasta / ref).read_text())
        item = dados["sugestoes"]["itens_sugeridos"][0]
        with self.subTest(etapa="geração"):
            self.assertIn("SICRO", item.get("aviso_normativo", ""))
        G.orcar_projeto(DIG)
        self.assertEqual([nome for nome, _ in self.pedidos()], ["drenagem", "pavimentacao", "geral"])
        item = next(i for i in self.ler("sugestoes.json")["itens_sugeridos"] if i["descricao"] == "pavimentacao")
        self.assertIn("SICRO", item.get("aviso_normativo", ""))

    def test_matriz_nova_refaz_revisao_com_mesma_origem_federal(self):
        origem = self.mock(G, "_recursos_processo", return_value={"tipo": "uniao"})
        G.orcar_projeto(DIG)
        origem.return_value = {"tipo": "uniao", "matriz_riscos": ["099"]}
        G.orcar_projeto(DIG)
        self.assertEqual(M.estado_obra(DIG)["rev"], 2)
        origem.return_value["instrumentos"] = [{"documento": "100", "trecho": "Contrato de Repasse"}]
        G.orcar_projeto(DIG)
        self.assertEqual(M.estado_obra(DIG)["rev"], 3)

    def test_origem_informada_preserva_matriz_e_instrumento_no_corpo(self):
        processo = self.pasta / "coleta"
        documentos = processo / "documentos"
        documentos.mkdir(parents=True)
        arquivo = documentos / "21.txt"
        arquivo.write_text("Anexo: matriz de riscos. Contrato de Repasse 123 via Transferegov.", encoding="utf-8")
        N._gravar_json_atomico(processo / "dados.json", {
            "documentos": [{"ordem": "21", "titulo": "Projeto Básico", "arquivo": arquivo.name}],
        })
        self.coleta.return_value = processo
        detectar = self.mock(G, "_recursos_civis", return_value={"tipo": "uniao"})
        insumos = self.mock(G, "_insumos_civis", side_effect=ValueError("fim da coleta"))
        with self.assertRaisesRegex(ValueError, "fim da coleta"):
            G._revisao_civil(M, DIG, NUM, [], {}, {"info": {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "municipal_pelo_formulario": True}})
        detectar.assert_not_called()
        origem = insumos.call_args.args[1]["origem_recurso"]
        self.assertEqual(origem["tipo"], "sem_uniao")
        self.assertEqual(origem["matriz_riscos"], ["21"])
        self.assertEqual([i["documento"] for i in origem["instrumentos"]], ["21"])
        arquivo.write_text("Projeto revisado sem anexos.", encoding="utf-8")
        origem = G._origem_do_orcamento(NUM, {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "municipal_pelo_formulario": True}, detectar)
        self.assertEqual(origem["matriz_riscos"], [])
        self.assertEqual(origem["instrumentos"], [])

    def test_origem_informada_dispensa_classificacao_na_infraestrutura(self):
        M.gravar_estado_obra(DIG, {"info": {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "municipal_pelo_formulario": True}})
        processo = self.pasta / "coleta"
        N._gravar_json_atomico(processo / "dados.json", {"documentos": [
            {"ordem": "21", "titulo": "Matriz de riscos", "arquivo": "21.pdf"},
            {"ordem": "22", "titulo": "Contrato de Repasse", "arquivo": "22.pdf"},
        ]})
        (processo / "documentos").mkdir()
        for nome in ("21.pdf", "22.pdf"):
            (processo / "documentos" / nome).write_bytes(b"Documento simulado")
        self.coleta.return_value = processo
        detectar = self.mock(G, "_recursos_processo", return_value={"tipo": "uniao"})
        with patch("pymupdf.open") as abrir_pdf:
            G.orcar_projeto(DIG)
            G.orcar_projeto(DIG)
        self.assertEqual(abrir_pdf.call_count, 2)
        detectar.assert_not_called()
        origem = self.montar.call_args.kwargs["origem_recurso"]
        self.assertEqual(origem["tipo"], "sem_uniao")
        self.assertEqual(origem["matriz_riscos"], ["21"])
        self.assertEqual([i["documento"] for i in origem["instrumentos"]], ["22"])

    def test_origem_informada_dispensa_classificacao_na_retomada_civil(self):
        detectar = self.mock(G, "_recursos_civis", return_value={"tipo": "uniao"})
        insumos = self.mock(G, "_insumos_civis", side_effect=ValueError("fim da coleta"))
        with self.assertRaisesRegex(ValueError, "fim da coleta"):
            G._revisao_civil(M, DIG, NUM, [], {}, {"info": {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "municipal_pelo_formulario": True}})
        detectar.assert_not_called()
        self.assertEqual(insumos.call_args.args[1]["origem_recurso"]["tipo"], "sem_uniao")

    def test_revalida_preco_do_parcial_sem_repetir_chamada(self):
        self.decidir.side_effect = [oferta(), RECUSA, oferta(), oferta()]
        G.orcar_projeto(DIG)
        ref, = [g["ref"] for g in self.manifesto()["concluidos"].values()]
        parcial = self.pasta / ref
        dados = json.loads(parcial.read_text())
        dados["sugestoes"]["itens_sugeridos"][0]["preco_onerado"] = 999
        N._gravar_json_atomico(parcial, dados)
        G.orcar_projeto(DIG)
        self.assertEqual([nome for nome, _ in self.pedidos()], ["drenagem", "pavimentacao", "geral"])
        drenagem, = [i for i in self.ler("sugestoes.json")["itens_sugeridos"] if i["descricao"] == "drenagem"]
        self.assertEqual(drenagem["preco_onerado"], 31.5)

    def test_parcial_que_perdeu_itens_precisa_ser_reposto_antes_de_publicar(self):
        self.decidir.side_effect = [oferta(), RECUSA, RECUSA, oferta(), oferta(), oferta()]
        G.orcar_projeto(DIG)
        ref, = [g["ref"] for g in self.manifesto()["concluidos"].values()]
        parcial = self.pasta / ref
        dados = json.loads(parcial.read_text())
        dados["sugestoes"]["itens_sugeridos"] = []
        N._gravar_json_atomico(parcial, dados)
        G.orcar_projeto(DIG)
        self.consolidar.assert_not_called()
        self.assertFalse((self.pasta / "R1" / "sugestoes.json").exists())
        G.orcar_projeto(DIG)
        self.assertEqual([nome for nome, _ in self.pedidos()], ["drenagem", "drenagem", "pavimentacao", "geral"])
        self.assertIn("drenagem", [i["descricao"] for i in self.ler("sugestoes.json")["itens_sugeridos"]])

    def test_disciplina_vazia_e_prancha_sem_medida(self):
        lev = L.levantamento([])
        lev["gap"]["trechos"] = [{"de": "PV1", "para": "PV2"}]
        pedido = {"levantamento_dados": lev}
        self.assertEqual(list(dict(G._grupos_sugestoes(pedido, {}, {}))), ["drenagem", "geral"])
        lev["arquivos"].append({"nome": "Projeto de sinalização.pdf", "tipo": "PDF"})
        self.assertEqual(list(dict(G._grupos_sugestoes(pedido, {}, {}))), ["drenagem", "pavimentacao", "geral"])

    def test_adota_publicacao_legada_com_pedido_e_escopo_comprovados(self):
        dir_rev = self.montagem_legada()
        alvo = M.pedir_sugestoes(dir_rev, self.db.return_value)
        sug = G._validar_sugestoes_orcamento(M, {"itens_sugeridos": [
            {"descricao": "Sugestão legada", "cod": "123", "tabela": "SINAPI REF.", "grupo": "geral"},
        ]}, self.db.return_value)
        N._gravar_json_atomico(alvo, sug)
        G.orcar_projeto(DIG)
        self.executar.assert_not_called()
        self.revisar.assert_not_called()
        self.assertEqual(self.ler("sugestoes.json")["itens_sugeridos"], sug["itens_sugeridos"])
        self.assertEqual(self.manifesto()["pendentes"], [])

    def test_publicacao_legada_inferida_pelo_servico_e_revalidada_por_ramo(self):
        dir_rev = self.montagem_legada()
        alvo = M.pedir_sugestoes(dir_rev, self.db.return_value)
        N._gravar_json_atomico(alvo, {"itens_sugeridos": [
            {"descricao": "Pavimentação (CBUQ)", "cod": "123", "tabela": "SINAPI REF."},
        ]})
        G.orcar_projeto(DIG)
        item, = self.ler("sugestoes.json")["itens_sugeridos"]
        self.assertIn("SICRO", item.get("aviso_normativo", ""))
        self.executar.assert_not_called()

    def test_publicacao_legada_sem_disciplina_comprovada_refaz_recortes(self):
        dir_rev = self.montagem_legada()
        alvo = M.pedir_sugestoes(dir_rev, self.db.return_value)
        N._gravar_json_atomico(alvo, {"itens_sugeridos": [
            {"descricao": "Serviço genérico", "cod": "123", "tabela": "SINAPI REF."},
        ]})
        G.orcar_projeto(DIG)
        self.assertEqual([nome for nome, _ in self.pedidos()], ["drenagem", "pavimentacao", "geral"])
        self.assertEqual(self.manifesto()["pendentes"], [])

    def test_publicacao_legada_com_outra_data_base_exige_novas_sugestoes(self):
        dir_rev = self.montagem_legada()
        alvo = M.pedir_sugestoes(dir_rev, {"SINAPI": "2026-10"})
        N._gravar_json_atomico(alvo, {"itens_sugeridos": []})
        G.orcar_projeto(DIG)
        self.revisar.assert_not_called()
        self.assertEqual([nome for nome, _ in self.pedidos()], ["drenagem", "pavimentacao", "geral"])

    def test_limite_depois_de_montar_e_reabrir_a_mesma_revisao(self):
        self.decidir.side_effect = [RECUSA, oferta(), oferta(), oferta()]
        G.orcar_projeto(DIG)
        self.executar.assert_not_called()
        self.assertEqual(M.estado_obra(DIG)["rev"], 1)
        self.assertEqual(N.enviar_arquivo.call_count, 3)
        self.assertEqual(self.manifesto()["espera_ate"], VOLTA.isoformat())
        self.assertEqual(len(self.manifesto()["pendentes"]), 3)
        self.assertEqual(self.ler("_sugestoes_pendentes.json")["motivo"], "Limite")
        G.orcar_projeto(DIG)
        G.orcar_projeto(DIG)
        self.montar.assert_called_once()
        self.revisar.assert_not_called()
        self.consolidar.assert_called_once()
        self.assertEqual(len(self.pedidos()), 3)
        self.assertFalse((self.pasta / "R1" / "_sugestoes_pendentes.json").exists())

    def test_limite_no_meio_e_retomada_com_outro_fabricante(self):
        def executar(*args, **kw):
            if kw["slot"] == "claude" and kw["insumos_json"]["sugestoes_pedido.json"]["grupo"] == "pavimentacao":
                kw["decisao_piloto"].update(resultado="limite", bloqueado_ate=VOLTA)
                raise ValueError("Cota esgotada")
            return self.sugerir(*args, **kw)

        self.executar.side_effect = executar
        self.decidir.side_effect = [oferta("claude", "claude"), oferta("claude", "claude"),
                                   oferta("gemini2", "gemini"), oferta("codex2", "codex")]
        G.orcar_projeto(DIG)
        manifesto = self.manifesto()
        drenagem, = manifesto["concluidos"]
        self.assertTrue(drenagem.startswith("drenagem-"))
        self.assertEqual(manifesto["concluidos"][drenagem]["conta"], "claude")
        self.assertEqual(manifesto["espera_ate"], VOLTA.isoformat())
        self.assertEqual(len(manifesto["pendentes"]), 2)
        self.consolidar.assert_not_called()
        self.assertFalse((self.pasta / "R1" / "sugestoes.json").exists())
        G.orcar_projeto(DIG)
        self.assertEqual(self.pedidos(), [("drenagem", "claude"), ("pavimentacao", "claude"),
                                         ("pavimentacao", "gemini2"), ("geral", "codex2")])
        self.assertEqual(self.manifesto()["pendentes"], [])
        self.assertEqual(self.manifesto()["espera_ate"], None)

    def test_alterar_arquivo_da_pavimentacao_refaz_so_o_grupo_afetado(self):
        G.orcar_projeto(DIG)
        antes = self.manifesto()
        self.projeto.write_text("25", encoding="utf-8")
        self.executar.reset_mock()
        G.orcar_projeto(DIG)
        self.assertEqual(self.pedidos(), [("pavimentacao", "codex2")])
        self.assertEqual(M.estado_obra(DIG)["rev"], 2)
        novos = self.manifesto()
        self.assertNotEqual(antes["assinatura_insumos"]["revisao"], novos["assinatura_insumos"]["revisao"])
        self.assertEqual(len(antes["concluidos"].keys() & novos["concluidos"].keys()), 2)
        self.assertEqual(len(self.ler("sugestoes.json", rev=2)["itens_sugeridos"]), 4)

    def test_mudar_data_base_invalida_sugestoes_e_reusa_planilhas(self):
        G.orcar_projeto(DIG)
        self.executar.reset_mock()
        self.db.return_value = {"SINAPI": "2026-12"}
        G.orcar_projeto(DIG)
        self.montar.assert_called_once()
        self.revisar.assert_not_called()
        self.assertEqual(len(self.pedidos()), 3)
        self.assertEqual(self.manifesto()["assinatura_insumos"]["data_base"], self.db.return_value)

    def test_mudar_texto_do_escopo_parcial_tambem_refaz_a_revisao(self):
        G.orcar_projeto(DIG)
        self.escopo.return_value = ("parcial", "Via B", "Escopo")
        G.orcar_projeto(DIG)
        self.revisar.assert_called_once()
        self.assertEqual(self.revisar.call_args.kwargs["o_que_entra"], "Via B")
        self.assertEqual(self.manifesto()["assinatura_insumos"]["escopo_efetivo"],
                         {"escopo": "parcial", "o_que_entra": "Via B"})

    def test_reaproveita_revisao_existente_com_marcador_legado(self):
        dir_rev = self.montagem_legada()
        est = M.estado_obra(DIG)
        N._gravar_json_atomico(dir_rev / "_sugestoes_pendentes.json", {"motivo": "Cota em espera"})
        G.orcar_projeto(DIG)
        self.montar.assert_not_called()
        self.revisar.assert_not_called()
        self.assertEqual(M.estado_obra(DIG), est)
        self.assertEqual(len(self.pedidos()), 3)
        self.assertFalse((dir_rev / "_sugestoes_pendentes.json").exists())

    def test_r5_refaz_revisao_legada_com_origem_pendente_nas_decisoes(self):
        dir_rev = self.montagem_legada()
        resultado = self.ler("resultado.json")
        resultado["origem_recurso"] = {"tipo": "nao_identificado"}
        resultado["decididos"] = [{"id": "origem-recurso", "decisao": "a decidir"}]
        N._gravar_json_atomico(dir_rev / "resultado.json", resultado)
        G.orcar_projeto(DIG)
        self.revisar.assert_called_once()
        self.assertEqual(self.revisar.call_args.kwargs["origem_recurso"]["tipo"], "nao_confirmado")

    def test_queda_antes_de_gravar_estado_e_depois_antes_da_assinatura(self):
        gravar = M.gravar_estado_obra
        with patch.object(M, "gravar_estado_obra", side_effect=Queda):
            with self.assertRaises(Queda):
                G.orcar_projeto(DIG)
        self.assertEqual(M.estado_obra(DIG), {})
        G.orcar_projeto(DIG)
        self.montar.assert_called_once()
        self.assertEqual(M.estado_obra(DIG)["rev"], 1)

        self.projeto.write_text("24", encoding="utf-8")

        def cair_antes_da_assinatura(digitos, est):
            if est.get("assinatura") != assinatura_antiga:
                raise Queda
            gravar(digitos, est)

        assinatura_antiga = M.estado_obra(DIG)["assinatura"]
        with patch.object(M, "gravar_estado_obra", side_effect=cair_antes_da_assinatura):
            with self.assertRaises(Queda):
                G.orcar_projeto(DIG)
        self.assertEqual(M.estado_obra(DIG)["rev"], 2)
        self.assertEqual(M.estado_obra(DIG)["assinatura"], assinatura_antiga)
        G.orcar_projeto(DIG)
        self.revisar.assert_called_once()
        self.assertNotEqual(M.estado_obra(DIG)["assinatura"], assinatura_antiga)

    def test_queda_antes_de_criar_marcador_e_antes_de_confirmar_grupo(self):
        gravar = N._gravar_json_atomico

        def cair_antes_do_marcador(caminho, *args, **kw):
            if Path(caminho).name == "_sugestoes_pendentes.json":
                raise Queda
            gravar(caminho, *args, **kw)

        with patch.object(N, "_gravar_json_atomico", side_effect=cair_antes_do_marcador):
            with self.assertRaises(Queda):
                G.orcar_projeto(DIG)
        self.assertTrue(M.estado_obra(DIG)["assinatura"])
        self.executar.assert_not_called()

        with patch.object(etapas, "confirmar", side_effect=Queda):
            with self.assertRaises(Queda):
                G.orcar_projeto(DIG)
        self.assertEqual(self.manifesto()["concluidos"], {})
        self.assertEqual(len(self.pedidos()), 1)
        G.orcar_projeto(DIG)
        self.assertEqual(len(self.pedidos()), 3)
        self.montar.assert_called_once()

    def test_queda_depois_de_publicar_consolida_so_uma_vez_com_precos_validados(self):
        gravar = N._gravar_json_atomico

        def cair_depois_de_publicar(caminho, *args, **kw):
            gravar(caminho, *args, **kw)
            if Path(caminho).name == "sugestoes.json":
                raise Queda

        with patch.object(N, "_gravar_json_atomico", side_effect=cair_depois_de_publicar):
            with self.assertRaises(Queda):
                G.orcar_projeto(DIG)
        alvo = self.pasta / "R1" / "sugestoes.json"
        publicada = alvo.read_bytes()
        self.assertTrue((alvo.parent / "_sugestoes_pendentes.json").exists())
        G.orcar_projeto(DIG)
        self.consolidar.assert_called_once()
        self.assertEqual(len(self.pedidos()), 3)
        self.assertEqual(alvo.read_bytes(), publicada)
        self.assertFalse((alvo.parent / "_sugestoes_pendentes.json").exists())
        itens = self.ler("sugestoes.json")["itens_sugeridos"]
        self.assertEqual(len(itens), 4)
        self.assertEqual([(i["preco_onerado"], i["preco_desonerado"]) for i in itens if i["cod"]], [(31.5, 27)] * 3)
        ausente, = [i for i in itens if not i["cod"]]
        self.assertNotIn("preco_onerado", ausente)

    def test_chave_desligada_usa_fluxo_legado(self):
        self.ativa.return_value = False
        legado = self.mock(G, "sugestoes_do_claude", return_value={"itens_sugeridos": []})
        G.orcar_projeto(DIG)
        legado.assert_called_once_with(self.pasta / "R1", self.db.return_value)
        self.assertTrue(M.estado_obra(DIG)["assinatura"])
        self.assertIsNone(self.manifesto())
        self.assertFalse((self.pasta / "_montagem_R1.json").exists())
        self.decidir.assert_not_called()
        self.consolidar.assert_not_called()


class TestRetomadaGruposCivis(unittest.TestCase):
    def test_civil_retomada_por_grupo_e_revisao(self):
        from test_bot_orcar_projeto import Base, DIG, NUM
        from test_planilha_edificacao import TestPlanilhaEdificacao
        import sei_bot
        from jasei.ia import etapas

        bot = Base()
        bot.setUp()
        self.addCleanup(bot.tearDown)
        teste = TestPlanilhaEdificacao()
        teste.setUp()
        self.addCleanup(teste.doCleanups)
        G = sei_bot.G
        self.enterContext(patch.object(N, "BASE", Path(__file__).resolve().parents[1]))
        M = G._montagem()
        fonte = bot.p / "levantamento.txt"
        fonte.write_text("levantamento")
        catalogo = bot.p / "catalogo.sqlite"
        catalogo.touch()
        servicos = [teste.item, {**teste.item, "id": "s2", "grupo": "Estrutura"}]
        chamadas = []

        def resolver(numero, grupo, catalogo, pasta, *, origem_recurso):
            chamadas.append(grupo[0]["id"])
            return {**teste.grupo, "itens": grupo}

        confirmar = etapas.confirmar
        def cair(*args, **kwargs):
            raise OSError("queda após salvar")

        def rodar():
            return G._revisao_civil(M, DIG, NUM, [fonte], [], M.estado_obra(DIG))

        with patch.object(G, "_insumos_civis", return_value=(catalogo, teste.base, teste.bdi, {})), \
             patch("sei_levantamento_edificacao.transcrever_remanescentes", return_value={"servicos": servicos}), \
             patch("sei_composicao_edificacao.resolver_grupo", side_effect=resolver), \
             patch.object(etapas, "confirmar", side_effect=cair):
            with self.assertRaisesRegex(OSError, "queda após salvar"):
                rodar()
            primeiro = chamadas.pop()
        with patch.object(G, "_insumos_civis", return_value=(catalogo, teste.base, teste.bdi, {})), \
             patch("sei_levantamento_edificacao.transcrever_remanescentes", return_value={"servicos": servicos}), \
             patch("sei_composicao_edificacao.resolver_grupo", side_effect=resolver), \
             patch.object(etapas, "confirmar", wraps=confirmar):
            self.assertEqual(rodar()[0]["rev"], 1)
            self.assertEqual(chamadas, [s["id"] for s in servicos if s["id"] != primeiro])
            self.assertEqual(rodar()[0]["rev"], 1)
            chamadas.clear()
            servicos[0]["quant"] = 4
            fonte.write_text("levantamento revisado")
            self.assertEqual(rodar()[0]["rev"], 2)
            self.assertEqual(chamadas, ["s1"])


if __name__ == "__main__":
    unittest.main()
