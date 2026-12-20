"""Reproduções offline do seletor e da fila na versão 2026-12-18.5.

A execução requer o Python do Já SEI!. Use coleta, seletor, qualidade, grade ou
grade-proposta em chamadas separadas, cada uma com a própria aplicação temporária.
Em grade-proposta, o Git aplica a parte do seletor somente na cópia temporária.
As asserções descrevem o observado durante a revisão de 19/12/2026.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch


def preparar(raiz):
    origem = Path(__file__).resolve().parents[2]
    app = raiz / "sei_coleta"
    app.mkdir()
    for padrao in ("*.py", "jasei/**/*.py", "ferramentas/gabarito.py", "VERSAO.txt",
                   ".claude/commands/revisar-processo.md"):
        for arquivo in origem.glob(padrao):
            copia = app / arquivo.relative_to(origem)
            copia.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(arquivo, copia)
    (app / "unidades").mkdir()
    (app / "unidades/GEREST.json").write_text('{"sigla":"GEREST","ordem":1}')
    privado = raiz / ".config/sei_coleta"
    privado.mkdir(parents=True)
    (privado / "telegram.json").write_text('{"chat_id":0,"token":"simulado"}')
    return app, privado


def simular(base, privado, modo):
    import sei_bot  # noqa: F401   Liga os módulos sem iniciar o serviço.
    from jasei import analise as AN, antigravity as AG, contas_claude as CC, nucleo as N, rotinas as RT
    from jasei.ia import piloto, catalogo, cotas, descoberta, historico
    from ferramentas import gabarito

    assert N.BASE == base
    N.enviar = Mock(return_value=1)
    N.registrar = Mock()
    N.evento = Mock()
    N.editar = Mock()
    N.KILL["ativo"] = False
    N.CHAT_ID = 0
    instante = datetime(2026, 12, 16, 14, 0)
    contas = {"codex", "conta1"}
    cfg = deepcopy(catalogo.PADRAO)
    cfg["gemini_desligadas_migradas"] = True
    cfg["camadas"]["padrao"] = ["terra"]
    cfg["camadas"]["ponta"] = ["opus"]
    catalogo.ler_piloto = catalogo.ler = lambda: deepcopy(cfg)
    descoberta.ler_inventario = lambda: {}
    piloto.contas_com_login = lambda cfg: contas
    AG.volta_cota = lambda *args, **kwargs: None
    CC.arq = lambda: privado / "contas-simuladas.json"
    piloto.Q.cota_por_identidade = lambda *args, **kwargs: {}
    historico.custo_previsto = lambda *args, **kwargs: {"janela": .01, "semana": .01}
    sonda = Mock()
    AG.ler_uso = CC.ler_uso = sonda
    leituras = {
        "codex": {"semana": 1., "janela": .20},
        "conta1": {"semana": .02, "janela": .05},
    }
    def cache(agora):
        return {conta: {
            "conta": conta, "valida": True, "lido_em": agora - timedelta(seconds=1),
            "janela_vira": instante + timedelta(hours=2),
            "semana_vira": instante + timedelta(days=3), **uso
        } for conta, uso in leituras.items()}

    piloto.leituras_com_login = lambda contas, agora: cache(agora)
    cotas.leituras = cache

    def consultas():
        for n in range(10):
            decision = piloto.consultar("analise", interativo=False,
                                  agora=instante + timedelta(seconds=n*6),
                                  tamanho={"arquivos":0, "bytes":0})
            assert not decision["ok"]
        print("Sondas simuladas com 100% da cota semanal consumida", sonda.call_count)
        assert sonda.call_args.kwargs.get("forcar") is True
        assert sonda.call_count == 10

        # Outra conta com cota ampla na mesma camada. O grupo esgotado é sondado de novo.
        cfg["camadas"]["padrao"].append("sonnet")
        decision = piloto.consultar("analise", interativo=False,
                                 agora=instante+timedelta(minutes=1), tamanho={"arquivos":0, "bytes":0})
        print("Com Sonnet disponível, modelo", decision["modelo"], "e sondas adicionais", sonda.call_count - 10)
        assert decision["modelo"] == "sonnet" and sonda.call_count == 11
        cfg["camadas"]["padrao"].pop()

    def fila():
        pasta = base / "simulado"
        pasta.mkdir(exist_ok=True)
        (pasta / "analise.json").write_text(json.dumps({"classificacao":"Diligência de órgão de controle","profundidade":"triagem"}))
        (pasta / "dados.json").write_text("{}")
        tamanho={"arquivos": 0, "bytes":0}
        assert AN.camada_por_processo("analise", pasta) == "ponta"
        _consultar = piloto.consultar
        piloto.consultar = lambda *args, **kwargs: _consultar(*args, **kwargs, agora=instante+timedelta(minutes=2))
        RT.adiar_fila_sem_ia = Mock()
        espera = AN.checar_cota_fila("fila")
        print("Verificação da fila", type(espera).__name__, espera.motivo)
        AN.consultar_ia("analise", interativo=False, tamanho=tamanho,
                        restricoes=None, item="pedido", pasta=pasta)
        print("O processo foi admitido na consulta individual.")
        assert isinstance(espera, AN.EsperaIA)
        assert RT.adiar_fila_sem_ia.call_count == 1
        AN.ler_fila_da_noite = lambda: {"pedido":"hora"}
        AN._classificar_fila_da_noite = lambda *args: ({"pedido": 0},[])
        AN.migrar_triagens_antigas = Mock()
        AN.analisar_processo_agora = Mock()
        saida = AN.analisar_fila_da_noite(tarefa_ocupada=True, recuperacao_diurna=True)
        print("Itens analisados na fila", AN.analisar_processo_agora.call_count, "e retorno", type(saida).__name__)
        assert not AN.analisar_processo_agora.called and isinstance(saida, AN.EsperaIA)

    def ajuste_incremental():
        p = base / "caso_incremental"
        p.mkdir(exist_ok=True)
        (p/"dados.json").write_text(json.dumps({"tipo":"Assuntos gerais"}))
        (p/"analise_anterior.json").write_text(json.dumps({
            "profundidade":"completa", "classificacao":"Diligência de órgão de controle",
            "prioridade_motivo":"controle_prazo"
        }))
        for estado in [None, {"marcador_aplicado":"ok"}]:
            if estado is None:
                (p/"analise.json").unlink(missing_ok=True)
            else:
                (p/"analise.json").write_text(json.dumps(estado))
            grupo = AN._chave_fila_da_pasta(p)[0]
            camada = AN.camada_por_processo("analise", p)
            print("incremental", estado, "grupo =", grupo, "camada por processo =", camada)
            assert grupo == 0 and camada is None


    def simular_analise(fabricante, resposta, tipo):
        p = base / "caso_qualidade" / (fabricante+"-"+tipo)
        p.mkdir(exist_ok=True,parents=True)
        numero="26.18.000000001-1"
        entrada="2026-12-01T11:30:00"
        (p/"dados.json").write_text("{}")
        (p/"analise.json").write_text(json.dumps({"pedido":"anterior","profundidade":"triagem"}))
        fila = {numero:entrada}
        def guardar(f):
            fila.clear()
            fila.update(f)
        AN.ler_fila_da_noite = lambda: dict(fila)
        AN._gravar_fila_noite = guardar
        AN.migrar_triagens_antigas = Mock()
        AN.pasta_do_processo = lambda numero: p
        AN.preparar_contexto_relacionados = Mock()
        AN.achar_claude = lambda: "simulado"
        AN.instrucao_de = lambda *a,**k:"simulado"
        AN.aplicar_calculos = Mock()
        AN.R.avisar_pessoal_da_analise = Mock()
        AN.aprender_exigencias = Mock()
        AN.N.Painel = Mock()
        AN.N.evento.reset_mock()
        def executar_claude(*args, **kwargs):
            decisao = AN.CLAUDE_PEDIDO.valor["piloto"]
            piloto.iniciar(decisao)
            (p/"analise.json").write_text(json.dumps(resposta))
            return 0,"ok"
        def executar_ag(*args, **kwargs):
            decisao = kwargs["decisao_piloto"]
            piloto.iniciar(decisao)
            area = p / "area"
            saida = area / AG._nome(numero)
            saida.mkdir(exist_ok=True,parents=True)
            (saida/"analise.json").write_text(json.dumps(resposta))
            return 0,"ok",area
        AN.rodar_claude = executar_claude
        AG.rodar = executar_ag
        conta,modelo = ("conta1","sonnet") if fabricante == "claude" else ("codex","terra")
        registros = Mock()
        cotas.leituras = lambda agora=None: cache(agora or instante)
        with piloto.decisao_simulada(conta=conta,modelo=modelo), patch.object(historico,"registrar", registros):
            AN.analisar_fila_da_noite(tarefa_ocupada=True, recuperacao_diurna=True)
        atual=AN._ler_analise_da_pasta(p)
        if not registros.called:
            print('sintético', AN.N.evento.call_args_list)
            raise RuntimeError("não iniciou")
        valido=AN._analise_atende_fila(p,atual,entrada)
        print(fabricante, tipo, "resultado gravado =", registros.call_args.args[0]["resultado"],
              "itens na fila =",len(fila), "satisfaz conferência formal da fila =", valido,
              "campos =", sorted(atual.keys()))
        if tipo=="triagem":
            assert registros.call_args.args[0]['resultado']=="ok" and not fila and not valido
        if tipo=="minimo":
            if fabricante=="claude":
                assert registros.call_args.args[0]['resultado']=="ok" and not fila and valido
            else:
                assert registros.call_args.args[0]['resultado']=="erro" and fila and not valido

    def grade():
        # Um cenário é uma consulta com o relógio, os custos e as leituras fixos.
        # Os dois provedores estão isolados e a segunda conta tem capacidade disponível.
        cfg["camadas"]["padrao"] = ["terra", "sonnet"]
        resultados = []
        for semana in (0.10, 0.30, 0.75, 1.0):
            for janela in (0.10, 0.35, 0.41, 0.58, 0.89, 0.95, 1.0):
                for dias in (0.3, 3):
                    for interativo in (True, False):
                        for minutos in (0, 2, 5, 15):
                            piloto.marcar_reinicio()
                            sonda.reset_mock()
                            leituras["codex"] = {"semana": semana, "janela": janela}

                            def fixas(contas, agora):
                                dados = cache(instante - timedelta(minutes=minutos))
                                dados["codex"]["semana_vira"] = instante + timedelta(days=dias)
                                return dados

                            piloto.leituras_com_login = fixas
                            d = piloto.consultar("analise", interativo=interativo, agora=instante,
                                                 tamanho={"arquivos": 0, "bytes": 0})
                            resultados.append((interativo, d.get("ok"), d.get("conta"),
                                               d.get("modelo"), sonda.call_count))
        print("Total de cenários", len(resultados))
        print("Consultas automáticas", sum(r[4] for r in resultados if not r[0]))
        print("Consultas interativas", sum(r[4] for r in resultados if r[0]))
        # A mesma sequência de escolhas dá o mesmo resumo nas duas cópias.
        import hashlib
        decisoes = json.dumps([r[:4] for r in resultados], separators=(",", ":"))
        print("Assinatura das decisões", hashlib.sha256(decisoes.encode()).hexdigest()[:16])

        # Caso à parte. A fonte retifica a leitura antes da virada anunciada.
        # Só uma nova consulta pode detectar a correção. Não estima frequência real.
        piloto.marcar_reinicio()
        sonda.reset_mock()
        cfg["camadas"]["padrao"] = ["terra"]
        leituras["codex"] = {"semana": .10, "janela": .41}
        piloto.leituras_com_login = lambda contas, agora: cache(instante)

        def corrigir(*args, **kwargs):
            leituras["codex"]["janela"] = .38

        sonda.side_effect = corrigir
        print("Caso adicional com retificação inesperada do uso de 41% para 38%")
        for minutos in (0, 5):
            agora = instante + timedelta(minutes=minutos)
            d = piloto.consultar("analise", interativo=False, agora=agora,
                                 tamanho={"arquivos": 0, "bytes": 0})
            print("  Minuto", minutos, "admitiu", d["ok"], "sondagens acumuladas", sonda.call_count)
            if not d["ok"]:
                proxima = RT.prazo_da_espera(d.get("espera_ate"), agora)
                print("  Prazo calculado pela rotina", proxima.strftime("%Hh%M"))

    def testar_revisao():
        # Mostra o que ocorre se o modelo seguir a primeira instrução de caminho.
        entrada = base / "exemplo.json"
        entrada.write_text("{}")
        decisao = {"ok": True, "conta": "conta1", "id_cli": "haiku", "fabricante": "claude"}
        roteiro = (base / ".claude/commands/revisar-processo.md").read_text()
        assert "Grave `revisao.json` na pasta do processo" in roteiro
        numero = "26.18.000000001-1"
        for na_raiz in (False, True):
            def rodar(prompt, *args, **kwargs):
                assert "grave somente revisao.json no diretório de trabalho" in prompt
                destino = AN.CLAUDE_PEDIDO.valor["area"]
                if not na_raiz:
                    destino = destino / "processo"
                (destino / "revisao.json").write_text('{"simulado":true}')
                return 0, "ok"

            with (patch.object(AN, "rodar_claude", rodar),
                  patch.object(AN, "acesso_processo_avulso", return_value=True),
                  patch.object(CC, "ler", return_value={"perfis": []})):
                try:
                    arquivos = AN.executar_arquivos_avulsos(
                        numero, roteiro, "revisao", [(entrada, "processo/dados.json")],
                        ("revisao.json",), decisao_piloto=decisao)
                except FileNotFoundError as erro:
                    assert not na_raiz and Path(erro.filename).name == "revisao.json"
                    print("A revisão sob processo/ não foi encontrada pelo leitor.")
                else:
                    assert na_raiz and json.loads(arquivos["revisao.json"])["simulado"]
                    print("O leitor encontrou a revisão na raiz da área de trabalho.")

    def testar_coleta():
        import sei_busca
        import sei_caixa
        import sei_resumo as resumo
        import sei_servidor

        def lista(ordem):
            return [{"numero": str(v), "coluna": "Recebidos"} for v in ordem]

        ordem = {"ordem": lista([1, 2, 3, 4, 5])}
        # Trazer primeiro o 3 e depois o 2 para o topo.
        _, subiram, _ = sei_caixa.mudancas_na_ordem(lista([2, 3, 1, 4, 5]), ordem)
        print("Itens marcados após trazer 3 e 2 ao topo", subiram)
        assert subiram == ["1"]
        assert sei_servidor.relevante({"setor jardim america", "jardim america"})
        print("Duas formas do mesmo lugar bastaram para marcar uma pista como relevante.")

        numero = "26.18.000000001-1"
        arq = resumo._arquivo_estado_processo(numero)
        arq.parent.mkdir(exist_ok=True, parents=True)
        anterior, atual = [resumo.caixa_dir() / dia / arq.stem for dia in ("2026-12-16", "2026-12-17")]
        for pasta, quem in ((anterior, ""), (atual, "Exemplo Local (m123)")):
            pasta.mkdir(parents=True)
            dados = {"numero": numero, "em_caixa": True, "andamentos": [], "atribuido_a": quem,
                     "coletado_em": "2026-12-16T12:00"}
            (pasta / "dados.json").write_text(json.dumps(dados))
        estado = {"numero": numero, "em_caixa": True, "pasta": str(anterior), "pasta_lista": str(atual)}
        arq.write_text(json.dumps(estado))
        with patch.object(sei_busca, "atualizar_indice", return_value={"processos": {}}):
            linha, = resumo._processos_na_caixa()
        pasta, dados, analise, origem = resumo.carregar(numero)
        cartao = resumo.valores_das_colunas(dados, analise, origem)
        eu = {"matricula": "m123"}
        assert pasta == atual
        assert not resumo.atribuido_a_mim(linha, eu) and resumo.atribuido_a_mim(cartao, eu)
        print("O cartão tem a matrícula e a lista não encontra o processo em Atribuídos a mim.")

        arq.write_text(json.dumps(dict(estado, em_caixa=False)))
        pendentes = {numero: "2026-12-17T20:00:00"}
        assert not AN.pasta_em_caixa(numero)
        prioridade, resolvidos = AN._classificar_fila_da_noite(pendentes, {})
        assert numero in prioridade and not resolvidos
        print("O item que saiu da caixa continua entre os candidatos da fila noturna.")

    if modo == "grade":
        grade()
        return
    if modo == "coleta":
        testar_coleta()
        return
    if modo == "seletor":
        consultas()
        fila()
        return
    gold = {"tipo": "saida", "destino_real": "SEINFRA/XYZ", "tipo_documento_final": "Despacho"}
    atual = {"resposta": {"destinatario": "SEINFRA/XYZ", "tipo_sei": "Despacho"},
             "competencia_gerest": "sim", "provavel_resposta": "Responder à unidade solicitante."}
    nota = gabarito.avaliar_caso_deterministico(gold, atual)
    print("Gabarito com os dois valores corretos no campo resposta", nota)
    assert nota == {"destino_ok": False, "tipo_documento_ok": False}
    testar_revisao()
    ajuste_incremental()
    for provedor in ("claude","codex"):
        simular_analise(provedor, {"pedido":"Simulado"}, "minimo")
        simular_analise(provedor, {"pedido":"Simulado","classificacao":"Outros","prioridade":"baixa",
            "pendencias":[],"provavel_resposta":"A definir", "profundidade":"triagem"}, "triagem")


def main():
    modos = ("seletor", "qualidade", "coleta", "grade", "grade-proposta")
    if not __debug__ or len(sys.argv) != 2 or sys.argv[1] not in modos:
        raise SystemExit("Execute sem -O e indique uma opção entre " + ", ".join(modos) + ".")
    modo = sys.argv[1]
    sys.dont_write_bytecode = True
    atual = Path.cwd()
    casa = Path.home().resolve()
    venv = Path(sys.prefix).resolve()
    with tempfile.TemporaryDirectory(prefix="jasei-ia-") as nome:
        raiz = Path(nome).resolve()
        base, privado = preparar(raiz)
        if modo == "grade-proposta":
            proposta = Path(__file__).resolve().with_name("consulta_ia.diff")
            subprocess.run(
                ["git", "apply", "--no-index", "--include=jasei/ia/piloto.py", str(proposta)],
                cwd=base, check=True, env={"PATH": os.defpath, "GIT_CEILING_DIRECTORIES": str(raiz)},
            )
            if "_VALIDADE_RECUSA_PREVIA" not in (base / "jasei/ia/piloto.py").read_text():
                raise RuntimeError("A proposta não foi aplicada na cópia temporária.")
            modo = "grade"

        def offline(evento, args):
            if evento in ("socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system", "os.posix_spawn"):
                raise RuntimeError("Esta simulação deve ficar offline.")
            if evento == "open" and isinstance(args[0], (str, bytes)):
                caminho = Path(os.fsdecode(args[0])).resolve()
                if caminho.is_relative_to(raiz):
                    return
                if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_TRUNC | os.O_CREAT):
                    raise PermissionError("Escrita fora da cópia.")
                if caminho.is_relative_to(casa) and not caminho.is_relative_to(venv):
                    raise PermissionError("Leitura fora da cópia.")

        sys.addaudithook(offline)
        sys.path.insert(0, str(base))
        os.chdir(base)
        try:
            with patch.object(Path, "home", return_value=raiz), patch.object(tempfile, "tempdir", str(raiz)):
                simular(base, privado, modo)
        finally:
            os.chdir(atual)


if __name__ == "__main__":
    main()
