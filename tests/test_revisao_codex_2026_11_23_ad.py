"""Regressões da 35ª revisão do Já SEI!."""
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import sei_caixa
import sei_calculos
from jasei import analise as AN, rotinas as RT, sei_chrome as SC
from jasei.unidades import gercon as G


class TestRevisaoCodex20261123AD(unittest.TestCase):
    def test_a1_extracoes_dwg_no_pre_parecer(self):
        claude = Path(__file__).resolve().parents[1] / ".claude"
        comando = (claude / "commands/pre-parecer.md").read_text(encoding="utf-8")
        regra = (claude / "regras/desenhos_e_imagens.md").read_text(encoding="utf-8")
        for trecho in ("NNN_dwg.txt", "NNN_dwg_pN.png", "não verificada",
                       "indisponível: extração do DWG não disponível"):
            self.assertIn(trecho, comando)
        self.assertIn("pré-parecer", next(l for l in regra.splitlines() if "Nas demais, cite" in l))

    def test_b1_onde_nas_duas_situacoes(self):
        texto = G.texto_pre_parecer("Processo fictício", {"itens": [
            {"situacao": "falta", "exigencia": "Corrigir prazo", "onde": "<item 4>"},
            {"situacao": "conferir", "exigencia": "Corrigir prazo", "onde": "A & B"},
        ]})
        self.assertRegex(texto, r"❌ Corrigir prazo\n📍 &lt;item 4&gt;")
        self.assertRegex(texto, r"⚠️ Corrigir prazo\n📍 A &amp; B")

    def test_c1_k_declarado_e_recalculado(self):
        for declarado, comprimento in ((7.795, 46.192), (9, 20), (7, 20), (5.878, None)):
            with self.subTest(declarado=declarado, comprimento=comprimento):
                curva = {"pi": "PIV teste", "K_declarado": declarado}
                if comprimento is not None:
                    curva.update(L_m=comprimento, i1_pct=2, i2_pct=-3.33)
                resultado, _ = sei_calculos.conferir({"terraplenagem": {"vias": [
                    {"via": "Via de teste", "curvas_verticais": [curva]}]}})
                itens = [i for s in resultado["secoes"] for i in s["itens"] if "PIV teste" in i["ref"]]
                self.assertEqual([i["status"] for i in itens], ["VERIFICAR"])
                self.assertIn(sei_calculos.fmt(declarado, 3), itens[0]["texto"])
                self.assertIn("mínimo é 8", itens[0]["texto"])
                if comprimento is not None:
                    self.assertIn(sei_calculos.fmt(comprimento / 5.33, 3), itens[0]["texto"])

    def test_r26_1_so_publica_sugestoes_novas_validas_e_concluidas(self):
        valido = '{"itens_sugeridos": []}'
        for codigo, parar, novo in ((1, False, valido), (0, True, valido),
                                     (0, False, None), (0, False, '{"itens_sugeridos": {}}'),
                                     (0, False, '{"itens_sugeridos": [{}]}'),
                                     (0, False, valido)):
            with self.subTest(codigo=codigo, parar=parar, novo=novo), TemporaryDirectory() as tmp:
                alvo = Path(tmp) / "sugestoes.json"
                anterior = '{"itens_sugeridos": [], "resumo": "vigente"}'
                alvo.write_text(anterior, encoding="utf-8")

                def responder(*args, **kwargs):
                    if codigo or parar or novo is None:
                        raise ValueError("Falha simulada.")
                    return json.loads(novo)

                montagem = Mock()
                montagem.pedir_sugestoes.return_value = alvo
                montagem.validar_sugestoes.side_effect = lambda sug, _: sug
                with (patch.object(G, "_montagem", return_value=montagem),
                      patch.object(G, "_precos_por_regime", side_effect=lambda sug, _: sug),
                      patch.object(G.N, "Painel"),
                      patch.object(G.N, "tarefa_interrompida", return_value=parar),
                      patch.object(G.AN, "metadados_ia_avulsa", return_value={}),
                      AN.piloto.decisao_simulada(conta="agy", modelo="neon"),
                      patch.object(G, "_sugestoes_orcamento", side_effect=responder),
                      patch.dict(G.N.KILL, ativo=False)):
                    obtido = G.sugestoes_do_claude(Path(tmp), {})
                if codigo == 0 and not parar and novo == valido:
                    self.assertEqual(obtido, json.loads(valido))
                    self.assertEqual(json.loads(alvo.read_text(encoding="utf-8")), obtido)
                else:
                    self.assertEqual(obtido, {})
                    self.assertEqual(alvo.read_text(encoding="utf-8"), anterior)

    def test_r29_1_contatos_saem_do_zip(self):
        contatos = ("teste@example.invalid", "(00) 00000-0000", "000.000.000-00")
        titulo = "Título fictício " + " / ".join(contatos)
        with TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            evento = {"t": datetime.now().isoformat(), "tipo": "tarefa", "nome": "download de documento",
                      "ultimas": [f"baixando: {titulo}"]}
            (raiz / "eventos.jsonl").write_text(json.dumps(evento), encoding="utf-8")
            with (
                patch.multiple(RT.N, BASE=raiz, PASTA_LOGS=raiz, ARQ_ATIVIDADE=raiz / 'ausente'),
                patch.object(RT.subprocess, 'run', return_value=Mock(stdout=f'baixando: {titulo}')),
                patch.object(RT.Q, 'ler_cota', return_value={}),
                patch.object(RT.Q, 'linhas_tetos_por_conta', return_value=[]),
                ZipFile(RT.gerar_log_estudo()) as zip_log,
            ):
                journal = zip_log.read("journal_72h.txt").decode()
                exportado = json.loads(zip_log.read("eventos_7dias.jsonl"))["ultimas"][0]
        for texto in (journal, exportado):
            self.assertIn("Título fictício", texto)
            self.assertEqual(texto.count("[dado pessoal omitido]"), 3)
            for contato in contatos:
                self.assertNotIn(contato, texto)

    def test_r30_1_coleta_falha_oferece_nova_coleta(self):
        with (patch.object(SC.RD, "ler_minuta", return_value={"numero_sei": "123"}),
              patch.object(SC.N, "modulo_resumo", return_value=Mock(formatar_numero=lambda _: "Fictício")),
              patch.object(SC.N, "tarefa", Mock(ocupada=lambda: False, ocupar=lambda *_: True)),
              patch.object(SC.N, "Painel"), patch.object(SC.N, "enviar") as enviar,
              patch.object(SC.CM, "_filtrar", side_effect=lambda linhas: {"inline_keyboard": linhas}),
              patch.object(SC.DC, "sei_docs", return_value={}) as buscar,
              patch.object(SC, "coletar_processo", return_value=1)):
            SC.depois_de_criar("123", "teste")
        msg = enviar.call_args
        self.assertIn("Não consegui ler o processo no SEI", msg.args[0])
        acoes = [b["callback_data"] for linha in msg.kwargs["botoes"]["inline_keyboard"] for b in linha]
        self.assertIn("var:123", acoes)
        self.assertNotIn("ar:123", acoes)
        buscar.assert_not_called()

    def test_r32_1_coleta_no_mesmo_minuto_da_analise(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            base = pasta / "analise.json"
            base.write_text('{"analisado_em": "2026-11-24T10:00:05"}', encoding="utf-8")
            (pasta / "dados.json").write_text(
                '{"coletado_em": "2026-11-24T10:00:45", "documentos": [{"id": "2"}]}', encoding="utf-8")
            novos = sei_caixa.novidades_da_analise(base, [], [{"id": "2"}, {"id": "3"}])
        self.assertEqual(novos["ids_novos"], ["2", "3"])

    def test_r33_1_limites_geometricos_com_declividade_nula(self):
        resultado, _ = sei_calculos.conferir({"rede": [{
            "pv_mont": "PV1", "pv_jus": "PV2", "extensao": 160, "dn": 300,
            "cota_fundo_mont": 10, "cota_fundo_jus": 10,
        }]})
        pendencias = "\n".join(resultado["pendencias"])
        for trecho in ("Declividade nula ou negativa", "mínimo de 400 mm", "máximo de 150 m"):
            self.assertIn(trecho, pendencias)

    def test_r34_1_fila_sem_pendencias_preserva_inclusao_concorrente(self):
        with TemporaryDirectory() as tmp, patch.object(AN, "arq_fila_noite", return_value=Path(tmp) / "fila.json"):
            AN.guardar_para_a_noite(["já analisado"])

            def classificar(entradas, novas):
                AN.guardar_para_a_noite(["novo"])
                return {}, list(entradas)

            with (patch.object(AN, "_classificar_fila_da_noite", side_effect=classificar),
                  patch.object(AN, "_fila_noite_validada", side_effect=lambda n, _: n == "já analisado"),
                  patch.object(AN, "inscrever_triagens_antigas", return_value=[])):   # 04/12/2026: só a concorrência
                AN.analisar_fila_da_noite()
            self.assertEqual(set(AN.ler_fila_da_noite()), {"novo"})
