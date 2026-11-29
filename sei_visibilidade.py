"""Política histórica compartilhada pelos canais que entregam dados de processos."""
import ctypes
import json
import os
import re
import stat
import struct
import threading
from collections import defaultdict

import sei_unidades
from sei_texto import so_digitos

_DIA = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_NOME_PROCESSO = re.compile(r"[0-9._-]+")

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


class _MudancasColetas:
    """Observa o acervo local do Linux, inclusive sobrescritas que não alteram o mtime das pastas."""

    _evento = struct.Struct("iIII")
    _libc = ctypes.CDLL(None, use_errno=True)
    # MODIFY, ATTRIB, CLOSE_WRITE, MOVED_FROM/TO, CREATE, DELETE, DELETE_SELF, MOVE_SELF.
    _alteracoes = 0xFCE
    _somente_pasta_local = 0x03000000  # IN_ONLYDIR | IN_DONT_FOLLOW

    def __init__(self, raizes):
        self.fd = self._libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        self._verificar(self.fd)
        self._pastas = {}
        try:
            for caixa, estado in raizes:
                if _pasta_local(estado):
                    self._vigiar(estado, "estado")
                if _pasta_local(caixa):
                    self._vigiar(caixa, "caixa")
                    for dia in caixa.iterdir():
                        if _DIA.fullmatch(dia.name) and _pasta_local(dia):
                            self._vigiar(dia, "dia")
                            for pasta in dia.iterdir():
                                if _NOME_PROCESSO.fullmatch(pasta.name) and _pasta_local(pasta):
                                    self._vigiar(pasta, "processo")
        except BaseException:
            self.fechar()
            raise

    @staticmethod
    def _verificar(retorno):
        if retorno < 0:
            erro = ctypes.get_errno()
            raise OSError(erro, os.strerror(erro))

    def _vigiar(self, pasta, tipo):
        descritor = self._libc.inotify_add_watch(
            self.fd, os.fsencode(pasta), self._alteracoes | self._somente_pasta_local)
        self._verificar(descritor)
        self._pastas[descritor] = tipo

    def fechar(self):
        os.close(self.fd)

    def mudou(self):
        try:
            while eventos := os.read(self.fd, 65536):
                pos = 0
                while pos < len(eventos):
                    descritor, mascara, _, tamanho = self._evento.unpack_from(eventos, pos)
                    pos += self._evento.size
                    nome = os.fsdecode(eventos[pos:pos + tamanho].split(b"\0", 1)[0])
                    pos += tamanho
                    # Perda da pasta vigiada, desmontagem ou fila excedida.
                    if not nome or mascara & 0xE000:
                        return True
                    tipo = self._pastas[descritor]
                    if ((tipo == "processo" and nome in ("dados.json", "andamentos.txt"))
                            or (tipo == "dia" and _NOME_PROCESSO.fullmatch(nome))
                            or (tipo == "caixa" and _DIA.fullmatch(nome))
                            or (tipo == "estado" and nome.endswith(".json")
                                and _NOME_PROCESSO.fullmatch(nome[:-5]))):
                        return True
        except BlockingIOError:
            return False
        return True


_TRAVA_INSPECAO = threading.Lock()
_ASSINATURA = None
_MUDANCAS = None
_ACERVO = None
_REGISTROS = {}
_INSPECOES = {}


def _assinatura_raizes(raizes):
    assinatura = []
    for caixa, estado in raizes:
        for pasta in (caixa, estado):
            st = _pasta_local(pasta)
            assinatura.append((pasta, st.st_dev, st.st_ino) if st else (pasta, None, None))
    return tuple(assinatura)


def _descartar_inspecoes():
    global _MUDANCAS, _ASSINATURA, _ACERVO
    if _MUDANCAS is not None:
        _MUDANCAS.fechar()
    _MUDANCAS = _ASSINATURA = _ACERVO = None
    _INSPECOES.clear()


def _inspecao_completa(minhas, atuais, caixa_alvo):
    global _MUDANCAS, _ASSINATURA, _ACERVO, _REGISTROS
    # O perfil faz parte da chave: uma alteração de lotação vale mesmo sem mudanças nos arquivos.
    chave = frozenset(minhas), caixa_alvo
    with _TRAVA_INSPECAO:
        raizes_por_sigla = raizes_das_caixas()
        raizes = [(r / "caixa", r / "estado") for r in raizes_por_sigla.values()]
        assinatura = _assinatura_raizes(raizes)
        if assinatura != _ASSINATURA or _MUDANCAS.mudou():
            _descartar_inspecoes()
            _MUDANCAS = _MudancasColetas(raizes)
            _ASSINATURA = assinatura
        if _ACERVO is None:
            lidos = {}
            acervo = _ler_coletas(raizes_por_sigla, None, admin=False, registros=(_REGISTROS, lidos))
            if _MUDANCAS.mudou() or assinatura != _assinatura_raizes(raizes):
                _descartar_inspecoes()
                raise OSError("Coletas mudaram durante a inspeção de visibilidade")
            _ACERVO, _REGISTROS = acervo, lidos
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
    if numero is None and not admin:
        return _inspecao_completa(minhas, atuais, caixa_alvo)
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
        marca = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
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


def _ler_coletas(raizes, numero, *, admin, registros=None):
    restritos, ilegiveis = set(), set()
    permitidos, conhecidos, pastas = defaultdict(set), defaultdict(set), defaultdict(dict)
    alvo = so_digitos(numero) if numero is not None else None
    for sigla, raiz in raizes.items():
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
                if not isinstance(dados, dict):
                    ilegiveis.add(chave)
                    continue
                prova = dados.get("acesso_coletado")
                if prova == "restrito":
                    restritos.add(chave)
                if prova in ("publico", "restrito") and so_digitos(str(dados.get("numero") or "")) == chave:
                    conhecidos[sigla].add(chave)
        caixa = raiz / "caixa"
        if not _pasta_local(caixa):
            continue
        recentes, completos, posse_restrita = set(), set(), set()
        destino = pastas[sigla]
        dias = (p for p in caixa.iterdir() if _DIA.fullmatch(p.name))
        for dia in sorted(dias, reverse=True):
            if not dia.is_dir() or dia.is_symlink():
                continue
            for pasta in dia.iterdir():
                chave = so_digitos(pasta.name)
                if ((alvo is not None and chave != alvo) or not 13 <= len(chave) <= 17
                        or not _NOME_PROCESSO.fullmatch(pasta.name) or not pasta.is_dir()):
                    continue
                conhecidos[sigla].add(chave)
                reg = None if pasta.is_symlink() else _ler_registro(pasta / "dados.json", registros)
                if not isinstance(reg, dict) or not reg or (reg.get("numero") and so_digitos(str(reg["numero"])) != chave):
                    if chave not in recentes:
                        ilegiveis.add(chave)
                    continue
                if "acesso_restrito" in reg and reg["acesso_restrito"] is None and chave not in recentes:
                    ilegiveis.add(chave)
                recente = chave not in recentes
                completa = "andamentos" in reg and not reg.get("nao_visualizado")
                melhor = recente or (completa and chave not in completos)
                recentes.add(chave)
                if completa:
                    completos.add(chave)
                if melhor:
                    destino[chave] = pasta
                if not admin and (reg.get("acesso_restrito") or reg.get("restrito")):
                    restritos.add(chave)
                    if recente and reg.get("em_caixa") is not False and reg.get("unidade"):
                        posse_restrita.add(chave)
                    if melhor and (recente or chave not in posse_restrita):
                        for unidade in _unidades_do_tramite(pasta, reg):
                            permitidos[unidade].add(chave)
    return set() if admin else restritos | ilegiveis, permitidos, conhecidos, pastas


def filtro_caixas(siglas):
    """Acervo exportável. Registros sem coleta que comprove a visibilidade ficam de fora."""
    perfis = sei_unidades.perfis()
    unidades = {perfis[s]["sei"] for s in siglas if s in perfis}
    ocultos, conhecidos = inspecionar_coletas(unidades)
    visiveis = conhecidos - ocultos

    def pode_ver(numero):
        return so_digitos(str(numero or "")) in visiveis

    pode_ver.ocultos = ocultos
    pode_ver.visiveis = visiveis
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
