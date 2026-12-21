import os
import tempfile
import unittest
from pathlib import Path

import sei_servidor as S

CAB_P = ("unidade\tcaminho\tcaminho_relativo\tnivel\tnome\tarquivos_diretos\tarquivos_total\tsubpastas\ttamanho_total\t"
         "extensoes\tmodificado_mais_recente\tmodificado_mais_antigo\tprocessos_sei\tcontratos\tanos\tmarcas\trestrito\terro")
CAB_A = "unidade\tpasta\tnome\textensao\ttamanho\tmodificado\tprocessos_sei\tcontratos\trevisao"


def pasta(rel, restrito=""):
    return "\t".join(["GEREST", "\\\\srv\\gerest\\" + rel.replace("/", "\\"), rel.replace("/", "\\"), "1", rel, "1", "3",
                      "0", "10", "pdf:1", "2026-01-02", "2025-01-01", "", "", "", "", restrito, ""])


def arquivo(pasta_rel, nome, sei="", contrato=""):
    return "\t".join(["GEREST", "\\\\srv\\gerest\\" + pasta_rel.replace("/", "\\"), nome, "pdf", "1", "2026-02-02",
                      sei, contrato, ""])


def log(pasta, n):
    (pasta / "log.txt").write_text(f"Início: x\nFim: y\nPastas: {n}\nArquivos: 0\nErros: 0\n", encoding="utf-8")


class TestBusca(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.antiga = S.BASE
        S.BASE = Path(self.tmp.name)
        (S.BASE / "GEREST").mkdir()
        linhas = [CAB_P, pasta("OBRAS/AVENIDA TUPINAMBÁS/Rua Tupinambás JD Petrópolis"),
                  pasta("OBRAS/AVENIDA TUPINAMBÁS/Rua Tupinambás JD Petrópolis/Fotos"),
                  pasta("OBRAS/JARDIM PETRÓPOLIS"), pasta("SIGILO", restrito="sigilo"),
                  pasta("SIGILO/Jardim Petrópolis"), pasta("ADM/Vila Santa Helena"),
                  pasta("CT 007-2025 Drenagem"), pasta("Relatório 07-2025"), pasta("ANDAMENTOS DE PROCESSOS"),
                  pasta("OBRAS/Setor Sul"), pasta("OBRAS/Av T-63"), pasta("CONTRATOS/Relatório 08-2025"),
                  pasta("OBRAS/Rua 21 de Abril"), pasta("OBRAS/Petrópolis")]
        (S.BASE / "GEREST" / "pastas.tsv").write_text("\n".join(linhas) + "\n", encoding="utf-8")
        log(S.BASE / "GEREST", len(linhas) - 1)
        (S.BASE / "GEREST" / "arquivos.tsv").write_text("\n".join([
            CAB_A, arquivo("ADM", "DESPACHO_25.28.000002111-0.pdf", sei="25.28.000002111-0"),
            arquivo("SIGILO", "Parecer_26.18.000000001-1.pdf", sei="26.18.000000001-1"),
            arquivo("ADM", "2618000000222 oficio.pdf", sei="26.18.000000222-0"),
            arquivo("ADM", "26180000003330 oficio.pdf", sei="26.18.000000333-0")]) + "\n", encoding="utf-8")
        S.montar()

    def tearDown(self):
        S.BASE = self.antiga
        self.tmp.cleanup()

    def test_acha_lugar_processo_e_contrato(self):
        reg = {"numero": "25.28.000002111-0", "especificacao": "demarcação na Av. Tupinambás"}
        texto = ("Setor Jardim Petrópolis, nesta Capital. Contrato nº 7/2025. "
                 "Rua 21, nº 410 - Bairro Vila Santa Helena")
        s = S.secao(reg, texto)
        self.assertIn("DESPACHO_25.28.000002111-0.pdf", s)
        self.assertIn("Rua Tupinambás JD Petrópolis", s)
        self.assertIn("CT 007-2025", s)
        self.assertNotIn("Relatório 07-2025", s)  # contrato exige "contrato"/"CT" no caminho
        self.assertNotIn("\\Fotos", s)            # subpasta com os mesmos termos não repete
        self.assertNotIn("SIGILO", s)             # pasta restrita e o que está dentro dela ficam de fora
        self.assertNotIn("Vila Santa Helena", s)  # endereço do rodapé não conta nos documentos
        self.assertNotIn("vila santa", s)
        primeira = [l for l in s.splitlines() if l.startswith("- ")][0]
        self.assertIn("processo 25.28.000002111-0", primeira)   # número SEI vem primeiro

    def test_arquivo_em_pasta_restrita_nao_aparece(self):
        s = S.secao({"numero": "26.18.000000001-1"}, "")
        self.assertEqual(s, "")

    def test_rodape_vale_na_especificacao(self):
        s = S.secao({"numero": "", "especificacao": "Drenagem na Vila Santa Helena"}, "")
        self.assertIn("ADM\\Vila Santa Helena", s)

    def test_numero_so_com_digitos(self):
        self.assertIn("2618000000222 oficio.pdf", S.secao({"numero": "26.18.000000222-0"}, ""))

    def test_prosa_com_bairro_nao_vira_lugar(self):
        s = S.secao({"numero": "", "especificacao": ""}, "Melhorias no bairro. Processos anteriores seguem anexos.")
        self.assertEqual(s, "")

    def test_setor_cardeal_e_avenida_alfanumerica(self):
        s = S.secao({"numero": "", "especificacao": "Recapeamento no Setor Sul"}, "")
        self.assertIn("Setor Sul", s)
        self.assertIn("Av T-63", S.secao({"numero": "", "especificacao": "Buraco na Av. T-63"}, ""))

    def test_pastas_cortado_fica_de_fora(self):
        log(S.BASE / "GEREST", 99)              # o log diz 99 pastas, o arquivo tem menos: cópia cortada
        S.montar()
        self.assertEqual(S.secao({"numero": "25.28.000002111-0"}, ""), "")

    def test_proprio_processo_vem_primeiro(self):
        s = S.secao({"numero": "25.28.000002111-0", "especificacao": "Rua Tupinambás, Jardim Petrópolis"},
                    "Contrato nº 7/2025")
        primeira = [l for l in s.splitlines() if l.startswith("- ")][0]
        self.assertIn("DESPACHO_25.28.000002111-0.pdf", primeira)

    def test_relevantes_para_o_cartao(self):
        import json
        import sei_resumo
        proc = S.BASE / "proc"
        proc.mkdir()
        S.secao({"numero": "", "especificacao": "Rua Tupinambás, Jardim Petrópolis"}, "", pasta=proc)
        itens = json.loads((proc / "servidor_arquivos.json").read_text(encoding="utf-8"))["itens"]
        self.assertTrue(all(len(i["termos"]) >= 2 for i in itens))      # só bairro sozinho não entra
        self.assertIn("Rua Tupinambás JD Petrópolis", itens[0]["caminho"])
        bloco = sei_resumo.linhas_servidor(proc)
        self.assertIn("📂 <b>No servidor</b>", bloco)
        self.assertIn("<code>", bloco)
        S.secao({"numero": "", "especificacao": "Jardim Petrópolis"}, "", pasta=proc)   # só o bairro: nada relevante
        self.assertFalse((proc / "servidor_arquivos.json").exists())
        self.assertEqual(sei_resumo.linhas_servidor(proc), "")

    def test_termos_do_mesmo_bairro_nao_contam_duas_vezes(self):
        import json
        import sei_resumo
        proc = S.BASE / "proc"
        proc.mkdir()
        termos = ["setor jardim america", "jardim america"]
        self.assertFalse(S.relevante(termos))
        self.assertTrue(S.relevante(termos + ["rua america"]))
        self.assertTrue(S.relevante(termos + ["contrato 7/2025"]))
        gravado = proc / "servidor_arquivos.json"
        gravado.write_text(json.dumps({"itens": [{"termos": termos}]}), encoding="utf-8")
        self.assertEqual(sei_resumo.linhas_servidor(proc), "")
        indice = proc / "busca.tsv"
        indice.write_text(" setor jardim america \tGEREST\tSetor Jardim América\t2026\t3\n", encoding="utf-8")
        texto = S.secao({}, "Setor Jardim América", busca=indice, pasta=proc)
        self.assertIn("Setor Jardim América", texto)
        self.assertNotIn("; jardim america", texto)
        self.assertFalse(gravado.exists())

    def test_mesmo_endereco_contrato_diferente(self):
        import json
        indice = S.BASE / "busca.tsv"
        indice.write_text("".join(
            f" ct 00{n} 2025 | rua tupinambas jardim petropolis \tGEREST\tCT {n}\t2026\t3\n"
            for n in (7, 8)), encoding="utf-8")
        texto = S.secao({}, "Rua Tupinambás, Jardim Petrópolis. Contrato 7/2025", busca=indice, pasta=S.BASE)
        self.assertIn("CT 7", texto)
        self.assertNotIn("CT 8", texto)
        item, = json.loads((S.BASE / "servidor_arquivos.json").read_text())["itens"]
        self.assertEqual(item["caminho"], "CT 7")

    def test_relevante(self):
        self.assertTrue(S.relevante({"processo 1"}))
        self.assertTrue(S.relevante({"contrato 7/2025"}))
        self.assertTrue(S.relevante({"jardim x", "rua y"}))
        self.assertFalse(S.relevante({"jardim x"}))

    def test_cache_vencido_fica_de_fora(self):
        self.assertIsNotNone(S.arquivo_busca())
        arq = S.BASE / "GEREST" / "pastas.tsv"
        os.utime(arq, ns=(1, 1))
        self.assertIsNone(S.arquivo_busca())
        self.assertEqual(S.secao({"numero": "25.28.000002111-0"}, ""), "")

    def test_sem_termo_nao_gera_secao(self):
        self.assertEqual(S.secao({"numero": "", "especificacao": "Solicita informações"}, "nada"), "")

    def test_normalizar_abreviacoes(self):
        self.assertEqual(S.normalizar("Res. Jd. Petrópolis - Av. T-63"), "residencial jardim petropolis avenida t 63")

    def test_texto_dos_arquivos_tem_teto_e_curtos_primeiro(self):
        pasta = S.BASE / "docs"
        pasta.mkdir()
        caminhos = []
        for i in range(20):
            (pasta / f"{i}.txt").write_text("a" * 50_000, encoding="utf-8")
            caminhos.append(pasta / f"{i}.txt")
        (pasta / "curto.txt").write_text("Despacho: Jardim Petrópolis", encoding="utf-8")
        t = S.texto_dos_arquivos(caminhos + [pasta / "curto.txt", pasta / "nao_existe.txt"])
        self.assertLessEqual(len(t), S.MAX_TEXTO)
        self.assertTrue(t.startswith("Despacho"))

    def test_contrato_exige_marca_no_mesmo_nome(self):
        s = S.secao({"numero": "", "especificacao": "Contrato nº 8/2025"}, "")
        self.assertNotIn("Relatório 08-2025", s)

    def test_sei_compacto_com_digito(self):
        self.assertIn("26180000003330 oficio.pdf", S.secao({"numero": "26.18.000000333-0"}, ""))

    def test_rua_que_comeca_como_o_rodape(self):
        self.assertIn("Rua 21 de Abril", S.secao({"numero": ""}, "Pede asfalto na Rua 21 de Abril, Setor Sul"))

    def test_bairro_de_uma_palavra_na_especificacao(self):
        self.assertIn("OBRAS\\Petrópolis", S.secao({"numero": "", "especificacao": "Drenagem no Bairro Petrópolis"}, ""))

    def test_unidade_sem_pastas_ou_com_cabecalho_trocado_fica_de_fora(self):
        (S.BASE / "GERCON").mkdir()
        (S.BASE / "GERCON" / "arquivos.tsv").write_text(
            CAB_A + "\n" + arquivo("X", "SEI_26.18.000000444-0.pdf", sei="26.18.000000444-0").replace("GEREST", "GERCON")
            + "\n", encoding="utf-8")
        cab = CAB_P.split("\t")
        cab[16], cab[17] = cab[17], cab[16]
        (S.BASE / "DTDP").mkdir()
        (S.BASE / "DTDP" / "pastas.tsv").write_text("\t".join(cab) + "\n" + pasta("Obra 26.18.000000444-0") + "\n",
                                                     encoding="utf-8")
        log(S.BASE / "DTDP", 1)
        S.montar()
        self.assertEqual(S.secao({"numero": "26.18.000000444-0"}, ""), "")
        self.assertIn("Rua Tupinambás", S.secao({"numero": "", "especificacao": "Av. Tupinambás"}, ""))


if __name__ == "__main__":
    unittest.main()
