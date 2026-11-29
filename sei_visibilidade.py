"""Política histórica compartilhada pelos canais que entregam dados de processos."""
import json
import re
from pathlib import Path

import sei_unidades
from sei_texto import so_digitos

NUMERO_SEI = re.compile(r"(?<![0-9])(?:[0-9]{2}[._][0-9]{1,2}[._][0-9]{9}[-_][0-9]|[0-9]{13,17})(?![0-9])")


def tramitou_em(pasta, reg, unidades_sei):
    if reg.get("em_caixa") is not False and reg.get("unidade"):
        return reg["unidade"] in unidades_sei
    try:
        with (Path(pasta) / "andamentos.txt").open(encoding="utf-8") as linhas:
            for linha in linhas:
                campos = linha.split("|", 2)
                if len(campos) > 1 and campos[1].strip() in unidades_sei:
                    return True
        return False
    except (OSError, UnicodeError):
        return False


def raizes_das_caixas():
    base = sei_unidades.BASE
    return {sigla: base if sigla == sei_unidades.PADRAO else base / "unidades" / sigla
            for sigla in sei_unidades.perfis()}


def inspecionar_coletas(minhas, numero=None, atuais=None, caixa_alvo=None, *, admin=False):
    """Permissões pelo histórico, com a mesma leitura para Telegram e Pergunte."""
    from sei_texto import so_digitos

    restritos, permitidos, ilegiveis, conhecidos = set(), set(), set(), set()
    alvo = so_digitos(numero) if numero is not None else None
    for sigla, raiz in raizes_das_caixas().items():
        estado = raiz / "estado"
        if estado.is_dir():
            for arq in estado.glob("*.json"):
                chave = so_digitos(arq.stem)
                if (not re.fullmatch(r"[0-9._-]+", arq.stem) or not 13 <= len(chave) <= 17
                        or (alvo is not None and chave != alvo)):
                    continue
                try:
                    dados = json.loads(arq.read_text(encoding="utf-8")) if not arq.is_symlink() else None
                except (OSError, ValueError):
                    dados = None
                if not isinstance(dados, dict):
                    ilegiveis.add(chave)
                    continue
                prova = dados.get("acesso_coletado")
                if prova == "restrito":
                    restritos.add(chave)
                if (prova in ("publico", "restrito") and so_digitos(str(dados.get("numero") or "")) == chave
                        and (caixa_alvo is None or caixa_alvo == sigla)):
                    conhecidos.add(chave)
        caixa = raiz / "caixa"
        if caixa.is_symlink():
            raise ValueError(f"Raiz de caixa inesperada: {caixa}")
        if not caixa.exists():
            continue
        recentes, completos, posse_restrita = set(), set(), set()
        destino = atuais.get(sigla) if atuais is not None else None
        dias = (p for p in caixa.iterdir() if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", p.name))
        for dia in sorted(dias, reverse=True):
            if not dia.is_dir() or dia.is_symlink():
                continue
            for pasta in dia.iterdir():
                chave = so_digitos(pasta.name)
                if ((alvo is not None and chave != alvo) or not 13 <= len(chave) <= 17
                        or not re.fullmatch(r"[0-9._-]+", pasta.name) or not pasta.is_dir()):
                    continue
                if caixa_alvo is None or caixa_alvo == sigla:
                    conhecidos.add(chave)
                arq = pasta / "dados.json"
                try:
                    reg = json.loads(arq.read_text(encoding="utf-8")) if not (
                        pasta.is_symlink() or arq.is_symlink()) else None
                except (OSError, ValueError):
                    reg = None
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
                if melhor and destino is not None:
                    destino[chave] = pasta
                if not admin and (reg.get("acesso_restrito") or reg.get("restrito")):
                    restritos.add(chave)
                    if recente and reg.get("em_caixa") is not False and reg.get("unidade"):
                        posse_restrita.add(chave)
                    if melhor and (recente or chave not in posse_restrita) and tramitou_em(pasta, reg, minhas):
                        permitidos.add(chave)
    ocultos = set() if admin else ((restritos | ilegiveis) - permitidos)
    return ocultos, conhecidos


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
