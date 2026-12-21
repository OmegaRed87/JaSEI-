"""Painel do gestor, camada 3: números de uma unidade (sei_painel_dados.unidade)."""
import json
import os
import tempfile
import threading
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import sei_afastamentos
import sei_painel_dados as PD
import sei_resumo
import sei_unidades as U
from tests.dados_analise import cartao

AGORA = datetime(2026, 11, 16, 12, 0)
# 6 processos: 1 de prioridade alta, 1 com prazo vencido, 1 atribuído, 1 em etapa interna (assinatura), 2 comuns
PROCS = ["26.18.000000001-1", "26.18.000000002-2", "26.18.000000003-3", "26.18.000000004-4",
         "26.18.000000005-5", "26.18.000000006-6"]


def digitos(n):
    return "".join(c for c in n if c.isdigit())


def gravar(arq, dado):
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(dado, ensure_ascii=False), encoding="utf-8")


class PainelDadosTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.patches = [patch.object(U, "BASE", self.base),
                        patch.object(sei_afastamentos, "ARQ", self.base / "estado" / "_afastamentos.json")]
        for p in self.patches:
            p.start()
        self.montar(self.base)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def montar(self, raiz, dias=("2026-11-13", "2026-11-14")):
        for dia in dias:
            gravar(raiz / "caixa" / dia / "_novidades.json", {"na_caixa": 6 if dia == dias[-1] else 5})
            (raiz / "caixa" / dia / "_indice.tsv").write_text("Processo\n", encoding="utf-8")
        ultimo = raiz / "caixa" / dias[-1]
        for i, num in enumerate(PROCS):
            reg = {"numero": num, "em_caixa": True, "especificacao": f"Assunto {i}", "data_chegada": "01/11/2026",
                   "houve_andamento": False}
            if i == 2:
                reg["atribuido_a"] = "Bruno Araújo (m1526723)"
                reg["atribuicao"] = {"atribuido_a": "Bruno Araújo (m1526723)"}
            gravar(ultimo / num / "dados.json", reg)
            gravar(ultimo / num / "analise.json",
                   cartao(classificacao="x", prioridade="alta" if i == 0 else "baixa",
                          prioridade_motivo="cobranca" if i == 0 else "normal"))
        gravar(raiz / "estado" / "_prazos.json", {digitos(PROCS[1]): {"data": "2026-11-10", "motivo": "ofício"}})
        gravar(raiz / "estado" / "_gestao.json", {
            digitos(PROCS[3]): {"etapa": "assinatura", "etapa_desde": "2026-11-10T12:00:00", "responsavel": "Carla Dias",
                                "historico": []},
            digitos(PROCS[2]): {"etapa": "analise", "etapa_desde": "2026-11-06T12:00:00", "responsavel": "Bruno Araújo",
                                "historico": [{"campo": "etapa", "para": "triagem", "em": "2026-11-01T12:00:00"},
                                              {"campo": "etapa", "para": "analise", "em": "2026-11-03T12:00:00"}]}})

    def test_api_com_restrito_atrasado_e_prioritario_por_sessao(self):
        import sei_painel as web
        import sei_painel_acesso as acesso

        U.raiz("GERCON")
        dia = self.base / "caixa" / "2026-11-14"
        (dia / "_indice.tsv").write_text("Processo\tLidos\n" + "".join(f"{n}\t1\n" for n in PROCS), encoding="utf-8")
        for numero, sigla in ((PROCS[0], "GERCON"), (PROCS[1], "GEREST")):
            antigo = U.raiz(sigla) / "caixa" / "2026-11-13" / numero / "dados.json"
            gravar(antigo, {"numero": numero, "unidade": f"SEINFRA/{sigla}",
                           "em_caixa": True, "acesso_restrito": True, "andamentos": []})
        h = web.Atendente.__new__(web.Atendente)
        h.path = "/painel/api/unidade?sigla=GEREST"
        h._ip = lambda: "127.0.0.1"
        h._token = lambda: "teste"
        casos = [
            ({"nivel": "admin"}, [PROCS[0]], [PROCS[1]], 6, True),
            ({"nivel": "gerente", "lotacao": "GEREST"}, [], [PROCS[1]], 5, False),
            ({"nivel": "diretor", "lotacao": "DIRPPO"}, [PROCS[0]], [PROCS[1]], 6, False),
            ({"convidado": "secretario"}, [], [], 4, False),
        ]
        with patch.object(web.A, "registrar_acesso"):
            for pessoa, prioridades, atrasados, total, pessoas in casos:
                perm = acesso.permissoes(pessoa)
                with (self.subTest(pessoa=pessoa), patch.object(web.A, "sessao", return_value={"quem": "teste", "permissoes": perm}),
                      patch.object(h, "_responder") as resposta,
                      patch.object(PD, "datetime", wraps=datetime) as dt):
                    dt.now.return_value = AGORA
                    dt.combine.side_effect = datetime.combine
                    h.do_GET()
                    codigo, dados = resposta.call_args.args
                    self.assertEqual(codigo, 200)
                    self.assertEqual([x["processo"] for x in dados["prioritarios"]], prioridades)
                    self.assertEqual([x["processo"] for x in dados["atrasados"]], atrasados)
                    self.assertEqual(dados["caixa"], total)
                    self.assertEqual("por_servidor" in dados, pessoas)
                    if not prioridades:
                        self.assertNotIn("Assunto 0", json.dumps(dados))

    def test_agregados_e_serie_usam_so_o_recorte(self):
        from sei_visibilidade import filtro_caixas

        dia = self.base / "caixa" / "2026-11-14"
        (dia / "_indice.tsv").write_text("Processo\tLidos\n" + "".join(f"{n}\t1\n" for n in PROCS), encoding="utf-8")
        gravar(U.raiz("GERCON") / "caixa" / "2026-11-13" / PROCS[0] / "dados.json",
               {"numero": PROCS[0], "acesso_restrito": True, "unidade": "SEINFRA/GERCON"})
        filtro = filtro_caixas(["GEREST"])
        unidade = PD.unidade("GEREST", False, AGORA, pode_ver=filtro)
        comparativo = PD.comparativo(["GEREST"], AGORA, pode_ver=filtro)
        geral = PD.geral(AGORA, pode_ver=filtro)
        self.assertEqual(unidade["serie"][-1], ["2026-11-14", 5])
        self.assertEqual(comparativo["unidades"][0]["caixa"], 5)
        self.assertEqual(geral["documentos_lidos"], 5)
        self.assertEqual(geral["prioridade_alta"], 0)

    def test_totais_e_grupos_iguais_ao_painel_do_robo(self):
        r = PD.unidade("GEREST", True, AGORA)
        with U.usar("GEREST"):
            _, grupos = sei_resumo.painel()
            todas = sei_resumo.processos_na_caixa()
            _, por_etapa, carga = sei_resumo.gargalos(AGORA)
        self.assertEqual(r["sigla"], "GEREST")
        self.assertEqual(r["caixa"], len(todas))
        self.assertEqual(r["caixa"], 6)
        self.assertEqual(r["grupos"], [{"rotulo": rot, "quantidade": n} for _, rot, n in grupos])
        self.assertEqual([(g["etapa"], g["quantidade"]) for g in r["gargalos"]], [(k, n) for k, _, n in por_etapa])
        self.assertEqual([(s["nome"], s["em_carga"]) for s in r["por_servidor"] if s["em_carga"]], carga)

    def test_gargalo_dias_medios_sao_os_do_robo(self):
        r = PD.unidade("GEREST", True, AGORA)
        g = {x["etapa"]: x for x in r["gargalos"]}
        self.assertEqual(g["assinatura"]["dias_medios"], 6)      # 10/11 -> 16/11
        self.assertEqual(g["analise"]["dias_medios"], 10)        # 06/11 -> 16/11
        self.assertEqual(g["analise"]["quantidade"], 5)          # 4 automáticas (sem data) + 1 definida

    def test_prioritarios_e_atrasados(self):
        r = PD.unidade("GEREST", True, AGORA)
        self.assertEqual([x["processo"] for x in r["prioritarios"]], [PROCS[0]])
        self.assertEqual([x["processo"] for x in r["atrasados"]], [PROCS[1]])
        item = r["atrasados"][0]
        self.assertEqual(set(item), {"processo", "especificacao", "dias_na_unidade", "prazo", "etapa", "responsavel"})
        self.assertEqual(item["especificacao"], "Assunto 1")
        self.assertIn("vencido", item["prazo"])
        self.assertIsInstance(item["dias_na_unidade"], int)
        ass = PD.unidade("GEREST", True, AGORA)["gargalos"]
        self.assertTrue(any(g["etapa"] == "assinatura" for g in ass))

    def test_sem_pessoas_remove_chaves(self):
        r = PD.unidade("GEREST", False, AGORA)
        self.assertNotIn("por_servidor", r)
        self.assertNotIn("afastamentos", r)
        self.assertNotIn("ofício", json.dumps(r, ensure_ascii=False))  # motivo do prazo é texto livre
        self.assertIn("vencido", r["atrasados"][0]["prazo"])
        for x in r["prioritarios"] + r["atrasados"]:
            self.assertNotIn("responsavel", x)
        self.assertNotIn("Bruno", json.dumps(r, ensure_ascii=False))
        self.assertNotIn("Carla", json.dumps(r, ensure_ascii=False))

    def test_com_pessoas_traz_responsavel_e_por_servidor(self):
        gravar(self.base / "estado" / "_prazos.json",
               {digitos(PROCS[3]): {"data": "2026-11-10", "motivo": ""}})
        r = PD.unidade("GEREST", True, AGORA)
        self.assertEqual(r["atrasados"][0]["responsavel"], "Carla Dias")
        self.assertIn({"nome": "Carla Dias", "saidas": 0, "em_carga": 1}, r["por_servidor"])

    def test_afastamentos_so_nome_e_periodo(self):
        gravar(self.base / "estado" / "_afastamentos.json", {"processos": {
            "a": {"numero": "26.1", "servidor": "Ana Lima", "tipo": "Férias", "periodos": [["2026-11-10", "2026-11-20"]],
                  "motivo": "doença na família"},
            "b": {"numero": "26.2", "servidor": "Rui Alves", "tipo": "Licença", "periodos": [["2026-12-01", "2026-12-05"]]},
            "c": {"numero": "26.3", "servidor": "Eva Cruz", "tipo": "Férias", "periodos": [["2027-03-01", "2027-03-30"]]},
            "d": {"numero": "26.4", "servidor": "Old Man", "tipo": "Férias", "periodos": [["2026-10-01", "2026-10-10"]]}}})
        for n in ("261", "262", "263", "264"):                  # processos desta unidade
            gravar(self.base / "estado" / f"{n}.json", {})
        r = PD.unidade("GEREST", True, AGORA)
        self.assertEqual(r["afastamentos"], [{"nome": "Ana Lima", "de": "2026-11-10", "ate": "2026-11-20"},
                                             {"nome": "Rui Alves", "de": "2026-12-01", "ate": "2026-12-05"}])
        self.assertNotIn("doença", json.dumps(r, ensure_ascii=False))

    def test_afastamento_de_processo_de_outra_unidade_nao_aparece(self):
        gravar(self.base / "estado" / "_afastamentos.json", {"processos": {
            "a": {"numero": "26.1", "servidor": "Ana Lima", "tipo": "Férias", "periodos": [["2026-11-10", "2026-11-20"]]},
            "b": {"numero": "26.9", "servidor": "De Fora", "tipo": "Férias", "periodos": [["2026-11-10", "2026-11-20"]]}}})
        gravar(self.base / "estado" / "261.json", {})
        r = PD.unidade("GEREST", True, AGORA)
        self.assertEqual([a["nome"] for a in r["afastamentos"]], ["Ana Lima"])

    def test_serie_e_dias_de_dados(self):
        r = PD.unidade("GEREST", False, AGORA)
        self.assertEqual(r["serie"], [["2026-11-13", 5], ["2026-11-14", 6]])
        self.assertEqual(r["dias_de_dados"], 2)

    def test_varredura_em_curso_usa_o_dia_anterior(self):
        gravar(self.base / "caixa" / "2026-11-15" / "_novidades.json", {"na_caixa": 1})   # sem _indice.tsv
        r = PD.unidade("GEREST", False, AGORA)
        self.assertEqual(r["caixa"], 6)
        self.assertNotEqual(r["lido_em"][:10], "2026-11-15")
        self.assertEqual(r["dias_de_dados"], 2)

    def test_lido_em_e_a_data_da_pasta_mais_nova_completa(self):
        self.assertEqual(PD.unidade("GEREST", False, AGORA)["lido_em"], "2026-11-14T00:00:00")

    def test_lido_em_usa_a_hora_do_indice_quando_e_do_dia(self):
        ts = datetime(2026, 11, 14, 9, 30).timestamp()
        os.utime(self.base / "caixa" / "2026-11-14" / "_indice.tsv", (ts, ts))
        self.assertEqual(PD.unidade("GEREST", False, AGORA)["lido_em"], "2026-11-14T09:30:00")

    def test_saidas_do_mes_por_servidor(self):
        gravar(self.base / "estado" / "26180000000099.json", {"numero": "26.18.000000099-9", "saida": {
            "data": "10/11/2026 10:00", "usuario": "ana", "usuario_nome": "Ana Lima", "acao": "Enviado"}})
        r = PD.unidade("GEREST", True, AGORA)
        nome = sei_resumo.nome_curto("Ana Lima")
        self.assertIn({"nome": nome, "saidas": 1, "em_carga": 0}, r["por_servidor"])

    def test_unidade_sem_coleta(self):
        self.assertEqual(PD.unidade("GERCON", True, AGORA), {"sigla": "GERCON", "nome": U.perfis()["GERCON"]["nome"],
                                                             "sem_leitura": True})

    def test_unidade_outra_le_a_propria_pasta(self):
        self.montar(self.base / "unidades" / "GERCON", dias=("2026-11-14",))
        r = PD.unidade("GERCON", False, AGORA)
        self.assertEqual(r["caixa"], 6)
        self.assertEqual(r["sigla"], "GERCON")
        self.assertEqual(r["nome"], U.perfis()["GERCON"]["nome"])

    def test_sigla_desconhecida(self):
        with self.assertRaises(ValueError):
            PD.unidade("XPTO", True, AGORA)

    def test_bloco_opcional_com_erro_vira_aviso(self):
        with patch.object(sei_afastamentos, "registros", side_effect=RuntimeError("quebrou")), \
             patch.object(PD, "_serie", side_effect=RuntimeError("quebrou")):
            r = PD.unidade("GEREST", True, AGORA)
        self.assertNotIn("afastamentos", r)
        self.assertNotIn("serie", r)
        self.assertEqual(r["caixa"], 6)
        self.assertEqual(len(r["avisos"]), 2)
        self.assertTrue(all(isinstance(a, str) for a in r["avisos"]))

    def test_sem_erro_nao_tem_avisos(self):
        self.assertNotIn("avisos", PD.unidade("GEREST", True, AGORA))

    def test_resultado_serializa_em_json(self):
        json.dumps(PD.unidade("GEREST", True, AGORA))

    def test_nao_grava_no_estado_nem_na_caixa(self):
        def foto():
            return {str(p): p.stat().st_mtime_ns for pasta in ("caixa", "estado") for p in (self.base / pasta).rglob("*")}
        antes = foto()
        PD.unidade("GEREST", True, AGORA)
        self.assertEqual(foto(), antes)

    def test_texto_do_gargalos_identifica_os_processos(self):
        """A apresentação identifica o assunto e preserva as informações de tempo por etapa."""
        with U.usar("GEREST"):
            texto, _, _ = sei_resumo.gargalos(AGORA)
        self.assertEqual(texto, ESPERADO_GARGALOS)


class ComparativoGeralTests(PainelDadosTests):
    """Camadas 1 e 2: comparativo, geral e a validade em memória."""

    def varrer(self):
        return json.dumps([PD.comparativo(list(U.perfis()), AGORA), PD.geral(AGORA)], ensure_ascii=False)

    def test_comparativo_sem_nome_nem_numero_de_processo(self):
        texto = self.varrer()
        for nome in ("Bruno", "Carla", "Araújo", "Dias", "ofício"):
            self.assertNotIn(nome, texto)
        for num in PROCS:
            self.assertNotIn(num, texto)
            self.assertNotIn(digitos(num), texto)

    def test_comparativo_numeros_e_ordem_dos_perfis(self):
        self.montar(self.base / "unidades" / "GERCON", dias=("2026-11-14",))
        r = PD.comparativo(list(U.perfis()), AGORA)
        self.assertEqual([u["sigla"] for u in r["unidades"]], list(U.perfis()))
        g = {u["sigla"]: u for u in r["unidades"]}["GEREST"]
        self.assertEqual((g["caixa"], g["prioridade_alta"], g["prazo_vencido"], g["dias_de_dados"]), (6, 1, 1, 2))
        self.assertEqual(g["nome"], U.perfis()["GEREST"]["nome"])
        self.assertEqual(g["lido_em"], PD.unidade("GEREST", False, AGORA)["lido_em"])
        with U.usar("GEREST"):                                   # _dias vem do relógio real: compara com a mesma fonte
            dias = [v["_dias"] for v in sei_resumo.processos_na_caixa()]
        # 2026-12-03: as faixas também pelo relógio real (com 6 fixos em "até 30", o teste quebrou 30 dias depois)
        self.assertEqual(g["parados"], {r: sum(1 for d in dias if a <= d <= b) for r, a, b in PD.FAIXAS})
        self.assertEqual(sum(g["parados"].values()), 6)
        esperado = set(dias)
        self.assertEqual(len(esperado), 1)
        self.assertEqual(g["dias_medianos_na_unidade"], esperado.pop())
        self.assertIn("entradas_semana", g)
        self.assertIn("saidas_semana", g)
        self.assertIn("não", r["aviso"])

    def test_comparativo_unidade_sem_leitura(self):
        u = {x["sigla"]: x for x in PD.comparativo(["GEREST", "GERCON"], AGORA)["unidades"]}["GERCON"]
        self.assertEqual(u, {"sigla": "GERCON", "nome": U.perfis()["GERCON"]["nome"], "sem_leitura": True})

    def test_geral_soma_as_unidades(self):
        self.montar(self.base / "unidades" / "GERCON", dias=("2026-11-14",))
        gravar(self.base / "estado" / "26180000000099.json", {"numero": "26.18.000000099-9", "saida": {
            "data": "10/11/2026 10:00", "usuario": "ana", "usuario_nome": "Ana Lima", "acao": "Enviado"}})
        (self.base / "minutas").mkdir()
        (self.base / "minutas" / "a.docx").write_text("x")
        g = PD.geral(AGORA)
        self.assertEqual(g["processos_acompanhados"], 12)
        self.assertEqual(g["prioridade_alta"], 2)
        self.assertEqual(g["analises_feitas"], 12)
        self.assertEqual(g["minutas_preparadas"], 1)
        self.assertEqual(g["documentos_lidos"], 0)
        self.assertEqual(g["saidas_mes"], 1)
        self.assertEqual(g["unidades"], 2)
        self.assertEqual(g["desde"], {"GEREST": "2026-11-13", "GERCON": "2026-11-14"})
        self.assertEqual(g["lido_em"], max(PD.unidade(s, False, AGORA)["lido_em"] for s in ("GEREST", "GERCON")))
        self.assertIn("dias_medianos_na_unidade", g)

    def test_analises_sem_pedido_ou_de_outra_unidade_nao_entram_no_total(self):
        raiz = self.base / "caixa" / "2026-11-14"
        gravar(raiz / PROCS[0] / "analise.json", cartao(pedido="  "))
        gravar(raiz / PROCS[1] / "analise.json", cartao(unidade="GERCON"))
        self.assertEqual(PD.geral(AGORA)["analises_feitas"], 4)

    def test_minutas_preservam_o_filtro_e_descontam_recibos_e_travas(self):
        raiz = self.base / "minutas"
        for nome in ("101_a.json", "202_b.docx", "licitacao/101_preparecer.json", "orcamento/202/anexo.pdf",
                     ".criacao/101_a.lock", ".criacao/101_a.json", ".101_a.tmp", "101_a.lock"):
            arq = raiz / nome
            arq.parent.mkdir(parents=True, exist_ok=True)
            arq.write_text("x")
        self.assertEqual(PD.geral(AGORA)["minutas_preparadas"], 4)
        self.assertEqual(PD._total_minutas(raiz, lambda n: n == "101"), 2)
        self.assertEqual(PD._total_minutas(raiz, lambda n: n == "202"), 2)

    def test_geral_le_a_coluna_lidos_do_indice(self):
        (self.base / "caixa" / "2026-11-14" / "_indice.tsv").write_text(
            "Processo\tLidos\n1\t3\n2\t4\n", encoding="utf-8")
        self.assertEqual(PD.geral(AGORA)["documentos_lidos"], 7)

    def test_em_cache_chama_uma_vez_dentro_da_validade(self):
        n = []
        f = lambda: n.append(1) or len(n)
        self.assertEqual(PD.em_cache("k1", f, 300, 1000.0), 1)
        self.assertEqual(PD.em_cache("k1", f, 300, 1299.0), 1)
        self.assertEqual(PD.em_cache("k1", f, 300, 1301.0), 2)

    def test_em_cache_descarta_chaves_vencidas(self):
        PD.em_cache("velha", lambda: 1, 300, 1000.0)
        PD.em_cache("nova", lambda: 2, 300, 2000.0)
        self.assertFalse([k for k in PD._CACHE if k.startswith("velha|")])

    def test_em_cache_nao_guarda_excecao(self):
        def quebra():
            raise RuntimeError("x")
        with self.assertRaises(RuntimeError):
            PD.em_cache("k2", quebra, 300, 1000.0)
        self.assertEqual(PD.em_cache("k2", lambda: 7, 300, 1001.0), 7)

    def test_em_cache_refaz_quando_o_indice_muda(self):
        n = []
        f = lambda: n.append(1) or len(n)
        PD.em_cache("k3", f, 300, 1000.0, siglas=["GEREST"])
        PD.em_cache("k3", f, 300, 1001.0, siglas=["GEREST"])
        self.assertEqual(len(n), 1)
        ts = datetime(2026, 11, 14, 11, 0).timestamp()
        os.utime(self.base / "caixa" / "2026-11-14" / "_indice.tsv", (ts, ts))
        PD.em_cache("k3", f, 300, 1002.0, siglas=["GEREST"])
        self.assertEqual(len(n), 2)

    def test_em_cache_com_threads(self):
        n = []
        ts = [threading.Thread(target=lambda: PD.em_cache("k4", lambda: n.append(1), 300, 5.0)) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(n), 1)


ESPERADO_GARGALOS = (
    '📊 <b>Gargalos da unidade</b> · controle interno (o SEI segue como fonte oficial)\n'
    '\n'
    '<b>Estoque por etapa</b> · quantidade · tempo médio parado na etapa\n'
    '🧠 Em análise técnica: <b>5</b> · 10 d (de 1 definidos) · <i>4 automáticas</i>\n'
    '✍️ Aguardando assinatura: <b>1</b> · 6 d (de 1 definidos)\n'
    '\n'
    '⏳ Tempo parado somado: <b>16 d aguardando a unidade</b> · 0 d aguardando terceiros (interessado ou outra unidade)\n'
    '\n'
    '<b>Tempo médio das etapas já encerradas</b>\n'
    '🔎 Em triagem: 2.0 d (1 passagem)\n'
    '\n'
    '<b>Carga por responsável</b> (ativos)\n'
    '👤 Bruno Araújo: <b>1</b>\n'
    '👤 Carla Dias: <b>1</b>\n'
    '👤 sem responsável interno: 4\n'
    '\n'
    '<b>Parados há mais tempo na unidade</b>\n\n'   # 2026-11-26.6: um bloco por processo, com divisor
    '<code>26.18.000000003-3</code>\n\n🗂️ x\n<b>Assunto 2</b>\n'
    '⏳ Parado há 10 dias\n🧠 Em análise técnica\n👤 Bruno Araújo\n'
    '\n┈┈┈┈┈┈┈┈┈┈┈┈\n\n'
    '<code>26.18.000000004-4</code>\n\n🗂️ x\n<b>Assunto 3</b>\n'
    '⏳ Parado há 6 dias\n✍️ Aguardando assinatura\n👤 Carla Dias'
)
