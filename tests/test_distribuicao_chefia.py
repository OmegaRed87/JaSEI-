"""Cobertura offline da distribuição da chefia e da planilha por caixa."""
import json
import io
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from openpyxl import load_workbook

import sei_planilha
import sei_preparar
import sei_resumo
import sei_unidades as U
from jasei import analise, distribuicao as D, menu, usuarios


MONICA = "m845264"
JOAO = "m688622"
MARC = "Devolução de Imóveis"
RESUMO = "Devolução do imóvel da Rua 10"
N1 = "26.18.000000001-1"
N2 = "26.18.000000002-2"
N3 = "26.18.000000003-3"
N4 = "26.18.000000004-4"
N5 = "26.18.000000005-5"


def gravar(arq, dado):
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(dado, ensure_ascii=False), encoding="utf-8")


def _por_paulo(p):
    return replace(p, atribuicoes=(("SEINFRA/GEREST", "m1042009", p.responsavel),))


class DistribuicaoTests(TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(U, "BASE", self.base))
        self.enterContext(U.usar("GERCON"))
        self.enterContext(patch.object(D.N, "CHAT_ID", 99))
        self.enterContext(patch.object(D.N, "chat_atual", return_value=99))
        self.enterContext(patch.object(D, "_SESSOES", {}))
        self.equipe, self.assuntos = U.equipe("GERCON")
        self.marcadores = U.marcadores("GERCON")

    def processo(self, numero=N1, **dados):
        hoje = datetime.now().date()
        pasta = U.raiz() / "caixa" / str(hoje - timedelta(days=2)) / numero.replace(".", "_")
        reg = {"numero": numero, "unidade": U.ativa(), "em_caixa": True, "marcadores": [], **dados}
        gravar(pasta / "dados.json", reg)
        gravar(pasta / "analise.json", {"pedido_curto": RESUMO, "marcador_sugerido": MARC})
        gravar(U.estado(pasta.name + ".json"), {"numero": numero, "pasta": str(pasta), "em_caixa": True})
        return pasta

    def revisao(self):
        processos = D.processos_da_caixa(99, self.marcadores)
        return D.Revisao("GERCON", list(processos.values()), self.marcadores, self.equipe, self.assuntos)

    def test_equipes_e_catalogos(self):
        self.assertEqual(len(self.marcadores), 12)
        self.assertEqual(set(self.marcadores), set(self.assuntos))
        self.assertEqual(len(self.equipe), 6)
        self.assertEqual(self.assuntos[MARC], [MONICA, JOAO])
        gerest, assuntos = U.equipe("GEREST")
        self.assertEqual(len(gerest), 21)   # + Renato (10/12)
        self.assertFalse(assuntos)
        self.assertFalse([p for p in gerest.values() if not p["usa_sei"]])   # 11/12: todos passam a usar o SEI
        lista = U.marcadores("GEREST")
        self.assertEqual(len(lista), 17)
        self.assertIn("DESCISÃO JUDICIAL", lista)
        fonte = Path("/home/gustavo/sei_coleta_arquivo/gestao_ia/chefia/marcadores_gerest.txt")
        if fonte.is_file():
            self.assertEqual(lista, fonte.read_text(encoding="utf-8").splitlines())

    def test_acesso_hierarquico_e_botao_no_menu_da_caixa(self):
        cadastro = {"usuarios": {
            "1": {"nivel": "servidor", "lotacao": "GERCON"},
            "2": {"nivel": "gerente", "lotacao": "GEREST", "extras": ["GERCON"]},
            "3": {"nivel": "gerente", "lotacao": "GERCON"},
            "4": {"nivel": "diretor", "lotacao": "DIRPPO"},
            "5": {"nivel": "diretor", "lotacao": "SUPOSI"},
            "6": {"nivel": "superintendente", "lotacao": "SUPOSI", "suspenso": True},
        }}
        with patch.object(usuarios, "ler_usuarios", return_value=cadastro):
            for chat, autorizado in ((1, False), (2, False), (3, True), (4, True), (5, True), (6, False), (99, True)):
                self.assertIs(usuarios.pode_distribuir(chat, "GERCON"), autorizado)
            self.assertFalse(usuarios.pode_distribuir(99, "DIRPPO"))
            for chat, texto_esperado in ((1, False), (2, False), (3, True)):
                with patch.object(D.N, "chat_atual", return_value=chat), patch.object(D.N, "editar") as editar:
                    self.assertIs(usuarios.permitido(usuarios.nivel_de(chat), comando="/distribuir"), texto_esperado)
                    self.assertIs(usuarios.permitido(usuarios.nivel_de(chat), botao="dca:abrir"), texto_esperado)
                    menu.mostrar_menu("caixa", 123)
                    teclado = editar.call_args.kwargs["botoes"]["inline_keyboard"]
                    self.assertEqual(any(b["callback_data"] == "dca:abrir" for linha in teclado for b in linha),
                                     texto_esperado)

    def test_plano_manual_cartao_e_confirmacao(self):
        self.processo()
        with patch.object(D.N, "editar") as editar, patch.object(D, "confirmar") as confirmar:
            D.abrir(123)
            revisao = D._SESSOES[99]

            def clique(acao):
                callback = next(b["callback_data"] for linha in editar.call_args.kwargs["botoes"]["inline_keyboard"]
                                for b in linha if b["callback_data"].endswith(":" + acao))
                D.tratar_botao(callback.removeprefix("dca:"), 123)

            clique("m:" + str(self.marcadores.index(MARC)))
            clique("s:0")
            clique("revisar")
            self.assertEqual(revisao.plano, [{"numero": N1, "marcador": MARC, "matricula": MONICA,
                                            "anotacao": f"{RESUMO}. Fila: Monica",
                                            "responsavel_nota": MONICA}])
            self.assertIn("1 atribuição", editar.call_args.args[1])
            confirmar.assert_not_called()
            clique("primeiro")
            confirmar.assert_called_once_with(revisao, 123, primeiro=True)

    def test_sugestoes_usam_menor_carga_e_preservam_campos_existentes(self):
        self.processo()
        self.processo(N2, marcadores=["Elaboração de Orçamento Civil"], anotacao="já existe")
        self.processo(N3, atribuido_a=MONICA)
        revisao = self.revisao()
        plano = D.sugerir_plano(revisao, {})
        self.assertEqual([i.get("matricula") for i in plano], [JOAO, "m1526618", None])
        self.assertEqual(plano[1], {"numero": N2, "matricula": "m1526618",
                                    "base_sugestao": {"marcadores": ["Elaboração de Orçamento Civil"],
                                                      "sugestao": MARC, "classificacao": "",
                                                      "processos_aprendizado": [N3]}})
        self.assertEqual(plano[2]["responsavel_nota"], MONICA)
        self.assertEqual(D.sugerir_plano(revisao, {D._chave_rodizio([MONICA, JOAO]): MONICA})[0]["matricula"], JOAO)

    def test_so_aprende_atribuicoes_confirmadas_do_administrador(self):
        self.processo()
        self.processo(N2)
        revisao = self.revisao()
        plano = D.sugerir_plano(revisao, {})
        atuais = {p.numero: p for p in revisao.processos}
        arq = U.estado("_distribuicao_aprendida.json")
        resultado = {"ok": False, "itens": [{"numero": N1, "atribuir": f"atribuído a {MONICA}"},
                                           {"numero": N2, "atribuir": "ERRO", "anotacao": "anotação gravada"}]}
        self.assertFalse(arq.exists())
        D.registrar_resultado(plano, atuais, resultado, 98, revisao)
        self.assertFalse(arq.exists())
        D.registrar_resultado(plano, atuais, resultado, 99, revisao)
        decisao, = sei_resumo.ler_json(arq)
        self.assertTrue(datetime.fromisoformat(decisao.pop("quando")))
        self.assertEqual(decisao, dict(numero=N1, sugerido=MONICA, escolhido=MONICA, origem="aprovado",
                                      motivo_sugestao="civil no pedido"))
        self.assertFalse(U.estado(arq.name, "GEREST").exists())
        D._guardar_decisoes("GERCON", [dict(decisao, numero=N2)] * 2000)
        salvas = sei_resumo.ler_json(arq)
        self.assertEqual(len(salvas), 2000)
        self.assertEqual(salvas[0]["numero"], N2)

    def test_correcao_pesa_dois_e_muda_proxima_sugestao(self):
        self.processo(marcadores=[MARC])
        revisao = self.revisao()
        revisao.plano = D.sugerir_plano(revisao, {})
        self.assertEqual(revisao.plano[0]["matricula"], MONICA)
        gerente = "m939021"
        D._SESSOES[99] = revisao
        with patch.object(D, "_responder") as responder:
            for acao in ("voltar", f"s:{list(self.equipe).index(gerente)}", "revisar"):
                D.tratar_botao(f"{revisao.token}:{revisao.versao}:{acao}", 123)
            self.assertIn("civil no pedido", responder.call_args.args[1])
        D.registrar_resultado(revisao.plano, {N1: revisao.processos[0]},
                              {"itens": [{"numero": N1, "atribuir": f"atribuído a {gerente}"}]}, 99, revisao)
        proximo = self.processo(N2, marcadores=[MARC])
        gravar(proximo / "analise.json", {"pedido_curto": "Prorrogar a devolução"})
        self.processo(N3, marcadores=[MARC], atribuido_a=JOAO)
        nova = self.revisao()
        nova.plano = D.sugerir_plano(nova, {})
        self.assertEqual(nova.plano[0]["matricula"], gerente)
        self.assertTrue(D.sugestao_vigente_no_disco(nova.plano[0]))
        with patch.object(D, "_responder") as responder:
            D.resumir(nova, 123)
        self.assertIn("Aprendi com 1 decisão sua (1 corrigida)", responder.call_args.args[1])
        self.assertIn("marcador " + MARC, responder.call_args.args[1])

    def test_mesmo_caso_revalida_responsavel_sem_atribuicao_do_paulo(self):
        with U.usar("GEREST"):
            equipe, assuntos = U.equipe("GEREST")
            pasta = self.processo()
            gravar(pasta / "analise.json", {"pedido_curto": "Projetar galeria", "classificacao": D._PEDE_PROJETO})
            outro = self.processo(N2, atribuido_a="m1526200")
            rel = [{"tipo": "mesmo caso", "processo": N3}, {"tipo": "mesmo caso", "processo": N2}]
            with patch.object(sei_resumo, "relacionados_auto", return_value=rel), patch.object(D, "mostrar"):
                D.abrir()
                revisao = D._SESSOES[99]
                item, = D.sugerir_plano(revisao, {})
                self.assertEqual(item["matricula"], "m1526200")
                self.assertTrue(D.sugestao_vigente_no_disco(item))
                self.assertIn(f"mesmo caso do {N2}, com ", revisao.sugestoes[N1][1])
                alvo = revisao.processos[0]
                _, motivo = D._destinos_com_motivo(equipe, assuntos, alvo, "", "GEREST", revisao.aprendida,
                                                    pode_citar=lambda _: False)
                self.assertNotIn(N2, motivo)
                for pedido in ("Vistoriar galeria", "Férias", "Projeto de incêndio"):
                    p = replace(alvo, pedido=pedido, classificacao="Manifestação técnica")
                    self.assertEqual(D.destinos(equipe, assuntos, p, aprendida=revisao.aprendida),
                                     D.destinos(equipe, assuntos, p))
                dados = sei_resumo.ler_json(outro / "dados.json")
                gravar(outro / "dados.json", {**dados, "atribuido_a": "m1219766"})
                self.assertFalse(D.sugestao_vigente_no_disco(item))
            for origem in ("aprovado", "corrigido"):
                gravar(U.estado("_distribuicao_aprendida.json"),
                       [dict(numero=N2, escolhido="m1526200", origem=origem)])
                exemplo = replace(alvo, numero=N2)
                base = D.BaseAprendida("GEREST", equipe, [exemplo])
                self.assertEqual(base.parecidos(alvo), ("Projetista · Drenagem", [N2]))

    def test_mesmo_caso_respeita_disciplina_gercon(self):
        self.processo()
        self.processo(N2, atribuido_a=JOAO)
        revisao = self.revisao()
        alvo = revisao.processos[0]
        base = revisao.base_aprendida()
        with patch.object(sei_resumo, "relacionados_auto", return_value=[{"tipo": "mesmo caso", "processo": N2}]):
            self.assertEqual(D.destinos(self.equipe, self.assuntos, alvo, aprendida=base), [JOAO])
            infra = replace(alvo, pedido="Orçamento para ponte")
            self.assertEqual(D.destinos(self.equipe, self.assuntos, infra, aprendida=base), ["m1526111", "m1526731"])

    def test_dirppo_nao_sugere_responsavel(self):
        self.processo()
        revisao = self.revisao()
        revisao.unidade = "DIRPPO"
        with U.usar("DIRPPO"), patch.object(D, "_responder") as responder:
            D.tratar_botao("abrir", 123)
            self.assertIn("diretor não os designa", responder.call_args.args[1])
            item, = D.sugerir_plano(revisao, {})
            self.assertNotIn("matricula", item)
            self.assertEqual(item["marcador"], MARC)

    def test_destinos_por_objeto_e_classificacao(self):
        base = D.Processo(N1, self.base, "", (), "", "", False, True)
        gerest, assuntos = U.equipe("GEREST")
        projeto = replace(base, classificacao="Elaboração de estudo, projeto ou termo de referência")
        drenagem = replace(projeto, pedido_completo="Elaborar estudo de galeria de águas pluviais")
        analise = replace(drenagem, classificacao="Manifestação técnica")
        pessoal = replace(base, marcadores=("RECURSOS HUMANOS",))
        revisao = D.Revisao("GEREST", [drenagem], [], gerest, assuntos, carga=Counter({"m1526200": 2}))
        self.assertNotIn("matricula", (D.sugerir_plano(revisao, {}) or [{}])[0])  # sem casos parecidos: manual
        # regra do dono 11/12: o que não pede projeto vai para os analistas; pessoal para o administrativo
        self.assertEqual(D.destinos(gerest, assuntos, analise, unidade="GEREST"), ["m1526723", "m1527932", "m1617192"])
        self.assertEqual(D.destinos(gerest, assuntos, pessoal, unidade="GEREST"), ["m1042009"])
        self.assertEqual(D.destinos(gerest, assuntos, projeto, unidade="GEREST"), [])
        # 12/12 (dono): bombeiros → arquitetas; processo que volta → quem já cuidou dele na unidade
        incendio = replace(analise, pedido="Localizar projeto de incêndio da Escola X")
        self.assertEqual(D.destinos(gerest, assuntos, incendio, unidade="GEREST"), ["m892220", "m842745", "m890669"])
        voltou = replace(analise, atribuicoes=(("SEINFRA/GEREST", "m1042009", "m1526200"),
                                               ("SEINFRA/GERCON", "m1", "m2")))
        self.assertEqual(D.destinos(gerest, assuntos, voltou, unidade="GEREST"), ["m1526200"])
        com_dono = replace(voltou, responsavel="m1527932")    # já atribuído: a regra do retorno não troca
        self.assertNotEqual(D.destinos(gerest, assuntos, com_dono, unidade="GEREST"), ["m1526200"])
        self.assertEqual(D.destinos(gerest, assuntos, replace(incendio, atribuicoes=voltou.atribuicoes),
                                    unidade="GEREST"), ["m1526200"])

        convenio = replace(base, marcadores=("Convênios",))
        for pedido, esperados in (
            ("Recuperar córrego", {"m1526111", "m1526731"}),
            ("Reforma do CMEI", {MONICA, JOAO, "m1526618"}),
            ("Prorrogar a vigência", set()),
        ):
            self.assertEqual(set(D.destinos(self.equipe, self.assuntos, replace(convenio, pedido=pedido))), esperados)
        licitacao = replace(convenio, marcadores=("Licitações SEINFRA",), pedido="Escola")
        self.assertEqual(D.destinos(self.equipe, self.assuntos, licitacao), ["m939021"])

    def test_abertura_conta_atribuicao_ja_marcada_na_caixa(self):
        self.processo()
        self.processo(N2, marcadores=[MARC], atribuido_a=MONICA)
        with patch.object(D, "mostrar"):
            D.abrir(123)
        revisao = D._SESSOES[99]
        self.assertEqual([p.numero for p in revisao.processos], [N1])
        self.assertEqual(D.sugerir_plano(revisao, {})[0]["matricula"], JOAO)

    def test_gercon_exige_objeto_e_prioriza_finalidade_administrativa(self):
        self.processo()
        base = self.revisao().processos[0]
        for pedido, marcador, esperados in (
            ("Avaliar o pedido anexo", "Elaboração de Orçamento Infra", []),
            ("Comprar material de expediente para a escola", "Convênios", ["m939021"]),
            ("Comprar material de limpeza para a escola", "Convênios", ["m939021"]),
            ("Adquirir materiais de expediente para a escola", "Convênios", ["m939021"]),
            ("Encaminhar expediente da escola", "Convênios", ["m939021"]),
            ("Elaborar orçamento de aquisição de materiais para pavimentação asfáltica",
             "Elaboração de Orçamento Infra", ["m1526111", "m1526731"]),
        ):
            with self.subTest(pedido=pedido):
                processo = replace(base, pedido=pedido, marcadores=(marcador,))
                self.assertEqual(D.destinos(self.equipe, self.assuntos, processo), esperados)

    def test_gerest_so_sugere_uma_disciplina_explicita_e_fundacao_tecnica(self):
        equipe, assuntos = U.equipe("GEREST")
        for pedido, especialidade in (
            ("Elaborar projetos arquitetônico e elétrico para a escola", ""),
            ("Elaborar o projeto da Fundação Municipal de Ensino", ""),
            ("Elaborar projeto de Fundação Municipal de Ensino", ""),
            ("Elaborar projeto de Fundação de Saúde", ""),
            ("Elaborar projeto elétrico de Fundação Municipal de Ensino", ""),
            ("Elaborar Projeto de Fundação da Ponte sobre o Córrego Cascavel", ""),
            ("Elaborar projeto de FUNDAÇÃO MUNICIPAL DE ENSINO", ""),
            ("Elaborar o projeto da Fundação Escola Municipal", ""),
            ("Elaborar o projeto arquitetônico da escola", ""),
            ("Elaborar projeto para a escola", ""),
            ("Dimensionamento de fundações profundas", ""),
            ("Elaborar projeto de Fundação Profunda", ""),
            ("Elaborar projeto estrutural do viaduto", ""),
        ):
            with self.subTest(pedido=pedido):
                processo = D.Processo(N1, self.base, pedido, (), "", "", False, True,
                                     "Elaboração de estudo, projeto ou termo de referência")
                candidatos = D.destinos(equipe, assuntos, processo, unidade="GEREST")
                self.assertEqual(bool(candidatos), bool(especialidade))
                self.assertEqual({equipe[m]["especialidade"] for m in candidatos},
                                 {especialidade} if especialidade else set())

    def test_gerest_aprende_por_pedido_e_marcadores_e_mostra_o_motivo(self):
        equipe, assuntos = U.equipe("GEREST")
        alvo = D.Processo(N1, self.base, "Revisar travessia", ("CONTROLE DE CHEIAS",), "", "", False, True,
                          D._PEDE_PROJETO, pedido_completo="Redimensionar vertedouro do reservatório")
        drenagem = replace(alvo, numero=N2, responsavel="m1526200")
        outra = replace(alvo, numero=N4, pedido="Vistoriar biblioteca", pedido_completo="Verificar cobertura",
                        marcadores=(), responsavel="m1526723")
        exemplos = [_por_paulo(p) for p in (drenagem, replace(drenagem, numero=N3, responsavel="m1219766"), outra)]
        aprendida = D.BaseAprendida("GEREST", equipe, exemplos)
        revisao = D.Revisao("GEREST", [alvo], [], equipe, assuntos, aprendida=aprendida,
                            carga=Counter({"m1526200": 2}))

        self.assertEqual(D.sugerir_plano(revisao, {})[0]["matricula"], "m1219766")
        with patch.object(D, "_responder") as responder:
            D.mostrar(revisao, 123)
        self.assertIn(f"parecido com {N2} e {N3} (Projetista · Drenagem)", responder.call_args.args[1])
        with (patch.object(usuarios, "pode_ver_processo", side_effect=lambda _, n: n == N1),
              patch.object(D, "_responder") as responder):
            D.mostrar(revisao, 123)
        self.assertIn("pedidos parecidos (Projetista · Drenagem)", responder.call_args.args[1])
        self.assertNotIn(N2, responder.call_args.args[1])
        invertida = D.BaseAprendida("GEREST", equipe, reversed(exemplos))
        self.assertEqual(aprendida.parecidos(alvo), invertida.parecidos(alvo))

        def destinos(p, base=aprendida):
            return D.destinos(equipe, assuntos, p, unidade="GEREST", aprendida=base)

        fundacao = replace(alvo, pedido_completo=alvo.pedido_completo + " da Fundação Municipal")
        self.assertEqual(destinos(fundacao), [])
        self.assertEqual(destinos(replace(fundacao, pedido="Férias")), ["m1042009"])
        # projeto parecido com exemplos de analista não vai para analista: fica manual
        analista = D.BaseAprendida("GEREST", equipe, [_por_paulo(replace(p, responsavel="m1526723")) for p in exemplos])
        self.assertEqual(destinos(alvo, analista), [])
        empate = D.BaseAprendida("GEREST", equipe, [_por_paulo(p) for p in (
            drenagem, replace(drenagem, numero=N3, responsavel="m1526723"), outra)])
        self.assertEqual(destinos(alvo, empate), [])
        so_o_proprio = D.BaseAprendida("GEREST", equipe, [_por_paulo(replace(drenagem, numero=N1)), _por_paulo(outra)])
        self.assertEqual(destinos(alvo, so_o_proprio), [])
        # 11/12 (dono): a base aprende com o Paulo Everardo; a atribuição gravada depois pelo robô não ensina
        robo = [replace(p, responsavel="m1526723", atribuicoes=p.atribuicoes + (("SEINFRA/GEREST", "m1526723",
                                                                                "m1526723"),)) for p in exemplos[:2]]
        self.assertEqual(D.BaseAprendida("GEREST", equipe, robo + [exemplos[2]]).parecidos(alvo)[0],
                         "Projetista · Drenagem")
        sem_paulo = [replace(p, atribuicoes=()) for p in exemplos]
        self.assertEqual(D.BaseAprendida("GEREST", equipe, sem_paulo).numeros, [])

    def test_gercon_maioria_por_marcador_disciplina_e_empate(self):
        alvo = D.Processo(N1, self.base, "Prorrogar a vigência", ("Convênios", "Reprogramação"), "", "", False, True)
        civis = [replace(alvo, numero=n, responsavel=MONICA, marcadores=tuple(reversed(alvo.marcadores)))
                 for n in (N2, N3)]
        gerente = replace(alvo, numero=N4, responsavel="m939021")

        def destinos(p, exemplos):
            base = D.BaseAprendida("GERCON", self.equipe, exemplos)
            return D._destinos_com_motivo(self.equipe, self.assuntos, p, "", "GERCON", base)

        candidatos, motivo = destinos(alvo, [*civis, gerente])
        self.assertEqual({self.equipe[m]["especialidade"] for m in candidatos}, {"Orçamentista"})
        self.assertEqual(motivo, "marcador Convênios, Reprogramação")
        self.assertEqual(destinos(alvo, [*civis, gerente, replace(gerente, numero=N5)]), ([], ""))
        self.assertEqual(destinos(alvo, [civis[0], replace(civis[1], numero=N1)]), ([], ""))
        self.assertEqual(destinos(replace(alvo, pedido="Licença médica"), civis)[0], ["m939021"])
        tecnico = replace(alvo, pedido_completo="Preparar projeto para recuperação de ponte", marcadores=())
        exemplos = [replace(tecnico, numero=n, responsavel=MONICA) for n in (N2, N3)]
        self.assertEqual(destinos(tecnico, exemplos), (candidatos, "infraestrutura no pedido"))
        self.assertEqual(destinos(tecnico, [])[0], ["m1526111", "m1526731"])

    def test_plano_revalida_destino_com_os_mesmos_exemplos(self):
        alvo = self.processo(marcadores=["Convênios"])
        gravar(alvo / "analise.json", {"pedido_curto": "Prorrogar a vigência"})
        self.processo(N2, marcadores=["Convênios"], atribuido_a=MONICA)
        self.processo(N3, marcadores=["Convênios"], atribuido_a="m939021")
        gravar(sei_resumo.arquivo_distribuicao(N3),
               {"atribuicao_aplicada": {"em": datetime.now().isoformat(), "valor": JOAO}})
        with patch.object(D, "mostrar"):
            D.abrir(123)
        revisao = D._SESSOES[99]
        plano = D.sugerir_plano(revisao, {})
        sei_preparar._validar_plano_distribuicao(plano)
        item = plano[0]
        self.assertEqual(item["base_sugestao"]["processos_aprendizado"], [N2, N3])
        self.assertTrue(D.sugestao_vigente_no_disco(item))
        self.assertFalse(D.sugestao_vigente_no_disco({
            **item, "matricula": "m939021", "responsavel_nota": "m939021",
            "anotacao": "Prorrogar a vigência. Fila: Ludmilla",
        }))

        for numero in (N4, N5):
            self.processo(numero, marcadores=["Convênios"], atribuido_a="m939021")
        pastas = list(reversed(sei_resumo.pastas_da_caixa()))
        with patch.object(sei_resumo, "pastas_da_caixa", return_value=pastas):
            self.assertTrue(D.sugestao_vigente_no_disco(item))
            with patch.object(D.PN, "rodar_preparar", return_value={"ok": True, "itens": []}) as rodar:
                D.executar(revisao, plano, MagicMock())
            rodar.assert_called_once()

        gravar(sei_resumo.arquivo_distribuicao(N3), {})
        self.assertFalse(D.sugestao_vigente_no_disco(item))
        with patch.object(D.PN, "rodar_preparar") as rodar:
            D.executar(revisao, plano, MagicMock())
        rodar.assert_not_called()

    def test_menor_carga_usa_troca_confirmada_depois_da_coleta(self):
        self.processo()
        coleta = "2026-12-10T15:00:00"
        self.processo(N2, marcadores=[MARC], atribuido_a=MONICA, coletado_em=coleta)
        registro = sei_resumo.arquivo_distribuicao(N2)
        for em, responsavel, sugerido in (
            ("2026-12-10T14:59:00", MONICA, JOAO),
            ("2026-12-10T15:01:00", JOAO, MONICA),
        ):
            with self.subTest(em=em):
                gravar(registro, {"atribuicao_aplicada": {"em": em, "valor": JOAO}})
                with patch.object(D, "mostrar"):
                    D.abrir(123)
                revisao = D._SESSOES[99]
                self.assertEqual(revisao.carga, Counter({responsavel: 1}))
                self.assertEqual(D.sugerir_plano(revisao, {})[0]["matricula"], sugerido)

    def test_resultado_parcial_registra_e_preserva_aplicados_apos_reanalise(self):
        pasta = self.processo()
        self.processo(N2)
        revisao = self.revisao()
        revisao.rodizio = {}
        plano = D.sugerir_plano(revisao, {})
        painel = MagicMock()
        original = (pasta / "analise.json").stat().st_mtime_ns

        def aplicar(args, progresso, *, chat_distribuicao):
            self.assertEqual(chat_distribuicao, 99)
            self.assertEqual(U.ativa(), "GERCON")
            self.assertEqual(D.N.env_unidade()["SEI_UNIDADE"], "GERCON")
            self.assertEqual(args[0], "aplicar-lote")
            self.assertEqual(json.loads(Path(args[1]).read_text()), plano)
            self.assertEqual(Path(args[2]).parent, Path(args[1]).parent)
            self.assertIs(painel, progresso)
            return {"ok": False, "mensagem": f"Parei em {N2}",
                    "itens": [{"numero": N1, "marcador": f"marcador '{MARC}' posto",
                               "atribuir": "atribuído a m845264 - Monica Reges da Silva", "anotacao": "anotação gravada"},
                              {"numero": N2, "marcador": "já tinha marcador; nada feito", "atribuir": "ERRO: teste",
                               "diagnostico": "/tmp/captura-ficticia"}]}

        with patch.object(D.PN, "rodar_preparar", side_effect=aplicar) as rodar, patch.object(D.N, "enviar") as enviar:
            D.executar(revisao, plano, painel)
        rodar.assert_called_once()
        self.assertIn(N2, painel.concluir.call_args.args[0])
        self.assertIn("tela.png", enviar.call_args.args[0])
        arq = pasta / "analise.json"
        completo = sei_resumo.ler_json(sei_resumo.arquivo_distribuicao(N1))
        self.assertEqual(arq.stat().st_mtime_ns, original)
        self.assertTrue(set(sei_resumo.CAMPOS_DISTRIBUICAO).isdisjoint(sei_resumo.ler_json(arq)))
        self.assertEqual(completo["atribuicao_aplicada"]["valor"], MONICA)
        self.assertEqual(completo["atribuicao_aplicada"]["por"], "99")
        self.assertEqual(completo["marcador_aplicado"]["valor"], MARC)
        self.assertEqual(completo["anotacao_aplicada"]["valor"], plano[0]["anotacao"])
        self.assertFalse(sei_resumo.arquivo_distribuicao(N2).exists())
        self.assertEqual(sei_resumo.ler_json(D._rodizio()), {D._chave_rodizio([MONICA, JOAO, "m1526618"]): MONICA})
        self.assertNotIn(N1, D.processos_da_caixa(99, self.marcadores))

        gravar(arq, {"pedido": "Nova análise"})
        with patch.object(analise.N, "evento"):
            analise.carimbar_arquivo(arq)
        depois = json.loads(arq.read_text())
        campos = [c for c in sei_resumo.CAMPOS_DISTRIBUICAO if c in completo]
        self.assertTrue(campos)
        self.assertEqual({c: depois.get(c) for c in campos}, {c: completo[c] for c in campos})

    def test_confirma_somente_primeiro_e_revalida_antes_de_executar(self):
        self.processo()
        self.processo(N2)
        revisao = self.revisao()
        revisao.plano = D.sugerir_plano(revisao, {})
        with (patch.object(D.N, "tarefa_atual"), patch.object(D.N, "Painel"),
              patch.object(D.N, "em_thread") as thread, patch.object(D, "_responder")):
            D.confirmar(revisao, 123, primeiro=True)
        self.assertEqual(thread.call_args.args[2], revisao.plano[:1])
        pasta = revisao.processos[0].pasta
        dados = sei_resumo.ler_json(pasta / "dados.json")
        gravar(pasta / "dados.json", {**dados, "atribuido_a": JOAO})
        with patch.object(D.PN, "rodar_preparar") as rodar:
            D.executar(revisao, revisao.plano[:1], MagicMock())
        rodar.assert_not_called()

    def test_executor_existente_usa_unidade_e_devolve_resultado_parcial(self):
        plano = self.base / "plano.json"
        retorno = self.base / "resultado.json"
        resultado = {"ok": False, "acao": "aplicar-lote", "itens": [{"numero": N1, "anotacao": "anotação gravada"}]}
        gravar(retorno, resultado)
        proc = MagicMock()
        proc.stdout = io.StringIO(f"[1/2] {N1}\nETAPA: Anotação\n")
        proc.wait.return_value = -2
        painel = MagicMock()
        args = ["aplicar-lote", str(plano), str(retorno)]
        with (patch.object(D.PN.subprocess, "Popen", return_value=proc) as popen,
              patch.dict(D.N.KILL, ativo=False), patch.object(D.N, "acompanhar_subprocesso"),
              patch.object(D.N, "evento")):
            self.assertEqual(D.PN.rodar_preparar(args, painel, chat_distribuicao=99), resultado)
        self.assertEqual(popen.call_args.args[0][-3:], args)
        self.assertEqual(popen.call_args.kwargs["env"]["SEI_UNIDADE"], "GERCON")
        self.assertEqual(popen.call_args.kwargs["env"]["SEI_DISTRIBUICAO_CHAT"], "99")
        self.assertEqual(painel.atualizar.call_args_list[0].kwargs["etapa"], "Processo 1 de 2")

    def test_planilha_nome_servidores_layout_e_saida(self):
        now = datetime.now()
        ontem = now - timedelta(days=1)
        sigla = "GEREST"
        m = "m1526200"
        a = {"usuario": m, "unidade": "SEINFRA/GEREST", "data": "08/12/2026 15:12"}
        with U.usar(sigla), patch("sei_busca.atualizar_indice", return_value={}):
            gravar(U.estado("_usuarios.json"), {m: "Bruno (cadastro SEI)"})
            pasta = self.processo(atribuido_a=m, andamentos=[a], dias_na_unidade=501, data_chegada="01/03/2024 10:00")
            self.processo(N2, atribuido_a=m, andamentos=[{**a, "unidade": "SEINFRA/GERCON", "data": "10/12/2026 10:00"}])
            self.processo(N3)
            saiu = "26.18.000000004-4"
            saida = self.processo(saiu, atribuido_a=m, marcadores=["OBRAS CIVIS"])
            gravar(U.estado(saida.name + ".json"),
                   {"numero": saiu, "pasta": str(saida), "em_caixa": False,
                    "saida": {"data": ontem.strftime("%d/%m/%Y %H:%M"), "destino": "DIRPPO",
                              "motivo": "===== saída sem documento oficial da GERCON", "descricao": "@andamento"}})
            legado = pasta.parent / "planilha_caixa_2000-01-01.xlsx"
            legado.touch()
            self.assertEqual(sei_planilha.localizar_planilha(pasta.parent, sigla), legado)
            self.assertEqual(sei_planilha.main(argv=[pasta.parent.name]), 0)
            destino = sei_planilha.localizar_planilha(pasta.parent, sigla)
            self.assertEqual(destino.name, f"Caixa {sigla} {now:%d-%m-%y}.xlsx")
            with destino.open("rb") as arquivo:
                wb = load_workbook(arquivo)
                self.addCleanup(wb.close)
        self.assertEqual(wb.properties.title, f"GEREST {now:%Y-%m-%d}")
        self.assertEqual(wb.sheetnames, ["Painel", "Judiciais", "Servidores", "Caixa", "Saíram da unidade", "Leia-me"])
        caixa, servidores, sairam = (wb[n] for n in ("Caixa", "Servidores", "Saíram da unidade"))
        self.assertEqual(caixa["A2"].value, N3)
        self.assertEqual(caixa["B3"].value, f"Bruno (cadastro SEI) ({m})")
        self.assertEqual(caixa.freeze_panes, "B2")
        self.assertFalse(caixa.sheet_properties.outlinePr.summaryRight)
        self.assertTrue(all(caixa.column_dimensions[c.column_letter].hidden for c in caixa[1][11:]))
        self.assertTrue(all(not caixa.column_dimensions[c.column_letter].hidden for c in caixa[1][:11]))
        self.assertTrue(caixa.column_dimensions["K"].collapsed)
        self.assertTrue(all("B" not in str(v.sqref) for v in caixa.data_validations.dataValidation))

        self.assertEqual(servidores.freeze_panes, "B3")
        self.assertEqual(servidores["A3"].value, f"Bruno (cadastro SEI) ({m})")
        self.assertEqual(servidores["D3"].value, "=COUNTIF(Caixa!B2:B4,A3)")
        self.assertEqual(servidores["E3"].value, f"{N1} — {RESUMO}")
        self.assertEqual(servidores.cell(servidores.max_row, 1).value, "Total")
        self.assertEqual(sairam["A2"].value, saiu)
        self.assertEqual(sairam["K2"].value, "OBRAS CIVIS")
        self.assertEqual(sairam["E2"].value, "DIRPPO")
        self.assertEqual(sairam["C2"].number_format, "dd/mm/yyyy")
        self.assertEqual((sairam["P2"].data_type, sairam["P2"].value),
                         ("s", "===== saída sem documento oficial da GEREST"))
        self.assertEqual((sairam["S2"].data_type, sairam["S2"].value), ("s", "@andamento"))
        self.assertEqual(servidores.auto_filter.ref.split(":")[0], "A2")
        self.assertEqual(servidores["A1"].value, "Sem responsável")
        painel = wb["Painel"]
        self.assertEqual(painel["B2"].value.date(), now.date())
        self.assertEqual([c.hyperlink.location for c in painel[2][2:]], [f"'{aba}'!A1" for aba in wb.sheetnames[1:]])


    def test_cartao_revalida_visibilidade_antes_de_exibir_pedido(self):
        self.processo()
        self.processo(N2)
        revisao = self.revisao()
        revisao.pagina = 1
        with (patch.object(usuarios, "pode_ver_processo", return_value=False) as acesso,
              patch.object(D, "_responder") as responder):
            D.mostrar(revisao, 123)
        acesso.assert_called_once_with(99, N2)
        self.assertNotIn(RESUMO, responder.call_args.args[1])
        self.assertNotIn(N2, responder.call_args.args[1])

    def test_sugestao_descartada_se_classificacao_ou_marcador_mudar(self):
        pasta = self.processo(marcadores=[MARC])
        self.processo(N2)
        revisao = self.revisao()
        revisao.rodizio = {}
        plano = D.sugerir_plano(revisao, {})
        self.assertTrue(D.sugestao_vigente_no_disco(plano[0]))
        arq = pasta / "analise.json"
        analise_original = sei_resumo.ler_json(arq)
        gravar(arq, {**analise_original, "classificacao": "Demanda Judicial"})
        self.assertFalse(D.sugestao_vigente_no_disco(plano[0]))
        gravar(arq, analise_original)
        arq_dados = pasta / "dados.json"
        gravar(arq_dados, {**sei_resumo.ler_json(arq_dados), "marcadores": ["Pagamento"]})
        self.assertFalse(D.sugestao_vigente_no_disco(plano[0]))

        def aplicar(args, painel, *, chat_distribuicao):
            self.assertEqual(json.loads(Path(args[1]).read_text()), plano[1:])
            return {"ok": True, "itens": []}

        painel = MagicMock()
        with patch.object(D.PN, "rodar_preparar", side_effect=aplicar) as rodar:
            D.executar(revisao, plano, painel)
        rodar.assert_called_once()
        self.assertIn("1 item(ns) descartado(s)", painel.concluir.call_args.args[0])

    def test_planilha_usa_listagem_nova_e_preserva_analise_e_andamentos(self):
        hoje = datetime.now().date()
        antigo = f"{hoje - timedelta(days=2)}T10:00"
        novo = f"{hoje}T10:00"
        outro_marcador = "Pagamento"
        pasta = self.processo(coletado_em=antigo, atribuido_a=MONICA, marcadores=[MARC])
        p2 = self.processo(N2, coletado_em=antigo,
                           andamentos=[{"usuario": JOAO, "unidade": "SEINFRA/GERCON", "data": "08/12/2026 10:00"}])
        self.processo(N3, coletado_em=antigo)

        for coleta, numero, responsavel, marcadores in (
                (pasta, N1, "", []), (p2, N2, JOAO, [outro_marcador])):
            lista = coleta.parent.parent / str(hoje) / coleta.name
            coletado_em = antigo if numero == N1 else novo  # listagem reaproveitou o horário da coleta completa
            gravar(lista / "dados.json", {"numero": numero, "coletado_em": coletado_em, "em_caixa": True,
                                         "atribuido_a": responsavel, "marcadores": marcadores})
            arq = U.estado(coleta.name + ".json")
            gravar(arq, {**sei_resumo.ler_json(arq), "pasta_lista": str(lista)})

        gravar(sei_resumo.arquivo_distribuicao(N1), {"atribuicao_aplicada": {"valor": MONICA, "em": antigo}})
        gravar(sei_resumo.arquivo_distribuicao(N3), {"atribuicao_aplicada": {"valor": MONICA, "em": novo}})

        def planilha(args, destino):
            destino.mkdir()
            with patch("sei_busca.atualizar_indice", return_value={}):
                self.assertEqual(sei_planilha.main(argv=args, diretorio=destino), 0)
            wb = load_workbook(sei_planilha.localizar_planilha(destino, "GERCON"))
            self.addCleanup(wb.close)
            return wb

        wb = planilha([], self.base / "atual")
        caixa = {l[0]: l for l in wb["Caixa"].values}
        self.assertIsNone(caixa[N1][1])
        self.assertEqual(caixa[N1][9], f"{MARC} (sugerido)")
        self.assertTrue(caixa[N2][1].endswith(f"({JOAO})"))
        self.assertEqual(caixa[N2][9], outro_marcador)
        self.assertTrue(caixa[N3][1].endswith(f"({MONICA})"))
        servidores = list(wb["Servidores"].values)
        joao = next(linha for linha in servidores if str(linha[0]).endswith(f"({JOAO})"))
        self.assertIn("COUNTIF(Caixa!B2:B4", joao[3])
        self.assertEqual(joao[4], f"{N2} — {RESUMO}")
        painel = list(wb["Painel"].values)
        self.assertTrue(any(outro_marcador in linha for linha in painel))
        self.assertTrue(any("Caixa!B2:B4" in str(c) for linha in painel for c in linha))

        anterior = planilha([pasta.parent.name], self.base / "historico")
        caixa_antiga = {l[0]: l for l in anterior["Caixa"].values}
        self.assertTrue(caixa_antiga[N1][1].endswith(f"({MONICA})"))
        self.assertEqual(caixa_antiga[N1][9], MARC)
        self.assertIsNone(caixa_antiga[N2][1])

    def test_registro_sem_analise_e_busca_ignora_metadados_legados(self):
        pasta = self.processo()
        revisao = self.revisao()
        plano = D.sugerir_plano(revisao, {})
        arq = pasta / "analise.json"
        arq.unlink()
        D.registrar_resultado(plano, {N1: revisao.processos[0]},
                              {"itens": [{"numero": N1, "atribuir": f"atribuído a {MONICA}"}]}, 99, revisao)
        self.assertFalse(arq.exists())
        registros = sei_resumo.ler_json(sei_resumo.arquivo_distribuicao(N1))
        self.assertEqual(registros["atribuicao_aplicada"]["valor"], MONICA)
        self.assertFalse(sei_resumo.tem_analise(pasta))

        dia = datetime.fromisoformat(pasta.parent.name).date()
        antigo = pasta.parent.parent / str(dia - timedelta(days=2)) / pasta.name
        intermediario = pasta.parent.parent / str(dia - timedelta(days=1)) / pasta.name
        gravar(antigo / "analise.json", {"pedido": "Análise antiga"})
        gravar(intermediario / "analise.json", registros)
        gravar(arq, registros)
        self.assertFalse(sei_resumo.tem_analise(pasta))
        self.assertEqual(sei_resumo.analise_de(pasta, {"houve_andamento": False})[0], {"pedido": "Análise antiga"})
        self.assertEqual(sei_planilha.analise_de(pasta, pasta.parent.name, "sem andamento")[0],
                         {"pedido": "Análise antiga"})

        gravar(pasta / "dados.json", {"andamentos": ["andamento fictício"]})
        with (patch.object(D.PN, "gravar_novo"), patch.object(D.PN.N, "Painel"), patch.object(usuarios, "nome_de"),
              patch.object(D.PN.AN, "pasta_do_processo", return_value=pasta),
              patch.object(D.PN.N, "rodar_em_segundo_plano") as rodar,
              patch.object(D.PN, "perguntar_analise_novo") as perguntar):
            D.PN.processo_montado.__wrapped__(N1)
            rodar.call_args.args[2](0, [])
        perguntar.assert_called_once()


class _OpcoesHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.select = False
        self.valor = None
        self.opcoes = []

    def handle_starttag(self, tag, attrs):
        atributos = dict(attrs)
        if tag == "select":
            self.select = atributos.get("id") == "selAtribuicao"
        if self.select and tag == "option":
            self.valor = atributos["value"]
            self.texto = ""

    def handle_data(self, data):
        if self.valor is not None:
            self.texto += data

    def handle_endtag(self, tag):
        if self.select and tag == "option":
            self.opcoes.append([self.valor, self.texto.strip()])
            self.valor = None
        if tag == "select":
            self.select = False


class AtribuicaoHTMLTests(IsolatedAsyncioTestCase):
    async def test_divergencia_entre_arvore_e_formulario_impede_gravacao_nos_dois_modos(self):
        p = sei_preparar
        opcoes = [("1", "m1 - Primeiro"), ("2", "m2 - Segundo"), ("3", "m3 - Terceiro")]
        for arvore, trocar_de, formulario in (("", None, opcoes[2]),
                                              ("m1", "m1", opcoes[2])):
            with self.subTest(trocar_de=trocar_de, formulario=formulario):
                tela = MagicMock()
                campo = tela.locator.return_value
                campo.select_option = AsyncMock()
                campo.click = AsyncMock()
                with (patch.object(p, "_abrir_tela", return_value=tela),
                      patch.object(p, "_atribuido_na_unidade", side_effect=[arvore, "m2"]),
                      patch.object(p, "_ler_atribuicao", side_effect=[(*formulario, opcoes), (*opcoes[1], opcoes)]),
                      patch.object(p.asyncio, "sleep", new_callable=AsyncMock)):
                    resultado = await p._gravar_atribuicao(None, {}, N1, "m2", trocar_de=trocar_de)
                self.assertIn("responsável mudou", resultado)
                campo.select_option.assert_not_awaited()
                campo.click.assert_not_awaited()

    async def test_troca_com_formulario_vazio_grava(self):
        # 11/12 (SEI real): o formulário "Atribuir Processo" vem vazio; a troca confia na tela do processo
        p = sei_preparar
        opcoes = [("1", "m1 - Primeiro"), ("2", "m2 - Segundo")]
        tela = MagicMock()
        campo = tela.locator.return_value
        campo.select_option = AsyncMock()
        campo.click = AsyncMock()
        with (patch.object(p, "_abrir_tela", return_value=tela),
              patch.object(p, "_atribuido_na_unidade", side_effect=["m1", "m2"]),
              patch.object(p, "_ler_atribuicao", side_effect=[("", "", opcoes), (*opcoes[1], opcoes)]),
              patch.object(p.asyncio, "sleep", new_callable=AsyncMock)):
            resultado = await p._gravar_atribuicao(None, {}, N1, "m2", trocar_de="m1")
        self.assertEqual("atribuído a m2 - Segundo", resultado)
        campo.select_option.assert_awaited_once()

    async def test_lote_manual_condiciona_troca_e_nota_aos_valores_atuais(self):
        p = sei_preparar
        plano = [{"numero": N1, "matricula": MONICA, "trocar_de": JOAO,
                  "anotacao": "Nota nova", "anotacao_de": "Nota do robô"}]
        estado = {"autorizar_distribuicao": lambda _: True, "distribuicao_admin": True}
        tela = MagicMock()
        campo = tela.locator.return_value
        campo.select_option = AsyncMock()
        campo.fill = AsyncMock()
        campo.click = AsyncMock()
        campo.is_checked = AsyncMock(return_value=False)
        opcoes = [("1", f"{JOAO} - João"), ("2", f"{MONICA} - Monica")]
        with (patch.object(p, "_abrir_tela", return_value=tela) as abrir,
              patch.object(p, "_ler_marcadores", return_value=[]),
              patch.object(p, "_atribuido_na_unidade", side_effect=[JOAO, JOAO, MONICA, MONICA, MONICA]),
              patch.object(p, "_ler_atribuicao", side_effect=[(*opcao, opcoes) for opcao in opcoes]),
              patch.object(p, "_ler_anotacao", side_effect=[" Nota\n do  robô ", "Nota nova", "Nota de outra pessoa"]),
              patch.object(p.asyncio, "sleep", new_callable=AsyncMock)):
            resultado = await p.aplicar_lote(None, estado, plano)
            recusado = await p.aplicar_lote(None, estado, plano)
            chamadas = abrir.await_count
            invalido = await p.aplicar_lote(None, estado, plano + [{"numero": N2, "trocar_de": JOAO, "anotacao": "X"}])
            sem_admin = await p.aplicar_lote(None, {**estado, "distribuicao_admin": False}, plano)
            self.assertEqual(abrir.await_count, chamadas)

        self.assertEqual(resultado["itens"], [{"numero": N1, "atribuir": f"atribuído a {MONICA} - Monica",
                                               "anotacao": "anotação gravada"}])
        self.assertIn("nada feito", recusado["itens"][0]["atribuir"])
        self.assertIn("nada feito", recusado["itens"][0]["anotacao"])
        self.assertFalse(invalido["ok"])
        self.assertFalse(sem_admin["ok"])
        campo.select_option.assert_awaited_once_with(value="2")
        campo.fill.assert_awaited_once_with("Nota nova")
        self.assertEqual(campo.click.await_count, 2)

    async def test_seleciona_matricula_unica_na_captura_e_confere_antes_e_depois(self):
        captura = Path(__file__).resolve().parents[1] / "diagnostico/captura_telas_20261210_164740"
        arquivo = next(captura.glob("*atribuir_frame4_ifrVisualizacao.html"), None)
        html = arquivo.read_text(encoding="utf-8") if arquivo else (
            '<select id="selAtribuicao"><option value="null">&nbsp;</option>'
            '<option value="100001424">m845264 - Monica Reges da Silva</option>'
            '<option value="100001414">m688622 - João Paulo Ferreira de Souza</option></select>')
        parser = _OpcoesHTML()
        parser.feed(html)
        opcoes = parser.opcoes
        rotulo = "m845264 - Monica Reges da Silva"
        self.assertEqual(sei_preparar._opcao_da_matricula(opcoes, MONICA), ("100001424", rotulo))
        for matricula, lista in (("m84526", opcoes), (MONICA, opcoes + [["1", f"{MONICA} - Outro"]])):
            with self.assertRaises(RuntimeError):
                sei_preparar._opcao_da_matricula(lista, matricula)

        tela = MagicMock()
        tela.locator.return_value.select_option = AsyncMock()
        tela.locator.return_value.click = AsyncMock()
        with (patch.object(sei_preparar, "_atribuido_na_unidade", side_effect=["", MONICA]) as verificar,
              patch.object(sei_preparar, "_abrir_tela", return_value=tela),
              patch.object(sei_preparar, "_ler_atribuicao", side_effect=[("", "", opcoes), ("100001424", rotulo, opcoes)]),
              patch.object(sei_preparar.asyncio, "sleep", new_callable=AsyncMock)):
            resultado = await sei_preparar._gravar_atribuicao(None, {}, N1, MONICA)
        self.assertEqual(verificar.await_count, 2)
        tela.locator.return_value.select_option.assert_awaited_once_with(value="100001424")
        self.assertEqual(resultado, f"atribuído a {rotulo}")

    async def test_lote_guarda_passos_confirmados_e_valida_responsavel_da_nota(self):
        parcial = []
        plano = [{"numero": N1, "marcador": MARC, "matricula": MONICA,
                  "responsavel_nota": MONICA, "anotacao": "Nota"},
                 {"numero": N2, "marcador": MARC}]

        def guardar(resultado):
            parcial.append(json.loads(json.dumps(resultado)))

        with (patch.object(sei_preparar, "_abrir_tela"),
              patch.object(sei_preparar, "_ler_marcadores", return_value=[]),
              patch.object(sei_preparar, "_gravar_marcador",
                           side_effect=[f"marcador '{MARC}' posto", RuntimeError("teste")]),
              patch.object(sei_preparar, "_gravar_atribuicao", return_value=f"já atribuído a {JOAO}; nada feito"),
              patch.object(sei_preparar, "_atribuido_na_unidade", return_value=JOAO),
              patch.object(sei_preparar, "_gravar_anotacao") as nota,
              patch.object(sei_preparar, "diagnostico", return_value="/tmp/diagnostico-ficticio")):
            resultado = await sei_preparar.aplicar_lote(None, {"autorizar_distribuicao": lambda _: True}, plano,
                                                       relatar=guardar)
        nota.assert_not_awaited()
        self.assertFalse(resultado["ok"])
        self.assertEqual(resultado["itens"][1]["diagnostico"], "/tmp/diagnostico-ficticio")
        self.assertIn("marcador", parcial[-1]["itens"][0])
        self.assertIn("responsável mudou", parcial[-1]["itens"][0]["anotacao"])

    async def test_leitura_inconclusiva_impede_todas_as_gravacoes_do_item(self):
        p = sei_preparar
        sigla = "SEINFRA/GERCON"
        self.assertEqual(p._responsavel_na_linha(f"Processo aberto somente na unidade {sigla}.", sigla), "")
        self.assertEqual(p._responsavel_na_linha(
            f"Processo aberto nas unidades:\nSEINFRA/GEREST\n{sigla} (atribuído para {JOAO})", sigla), JOAO)
        with self.assertRaises(p.LeituraDistribuicaoInconclusiva):
            p._responsavel_na_linha(f"Processo aberto nas unidades:\n{sigla} (atribuído para )", sigla)
        with self.assertRaises(p.LeituraDistribuicaoInconclusiva):
            p._responsavel_na_linha(f"Processo aberto nas unidades:\nSEINFRA/GEREST\nOutra menção a {sigla}", sigla)

        tela = MagicMock()
        tela.locator.return_value.count = AsyncMock(return_value=0)
        tabela = tela.locator.return_value
        tabela.locator.return_value.count = AsyncMock(return_value=1)
        tabela.locator.return_value.inner_text = AsyncMock(return_value="Marcadores (1 registro):")
        tabela.locator.return_value.evaluate_all = AsyncMock(return_value=[])
        with (patch.object(p, "_abrir_tela", return_value=tela), patch.object(p, "_gravar_atribuicao") as atribuir,
              patch.object(p, "_gravar_anotacao") as anotar):
            resultado = await p.aplicar_lote(None, {"autorizar_distribuicao": lambda _: True},
                                             [{"numero": N1, "matricula": JOAO, "anotacao": "Nota"}])
        self.assertIn("não confirmado", resultado["itens"][0]["pulado"])
        atribuir.assert_not_awaited()
        anotar.assert_not_awaited()

        with (patch.object(p, "_abrir_tela"), patch.object(p, "_ler_marcadores", return_value=[]),
              patch.object(p, "_atribuido_na_unidade", side_effect=p.LeituraDistribuicaoInconclusiva("responsável")),
              patch.object(p, "_gravar_marcador") as marcar):
            resultado = await p.aplicar_lote(None, {"autorizar_distribuicao": lambda _: True},
                                             [{"numero": N1, "marcador": MARC}])
        self.assertIn("não confirmado", resultado["itens"][0]["pulado"])
        marcar.assert_not_awaited()

    async def test_tabela_ilegivel_falha_sem_abrir_e_exige_alvo_visualizado(self):
        p = sei_preparar
        estado = {"autorizar_distribuicao": lambda _: True}
        plano = [{"numero": N1, "marcador": MARC}]
        with (patch.object(p, "voltar_controle"), patch.object(p, "abrir_processo") as abrir,
              patch.object(p, "diagnostico", return_value="/tmp/diagnostico-ficticio"),
              patch.object(p.sei_caixa, "avaliar", return_value=None)):
            resultado = await p.aplicar_lote(None, estado, plano)
        self.assertFalse(resultado["ok"])
        self.assertIn("tabela de Recebidos", resultado["mensagem"])
        abrir.assert_not_awaited()

        for linhas, motivo in (([], "ausente"), ([{"numero": N1, "nao_visualizado": True}], "não visualizado")):
            with (patch.object(p, "voltar_controle"), patch.object(p, "abrir_processo") as abrir,
                  patch.object(p.sei_caixa, "listar_com_nova_tentativa", side_effect=[linhas, []])):
                resultado = await p.aplicar_lote(None, estado, plano)
            self.assertIn(motivo, resultado["itens"][0]["pulado"])
            abrir.assert_not_awaited()

        arvore = MagicMock()
        arvore.locator.return_value.count = AsyncMock(return_value=1)
        arvore.locator.return_value.inner_text = AsyncMock(return_value=N1)
        with (patch.object(p, "voltar_controle"), patch.object(p, "abrir_processo", return_value=arvore) as abrir,
              patch.object(p.sei_caixa, "listar_com_nova_tentativa",
                           side_effect=[[], [{"numero": N1, "nao_visualizado": False}]])):
            await p._abrir_alvo_distribuicao(None, estado, N1)
        abrir.assert_awaited_once_with(None, N1, estado)

    async def test_revogacao_durante_lote_preserva_primeiro_e_impede_o_segundo(self):
        p = sei_preparar
        autorizado = True

        async def gravar_primeiro(*args):
            nonlocal autorizado
            autorizado = False
            return f"marcador '{MARC}' posto"

        plano = [{"numero": N1, "marcador": MARC}, {"numero": N2, "marcador": MARC}]
        with (patch.object(p, "_abrir_tela") as abrir, patch.object(p, "_ler_marcadores", return_value=[]),
              patch.object(p, "_atribuido_na_unidade", return_value=""),
              patch.object(p, "_gravar_marcador", side_effect=gravar_primeiro) as gravar):
            resultado = await p.aplicar_lote(None, {"autorizar_distribuicao": lambda _: autorizado}, plano)
        self.assertFalse(resultado["ok"])
        self.assertIn("permissão de chefia mudou", resultado["mensagem"])
        self.assertEqual(resultado["itens"], [{"numero": N1, "marcador": f"marcador '{MARC}' posto"}])
        gravar.assert_awaited_once()
        abrir.assert_awaited_once()

    async def test_autorizacao_revalidada_entre_preencher_e_salvar(self):
        p = sei_preparar
        tela = MagicMock()
        tela.locator.return_value.fill = AsyncMock()
        tela.locator.return_value.is_checked = AsyncMock(return_value=False)
        tela.locator.return_value.click = AsyncMock()
        with patch.object(p, "_abrir_tela", return_value=tela), patch.object(p, "_ler_anotacao", return_value=""):
            with self.assertRaises(p.AcessoDistribuicaoRevogado):
                await p._gravar_anotacao(None, {"autorizar_distribuicao": lambda _: False}, N1, "Nota")
        tela.locator.return_value.click.assert_not_awaited()

    async def test_sugestao_vencida_no_sei_nunca_atribui(self):
        p = sei_preparar
        item = {"numero": N1, "matricula": MONICA,
                "base_sugestao": {"marcadores": [MARC], "sugestao": "", "classificacao": ""}}
        for marcadores, responsavel in ((["Demanda Judicial"], ""), ([MARC], JOAO)):
            with (patch.object(p, "_abrir_tela"), patch.object(p, "_ler_marcadores", return_value=marcadores),
                  patch.object(p, "_atribuido_na_unidade", return_value=responsavel),
                  patch.object(p, "_gravar_atribuicao") as atribuir):
                resultado = await p.aplicar_lote(None, {"autorizar_distribuicao": lambda _: True}, [item])
            self.assertIn("revise a sugestão", resultado["itens"][0]["pulado"])
            atribuir.assert_not_awaited()

    async def test_lote_rejeita_formato_legado_antes_da_primeira_escrita(self):
        p = sei_preparar
        plano = [{"numero": N1, "marcador": MARC},
                 {"numero": N2, "valor": "100001424", "rotulo": f"{MONICA} - Monica"}]
        with patch.object(p, "_abrir_tela") as abrir:
            resultado = await p.aplicar_lote(None, {"autorizar_distribuicao": lambda _: True}, plano)
        self.assertFalse(resultado["ok"])
        self.assertIn(f"Item 2 ({N2})", resultado["mensagem"])
        self.assertIn("para 'matricula'", resultado["mensagem"])
        abrir.assert_not_awaited()
        with (TemporaryDirectory() as tmp, patch.object(p, "travar", return_value=True),
              patch.object(p, "async_playwright") as navegador):
            entrada, saida = Path(tmp) / "plano.json", Path(tmp) / "resultado.json"
            gravar(entrada, plano)
            self.assertEqual(await p.principal(["aplicar-lote", str(entrada), str(saida)]), 1)
            self.assertEqual(sei_resumo.ler_json(saida), resultado)
        navegador.assert_not_called()
