"""Fila do administrador e respostas das caixas, a partir das coletas locais."""
import hashlib
import json
import threading
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import sei_resumo as R
import sei_unidades as U
from sei_texto import so_digitos
import jasei.nucleo as N
import jasei.usuarios as US

CAIXAS = ("DIRPPO", "GEREST", "GERCON", "GERAAM")
PERIODOS = (1, 7, 30)
_TRAVA = threading.Lock()


_ASSINADOS = {}                                   # (pasta, documento) → assinado: a pasta de uma coleta não muda


def _sem_assinatura(estado, documento):
    """O documento da saída está na produção da unidade sem assinatura ou cancelado (fora dela, vale a saída)."""
    chave = estado.get("pasta") or "", documento
    if chave not in _ASSINADOS:
        prod = R.ler_json(Path(chave[0]) / "dados.json").get("producao_unidade") if chave[0] else None
        docs = [d for k in ("anteriores", "atual") for d in ((prod or {}).get(k) or [])]
        achado = next((d for d in docs if R.so_digitos(d.get("nome")) == R.so_digitos(documento)), None)
        _ASSINADOS[chave] = bool(achado and (achado.get("cancelado") or not achado.get("assinado")))
    return _ASSINADOS[chave]


def respondidos(hoje, pode_ver=None):
    contagem = Counter()
    vistos, fora = set(), set()
    for arq in R.estado_dir().glob("[0-9]*.json"):
        estado = R.ler_json(arq)
        if not isinstance(estado, dict):
            continue
        numero = so_digitos(estado.get("numero") or arq.stem)
        if pode_ver and not pode_ver(numero):
            continue
        atual = None
        if estado.get("em_caixa") is False:
            fora.add(numero)
            atual = estado.get("saida")
        for s in (atual, estado.get("ultima_saida")):
            if not s:
                continue
            como = (s.get("como") or s.get("acao") or "").lower()
            if como and not como.startswith(("enviad", "conclu")):
                continue
            quando = R.data_flex(s.get("data"))
            if not quando or (numero, quando) in vistos:
                continue
            vistos.add((numero, quando))
            idade = (hoje - quando.date()).days
            s = R.saida_corrigida(s)
            if not 0 <= idade < 2 * PERIODOS[-1]:
                continue
            documento = (s.get("documento") or "").strip()
            sem = bool(s.get("sem_documento") or not documento or _sem_assinatura(estado, documento))
            for dias in PERIODOS:
                if 0 <= idade < 2 * dias:
                    contagem[dias, idade >= dias, sem] += 1
    return contagem, fora


def resumo(c):
    return (f"✅ Respondidos: {c[1, False, False]} hoje · {c[7, False, False]} em 7 dias · "
            f"{c[30, False, False]} em 30 dias")


def painel(contagens):
    linhas = ["📊 <b>Respondidos</b>", "Documento da unidade assinado e processo enviado ou concluído.",
              "Entre parênteses, o período anterior."]
    for sigla, c in contagens.items():
        linhas += ["", f"📍 <b>{sigla}</b>"]
        for d in PERIODOS:
            periodo = "Hoje" if d == 1 else f"{d} dias"
            linhas.append(f"{periodo} · ✅ {c[d, False, False]} ({c[d, True, False]}) · "
                          f"saíram sem documento assinado: {c[d, False, True]} ({c[d, True, True]})")
    return "\n".join(linhas)


@dataclass
class Item:
    grupo: int
    sigla: str
    dig: str
    prazo: date | None
    linha: dict

    def ordem(self, hoje):
        chegada = R.data_flex(self.linha.get("Chegada na unidade")) or datetime.max
        prioridade = R.ORDEM_PRIORIDADE.get(self.linha["_prio"], 3)
        # 29/12/2026: o que ainda vai vencer vem antes; vencido há anos esconderia o prazo de amanhã.
        falta = (self.prazo - hoje).days if self.prazo else None
        prazo = (2, 0) if falta is None else (0, falta) if falta >= 0 else (1, -falta)
        return self.grupo, prazo, prioridade, chegada, self.dig


def ordenar(caixas, matricula, hoje=None):
    itens = []
    for grupo, sigla in enumerate(CAIXAS, 1):
        for v in caixas.get(sigla, []):
            dono = v["_atribuido_a"]
            meu = bool(matricula and R._matricula(dono) == matricula.lower())
            if dono and not meu:
                continue
            documento = v.get(R.CHAVE_SITUACAO_UNIDADE) or ""
            if "pronto, assinado e enviado" in documento.lower():
                continue
            datas = (v["_prazo_externo"], (v["_prazo"] or {}).get("_data"))
            prazo = min(filter(None, datas), default=None)
            if not meu and not prazo and v["_prioridade_motivo"] not in R.MOTIVOS_ALTA:
                continue
            itens.append(Item(0 if meu else grupo, sigla, so_digitos(v["Processo"]), prazo, v))
    fila = {}
    for item in sorted(itens, key=lambda i: i.ordem(hoje or date.today())):
        fila.setdefault(item.dig, item)
    return list(fila.values())


def _marca(item):
    v = item.linha
    # Uma nova leitura sem mudança no processo não desfaz o pulo.
    dados = [item.sigla, item.prazo, v["_atribuido_a"], v["_prioridade_motivo"], v.get("_ult_and"), v.get("Documentos"),
             v.get("_etapa"), v.get("_pedido"), v.get("_nao_vis"), v.get(R.CHAVE_SITUACAO_UNIDADE)]
    return hashlib.sha256(json.dumps(dados, sort_keys=True, default=str).encode()).hexdigest()


def filtrar_pulados(fila, chat, acao, hoje):
    arq = U.estado("_minha_fila.json")
    with _TRAVA:
        dados = R.ler_json_estrito(arq)
        anterior = dados.get(str(chat), {})
        pulados = anterior.get("pulados", {}) if anterior.get("dia") == hoje.isoformat() and acao != "voltar" else {}
        visiveis, manter = [], {}
        pos = int(acao) if acao.isdigit() else 0
        for item in fila:
            dig = item.dig
            if acao == f"pular:{item.sigla}:{dig}":
                pos = len(visiveis)
                manter[dig] = _marca(item)
            elif dig in pulados and pulados[dig] == _marca(item):
                manter[dig] = pulados[dig]
            else:
                visiveis.append(item)
        if manter or anterior:
            dados[str(chat)] = {"dia": hoje.isoformat(), "pulados": manter}
            if dados[str(chat)] != anterior:
                N._gravar_json_atomico(arq, dados)
    return visiveis, min(pos, len(visiveis) - 1), bool(manter)


def tela(fila, pos, chat, hoje):
    from jasei import menu as MN
    from jasei import pensar as PJ

    item = fila[pos]
    sigla, dig, prazo, v = item.sigla, item.dig, item.prazo, item.linha
    trocou = US.unidade_ativa_de(chat) != sigla
    with U.usar(sigla):
        identificacao = N.identificacao_processo(v["Processo"])
    if trocou:
        PJ.sair(chat)
        MN.ativar_caixa(sigla)
    grupo = "Atribuídos a mim" if not item.grupo else f"Prazos e cobranças da {sigla}"
    pedido = v.get("_pedido") or v.get("Pedido") or ("Ainda não visualizado" if v.get("_nao_vis") else "Pedido não identificado")
    quando = f"{prazo:%d/%m/%Y}" if prazo else "sem data informada"
    if prazo and prazo < hoje:
        quando = f"⚠️ <b>Vencido em {quando}</b>"
    doc = v.get(R.CHAVE_SITUACAO_UNIDADE) or "Situação do documento desconhecida"
    linhas = [f"▶️ <b>Minha fila · {pos + 1} de {len(fila)}</b>", grupo, "", identificacao, "",
              f"📄 {R.h(R.curto(pedido, 220))}", f"📅 Prazo: {quando}",
              f"👤 {'Com você' if v['_atribuido_a'] else 'Sem responsável'}",
              f"📍 {'Caixa trocada para ' if trocou else ''}{sigla}", f"📝 {R.h(R.curto(doc, 180))}"]
    botoes = [[N.b("✍️ Responder", f"rg:{dig}:{sigla}"), N.b("🗂️ Cartão", f"pc:{dig}")],
              [N.b("🕰️ História", f"hc:{dig}:{sigla}"), N.b("❌ Está errado", f"er:{dig}:{sigla}")]]
    navegar = [N.b("⏭️ Pular", f"mf2:pular:{sigla}:{dig}")]
    if pos:
        navegar.insert(0, N.b("◀️ Anterior", f"mf2:{pos - 1}"))
    if pos + 1 < len(fila):
        navegar.append(N.b("▶️ Próximo", f"mf2:{pos + 1}"))
    return "\n".join(linhas), botoes + [navegar]


def mostrar(acao="", msg_id=None):
    chat, hoje = N.chat_atual(), date.today()
    pode_ver = US.filtro_processos(chat)
    unidades = US.unidades_do_chat(chat)
    contagens, caixas = {}, {}
    for sigla in CAIXAS:
        if sigla in unidades:
            with U.usar(sigla):
                contagens[sigla], fora = respondidos(hoje, pode_ver)
                if acao != "resp":
                    # A lista rápida pode ser anterior à saída já registrada no estado.
                    linhas = R.linhas_visiveis(R.processos_na_caixa(rapido=True), pode_ver)
                    caixas[sigla] = [v for v in linhas if so_digitos(v["Processo"]) not in fora]
    if acao == "resp":
        texto, botoes = painel(contagens), []
        voltar = N.b("▶️ Minha fila", "mf2:")
    else:
        itens = ordenar(caixas, US.quem_sou(chat)["matricula"], hoje)
        fila, pos, pulados = filtrar_pulados(itens, chat, acao, hoje)
        texto, botoes = tela(fila, pos, chat, hoje) if fila else ("✅ Sua fila está vazia.", [])
        texto = resumo(sum(contagens.values(), Counter())) + "\n\n" + texto
        if pulados:
            botoes.append([N.b("↩️ Trazer os pulados de volta", "mf2:voltar")])
        voltar = N.b("📊 Respondidos", "mf2:resp")
    teclado = {"inline_keyboard": botoes + [[voltar, N.b("🏠 Início", "aj:inicio")]]}
    if msg_id:
        N.editar(msg_id, texto, botoes=teclado)
    else:
        N.enviar(texto, html=True, botoes=teclado)
