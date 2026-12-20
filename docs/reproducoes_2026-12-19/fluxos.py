"""Reproduções da revisão de 19/12/2026 para a versão 2026-12-18.5.

As asserções documentam sintomas observados. Uma mudança pode fazer a asserção
falhar. Reavalie então o caso e cubra o comportamento desejado nos testes do app.
Os corpos de função vêm da árvore local, sem inicializar o robô. Os decoradores,
o navegador, a fila externa, o Telegram e a IA ficam fora destas simulações.
"""
from __future__ import annotations

import ast
import asyncio
import contextlib
from collections import Counter
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as Namespace
from unittest.mock import Mock, AsyncMock, patch


BASE = Path(__file__).resolve().parents[2]


def offline(evento, args):
    if evento in ("socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system", "os.posix_spawn"):
        raise RuntimeError("Esta simulação deve ficar offline.")


def funcoes(caminho, nomes, **extras):
    origem = BASE / caminho
    arvore = ast.parse(origem.read_text())
    funcoes = [n for n in arvore.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and n.name in nomes.split()]
    assert len(funcoes) == len(nomes.split())
    for fn in funcoes:
        fn.decorator_list = []  # A fila é um limite externo a estes cenários.
    contexto = dict(globals(), **extras)
    exec(compile(ast.Module(body=funcoes, type_ignores=[]), str(origem), "exec"), contexto)
    return Namespace(**{fn.name: contexto[fn.name] for fn in funcoes})


def assinatura():
    resumo = Mock()
    n = Mock(CHAT_ID=1, PY="python")
    n.chat_atual.return_value = 1
    n.modulo_resumo.return_value = resumo
    n.b.side_effect = lambda _, cb: cb
    us = Mock()
    us.ler_usuarios.return_value = {"usuarios": {}}
    dc = Mock()
    rd = funcoes("jasei/redacao.py", "confirmar_assinatura assinar", N=n, US=us, DC=dc,
                 usa_credencial_guardada=lambda _: True)
    digitos = "11110000000011"
    resumo.documento_cartao.return_value = {"nome": "Despacho A (1000001)", "texto": "Versão A", "assinavel": True}
    rd.confirmar_assinatura(digitos, "2", 1)
    exibido = n.editar.call_args.args[1]
    callback = n.editar.call_args.kwargs["botoes"]["inline_keyboard"][1][0]
    assert "1000001" in exibido
    resumo.documento_cartao.return_value = {"nome": "Despacho B (1000002)", "texto": "Versão B", "assinavel": True}
    dc.sei_docs.return_value = {"numero": "11.11.000000001-1", "documentos": [
        {"ordem": 2, "nome": "Despacho B (1000002)", "numsei": "1000002"},
        {"ordem": 3, "nome": "Despacho A (1000001)", "numsei": "1000001"}]}
    _, processo, ordem = callback.split(":")
    rd.assinar(processo, ordem)
    solicitado = n.rodar_em_segundo_plano.call_args.args[1][-1]
    assert solicitado == "1000002"
    print("1. Assinatura exibida=1000001, execução solicitada=" + solicitado)


def repeticao_portal(pasta):
    fila = pasta / "fila" / "teste"
    fila.mkdir(parents=True)
    (fila / "pedido.json").write_text(json.dumps({"estado": "recebido", "requerimento": {"empreendimento": "Teste"}}))
    novo = fila / "novo.json"
    novo.write_text("{}")
    portal = funcoes("sei_portal.py", "proximo_da_fila _ler _anotar_sem_trava", PASTA=pasta, MAX_TENTATIVAS=3,
                     _gravar=lambda p, valor: (p / "pedido.json").write_text(json.dumps(valor)))
    portal.anotar, portal.ler_pedido, portal.preparar_abertura = portal._anotar_sem_trava, portal._ler, lambda _: novo
    sc, n, pn = Mock(), Mock(), Mock()
    sc.sessao_para_tarefa.return_value = 0
    n.esc.side_effect = str
    unidades = Namespace(PADRAO="GEREST", usar=lambda _: contextlib.nullcontext())
    gerest = funcoes("jasei/unidades/gerest.py", "abrir_pedido_do_portal", sei_unidades=unidades, SC=sc, N=n, PN=pn)
    with patch.dict(sys.modules, {"sei_portal": portal}):
        pn.rodar_preparar.return_value = {"ok": False, "acao": "iniciar", "mensagem": "Erro inesperado: TimeoutError"}
        gerest.abrir_pedido_do_portal(fila)
        assert portal.proximo_da_fila() == fila
        gerest.abrir_pedido_do_portal(portal.proximo_da_fila())
        assert pn.rodar_preparar.call_count == 2
        print("2. Portal após falha ambígua: chamadas de iniciar =", pn.rodar_preparar.call_count,
              "estado =", portal.ler_pedido(fila)["estado"])
        pn.rodar_preparar.return_value = {"ok": False, "acao": "iniciar", "mensagem": "Não li o número do processo"}
        gerest.abrir_pedido_do_portal(fila)
        assert portal.ler_pedido(fila)["estado"] == "conferir"


async def anexo(pasta):
    arq = pasta / "anexo.pdf"
    arq.write_text("dublê")
    cadastro = Mock()
    cadastro.evaluate = AsyncMock(return_value=["Requerimento"])
    cadastro.select_option = AsyncMock()
    cadastro.fill = AsyncMock()
    cadastro.set_input_files = AsyncMock()
    cadastro.locator.return_value.get_by_text.return_value.count = AsyncMock(return_value=1)
    async def procurar(page, seletores, espera):
        return None if seletores in (["#btnSalvar"], ["#selSerie"]) else cadastro
    sim = Mock()
    async def confirmar(*a, **k):
        return sim.efetuar(*a, **k)
    sim.efetuar.return_value = cadastro
    gravar = Mock()
    gravar.gravar_json_atomico.side_effect = lambda p, dados, **kw: p.write_text(json.dumps(dados))
    preparar = funcoes("sei_preparar.py", "incluir_externo incluir_externos", procurar=procurar,
                       asyncio=Namespace(sleep=AsyncMock()), ESPERA=1, campo_arquivo=AsyncMock(return_value=(cadastro, cadastro)),
                       TIPO_EXTERNO_RESERVA=(), ARQ_TIPOS_EXTERNO=None, gravar_lista=Mock(), escolher_opcao=lambda *_: ("Requerimento", False),
                       etapa=Mock(), clicar=confirmar, achar_em_quadros=AsyncMock(return_value=cadastro), nivel_do_externo=AsyncMock(),
                       voltar_controle=AsyncMock(), abrir_processo=AsyncMock(), sei_caixa=gravar, Parou=ValueError)
    doc = {"arquivo": arq.name, "caminho": str(arq), "tipo_sei": "Requerimento", "nome_arvore": ""}
    pedido = pasta / "novo.json"
    pedido.write_text(json.dumps({"classificacao": [doc]}))
    page = Namespace(frames=[])  # após Confirmar, o formulário sumiu e a árvore não abriu
    resultado = await preparar.incluir_externos(page, {}, "teste", json.loads(pedido.read_text()), pedido)
    assert resultado["ok"] and resultado["documentos"][0]["numero_sei"] == ""
    assert json.loads(pedido.read_text())["anexados"] == ["anexo.pdf"]
    print("3. Cadastro sumiu sem árvore: inclusão marcada com sucesso e número SEI vazio")
    pedido.write_text(json.dumps({"classificacao": [doc]}))
    gravar.gravar_json_atomico.side_effect = OSError("disco")
    dois = []
    for _ in range(2):
        dois.append(await preparar.incluir_externos(page, {}, "teste", json.loads(pedido.read_text()), pedido))
    assert [r["incluidos"] for r in dois] == [1, 1]
    assert "anexados" not in json.loads(pedido.read_text())
    print("4. Falha de gravação local: mesmo arquivo confirmado como inclusão em duas rodadas")


def redacao():
    dados = {"id": "11110000000011_1", "tipo": "Despacho", "tipo_sei": "Despacho", "status": "rascunho",
             "texto": "Texto sem parecer de conformidade", "nivel_acesso": "Restrito"}
    n = Mock()
    rd = funcoes("jasei/redacao.py", "responder_depois_de_redigir tratar_botao_minuta ja_criada_no_sei",
                 N=n, ler_minuta=lambda mid: dados, gravar_minuta=Mock(), ajustar_minuta_automatica=Mock(),
                 mostrar_minuta=Mock(), marcas_conferir=lambda _: [], RT=Mock(), preparar_no_sei=Mock())
    rd.responder_depois_de_redigir(dados["id"])
    assert dados["status"] == "aprovada" and n.em_thread.call_args.args[2] == "criar"
    print("5. Resposta automática: ausência de conformidade permite aprovar e agendar a criação")
    dados.update(status="no_sei", documento_sei="Despacho 1000001", numero_sei="1000001", conformidade_seinfra={"situacao": "conforme"})
    assert rd.ja_criada_no_sei(dados)
    rd.tratar_botao_minuta("ma", dados["id"], 12)
    assert dados["status"] == "aprovada" and not rd.ja_criada_no_sei(dados)
    print("6. Botão de aprovação antigo: perde o bloqueio de criação de minuta já criada")
    dados.update(status="rascunho", modo="revisar", texto="Parecer revisto", texto_usuario="Parecer original",
                 versoes=[], html="<p>Parecer revisto</p>")
    rd.tratar_botao_minuta("mu", dados["id"], 13)
    sp = funcoes("sei_preparar.py", "html_da_minuta link_sei")
    html = sp.html_da_minuta(dados, dados["texto"], {})
    assert dados["texto"] == "Parecer original" and html == "<p>Parecer revisto</p>"
    print("7. Manter o meu: texto exibido = Parecer original, HTML a inserir =", html)


def remover_anexo(pasta):
    arquivos = pasta / "teste" / "arquivos"
    arquivos.mkdir(parents=True)
    doc = arquivos / "a.pdf"
    doc.write_text("dublê")
    lista = [{"arquivo": doc.name, "caminho": str(doc)}]
    pedido = {"id": "teste", "arquivos": lista, "classificacao": lista.copy()}
    pn = funcoes("jasei/processo_novo.py", "corrigir_novo sincronizar_pasta", NOVO_TRAVA=threading.Lock(),
                 PASTA_NOVOS=pasta, ler_novo=lambda _: pedido, gravar_novo=Mock(), mostrar_novo=Mock())
    pn.corrigir_novo("teste", "1 remover")
    assert not pedido["arquivos"]
    (arquivos / "b.pdf").write_text("novo")
    pn.sincronizar_pasta(pedido)
    assert [d["arquivo"] for d in pedido["arquivos"]] == ["a.pdf", "b.pdf"]
    print("8. Correção '1 remover' seguida por Mais arquivos e Terminei: a.pdf reaparece")


def repeticao_memoria():
    tarefa = Mock(parar=False, inicio=time.time(), trava=threading.Lock())
    sub = Mock()
    process = sub.Popen.return_value
    process.stdout = []
    process.wait.return_value = 1
    an = Mock(TENTATIVAS_MEMORIA=2)
    an.corte_de_memoria.return_value = {"cmd":"programa diferente"}
    an.aguardar_memoria.return_value = True
    n = funcoes("jasei/nucleo.py", "rodar_em_segundo_plano", tarefa=tarefa, AN=an, KILL={"ativo":False}, evento=Mock(),
                sei_unidades=Namespace(ativa=lambda: "GEREST"), subprocess=sub)
    n.rodar_em_segundo_plano("criar", ["python", "sei_preparar.py", "criar", "X", "Y"], Mock(), env={"teste":"1"}, sincrono=True)
    assert sub.Popen.call_count == 3
    print("9. Falha durante alerta de memória: 3 tentativas de criação sob a mesma confirmação")


def recomendacao(pasta):
    n, an, pn = Mock(), Mock(), Mock()
    n.modulo_resumo.return_value.formatar_numero.side_effect = str
    an.pasta_do_processo.return_value = pasta
    pn.ler_modelos.return_value = [{"id": "at_correcoes"}, {"id": "at_aprovacao"}]
    revisao = {}
    oferta = Mock()
    rd = funcoes("jasei/redacao.py", "pendencias_da_analise _produzir_analise fechar_revisao",
                 N=n, AN=an, PN=pn, ler_revisao=lambda _: revisao,
                 gravar_revisao=lambda _, r: revisao.update(r), oferecer_peca=oferta)
    for caso, dados in (("JSON inválido", "{"), ("triagem", '{"profundidade":"triagem","pendencias":[]}'),
                        ("análise sem campo pendências", '{"profundidade":"completa","pedido":"Analisar o projeto"}')):
        revisao.clear()
        oferta.reset_mock()
        (pasta / "analise.json").write_text(dados)
        rd._produzir_analise("11110000000011", "")
        assert revisao.get("concluida_em") and oferta.call_args.args[2] == 1
        print("10. Modelo recomendado para", caso, "= at_aprovacao")


def escolha_manual_distribuicao():
    processos = [Namespace(numero=str(i), visualizado=True, marcadores=(), responsavel="", pedido="Teste",
                           sugestao="Engenharia", classificacao="", anotado=False) for i in range(1, 4)]
    rev = Namespace(processos=processos, equipe={"m1": {"nome": "A"}, "m2": {"nome": "B"}}, assuntos={},
                    carga=Counter(), unidade="GEREST", token="teste", versao=1, ate=time.monotonic()+90,
                    pagina=0, plano=None, rodizio=None, escolhas={}, marcadores=["Engenharia"], base_aprendida=lambda: None)
    n = Mock()
    n.chat_atual.return_value = 1
    d = funcoes("jasei/distribuicao.py", "sugerir_plano tratar_botao montar_item _base_sugestao",
                destinos=lambda *a, **kw: ["m1"], _chave_rodizio=lambda l: "".join(l),
                _UNIDADES_APRENDIDAS=("GEREST",), _SESSOES={1:rev}, US=Mock(), N=n,
                R=Namespace(ler_json=lambda _: {}), _rodizio=Mock(), resumir=Mock(), mostrar=Mock(),
                sei_unidades=Namespace(ativa=lambda: "GEREST"), equipe_sei=lambda equipe: equipe, monotonic=time.monotonic)
    for acao in ("s:1", "proximo", "pular", "sugerir"):
        d.tratar_botao("teste:1:" + acao, 1)
    assert rev.escolhas["1"]["matricula"] == "m2"
    assert [item["numero"] for item in rev.plano] == ["1", "2", "3"]
    assert rev.plano[0]["matricula"] == "m1"
    print("11. Distribuição: sugestões refazem a escolha manual do item 1 e incluem o item 2 pulado")


async def salvar_editor():
    botao = Mock()
    botao.count = AsyncMock(return_value=1)
    botao.is_visible = AsyncMock(return_value=True)
    frame = Mock()
    frame.locator.return_value.first = botao
    editor = Namespace(frames=[frame], evaluate=AsyncMock(side_effect=ConnectionError("janela desconectada")))
    sp = funcoes("sei_preparar.py", "salvar_editor", SALVAR_EDITOR=["Salvar"], clicar=AsyncMock(), asyncio=Namespace(sleep=AsyncMock()))
    sucesso, _ = await sp.salvar_editor(editor)
    assert sucesso
    print("12. Editor desconectado ao verificar se salvou: retornou sucesso")


def tarefa_concorrente():
    original = Mock()
    tarefa = Namespace(trava=threading.Lock(), proc=original)
    proc = Mock()
    proc.poll.return_value = 6
    n = funcoes("jasei/nucleo.py", "acompanhar_subprocesso", tarefa=tarefa)
    with contextlib.contextmanager(n.acompanhar_subprocesso)(proc):
        assert tarefa.proc is proc
    assert tarefa.proc is None
    print("13. Acompanhamento em paralelo: processo original deixou de ser acompanhado mesmo com saída 6")


def leitura_invalida(pasta):
    resumo = funcoes("sei_resumo.py", "ler_json ler_analise_publica somente_registros_distribuicao tem_analise",
                     CAMPO_SERVIDORES_DONO="interno", CAMPOS_DISTRIBUICAO=("juntada_aplicada",))
    an = funcoes("jasei/analise.py", "precisa_analisar",
                 pasta_do_processo=lambda _: pasta, tem_analise=resumo.tem_analise)
    (pasta / "dados.json").write_text("{}")
    for json_invalido in ("{", "{}", "[]", "null"):
        (pasta / "analise.json").write_text(json_invalido)
        assert resumo.tem_analise(pasta) and not an.precisa_analisar("11110000000011")
    print("14. Arquivos inválidos ou vazios satisfazem tem_analise e dispensam reanálise sem andamento")


def revisao_antiga(pasta):
    n, an, pn = Mock(), Mock(), Mock()
    pn.ler_modelos.return_value = [{"id": "at_aprovacao", "nome": "Aprovação", "arquivo": "a.txt"}]
    pn.PASTA_MODELOS = pasta / "modelos"
    pn.PASTA_MODELOS.mkdir()
    an.pasta_do_processo.return_value = pasta
    an.admitir_ia.return_value = contextlib.nullcontext({})
    an.metadados_ia_avulsa.return_value = {}
    an.opcoes_ia_avulsa.return_value = {}
    an.executar_arquivos_avulsos.return_value = {"resultado.json": '{"texto":"revisão B"}'}
    an.entradas_processo_avulso = funcoes("jasei/analise.py", "entradas_processo_avulso",
        acesso_processo_avulso=lambda _: True, _pasta_avulsa_restrita=lambda *a,**kw: False,
        _restrito_da_unidade_ativa=lambda *a: False).entradas_processo_avulso
    dados = {"numero":"11110000000011"}
    rd = funcoes("jasei/redacao.py", "responder_pela_analise modelo_numerado arq_revisao ler_revisao pendencias_da_analise _redigir_avulsa",
        N=n, AN=an, PN=pn, TIPO_SEI_CORRIGIDO={}, sei_unidades=Namespace(ativa=lambda: "GEREST"),
        gravar_minuta=Mock(), pedir_orientacao=Mock(), nova_minuta=lambda d, tipo, modo: dict(dados, tipo=tipo))
    (pasta / "analise.json").write_text('{"pendencias":[]}')
    antiga = {"pendencias_hash":rd.pendencias_da_analise(pasta)[2],"concluida_em":"2026-01-01","itens":[]}
    (pasta / "revisao_pendencias.json").write_text(json.dumps(antiga))
    (pasta / "analise.json").write_text('{"pendencias":["faltou a vistoria"]}')
    (pasta / "correcao.json").write_text('{"texto":"corrigir"}')
    assert rd.pendencias_da_analise(pasta)[2] != antiga["pendencias_hash"]
    assert rd.responder_pela_analise(dados["numero"], {"modelo_id":"at_aprovacao"})
    m = rd.responder_pela_analise.__globals__["gravar_minuta"].call_args.args[0]
    m["conformidade_seinfra"] = {"situacao":"conforme", "resumo":"da versão A"}
    resultado = rd._redigir_avulsa(m, Mock())
    entradas = [p[0].name for p in an.executar_arquivos_avulsos.call_args.args[3]]
    assert "revisao_pendencias.json" in entradas and "correcao.json" not in entradas
    assert an.executar_arquivos_avulsos.call_args.kwargs["insumos_json"]["minuta.json"]["revisao_pendencias"]
    assert resultado["conformidade_seinfra"]["resumo"] == "da versão A"
    print("15. Redação avulsa usa revisão vencida, não leva correcao.json e herda conformidade anterior")


def revisao_ja_criada(pasta):
    n = Mock()
    n.em_thread.side_effect = lambda alvo, **kw: alvo()
    class Saida:
        def __init__(self, arq):
            self.arq = arq
        def mudou(self):
            return False
    rt = Namespace(SaidaVigente=Saida, trava_processo=lambda _:contextlib.nullcontext())
    dados = {"id":"11110000000011_3", "numero":"11110000000011", "numero_sei":"1000101", "status":"no_sei",
             "documento_sei":"Despacho 1000101","modo":"ajustar","texto":"Antigo", "ajuste":"Corrija"}
    rd = funcoes("jasei/redacao.py", "processar_minuta tratar_botao_minuta ja_criada_no_sei", N=n, RT=rt,
            caminho_minuta=lambda mid:pasta/(mid+".json"), ler_minuta=lambda mid: dados.copy(),
            gravar_minuta=dados.update, _redigir_avulsa=lambda anterior,painel:dict(anterior,texto="Novo"),
            _REDACOES_AGENDADAS=set(), _REDACOES_ATIVAS={}, mostrar_minuta=Mock(), marcas_conferir=lambda _:[])
    rd.processar_minuta(dados["id"], "Ajustando")
    assert dados["status"]=="rascunho"
    rd.tratar_botao_minuta("ma", dados["id"], 37)
    assert not rd.ja_criada_no_sei(dados) and dados.get("numero_sei")
    print("16. Revisar um documento criado e aprovar o novo texto permite criar outro documento")


def alterar_numero():
    dados = {"texto":"ANÁLISE TÉCNICA nº 1/2026", "html":"<p>ANÁLISE TÉCNICA nº 1/2026</p>", "status":"rascunho"}
    rd = funcoes("jasei/redacao.py","gravar_numero_peca", ler_minuta=lambda _:dados, mostrar_minuta=Mock(),
                 interpretar_numero_peca=str, gravar_minuta=Mock())
    rd.gravar_numero_peca("teste","2/2026","mostrar")
    sp = funcoes("sei_preparar.py","html_da_minuta link_sei")
    assert "2/2026" in dados["texto"] and "1/2026" in sp.html_da_minuta(dados,dados["texto"],{})
    print("17. Trocar a numeração da análise muda a versão textual e mantém o HTML antigo")


async def nivel_externo(pasta):
    novo = pasta / "pedido" / "novo.json"
    anexo = novo.parent / "arquivos" / "identificacao.pdf"
    anexo.parent.mkdir(parents=True)
    anexo.write_text("dublê")
    n = Mock(BASE=pasta)
    n.tarefa_interrompida.return_value = False
    roteiro = pasta / ".claude" / "commands" / "classificar-anexos.md"
    roteiro.parent.mkdir(parents=True)
    roteiro.write_text("Roteiro sintético")
    dados = {"id": "pedido", "numero":"11110000000011", "origem":"anexar",
             "arquivos":[{"arquivo":anexo.name,"caminho":str(anexo)}]}
    an = Mock()
    an.opcoes_ia_avulsa.return_value = {}
    an.executar_arquivos_avulsos.return_value = {"novo.json":json.dumps(dict(dados,
        resumo="Anexos de identificação",faltando=["Certidão"],classificacao=[
            {"arquivo":anexo.name,"tipo_sei":"Documento de Identificação","nivel":"Restrito"}]))}
    pn = funcoes("jasei/processo_novo.py","_classificar_anexos", AN=an, N=n,
        AG=Namespace(arquivo_da_pasta=lambda raiz, nome: raiz/nome), caminho_novo=lambda _:novo, NOVO_TRAVA=threading.Lock(),
        gravar_novo=dados.update, ler_novo=lambda _:dados.copy())
    pn._classificar_anexos("pedido", dados.copy(), None, decisao={})
    assert not any(chave in dados for chave in ("resumo", "faltando"))
    assert "nivel" not in dados["classificacao"][0]
    sp = funcoes("sei_preparar.py","nivel_do_externo", procurar=AsyncMock(return_value=Mock()),
                 marcar_nivel=AsyncMock(), clicar=AsyncMock())
    await sp.nivel_do_externo(None,dados["classificacao"][0])
    gl = sp.nivel_do_externo.__globals__
    assert "#optPublico" in gl["procurar"].call_args.args[1]
    assert gl["clicar"].await_count == 1 and gl["marcar_nivel"].await_count == 0
    print("18. Anexo via Telegram: identificação vai à escolha de Público e não apresenta resumo nem faltantes")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Use o Python sem -O para executar as verificações.")
    sys.addaudithook(offline)
    with tempfile.TemporaryDirectory(prefix="jasei-fluxos-") as tmp:
        pasta = Path(tmp)
        assinatura()
        repeticao_portal(pasta)
        asyncio.run(anexo(pasta))
        redacao()
        remover_anexo(pasta)
        repeticao_memoria()
        recomendacao(pasta)
        escolha_manual_distribuicao()
        asyncio.run(salvar_editor())
        tarefa_concorrente()
        leitura_invalida(pasta)
        revisao_antiga(pasta)
        revisao_ja_criada(pasta)
        alterar_numero()
        asyncio.run(nivel_externo(pasta))
