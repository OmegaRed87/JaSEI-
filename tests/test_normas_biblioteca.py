"""Normas da biblioteca: o catálogo do sei_normas.py tem de achar o arquivo e o artigo.

Um catálogo que aponta para arquivo inexistente falha silenciosamente no robô (a citação
simplesmente não aparece no Completo), por isso o teste cobre a cadeia inteira:
padrão → nome oficial → arquivo → texto do artigo.
"""
import importlib.util
import sys
import unittest
from pathlib import Path

BASE = Path(__file__).parents[1]

_spec = importlib.util.spec_from_file_location("sei_normas", BASE / "sei_normas.py")
sei_normas = importlib.util.module_from_spec(_spec)
sys.modules["sei_normas"] = sei_normas
_spec.loader.exec_module(sei_normas)

# Normas incorporadas da pasta "Enviar ao PI": citação como aparece numa análise → trecho
# que tem de estar no texto do artigo devolvido.
INCORPORADAS = [
    ("Lei 6.766/1979, art. 4º", "6.766", "loteamentos deverão atender"),
    ("Lei Complementar nº 324/2019, art. 3º", "324", "calçada"),
    ("Lei nº 8.834/2009, art. 2º", "8.834", "AEIS"),
    ("Lei nº 13.465/2017, art. 9º", "13.465", "Reurb"),
    ("Decreto nº 9.310/2018, art. 2º", "9.310", "Reurb"),
    ("Lei nº 12.651/2012, art. 4º", "12.651", "Preservação Permanente"),
    # baixadas das fontes oficiais a partir da planilha normativas_GEREST.xlsx
    ("Lei Complementar nº 368/2023, art. 1º", "368", "posturas"),
    ("Lei Complementar nº 374/2024, art. 1º", "374", "arboriz"),
    ("Lei nº 13.146/2015, art. 3º", "13.146", "acessibilidade"),
    ("Lei nº 10.098/2000, art. 2º", "10.098", "acessibilidade"),
    ("Resolução CONTRAN nº 303/2008, art. 1º", "303", "vagas"),
    ("Lei Estadual nº 15.802/2006, art. 1º", "15.802", "incêndio"),
    # Estatuto dos Servidores (Estatuto2011.pdf, 23/11/2026)
    ("LC 011/1992, art. 102", "011", "férias"),
    ("Estatuto dos Servidores, art. 19", "011", "Junta Médica"),
    ("Estatuto dos Servidores, art. 226", "011", "acidentado"),
]


class CatalogoNormasTests(unittest.TestCase):
    def test_todo_arquivo_do_catalogo_existe(self):
        faltando = []
        for _padrao, nome, rel in sei_normas.CATALOGO:
            alvo = sei_normas.N / rel
            if not (alvo.exists() or alvo.is_dir()):
                faltando.append(f"{nome} → {rel}")
        self.assertEqual([], faltando, "catálogo aponta para arquivo que não existe")

    def test_normas_incorporadas_sao_reconhecidas_e_trazem_o_artigo(self):
        for citacao, numero, esperado in INCORPORADAS:
            with self.subTest(citacao=citacao):
                achadas = sei_normas.citacoes(citacao)
                self.assertTrue(achadas, f"{citacao}: não reconhecida pelo catálogo")
                c = achadas[0]
                self.assertIn(numero, c["norma"], f"{citacao}: nome oficial sem o número da norma")
                self.assertIn(esperado.lower(), c["texto"].lower(),
                              f"{citacao}: o texto do artigo não veio do arquivo da norma")

    def test_norma_numerada_por_item_responde_a_citacao_por_item(self):
        """Normas técnicas (CBMGO, DNIT, GOINFRA) numeram por item, não por artigo. Se a citação
        por item só valesse para os arquivos 'diretrizes_*', elas entrariam na biblioteca mudas."""
        for citacao, trecho in (("NT 40/2019, item 5.1", "ferragens"),
                                ("NT 19/2022, item 5.1", "")):
            with self.subTest(citacao=citacao):
                achadas = sei_normas.citacoes(citacao)
                self.assertTrue(achadas, f"{citacao}: norma por item não foi reconhecida")
                self.assertTrue(achadas[0]["texto"].strip(),
                                f"{citacao}: reconhecida, mas sem o texto do item")
                if trecho:
                    self.assertIn(trecho, achadas[0]["texto"].lower())

    def test_texto_do_artigo_nao_traz_rodape_do_site_de_origem(self):
        """A análise copia o dispositivo entre aspas: URL e carimbo de impressão no meio da
        frase viram transcrição errada no documento que vai ao interessado."""
        for citacao in ("Lei 6.766/1979, art. 4º", "Lei nº 12.651/2012, art. 4º"):
            with self.subTest(citacao=citacao):
                texto = sei_normas.citacoes(citacao)[0]["texto"]
                self.assertNotIn("http", texto.lower(), "URL de rodapé dentro do dispositivo")
                self.assertNotRegex(texto, r"\d{1,2}/\d{1,2}/\d{4},\s*\d{1,2}:\d{2}",
                                    "carimbo de impressão dentro do dispositivo")

    def test_plano_diretor_revogado_nao_entra_como_norma_vigente(self):
        """A LC 171/2007 foi revogada pelo art. 303, VII da LC 349/2022: não pode virar fundamento."""
        nomes = " ".join(nome for _p, nome, _r in sei_normas.CATALOGO)
        self.assertNotIn("171", nomes)
        self.assertEqual([], list((sei_normas.N / "biblioteca").glob("*171*")))

    def test_pddu_marcado_como_estudo_no_indice_e_sem_cpf(self):
        pasta = sei_normas.N / "pddu"
        indice = (pasta / "_indice.txt").read_text(encoding="utf-8")
        arquivos = [a for a in pasta.glob("*.txt") if a.name != "_indice.txt"]
        for arq in arquivos:
            texto = arq.read_text(encoding="utf-8")
            bacia = arq.stem.split("nostico_", 1)[-1]
            self.assertTrue(arq.name in indice or f"[{bacia}]" in indice, arq.name)
            self.assertIn("SITUAÇÃO", texto[:900], arq.name)
            self.assertNotRegex(texto, r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b", arq.name)

    def test_indice_e_como_citar_registram_cada_arquivo_da_biblioteca(self):
        indice = (sei_normas.N / "biblioteca" / "_indice.txt").read_text(encoding="utf-8")
        citar = (sei_normas.N / "_como_citar.txt").read_text(encoding="utf-8")
        for arq in sorted((sei_normas.N / "biblioteca").glob("*.txt")):
            if arq.name.startswith("_"):
                continue
            with self.subTest(arquivo=arq.name):
                self.assertIn(arq.name, indice, "arquivo fora do _indice.txt da biblioteca")
                # o _como_citar.txt indexa pela forma oficial, não pelo nome do arquivo:
                # basta que o número da norma apareça lá.
                self.assertTrue(any(p in citar for p in _numeros(arq.name)),
                                "norma sem forma oficial em _como_citar.txt")


def _numeros(nome):
    """Formas como o número da norma pode aparecer no _como_citar.txt (8834 → 8.834, 8834)."""
    import re
    achados = []
    for n in re.findall(r"\d{3,5}", nome):
        if len(n) == 4 and not n.startswith(("19", "20")):
            achados += [f"{n[0]}.{n[1:]}", n]
        elif len(n) == 5:
            achados += [f"{n[:2]}.{n[2:]}", n]
        else:
            achados.append(n)
    return achados or [nome]


if __name__ == "__main__":
    unittest.main()
