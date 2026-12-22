"""Resolução de caixa. O universo vem das listas conferidas, nunca da soma de movimentos."""
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
from pathlib import Path
import re

import sei_unidades
from sei_arquivo import gravar_atomico
from sei_visibilidade import limpar_dados

GRUPOS = ("Revisão externa", "Ciência e conclusão", "A conferir", "Internos pendentes")
ABERTO = "Em aberto"
INCERTO = "Ausência a conferir"


def ler(arq):
    try:
        return json.loads(arq.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def registrar(estado, lista):
    """Uma foto no início do dia e outra a cada mudança de composição."""
    pasta = estado / "resolucao"
    pasta.mkdir(mode=0o700, exist_ok=True)
    try:
        anterior = ler(estado / "_ordem_conferida.json")
    except ValueError:                     # ilegível: a conferência de agora a substitui
        anterior = {}
    fotos = [lista]
    if anterior and not any(pasta.glob("*.json")):
        fotos.insert(0, anterior)
    if anterior.get("em", "")[:10] == lista["em"][:10] and anterior["ordem"] == lista["ordem"]:
        fotos.pop()
    for foto in fotos:
        nome = datetime.fromisoformat(foto["em"]).strftime("%Y%m%d-%H%M%S%f")
        arq = pasta / (nome + ".json")
        gravar_atomico(arq, json.dumps(foto, ensure_ascii=False), modo=0o600)


@dataclass(frozen=True)
class Item:
    numero: str
    origem: str
    primeira: str
    ultima: str
    coluna: str
    assunto: str
    situacao: str
    grupo: str = ""
    proposta: str = ""
    destino: str = ""
    documento: str = ""
    prioridade: str = ""
    prazo: str = ""
    alerta: str = ""
    data_saida: str = ""
    destino_real: str = ""
    evidencia: str = ""
    minuta: bool = False
    prazo_minuta: str = ""
    anotacao: str = ""


@dataclass
class Rodada:
    unidade: str
    inicio: str
    fim: str
    itens: list

    @property
    def pauta(self):
        return sorted((i for i in self.itens if i.grupo), key=lambda i: (
            GRUPOS.index(i.grupo), i.prazo or i.prazo_minuta or "9999", i.prioridade.lower() not in ("alta", "urgente"), i.numero))

    def resumo(self):
        c = Counter(i.situacao for i in self.itens)
        iniciais = sum(i.origem == "Inicial" for i in self.itens)
        grupos = Counter(i.grupo for i in self.itens)
        return [
            ("Lista inicial", iniciais), ("Adicionais", len(self.itens) - iniciais),
            ("Total distinto", len(self.itens)), ("Enviados", c["Enviado"]),
            ("Concluídos na unidade", c["Concluído"]), ("Saídas comprovadas", c["Enviado"] + c["Concluído"]),
            (INCERTO, c[INCERTO]), (ABERTO, c[ABERTO]),
            *((g, grupos[g]) for g in GRUPOS),
            *((f"Enviado para {d}", n) for d, n in Counter(
                i.destino_real for i in self.itens if i.situacao == "Enviado").most_common())]


def texto(valor):
    if isinstance(valor, list):
        valor = " • ".join(map(str, valor))
    return " ".join(str(valor or "").split())


def saida(e, ultima, fim):
    s = e.get("saida") or {}
    try:
        data = datetime.strptime(s["data"], "%d/%m/%Y %H:%M")
    except (KeyError, ValueError, TypeError):
        return {}
    if e.get("em_caixa") is not False or not ultima[:16] <= data.isoformat()[:16] <= fim[:16]:
        return {}
    acao = s.get("acao", "")
    if acao.startswith("Enviado para "):
        destino = texto(s.get("destino") or acao[13:])
        if not destino:
            return {}
        situacao = "Enviado"
    elif acao.startswith("Concluído"):
        situacao, destino = "Concluído", ""
    else:
        return {}
    return dict(situacao=situacao, destino_real=destino, data_saida=s["data"],
                documento=texto(s.get("documento")), evidencia=acao)


def triagem(dados, a, unidade, internas, pasta):
    docs = dados.get("documentos") or []
    desp = next((d for d in reversed(docs) if d.get("sigla") == unidade
                 and d.get("nome", "").startswith("Despacho") and d.get("situacao_arvore") == "normal"), {})
    resposta = a.get("resposta")
    destino = texto(a.get("destino_sugerido") or (resposta.get("destinatario") if isinstance(resposta, dict) else ""))
    proposta = texto(a.get("provavel_resposta"))
    alerta = texto(a.get("pendencias"))
    grupo = GRUPOS[2]
    motivo = ""
    arquivo = desp.get("arquivo") or ""
    corpo = ""
    if arquivo and Path(arquivo).name == arquivo and desp == docs[-1] and desp.get("assinado_arvore") is False and not desp.get("assinado"):
        try:
            conteudo = texto((pasta / "documentos" / arquivo).read_text(encoding="utf-8"))
        except OSError:
            conteudo = ""
        partes = re.split(r"DESPACHO N[º°] [0-9./]+", conteudo, maxsplit=1)
        if len(partes) == 2:
            corpo = partes[1].split("Atenciosamente,")[0].strip()
    alvo = re.match(r"(?:À|Ao) ([A-Z0-9]+/[A-Z0-9]+),\s*(.+)", corpo)
    prazo_minuta = ""
    data = re.search(r"\baté (\d{2}/\d{2}/\d{4})\b", corpo, re.I)
    if data:
        try:
            prazo_minuta = datetime.strptime(data[1], "%d/%m/%Y").date().isoformat()
        except ValueError:
            pass
    if dados.get("nao_visualizado"):
        motivo = "Processo não visualizado. Conferir a leitura."
    elif corpo and re.search(r"\[|\]|\?\?|NÃO ASSINAR|\*\*", corpo, re.I):
        motivo = "Minuta com lacuna. Revisar antes de decidir."
    elif alvo and alvo[1] != unidade:
        destino, proposta = alvo.groups()
        grupo = GRUPOS[3] if destino in internas else GRUPOS[0]
        motivo = "Validar minuta sem assinatura."
    elif corpo and re.search(r"\b(?:conclua-se|arquive-se|dou ciência)\b", corpo, re.I) and not alerta:
        grupo, proposta = GRUPOS[1], corpo
    elif not a or a.get("_anterior") or a.get("profundidade") == "triagem" or not proposta or proposta.lower().startswith("a definir"):
        motivo = "Rever a análise incompleta ou anterior."
    elif dados.get("acesso_restrito"):
        motivo = "Conferir acesso e leitura."
    elif desp and desp != docs[-1]:
        motivo = "Há documentos posteriores ao despacho."
    elif desp and (desp.get("assinado_arvore") or desp.get("assinado")):
        motivo = "Despacho assinado. Verificar a tramitação."
    elif a.get("classificacao") == "Ciência / arquivamento" and not alerta and not destino:
        grupo = GRUPOS[1]
    elif re.fullmatch(r"(?:[A-Z0-9]+/)*[A-Z][A-Z0-9]{1,20}", destino) and destino not in (unidade, unidade.split("/")[-1]):
        grupo = GRUPOS[3] if destino in internas else GRUPOS[0]
    else:
        motivo = "Validar a providência e o destino."
    if prazo_minuta:
        alerta = f"Data indicada na minuta para conferir: {data[1]}. " + alerta
    return dict(grupo=grupo, proposta=proposta or "Conferir o processo.", destino=destino, prazo_minuta=prazo_minuta,
                documento=texto(desp.get("nome")), prioridade=texto(a.get("prioridade")),
                alerta=texto(motivo + " " + alerta), evidencia=texto(a.get("analisado_em")),
                minuta=bool(desp and desp.get("assinado_arvore") is False and not desp.get("assinado")))


def levantar(raiz, sigla, dias, pode_ver=None):
    estado = raiz / "estado"
    atual = ler(estado / "_ordem_conferida.json")
    if not atual:
        raise FileNotFoundError("Sem lista conferida")
    fim = atual["em"]
    inicio = (datetime.fromisoformat(fim) - timedelta(days=max(0, dias-1))).strftime("%Y%m%d")
    fotos = [ler(p) for p in sorted((estado / "resolucao").glob("*.json"))
             if inicio <= p.stem[:8] <= fim[:10].replace("-", "")] if dias else []
    fotos = [f for f in fotos if datetime.fromisoformat(f["em"]) < datetime.fromisoformat(fim)] + [atual]
    vistos = {}
    for foto in fotos:
        presentes = set()
        for linha in foto["ordem"]:
            n = linha["numero"]
            if not re.fullmatch(r"[0-9.\-]+", n):
                raise ValueError("Identificador inválido")
            if pode_ver and not pode_ver(n):
                continue
            presentes.add(n)
            reg = vistos.setdefault(n, dict(numero=n, primeira=foto["em"],
                                            origem="Inicial" if foto is fotos[0] else "Adicional"))
            reg.update(ultima=foto["em"], coluna=linha.get("coluna", ""))
    unidade = sei_unidades.perfis()[sigla]["sei"]
    internas = set(sei_unidades.gerencias_da_diretoria(sigla))
    internas |= {sei_unidades.perfis()[s]["sei"] for s in internas}
    import sei_resumo
    prazos = sei_resumo.ler_prazos()
    itens = []
    for n, reg in vistos.items():
        e = ler(estado / (n.replace(".", "_") + ".json"))
        if e.get("numero") != n:
            e = {}
        pasta = Path(e.get("pasta") or ".").resolve()
        dados = ler(pasta / "dados.json") if pasta.is_relative_to((raiz / "caixa").resolve()) else {}
        if dados.get("numero") != n or dados.get("unidade") != unidade:
            dados = {}
        assunto = texto(dados.get("especificacao") or dados.get("tipo"))
        if n not in presentes:
            info = saida(e, reg["ultima"], fim) or dict(situacao=INCERTO, alerta="Verificar o andamento no SEI.")
        else:
            a = sei_resumo.analise_de(pasta, dados)[0] if dados else {}
            prazo = sei_resumo.prazo_de(n, prazos) or {}
            info = dict(situacao=ABERTO, prazo=prazo.get("data", ""),
                        **triagem(dados, a, unidade, internas, pasta))
            recibo = ler(estado / "resolucao" / "notas" / (n.replace(".", "_") + ".json"))
            if recibo:
                info["anotacao"] = f'{recibo["em"]} · {recibo["documento"]} · {recibo["resultado"]}'
            assunto = assunto or texto(a.get("pedido"))
        campos = dict(**reg, assunto=assunto, **info)
        itens.append(Item(**limpar_dados(campos, pode_ver)))
    if ler(estado / "_ordem_conferida.json") != atual:
        raise ValueError("A lista mudou enquanto a pauta era montada")
    return Rodada(sigla, fotos[0]["em"], fim, itens)
