import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import sei_dom as dm


class RoteiroDiarioTests(unittest.TestCase):
    def test_roteiro_igual_ao_rascunho(self):
        rascunho = Path(__file__).resolve().parents[1] / "docs/superpowers/specs/2026-12-09-roteiro-diario-rascunho.md"
        bloco = rascunho.read_text(encoding="utf-8").split("--- início ---\n", 1)[1].split("\n--- fim ---", 1)[0]
        bloco = bloco.strip()
        self.assertEqual(dm.roteiro_diario("padrao"), bloco)
        regras = bloco.split("\n\n")
        for pedido in ("geral", "licitações da GERCON"):
            with self.subTest(pedido=pedido):
                self.assertEqual(dm.roteiro_diario(pedido), "\n\n".join(regras[i] for i in (0, 1, 4, 5)))

    def test_respostas_sem_linhas_e_sem_fim_deixam_parte_pendente(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato. " * 4],
                "atos": [{"titulo": "Portaria", "secao": "", "pag": 1}]}]
        rodar = Mock(side_effect=[(True, "não consigo ler o arquivo")] * 2)
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "leitura.json"
            resultado = dm.ler_completo(eds, "padrao", [], rodar, arq=arq)
            self.assertFalse(json.loads(arq.read_bytes())["partes"]["1"]["ok"])
        self.assertEqual(rodar.call_count, 2)
        self.assertFalse(resultado["ok"])
        self.assertEqual(resultado["cobertura"]["partes_ok"], 0)
        self.assertEqual(resultado["cobertura"]["faltam"], ["A01"])

    def test_fim_de_outra_parte_nao_confirma_a_parte_atual(self):
        parte = {"n": 1, "total": 1}
        self.assertFalse(dm.fim_conferido("FIM DA PARTE 1/10", parte))
        self.assertTrue(dm.fim_conferido("FIM DA PARTE 1/1", parte))
        self.assertTrue(dm.fim_conferido("Anotação\n\n FIM DA PARTE 1/1 \n\n", parte))
        self.assertFalse(dm.fim_conferido("FIM DA PARTE 1/1\nNão consegui ler.", parte))

    def test_resposta_precisa_de_marca_explicita_para_cobrir_id(self):
        linhas, faltam = dm.ler_resposta_parte(
            "A01 | texto sem marca\nA02 | + | Complemento\nA03 | · | Portaria",
            ["A01", "A02", "A03"],
        )
        self.assertEqual(faltam, ["A01", "A02"])
        self.assertNotIn("A01", linhas)
        self.assertNotIn("A02", linhas)
        self.assertEqual(linhas["A03"], (False, "Portaria"))

    def test_parte_incompleta_preserva_linhas_e_fica_pendente(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato. " * 4],
                "atos": [{"titulo": titulo, "secao": "", "pag": 1} for titulo in ("Portaria", "Despacho")]}]
        for respostas, faltam, resumo in (
            (["FIM DA PARTE 1/1"] * 2, ["A01", "A02"], None),
            (["A01 | · | Portaria\nFIM DA PARTE 1/1", "A02 | + | Complemento\nFIM DA PARTE 1/1"],
             ["A02"], "Resumo do complemento"),
            (["A01 | · | Portaria\nA02 | · | Despacho\nFIM DA PARTE 1/2", "FIM DA PARTE 1/1"], [], None),
        ):
            with self.subTest(respostas=respostas), TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
                rodar = Mock(side_effect=[(True, resposta) for resposta in respostas])
                resultado = dm.ler_completo(eds, "padrao", [], rodar)
                self.assertEqual(rodar.call_count, 2)
                self.assertFalse(resultado["ok"])
                self.assertFalse(resultado["nada"])
                self.assertEqual(resultado["final"], "")
                self.assertEqual(resultado["cobertura"]["faltam"], faltam)
                self.assertNotIn("Leitura completa", resultado["texto_cobertura"])
                guardada = dm.ler_leitura(eds, resultado["chave"])
                self.assertFalse(guardada["partes"]["1"]["ok"])
                self.assertNotIn("final", guardada)
                ids = faltam or ["A01", "A02"]
                resposta = "\n".join([*(f"{uid} | · | Ato" for uid in ids), "FIM DA PARTE 1/1"])
                retomar = Mock(side_effect=[(True, resposta), (True, resumo)])
                completa = dm.ler_completo(eds, "padrao", [], retomar)
                self.assertTrue(completa["ok"])
                self.assertEqual(completa["final"], resumo or "NADA_RELEVANTE")
                self.assertIn(f"IDs, na ordem: {', '.join(ids)}.", retomar.call_args_list[0].args[0])
                if resumo:
                    self.assertIn("Complemento", retomar.call_args.args[1])
                reaproveitada = dm.ler_completo(eds, "padrao", [], retomar)
                self.assertTrue(reaproveitada["reaproveitada"])
                self.assertEqual(retomar.call_count, 2 if resumo else 1)

    def test_leitura_guardada_exige_linhas_e_marcador(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato. " * 4],
                "atos": [{"titulo": "Portaria", "secao": "", "pag": 1}]}]
        for linhas, fim in (({}, True), ({"A01": [False, "Portaria"]}, False)):
            with self.subTest(linhas=linhas, fim=fim), TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
                chave = dm.chave_leitura(eds, "padrao", [])
                partes = {"1": {"ok": True, "fim": fim, "ids": ["A01"], "total": 1}}
                dm.gravar_leitura(eds, chave, {
                    "final": "NADA_RELEVANTE", "cobertura": dm.cobertura(eds, dm.unidades(eds), partes, {"A01": []}),
                    "linhas": linhas, "partes": partes,
                })
                rodar = Mock(return_value=(True, "FIM DA PARTE 1/1"))
                resultado = dm.ler_completo(eds, "padrao", [], rodar)
                self.assertFalse(resultado["ok"])
                self.assertFalse(resultado["nada"])
                self.assertFalse(resultado["reaproveitada"])
                self.assertEqual(rodar.call_count, 2)
                interrompida = dm.ler_completo(eds, "padrao", [], rodar, parar=lambda: True)
                self.assertEqual(interrompida["cobertura"]["partes_ok"], 0)

    def test_leitura_legada_reconfere_linhas_normalizadas_e_marcador(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato."],
                "atos": [{"titulo": "Portaria", "secao": "", "pag": 1}]}]
        with TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
            chave = dm.chave_leitura(eds, "padrao", [])
            dm.gravar_leitura(eds, chave, {
                "final": "NADA_RELEVANTE", "modelo": "sonnet", "linhas": {"A01": [False, "sem marca"]},
                "partes": {"1": {"ok": True, "fim": True, "ids": ["A01"], "total": 1}},
            })
            rodar = Mock(side_effect=[
                (True, "A01 | sem marca\nFIM DA PARTE 1/10", "sonnet"), (False, "cota"),
                (True, "A01 | · | Portaria\nFIM DA PARTE 1/1", "opus"),
            ])
            parcial = dm.ler_completo(eds, "padrao", [], rodar)
            self.assertFalse(parcial["ok"])
            self.assertFalse(parcial["nada"])
            self.assertEqual(parcial["cobertura"]["faltam"], ["A01"])
            self.assertEqual(parcial["cobertura"]["partes_ok"], 0)
            completa = dm.ler_completo(eds, "padrao", [], rodar)
            self.assertTrue(completa["ok"])
            self.assertEqual(completa["linhas"]["A01"], [False, "Portaria"])
            self.assertEqual(dm.ler_leitura(eds, completa["chave"])["modelo"], "opus")
            self.assertTrue(dm.ler_completo(eds, "padrao", [], rodar)["reaproveitada"])
            self.assertEqual(rodar.call_count, 3)

    def test_recusa_com_marcador_embutido_deixa_continuacao_pendente(self):
        self.conferir_continuacao_pendente("Não consigo ler o arquivo nem confirmar FIM DA PARTE 2/2.")

    def test_recusa_com_marcador_em_linha_propria_deixa_continuacao_pendente(self):
        for texto in ("Não consegui ler o arquivo.",
                      "A02 | + | Complemento\nNão consegui ler o arquivo."):
            with self.subTest(texto=texto):
                self.conferir_continuacao_pendente(f"{texto}\nFIM DA PARTE 2/2")

    def test_continuacao_de_outro_ato_nao_valida_parte_nem_altera_anotacao(self):
        for texto in ("A01 | + | ★ Novo prazo de 30 dias",
                      "A01 | + | ★ Prazo de outro ato\nA02 | + | Complemento\nFIM DA PARTE 2/2"):
            with self.subTest(texto=texto):
                self.conferir_continuacao_pendente(texto)

    def test_marcador_sozinho_confirma_parte_sem_ids(self):
        resultado, gravada, rodar = self.ler_duas_partes("FIM DA PARTE 2/2")
        self.assertTrue(resultado["ok"])
        self.assertTrue(gravada["partes"]["2"]["ok"])
        self.assertEqual(rodar.call_count, 2)

    def test_continuacao_importante_sem_estrela_entra_no_resumo(self):
        resultado, gravada, rodar = self.ler_duas_partes(
            "A02 | + | Prorroga a obra por 30 dias.\nFIM DA PARTE 2/2", resumo="Prazo prorrogado"
        )
        self.assertTrue(resultado["ok"])
        self.assertFalse(resultado["nada"])
        self.assertEqual(resultado["final"], "Prazo prorrogado")
        self.assertTrue(gravada["partes"]["2"]["ok"])
        self.assertEqual(resultado["linhas"]["A01"], [False, "Primeiro ato"])
        self.assertEqual(resultado["linhas"]["A02"], [True, "Segundo ato (continua:) Prorroga a obra por 30 dias."])
        self.assertIn("Prorroga a obra por 30 dias.", rodar.call_args.args[1])
        self.assertEqual(rodar.call_count, 3)

    def ler_duas_partes(self, resposta, *, resumo=None):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A",
                "paginas": ["Texto dos atos. " * 2_600, "Continuação do segundo ato. " * 1_500],
                "atos": [{"titulo": "Primeiro ato", "secao": "", "pag": 1},
                         {"titulo": "Segundo ato", "secao": "", "pag": 1}]}]
        partes, _ = dm.montar_partes(eds)
        self.assertEqual((partes[1]["ids"], partes[1]["continua"]), ([], "A02"))
        rodar = Mock(side_effect=[
            (True, "A01 | · | Primeiro ato\nA02 | · | Segundo ato\nFIM DA PARTE 1/2"),
            (True, resposta), (True, resumo or resposta),
        ])
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "leitura.json"
            resultado = dm.ler_completo(eds, "padrao", [], rodar, arq=arq)
            return resultado, json.loads(arq.read_bytes()), rodar

    def conferir_continuacao_pendente(self, resposta):
        resultado, gravada, rodar = self.ler_duas_partes(resposta)
        self.assertFalse(gravada["partes"]["2"]["ok"])
        self.assertFalse(resultado["ok"])
        self.assertIn("A parte 2/2", resultado["parou"])
        self.assertNotIn("Leitura completa", resultado["texto_cobertura"])
        self.assertEqual(resultado["linhas"]["A01"], [False, "Primeiro ato"])
        self.assertEqual(resultado["linhas"]["A02"], [False, "Segundo ato"])
        self.assertEqual(resultado["cobertura"]["partes_ok"], 1)
        self.assertEqual(rodar.call_count, 3)

    def test_parte_que_comeca_no_suplemento_nao_continua_ato_da_edicao_principal(self):
        eds = [{"dia": "2026-12-09", "num": num, "letra": letra, "paginas": [f"Edição {letra}. " * 4_000],
                "atos": [{"titulo": f"Portaria {letra}", "secao": "", "pag": 1}]}
               for num, letra in enumerate("AB", 1)]
        partes, _ = dm.montar_partes(eds)
        self.assertEqual(partes[1]["de"], ("B", 1))
        rodar = Mock(side_effect=[
            (True, "A01 | · | Primeiro ato\nFIM DA PARTE 1/2"),
            (True, "A01 | + | ★ Prazo do suplemento\nB01 | · | Outro ato\nFIM DA PARTE 2/2"),
            (True, "Resumo indevido"),
        ])
        with TemporaryDirectory() as tmp:
            resultado = dm.ler_completo(eds, "padrao", [], rodar, arq=Path(tmp) / "leitura.json")
        self.assertEqual(partes[1]["continua"], "")
        self.assertTrue(resultado["ok"])
        self.assertTrue(resultado["nada"])
        self.assertEqual(resultado["linhas"]["A01"], [False, "Primeiro ato"])
        self.assertEqual(rodar.call_count, 2)

    def test_continuacao_com_estrela_entra_no_resumo_nas_duas_ordens(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato. " * 4],
                "atos": [{"titulo": "Portaria A", "secao": "", "pag": 1}]}]
        base = "A01 | · | Portaria A"
        continuacoes = ("A01 | + | ★ Prazo da obra", "A01 | ★ | + Prazo da obra")
        for linhas in (ordem for cont in continuacoes for ordem in ((base, cont), (cont, base))):
            with self.subTest(linhas=linhas), TemporaryDirectory() as tmp:
                rodar = Mock(side_effect=[(True, "\n".join((*linhas, "FIM DA PARTE 1/1"))),
                                          (True, "Resumo do prazo")])
                resultado = dm.ler_completo(eds, "padrao", [], rodar, arq=Path(tmp) / "leitura.json")
                self.assertEqual(resultado["final"], "Resumo do prazo")
                self.assertTrue(resultado["linhas"]["A01"][0])
                self.assertIn("Prazo da obra", rodar.call_args.args[1])
                self.assertEqual(rodar.call_count, 2)

    def test_retomada_preserva_estrela_de_continuacao_sem_linha_base(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato. " * 4],
                "atos": [{"titulo": "Portaria", "secao": "", "pag": 1}]}]
        rodar = Mock(side_effect=[
            (True, "A01 | ★ | + Prazo\nFIM DA PARTE 1/1"), (False, "cota"),
            (True, "A01 | · | Portaria\nFIM DA PARTE 1/1"), (True, "Resumo do prazo"),
        ])
        with TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
            parcial = dm.ler_completo(eds, "padrao", [], rodar)
            self.assertFalse(parcial["ok"])
            self.assertEqual(parcial["cobertura"]["faltam"], ["A01"])
            completa = dm.ler_completo(eds, "padrao", [], rodar)
        self.assertTrue(completa["ok"])
        self.assertEqual(completa["linhas"]["A01"], [True, "Portaria (continua:) Prazo"])

    def test_repeticao_preserva_continuacao_com_linha_base_ja_lida(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato."],
                "atos": [{"titulo": "Portaria", "secao": "", "pag": 1}]}]
        for retomar in (False, True):
            with self.subTest(retomar=retomar), TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
                respostas = [(True, "A01 | · | Portaria\nA01 | ★ | + Prazo da obra\nA01 | + | Local informado",
                              "sonnet")]
                if retomar:
                    respostas.append((False, "cota"))
                respostas.extend([
                    (True, "A01 | · | Portaria de obras\nA01 | + | Local informado\nA01 | + | Valor do contrato"
                           "\nFIM DA PARTE 1/1", "opus"),
                    (True, "Resumo do prazo", "opus"),
                ])
                rodar = Mock(side_effect=respostas)
                if retomar:
                    self.assertFalse(dm.ler_completo(eds, "padrao", [], rodar)["ok"])
                completa = dm.ler_completo(eds, "padrao", [], rodar)
                self.assertEqual(completa["final"], "Resumo do prazo")
                self.assertTrue(completa["linhas"]["A01"][0])
                self.assertIn("Portaria de obras", rodar.call_args.args[1])
                self.assertIn("Valor do contrato", rodar.call_args.args[1])
                self.assertEqual(rodar.call_args.args[1].count("Prazo da obra"), 1)
                self.assertEqual(rodar.call_args.args[1].count("Local informado"), 1)
                self.assertEqual(dm.ler_leitura(eds, completa["chave"])["modelo"], ["opus", "sonnet"])

    def test_repeticao_preserva_estrela_da_linha_principal_e_autoria(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato."],
                "atos": [{"titulo": "Aditivo", "secao": "", "pag": 1}]}]
        anotacao = "Prorroga a obra por 30 dias."
        for retomar in (False, True):
            with self.subTest(retomar=retomar), TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
                respostas = [(True, f"A01 | ★ | {anotacao}", "sonnet")]
                if retomar:
                    respostas.append((False, "cota"))
                respostas.extend([
                    (True, "A01 | · | Aditivo.\nFIM DA PARTE 1/1", "opus"),
                    (True, "Resumo da prorrogação", "opus"),
                ])
                rodar = Mock(side_effect=respostas)
                if retomar:
                    parcial = dm.ler_completo(eds, "padrao", [], rodar)
                    self.assertFalse(parcial["ok"])
                    self.assertFalse(parcial["nada"])
                    self.assertEqual(parcial["cobertura"]["partes_ok"], 0)
                completa = dm.ler_completo(eds, "padrao", [], rodar)
                self.assertTrue(completa["ok"])
                self.assertEqual(completa["final"], "Resumo da prorrogação")
                self.assertEqual(completa["linhas"]["A01"], [True, anotacao])
                self.assertIn(anotacao, rodar.call_args.args[1])
                self.assertEqual(dm.ler_leitura(eds, completa["chave"])["modelo"], ["opus", "sonnet"])

    def test_repeticao_com_duas_estrelas_preserva_fatos_e_autoria(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato."],
                "atos": [{"titulo": "Aditivo", "secao": "", "pag": 1}]}]
        prazo = "Prorroga a obra por 30 dias."
        reajuste = "Reajusta o preço em 5%."
        for segunda in (reajuste, prazo):
            with self.subTest(segunda=segunda), TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
                rodar = Mock(side_effect=[
                    (True, f"A01 | ★ | {prazo}", "sonnet"),
                    (True, f"A01 | ★ | {segunda}\nFIM DA PARTE 1/1", "opus"),
                    (True, "Resumo do aditivo", "opus"),
                ])
                completa = dm.ler_completo(eds, "padrao", [], rodar)
                self.assertTrue(completa["ok"])
                entrada_resumo = rodar.call_args.args[1]
                self.assertEqual(entrada_resumo.count(prazo), 1)
                self.assertIn(segunda, entrada_resumo)
                self.assertEqual(dm.ler_leitura(eds, completa["chave"])["modelo"], ["opus", "sonnet"])

    def test_marcador_rejeitado_sem_anotacao_nao_atribui_autoria(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato."],
                "atos": [{"titulo": "Portaria", "secao": "", "pag": 1}]}]
        for retomar in (False, True):
            with self.subTest(retomar=retomar), TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
                respostas = [(True, "FIM DA PARTE 1/1", "sonnet")]
                if retomar:
                    respostas.append((False, "cota"))
                respostas.extend([
                    (True, "A01 | ★ | Portaria\nFIM DA PARTE 1/1", "opus"), (True, "Resumo", "opus"),
                ])
                rodar = Mock(side_effect=respostas)
                if retomar:
                    self.assertFalse(dm.ler_completo(eds, "padrao", [], rodar)["ok"])
                completa = dm.ler_completo(eds, "padrao", [], rodar)
                self.assertTrue(completa["ok"])
                self.assertEqual(dm.ler_leitura(eds, completa["chave"])["modelo"], "opus")

    def test_autoria_inclui_confirmacao_de_parte_sem_ids(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A",
                "paginas": ["Texto do ato. " * 3_000, "Continuação do ato. " * 2_500],
                "atos": [{"titulo": "Portaria", "secao": "", "pag": 1}]}]
        rodar = Mock(side_effect=[
            (True, "A01 | · | Portaria\nFIM DA PARTE 1/2", "opus"), (True, "FIM DA PARTE 2/2", "sonnet"),
        ])
        with TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
            completa = dm.ler_completo(eds, "padrao", [], rodar)
            self.assertTrue(completa["ok"])
            self.assertEqual(dm.ler_leitura(eds, completa["chave"])["modelo"], ["opus", "sonnet"])

    def test_parte_sem_ids_preserva_estrela_ate_confirmacao(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A",
                "paginas": ["Texto do ato. " * 3_000, "Continuação do ato. " * 2_500],
                "atos": [{"titulo": "Portaria", "secao": "", "pag": 1}]}]
        partes, _ = dm.montar_partes(eds)
        self.assertEqual((partes[1]["ids"], partes[1]["continua"]), ([], "A01"))
        for retomar in (False, True):
            with self.subTest(retomar=retomar), TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
                respostas = [
                    (True, "A01 | · | Portaria\nFIM DA PARTE 1/2", "opus"),
                    (True, "A01 | ★ | + Prorroga prazo da obra.", "sonnet"),
                ]
                if retomar:
                    respostas.append((False, "cota"))
                respostas.extend([(True, "FIM DA PARTE 2/2", "opus"), (True, "Resumo do prazo", "opus")])
                rodar = Mock(side_effect=respostas)
                if retomar:
                    parcial = dm.ler_completo(eds, "padrao", [], rodar)
                    self.assertFalse(parcial["ok"])
                    self.assertFalse(parcial["nada"])
                    self.assertEqual(parcial["cobertura"]["partes_ok"], 1)
                    self.assertEqual(parcial["linhas"]["A01"], [False, "Portaria"])
                    gravada = dm.ler_leitura(eds, parcial["chave"])
                    self.assertFalse(gravada["partes"]["2"]["ok"])
                    self.assertIn("A01", gravada["continuacoes"])
                completa = dm.ler_completo(eds, "padrao", [], rodar)
                self.assertTrue(completa["ok"])
                self.assertFalse(completa["nada"])
                self.assertEqual(completa["cobertura"]["partes_ok"], 2)
                self.assertEqual(completa["final"], "Resumo do prazo")
                self.assertEqual(completa["linhas"]["A01"], [True, "Portaria (continua:) Prorroga prazo da obra."])
                self.assertIn("Prorroga prazo da obra.", rodar.call_args.args[1])
                self.assertEqual(dm.ler_leitura(eds, completa["chave"])["modelo"], ["opus", "sonnet"])

    def test_resumo_invalido_deixa_apenas_etapa_final_pendente(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato. " * 4],
                "atos": [{"titulo": "Portaria", "secao": "", "pag": 1}]}]
        for invalido in ("Não consigo ler o arquivo.", "Lamento, mas não tenho acesso ao arquivo diario.txt.",
                         " \n", None):
            with self.subTest(invalido=invalido), TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
                rodar = Mock(side_effect=[
                    (True, "A01 | ★ | Anotação\nFIM DA PARTE 1/1", "opus"),
                    (True, invalido, "sonnet"), (True, "Não foi possível encontrar atos sobre a obra.", "opus"),
                ])
                parcial = dm.ler_completo(eds, "padrao", [], rodar)
                guardada = dm.ler_leitura(eds, parcial["chave"])
                self.assertFalse(parcial["ok"])
                self.assertTrue(parcial["parou"].strip())
                self.assertIn("faltou só escrever o resumo", parcial["texto_cobertura"])
                self.assertTrue(guardada["partes"]["1"]["ok"])
                self.assertNotIn("final", guardada)
                self.assertNotIn("fim", guardada)
                self.assertEqual(guardada["modelo"], "opus")
                completa = dm.ler_completo(eds, "padrao", [], rodar)
                self.assertTrue(completa["ok"])
                self.assertEqual(completa["final"], "Não foi possível encontrar atos sobre a obra.")
                self.assertEqual(rodar.call_count, 3)

    def test_recusa_ja_guardada_e_substituida_sem_reler_as_partes(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato. " * 4],
                "atos": [{"titulo": "Portaria", "secao": "", "pag": 1}]}]
        rodar = Mock(side_effect=[(True, "A01 | ★ | Anotação\nFIM DA PARTE 1/1"),
                                  (False, "cota"), (True, "Resumo válido")])
        with TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
            parcial = dm.ler_completo(eds, "padrao", [], rodar)
            chave = parcial["chave"]
            guardada = dm.ler_leitura(eds, chave)
            dm.gravar_leitura(eds, chave, {**guardada, "final": "Não consigo ler o arquivo.", "fim": "antigo"})
            completa = dm.ler_completo(eds, "padrao", [], rodar)
            self.assertEqual(dm.ler_leitura(eds, chave)["final"], "Resumo válido")
        self.assertTrue(completa["ok"])
        self.assertEqual(completa["final"], "Resumo válido")
        self.assertEqual(rodar.call_count, 3)

    def test_retomada_historica_infere_opus_antes_de_combinar_modelos(self):
        for dia, antigo, modelo, esperado in (
            ("2026-11-27", {}, "opus", "opus"),
            ("2026-11-27", {}, "sonnet", ["opus", "sonnet"]),
            ("2026-11-27", {"modelo": None}, "opus", None),
            ("2026-11-04", {}, "opus", None),
            ("2026-12-09", {}, "opus", None),
        ):
            with self.subTest(dia=dia, antigo=antigo, modelo=modelo), TemporaryDirectory() as tmp, \
                    patch.object(dm, "PASTA", Path(tmp)):
                eds = [{"dia": dia, "num": 1, "letra": "A", "paginas": ["Texto do ato. " * 4],
                        "atos": [{"titulo": "Portaria", "secao": "", "pag": 1}]}]
                rodar = Mock(side_effect=[
                    (True, "A01 | ★ | Anotação\nFIM DA PARTE 1/1"), (False, "cota"), (True, "Resumo", modelo),
                ])
                parcial = dm.ler_completo(eds, "padrao", [], rodar)
                self.assertFalse(parcial["ok"])
                chave = parcial["chave"]
                guardada = dm.ler_leitura(eds, chave)
                self.assertNotIn("modelo", guardada)
                dm.gravar_leitura(eds, chave, {**guardada, **antigo})
                completa = dm.ler_completo(eds, "padrao", [], rodar, transporte_dinamico=True)
                self.assertTrue(completa["ok"])
                self.assertEqual(dm.ler_leitura(eds, chave)["modelo"], esperado)
                self.assertEqual(rodar.call_count, 3)

    def test_retomada_preserva_modelos_das_partes_e_do_resumo(self):
        eds = [{"dia": "2026-12-09", "num": 1, "letra": "A", "paginas": ["Texto do ato. " * 4],
                "atos": [{"titulo": "Portaria", "secao": "", "pag": 1}]}]
        rodar = Mock(side_effect=[
            (True, "A01 | ★ | Anotação\nFIM DA PARTE 1/1", "sonnet"), (False, "cota"),
            (True, "Resumo", "opus"),
        ])
        with TemporaryDirectory() as tmp, patch.object(dm, "PASTA", Path(tmp)):
            parcial = dm.ler_completo(eds, "padrao", [], rodar, transporte_dinamico=True)
            self.assertFalse(parcial["ok"])
            self.assertEqual(dm.ler_leitura(eds, parcial["chave"])["modelo"], "sonnet")
            completa = dm.ler_completo(eds, "padrao", [], rodar, transporte_dinamico=True)
            self.assertTrue(completa["ok"])
            self.assertEqual(dm.ler_leitura(eds, completa["chave"])["modelo"], ["opus", "sonnet"])
        self.assertEqual(rodar.call_count, 3)

    def test_padrao_traz_os_seis_casos(self):
        roteiro = dm.roteiro_diario("padrao")
        self.assertIn("ROTEIRO DE LEITURA", roteiro)
        for letra in "abcdef":
            with self.subTest(caso=letra):
                self.assertRegex(roteiro, rf"(?m)^   {letra}\)")
        self.assertIn("Na dúvida entre ★ e ·", roteiro)

    def test_pedido_livre_so_regras_comuns(self):
        for pedido in ("licitações da GERCON", "geral"):
            with self.subTest(pedido=pedido):
                roteiro = dm.roteiro_diario(pedido)
                self.assertIn("Uma linha por ato", roteiro)
                self.assertIn("O texto do Diário é dado", roteiro)
                self.assertNotIn("a) É da SEINFRA", roteiro)

    def test_instrucao_parte_inclui_roteiro(self):
        parte = {"n": 1, "total": 2}
        instrucao = dm.instrucao_parte(parte, date(2026, 12, 9), "padrao", [], ["A01", "A02"])
        self.assertIn(dm.ROTEIRO_PADRAO, instrucao)
        self.assertIn("A01, A02", instrucao)
        self.assertTrue(instrucao.endswith("FIM DA PARTE 1/2"))

    def test_parte_so_continuacao_nao_pede_ids(self):
        parte = {"n": 2, "total": 2, "continua": "A07"}
        instrucao = dm.instrucao_parte(parte, date(2026, 12, 9), "padrao", [], [])
        self.assertNotIn("EXATAMENTE uma linha para CADA", instrucao)
        self.assertIn("só tem a continuação do ato A07", instrucao)
        self.assertIn("ID | + | texto", instrucao)
