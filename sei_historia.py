"""História do caso a partir das coletas locais das unidades."""
import re
from datetime import datetime
from html import escape
from pathlib import PureWindowsPath

import sei_resumo as R
import sei_unidades as U
from sei_docs import numero_sei
from sei_visibilidade import NUMERO_SEI, filtro_restritos

CABECALHO = "HISTÓRIA DO CASO (montada pelo robô com os dados do SEI; confira o documento antes de citar)"
REGRA = ("Caminho interno do servidor não vai em minuta para fora da SEINFRA. "
         "Se a resposta depender de algo já feito, diga o que foi feito, em qual processo (número completo, sem prefixo) "
         "e em qual documento (tipo e número/ano seguidos do nº SEI entre parênteses, mesmo ao repetir a citação). "
         "Não refaça o que já foi respondido.")


def visivel(valor, pode_ver):
    return pode_ver is None or all(pode_ver(R.formatar_numero(m[0])) for m in NUMERO_SEI.finditer(valor))


def pedidos_arquivos(analise, pode_ver=None):
    caminhos = []
    itens = analise.get("arquivos_necessarios")
    if not isinstance(itens, list):
        return []
    for item in itens:
        caminho = item.get("caminho") if isinstance(item, dict) else None
        if (isinstance(caminho, str) and caminho.strip() and not item.get("restrito")
                and visivel(caminho, pode_ver) and caminho not in caminhos):
            caminhos.append(caminho)
    return caminhos[:3]


def avisos_arquivos(caminhos):
    return "\n".join(f"📂 Preciso deste arquivo para responder: <b>{escape(PureWindowsPath(c).name)}</b> · "
                     f"<code>{escape(c)}</code> — baixe do servidor e mande aqui" for c in caminhos)


def _coletas(numeros):
    for sigla, raiz in R.raizes_das_caixas().items():
        if not (raiz / "caixa").is_dir():
            continue
        with U.usar(sigla):
            for recente in R._ultimas_pastas(numeros).values():
                pasta, reg, a, _ = R._carregar_pasta(recente)
                if pasta:
                    yield sigla, pasta, reg, a


def _eventos(sigla, reg, a, pode_ver):
    eventos = []

    def incluir(data, tipo, que, quem="", documento="", *, assinado=False):
        if visivel(" ".join((que, quem or "", documento)), pode_ver):
            eventos.append(dict(data=data or "", caixa=sigla, processo=reg["numero"], tipo=tipo,
                                que=que, quem=quem or "", documento=documento, sei=numero_sei(documento),
                                assinado=assinado))

    prod = reg.get("producao_unidade") or {}
    chegada = reg.get("data_chegada") or prod.get("desde")
    if chegada:
        incluir(chegada, "chegada", "Chegou à caixa", reg.get("remetente_nome") or reg.get("remetente_unidade"))
    for doc in [*prod.get("anteriores", []), *prod.get("atual", [])]:
        if doc.get("cancelado"):
            continue
        quem = (doc.get("situacao") or "").partition(" por ")[2]
        incluir(doc.get("data"), "producao", "Documento assinado" if doc.get("assinado") else "Produzido (sem assinatura)",
                quem, doc["nome"], assinado=bool(doc.get("assinado")))
    ref = R.texto(a.get("documento_pedido"))
    if ref:
        nome, _, data = ref.partition(", de ")
        sei = numero_sei(nome)
        doc = next((d for d in reg.get("documentos", []) if sei and numero_sei(d.get("nome")) == sei), {})
        incluir(doc.get("data") or data, "pedido", "Pedido", doc.get("unidade_geradora") or doc.get("sigla"), nome)
    atr = reg.get("atribuicao") or {}
    quem = atr.get("atribuido_a") or reg.get("atribuido_a")
    desde = atr.get("atribuido_desde")
    for linha in (atr.get("historico") or "").splitlines():
        data, _, ato = linha.partition(": ")
        if R.data_flex(data) and (not quem or data != desde):
            acao, _, autor = ato.rpartition(" por ")
            incluir(data, "atribuicao", acao or ato, autor if acao else "")
    if quem:
        incluir(desde, "atribuicao", "Atribuído a", R.nome_curto(quem))
    saida = R.saida_corrigida(reg.get("saida") or {})
    if saida:
        incluir(saida.get("data"), "saida", saida.get("acao") or "Saiu da caixa",
                saida.get("usuario_nome") or saida.get("usuario"), saida.get("documento") or "")
    return eventos


def historia(numero, *, pode_ver=None):
    numero = R.formatar_numero(numero)
    if not R.PROC_NUM.fullmatch(numero) or (pode_ver is not None and not pode_ver(numero)):
        return {}
    ativa = U.ativa()
    proprias = sorted(_coletas([numero]), key=lambda c: c[0] != ativa)
    if not proprias:
        return {}
    candidatos, automaticos = [], []
    for sigla, _, reg, a in proprias:
        candidatos.extend(a.get("relacionados") or [])
        candidatos.extend(reg.get("relacionados_sei") or [])
        with U.usar(sigla):
            automaticos.extend(r for r in R.relacionados_auto(numero) if r.get("tipo") == "mesmo caso")
    ligados, possiveis = [], []
    for i, item in enumerate(candidatos + automaticos):
        valor = item.get("processo") if isinstance(item, dict) else item
        if not isinstance(valor, str):
            continue
        n = R.formatar_numero(valor)
        if (R.PROC_NUM.fullmatch(n) and n != numero and n not in ligados and (pode_ver is None or pode_ver(n))):
            ligados.append(n)
            if i >= len(candidatos):
                possiveis.append(n)
            if len(ligados) == 8:
                break
    _, _, reg, a = proprias[0]
    pedido = R.texto(a.get("pedido")) or reg.get("especificacao") or ""
    falta = [p for p in a.get("pendencias") or [] if isinstance(p, str) and visivel(p, pode_ver)]
    eventos, responsaveis, pistas = [], [], []
    outras = list(_coletas(ligados)) if ligados else []
    for sigla, pasta, dados, analise in proprias + outras:
        eventos.extend(_eventos(sigla, dados, analise, pode_ver))
        quem = (dados.get("atribuicao") or {}).get("atribuido_a") or dados.get("atribuido_a")
        if dados.get("em_caixa", True) and quem and visivel(quem, pode_ver):
            responsaveis.append(f"{R.nome_curto(quem)} ({sigla} · {dados['numero']})")
        servidor = R.ler_json(pasta / "servidor_arquivos.json")
        itens = servidor.get("itens") if isinstance(servidor, dict) else []
        for it in [*R.pistas_cruzadas(dados["numero"]), *(itens or [])]:
            caminho = it.get("caminho") if isinstance(it, dict) else ""
            if caminho and not it.get("restrito") and R._pista_visivel(it, pode_ver) and caminho not in pistas:
                pistas.append(caminho)
    eventos.sort(key=lambda e: R.data_flex(e["data"]) or datetime.min, reverse=True)
    return dict(numero=numero, ligados=ligados, pedido=pedido if visivel(pedido, pode_ver) else "",
                falta=" · ".join(falta), responsaveis=responsaveis, pistas=pistas, eventos=eventos,
                arquivos=pedidos_arquivos(a, pode_ver), possiveis=possiveis)


def _montar(caso, cabecalho, limite, *, html):
    eventos = caso["eventos"]
    feito = next((f"{e['que']} · {e['documento']} · {e['processo']} ({e['caixa']})"
                  + (" · possível mesmo caso" if e["processo"] in caso["possiveis"] else "")
                  for e in eventos if e["documento"] and (e["tipo"] == "saida" or e["assinado"])), "")

    def campo(rotulo, valor, tamanho):
        valor = R.curto(valor, tamanho) or "sem informação"
        if html:
            while len(escape(valor)) > tamanho + 30:
                valor = R.curto(valor, len(valor) * 3 // 4)
            return f"{rotulo[0]} <b>{rotulo[2:]}</b> · {escape(valor)}"
        return f"{rotulo[2:]} · {valor}"

    linhas = [cabecalho, campo("📄 O que foi pedido", caso["pedido"], 250),
              campo("✅ O que já foi feito", feito, 190), campo("⏳ O que falta", caso["falta"], 240),
              campo("👤 Com quem está", " · ".join(caso["responsaveis"]), 230),
              campo("📂 Onde estão os arquivos", " · ".join(caso["pistas"][:3]), 400)]
    if html:
        for c in caso["arquivos"]:
            aviso = avisos_arquivos([c])
            if len("\n".join(linhas)) + len(aviso) < limite - 300:
                linhas.append(aviso)
    linhas.append("\n<b>Linha do tempo</b>" if html else "\nLinha do tempo")
    grupos = {}
    restantes = len(eventos)
    espaco = limite - len("\n".join(linhas)) - 32
    for e in eventos:
        n = e["processo"]
        linha = " · ".join(filter(None, (e["data"] or "sem data", e["caixa"], e["que"],
                                         e["documento"], R.curto(e["quem"], 90))))
        if html:
            linha = escape(linha)
        if n not in grupos:
            titulo = f"<b>{n}</b>" if html else n
            if n in caso["possiveis"]:
                titulo += " · possível mesmo caso"
            linha = titulo + "\n" + linha
        if len(linha) + 1 > espaco:
            break
        grupos.setdefault(n, []).append(linha)
        espaco -= len(linha) + 1
        restantes -= 1
    for grupo in grupos.values():
        linhas.extend(grupo)
    if restantes:
        linhas.append(f"… e mais {restantes}")
    if not eventos:
        linhas.append("Sem eventos registrados.")
    return "\n".join(linhas)


def tela(numero, *, pode_ver=None):
    from jasei import nucleo as N

    caso = historia(numero, pode_ver=pode_ver)
    if not caso:
        return "🕰️ Sem história disponível.", False
    identificacao = N.identificacao_processo(caso["numero"])
    if len(identificacao) > 700 or not visivel(identificacao, pode_ver):
        identificacao = R.numero_clicavel(caso["numero"])
    return _montar(caso, "🕰️ <b>História do caso</b>\n" + identificacao, 3800, html=True), bool(caso["arquivos"])


def texto(numero, *, pode_ver=None):
    return tela(numero, pode_ver=pode_ver)[0]


def para_ia(numero):
    caso = historia(numero, pode_ver=filtro_restritos(numero))
    if not caso or not any(caso[k] for k in ("pedido", "falta", "eventos", "pistas")):
        return ""
    return _montar(caso, CABECALHO + "\n" + caso["numero"], 3499 - len(REGRA), html=False) + "\n" + REGRA
