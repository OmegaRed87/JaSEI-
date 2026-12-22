"""Prévias locais de elaboração de orçamento na GERCON. Em segundo plano só avisa o administrador, sem arquivos ou juntada."""
from collections import Counter
from datetime import datetime
import fcntl
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import json
import os
import re
import threading
import time

import sei_unidades as U
from sei_levantamento import LevantamentoInfraIncompleto, norm_rotulo
from sei_normas_edificacao import MODALIDADE_QUADRO_INFRA, MODALIDADES_TABULARES, VERSAO_REGRAS_MONTAGEM
from sei_texto import so_digitos
from jasei import analise as AN, fila_pedidos as FP, nucleo as N, usuarios as US
from jasei.validacao_analise import validar_analise

PECAS = {"orcamento de obra nova", "orcamento de remanescente", "orcamento de intervencao civil"}
INTERVALO = 300
MAX_FALHAS = 3


class Pendente(ValueError):
    """O pedido precisa de um novo dado, em vez de repetição da mesma tentativa."""


class MedicoesPendentes(Pendente):
    """Vincula apenas o levantamento desta tentativa ao aviso da fila."""

    def __init__(self, motivo, levantamento):
        from sei_planilha_edificacao import assinatura
        super().__init__(motivo)
        self.selo_levantamento = assinatura(levantamento)


class Reagendar(Exception):
    """Libera a vez de um pedido interativo. Partes já conferidas ficam no disco."""


def verificar_disponibilidade(*, ia=False):
    if not getattr(N.ATUAL, "orcamento_automatico", False):
        return
    if not habilitado() or N.tarefa_interrompida() or FP.pendentes:
        raise Reagendar()
    if ia and getattr(N.ATUAL, "orcamento_local", False):
        raise Reagendar("A transcrição ou a composição precisa do atendimento de IA do Já SEI!.")


def pasta_fila():
    return U.estado("orcamento_automatico", "GERCON")


def habilitado():
    return (U.ativa() == "GERCON" and US.tem_ferramenta("orcamento")
            and os.getenv("JASEI_ORCAMENTO_AUTOMATICO", "1") != "0"
            and not (pasta_fila() / "_pausado").exists() and not N.KILL["ativo"])


def _ler(arquivo):
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def registro(digitos):
    if U.ativa() != "GERCON" or not re.fullmatch(r"[0-9]{14}", digitos):
        return {}
    return _ler(pasta_fila() / f"{digitos}.json")


def _progresso_em_curso(inicio, agora, digitos=None):
    """Usa o último avanço da rodada atual. Expõe só contagens e horários."""
    from jasei.ia import etapas

    if U.ativa() != "GERCON":
        return None
    mais_recente, progresso = inicio, None
    for caminho in pasta_fila().glob("[0-9]*.json"):
        if digitos is not None and caminho.stem != digitos:
            continue
        if not re.fullmatch(r"[0-9]{14}", caminho.stem) or caminho.is_symlink():
            continue
        item = _ler(caminho)
        if item.get("estado") != "executando":
            continue
        try:
            desde = datetime.fromisoformat(item.get("atualizado"))
            if not inicio <= desde <= agora:
                continue
        except (TypeError, ValueError):
            continue
        for tarefa, nome in (("levantamento_edificacao", "páginas"), ("grupos_edificacao", "grupos")):
            m = etapas.ler(caminho.stem, tarefa) or {}
            concluidos, pendentes = m.get("concluidos"), m.get("pendentes")
            if (m.get("unidade") != "GERCON" or m.get("tarefa") != tarefa
                    or so_digitos(str(m.get("processo") or "")) != caminho.stem
                    or not isinstance(concluidos, dict) or not isinstance(pendentes, list)
                    or not all(isinstance(k, str) for k in pendentes)
                    or not (concluidos or pendentes)
                    or len(set(pendentes)) != len(pendentes) or not set(pendentes).isdisjoint(concluidos)):
                continue
            try:
                data = datetime.fromisoformat(m.get("ultima_tentativa"))
                if not max(mais_recente, desde) <= data <= agora:
                    continue
            except (TypeError, ValueError):
                continue
            mais_recente = data
            progresso = {"etapa": nome, "concluidos": len(concluidos), "total": len(concluidos) + len(pendentes),
                         "atualizado": data.isoformat(timespec="seconds")}
    return progresso


def texto_progresso(p):
    ultima = datetime.fromisoformat(p["atualizado"])
    nome = p["etapa"] if p["total"] != 1 else p["etapa"].removesuffix("s")
    return f"{p['concluidos']} de {p['total']} {nome} · atualizado às {ultima:%H:%M}"


def atividade_servico(agora=None):
    """A passagem avulsa não indica que o bot iniciou a fila."""
    servico = _ler(pasta_fila() / "_servico.json")
    servico.pop("progresso", None)
    if type(servico.get("em_curso")) is not bool:
        return servico, False
    instante = servico.get("inicio" if servico["em_curso"] else "ultima_conferencia")
    agora = agora or datetime.now()
    try:
        data = datetime.fromisoformat(instante)
        idade = (agora - data).total_seconds()
    except (TypeError, ValueError):
        return servico, False
    if servico["em_curso"] and idade >= 0:
        if progresso := _progresso_em_curso(data, agora):
            servico["progresso"] = progresso
            idade = (agora - datetime.fromisoformat(progresso["atualizado"])).total_seconds()
    return servico, 0 <= idade <= (3600 if servico.get("em_curso") else 2 * INTERVALO)


def resumo_servico(agora=None):
    if not habilitado():
        return "Orçamentos automáticos pausados"
    servico, recente = atividade_servico(agora)
    if not recente:
        return "Orçamentos automáticos sem registro recente do serviço"
    if servico.get("em_curso"):
        hora = datetime.fromisoformat(servico["inicio"])
        resumo = f"Orçamentos em conferência desde {hora:%d/%m %H:%M}"
        if p := servico.get("progresso"):
            resumo += " · " + texto_progresso(p)
        return resumo
    estados = servico.get("estados")
    estados = estados if isinstance(estados, dict) else {}
    rotulos = {"previa": "prévia" if estados.get("previa") == 1 else "prévias",
               "pendente": "com pendência", "aguardando": "aguardando", "ocupado": "aguardando vez",
               "erro_temporario": "para repetir", "falha": "com falha", "erro": "com erro"}
    contagens = [f"{estados[k]} {nome}" for k, nome in rotulos.items() if type(estados.get(k)) is int and estados[k] > 0]
    hora = datetime.fromisoformat(servico["ultima_conferencia"])
    return f"Orçamentos · {hora:%d/%m %H:%M} · " + (" · ".join(contagens) or "sem novos pedidos elegíveis")


def demanda_elegivel(a):
    if not isinstance(a, dict) or not isinstance(a.get("pedido"), str) or not a["pedido"].strip():
        return False
    # A classificação pode descrever a peça que a unidade já entregou no passado.
    pedido = norm_rotulo(a["pedido"])
    if re.search(r"\b(?:sem|nao (?:ha|existe|consta|houve)) (?:novo pedido|pedido novo|"
                 r"nova (?:demanda|solicitacao)|(?:demanda|solicitacao) nova)\b", pedido):
        return False
    d = a.get("demanda")
    elaboracao, instrucao = N.CLASSES_GERCON_ORCAMENTO[0], N.CLASSES_GERCON_ORCAMENTO[-1]
    if (not isinstance(d, dict) or a.get("classificacao") not in (elaboracao, instrucao)
            # Na instrução da licitação (TR/ETP), só o remanescente pede orçamento novo.
            or a["classificacao"] == instrucao and d.get("escopo") != "remanescente"
            or a.get("profundidade") not in ("completa", "minuciosa") or a.get("_anterior")
            or norm_rotulo(d.get("peca")) not in PECAS or not str(d.get("fonte") or "").strip()
            or d.get("obra") not in ("civil", "infraestrutura")
            or d.get("escopo") not in ("tudo", "remanescente", "parcial")):
        return False
    if d["escopo"] == "parcial" and not str(d.get("o_que_entra") or "").strip():
        return False
    # A opção remanescente precisa coincidir nas duas indicações.
    return (norm_rotulo(d["peca"]) == "orcamento de remanescente") == (d["escopo"] == "remanescente")


def _marca(caminho):
    st = caminho.stat()
    return [str(caminho), st.st_size, st.st_mtime_ns, st.st_ctime_ns]


@lru_cache(maxsize=1024)
def _conteudo(caminho, tamanho, mtime, ctime):
    from hashlib import file_digest
    with caminho.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def _entrada(arquivo, raiz):
    # Uma listagem diária pode copiar exatamente o mesmo projeto para outra pasta.
    st = arquivo.stat()
    return [str(arquivo.relative_to(raiz)), _conteudo(arquivo, st.st_size, st.st_mtime_ns, st.st_ctime_ns)]


def _restrita(dados):
    return (dados.get("restrito") or dados.get("acesso_restrito", False) not in (False, "")
            or dados.get("acesso_coletado") == "restrito")


def _chave(valores):
    return sha256(json.dumps(valores, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _candidata(pasta):
    import sei_resumo as R
    import sei_montagem as M

    if (not habilitado() or not pasta or not pasta.is_relative_to(U.raiz() / "caixa")
            or pasta.resolve() != pasta.absolute() or not (pasta / "analise.json").is_file()
            or (pasta / "analise.json").is_symlink() or (pasta / "dados.json").is_symlink()):
        return None
    a = R.ler_analise_publica(pasta / "analise.json")
    if not a or not demanda_elegivel(a):
        return None
    dados = _ler(pasta / "dados.json")
    numero = dados.get("numero")
    if (not isinstance(numero, str) or not re.fullmatch(r"\d{2}\.\d{2}\.\d{9}-\d|\d{14}", numero)
            or _restrita(dados) or not dados.get("em_caixa", True) or dados.get("nao_visualizado") or dados.get("sem_coleta")
            or R.pasta_vigente_da_caixa(numero) != pasta
            or not AN.acesso_processo_avulso(numero)):
        return None
    # A listagem diária pode ter copiado a coleta completa para outra pasta.
    ativa = pasta
    pasta = AN.pasta_do_processo(numero)
    if (not pasta or not pasta.is_relative_to(U.raiz() / "caixa") or pasta.resolve() != pasta.absolute()
            or (pasta / "analise.json").is_symlink() or (pasta / "dados.json").is_symlink()):
        return None
    if pasta != ativa:
        mais_recente = _ler(pasta / "dados.json")
        if (_restrita(mais_recente) or mais_recente.get("numero") != numero or not mais_recente.get("em_caixa", True)
                or mais_recente.get("nao_visualizado") or mais_recente.get("sem_coleta")
                or R.versoes_texto(mais_recente) != R.versoes_texto(dados)):
            return None
        dados = mais_recente
        a = R.ler_analise_publica(pasta / "analise.json")
        if not demanda_elegivel(a):
            return None
    try:
        validar_analise(a, numero=numero, unidade="GERCON", dados=dados, legado=True)
    except ValueError:
        return None
    if R.analise_de(pasta, dados)[1]:
        return None
    dig = so_digitos(numero)
    destino = M.pasta_obra(dig)
    if (destino.resolve() != destino.absolute() or (destino / "estado.json").is_symlink()
            or (destino / "_envio_pendente.json").exists()):
        return None
    est = M.estado_obra(dig)
    proxima = destino / f"R{int(est.get('rev') or 0) + 1}"
    for raiz in (proxima, destino / "_civil"):
        if raiz.is_symlink() or any(p.is_symlink() for p in raiz.rglob("*")):
            return None
    # Uma revisão trabalhada por uma pessoa só muda a pedido dela.
    if (est.get("aprovada") or est.get("devolucoes") or est.get("decisoes")
            or est.get("rev") and (est.get("previa_automatica") or {}).get("rev") != est["rev"]):
        return None
    obra = a["demanda"]["obra"]
    if est.get("rev") and (est.get("modalidade") == "retomada_edificacao") != (obra == "civil"):
        return None
    arquivos = []
    for raiz in (pasta / "documentos", destino / "projeto"):
        if raiz.is_symlink():
            return None
        for arq in sorted(raiz.rglob("*")):
            if arq.is_symlink():
                return None
            if arq.is_file() and not arq.name.startswith((".", "~$")):
                arquivos.append(_entrada(arq, raiz.parent))
    for doc in dados.get("documentos") or []:
        if not isinstance(doc, dict):
            return None
        if doc.get("original"):
            original = pasta / doc["original"]
            cache = (original.parent == U.BASE / "cache_anexos" and doc.get("id")
                     and original.stem == str(doc["id"]))
            if (original.resolve() != original.absolute() or ".." in original.parts
                    or not (original.is_relative_to(pasta / "documentos") or cache)):
                return None
            if original.is_file():
                arquivos.append(_entrada(original, U.BASE if cache else pasta))
    # Reexaminar uma demanda pendente quando chegarem tabelas ou modelos.
    import sei_tabelas as T
    indices = ("SINAPI_", "GOINFRA_CIVIS_", "ORSE_") if obra == "civil" else (
        "SINAPI_", "SICRO_", "GOINFRA_INFRA_", "ANP_")
    arquivos.extend(_marca(p) for p in sorted(T.INDICE.glob("*.json")) if p.name.startswith(indices))
    if obra == "infraestrutura":
        raiz = U.raiz() / "modelos" / "gercon" / "orcamento"
        arquivos.extend(_marca(p) for p in sorted(raiz.glob("*.xls*")) if not p.name.startswith("~$"))
        bdi = T.PASTA_UNIDADE / "12 - BDI INFRA"
        arquivos.extend(_marca(p) for p in sorted(bdi.glob("BDI_TCU_*.xlsx")))
    else:
        from jasei.unidades import gercon as G
        arquivos.extend(_marca(p) for p in G._modelos_civis() if p.is_file())
        bdi = Path.home() / "40_Tabelas Atuais" / "11-BDI CIVIL"
        arquivos.extend(_marca(p) for p in sorted(bdi.rglob("*.xls*")) if not p.name.startswith("~$"))
    chave = _chave([VERSAO_REGRAS_MONTAGEM, a["demanda"], a["pedido"], a.get("objeto"), a.get("tipo_obra"),
                     a.get("versoes_texto"), dados.get("documentos"), arquivos, est.get("info") or {}])
    return {"numero": numero, "chave": chave, "obra": obra, "pasta": ativa}


def _gravar(caso, estado, **campos):
    dig = so_digitos(caso["numero"])
    item = dict(estado=estado, obra=caso["obra"], chave=caso["chave"],
                atualizado=datetime.now().isoformat(timespec="seconds"), **campos)
    if estado == "pendente":
        item["leitura_conferida"] = True
    if avisado := registro(dig).get("avisado"):
        item["avisado"] = avisado
    N._gravar_json_atomico(pasta_fila() / f"{dig}.json", item)
    return item


def _selo(dig, rev, obra):
    """Marca inclusive memória, justificativa e relatórios internos. Sem reler planilhas a cada ciclo."""
    import sei_montagem as M
    pasta = M.pasta_obra(dig) / f"R{rev}"
    nomes = ["resultado.json", "levantamento.json", "justificativa_preco_referencial.md",
             *(p + ".xlsx" for p in M.PAPEIS)]
    if obra == "civil" or _ler(pasta / "resultado.json").get("modalidade") == MODALIDADE_QUADRO_INFRA:
        nomes.extend(["grupos_edificacao.json", "_montagem_civil.json"])
    try:
        if pasta.resolve() != pasta.absolute() or any(
                (pasta / n).is_symlink() or not (pasta / n).is_file() for n in nomes):
            return None
        return _chave([_marca(pasta / n) for n in nomes])
    except OSError:
        return None


def _rascunho_desatualizado(resultado):
    """As primeiras prévias incompletas podiam mostrar soma zero como preço na justificativa."""
    return (resultado.get("modalidade") in MODALIDADES_TABULARES
            and resultado.get("comparaveis") is False and not resultado.get("versao_planilha")
            and any(resultado.get("total_" + regime) == 0 for regime in ("onerado", "desonerado")))


def _precisa(caso, anterior):
    if anterior.get("chave") != caso["chave"]:
        return True
    if (anterior.get("estado") == "pendente" and caso["obra"] == "civil"
            and not anterior.get("leitura_conferida")):
        # Uma única reavaliação para leituras antigas sem a conferência das notas de planta.
        import sei_montagem as M
        if (M.pasta_obra(so_digitos(caso["numero"])) / "_civil/levantamento.json").is_file():
            return True
    if anterior.get("estado") in ("aguardando", "erro_temporario"):
        return time.time() >= anterior.get("retomar_em", 0)
    if anterior.get("estado") == "previa":
        import sei_montagem as M
        dig = so_digitos(caso["numero"])
        est = M.estado_obra(dig)
        rev = est.get("rev")
        marca = est.get("previa_automatica") or {}
        if (not rev or rev != anterior.get("rev") or marca.get("rev") != rev
                or marca.get("chave") != caso["chave"] or not marca.get("selo")
                or marca["selo"] != _selo(dig, rev, caso["obra"])):
            return True
        if not anterior.get("versao_planilha") and est.get("modalidade") in MODALIDADES_TABULARES:
            return _rascunho_desatualizado(_ler(M.pasta_obra(dig) / f"R{rev}" / "resultado.json"))
        return False
    return anterior.get("estado") not in ("pendente", "falha")


def _conferir(caso, resultado):
    from jasei.unidades import gercon as G
    import sei_montagem as M
    dig = so_digitos(caso["numero"])
    if N.tarefa_interrompida() or _candidata(caso["pasta"]) != caso:
        raise InterruptedError("A coleta, as permissões ou os dados da obra mudaram.")
    rev = resultado["rev"]
    pasta = M.pasta_obra(dig) / f"R{rev}"
    planilhas = {papel: pasta / f"{papel}.xlsx" for papel in M.PAPEIS}
    selo = _selo(dig, rev, caso["obra"])
    gravado = _ler(pasta / "resultado.json")
    if (not selo or not resultado.get("coerentes") or so_digitos(resultado.get("numero") or "") != dig
            or resultado.get("versao_regras") != VERSAO_REGRAS_MONTAGEM
            or gravado != json.loads(json.dumps(resultado, default=str))
            or resultado.get("justificativa_preco_referencial") != str(pasta / "justificativa_preco_referencial.md")
            or not G._planilhas_publicadas_conferem(M, planilhas, resultado)):
        raise Pendente("A conferência dos arquivos falhou. Revise a montagem.")
    return {"rev": rev, "chave": caso["chave"], "selo": selo}


def situacao(dig):
    """Somente a situação da coleta vigente e acessível a quem abriu o cartão."""
    import sei_resumo as R
    reg = registro(dig)
    if not reg:
        return {}
    try:
        caso = _candidata(R.pasta_vigente_da_caixa(dig))
        if not caso or so_digitos(caso["numero"]) != dig or reg.get("chave") != caso["chave"]:
            return {}
        if reg.get("estado") == "previa" and _precisa(caso, reg):
            return {}
        if reg.get("estado") == "executando":
            inicio = datetime.fromisoformat(reg.get("atualizado"))
            reg["progresso"] = _progresso_em_curso(inicio, datetime.now(), digitos=dig)
        return reg
    except (OSError, ValueError, TypeError):
        return {}


def medicoes_para_conferencia(dig):
    """O relatório usa a revisão publicada ou o levantamento conferido quando a montagem parou."""
    import sei_montagem as M
    from sei_planilha_edificacao import assinatura

    reg = situacao(dig)
    if not reg.get("chave"):
        return "", []
    if reg.get("estado") == "previa" and M.estado_obra(dig).get("modalidade") in MODALIDADES_TABULARES:
        pasta = f"R{reg['rev']}"
    elif reg.get("estado") == "pendente" and reg.get("selo_levantamento"):
        pasta = "_civil"
    else:
        return "", []
    caminho = M.pasta_obra(dig) / pasta / "levantamento.json"
    if caminho.resolve() != caminho.absolute():
        return "", []
    levantamento = _ler(caminho)
    pendencias = [p for p in levantamento.get("pendencias") or [] if isinstance(p, dict) and p.get("id")]
    if not pendencias:
        return "", []
    selo = assinatura(levantamento)
    if pasta == "_civil" and selo != reg["selo_levantamento"]:
        return "", []
    return _chave([dig, reg["chave"], pasta, selo])[:20], pendencias


def previa_vigente(dig, rev=None):
    """O botão antigo não entrega uma revisão nova nem arquivos de outro processo."""
    import sei_montagem as M
    import sei_resumo as R
    reg = situacao(dig)
    if reg.get("estado") != "previa" or rev is not None and reg.get("rev") != rev:
        return None
    rev = reg["rev"]
    try:
        caso = _candidata(R.pasta_vigente_da_caixa(dig))
        if not caso or reg["chave"] != caso["chave"]:
            return None
        r = _ler(M.pasta_obra(dig) / f"R{rev}" / "resultado.json")
        est = M.estado_obra(dig)
        if (r.get("rev") == rev and r.get("planilhas") == est.get("ultima")
                and _conferir(caso, r) == est.get("previa_automatica")):
            return r
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def _recuperar(caso, dig):
    """Uma queda pode acontecer depois da publicação da revisão e antes da baixa na fila."""
    import sei_montagem as M
    est = M.estado_obra(dig)
    marca = est.get("previa_automatica") or {}
    rev = est.get("rev")
    if (rev and marca.get("chave") == caso["chave"] and marca.get("selo")
            and marca["selo"] == _selo(dig, rev, caso["obra"])):
        resultado = _ler(M.pasta_obra(dig) / f"R{rev}" / "resultado.json")
        if (resultado.get("rev") == rev and resultado.get("planilhas") == est.get("ultima")
                and _conferir(caso, resultado) == marca and not _rascunho_desatualizado(resultado)):
            return resultado
    return None


def _gerar(caso):
    from jasei.unidades import gercon as G
    from sei_escopo_civil import EscopoCivilIncompleto
    M = G._montagem()
    numero = caso["numero"]
    dig = so_digitos(numero)
    est = M.estado_obra(dig)
    try:
        fontes = G._fontes_civis(dig, numero, est)
    except EscopoCivilIncompleto as erro:
        raise Pendente(str(erro)) from erro
    quadro = (est.get("_escopo_civil") or {}).get("infraestrutura")
    if (fontes is not None and not quadro) != (caso["obra"] == "civil"):
        raise Pendente("A análise e os documentos indicam tipos de obra diferentes.")
    if (est.get("rev") and caso["obra"] == "infraestrutura"
            and (est.get("modalidade") == MODALIDADE_QUADRO_INFRA) != bool(quadro)):
        raise Pendente("O tipo de levantamento mudou. Confira o quadro e os desenhos antes de refazer o orçamento.")

    def validar(resultado):
        return _conferir(caso, resultado)

    if fontes is not None:
        if not fontes:
            raise Pendente("Faltam os quantitativos ou o projeto da edificação.")
        detector = G._recursos_processo if quadro else G._recursos_civis
        est["_origem_recurso"] = G._origem_do_orcamento(numero, est.get("info"), detector)
        modelos = [] if quadro else G._modelos_civis()
        r, _ = G._revisao_civil(M, dig, numero, fontes, modelos, est, validar_previa=validar)
    else:
        arqs, modelos = G.arquivos_do_projeto(dig), G.modelos_para_orcar(dig, usar_anterior=False)
        if not arqs or not modelos:
            raise Pendente("Faltam arquivos de projeto ou as três planilhas de referência.")
        escopo, recorte, _ = G.escopo_do_orcamento(dig, est)
        if escopo not in ("tudo", "remanescente"):
            raise Pendente("A infraestrutura exige confirmação do recorte antes de usar o modelo completo.")
        est["_origem_recurso"] = G._origem_do_orcamento(numero, est.get("info"), G._recursos_processo)
        ass = G._assinatura_orcamento(arqs, est, escopo)
        # Refaça sobre os modelos originais se a referência ou uma saída local mudou.
        est["_chave_automatica"] = caso["chave"]
        r, _ = G._revisao_orcamento(M, dig, numero, arqs, modelos, est, ass, escopo, recorte,
                                    validar_previa=validar)
    return r


def executar(caso):
    """Uma tentativa por vez. 'executando' é retomável após queda, inclusive durante a montagem."""
    from jasei.unidades import gercon as G
    dig = so_digitos(caso["numero"])
    with G._TRAVA_ORCANDO:
        if dig in G.ORCANDO:
            return
        G.ORCANDO.add(dig)
    anterior = getattr(N.ATUAL, "orcamento_automatico", False)
    try:
        if _candidata(caso["pasta"]) != caso:
            return
        reg = registro(dig)
        if not _precisa(caso, reg):
            return
        falhas = reg.get("falhas", 0) if reg.get("chave") == caso["chave"] else 0
        N.ATUAL.orcamento_automatico = True
        _gravar(caso, "executando", falhas=falhas)
        try:
            verificar_disponibilidade()
            r = _recuperar(caso, dig) or _gerar(caso)
        except AN.EsperaIA as espera:
            ate = espera.espera_ate
            try:
                quando = datetime.fromisoformat(str(ate)).timestamp() if not isinstance(ate, (int, float)) else ate
            except ValueError:
                quando = 0
            return _gravar(caso, "aguardando", retomar_em=max(time.time() + INTERVALO, quando),
                           motivo="Aguardando disponibilidade da IA.")
        except MedicoesPendentes as erro:
            return _gravar(caso, "pendente", motivo=str(erro)[:230], selo_levantamento=erro.selo_levantamento)
        except (Pendente, LevantamentoInfraIncompleto) as erro:
            return _gravar(caso, "pendente", motivo=str(erro)[:230])
        except (InterruptedError, Reagendar) as erro:
            return _gravar(caso, "aguardando", retomar_em=time.time() + INTERVALO,
                           motivo=str(erro)[:230] if isinstance(erro, Reagendar) else "")
        except Exception as erro:
            falhas += 1
            N.evento("erro", onde="prévia automática de orçamento", erro=type(erro).__name__)
            return _gravar(caso, "falha" if falhas >= MAX_FALHAS else "erro_temporario",
                           falhas=falhas, erro=type(erro).__name__, retomar_em=time.time()+INTERVALO*2**falhas)
        return _gravar(caso, "previa", rev=r["rev"], cotacoes=r.get("cotacoes_abertas", 0),
                       versao_planilha=r.get("versao_planilha"))
    finally:
        N.ATUAL.orcamento_automatico = anterior
        with G._TRAVA_ORCANDO:
            G.ORCANDO.discard(dig)


def _avisar(caso):
    """Um aviso ao administrador por resultado. O registro só muda depois que o Telegram aceita."""
    dig = so_digitos(caso["numero"])
    reg = registro(dig)
    estado = reg.get("estado")
    if not N.CHAT_ID or estado not in ("previa", "pendente", "falha") or reg.get("chave") != caso["chave"]:
        return
    marca = [estado, reg.get("rev"), reg.get("motivo")]
    if reg.get("avisado") == marca:
        return
    if estado == "previa":
        texto = f"📂 Prévia R{reg['rev']} do orçamento pronta para conferência."
        if abertas := reg.get("cotacoes"):
            texto += " " + N.plural(abertas, "cotação aberta", "cotações abertas") + "."
    elif estado == "pendente":
        texto = "⚠️ Orçamento automático parado. " + N.esc(reg.get("motivo") or "Faltam dados para montar a prévia.")
    else:
        texto = "⚠️ Orçamento automático parado após tentativas repetidas. Confira os arquivos."
    if N.enviar(f"📐 GERCON · {caso['numero']}\n{texto}\nNa caixa da GERCON, abra Orçar projeto.", chat=N.CHAT_ID, html=True):
        N._gravar_json_atomico(pasta_fila() / f"{dig}.json", {**reg, "avisado": marca})


def ciclo(*, local=False):
    """A lista vigente funciona como fila durável. Os pedidos interativos têm preferência."""
    import sei_resumo as R
    if not habilitado():
        return None if local else {}
    raiz = pasta_fila()
    raiz.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (raiz / "_ciclo.lock").open("a") as trava:
        try:
            fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return None if local else {}
        def preparar(caso):
            anterior = getattr(N.ATUAL, "orcamento_local", False)
            N.ATUAL.orcamento_local = local
            try:
                return executar(caso)
            finally:
                N.ATUAL.orcamento_local = anterior

        inicio = datetime.now().isoformat(timespec="seconds")
        registro_ciclo = {"inicio": inicio, "versao": N.VERSAO}
        if not local:
            registro_ciclo["pid"] = os.getpid()
            N._gravar_json_atomico(raiz / "_servico.json", {**registro_ciclo, "em_curso": True})
        totais = Counter()
        for pasta in R.pastas_da_caixa():
            if not habilitado():
                break
            try:
                caso = _candidata(pasta)
                if not caso:
                    continue
                reg = registro(so_digitos(caso["numero"]))
                if _precisa(caso, reg):
                    trabalho = N.com_atividade("📐 Prévia automática de orçamento", preparar)
                    reg = FP.rodar_automatico(trabalho, caso, aguardar=False) or {}
                totais[reg.get("estado", "ocupado")] += 1
                if not local:
                    _avisar(caso)
            except Exception as erro:
                totais["erro"] += 1
                N.evento("erro", onde="fila de orçamentos", erro=type(erro).__name__)
        N._gravar_json_atomico(raiz / ("_local.json" if local else "_servico.json"), {
            **registro_ciclo, "em_curso": False, "ultima_conferencia": datetime.now().isoformat(timespec="seconds"),
            "estados": dict(totais)})
        return dict(totais)


def laco():
    with U.usar("GERCON"):
        while True:
            try:
                ciclo()
            except Exception as erro:
                N.evento("erro", onde="orçamento automático", erro=type(erro).__name__)
            time.sleep(INTERVALO)


def iniciar():
    threading.Thread(target=laco, name="orcamento-gercon", daemon=True).start()
