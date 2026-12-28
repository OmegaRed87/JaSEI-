"""Política histórica compartilhada pelos canais que entregam dados de processos."""
import json
import os
import re
import stat
import sys
import tempfile
import threading
import time
from collections import defaultdict

from pathlib import Path

import sei_unidades
from sei_texto import so_digitos

_DIA = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_NOME_PROCESSO = re.compile(r"[0-9._-]+")

CAMPO_SERVIDORES_DONO = "servidores_afetados"

CAMPOS_SERVIDORES = ("servidor", "como", "documento")
DADOS_PESSOAIS = re.compile(
    r"\b(?:CPF|RG|matr[ií]cula|SIAPE|telefone|celular|e-?mail|endereço residencial|CID|laudo médico)\b"
    r"|@|(?<!\d)(?:\d{3}\.\d{3}\.\d{3}-\d{2}|\d{11}|(?:\(\d{2}\)\s*)?\d{4,5}-\d{4})(?!\d)",
    re.IGNORECASE,
)


def ocorrencias_servidores(itens):
    """Aceita os três campos previstos e descarta ocorrências com identificadores pessoais reconhecíveis."""
    if not isinstance(itens, list):
        return []
    ocorrencias = []
    for item in itens:
        if not isinstance(item, dict):
            continue
        campos = tuple(item.get(c) for c in CAMPOS_SERVIDORES)
        if not all(isinstance(v, str) for v in campos):
            continue
        campos = tuple(" ".join(v.split()) for v in campos)
        if all(v and not DADOS_PESSOAIS.search(v) for v in campos):
            ocorrencias.append(campos)
    return list(dict.fromkeys(ocorrencias))


NUMERO_SEI = re.compile(r"(?<![0-9])(?:[0-9]{2}[._][0-9]{1,2}[._][0-9]{9}[-_][0-9]|[0-9]{13,17})(?![0-9])")


def _unidades_do_tramite(pasta, reg):
    if reg.get("em_caixa") is not False and reg.get("unidade"):
        unidade = reg["unidade"]
        return {unidade} if isinstance(unidade, str) else set()
    arq = pasta / "andamentos.txt"
    try:
        if arq.is_symlink():
            return set()
        with arq.open(encoding="utf-8") as linhas:
            return {campos[1].strip() for linha in linhas if len(campos := linha.split("|", 2)) > 1}
    except (OSError, UnicodeError):
        return set()


def raizes_das_caixas():
    base = sei_unidades.BASE
    return {sigla: base if sigla == sei_unidades.PADRAO else base / "unidades" / sigla
            for sigla in sei_unidades.perfis()}


def _pasta_local(pasta):
    try:
        st = pasta.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError(f"Pasta de coleta inválida: {pasta}")
    return st


_TRAVA_INSPECAO = threading.Lock()
_ASSINATURA = None
_ACERVO = None
_REGISTROS = {}
_INSPECOES = {}


def _marca(st):
    # Sem o ctime (30/11): o hardlink que a pergunta faz do dados.json muda o ctime do original, e cada pergunta
    # invalidava o cache e obrigava a reler as 19 mil coletas na seguinte. O coletor grava de forma atômica
    # (arquivo novo = inode novo), então inode + tamanho + mtime bastam para saber se o conteúdo mudou.
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def _marca_arquivo(caminho):
    try:
        return _marca(os.lstat(caminho))
    except FileNotFoundError:
        return None


def _slug_de_processo(nome):
    return _NOME_PROCESSO.fullmatch(nome) and 13 <= len(so_digitos(nome)) <= 17


def _assinatura_coletas(raizes):
    """Consulta somente os metadados das fontes que determinam a visibilidade."""
    assinatura = {}
    for caixa, estado in raizes:
        if _pasta_local(estado):
            with os.scandir(estado) as entradas:
                for arq in entradas:
                    if arq.name.endswith(".json") and _slug_de_processo(arq.name[:-5]):
                        assinatura[arq.path] = _marca_arquivo(arq.path)
        if not _pasta_local(caixa):
            continue
        with os.scandir(caixa) as dias:
            for dia in dias:
                if not _DIA.fullmatch(dia.name) or not dia.is_dir(follow_symlinks=False):
                    continue
                with os.scandir(dia.path) as processos:
                    for pasta in processos:
                        if not _slug_de_processo(pasta.name):
                            continue
                        if pasta.is_symlink():
                            assinatura[pasta.path] = _marca_arquivo(pasta.path)
                        elif pasta.is_dir(follow_symlinks=False):
                            for nome in ("dados.json", "andamentos.txt"):
                                arq = os.path.join(pasta.path, nome)
                                assinatura[arq] = _marca_arquivo(arq)
    return assinatura


_GERACAO = 0                    # sobe a cada acervo novo: a pasta pré-montada da pergunta vale para uma geração
_INICIO = f"{os.getpid()}-{time.time_ns()}"   # o contador recomeça no reinício: a marca do início evita colisão
_REGISTROS_CARREGADOS = False


def geracao():
    return f"{_INICIO}:{_GERACAO}"


def _arq_registros():
    """Leituras dos dados.json (só os campos de visibilidade), pela marca exata do arquivo: sobrevivem ao reinício
    (30/11: sem isso a 1ª pergunta depois de reiniciar relia 19 mil arquivos, ~145 s no Pi)."""
    return sei_unidades.BASE / "estado" / "_visibilidade_registros.json"


def _persistir_ligado():
    return "unittest" not in sys.modules or os.environ.get("SEI_VISIBILIDADE_PERSISTIR")


def _carregar_registros():
    if not _persistir_ligado():
        return {}
    try:
        d = json.loads(_arq_registros().read_text(encoding="utf-8"))
        if not isinstance(d, dict) or d.get("versao") != 2:
            return {}
        return {Path(c): (tuple(m), dados) for c, m, dados in d["registros"]
                if isinstance(c, str) and isinstance(m, list) and len(m) == 4 and (dados is None or isinstance(dados, dict))}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}                               # sem cache: só fica mais lento, nunca menos seguro


def _gravar_registros(registros):
    if not _persistir_ligado():
        return
    arq = _arq_registros()
    try:
        arq.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=arq.parent, prefix=".visib-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"versao": 2, "registros": [[str(c), list(m), dados] for c, (m, dados) in registros.items()]},
                      f, ensure_ascii=False, separators=(",", ":"))
        os.chmod(tmp, 0o600)
        os.replace(tmp, arq)
    except OSError:
        try:
            os.unlink(tmp)
        except (OSError, UnboundLocalError):
            pass


def _descartar_inspecoes():
    global _ASSINATURA, _ACERVO
    _ASSINATURA = _ACERVO = None
    _INSPECOES.clear()


def _atualizar_acervo():
    """Refaz o acervo se as fontes mudaram. Coleta mexendo nos arquivos no meio: tenta de novo (as leituras já
    feitas ficam guardadas pela marca do arquivo, então a nova volta é rápida) antes de desistir."""
    global _ASSINATURA, _ACERVO, _REGISTROS, _GERACAO, _REGISTROS_CARREGADOS
    if not _REGISTROS_CARREGADOS:
        _REGISTROS, _REGISTROS_CARREGADOS = {**_carregar_registros(), **_REGISTROS}, True
    raizes_por_sigla = raizes_das_caixas()
    raizes = [(r / "caixa", r / "estado") for r in raizes_por_sigla.values()]
    try:
        for tentativa in range(3):
            assinatura = _assinatura_coletas(raizes)
            if assinatura == _ASSINATURA:
                return
            lidos = {}
            acervo = _ler_coletas(raizes_por_sigla, None, admin=False, registros=(_REGISTROS, lidos))
            if assinatura != _assinatura_coletas(raizes):     # coleta mexeu no meio: guarda o lido e tenta de novo
                _REGISTROS = {**_REGISTROS, **lidos}
                if tentativa == 2:
                    # Coleta longa em andamento (varredura): serve esta leitura (atrasada só em segundos, cada arquivo
                    # lido inteiro) sem tomá-la como definitiva: _ASSINATURA fica vazia e a próxima consulta confere.
                    _INSPECOES.clear()
                    _ASSINATURA, _ACERVO = None, acervo
                    _GERACAO += 1
                    return
                time.sleep(2)
                continue
            novos = any(_REGISTROS.get(c) is not v for c, v in lidos.items()) or len(lidos) != len(_REGISTROS)
            _INSPECOES.clear()
            _ASSINATURA, _ACERVO, _REGISTROS = assinatura, acervo, lidos
            _GERACAO += 1
            if novos:
                _gravar_registros(lidos)
            return
    except (OSError, ValueError):
        _descartar_inspecoes()
        raise


def aquecer():
    """Deixa o acervo pronto (chamado em segundo plano pelo robô: no início e depois das coletas)."""
    with _TRAVA_INSPECAO:
        _atualizar_acervo()


def _inspecao_completa(minhas, atuais, caixa_alvo, admin=False):
    # O perfil faz parte da chave: uma alteração de lotação vale mesmo sem mudanças nos arquivos.
    chave = frozenset(minhas), caixa_alvo
    with _TRAVA_INSPECAO:
        _atualizar_acervo()
        if admin:                               # o administrador vê tudo: mesmo acervo, nada oculto
            _, _, conhecidos, pastas = _ACERVO
            if atuais is not None:
                for sigla, destino in atuais.items():
                    destino.update(pastas.get(sigla, {}))
            presentes = conhecidos.get(caixa_alvo, ()) if caixa_alvo is not None else set().union(*conhecidos.values())
            return frozenset(), frozenset(presentes)
        if chave not in _INSPECOES:
            if len(_INSPECOES) >= 32:
                del _INSPECOES[next(iter(_INSPECOES))]
            _INSPECOES[chave] = _recortar(_ACERVO, minhas, caixa_alvo)
        ocultos, conhecidos = _INSPECOES[chave]
        _, _, _, pastas = _ACERVO
        if atuais is not None:
            for sigla, destino in atuais.items():
                destino.update(pastas.get(sigla, {}))
        return ocultos, conhecidos


def inspecionar_coletas(minhas, numero=None, atuais=None, caixa_alvo=None, *, admin=False):
    """Reaproveita a inspeção completa enquanto as fontes de visibilidade forem as mesmas."""
    if numero is None:
        return _inspecao_completa(minhas, atuais, caixa_alvo, admin=admin)
    acervo = _ler_coletas(raizes_das_caixas(), numero, admin=admin)
    if atuais is not None:
        for sigla, destino in atuais.items():
            destino.update(acervo[3].get(sigla, {}))
    return _recortar(acervo, minhas, caixa_alvo)


def _recortar(acervo, minhas, caixa_alvo):
    ocultaveis, permitidos, conhecidos, _ = acervo
    visiveis = set().union(*(permitidos.get(unidade, ()) for unidade in minhas))
    presentes = (conhecidos.get(caixa_alvo, ()) if caixa_alvo is not None
                 else set().union(*conhecidos.values()))
    return frozenset(ocultaveis - visiveis), frozenset(presentes)


def _ler_registro(arq, registros):
    try:
        st = arq.lstat()
        if not stat.S_ISREG(st.st_mode):
            return None
        if registros is None:
            return json.loads(arq.read_text(encoding="utf-8"))
        anteriores, lidos = registros
        marca = _marca(st)
        anterior = anteriores.get(arq)
        if anterior is not None and anterior[0] == marca:
            lidos[arq] = anterior
            return anterior[1]
        dados = json.loads(arq.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

    # Guarda somente os campos de visibilidade. Os textos e documentos podem ser grandes.
    if isinstance(dados, dict) and dados:
        campos = ("numero", "acesso_coletado", "acesso_restrito", "restrito", "em_caixa", "unidade", "nao_visualizado")
        pequeno = {campo: dados[campo] for campo in campos if campo in dados}
        pequeno.setdefault("numero", None)  # preserva o caso de registros legados não vazios
        if "andamentos" in dados:
            pequeno["andamentos"] = True
        dados = pequeno
    elif not isinstance(dados, dict):
        dados = None
    lidos[arq] = marca, dados
    return dados


def _ler_coletas(raizes, numero, *, admin, registros=None, estado_em_recuperacao=None):
    restritos, ilegiveis, estados_ilegiveis = set(), set(), set()
    permitidos, conhecidos, pastas = defaultdict(set), defaultdict(set), defaultdict(dict)
    alvo = so_digitos(numero) if numero is not None else None
    for sigla, raiz in raizes.items():
        saidos_estado = set()
        estado = raiz / "estado"
        if _pasta_local(estado):
            for arq in estado.iterdir():
                if arq.suffix != ".json":
                    continue
                chave = so_digitos(arq.stem)
                if (not _NOME_PROCESSO.fullmatch(arq.stem) or not 13 <= len(chave) <= 17
                        or (alvo is not None and chave != alvo)):
                    continue
                dados = _ler_registro(arq, registros)
                if not isinstance(dados, dict) or dados.get("acesso_coletado", "") is None:
                    if arq != estado_em_recuperacao:
                        estados_ilegiveis.add(chave)
                    continue
                prova = dados.get("acesso_coletado")
                if prova == "restrito":
                    restritos.add(chave)
                if prova in ("publico", "restrito") and so_digitos(str(dados.get("numero") or "")) == chave:
                    conhecidos[sigla].add(chave)
                if dados.get("em_caixa") is False:
                    saidos_estado.add(chave)
        caixa = raiz / "caixa"
        if not _pasta_local(caixa):
            continue
        recentes, completos = set(), set()
        melhores, restritos_na_caixa, sem_prova_publica = {}, set(), set()
        posse_restrita = set()
        destino = pastas[sigla]
        dias = (p for p in caixa.iterdir() if _DIA.fullmatch(p.name))
        for dia in sorted(dias, reverse=True):
            if not dia.is_dir() or dia.is_symlink():
                continue
            for pasta in dia.iterdir():
                chave = so_digitos(pasta.name)
                if ((alvo is not None and chave != alvo) or not 13 <= len(chave) <= 17
                        or not _NOME_PROCESSO.fullmatch(pasta.name)
                        or not (pasta.is_symlink() or pasta.is_dir())):
                    continue
                conhecidos[sigla].add(chave)
                reg = None if pasta.is_symlink() else _ler_registro(pasta / "dados.json", registros)
                if not isinstance(reg, dict) or not reg or (reg.get("numero") and so_digitos(str(reg["numero"])) != chave):
                    if chave not in recentes:
                        ilegiveis.add(chave)
                        sem_prova_publica.add(chave)
                    continue
                if "acesso_restrito" in reg and reg["acesso_restrito"] is None and chave not in recentes:
                    ilegiveis.add(chave)
                    sem_prova_publica.add(chave)
                # 2026-12-22 (auditoria): saída registrada no estado tira a posse gravada na coleta; não abre a mais ninguém.
                dona = reg.get("unidade") if chave in saidos_estado and reg.get("em_caixa") is not False else None
                if dona:
                    reg = {**reg, "em_caixa": False}
                recente = chave not in recentes
                completa = "andamentos" in reg and not reg.get("nao_visualizado")
                melhor = recente or (completa and chave not in completos)
                recentes.add(chave)
                if completa:
                    completos.add(chave)
                if melhor:
                    destino[chave] = pasta
                    if not admin:
                        melhores[chave] = pasta, reg, dona
                if not admin and (reg.get("acesso_restrito") or reg.get("restrito")):
                    restritos.add(chave)
                    restritos_na_caixa.add(chave)
                    if recente:
                        sem_prova_publica.add(chave)
                        if dona or (reg.get("em_caixa") is not False and reg.get("unidade")):
                            posse_restrita.add(chave)
                    if melhor and (recente or chave not in posse_restrita):
                        for unidade in _unidades_do_tramite(pasta, reg):
                            if dona in (None, unidade):
                                permitidos[unidade].add(chave)
        # A restrição histórica protege as cópias de outras caixas. Nesta caixa,
        # a melhor coleta disponível determina o trâmite que autoriza o acesso.
        for chave in restritos_na_caixa - sem_prova_publica:
            pasta, reg, dona = melhores[chave]
            if (reg.get("acesso_restrito", False) is not None
                    and not (reg.get("acesso_restrito") or reg.get("restrito"))):
                for unidade in _unidades_do_tramite(pasta, reg):
                    if dona in (None, unidade):
                        permitidos[unidade].add(chave)
    for numeros in permitidos.values():
        numeros.difference_update(estados_ilegiveis)
    return set() if admin else restritos | ilegiveis | estados_ilegiveis, permitidos, conhecidos, pastas


def historico_impede_prova_publica(numero, arq_estado):
    """Na recoleta, desconsidera só o estado ilegível que será recuperado."""
    ocultaveis, _, _, _ = _ler_coletas(
        raizes_das_caixas(), numero, admin=False, estado_em_recuperacao=arq_estado)
    return so_digitos(numero) in ocultaveis


class InspecaoIndisponivel(OSError):
    """Sem um recorte confirmado, a exportação deve aguardar."""


def filtro_caixas(siglas):
    """Acervo exportável. Registros sem coleta que comprove a visibilidade ficam de fora."""
    perfis = sei_unidades.perfis()
    unidades = {perfis[s]["sei"] for s in siglas if s in perfis}
    for tentativa in range(2):
        try:
            ocultos, conhecidos = inspecionar_coletas(unidades)
            break
        except (OSError, ValueError) as erro:
            if tentativa or isinstance(erro, ValueError):
                raise InspecaoIndisponivel("Não consegui confirmar a visibilidade das coletas") from erro
    visiveis = conhecidos - ocultos

    def pode_ver(numero):
        return so_digitos(str(numero or "")) in visiveis

    pode_ver.ocultos = ocultos
    pode_ver.visiveis = visiveis
    return pode_ver


def filtro_restritos(proprio="", siglas=()):
    """pode_ver que só barra processo restrito ou ilegível (nunca o próprio), para o que vai à análise.
    Com `siglas`, passa também o restrito a que essas unidades têm acesso."""
    perfis = sei_unidades.perfis() if siglas else {}
    return filtro_sem(set(inspecionar_coletas({perfis[s]["sei"] for s in siglas})[0]) - {so_digitos(str(proprio))})


def filtro_sem(ocultos):
    def pode_ver(numero):
        return so_digitos(str(numero or "")) not in ocultos

    pode_ver.ocultos = ocultos
    return pode_ver


def sem_referencias(texto, pode_ver):
    if pode_ver is None or not isinstance(texto, str):
        return texto
    # Remove referências formatadas a números de processo fora do recorte.
    return NUMERO_SEI.sub(lambda m: m[0] if pode_ver(m[0]) or (m[0].isdigit() and m[0] not in getattr(pode_ver, "ocultos", ())) else "[…]", texto)


def limpar_dados(valor, pode_ver):
    """Remove referências textuais cruzadas antes de montar gráficos, tabelas e legendas."""
    if pode_ver is None:
        return valor
    if isinstance(valor, dict):
        return {chave: limpar_dados(item, pode_ver) for chave, item in valor.items()}
    if isinstance(valor, list):
        return [limpar_dados(item, pode_ver) for item in valor]
    if isinstance(valor, tuple):
        return tuple(limpar_dados(item, pode_ver) for item in valor)
    return sem_referencias(valor, pode_ver)
