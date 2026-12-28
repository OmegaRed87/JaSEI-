"""28/12/2026: relacionados entre as quatro caixas, cruzamento e pistas do servidor nas análises."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_relacionados as V
import sei_resumo as R
import sei_servidor as S
import sei_unidades as U
import sei_visibilidade as VI
from jasei import analise as AN

A, B, C, X = "23.18.000000001-1", "23.18.000000002-2", "23.18.000000003-3", "23.18.000000009-9"
CAB = ["Processo", "Situação", "Tipo", "Especificação", "Origem", "Resumo", "Palavras-chave", "Endereços", "Bairros",
       "Processos citados"]


def linha(numero, espec="", citados="", situacao="na caixa"):
    return "\t".join([numero, situacao, "", espec, "", "", "", "", "", citados])


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        for alvo in (patch.object(U, "BASE", self.base),
                     patch.object(R, "raizes_das_caixas", lambda: {s: U.raiz(s) for s in ("GEREST", "GERCON")}),
                     patch.object(VI, "inspecionar_coletas", lambda *_: ({R.so_digitos(X)}, set())),
                     patch.object(R, "caixa_dir", lambda: U.raiz() / "caixa")):
            alvo.start()
            self.addCleanup(alvo.stop)
        for s in ("GEREST", "GERCON"):
            for sub in ("caixa", "estado"):
                (U.raiz(s) / sub).mkdir(parents=True, exist_ok=True)
        self.mapa("GEREST", linha(A, "ponte", citados=f"{B}; {X}"), linha(X, "sigilo"))
        self.mapa("GERCON", linha(B, "projeto"), linha(C, "outro", situacao="saiu"))

    def mapa(self, sigla, *linhas):
        (U.raiz(sigla) / "caixa" / "_mapa.tsv").write_text("\n".join(["\t".join(CAB), *linhas]) + "\n", encoding="utf-8")

    def cruzamento(self, pares=(), servidor=None):
        U.estado("_cruzamento.json").write_text(json.dumps({"pares": list(pares), "servidor": servidor or {}}), encoding="utf-8")


class TestEntreCaixas(Base):
    def test_regra_liga_caixas_diferentes_e_restrito_fica_fora(self):
        rel = V.entre_caixas()
        self.assertEqual([r["processo"] for r in rel[A]], [B])
        self.assertEqual(rel[A][0]["situacao"], "na caixa da GERCON")
        self.assertNotIn(X, json.dumps(rel))

    def test_cruzamento_vem_primeiro_e_ignora_ausente_e_restrito(self):
        self.cruzamento([[A, B, "mesmo caso", "mesma ação"], [A, C, "mesmo local", "mesma rua"],
                         [A, X, "mesmo caso", "x"], [A, "99.18.000000001-1", "mesmo caso", "x"]])
        rel = V.entre_caixas()[A]
        self.assertEqual([(r["processo"], r.get("tipo")) for r in rel], [(B, "mesmo caso"), (C, "mesmo local")])
        self.assertEqual(rel[1]["situacao"], "saiu da GERCON")

    def test_texto_do_par_nao_cita_terceiro_restrito(self):
        self.cruzamento([[A, B, "mesmo caso", f"os dois respondem ao {X}"]])
        self.assertNotIn(X, json.dumps(V.entre_caixas()))

    def test_restrito_so_aparece_na_unidade_com_acesso(self):
        sei = {s: p["sei"] for s, p in U.perfis().items()}
        self.cruzamento([[A, X, "mesmo caso", f"os dois citam {C}"], [A, B, "mesmo local", "rua"]])
        ocultos = lambda minhas, *_: ({R.so_digitos(X)} - ({R.so_digitos(X)} if sei["GEREST"] in minhas else set()), set())
        with patch.object(VI, "inspecionar_coletas", ocultos):
            V.atualizar_entre_caixas()
            with patch.object(AN.N, "modulo_resumo", lambda: R), patch.object(R, "onde_estao", lambda ns: {R.so_digitos(n): [] for n in ns}):
                analise = AN.instrucao_relacionados(A)
        self.assertEqual([r["processo"] for r in R.relacionados_auto(A)], [X, B])
        self.assertIn(B, analise)
        self.assertNotIn(X, analise)
        with patch.object(R, "identificacao_processo", str):
            self.assertIn(X, R.linhas_relacionados_auto(A, so_restritos=True))
            self.assertNotIn(B, R.linhas_relacionados_auto(A, so_restritos=True))
            self.assertNotIn(X, R.linhas_relacionados_auto(A, pode_ver=lambda n: n != X))
        with U.usar("GERCON"):
            self.assertEqual([r["processo"] for r in R.relacionados_auto(A)], [B])
            self.assertEqual(R.relacionados_auto(X), [])

    def test_par_oculto_nao_toma_a_vaga_do_visivel(self):
        self.cruzamento([[A, X, "mesmo caso", "x"], [A, B, "mesmo local", "rua"]])
        gercon = U.perfis()["GERCON"]["sei"]
        with patch.object(V, "MAX_ENTRE_CAIXAS", 1), patch.object(
                VI, "inspecionar_coletas", lambda minhas, *_: (set() if gercon in minhas else {R.so_digitos(X)}, set())):
            V.atualizar_entre_caixas()
        self.assertEqual([r["processo"] for r in R.relacionados_auto(A)], [B])
        with U.usar("GERCON"):
            self.assertEqual([r["processo"] for r in R.relacionados_auto(A)][:1], [X])

    def test_cruzamento_novo_ou_pedido_forcado_refaz(self):
        V.atualizar_entre_caixas()
        os.utime(V.arq_entre_caixas(), (time.time() - 60,) * 2)
        self.cruzamento([[A, B, "mesmo caso", "x"]])
        V.atualizar_entre_caixas()
        self.assertEqual(R.relacionados_auto(A)[0]["tipo"], "mesmo caso")

    def test_leitura_junta_as_duas_listas_sem_repetir(self):
        self.cruzamento([[A, B, "mesmo caso", "mesma ação"]])
        V.atualizar_entre_caixas()
        (U.raiz() / "caixa" / "_relacionados.json").write_text(json.dumps(
            {A: [{"processo": B, "pontos": 24, "motivo": "cita"}, {"processo": C, "pontos": 5, "motivo": "bairro"}]}))
        rel = R.relacionados_auto(A)
        self.assertEqual([r["processo"] for r in rel], [B, C])
        self.assertEqual(rel[0]["tipo"], "mesmo caso")

    def test_falha_entre_caixas_nao_derruba_a_propria_caixa(self):
        with patch.object(V, "entre_caixas", side_effect=OSError("x")), \
                patch.object(R, "gerar_mapa", lambda: U.raiz() / "caixa" / "_mapa.tsv"):
            self.assertIn(A, V.atualizar(0) | {A: []})
        self.assertTrue(V.arq_relacionados().exists())


class TestAvisoEAnalise(Base):
    def setUp(self):
        super().setUp()
        self.onde = {A: [("GEREST", "Ana Lima", "p")], B: [("GERCON", "Beto Reis", "corrigir o projeto")], C: []}
        for alvo in (patch.object(R, "onde_estao", lambda ns: {R.so_digitos(n): self.onde.get(n, []) for n in ns}),
                     patch.object(AN.N, "modulo_resumo", lambda: R)):
            alvo.start()
            self.addCleanup(alvo.stop)
        self.cruzamento([[A, B, "mesmo caso", "mesma ação"]],
                        {A: [{"unidade": "GEREST", "caminho": "\\\\s\\x", "modificado": "2024-01-01", "termos": [f"processo {A}"]}]})
        V.atualizar_entre_caixas()

    def test_aviso_so_com_outro_servidor_e_so_para_quem_pode_ver(self):
        self.assertIn("Beto Reis (GERCON)", R.linhas_mesmo_caso(A))
        self.assertEqual(R.linhas_mesmo_caso(A, pode_ver=lambda n: n != B), "")
        self.onde[B] = [("GERCON", "Ana Lima", "p")]
        self.assertEqual(R.linhas_mesmo_caso(A), "")
        self.onde[B] = [("GERCON", "", "p")]
        self.assertEqual(R.linhas_mesmo_caso(A), "")

    def test_instrucao_traz_relacionado_responsavel_pedido_e_servidor(self):
        t = AN.instrucao_relacionados(A)
        for trecho in (B, "Beto Reis", "corrigir o projeto", "mesma ação", "\\\\s\\x"):
            self.assertIn(trecho, t)

    def test_homonimos_no_nome_curto_sao_pessoas_diferentes(self):
        self.onde[A], self.onde[B] = [("GEREST", "Ana Maria Lima", "")], [("GERCON", "Ana Paula Lima", "")]
        self.assertIn("Ana Lima (GERCON)", R.linhas_mesmo_caso(A))

    def test_pista_com_numero_restrito_nao_vai(self):
        self.cruzamento([], {A: [{"unidade": "G", "caminho": f"\\\\s\\{A} e {X}", "modificado": "", "termos": []}]})
        self.assertNotIn(X, AN.instrucao_relacionados(A))

    def test_instrucao_sem_restrito_e_sem_nada(self):
        with patch.object(R, "relacionados_auto", return_value=[{"processo": X, "situacao": "na caixa da GERCON", "motivo": "m"}]), \
                patch.object(R, "pistas_cruzadas", return_value=[]):
            self.assertEqual(AN.instrucao_relacionados(A), "")

    def test_restrito_da_propria_caixa_so_leva_o_que_ja_levava(self):
        self.onde[X] = [("GEREST", "Caio Dias", "assunto sigiloso")]
        with patch.object(R, "relacionados_auto", return_value=[{"processo": X, "situacao": "na caixa", "motivo": "cita"}]):
            t = AN.instrucao_relacionados(A)
        self.assertIn(X, t)
        self.assertNotIn("sigiloso", t)

    def test_cartao_mostra_pista_do_cruzamento(self):
        pasta = self.base / "caixa" / A.replace(".", "_")
        pasta.mkdir()
        self.assertIn("\\\\s\\x", R.linhas_servidor(pasta))


class TestFisico(unittest.TestCase):
    def test_processo_fisico(self):
        def fisicos(t):
            return [k for k in S.termos({}, t) if "físico" in k]
        self.assertEqual(fisicos("Processo nº 61150391, proc. 8.663.188-1 e autos físicos n. 42198153"),
                         ["processo físico 61150391", "processo físico 86631881", "processo físico 42198153"])
        self.assertIn(f" {S.normalizar('8.663.188-1')} ", S.termos({}, "processo 86631881")["processo físico 86631881"])
        self.assertEqual(fisicos("telefone 35249999; processo 20220104; processo 202200107325; CEP 74884092"), [])


if __name__ == "__main__":
    unittest.main()
