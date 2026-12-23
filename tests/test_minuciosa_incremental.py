"""21/12/2026 (dono): a minuciosa só lê o que ainda não tem análise publicada."""
import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import sei_bot  # noqa: F401
from jasei import analise as AN, nucleo as N, rotinas as RT


NUMERO = "26.18.000000001-1"
DECISAO = {"conta": "conta2", "id_cli": "opus"}
DESENHO = "Desenho (1234567)"
FOLHA = "doc/1234567/pág. 1"


@contextmanager
def nova_pasta():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "base"
        with patch.object(N, "BASE", base), patch.object(RT.sei_unidades, "BASE", base):
            pasta = base / NUMERO
            (pasta / "documentos").mkdir(parents=True)
            yield pasta


def gravar(pasta, nome, dados):
    (pasta / nome).write_text(json.dumps(dados), encoding="utf-8")


def ler(arq):
    return json.loads(arq.read_text(encoding="utf-8"))


def doc(id_sei, versao="v1", **campos):
    return {"id": id_sei, "nome": f"Documento ({id_sei})", "versao_texto": versao, **campos}


def desenho(pasta):
    (pasta / "documentos" / "001.txt").write_text("[Desenho/prancha: 1 de 1 folha]", encoding="utf-8")
    (pasta / "documentos" / "001_img_p1.png").write_bytes(b"imagem")
    return doc("1234567", nome=DESENHO, desenho=True, formato="pdf", arquivo="001.txt", imagens=["001_img_p1.png"])


def anterior(**campos):
    return {"pedido": "Pedido anterior", "profundidade": "minuciosa", "analisado_em": "2026-12-20 12:00",
            "modelo": "modelo anterior", "versoes_texto": {"1234567": "v1"}, **campos}


def registrar_ia(trabalho, chave, **campos):
    arquivo = trabalho.area / "itens" / trabalho.nome_item(chave)
    dado = {"chave": chave, "achado": "Anexo do memorial não consta da coleta",
            "evidencia": {"fonte": "processo/dados.json", "localizacao": "ID do memorial"}}
    gravar(arquivo.parent, arquivo.name, {**dado, **campos})


class MinuciosaIncremental(unittest.TestCase):
    def test_so_documento_novo_fica_pendente(self):
        with nova_pasta() as pasta:
            ids = ["1234567", "1234568", "1234569"]
            gravar(pasta, "dados.json", {"documentos": [doc(ident) for ident in [*ids, "1234570"]]})
            publicada = anterior(versoes_texto=dict.fromkeys(ids, "v1"))
            gravar(pasta, "analise.json", publicada)
            trabalho = RT.EtapasMinuciosa(NUMERO, pasta)

            self.assertEqual(trabalho.faltam(), ["doc/1234570"])
            self.assertEqual(set(trabalho.confirmados()), {f"doc/{ident}" for ident in ids})
            chave = "doc/1234567"
            registro = ler(trabalho.registros / trabalho.nome_item(chave))
            self.assertEqual(registro["insumo"], trabalho.itens[chave])
            self.assertEqual(registro["reaproveitado"], {
                "analisado_em": publicada["analisado_em"], "modelo": publicada["modelo"], "versao_texto": "v1"})
            self.assertIn("sem alteração", registro["achado"])
            trabalho.preparar_rodada(DECISAO)
            self.assertEqual(ler(trabalho.area / "analise_anterior.json"), publicada)
            self.assertEqual(set(ler(trabalho.area / "itens_pendentes.json")), {"doc/1234570"})

    def test_documentos_sem_versao_igual_ou_sem_id_ficam_pendentes(self):
        with nova_pasta() as pasta:
            gravar(pasta, "dados.json", {"documentos": [doc("1234567", "v2"), doc("1234568", None), doc(None)]})
            gravar(pasta, "analise.json", anterior(versoes_texto={"1234567": "v1", "1234568": "v1"}))
            trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
            self.assertEqual(trabalho.faltam(), ["doc/1234567", "doc/1234568", "coleta/3"])

    def test_folha_exige_conferencia_da_mesma_folha_e_documento(self):
        for resultado in (None, "não verificada", "confere", "atenção", "não confere"):
            with self.subTest(resultado=resultado), nova_pasta() as pasta:
                gravar(pasta, "dados.json", {"documentos": [desenho(pasta)]})
                linhas = [
                    {"documento": DESENHO, "folha": "pág. 2", "resultado": "confere"},
                    {"documento": "Desenho (2345678)", "folha": "pág. 1", "resultado": "confere"},
                ]
                if resultado is not None:
                    linhas.append({"documento": "Projeto SEI 1234567", "folha": "HID-01 (pág. 01)",
                                   "resultado": resultado})
                gravar(pasta, "analise.json", anterior(pranchas=linhas))
                trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
                if resultado in (None, "não verificada"):
                    self.assertEqual(trabalho.faltam(), [FOLHA])
                else:
                    self.assertEqual(trabalho.faltam(), [])
                    self.assertEqual(trabalho.confirmados()[FOLHA]["prancha"]["resultado"], resultado)

    def test_recusa_marca_da_ia_mesmo_com_evidencia_valida(self):
        with nova_pasta() as pasta:
            gravar(pasta, "dados.json", {"documentos": [doc("1234567")]})
            trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
            trabalho.preparar_rodada(DECISAO)
            registrar_ia(trabalho, "doc/1234567", reaproveitado={"versao_texto": "v1"})
            self.assertFalse(trabalho.recolher(executou=True))
            self.assertEqual(trabalho.confirmados(), {})
            self.assertEqual(trabalho.faltam(), ["doc/1234567"])

    def test_consolidacao_conta_documento_e_folha_reaproveitados(self):
        with nova_pasta() as pasta:
            gravar(pasta, "dados.json", {"documentos": [desenho(pasta), doc("2345678")]})
            gravar(pasta, "analise.json", anterior(
                profundidade="minuciosa",
                pranchas=[{"documento": DESENHO, "folha": "pág. 1", "resultado": "confere"}],
                achados_por_item={FOLHA: {"achado": "O sentido da rede confere."}},
            ))
            trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
            trabalho.preparar_rodada(DECISAO)
            self.assertIn("O sentido da rede confere.",
                          (trabalho.area / "pranchas_conferidas.md").read_text(encoding="utf-8"))
            registrar_ia(trabalho, "doc/2345678")
            self.assertTrue(trabalho.recolher(executou=True))
            atual = trabalho.consolidar({"pedido": "Resultado com os documentos novos"})

            self.assertTrue(RT.cobertura_suficiente(atual, pasta))
            self.assertEqual(atual["cobertura"]["documentos_lidos"], 2)
            self.assertEqual(atual["cobertura"]["documentos_reaproveitados"], [DESENHO])
            self.assertEqual(atual["cobertura"]["pranchas_conferidas"], 1)
            self.assertEqual(atual["achados_por_item"][FOLHA]["achado"], "O sentido da rede confere.")

    def test_aproveita_a_aprofundada_de_outra_caixa_so_com_o_mesmo_texto(self):
        # 23/12/2026 (dono): 22.6.000000065-2, lido inteiro pela DIRPPO, foi relido do zero pela GEREST
        casos = {"igual": {},
                 "sem cobertura": {"cobertura": {}},
                 "rápida": {"profundidade": "completa"},
                 "posterior ao registro": {"analisado_em": "2026-12-22 08:00"}}
        for caso, campos in casos.items():
            with self.subTest(caso), nova_pasta() as pasta:
                gravar(pasta, "dados.json", {"numero": NUMERO, "documentos": [
                    doc("1234567"), doc("1234568", "v2"), doc("1234569", None)]})
                outra = N.BASE / "unidades" / "DIRPPO"
                feita = outra / "caixa" / "2026-12-21" / pasta.name
                feita.mkdir(parents=True)
                (outra / "estado").mkdir()
                gravar(feita, "analise_anterior.json", anterior(**{
                    "cobertura": {"documentos_lidos": 3}, "achados_por_item": {"doc/1234567": {"achado": "Pede a galeria."}},
                    **campos}))
                gravar(outra / "estado", "_profundas.json", {RT.so_digitos(NUMERO): {
                    "em": "2026-12-20 12:30", "ids": ["1234567", "1234568", "1234569"],
                    "versoes": dict.fromkeys(["1234567", "1234568", "1234569"], "v1")}})
                trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
                if caso == "igual":
                    self.assertEqual(trabalho.faltam(), ["doc/1234568", "doc/1234569"])
                    self.assertEqual(trabalho.confirmados()["doc/1234567"]["achado"], "Pede a galeria.")
                else:
                    self.assertEqual(trabalho.confirmados(), {})

    def test_relatorio_longo_so_conta_as_pranchas(self):
        # 23/12/2026 (dono): 14 pranchas num relatório de 562 páginas viravam 562 itens
        with nova_pasta() as pasta:
            (pasta / "documentos" / "001.txt").write_text(
                "[Desenho/prancha: 2 de 9 folha(s) maiores que A3; texto]\n"
                + "".join(f"--- página {n} ---\ntexto\n" for n in range(1, 10)), encoding="utf-8")
            d = doc("1234567", nome=DESENHO, desenho=True, formato="pdf", arquivo="001.txt", imagens=[])
            gravar(pasta, "dados.json", {"documentos": [d]})
            self.assertEqual(3, len(RT.inventario_minuciosa(pasta)))             # coleta antiga: a conta do aviso
            gravar(pasta, "dados.json", {"documentos": [{**d, "folhas_desenho": [4, 7, 8]}]})
            self.assertEqual(["doc/1234567", *(f"doc/1234567/pág. {n}" for n in (4, 7, 8))],
                             list(RT.inventario_minuciosa(pasta)))

    def test_paginas_de_prancha_medidas_no_pdf(self):
        import sei_caixa as C
        with C.fitz.open() as pdf:
            for lado in ((595, 842), (842, 1191), (595, 842), (2384, 1684), (595, 842)):
                pdf.new_page(width=lado[0], height=lado[1])
            corpo = "[Desenho/prancha: 1 de 5 folha(s)]\n" + "".join(
                f"--- página {n} ---\n{'' if n == 5 else 'texto'}\n" for n in range(1, 6))
            self.assertEqual(([2, 4, 5], {5}), C.folhas_de_desenho(pdf, range(5), corpo))
            self.assertEqual(([2, 4], {5}), C.folhas_de_desenho(pdf, range(5), corpo.replace("\n", "\n[OCR parou na página 5 de 5]\n", 1)))
            self.assertIsNone(C.folhas_de_desenho(pdf, range(5), corpo.replace("1 de 5", "5 de 5")))

    def test_sem_mapa_publicado_todos_ficam_pendentes(self):
        for publicada in (None, {"pedido": "Análise sem mapa de versões"}):
            with self.subTest(publicada=publicada), nova_pasta() as pasta:
                gravar(pasta, "dados.json", {"documentos": [doc("1234567"), doc("2345678")]})
                if publicada is not None:
                    gravar(pasta, "analise.json", publicada)
                    gravar(pasta, "analise_anterior.json", anterior())
                trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
                self.assertEqual(trabalho.faltam(), ["doc/1234567", "doc/2345678"])

    def test_reabertura_usa_analise_anterior_e_preserva_concluido_pela_ia(self):
        with nova_pasta() as pasta:
            gravar(pasta, "dados.json", {"documentos": [doc("1234567"), doc("2345678"), doc("3456789")]})
            trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
            trabalho.preparar_rodada(DECISAO)
            registrar_ia(trabalho, "doc/1234567")
            trabalho.recolher(executou=True)
            gravar(pasta, "analise.json", {"analisado_em": "2026-12-21", "versoes_texto": {}})
            publicada = anterior(versoes_texto={"1234567": "v1", "2345678": "v1"})
            gravar(pasta, "analise_anterior.json", publicada)

            retomado = RT.EtapasMinuciosa(NUMERO, pasta)
            self.assertEqual(retomado.faltam(), ["doc/3456789"])
            self.assertNotIn("reaproveitado", retomado.confirmados()["doc/1234567"])
            self.assertIn("reaproveitado", retomado.confirmados()["doc/2345678"])
            self.assertEqual(retomado.analise_anterior, publicada)
            self.assertEqual(RT.EtapasMinuciosa(NUMERO, pasta).confirmados(), retomado.confirmados())

    def test_executor_recebe_base_publicada_como_entrada(self):
        for conta, fabricante in (("conta2", "claude"), ("agy", "gemini"), ("codex", "codex")):
            with self.subTest(conta=conta), nova_pasta() as pasta:
                publicada = anterior()
                gravar(pasta, "dados.json", {"documentos": [doc("1234567")]})
                gravar(pasta, "analise.json", publicada)
                trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
                decisao = dict(DECISAO, conta=conta, fabricante=fabricante)
                trabalho.preparar_rodada(decisao)

                def claude(prompt, *args, **kwargs):
                    self.assertIn("analise_anterior.json", prompt)
                    self.assertEqual(ler(trabalho.area / "analise_anterior.json"), publicada)
                    self.assertFalse((trabalho.area / "analise.json").exists())
                    return 0, ""

                def ag(*args, avulsa, **kwargs):
                    prompt, entradas, _ = avulsa
                    self.assertIn("analise_anterior.json", prompt)
                    self.assertEqual(ler({nome: origem for origem, nome in entradas}["analise_anterior.json"]),
                                     publicada)
                    self.assertFalse((trabalho.area / "analise.json").exists())
                    return 0, "", trabalho.area

                with patch.object(AN, "entradas_processo_avulso", lambda *_: []), \
                        patch.object(AN, "_origens_negadas_claude_avulso", lambda *_: set()), \
                        patch.object(AN, "rodar_claude", claude), patch.object(AN.AG, "rodar", ag):
                    self.assertEqual(AN._rodar_etapas_minuciosa(trabalho, "Faça a análise", None, decisao,
                                                                manual=True), (0, ""))

    def test_regra_b_documento_posterior_a_aprofundada_e_lido_mesmo_com_completa(self):
        with nova_pasta() as pasta:
            gravar(pasta, "dados.json", {"documentos": [doc("1234567"), doc("2345678")]})
            # A completa herdou "minuciosa": só o registro do robô diz o que a aprofundada viu.
            gravar(pasta, "analise.json", anterior(versoes_texto={"1234567": "v1", "2345678": "v1"}))
            registro = {"26180000000011": {"em": "2026-12-20 12:00", "ids": ["1234567"],
                                           "versoes": {"1234567": "v1"}}}
            with patch.object(RT, "ler_profundas", return_value=registro):
                trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
            self.assertEqual(trabalho.faltam(), ["doc/2345678"])

    def test_regra_b_versao_mudada_depois_da_aprofundada_e_lida(self):
        with nova_pasta() as pasta:
            gravar(pasta, "dados.json", {"documentos": [doc("1234567", "v2")]})
            gravar(pasta, "analise.json", anterior(profundidade="completa", versoes_texto={"1234567": "v2"}))
            registro = {"26180000000011": {"em": "2026-12-20 12:00", "ids": ["1234567"],
                                           "versoes": {"1234567": "v1"}}}
            with patch.object(RT, "ler_profundas", return_value=registro):
                trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
            self.assertEqual(trabalho.faltam(), ["doc/1234567"])

    def test_documento_nao_lido_na_anterior_volta_ao_lote(self):
        with nova_pasta() as pasta:
            gravar(pasta, "dados.json", {"documentos": [doc("1234567"), doc("2345678")]})
            gravar(pasta, "analise.json", anterior(
                versoes_texto={"1234567": "v1", "2345678": "v1"},
                cobertura={"nao_lidos": [{"documento": "Documento (2345678)", "motivo": "indisponível: ilegível"}]}))
            trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
            self.assertEqual(trabalho.faltam(), ["doc/2345678"])

    def test_coleta_antiga_sem_versao_reaproveita_pelo_texto_registrado(self):
        with nova_pasta() as pasta:
            ids = ["1234567", "1234568", "1234569"]
            docs = [{"id": i, "nome": f"Despacho ({i})", "tipo": "html", "arquivo": f"{i}.txt"} for i in ids]
            for i in ids:
                (pasta / "documentos" / f"{i}.txt").write_text(f"Despacho\n====\nTexto {i}.\n", encoding="utf-8")
            gravar(pasta, "dados.json", {"numero": NUMERO, "documentos": docs[:2]})
            gravar(pasta, "analise.json", anterior(versoes_texto={}))
            antes = ler(pasta / "dados.json")
            self.assertEqual(len(RT.EtapasMinuciosa(NUMERO, pasta).faltam()), 2)      # nada comprovado ainda
            RT.registrar_profunda(pasta)
            self.assertEqual(ler(pasta / "dados.json"), antes)

            gravar(pasta, "dados.json", {"numero": NUMERO, "documentos": docs})
            self.assertEqual(RT.EtapasMinuciosa(NUMERO, pasta).faltam(), ["doc/1234569"])
            # A coleta nova passa a trazer a versão: a conta é a mesma.
            from sei_caixa import _versao_texto
            com_versao = [{**d, "versao_texto": _versao_texto("html", f"Texto {d['id']}.")} for d in docs]
            gravar(pasta, "dados.json", {"numero": NUMERO, "documentos": com_versao})
            self.assertEqual(RT.EtapasMinuciosa(NUMERO, pasta).faltam(), ["doc/1234569"])
            (pasta / "documentos" / "1234567.txt").write_text("Despacho\n====\nTexto editado.\n", encoding="utf-8")
            gravar(pasta, "dados.json", {"numero": NUMERO, "documentos": docs})
            self.assertEqual(RT.EtapasMinuciosa(NUMERO, pasta).faltam(), ["doc/1234567", "doc/1234569"])

    def test_regra_b_sem_aprofundada_anterior_le_tudo(self):
        with nova_pasta() as pasta:
            gravar(pasta, "dados.json", {"documentos": [doc("1234567"), doc("2345678")]})
            gravar(pasta, "analise.json", anterior(profundidade="completa",
                                                   versoes_texto={"1234567": "v1", "2345678": "v1"}))
            trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
            self.assertEqual(trabalho.faltam(), ["doc/1234567", "doc/2345678"])

    def test_regra_b_aprofundada_antiga_sem_versoes_corta_pela_data(self):
        with nova_pasta() as pasta:
            dia = pasta.parent.parent / "2026-12-03" / pasta.name
            dia.mkdir(parents=True)
            gravar(dia, "analise.json", {"pedido": "Aprofundada antiga", "profundidade": "minuciosa parcial",
                                         "analisado_em": "2026-12-03 23:18"})
            gravar(pasta, "dados.json", {"documentos": [
                doc("1111111", data="30/11/2026"), doc("2222222", data=""), doc("3333333", data="04/12/2026"),
                doc("4444444", data=""), doc("5555555", data="21/12/2026")]})
            ids = ["1111111", "2222222", "3333333", "4444444", "5555555"]
            gravar(pasta, "analise.json", anterior(profundidade="completa", versoes_texto=dict.fromkeys(ids, "v1")))
            trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
            self.assertEqual(trabalho.faltam(), ["doc/3333333", "doc/4444444", "doc/5555555"])

    def test_folha_com_complemento_entre_parenteses_e_aceita(self):
        with nova_pasta() as pasta:
            gravar(pasta, "dados.json", {"documentos": [desenho(pasta)]})
            trabalho = RT.EtapasMinuciosa(NUMERO, pasta)
            item = dict(trabalho.itens[FOLHA], folha="Prancha")
            trabalho.itens[FOLHA] = item
            base = {"documento": DESENHO, "titulo": "Planta", "conferido": "imagem inteira", "resultado": "confere"}
            for folha, aceita in (("Prancha (layout com as folhas 01/05 a 05/05)", True), ("Prancha", True),
                                  ("Outra (layout)", False)):
                with self.subTest(folha=folha), patch.object(RT.CM.modulo_conferencia(), "pranchas_a_reabrir",
                                                            return_value=[]):
                    dado = {"chave": FOLHA, "achado": "Confere", "evidencia": "001_img_p1.png",
                            "prancha": dict(base, folha=folha)}
                    self.assertEqual(trabalho._valido(FOLHA, dado), aceita)


if __name__ == "__main__":
    unittest.main()
