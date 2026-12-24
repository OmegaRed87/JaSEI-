"""Análises ao mesmo tempo que a principal, na rotina da noite, e nome das contas nas telas (24/12/2026, dono)."""
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_bot  # noqa: F401
import sei_tokens
import sei_unidades
from jasei import analise as AN, contas_claude as CC, nucleo as N, rotinas as RT
from jasei.ia import catalogo, piloto

A, B, C = "26.18.000000001-1", "26.18.000000002-2", "26.18.000000003-3"


class AnalisesExtrasTests(unittest.TestCase):
    def trocar(self, alvo, nome, *args, **kwargs):
        return self.enterContext(patch.object(alvo, nome, *args, **kwargs))

    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.trocar(N, "BASE", base)
        self.trocar(sei_unidades, "BASE", base)
        self.enterContext(sei_unidades.usar("GEREST"))
        self.trocar(N, "tarefa", N.Tarefa())
        self.trocar(N, "analise_da_fila", N.Tarefa())
        self.trocar(N, "analises_extras", (N.Tarefa(), N.Tarefa()))
        self.trocar(N, "TRAVA_CLAUDE", threading.Lock())
        self.trocar(N, "ANALISE_ATIVA", True)
        self.trocar(N, "KILL", {"ativo": False})
        self.trocar(N, "evento")
        self.rotina = self.trocar(RT, "ROTINA", {"em_curso": True})
        self.trocar(RT, "MINUC", {"ativa": False})
        self.trocar(RT, "_EXTRAS_ADIADAS", {})
        self.trocar(RT, "_EXTRAS", {"fechadas": False, "feitas": 0})
        self.trocar(RT, "_memoria_livre_mb", return_value=5000)
        self.trocar(RT, "candidatos_minuciosa", return_value=[("GEREST", A), ("GERCON", B), ("GERCON", C)])
        self.trocar(RT, "_candidato_profunda_ainda_pendente", return_value=True)
        self.varrendo = self.trocar(RT.CM, "varredura_rodando", return_value=False)
        self.trocar(AN, "ler_fila_da_noite", return_value={})
        self.trocar(AN, "pasta_em_caixa", return_value=True)
        self.trocar(AN, "dentro_da_rotina", return_value=True)
        self.trocar(AN, "fim_da_noite", return_value=datetime.now() + timedelta(hours=5))
        self.analisar = self.trocar(AN, "analisar_processo_agora", return_value=(True, ""))

    def test_pula_a_caixa_em_varredura_e_nao_repete_processo(self):
        N.tarefa._nome = "[GEREST] varredura completa da caixa"
        self.varrendo.return_value = True
        self.assertEqual([("GERCON", B), ("GERCON", C), None], [RT._alvo_extra() for _ in range(3)])

    def test_nome_velho_da_varredura_nao_bloqueia_a_caixa(self):
        N.tarefa._nome = "[GEREST] varredura completa da caixa"
        self.assertEqual(("GEREST", A), RT._alvo_extra())

    def test_pula_o_que_esta_na_fila_da_noite(self):
        with patch.object(AN, "ler_fila_da_noite", return_value={A: "x", B: "x"}):
            self.assertEqual(("GERCON", C), RT._alvo_extra())

    def test_so_roda_na_rotina_com_memoria_e_libera_a_vaga(self):
        vaga = N.analises_extras[0]
        self.rotina["em_curso"] = False
        self.assertFalse(RT.analise_extra_da_noite(vaga))
        self.rotina["em_curso"] = True
        with patch.object(RT, "_memoria_livre_mb", return_value=1999):
            self.assertFalse(RT.analise_extra_da_noite(vaga))
        self.analisar.assert_not_called()

        def analisar(numero, **kwargs):
            self.assertIs(vaga, N.tarefa_atual())
            self.assertIn(("GEREST", AN.so_digitos(A)), RT._em_curso_profundas())
            self.assertTrue(AN.PROFUNDA_AUTO.ativa)
            return True, ""
        self.analisar.side_effect = analisar
        self.assertTrue(RT.analise_extra_da_noite(vaga))
        self.assertFalse(vaga.ocupada())
        self.assertFalse(AN.PROFUNDA_AUTO.ativa)
        self.assertFalse(RT.trava_processo(A).locked())

    def test_erro_na_analise_libera_tudo(self):
        self.analisar.side_effect = RuntimeError("falhou")
        with self.assertRaises(RuntimeError):
            RT.analise_extra_da_noite(N.analises_extras[0])
        self.assertFalse(N.analises_extras[0].ocupada())
        self.assertFalse(RT.trava_processo(A).locked())

    def test_parar_a_rotina_para_a_extra(self):
        vaga = N.analises_extras[0]

        def analisar(numero, **kwargs):
            RT.ROTINA["inicio"] = "x"
            with patch.object(RT, "gravar_rotina"):
                RT.parar_rotina(inicio="x")
            self.assertTrue(N.tarefa_interrompida())
            return False, "Análise interrompida."
        self.analisar.side_effect = analisar
        self.assertFalse(RT.analise_extra_da_noite(vaga))

    def test_parar_sem_inicio_tambem_para_a_extra(self):
        vaga = N.analises_extras[0]
        vaga.ocupar("análise")
        vaga.grupo = "rotina"
        with patch.object(RT, "gravar_rotina"):
            RT.parar_rotina()
        self.assertTrue(vaga.parar)

    def test_fim_da_rotina_espera_a_extra_e_nao_comeca_outra(self):
        vaga = N.analises_extras[0]
        vaga.ocupar("análise")
        soltar = threading.Timer(0.2, vaga.liberar)
        soltar.start()
        self.addCleanup(soltar.join)
        with patch.object(RT.time, "sleep", side_effect=lambda s: soltar.join()):
            RT._EXTRAS["feitas"] = 2
            self.assertEqual(2, RT.aguardar_analises_extras())
        self.assertFalse(vaga.ocupada())
        self.assertFalse(RT.analise_extra_da_noite(vaga))
        self.analisar.assert_not_called()

    def test_recusa_sem_horario_nao_volta_na_mesma_noite(self):
        self.analisar.side_effect = AN.EsperaIA({"motivo": "Há folhas sem imagem."}, item=A, tarefa="minuciosa")
        self.assertFalse(RT.analise_extra_da_noite(N.analises_extras[0]))
        self.assertGreater(RT._EXTRAS_ADIADAS["GEREST", A], datetime.now().timestamp() + 3600)

    def test_a_vez_da_extra_nao_espera_a_principal(self):
        extra1, extra2 = N.analises_extras
        with N.vez_do_claude(lambda: False, aguardar=False) as principal:
            self.assertTrue(principal)
            with N.usar_tarefa(extra1), N.vez_do_claude(lambda: False, aguardar=False) as uma:
                self.assertTrue(uma)
                with N.usar_tarefa(extra2), N.vez_do_claude(lambda: False, aguardar=False) as outra:
                    self.assertTrue(outra)
            with N.vez_do_claude(lambda: False, aguardar=False) as repetida:
                self.assertFalse(repetida)

    def test_extra_nao_divide_conta_nem_usa_gemini(self):
        cfg = catalogo.PADRAO
        ofertas = [("conta1", "opus"), ("conta2", "opus"), ("agy", "hydrogen")]
        cfg = {**cfg, "contas": {"conta1": {"fabricante": "claude"}, "conta2": {"fabricante": "claude"},
                                 "agy": {"fabricante": "gemini"}},
               "modelos": {"opus": {"id_cli": "opus"}, "hydrogen": {"id_cli": "hydrogen"}}}
        self.trocar(catalogo, "camadas_da_tarefa", return_value=["ponta"])
        self.trocar(catalogo, "_ofertas_da_camada", return_value=ofertas)
        self.trocar(piloto.cotas, "chave_grupo", side_effect=lambda cfg, conta, modelo: ("x", conta, None))
        self.trocar(piloto, "_POR_IDENT", {"i": {"conta": "conta1"}})

        def contas(grupo=None):
            return [c for c, _, _ in piloto._ofertas_candidatas(cfg, "minuciosa", {}, None, datetime.now(), grupo,
                                                                {"conta1", "conta2", "agy"})]
        self.assertEqual(["conta1", "conta2", "agy"], contas())
        with N.usar_tarefa(N.analises_extras[0]):
            self.assertEqual(["conta2"], contas())
            self.assertEqual(["conta1"], contas(("x", "conta1", None)))   # a própria chamada, ao revalidar


class NomeDasContasTests(unittest.TestCase):
    def test_nome_e_ordem_por_familia(self):
        ids = ["agy2", "codex3", "conta10", "codex", "conta2", "agy", "conta1"]
        self.assertEqual(["Claude 1", "Claude 2", "Claude 10", "Codex 1", "Codex 3", "Gemini 1", "Gemini 2"],
                         [CC.nome(c) for c in sorted(ids, key=sei_tokens.ordem_conta)])

    def test_pasta_da_transcricao(self):
        self.assertEqual("Claude 5", sei_tokens.conta_da_pasta("/x/.claude-conta5/projects"))
        self.assertEqual("Claude 1", sei_tokens.conta_da_pasta("/x/.claude/projects"))


if __name__ == "__main__":
    unittest.main()
