"""30/11: Pergunte ao Já SEI! mais rápido — pasta pré-montada, caminho só de normas, visibilidade gravada em disco
e texto parcial filtrado para quem tem processos ocultos."""
import json
import os
import unittest
from contextlib import nullcontext
from unittest.mock import patch

import sei_unidades as U
import sei_visibilidade as V
import tests.test_pergunte_ambito_geral as T

ABERTO, FECHADO, N, PG = T.ABERTO, T.FECHADO, T.N, T.PG


class PerguntaVeloz(unittest.TestCase):
    setUp = T.PergunteAmbitoGeral.setUp
    gravar_usuarios = T.PergunteAmbitoGeral.gravar_usuarios
    processo = T.PergunteAmbitoGeral.processo

    def preparar(self, pergunta="Quais processos tratam do Corredor T-7?", chat=125):
        with patch.dict(vars(N.ATUAL), chat=chat), U.usar("GEREST"):
            cwd, instrucao, atuais, ocultos = PG._preparar_pergunta(pergunta, self.consulta)
            cmd = PG.comando_leitura(instrucao, cwd, self.consulta, claude="claude", modelo="sonnet")
            visiveis = {sigla: {n for n in processos if PG.so_digitos(n) not in ocultos}
                        for sigla, processos in atuais.items()}
            return cmd, visiveis, ocultos, cwd

    def test_so_normas_inspeciona_ocultos_sem_montar_caixas(self):
        self.processo("GEREST", ABERTO)
        with patch.object(PG, "restritos_ocultos", return_value=set()) as inspecao, patch.object(PG, "_preparar_caixa") as montar:
            cmd, visiveis, ocultos, cwd = self.preparar("Faça um resumo do código de edificações de Goiânia")
        inspecao.assert_called_once_with(125, None)
        montar.assert_not_called()
        self.assertEqual((visiveis, ocultos, cwd), ({}, set(), self.consulta))
        self.assertIn("não inclui processos", cmd[cmd.index("-p") + 1])

    def test_pasta_reaproveitada_ate_a_coleta_mudar(self):
        self.processo("GEREST", ABERTO)
        real = PG._preparar_caixa
        with patch.object(PG, "_preparar_caixa", side_effect=real) as montar:
            *_, cwd1 = self.preparar()
            *_, cwd2 = self.preparar()
            self.assertEqual(cwd1, cwd2)
            self.assertEqual(montar.call_count, 1)              # 2ª pergunta: nada a montar
            self.processo("GEREST", FECHADO, dia="2026-11-26", restrito=True, unidade="SEINFRA/GERCON")
            _, _, ocultos, cwd3 = self.preparar()
        self.assertNotEqual(cwd3, cwd1)                         # coleta nova: outra geração, outra pasta
        self.assertIn("26180000000020", ocultos)
        self.assertFalse(list(cwd3.rglob(FECHADO.replace(".", "_"))))
        self.assertTrue(list(cwd3.rglob(ABERTO.replace(".", "_"))))
        cmd = self.preparar()[0]
        regras = cmd[cmd.index("--disallowedTools") + 1]
        self.assertIn(str(cwd1).lstrip("/"), regras)            # a pasta antiga (se sobrou) fica bloqueada

    def test_base_compartilhada_fica_em_uso_ate_a_ultima_pergunta(self):
        self.processo("GEREST", ABERTO)
        with patch.dict(PG.BASES, em_uso={}):
            *_, base1 = self.preparar()
            *_, base2 = self.preparar()
            self.assertEqual(base1, base2)
            with PG.TRAVA_BASE:
                PG._soltar_base(base1)
                self.assertIn(base2, PG.BASES["em_uso"])
                PG._soltar_base(base2)
                self.assertNotIn(base2, PG.BASES["em_uso"])

    def test_perfis_diferentes_nao_dividem_pasta(self):
        self.processo("GEREST", ABERTO)
        *_, gerest = self.preparar(chat=125)
        *_, admin = self.preparar(chat=999)
        self.assertNotEqual(gerest, admin)

    def test_visibilidade_gravada_sobrevive_ao_reinicio(self):
        self.processo("GEREST", ABERTO)
        self.processo("GERCON", FECHADO, restrito=True)
        with patch.dict(os.environ, {"SEI_VISIBILIDADE_PERSISTIR": "1"}), \
                patch.object(V, "_REGISTROS", {}), patch.object(V, "_ASSINATURA", None), patch.object(V, "_ACERVO", None), \
                patch.object(V, "_REGISTROS_CARREGADOS", False):
            antes = V.inspecionar_coletas({"SEINFRA/GEREST"})
            self.assertTrue(V._arq_registros().exists())
            V._REGISTROS, V._ASSINATURA, V._ACERVO, V._REGISTROS_CARREGADOS = {}, None, None, False   # "reinício"
            V._INSPECOES.clear()
            lidos = []
            original = V.Path.read_text
            with patch.object(V.Path, "read_text", autospec=True,
                              side_effect=lambda s, *a, **k: lidos.append(s) or original(s, *a, **k)):
                depois = V.inspecionar_coletas({"SEINFRA/GEREST"})
        self.assertEqual(antes, depois)
        self.assertFalse([p for p in lidos if p.name == "dados.json"])   # nada relido: veio do disco

    def test_montar_a_pasta_nao_invalida_o_cache(self):
        """O hardlink do dados.json muda o ctime do original: não pode contar como coleta nova."""
        self.processo("GEREST", ABERTO)
        self.preparar()
        g = V.geracao()
        self.preparar()
        self.assertEqual(V.geracao(), g)

    def test_numero_colado_com_barra_e_mascarado(self):
        from jasei.pergunta_rapida import FiltroParcial
        f = FiltroParcial({"26180000000020"})
        self.assertNotIn("000000002", f.final_de("ver 26.18.000000002/2026 e 26.18.000000001-0"))
        self.assertIn("26.18.000000001-0", f.final_de("ver 26.18.000000002/2026 e 26.18.000000001-0"))

    def test_geracao_muda_no_reinicio(self):
        self.assertIn(str(__import__("os").getpid()), V.geracao())

    def test_aquecimento_nao_monta_durante_pergunta(self):
        self.processo("GEREST", ABERTO)
        with patch.dict(PG.BASES, {"perguntas": 1}), patch.dict(vars(N.ATUAL), chat=125), U.usar("GEREST"):
            self.assertIsNone(PG._base_pronta(125, self.consulta.parent, usar=False))
        self.assertFalse(list(self.consulta.parent.glob("pergunta-base-*")))

    def test_admin_usa_o_mesmo_acervo_sem_reler(self):
        self.processo("GERCON", FECHADO, restrito=True)
        V.inspecionar_coletas({"SEINFRA/GEREST"})
        with patch.object(V, "_ler_coletas", side_effect=AssertionError("releu")):
            ocultos, conhecidos = V.inspecionar_coletas(set(), admin=True)
        self.assertEqual(ocultos, frozenset())
        self.assertIn("26180000000020", conhecidos)

    def test_texto_parcial_aparece_sem_o_oculto(self):
        self.processo("GERCON", FECHADO, restrito=True, assunto="TEXTO-PROTEGIDO")
        self.processo("GEREST", ABERTO)
        partes = ["Na GEREST há o ", ABERTO, ". Também ", FECHADO[:9], FECHADO[9:], " fim."]
        eventos = [{"type": "stream_event", "event": {"type": "content_block_delta",
                                                      "delta": {"type": "text_delta", "text": t}}} for t in partes]
        eventos.append({"type": "result", "result": "".join(partes)})
        executavel = self.base / "claude-sintetico"
        linhas = "\n".join(f"echo '{json.dumps(e)}'; sleep 0.05" for e in eventos)
        executavel.write_text(f"#!/bin/sh\n{linhas}\n", encoding="utf-8")
        executavel.chmod(0o700)
        relogio = iter(range(0, 10_000, 3))
        oferta = {"ok": True, "conta": "conta1", "fabricante": "claude", "id_cli": "sonnet", "_simulada": True}
        with (patch.dict(vars(N.ATUAL), chat=125), U.usar("GEREST"),
              patch.object(PG.AN, "achar_claude", return_value=str(executavel)),
              patch.object(PG.AN, "pasta_consulta", return_value=self.consulta.parent),
              patch.object(PG.AN, "proteger_claude"), patch.object(PG.AN, "ambiente_claude", return_value=None),
              patch.object(PG.piloto, "chamada", return_value=nullcontext(oferta)),
              patch.object(PG.piloto, "validar_claude", return_value=""), patch.object(PG.Q, "registrar_uso_claude"),
              patch.object(N, "registrar"), patch.object(N, "evento"), patch.object(N, "enviar", return_value=1),
              patch.object(N, "editar") as editar, patch.object(PG, "_suporta_parciais", return_value=True),
              patch.object(PG.time, "time", side_effect=lambda: next(relogio))):
            PG._responder_ja_sei("O que há na GEREST?")
        parciais = [c.args[1] for c in editar.call_args_list if c.kwargs.get("so_editar")]
        self.assertTrue(any("Na GEREST" in t for t in parciais))     # servidor vê o texto enquanto é escrito
        tudo = str(editar.call_args_list)
        self.assertNotIn(FECHADO, tudo)
        self.assertNotIn("2618000000002", tudo.replace(".", ""))   # nem o número oculto sem pontuação
        self.assertTrue(any("[processo não disponível]" in t for t in parciais))


if __name__ == "__main__":
    unittest.main()
