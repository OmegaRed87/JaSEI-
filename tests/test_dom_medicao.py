import json
import tempfile
import threading
import unittest
from contextlib import nullcontext
from datetime import date, datetime
from functools import partial
from pathlib import Path
from unittest.mock import call, patch

import sei_bot  # noqa: F401
import sei_dom as dm
from jasei import dom as D, nucleo as N, roteador as RO


class ComparacaoTests(unittest.TestCase):
    gold = {"A1": [True, "referência"], "A2": [False, "outro ato 2"], "A3": [True, "outro ato 3"]}
    teste = {"A1": [True, "referência"], "A2": [True, "marcado a mais"]}

    def test_concordancia_e_listas(self):
        from jasei.dom_medicao import comparar_marcas

        self.assertEqual(comparar_marcas(self.gold, self.teste, {}), {
            "concordancia": 1 / 3, "estrelas_gold": 2, "perdidas": ["A3"],
            "a_mais": ["A2"], "pulados": ["A3"], "perdidas_seinfra": [],
        })

    def test_perdida_da_seinfra(self):
        from jasei.dom_medicao import comparar_marcas

        atos = {"A3": {"titulo": "Portaria nº 12/2026 - GEREST", "secao": ""}}
        self.assertEqual(comparar_marcas(self.gold, self.teste, atos)["perdidas_seinfra"], ["A3"])
        gold = {**self.gold, "A3": [True, "Publicou portaria da GERAAM."]}
        self.assertEqual(comparar_marcas(gold, self.teste, {})["perdidas_seinfra"], ["A3"])

    def test_gercon_homonima_da_saude_nao_conta(self):
        from jasei.dom_medicao import comparar_marcas, eh_seinfra

        self.assertFalse(eh_seinfra("Gerência de Contratos e Convênios (GERCON)/SMS"))
        self.assertFalse(eh_seinfra("Saúde · GERCON"))
        atos = {"A3": {"titulo": "Portaria GERCON/SMS"}}
        for negacao in ("não é a da SEINFRA", "não é da SEINFRA"):
            gold = {**self.gold, "A3": [True, f"GERCON da SMS, {negacao}."]}
            self.assertEqual(comparar_marcas(gold, self.teste, atos)["perdidas_seinfra"], [])
            self.assertTrue(eh_seinfra(f"{negacao}, mas cita a GEREST."))
        for unidade in ("seinfra", "infraestrutura Urbana", "Suposi", "dirppo", "gerest", "Gercon", "geraam"):
            with self.subTest(unidade=unidade):
                self.assertTrue(eh_seinfra(unidade))

    def test_expansao_parentetica_da_seinfra_negada_nao_conta_como_perda(self):
        from jasei.dom_medicao import comparar_marcas, eh_seinfra

        atos = {"A3": {"titulo": "Portaria GERCON/SMS."}}
        for mencao in ("SEINFRA (Secretaria Municipal de Infraestrutura Urbana)",
                       "Secretaria Municipal de Infraestrutura Urbana (SEINFRA)"):
            with self.subTest(mencao=mencao):
                anotacao = f"É da Saúde, não é da {mencao}."
                gold = {**self.gold, "A3": [True, anotacao]}
                self.assertEqual(comparar_marcas(gold, self.teste, atos)["perdidas_seinfra"], [])
                self.assertTrue(eh_seinfra(f"{anotacao} Em outro ato, cita a GEREST."))

    def test_negacao_de_destinatario_da_seinfra(self):
        from jasei.dom_medicao import eh_seinfra

        for negacao in ("não à SEINFRA", "e não à SEINFRA", "não é a da SEINFRA", "não é da SEINFRA"):
            with self.subTest(negacao=negacao):
                self.assertFalse(eh_seinfra(f"Portaria GERCON/SMS. A unidade pertence à Saúde {negacao}."))
                self.assertTrue(eh_seinfra(f"O ato é da Saúde {negacao}. O contrato cita a SEINFRA."))
                self.assertTrue(eh_seinfra(f"A GEREST é citada. O ato é da Saúde {negacao}."))

    def test_gercon_afirmativa_conta_mesmo_com_seinfra_negada(self):
        from jasei.dom_medicao import comparar_marcas, eh_seinfra

        anotacao = "A portaria foi encaminhada à GERCON para análise e não à SEINFRA."
        gold = {**self.gold, "A3": [True, anotacao]}
        self.assertEqual(comparar_marcas(gold, self.teste, {})["perdidas_seinfra"], ["A3"])
        self.assertTrue(eh_seinfra(anotacao.upper()))
        self.assertTrue(eh_seinfra("O ato não é da SEINFRA. A análise foi solicitada à GERCON."))
        self.assertFalse(eh_seinfra("A GERCON citada não é a da SEINFRA."))
        self.assertFalse(eh_seinfra("O ato foi encaminhado ao gabinete, não à GERCON e não à SEINFRA."))
        self.assertFalse(eh_seinfra("A portaria foi encaminhada à GERCON/SMS e não à SEINFRA."))

    def test_interlocutora_da_saude_nao_apaga_gercon(self):
        from jasei.dom_medicao import comparar_marcas, eh_seinfra

        for anotacao in ("A GERCON solicitou parecer. A Secretaria de Saúde enviou a resposta.",
                         "A GERCON solicitou parecer à Secretaria Municipal de Saúde.",
                         "A GERCON/SMS enviou a resposta. A GERCON solicitou parecer."):
            with self.subTest(anotacao=anotacao):
                gold = {**self.gold, "A3": [True, anotacao]}
                self.assertEqual(comparar_marcas(gold, self.teste, {})["perdidas_seinfra"], ["A3"])
        self.assertFalse(eh_seinfra("A GERCON da Secretaria Municipal de Saúde solicitou parecer."))
        self.assertFalse(eh_seinfra("A GERCON (SMS) solicitou parecer."))

    def test_gercon_da_saude_repetida_na_anotacao_nao_conta_como_perda_seinfra(self):
        from jasei.dom_medicao import comparar_marcas

        atos = {"A3": {"titulo": "Portaria GERCON/SMS", "secao": "Secretaria Municipal de Saúde"}}
        for complemento, esperadas in (
            ("", []),
            (" O extrato também cita a GEREST.", ["A3"]),
            (" A GERCON/SEINFRA é outra unidade citada.", ["A3"]),
        ):
            with self.subTest(complemento=complemento):
                gold = {**self.gold, "A3": [True, f"Extrato de contrato da GERCON.{complemento}"]}
                medida = comparar_marcas(gold, self.teste, atos)
                self.assertIn("A3", medida["perdidas"])
                self.assertEqual(medida["perdidas_seinfra"], esperadas)

    def test_gercon_da_saude_com_sigla_na_secao(self):
        from jasei.dom_medicao import comparar_marcas

        gold = {"A01": [True, "Extrato do contrato da GERCON."]}
        teste = {"A01": [False, "Extrato do contrato."]}
        for secao in ("Secretaria Municipal de Saúde", "Secretaria Municipal de Saúde (SMS)"):
            with self.subTest(secao=secao):
                atos = {"A01": {"titulo": "Portaria GERCON/SMS", "secao": secao}}
                medida = comparar_marcas(gold, teste, atos)
                self.assertEqual(medida["perdidas"], ["A01"])
                self.assertEqual(medida["perdidas_seinfra"], [])


class MedicaoTests(unittest.TestCase):
    def mock(self, alvo, nome, **opcoes):
        return self.enterContext(patch.object(alvo, nome, **opcoes))

    def test_roteador_separa_modelos_e_datas(self):
        self.mock(RO.US, "nivel_de", return_value="admin")
        self.mock(RO.US, "permitido", return_value=True)
        self.mock(RO.US, "precisa_aprovacao", return_value=False)
        self.mock(RO.US, "tem_ferramenta", return_value=False)
        self.mock(RO.MN, "garantir_teclado")
        self.mock(RO.MN, "cancelar_senha_assinatura")
        self.mock(RO.RT, "avisar_rotina_em_curso")
        self.mock(N, "marcar_ultima_msg")
        self.mock(N, "registrar")
        chamar = self.mock(N, "em_thread")
        chat = {"id": 1, "type": "private"}
        RO.tratar({"text": "/domteste sol neon 2026-11-20", "chat": chat})
        chamar.assert_called_once_with(D.dom_teste_modelos, ("sol", "neon"), [date(2026, 11, 20)])
        chamar.reset_mock()
        RO.tratar({"text": "/domteste haiku opus", "chat": chat})
        chamar.assert_called_once_with(D.dom_teste_modelos, ("haiku", "opus"))
        enviar = self.mock(N, "enviar")
        for token in ("2026-11-2", "2026-02-30", "ModeloX"):
            with self.subTest(token=token):
                chamar.reset_mock()
                enviar.reset_mock()
                RO.tratar({"text": f"/domteste opus 2026-11-20 {token}", "chat": chat})
                chamar.assert_not_called()
                enviar.assert_called_once_with(f"Argumento não reconhecido em /domteste: {token}", chat=1)

    def preparar_medicao(self, *, leitura_real=False):
        sem_ref, dia = date(2026, 11, 20), date(2026, 11, 27)
        pasta = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.mock(dm, "PASTA", new=pasta / "dom")
        self.mock(N, "BASE", new=pasta)
        self.mock(D, "modulo_dom", return_value=dm)
        self.mock(D, "DOM", new={"ativo": False, "parar": False, "atual": "", "fila": [], "trava": threading.Lock()})
        self.mock(D, "dom_palavras_todas", return_value=[])
        self.mock(N, "enviar")
        self.mock(N, "evento")
        anexo = self.mock(D.R, "enviar_pdf", return_value=True)
        ed = {"dia": dia.isoformat(), "num": 1, "letra": "A", "paginas": ["Texto do ato. " * 4],
              "atos": [{"titulo": "Portaria GEREST", "secao": "", "pag": 1}]}
        eds = [ed]
        self.mock(dm, "edicoes_locais", side_effect=lambda d: [{**ed, "dia": d.isoformat()}])
        ref = {"final": "Resumo antigo", "cobertura": {"faltam": []}, "linhas": {"A01": [True, "Anotação antiga"]}}
        if not leitura_real:
            self.mock(dm, "ler_leitura", side_effect=lambda eds, chave: ref if eds[0]["dia"] == dia.isoformat() else None)
        chave = dm.chave_leitura(eds, "padrao", [])
        dm.gravar_leitura(eds, chave, ref)
        return sem_ref, dia, anexo, dm.caminho_leitura(eds, chave)

    def test_dia_sem_referencia_e_modelo_sem_oferta(self):
        sem_ref, dia, anexo, leitura = self.preparar_medicao()
        original = leitura.read_bytes()
        self.mock(D.piloto, "no_piloto", return_value=True)

        def responder(instrucao, texto, *, modelo, acum, com_modelo):
            if modelo == "neon":
                return False, "Sem oferta autorizada para o modelo neon."
            return True, "A01 | · | Anotação nova\nFIM DA PARTE 1/1", "opus"

        rodar = self.mock(D, "dom_claude", side_effect=responder)
        D.dom_teste_modelos(("neon", "opus"), [sem_ref, dia])
        self.assertEqual([req.kwargs["modelo"] for req in rodar.call_args_list], ["neon", "opus"])
        relatorio, = dm.PASTA.joinpath("_medicao").glob("*.md")
        self.assertRegex(relatorio.name, r"^\d{4}-\d{2}-\d{2}_\d{4}\.md$")
        anexo.assert_called_once_with(N.CHAT_ID, relatorio, "📊 Medição de modelos do Diário Oficial")
        texto = relatorio.read_text(encoding="utf-8")
        for trecho in (f"{sem_ref}: sem leitura do Opus", "neon: não terminou (Sem oferta",
                       "## opus", "| Total de edições: 1 | Média: 0.0%", f"{dia} · A01 · Portaria GEREST",
                       "★ → ·", "Anotação antiga", "Anotação nova"):
            self.assertIn(trecho, texto)
        leitura_opus = leitura.parent.parent / "leituras_teste" / f"{leitura.stem}_opus.json"
        gravada = json.loads(leitura_opus.read_text())
        self.assertEqual(gravada["linhas"]["A01"], [False, "Anotação nova"])
        self.assertEqual(gravada["modelo"], "opus")
        self.assertEqual(leitura.read_bytes(), original)

    def test_autoria_da_referencia_delimita_a_media(self):
        _, _, _, leitura = self.preparar_medicao()
        ref = json.loads(leitura.read_bytes())
        referencias = {
            "2026-11-04": ref, "2026-11-05": ref, "2026-12-08": ref, "2026-12-09": ref,
            "2026-11-06": {**ref, "modelo": "sonnet"},
            "2026-11-07": {**ref, "modelo": ["opus", "sonnet"]},
            "2026-12-10": {**ref, "modelo": "claude-opus-4-8"},
            "2026-11-27": {**ref, "modelo": ["claude-opus-4-8", "opus"]},
            "2026-11-28": {**ref, "modelo": ["claude-opus-4-8", "sonnet"]},
        }
        dm.ler_leitura.side_effect = lambda eds, chave: referencias[eds[0]["dia"]]
        rodar = self.mock(D, "dom_claude", return_value=(True, "A01 | · | Anotação nova\nFIM DA PARTE 1/1"))
        D.dom_teste_modelos(("haiku",), [date.fromisoformat(dia) for dia in referencias])
        self.assertEqual(rodar.call_count, 4)
        relatorio, = dm.PASTA.joinpath("_medicao").glob("*.md")
        texto = relatorio.read_text(encoding="utf-8")
        for dia in ("2026-11-04", "2026-12-09"):
            self.assertIn(f"{dia}: autoria indeterminada", texto)
        self.assertIn("| Total de edições: 4 | Média: 0.0%", texto)
        self.assertIn("| 2026-11-27 |", texto)
        self.assertNotIn("| 2026-11-06 |", texto)
        self.assertNotIn("| 2026-11-07 |", texto)
        self.assertNotIn("| 2026-11-28 |", texto)

    def test_nova_medicao_preserva_resumo_e_relatorio_pendentes(self):
        _, dia, anexo, _ = self.preparar_medicao()
        self.mock(D, "datetime").now.return_value = datetime(2026, 11, 27, 10, 30)
        self.mock(D.Q, "pct_semana", return_value="0% da semana")
        self.mock(D, "dom_claude", side_effect=[
            (True, "A01 | ★ | Primeira anotação\nFIM DA PARTE 1/1", "haiku"), (True, "Primeiro resumo", "haiku"),
            (True, "A01 | · | Segunda anotação\nFIM DA PARTE 1/1", "haiku"),
        ])
        anexo.side_effect = [False, True, False, True, True, False]

        D.dom_teste_modelos()
        aviso = N.enviar.call_args.args[0]
        relatorio, primeiro_resumo = [Path(linha.removeprefix("• ")) for linha in aviso.splitlines()[1:]]
        conteudo = relatorio.read_bytes()
        self.assertIn(b"100.0%", conteudo)
        self.assertEqual(primeiro_resumo.read_text(encoding="utf-8"), "Primeiro resumo")

        D.dom_teste_modelos()
        segundo_resumo = Path(N.enviar.call_args.args[0].splitlines()[1].removeprefix("• "))
        self.assertEqual(relatorio.read_bytes(), conteudo)
        self.assertEqual(primeiro_resumo.read_text(encoding="utf-8"), "Primeiro resumo")
        self.assertEqual(segundo_resumo.read_text(encoding="utf-8"), "NADA_RELEVANTE")
        self.assertNotEqual(primeiro_resumo, segundo_resumo)

    def test_busca_recente_pula_recusa_curta_e_usa_a_edicao_anterior(self):
        _, dia, anexo, leitura = self.preparar_medicao(leitura_real=True)
        recente = date(2026, 11, 28)
        self.mock(D, "datetime").now.return_value = datetime(2026, 11, 28, 10, 30)
        self.mock(D.Q, "pct_semana", return_value="0% da semana")
        ref = {**json.loads(leitura.read_bytes()), "modelo": "opus"}
        eds = dm.edicoes_locais(recente)
        chave = dm.chave_leitura(eds, "padrao", [])
        rodar = self.mock(D, "dom_claude", return_value=(True, "A01 | · | Portaria\nFIM DA PARTE 1/1", "haiku"))
        for recusa in ("Não recebi as anotações para escrever o resumo.",
                       "Não recebi o arquivo com as anotações.", "As anotações não foram fornecidas.",
                       "O arquivo com as anotações não foi enviado."):
            with self.subTest(recusa=recusa):
                rodar.reset_mock()
                anexo.reset_mock()
                dm.gravar_leitura(eds, chave, {**ref, "final": recusa})
                D.dom_teste_modelos()
                rodar.assert_called_once()
                relatorio, referencia, _ = [envio.args[1] for envio in anexo.call_args_list]
                self.assertEqual(referencia.parent.parent, dm.pasta_do_dia(dia))
                self.assertEqual(referencia.read_text(encoding="utf-8"), ref["final"])
                self.assertIn("2026-11-28: resumo guardado inválido", relatorio.read_text(encoding="utf-8"))

    def test_busca_recente_pula_resumo_sem_insumo_e_usa_a_edicao_anterior(self):
        _, dia, anexo, leitura = self.preparar_medicao(leitura_real=True)
        recente = date(2026, 11, 28)
        self.mock(D, "datetime").now.return_value = datetime(2026, 11, 28, 10, 30)
        self.mock(D.Q, "pct_semana", return_value="0% da semana")
        ref = {**json.loads(leitura.read_bytes()), "modelo": "opus"}
        edicoes = dm.edicoes_locais.side_effect
        dm.edicoes_locais.side_effect = lambda data: edicoes(data) if data in (dia, recente) else []
        eds = dm.edicoes_locais(recente)
        chave = dm.chave_leitura(eds, "padrao", [])
        self.mock(D, "dom_claude", return_value=(True, "A01 | · | Portaria\nFIM DA PARTE 1/1", "haiku"))
        for recusa in ("O arquivo de anotações não foi enviado.", "As anotações não foram anexadas.",
                       "O texto não foi recebido.", "O arquivo não está disponível.", "Texto não disponível.",
                       "Ausência do texto das anotações."):
            with self.subTest(recusa=recusa):
                anexo.reset_mock()
                dm.gravar_leitura(eds, chave, {**ref, "final": recusa})
                D.dom_teste_modelos()
                relatorio, referencia, _ = [envio.args[1] for envio in anexo.call_args_list]
                self.assertEqual(referencia.parent.parent, dm.pasta_do_dia(dia))
                self.assertEqual(referencia.read_text(encoding="utf-8"), ref["final"])
                self.assertIn("2026-11-28: resumo guardado inválido", relatorio.read_text(encoding="utf-8"))

    def test_releitura_operacional_preserva_referencia_do_opus(self):
        _, dia, _, leitura = self.preparar_medicao(leitura_real=True)
        eds = dm.edicoes_locais(dia)
        chave = dm.chave_leitura(eds, "padrao", [])
        ref = {**json.loads(leitura.read_bytes()), "modelo": "opus", "final": "Portaria da GEREST (pág. 1)."}
        dm.gravar_leitura(eds, chave, ref)
        original = leitura.read_bytes()
        rodar = self.mock(D, "dom_claude", side_effect=[
            (False, "cota"),
            (True, "A01 | · | Portaria\nFIM DA PARTE 1/1", "sonnet"),
            (True, "A01 | · | Portaria\nFIM DA PARTE 1/1", "haiku"),
        ])
        parcial = dm.ler_completo(eds, "padrao", [], rodar)
        self.assertFalse(parcial["ok"])
        self.assertEqual(parcial["parou"], "cota")
        self.assertNotEqual(parcial["chave"], chave)
        self.assertEqual(leitura.read_bytes(), original)
        self.assertNotIn("final", dm.ler_leitura(eds, parcial["chave"]))
        completa = dm.ler_completo(eds, "padrao", [], rodar)
        self.assertTrue(completa["ok"])
        self.assertEqual(completa["chave"], parcial["chave"])
        self.assertEqual(leitura.read_bytes(), original)
        D.dom_teste_modelos(("haiku",), [dia])
        self.assertEqual(rodar.call_count, 3)
        relatorio, = dm.PASTA.joinpath("_medicao").glob("*.md")
        self.assertIn("1 ★ perdidas", N.enviar.call_args.args[0])
        self.assertIn("| Total de edições: 1 | Média: 0.0%", relatorio.read_text(encoding="utf-8"))

    def test_medicao_usa_opus_operacional_quando_falta_referencia_legada_valida(self):
        _, dia, anexo, leitura = self.preparar_medicao(leitura_real=True)
        self.mock(D, "datetime").now.return_value = datetime(2026, 11, 27, 10, 30)
        self.mock(D.Q, "pct_semana", return_value="0% da semana")
        eds = dm.edicoes_locais(dia)
        leitura.write_text(json.dumps({"final": "Não consigo ler o arquivo."}), encoding="utf-8")
        resumo = "Portaria do GEREST (pág. 1)."
        rodar = self.mock(D, "dom_claude", side_effect=[
            (True, "A01 | ★ | Portaria\nFIM DA PARTE 1/1", "opus"), (True, resumo, "opus"),
            (True, "A01 | · | Portaria\nFIM DA PARTE 1/1", "haiku"),
        ])
        self.assertTrue(dm.ler_completo(eds, "padrao", [], rodar)["ok"])
        D.dom_teste_modelos()
        self.assertEqual(rodar.call_count, 3)
        self.assertEqual(anexo.call_args_list[1].args[1].read_text(encoding="utf-8"), resumo)

    def test_avisa_por_arquivo_pendente_e_mantem_anexos_para_reenvio(self):
        _, _, anexo, _ = self.preparar_medicao()
        self.mock(D, "datetime").now.return_value = datetime(2026, 11, 27, 10, 30)
        self.mock(D.Q, "pct_semana", return_value="0% da semana")
        self.mock(D, "dom_claude", return_value=(True, "A01 | · | Anotação nova\nFIM DA PARTE 1/1", "haiku"))
        anexo.side_effect = [False, False, True]

        D.dom_teste_modelos()

        relatorio, referencia, resumo = [envio.args[1] for envio in anexo.call_args_list]
        self.assertIn("# Medição de modelos", relatorio.read_text(encoding="utf-8"))
        self.assertEqual(referencia.read_text(encoding="utf-8"), "Resumo antigo")
        self.assertTrue(resumo.is_file())
        aviso = N.enviar.call_args
        self.assertEqual(aviso.kwargs["chat"], N.CHAT_ID)
        self.assertIn("pendente", aviso.args[0])
        self.assertIn(relatorio.name, aviso.args[0])
        self.assertIn(referencia.name, aviso.args[0])
        self.assertNotIn(resumo.name, aviso.args[0])

    def test_leitura_nova_grava_modelo_da_oferta_e_adapta_o_transporte(self):
        _, dia, _, leitura = self.preparar_medicao()
        self.mock(D.piloto, "no_piloto", return_value=True)
        oferta = {"ok": True, "fabricante": "google", "conta": "agy", "id_cli": "Gemini 4 Neon (High)"}
        self.mock(D.piloto, "chamada", return_value=nullcontext(oferta))
        executar = self.mock(D.AG, "executar_tarefa", side_effect=[
            ("A01 | ★ | Anotação nova\nFIM DA PARTE 1/1", {}), ("Resumo novo", {}),
        ])
        arq = leitura.parent.parent / "leituras_teste" / "nova.json"
        eds = dm.edicoes_locais(dia)
        resultado = dm.ler_completo(eds, "padrao", [], partial(D.dom_claude, chat=0, com_modelo=True),
                                    arq=arq, transporte_dinamico=True)
        self.assertTrue(resultado["ok"])
        self.assertEqual(json.loads(arq.read_bytes())["modelo"], oferta["id_cli"])
        self.assertEqual(executar.call_count, 2)
        for chamada in executar.call_args_list:
            instrucao = chamada.args[3]
            self.assertIn("O texto COMPLETO desta parte está no arquivo diario.txt: leia só esse arquivo, do começo ao "
                          "fim, com cat; não leia nenhum outro arquivo nem pesquise na web.", instrucao)
            self.assertNotIn("entrada padrão", instrucao.lower())
            self.assertNotIn("não use ferramentas", instrucao.lower())

    def test_sem_datas_usa_edicao_mais_recente_com_referencia_completa(self):
        _, dia, anexo, leitura = self.preparar_medicao()
        relogio = self.mock(D, "datetime")
        relogio.now.return_value = datetime(2026, 11, 28, 10, 30)
        ref = json.loads(leitura.read_bytes())
        edicao = dm.edicoes_locais.side_effect

        def edicoes(d):
            ed, = edicao(d)
            ed["atos"] = ed["atos"] * 19
            return [ed]

        dm.edicoes_locais.side_effect = edicoes
        ref["linhas"] = {f"A{i:02d}": [i <= 10, f"Anotação antiga {i:02d}"] for i in range(1, 20)}
        dm.ler_leitura.side_effect = [{"final": "Sem atos anotados", "linhas": {}}, ref]
        self.mock(D.piloto, "no_piloto", return_value=False)
        self.mock(D.Q, "pct_semana", return_value="0% da semana")
        resposta = "\n".join(f"A{i:02d} | {'★' if i == 1 or i > 10 else '·'} | Anotação nova {i:02d}"
                             for i in range(1, 20))
        rodar = self.mock(D, "dom_claude", side_effect=[
            (True, resposta + "\nFIM DA PARTE 1/1", "haiku"), (True, "Resumo novo", "haiku"),
        ])
        D.dom_teste_modelos()
        self.assertEqual(dm.edicoes_locais.call_args_list, [call(date(2026, 11, 28)), call(dia)])
        self.assertEqual([chamada.kwargs["modelo"] for chamada in rodar.call_args_list], ["haiku", "haiku"])
        self.assertEqual([envio.args[1].name for envio in anexo.call_args_list],
                         ["2026-11-28_1030.md", "resumo_referencia.md", "resumo_haiku.md"])
        mensagem = N.enviar.call_args.args[0]
        for trecho in ("★ em comum: 1", "só no Opus: 9", "só no Haiku: 9",
                       "− perdeu: Anotação antiga 02", "+ a mais: Anotação nova 11"):
            self.assertIn(trecho, mensagem)
        self.assertEqual(mensagem.count("− perdeu: "), 8)
        self.assertEqual(mensagem.count("+ a mais: "), 8)

    def test_sem_datas_pula_autoria_nao_opus_e_resumo_de_recusa(self):
        _, dia, anexo, leitura = self.preparar_medicao()
        self.mock(D, "datetime").now.return_value = datetime(2026, 11, 29, 10, 30)
        self.mock(D.Q, "pct_semana", return_value="0% da semana")
        ref = json.loads(leitura.read_bytes())
        dm.ler_leitura.side_effect = [
            {**ref, "modelo": "sonnet"},
            {**ref, "final": "Não consigo ler o arquivo."},
            {**ref, "final": "Não foi possível encontrar o contrato. Só saiu o extrato (pág. 1)."},
        ]
        rodar = self.mock(D, "dom_claude", return_value=(True, "A01 | · | Ato novo\nFIM DA PARTE 1/1", "haiku"))

        D.dom_teste_modelos()

        self.assertEqual(dm.edicoes_locais.call_args_list, [call(date(2026, 11, 29)), call(date(2026, 11, 28)), call(dia)])
        rodar.assert_called_once()
        self.assertEqual(anexo.call_args_list[1].args[1].read_text(encoding="utf-8"),
                         "Não foi possível encontrar o contrato. Só saiu o extrato (pág. 1).")
        mensagem = N.enviar.call_args.args[0]
        self.assertIn("2026-11-29: leitura guardada com Sonnet", mensagem)
        self.assertIn("2026-11-28: resumo guardado inválido", mensagem)

    def test_data_explicita_com_recusa_fica_fora_da_medicao(self):
        _, dia, anexo, leitura = self.preparar_medicao()
        ref = json.loads(leitura.read_bytes())
        dm.ler_leitura.side_effect = None
        dm.ler_leitura.return_value = {**ref, "final": "Não consigo ler o arquivo."}
        rodar = self.mock(D, "dom_claude")

        D.dom_teste_modelos(dias=[dia])

        rodar.assert_not_called()
        anexo.assert_called_once()
        self.assertIn(f"{dia}: resumo guardado inválido", N.enviar.call_args.args[0])

    def test_filtro_de_resumo_historico_respeita_pagina_e_limite_de_tamanho(self):
        recusa = "Não consigo ler o arquivo"
        texto = recusa + " " + "x" * (79 - len(recusa) - 1)
        self.assertFalse(dm.resumo_referencia_valido(texto))
        self.assertTrue(dm.resumo_referencia_valido(texto + "."))
        self.assertTrue(dm.resumo_referencia_valido(recusa + " (pág. 1)."))
        self.assertTrue(dm.resumo_referencia_valido("NADA_RELEVANTE"))

    def test_piloto_desligado_nao_chama_ia_para_sol_ou_neon(self):
        _, dia, _, _ = self.preparar_medicao()
        self.mock(D.piloto, "no_piloto", return_value=False)
        legado = self.mock(D, "_dom_claude")
        rodar = self.mock(D, "dom_claude")
        D.dom_teste_modelos(("sol", "neon"), [dia])
        legado.assert_not_called()
        rodar.assert_not_called()
        self.assertEqual(D.piloto.no_piloto.call_args, call("dom"))
        relatorio, = dm.PASTA.joinpath("_medicao").glob("*.md")
        for modelo in ("sol", "neon"):
            self.assertIn(f"{modelo}: não terminou (piloto desligado para o Diário)",
                          relatorio.read_text(encoding="utf-8"))
