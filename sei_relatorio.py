#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""Relatório semanal da unidade para a gestão (PDF no modelo Tufte, LaTeX + pgfplots).

Foco na gestão e na equipe: painel de indicadores com comparativo (semana, semana anterior, média),
fluxo (chegadas × saídas), lead time, cycle time e espera na fila, capacidade e previsão do estoque,
qualidade (retrabalho, retorno, revisão, prazo), desempenho e disponibilidade de cada servidor
(férias e licenças), aprovações de projeto concluídas no período com o mapa dos empreendimentos,
e os pontos de atenção da caixa. A movimentação processo a processo vai no anexo.

Só lê os arquivos da coleta (caixa/, estado/, logs/): não abre o SEI. O mapa usa tiles do OpenStreetMap
(sei_mapa.py, com cache); sem rede, o relatório sai com a lista das aprovações, sem o mapa.

Uso:  python sei_relatorio.py              → semana anterior; grava relatorios/relatorio_semanal_AAAA-MM-DD.pdf
      python sei_relatorio.py 2026-10-12   → semana que começa na segunda indicada
      python sei_relatorio.py --tex        → só o .tex (sem compilar)
"""
from sei_arquivo import caminho_atomico, gravar_atomico
import csv
import functools
from sei_visibilidade import limpar_dados, sem_referencias
import json
import math
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

BASE = Path.home() / "sei_coleta"


def pasta_saida():
    return sei_unidades.raiz() / "relatorios"
import sei_resumo as R  # noqa: E402
import sei_unidades



def _unidade():
    """Unidade ativa no SEI (ex.: SEINFRA/GERCON), lida na hora: o módulo fica carregado entre unidades."""
    return R.sei_un()


def __getattr__(nome):          # compatibilidade: modulo.UNIDADE / modulo.RE_REMESSA seguem a unidade ativa
    if nome == "UNIDADE":
        return _unidade()
    if nome == "RE_REMESSA":
        return re_remessa()
    if nome == "RE_CHEGADA":
        return _re_chegada(_unidade())
    raise AttributeError(nome)

MAX_LINHAS = 40                 # chegadas/saídas listadas por extenso no anexo; o resto vira "e mais N"
SEMANAS_SERIE = 10              # semanas nos gráficos de fluxo e de tempo
SEMANAS_MEDIA = 8               # janela da média, da capacidade e dos indicadores por servidor
PRAZO_PROJETO = 60              # IN-01/2024 da GEREST (procedimento interno): análise de projeto em até 60 dias
PRAZO_PADRAO = 30               # referência adotada para as demais demandas (ajuste aqui)
PRAZO_ASSINATURA = 15           # IN-01/2024: assinaturas do Termo de Aprovação em até 15 dias corridos
RETORNO_DIAS = 30               # volta à unidade em até N dias depois de sair = retorno
FAIXAS_IDADE = ((15, "até 15"), (30, "16–30"), (90, "31–90"), (180, "91–180"), (10 ** 6, "> 180"))

@functools.lru_cache(maxsize=None)
def _re_chegada(unidade):
    """Remessa de OUTRA unidade para a unidade ativa (antes excluía sempre a GEREST: no relatório da GERCON, a
    chegada vinda da GEREST não abria passagem)."""
    return re.compile(rf"^processo remetido pela unidade (?!{re.escape(unidade)}\b)(\S+)", re.I)
RE_ABRE = re.compile(r"reabertura do processo|processo (?:p[úu]blico |restrito |sigiloso )?gerado", re.I)
RE_FECHA = re.compile(r"conclus[ãa]o (autom[áa]tica )?(?:de|do) processo na unidade", re.I)


def re_remessa():
    return _re_remessa(_unidade())


@functools.lru_cache(maxsize=None)
def _re_remessa(unidade):
    return re.compile(rf"^processo remetido pela unidade {re.escape(unidade)}\b", re.I)
RE_TRABALHO = re.compile(r"gerad[oa] documento|documento externo|assinad[oa] documento|arquivo .*anexad|"
                         r"inclu[íi]d[oa] documento", re.I)    # atribuição não conta: a chefia distribui na chegada
EVENTOS_DOC = (("gerados", re.compile(r"^gerad[oa] documento", re.I)),
               ("assinados", re.compile(r"^assinad[oa] documento", re.I)),
               ("canc_assinatura", re.compile(r"^cancelamento de assinatura", re.I)),
               ("exclusoes", re.compile(r"^exclus[ãa]o do documento", re.I)),
               ("blocos", re.compile(r"^bloco \d+ disponibilizado", re.I)),
               ("blocos_cancelados", re.compile(r"^cancelada disponibiliza", re.I)),
               ("atribuicoes", re.compile(r"atribu[íi]d[oa] para", re.I)))
RE_TERMO = re.compile(r"termo.{0,25}aprova[çc][ãa]o", re.I)
RE_ASSIN_TEXTO = re.compile(r"assinado eletronicamente por ([^,]+), ([^,]+?), em (\d{2}/\d{2}/\d{4}), [àa]s (\d{2}:\d{2})", re.I)
RE_DIRPPO = re.compile(r"diretora? de pol[íi]ticas e programa[çc][ãa]o", re.I)


# ------------------------------------------------------------ período
def semana_anterior(hoje=None):
    hoje = hoje or date.today()
    ini = hoje - timedelta(days=hoje.weekday() + 7)
    return ini, ini + timedelta(days=6)


def no_periodo(quando, ini, fim):
    if isinstance(quando, datetime):
        quando = quando.date()
    return bool(quando) and ini <= quando <= fim


def segunda(d):
    return d - timedelta(days=d.weekday())


def inicio_da_cobertura():
    """Primeira segunda-feira com a semana inteira coletada (antes dela faltam os processos que saíram sem
    nunca terem sido vistos pelo robô, então as contagens ficam baixas)."""
    dias = sorted(R.CAIXA.glob("????-??-??"))
    if not dias:
        return date.today()
    d = date.fromisoformat(dias[0].name)
    return d if d.weekday() == 0 else segunda(d) + timedelta(days=7)


def mediana(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def media(xs):
    xs = [x for x in xs if x is not None]
    return statistics.mean(xs) if xs else None


def taxa(a, b):
    return (a / b) if b else None


def contexto_respostas(cont, total):
    """Resume categorias de resposta com denominador; ressalva não é erro nem plena."""
    plenamente = cont.get("correta", 0)
    ressalvas = cont.get("ressalvas", 0)
    partes = [f"{plenamente} plenamente correta{'s' if plenamente != 1 else ''} de {total} saídas"]
    if ressalvas:
        partes.append(f"{ressalvas} correta{'s' if ressalvas != 1 else ''} com ressalva")
    if cont.get("incorreta", 0):
        partes.append(f"{cont['incorreta']} com problema")
    conferidas = plenamente + ressalvas + cont.get("incorreta", 0)
    if total > conferidas:
        partes.append(f"{total - conferidas} sem conferência")
    return "; ".join(partes)


def situacao_gerencial(*, parcial=False, sem_responsavel=0, antigos=0, prazo_urgente=0):
    """Classifica a situação por sinais de carga e cobertura, nunca por pessoa."""
    alertas = []
    if parcial:
        alertas.append("coleta parcial; os números podem mudar")
    if sem_responsavel:
        alertas.append(f"{sem_responsavel} sem responsável")
    if antigos:
        alertas.append(f"{antigos} processo{'s' if antigos != 1 else ''} antigo{'s' if antigos != 1 else ''}")
    if prazo_urgente:
        alertas.append(f"{prazo_urgente} prazo{'s' if prazo_urgente != 1 else ''} urgente{'s' if prazo_urgente != 1 else ''}")
    sinais = bool(sem_responsavel or prazo_urgente)
    critica = sem_responsavel >= 3 or prazo_urgente >= 2
    return ("crítica" if critica else "atenção" if sinais or parcial or antigos else "estável"), alertas


# ------------------------------------------------------------ leitura dos processos
def serie_da_caixa(*, pode_ver=None):
    """Tamanho da caixa por dia de coleta (de cada _novidades.json)."""
    serie = []
    if pode_ver is not None:
        for arq in sorted(R.CAIXA.glob("????-??-??/_indice.tsv")):
            with arq.open(encoding="utf-8", newline="") as entrada:
                numeros = {R.so_digitos(l.get("Processo") or "") for l in csv.DictReader(entrada, delimiter="\t")
                           if pode_ver(l.get("Processo"))}
            serie.append((date.fromisoformat(arq.parent.name), len(numeros)))
        return serie
    for arq in sorted(R.CAIXA.glob("????-??-??/_novidades.json")):
        n = R.ler_json(arq)
        if isinstance(n.get("na_caixa"), int):
            serie.append((date.fromisoformat(arq.parent.name), n["na_caixa"]))
    return serie


def estoque_em(serie, dia):
    antes = [n for d, n in serie if d <= dia]
    return antes[-1] if antes else None


def mais_recente(pasta, nome):
    """O arquivo `nome` da coleta mais recente do processo. A pasta do estado/ é a da última coleta completa e pode
    ser antiga; a revisão da saída e a análise nova são gravadas na pasta do dia mais recente (21/10/2026)."""
    if not pasta:
        return None
    achados = sorted(R.CAIXA.glob(f"????-??-??/{pasta.name}/{nome}"))
    return achados[-1] if achados else (pasta / nome)


def _instante_registro(texto):
    """(datetime, True) quando há hora no registro, (date, False) no formato legado só com data, ou (None, False)."""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}))?", str(texto or "").strip())
    if not m:
        return None, False
    if m[2]:
        try:
            return datetime.strptime(f"{m[1]} {m[2]}", "%Y-%m-%d %H:%M"), True
        except ValueError:
            return None, False
    try:
        return date.fromisoformat(m[1]), False
    except ValueError:
        return None, False


def _revisao_apos_saida(texto, saida):
    if not saida:
        return True
    inst, tem_hora = _instante_registro(texto)
    if inst is None:
        return False
    return inst >= saida if tem_hora else inst >= saida.date()


def _analise_apos_saida(texto, saida):
    if not saida:
        return False
    inst, tem_hora = _instante_registro(texto)
    if inst is None:
        return False
    return inst > saida if tem_hora else inst > saida.date()


def revisao_da_saida(pasta, saida=None):
    """Resultado da revisão processual da saída (revisao.json): conforme, atenção, não conforme ou sem revisão.
    Com a data da saída, revisão feita antes dela é de outra passagem e não vale (como em resposta_da_saida)."""
    rv = R.ler_json(mais_recente(pasta, "revisao.json")) if pasta else {}
    itens = rv.get("itens") or []
    # 2026-12-22 (auditoria): compara o horário completo quando disponível; só a data fica para legado.
    if not _revisao_apos_saida(rv.get("revisado_em"), saida):
        itens = []
    if not itens:
        return "sem revisão", {}
    cont = {}
    for it in itens:
        cont[it.get("status", "")] = cont.get(it.get("status", ""), 0) + 1
    if cont.get("nao_conforme"):
        return "não conforme", cont
    if cont.get("atencao"):
        return "atenção", cont
    return "conforme", cont


def situacao_gerest(texto):
    """Agrupa o texto livre da "Situação na GEREST" nas categorias do CLAUDE.md."""
    t = str(texto or "").lower()
    for padrao, rotulo in ((r"enviad", "pronto, assinado e enviado"), (r"pronto|assinad", "pronto e assinado"),
                           (r"constru|minuta|sem assinatura", "em construção"), (r"anexo", "só anexos"),
                           (r"indispon", "texto indisponível"), (r"nada produzido|^nenhum", "nada produzido"),
                           (r"não se aplica", "não se aplica")):
        if re.search(padrao, t):
            return rotulo
    return "não avaliada"


def confianca_curta(a):
    c = str(a.get("confianca", "")).strip().lower()
    for nivel in ("alta", "média", "media", "baixa"):
        if c.startswith(nivel):
            return "média" if nivel == "media" else nivel
    return "—"


def prazo_de(classe):
    return PRAZO_PROJETO if classe == "Análise/aprovação de projeto" else PRAZO_PADRAO


def registros_de_saida(estado):
    """Saídas que o robô consultou no SEI ao ver o processo sumir da caixa (estado/): a da passagem anterior
    (processo que voltou, "ultima_saida") e a atual. Sobrestamento não é saída: o processo continua com a unidade."""
    regs = []
    for chave in ("ultima_saida", "saida"):
        s = (estado or {}).get(chave) or {}
        if R.data_flex(s.get("data")) and s.get("usuario") and not re.match(r"sobrest", s.get("como") or s.get("acao", ""), re.I):
            regs.append(s)
    return regs


def andamentos_de(reg, estado):
    """Histórico do processo em ordem cronológica: o da coleta (dados.json) mais o que o robô leu ao consultar
    as saídas (estado/saidas/*_andamentos.json). Sem isso, o despacho e as assinaturas do dia da saída ficam de
    fora, porque o dados.json de um processo que saiu é o da última coleta em que ele ainda estava na caixa.
    O SEI lista do mais novo para o mais antigo; invertida antes da ordenação estável, a lista fica na ordem
    certa também dentro do mesmo minuto (reabertura → remessa → conclusão automática)."""
    fontes = [reg.get("andamentos", [])]
    for chave in ("ultima_saida", "saida"):
        arq = ((estado or {}).get(chave) or {}).get("andamentos_arquivo")
        if arq:
            lido = R.ler_json(Path(arq))
            if isinstance(lido, list):
                fontes.insert(0, lido)             # a leitura mais nova primeiro: é a mais completa
    vistos, todos = set(), []
    for fonte in fontes:
        for a in reversed(fonte):
            k = (a.get("data"), a.get("unidade"), a.get("descricao"))
            if k not in vistos and R.data_flex(a.get("data")):
                vistos.add(k)
                todos.append(a)
    return sorted(todos, key=lambda a: R.data_flex(a["data"]))


RE_DOC_UNIDADE = re.compile(r"^(?:gerad[oa] documento \w+|assinad[oa] documento)\s+(\d{6,9})\b\s*(?:\(([^)]*)\))?", re.I)
RE_DESPACHO = re.compile(r"despacho|of[íi]cio|memorando|nota t[ée]cnica|parecer|informa[çc][ãa]o|termo|an[áa]lise|"
                         r"relat[óo]rio|manifesta|comunica|declara[çc][ãa]o|certid[ãa]o|requerimento|notifica", re.I)
JANELA_DOC_SAIDA = 3            # documento da unidade "que acompanhou a saída": movimentado até N dias úteis antes dela


def dias_uteis_entre(a, b):
    """Dias úteis (segunda a sexta) depois de a até b, inclusive; 0 no mesmo dia."""
    a = a.date() if isinstance(a, datetime) else a
    b = b.date() if isinstance(b, datetime) else b
    fer = {ano: feriados_do_ano(ano) for ano in range(a.year, b.year + 1)}      # feriados: mesma regra de dia_util
    return sum(1 for k in range(1, (b - a).days + 1)
               if (d := a + timedelta(days=k)).weekday() < 5 and d not in fer[d.year])


def nomes_da_arvore(reg):
    """{número SEI: nome do documento} pela árvore (o andamento às vezes não traz o nome)."""
    saida = {}
    for d in reg.get("documentos", []):
        m = re.search(r"^(.*?)\s*\((\d{6,9})\)\s*$", d.get("nome", ""))
        if m:
            saida[m[2]] = m[1]
    return saida


def documento_da_passagem(p, ands, arvore=None):
    """O documento da unidade que justificou a saída, pelo histórico: o último documento gerado pela GEREST
    nesta passagem que foi gerado, assinado (por qualquer unidade) ou devolvido de bloco de assinatura até
    JANELA_DOC_SAIDA dias úteis antes da saída. Devolve (data, número SEI, nome, dias úteis antes) ou None; com
    nada na janela, o último documento da passagem vem com os dias que o separam da saída."""
    s, ini = p.get("saida"), p.get("chegada")
    if not s:
        return None
    nomes, mov, blocos = {}, {}, {}
    for a in ands:
        quando, desc = R.data_flex(a["data"]), a.get("descricao", "")
        if quando > s + timedelta(minutes=10):
            break
        m = RE_DOC_UNIDADE.match(desc)
        if m:
            if a.get("unidade") == _unidade() and re.match(r"^gerad", desc, re.I):
                nomes[m[1]] = m[2] or (arvore or {}).get(m[1]) or "documento"
            if m[1] in nomes and (not ini or quando >= ini):
                mov[m[1]] = quando
        mb = re.match(r"exclus[ãa]o do documento (\d{6,9})", desc, re.I)
        if mb:                                    # documento excluído não justifica nada
            nomes.pop(mb[1], None)
            mov.pop(mb[1], None)
        mb = re.search(r"documento (\d{6,9})\b.*inserido no bloco (\d+)", desc, re.I)
        if mb:
            blocos.setdefault(mb[2], set()).add(mb[1])
        mb = re.search(r"^(?:bloco (\d+) retornado|conclus[ãa]o do bloco (\d+))", desc, re.I)
        if mb and (not ini or quando >= ini):
            for n in blocos.get(mb[1] or mb[2], ()):
                if n in nomes:
                    mov[n] = quando
    cand = [(d, n) for n, d in mov.items() if n in nomes]
    if not cand:
        return None
    d, n = max(cand)
    return d, n, nomes[n], dias_uteis_entre(d, s) if d < s else 0


def nivel_saida(p):
    """Confiabilidade do que o relatório diz de uma saída: (nível, motivo).
    alta: a saída está no histórico do SEI (quando, quem, para onde) e há o documento da unidade que a justifica;
    média: a saída está no histórico, mas o motivo é incerto (sem despacho junto, documento antigo ou que não é
    despacho); baixa: o processo sumiu da caixa e o histórico não pôde ser consultado."""
    if p.get("fonte_saida") == "lista" or not p.get("saida"):
        return "baixa", "sumiu da caixa e o histórico não pôde ser consultado (data, autor e destino incertos)"
    doc = p.get("doc_saida")
    if doc and doc[3] <= JANELA_DOC_SAIDA and RE_DESPACHO.search(doc[2]):
        return "alta", f"{doc[2]} ({doc[1]}), movimentado em {doc[0]:%d/%m}"
    if doc and doc[3] <= JANELA_DOC_SAIDA:
        return "média", f"o documento junto da saída é {doc[2]} ({doc[1]}), que não é despacho"
    if doc:
        return "média", (f"sem despacho junto da saída; o último documento da unidade é {doc[2]} ({doc[1]}), "
                         f"{doc[3]} dias úteis antes")
    reg = p.get("registro") or {}
    if reg.get("documento") and re.search(r"[A-Za-zÀ-ú]", reg["documento"]) and reg.get("arquivo_motivo"):
        return "média", f"documento achado pelo robô na consulta: {reg['documento']}"
    return "média", "saiu sem documento da unidade nesta passagem (tramitado sem despacho)"


# ------------------------------------------------------------ a resposta da unidade estava correta?
EIXO_RESPOSTA = "Resposta da unidade"
EIXO_RESPOSTA_ANTIGO = "Resposta da GEREST"
# O que decide se a resposta estava correta: o documento responde ao pedido e trata de todos os pontos. Fundamentação
# e assinatura (os outros itens do eixo) só rebaixam a resposta quando estão não conformes.
RE_NUCLEO_RESPOSTA = re.compile(r"respond|trata(?:do)? (?:de )?todos|todos os pontos|pedido [ée] tratado|justifica a sa[íi]da|"
                                r"h[áa] documento da (?:unidade|gerest)", re.I)
RESPOSTA = {"correta": ("✅", "resposta correta", r"\respostaok"),
            "ressalvas": ("✅", "resposta correta, com ressalva", r"\respostaat"),   # conta como correta (21/10)
            "incorreta": ("❌", "resposta com problema", r"\respostanc"),
            "nao_revisada": ("❔", "resposta não revisada", r"\respostanr")}


def resposta_da_saida(pasta, saida=None, analise=None):
    """Se a unidade respondeu o processo de forma correta: o critério de confiança que importa para a gestão
    (pedido do servidor, 21/10/2026; dias na unidade e a forma da saída pesam pouco).
    Vem da revisão processual da saída (revisao.json, que a rotina noturna faz em toda saída nova), no eixo "Resposta da unidade". Decidem os itens do núcleo (RE_NUCLEO_RESPOSTA: responde ao pedido, trata de todos os pontos):
    não conforme → com problema; atenção → com ressalvas; conforme → correta, a menos que fundamentação ou
    assinatura estejam não conformes (→ com ressalvas). Tudo não verificável → não verificável. Revisão feita antes da saída é de outra passagem e não vale. Sem revisão, vale a
    análise do processo (documento_gerest.atende, só se o documento estava pronto), marcada como tal.
    Devolve {"nivel", "icone", "rotulo", "ponto", "fonte"}."""
    def montar(nivel, ponto="", fonte="revisão", rotulo=""):
        ic, rot, _ = RESPOSTA[nivel]
        return {"nivel": nivel, "icone": ic, "rotulo": rotulo or rot, "ponto": ponto, "fonte": fonte}
    rv = R.ler_json(mais_recente(pasta, "revisao.json")) if pasta else {}
    itens = [i for i in rv.get("itens") or [] if i.get("eixo") in (EIXO_RESPOSTA, EIXO_RESPOSTA_ANTIGO)]
    valida = bool(itens) and _revisao_apos_saida(rv.get("revisado_em"), saida)
    if valida:
        nucleo = [i for i in itens if RE_NUCLEO_RESPOSTA.search(i.get("item", ""))]
        resto = [i for i in itens if i not in nucleo]

        def ponto(lista, st):
            i = next(i for i in lista if i.get("status") == st)
            return re.sub(r"\s+", " ", i.get("comentario") or i.get("item") or "").strip()
        st_n = {i.get("status") for i in nucleo}
        st_r = {i.get("status") for i in resto}
        if "nao_conforme" in st_n:
            return montar("incorreta", ponto(nucleo, "nao_conforme"))
        if "atencao" in st_n:
            return montar("ressalvas", ponto(nucleo, "atencao"))
        if "conforme" in st_n or (not nucleo and "conforme" in st_r):
            if "nao_conforme" in st_r:                # respondeu, mas com fundamentação ou assinatura errada
                return montar("ressalvas", ponto(resto, "nao_conforme"))
            return montar("correta")
        if "nao_conforme" in st_r:
            return montar("incorreta", ponto(resto, "nao_conforme"))
        return montar("nao_revisada", "a revisão não conseguiu ler os documentos da resposta",
                      rotulo="resposta não verificável")
    a = R.ler_analise_publica(mais_recente(pasta, "analise.json")) if pasta else {}
    a = a or analise or {}
    if _analise_apos_saida(a.get("analisado_em"), saida):
        a = {}                                    # análise feita depois da saída é de outra passagem: não julga esta
    dg = a.get("documento_gerest") or {}
    atende = str(dg.get("atende", "")).lower()
    if str(dg.get("situacao", "")).startswith("pronto") and atende in ("sim", "em parte", "não", "nao"):
        nivel = {"sim": "correta", "em parte": "ressalvas"}.get(atende, "incorreta")
        resposta = montar(nivel, (dg.get("observacao") or "") if nivel != "correta" else "", fonte="análise")
        if tipo := R.tipo_leitura_inicial(a):
            resposta["tipo_leitura_inicial"] = tipo
        return resposta
    return montar("nao_revisada", fonte="")


def contar_respostas(saidas):
    """{"correta": n, "ressalvas": n, "incorreta": n, "nao_revisada": n} das saídas (cada uma com "resposta")."""
    cont = {k: 0 for k in RESPOSTA}
    for x in saidas:
        cont[(x.get("resposta") or {}).get("nivel", "nao_revisada")] += 1
    return cont


def corretas(cont):
    """Respostas corretas: com ou sem ressalva (pedido do servidor, 21/10/2026: ressalva conta como correta, mas fica
    identificada)."""
    return cont["correta"] + cont["ressalvas"]


def taxa_correta(cont):
    """Respostas corretas (com ou sem ressalva) ÷ saídas avaliadas (revisadas ou com análise)."""
    return taxa(corretas(cont), corretas(cont) + cont["incorreta"])


# ------------------------------------------------------------ dias úteis (feriados nacionais e de Goiânia)
def feriados_do_ano(ano):
    """Feriados de sei_dom (nacionais, Goiânia, Carnaval…) mais os extras cadastrados no 📰 Diário."""
    try:
        import sei_dom
        e = sei_dom.ler_estado()
        return sei_dom.feriados(ano, e.get("extras", []), e.get("com_expediente", []))
    except Exception:
        return {}


def dia_util(d):
    return d.weekday() < 5 and d not in feriados_do_ano(d.year)


def proximo_dia_util(d):
    """O próprio dia, se útil; senão, o próximo dia útil."""
    while not dia_util(d):
        d += timedelta(days=1)
    return d


def primeiro_dia_util(ano, mes, dia=1):
    """Primeiro dia útil do mês a partir do dia indicado (o anual sai a partir de 2 de janeiro)."""
    return proximo_dia_util(date(ano, mes, dia))


def dias_uteis_no_periodo(ini, fim):
    return sum(1 for k in range((fim - ini).days + 1) if dia_util(ini + timedelta(days=k)))


# ------------------------------------------------------------ modelo LaTeX dos relatórios diário, mensal e anual
MODELO_LATEX = BASE / "modelos" / "relatorio_gerest.tex"
MARCA = BASE / "modelos" / "marca_prefeitura.png"   # logomarca oficial, extraída do manual da marca


def documento_latex(titulo, periodo, subtitulo, corpo, gerado=None):
    """Preenche o modelo (modelos/relatorio_gerest.tex). Os campos @@NOME@@ das linhas de comentário ficam como estão."""
    campos = {"TITULO": titulo, "UNIDADE": esc(_unidade()), "PERIODO": periodo, "SUBTITULO": subtitulo,
              "GERADO": f"{gerado or datetime.now():%d/%m/%Y às %H:%M}",
              "MARCA": MARCA.as_posix()}   # absoluto: o pdflatex roda numa pasta temporária
    linhas = []
    for linha in MODELO_LATEX.read_text(encoding="utf-8").splitlines():
        if not linha.lstrip().startswith("%"):
            for k, v in campos.items():
                linha = linha.replace(f"@@{k}@@", v)
            linha = linha.replace("@@CORPO@@", corpo)
        linhas.append(linha)
    return "\n".join(linhas) + "\n"


def passagens_de(reg, estado, ands=None):
    """Cada passagem do processo pela unidade: chegada → início do trabalho → saída.
    Chegada: remessa de outra unidade para a GEREST (ou reabertura, ou processo gerado nela). Início: a primeira
    produção da unidade (documento gerado, anexado ou assinado; a atribuição não conta). Saída: conclusão do processo na unidade
    (a automática acompanha a remessa). As saídas que o robô registrou em estado/ e que não estão no histórico coletado
    fecham a passagem aberta; se não houver passagem aberta (o processo voltou e saiu de novo entre duas coletas),
    entram como passagem de chegada desconhecida, sem lead time."""
    ands = ands if ands is not None else andamentos_de(reg, estado)
    arvore = nomes_da_arvore(reg)
    destinos = {}
    for a in ands:
        if a.get("unidade") != _unidade() and re_remessa().search(a.get("descricao", "")):
            destinos.setdefault(a["data"][:16], []).append(a.get("unidade", ""))
    ps, cur = [], None
    for a in ands:
        quando, desc, un = R.data_flex(a["data"]), a.get("descricao", ""), a.get("unidade")
        if un != _unidade():
            continue
        m = _re_chegada(_unidade()).search(desc)
        if cur is None and (m or RE_ABRE.search(desc)):
            cur = {"chegada": quando, "de": m[1] if m else "", "inicio": None,
                   "entrada": "remessa" if m else "reabertura" if re.search(r"reabertura", desc, re.I) else "gerado"}
        elif cur is not None and cur["inicio"] is None and RE_TRABALHO.search(desc):
            cur["inicio"] = quando
        elif cur is not None and RE_FECHA.search(desc):
            auto = bool(re.search(r"autom[áa]tica", desc, re.I))
            cur.update(saida=quando, usuario=a.get("usuario", ""), usuario_nome=a.get("usuario_nome", ""),
                       como="Enviado" if auto else "Concluído", destino=", ".join(destinos.get(a["data"][:16], [])),
                       fonte_saida="historico")
            ps.append(cur)
            cur = None
    for sd in registros_de_saida(estado):
        quando = R.data_flex(sd.get("data"))
        ja = next((p for p in ps if p.get("saida") and abs((p["saida"] - quando).total_seconds()) <= 600), None)
        if ja:
            ja["registro"] = sd
            continue
        dados = dict(saida=quando, usuario=sd["usuario"], usuario_nome=sd.get("usuario_nome", ""),
                     como="Concluído" if (sd.get("como") or sd.get("acao", "")).startswith("Conclu") else "Enviado",
                     destino=sd.get("destino", ""), documento=sd.get("documento", ""), registro=sd, fonte_saida="consulta")
        if cur is not None and quando >= cur["chegada"]:
            cur.update(dados)
            ps.append(cur)
            cur = None
        elif cur is None and (not ps or quando > ps[-1]["saida"]):
            ch = R.data_flex(sd.get("data_chegada"))     # da lista da caixa; vale se for desta passagem
            ch = ch if ch and ch <= quando and (not ps or ch > ps[-1]["saida"]) else None
            ps.append({"chegada": ch, "de": sd.get("remetente_unidade", "") if ch else "", "inicio": None, **dados})
    if cur is not None:
        ps.append(cur)
    for p in ps:
        if p.get("saida"):
            p["doc_saida"] = documento_da_passagem(p, ands, arvore)
            p["nivel"], p["nivel_motivo"] = nivel_saida(p)
            if p["chegada"]:
                p["lead"] = (p["saida"] - p["chegada"]).total_seconds() / 86400
                p["cycle"] = (p["saida"] - p["inicio"]).total_seconds() / 86400 if p["inicio"] else None
                p["espera"] = ((p["inicio"] or p["saida"]) - p["chegada"]).total_seconds() / 86400
            else:
                p["lead"] = p["cycle"] = p["espera"] = None
    return ps


def assinaturas_do_texto(pasta, arquivo):
    try:
        txt = (pasta / "documentos" / arquivo).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return "", []
    return txt, [{"nome": m[1].strip(), "cargo": m[2].strip(), "data": R.data_flex(f"{m[3]} {m[4]}")}
                 for m in RE_ASSIN_TEXTO.finditer(txt)]


def termos_de_aprovacao(reg, pasta):
    """Termos de Aprovação de Projeto do processo e se estão finalizados: assinados pela Diretoria de Políticas
    e Programação de Obras (quem emite o termo), sem assinatura cancelada depois e sem bloco de assinatura aberto."""
    ands = sorted((a for a in reg.get("andamentos", []) if R.data_flex(a.get("data"))),
                  key=lambda a: R.data_flex(a["data"]))
    saida = []
    for doc in reg.get("documentos", []):
        nome = doc.get("nome", "")
        m = re.search(r"\((\d{6,9})\)\s*$", nome)
        if not RE_TERMO.search(nome) or re.search(r"\banexo\b|modelo|minuta", nome, re.I) or not m:
            continue
        numsei = m[1]
        if doc.get("situacao_arvore") == "cancelado":
            continue
        assin, cancel, gerado, blocos = [], None, None, {}
        for a in ands:
            desc, quando = a.get("descricao", ""), R.data_flex(a["data"])
            if re.search(rf"^assinad[oa] documento {numsei}\b", desc, re.I):
                assin.append({"nome": a.get("usuario_nome") or a.get("usuario", ""), "unidade": a.get("unidade", ""),
                              "data": quando, "cargo": ""})
            elif re.search(rf"cancelamento de assinatura do documento {numsei}\b", desc, re.I):
                cancel = quando
            elif re.search(rf"gerad[oa] documento \w* ?{numsei}\b", desc, re.I) and not gerado:
                gerado = quando
            mb = re.search(rf"documento {numsei}\b.*inserido no bloco (\d+)", desc, re.I)
            if mb:
                blocos[mb[1]] = "aberto"
            mb = re.search(rf"documento {numsei}\b.*retirado do bloco (\d+)", desc, re.I)
            if mb:
                blocos[mb[1]] = "retirado"
            mb = re.search(r"^(?:bloco (\d+) retornado|conclus[ãa]o do bloco (\d+))", desc, re.I)
            if mb and blocos.get(mb[1] or mb[2]) == "aberto":
                blocos[mb[1] or mb[2]] = "retornado"
        txt, do_texto = assinaturas_do_texto(pasta, doc.get("arquivo", ""))
        nomes = {R.nome_curto(s["nome"]).lower() for s in assin}
        for s in do_texto:                              # cargo vem do texto; o andamento traz a unidade
            alvo = next((x for x in assin if R.nome_curto(x["nome"]).lower() == R.nome_curto(s["nome"]).lower()), None)
            if alvo:
                alvo["cargo"] = s["cargo"]
            elif R.nome_curto(s["nome"]).lower() not in nomes:
                assin.append({**s, "unidade": ""})
        if cancel:
            assin = [s for s in assin if s["data"] and s["data"] > cancel]
        dirppo = any(s["unidade"] == "SEINFRA/DIRPPO" or RE_DIRPPO.search(s["cargo"]) for s in assin)
        pendente = any(v == "aberto" for v in blocos.values())
        final = max((s["data"] for s in assin if s["data"]), default=None)
        obj = re.search(r"TERMO DE APROVA[ÇC][ÃA]O D[EO]S? PROJETOS?,?\s*(?:de\s+|para\s+)?(.{8,220}?)"
                        r"(?:,\s*nesta\s+capital|,\s*localizad|,\s*tendo|\.\s)", txt, re.I | re.S)
        interessado = re.search(r"interessad[oa]\s+(?:a\s+empresa\s+|o\s+|a\s+)?(.+?),\s*inscrit", txt, re.I | re.S)
        saida.append({"numsei": numsei, "nome": re.sub(r"\s*\(\d+\)\s*$", "", nome), "assinaturas": assin,
                      "finalizado": bool(assin) and dirppo and not pendente, "data_final": final, "gerado": gerado,
                      "dias_assinatura": (final - gerado).days if final and gerado else None,
                      "objeto": re.sub(r"\s+", " ", obj[1]).strip() if obj else "",
                      "interessado": re.sub(r"\s+", " ", interessado[1]).strip() if interessado else "",
                      "texto": txt, "arquivo": doc.get("arquivo", "")})
    return saida


def bairros_do_mapa():
    """{dígitos do processo: [bairros e endereços]} do caixa/_mapa.tsv (para localizar quando o termo não diz)."""
    saida = {}
    try:
        linhas = (R.CAIXA / "_mapa.tsv").read_text(encoding="utf-8").splitlines()
    except Exception:
        return saida
    cab = linhas[0].split("\t") if linhas else []
    for l in linhas[1:]:
        c = dict(zip(cab, l.split("\t")))
        saida[R.so_digitos(c.get("Processo", ""))] = [x.strip() for x in (c.get("Bairros", "") + ";" + c.get("Endereços", "")).split(";")
                                                       if x.strip() and not re.match(r"Bairro\s+(?:Cep|Vila Santa Helena|Park Lozandes)", x.strip(), re.I)]
    return saida


def processos(*, pode_ver=None):
    """Uma passada por todos os processos (inclusive os que saíram): (pasta, reg, estado, analise, andamentos,
    passagens). Processo que só existe em estado/ (a pasta da coleta foi apagada) entra pelo registro da saída."""
    vistos = set()
    for pasta in R.pastas_da_caixa(incluir_saidos=True):
        reg = R.ler_json(pasta / "dados.json")
        num = reg.get("numero", "")
        if not num or (pode_ver is not None and not pode_ver(num)) or R.so_digitos(num) in vistos:
            continue
        vistos.add(R.so_digitos(num))
        estado = R.ler_json(sei_unidades.raiz() / "estado" / f"{pasta.name}.json")
        ands = andamentos_de(reg, estado)
        yield pasta, reg, estado, R.ler_analise_publica(pasta / "analise.json"), ands, passagens_de(reg, estado, ands)
    for arq in sorted((sei_unidades.raiz() / "estado").glob("*.json")):
        if arq.name.startswith("_"):
            continue
        estado = R.ler_json(arq)
        num = estado.get("numero", "")
        if not num or (pode_ver is not None and not pode_ver(num)) or R.so_digitos(num) in vistos or not registros_de_saida(estado):
            continue
        vistos.add(R.so_digitos(num))
        s = registros_de_saida(estado)[-1]
        reg = {"numero": num, "andamentos": [], "tipo": s.get("tipo", ""), "especificacao": s.get("especificacao", "")}
        ands = andamentos_de(reg, estado)
        a = {"classificacao": s.get("classificacao", ""), "pedido": s.get("pedido", "")}
        yield None, reg, estado, a, ands, passagens_de(reg, estado, ands)


def ler_tudo(*, pode_ver=None):
    """Passagens, eventos de documento e termos de todos os processos."""
    passagens, eventos, termos, nomes, vistos = [], [], [], {}, set()
    for pasta, reg, estado, a, ands, ps in processos(**({"pode_ver": pode_ver} if pode_ver is not None else {})):
        num = reg["numero"]
        fechadas = [p for p in ps if p.get("saida")]
        rev = revisao_da_saida(pasta, fechadas[-1]["saida"] if fechadas else None)
        for p in ps:
            p.update(numero=num, classe=a.get("classificacao", "") or "sem análise",
                     assunto=reg.get("especificacao") or reg.get("tipo", ""), confianca=confianca_curta(a),
                     prioridade=R.prioridade_de(a, reg), revisao="sem revisão", itens_rev={})
            p["prazo"] = prazo_de(p["classe"])
        if fechadas:                                    # a revisão processual é da última saída
            fechadas[-1]["revisao"], fechadas[-1]["itens_rev"] = rev
            fechadas[-1]["resposta"] = resposta_da_saida(pasta, fechadas[-1]["saida"], a)
        passagens += ps
        for x in ands:
            if x.get("usuario_nome"):
                nomes[x.get("usuario", "")] = x["usuario_nome"]
            if x.get("unidade") != _unidade():
                continue
            desc = x.get("descricao", "")
            for chave, pad in EVENTOS_DOC:
                if pad.search(desc):
                    mb = re.search(r"bloco (\d+)", desc, re.I)
                    k = ("bloco", mb[1], x["data"]) if chave.startswith("bloco") and mb else (num, x["data"], desc)
                    if k not in vistos:
                        vistos.add(k)
                        eventos.append({"tipo": chave, "data": R.data_flex(x["data"]), "usuario": x.get("usuario", ""),
                                       "numero": num, "descricao": desc})
                    break
        if pasta:
            for t in termos_de_aprovacao(reg, pasta):
                t.update(numero=num, pasta=pasta, assunto=reg.get("especificacao") or reg.get("tipo", ""), analise=a)
                termos.append(t)
    eventos = [e for e in eventos if e["data"]]
    return passagens, eventos, termos, nomes


# ------------------------------------------------------------ indicadores
def metricas(passagens, eventos, ini, fim):
    """Indicadores de um intervalo [ini, fim] (datas)."""
    ch = [p for p in passagens if no_periodo(p["chegada"], ini, fim)]
    sa = [p for p in passagens if p.get("saida") and no_periodo(p["saida"], ini, fim)]
    saidas_antes = {}
    retornos = []
    # 2026-12-22 (auditoria): só compara com saídas de passagens anteriores, preservando empates no mesmo minuto.
    for p in passagens:
        if no_periodo(p["chegada"], ini, fim) and any(
                timedelta(0) <= p["chegada"] - s <= timedelta(days=RETORNO_DIAS)
                for s in saidas_antes.get(p["numero"], ())):
            retornos.append(p)
        if p.get("saida"):
            saidas_antes.setdefault(p["numero"], []).append(p["saida"])
    ev = {}
    for e in eventos:
        if no_periodo(e["data"], ini, fim):
            ev[e["tipo"]] = ev.get(e["tipo"], 0) + 1
    rev = [p for p in sa if p["revisao"] != "sem revisão"]
    com_lead = [p for p in sa if p.get("lead") is not None]     # chegada desconhecida: fica fora dos tempos
    leads = [p["lead"] for p in com_lead]
    cycles = [p["cycle"] for p in sa if p.get("cycle") is not None]
    return {"chegadas": len(ch), "saidas": len(sa), "saldo": len(ch) - len(sa),
            "lead": mediana(leads), "lead_p85": (sorted(leads)[min(len(leads) - 1, math.ceil(0.85 * len(leads)) - 1)] if leads else None),
            "cycle": mediana(cycles), "espera": mediana(p["espera"] for p in com_lead),
            "eficiencia": taxa(sum(cycles), sum(p["lead"] for p in sa if p.get("cycle") is not None)),
            "no_prazo": taxa(sum(1 for p in com_lead if p["lead"] <= p["prazo"]), len(com_lead)),
            "niveis": {n: sum(1 for p in sa if p.get("nivel") == n) for n in ("alta", "média", "baixa")},
            "respostas": contar_respostas(sa), "correta": taxa_correta(contar_respostas(sa)),
            "retorno": taxa(len(retornos), len(ch)), "n_retornos": len(retornos),
            "erro": taxa(ev.get("canc_assinatura", 0), ev.get("assinados", 0)),
            "blocos_cancelados": taxa(ev.get("blocos_cancelados", 0), ev.get("blocos", 0)),
            "conformidade": taxa(sum(1 for p in rev if p["revisao"] == "conforme"), len(rev)), "revisadas": len(rev),
            "nao_conforme": taxa(sum(1 for p in rev if p["revisao"] == "não conforme"), len(rev)),
            "eventos": ev, "lista_chegadas": ch, "lista_saidas": sa}


def nome_de(usuario, nomes):
    return R.nome_curto(nomes.get(usuario) or usuario)


def dados_da_semana(ini, fim, *, pode_ver=None):
    d = {"ini": ini, "fim": fim, "gerado": datetime.now(), "cobertura": inicio_da_cobertura()}
    serie = serie_da_caixa(pode_ver=pode_ver)
    d["serie"] = [(dia, n) for dia, n in serie if ini - timedelta(days=35) <= dia <= fim]
    d["estoque_ini"] = estoque_em(serie, ini - timedelta(days=1))
    d["estoque_fim"] = estoque_em(serie, fim)
    passagens, eventos, termos, nomes = ler_tudo(pode_ver=pode_ver)
    d["nomes"] = nomes

    # Semanas: a do relatório e as anteriores (gráficos e comparativo)
    semanas = []
    for k in range(SEMANAS_SERIE - 1, -1, -1):
        si = ini - timedelta(days=7 * k)
        m = metricas(passagens, eventos, si, si + timedelta(days=6))
        m.update(ini=si, parcial=si < d["cobertura"], estoque=estoque_em(serie, si + timedelta(days=6)))
        semanas.append(m)
    d["semanas"] = semanas
    d["atual"] = semanas[-1]
    d["anterior"] = semanas[-2]
    completas_antes = [s for s in semanas[:-1] if not s["parcial"]][-SEMANAS_MEDIA:]
    d["n_media"] = len(completas_antes)

    def med(chave):
        return media(s[chave] for s in completas_antes) if completas_antes else None
    d["media"] = {k: med(k) for k in ("chegadas", "saidas", "saldo", "lead", "cycle", "espera", "eficiencia", "no_prazo",
                                      "retorno", "erro", "conformidade", "correta")}
    jan_ini = max(d["cobertura"], ini - timedelta(days=7 * (SEMANAS_MEDIA - 1)))
    d["janela_ini"] = jan_ini
    d["janela"] = metricas(passagens, eventos, jan_ini, fim)
    n_jan = max(1, ((fim - jan_ini).days + 1) // 7)
    d["n_janela"] = n_jan

    # Capacidade e previsão
    janela_sem = [s for s in semanas if not s["parcial"]][-SEMANAS_MEDIA:]
    d["capacidade"] = media(s["saidas"] for s in janela_sem)
    d["demanda"] = media(s["chegadas"] for s in janela_sem)
    d["semanas_estoque"] = (d["estoque_fim"] / d["capacidade"]) if d["capacidade"] and d["estoque_fim"] else None

    # Caixa atual
    caixa = R.linhas_visiveis(R.processos_na_caixa(), pode_ver)
    d["caixa_n"] = len(caixa)
    d["caixa_coleta"] = max((v["_coletado"] for v in caixa), default="")[:10]
    idades = [v["_dias"] for v in caixa if v["_dias"] >= 0]
    d["idade_mediana"] = round(statistics.median(idades)) if idades else None
    d["acima_prazo"] = sum(1 for v in caixa if v["_dias"] > prazo_de(v.get("Classificação", "")))
    faixas = {r: 0 for _, r in FAIXAS_IDADE}
    for x in idades:
        faixas[next(r for lim, r in FAIXAS_IDADE if x <= lim)] += 1
    d["faixas"] = list(faixas.items())
    por_classe = {}
    for v in caixa:
        k = v.get("Classificação") or "sem análise"
        por_classe[k] = por_classe.get(k, 0) + 1
    d["por_classe"] = sorted(por_classe.items(), key=lambda kv: -kv[1])
    d["sem_atribuicao"] = sum(1 for v in caixa if not R.atribuido(v))
    d["antigos_n"] = sum(1 for v in caixa if v.get("_dias", 0) > 30)
    d["situacao"], d["alertas_gerenciais"] = situacao_gerencial(
        parcial=d["atual"]["parcial"], sem_responsavel=d["sem_atribuicao"], antigos=d["antigos_n"]
    )
    d["controle"] = [v for v in caixa if v.get("Classificação") == "Diligência de órgão de controle"]
    d["prontos"] = [v for v in caixa if situacao_gerest(v.get("Situação na GEREST")) == "pronto e assinado"]
    d["mais_antigos"] = sorted((v for v in caixa if v["_dias"] >= 0), key=lambda v: -v["_dias"])[:6]

    # Afastamentos (férias, licenças)
    try:
        import sei_afastamentos as A
        regs = A.atualizar() if pode_ver is None else [r for r in A.registros() if pode_ver(r.get("numero"))]
        d["afast_semana"] = A.no_intervalo(ini, fim, regs)
        hoje = date.today()                          # só quem está em gozo: futuros e sem período ficam de fora
        d["afast_hoje"] = [p for p in A.no_intervalo(hoje, hoje, regs) if p not in d["afast_semana"]]
        d["afast_mod"] = A
    except Exception as e:
        print(f"(afastamentos: {e})", file=sys.stderr)
        d["afast_semana"], d["afast_hoje"], d["afast_mod"] = [], [], None

    # Equipe: quem movimentou na janela ou tem carga hoje
    carga, antigos = {}, {}
    for v in caixa:
        quem = R.atribuido(v)
        if quem:
            carga[quem] = carga.get(quem, 0) + 1
            if v["Dias atribuído"].isdigit() and int(v["Dias atribuído"]) > 30:
                antigos[quem] = antigos.get(quem, 0) + 1
    por = {}
    for e in eventos:
        if no_periodo(e["data"], jan_ini, fim):
            por.setdefault(nome_de(e["usuario"], nomes), []).append(e)
    sa_jan = d["janela"]["lista_saidas"]
    equipe = []
    for nome in set(por) | {nome_de(p["usuario"], nomes) for p in sa_jan} | set(carga):
        minhas = [p for p in sa_jan if nome_de(p["usuario"], nomes) == nome]
        sem = [p for p in minhas if no_periodo(p["saida"], ini, fim)]
        evs = por.get(nome, [])
        ev_sem = [e for e in evs if no_periodo(e["data"], ini, fim)]
        cont = lambda lst, t: sum(1 for e in lst if e["tipo"] == t)   # noqa: E731
        rev = [p for p in minhas if p["revisao"] != "sem revisão"]
        ausente = [p for p in d["afast_semana"] if mesma_pessoa(p.get("servidor", ""), nome)]
        ausente += [p for p in d["afast_hoje"] if mesma_pessoa(p.get("servidor", ""), nome)]
        equipe.append({"nome": nome, "saidas": len(sem), "media": len(minhas) / n_jan,
                       "lead": mediana(p["lead"] for p in minhas), "cycle": mediana(p["cycle"] for p in minhas),
                       "no_prazo": taxa(sum(1 for p in minhas if p.get("lead") is not None and p["lead"] <= p["prazo"]),
                                        sum(1 for p in minhas if p.get("lead") is not None)),
                       "assinados": cont(evs, "assinados"), "canc": cont(evs, "canc_assinatura"),
                       "gerados_sem": cont(ev_sem, "gerados"), "assinados_sem": cont(ev_sem, "assinados"),
                       "conformes": sum(1 for p in rev if p["revisao"] == "conforme"), "revisadas": len(rev),
                       "carga": carga.get(nome, 0), "antigos": antigos.get(nome, 0), "ausente": ausente,
                       "ativo": bool(evs or minhas)})
    d["equipe"] = sorted(equipe, key=lambda x: (-x["saidas"], -x["media"], -x["carga"], x["nome"]))
    ativos = [x for x in equipe if x["ativo"]]
    d["ativos"] = len(ativos)
    if d["afast_mod"] and ativos:                     # capacidade da próxima semana, descontando ausências
        A = d["afast_mod"]
        p_ini = fim + timedelta(days=8 - fim.isoweekday()) if fim.weekday() != 6 else fim + timedelta(days=1)
        p_fim = p_ini + timedelta(days=4)
        fora = 0
        for p in A.no_intervalo(p_ini, p_fim, regs):
            if any(mesma_pessoa(p.get("servidor", ""), x["nome"]) for x in ativos):
                fora += A.dias_uteis(max(p["ini"], p_ini), min(p["fim"], p_fim))
        d["proxima_semana"] = (p_ini, p_fim)
        d["dias_fora_prox"] = fora
        d["capacidade_ajustada"] = (d["capacidade"] * (1 - fora / (5 * len(ativos)))) if d["capacidade"] else None

    # Aprovações de projeto concluídas (termo assinado por todos) na semana e antes (contexto do mapa)
    bairros = bairros_do_mapa()
    d["aprovacoes"] = []
    d["aprovacoes_antes"] = []
    try:
        import sei_mapa
    except Exception:
        sei_mapa = None
    for t in sorted((t for t in termos if t["finalizado"] and t["data_final"]), key=lambda t: t["data_final"]):
        if t["data_final"].date() > fim:
            continue
        semana = no_periodo(t["data_final"], ini, fim)
        loc = None
        if sei_mapa:
            textos = [(t["arquivo"], t["texto"])]
            for arq in sorted((t["pasta"] / "documentos").glob("*.txt")):
                if arq.name != t["arquivo"]:
                    try:
                        textos.append((arq.name, arq.read_text(encoding="utf-8", errors="replace")[:200000]))
                    except OSError:
                        pass
            try:
                loc = sei_mapa.localizar(t["numero"], textos, t["objeto"] or t["assunto"],
                                         extras=bairros.get(R.so_digitos(t["numero"]), [])[:3] if semana else ())
            except Exception as e:
                print(f"(mapa {t['numero']}: {e})", file=sys.stderr)
        t["local"] = loc
        (d["aprovacoes"] if semana else d["aprovacoes_antes"]).append(t)
    d["mapa_mod"] = sei_mapa

    # Relacionados das chegadas (regras, sem Claude)
    try:
        import sei_relacionados
        if pode_ver is None:
            sei_relacionados.atualizar()
    except Exception as e:
        print(f"(relacionados: {e})", file=sys.stderr)
    d["rel_chegadas"] = [(x, R.relacionados_auto(x["numero"])) for x in d["atual"]["lista_chegadas"]]
    if pode_ver is not None:
        d["rel_chegadas"] = [(x, [r for r in rel if pode_ver(r.get("processo"))])
                             for x, rel in d["rel_chegadas"]]
    d["rel_chegadas"] = [(x, r) for x, r in d["rel_chegadas"] if r]

    # Trabalho do robô (logs/eventos.jsonl)
    rob = {"analises": 0, "profundas": 0, "revisoes": 0, "varreduras": 0}
    try:
        linhas = (BASE / "logs" / "eventos.jsonl").read_text(encoding="utf-8").splitlines()
    except Exception:
        linhas = []
    for l in linhas:
        try:
            ev = json.loads(l)
            quando = datetime.fromisoformat(ev.get("t", ""))
        except Exception:
            continue
        if not no_periodo(quando, ini, fim) or (ev.get("unidade") or sei_unidades.PADRAO) != sei_unidades.ativa():
            continue
        tipo, chamada = ev.get("tipo", ""), ev.get("chamada", "")
        if pode_ver is not None:
            processo = ev.get("processo")
            if processo and not pode_ver(processo):
                continue
            if not processo and not (tipo == "claude" and chamada == "caixa"
                                     or tipo == "tarefa" and "varredura" in ev.get("nome", "")):
                continue
        if tipo == "claude" and ev.get("codigo") == 0 and chamada in ("analise", "caixa"):
            rob["analises"] += 1
        elif tipo == "claude" and ev.get("codigo") == 0 and chamada == "revisao":
            rob["revisoes"] += 1
        elif tipo.startswith("minuciosa_") and ev.get("ok"):
            rob["profundas"] += 1
        elif tipo == "tarefa" and "varredura" in ev.get("nome", ""):
            rob["varreduras"] += 1
    d["robo"] = rob
    return limpar_dados(d, pode_ver)


def mesma_pessoa(a, b):
    """Compara pelo primeiro e último nome ("Efraim Soares Bernardes" = "Efraim Bernardes")."""
    a, b = R.nome_curto(a or "").lower(), R.nome_curto(b or "").lower()
    return bool(a) and a == b


# ------------------------------------------------------------ LaTeX
SUBST = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
         "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
         "/": r"/\allowbreak{}", "[": "{[}",                     # siglas longas (SEINFRA/DIRPPO) quebram na barra
         '"': r"\textquotedbl{}"}    # 2026-11-13: aspas antes de "}" abortavam o pdflatex (atalho do babel brazil)


# Símbolos de engenharia que a fonte não tem: viram matemática do LaTeX (antes "≥ 1,0 m" saía "1,0 m")
MATEMATICA = {"≥": r"$\geq$", "≤": r"$\leq$", "≠": r"$\neq$", "≈": r"$\approx$", "√": r"$\surd$", "∑": r"$\Sigma$",
              "→": r"$\rightarrow$", "←": r"$\leftarrow$", "↔": r"$\leftrightarrow$", "⇒": r"$\Rightarrow$",
              "∞": r"$\infty$", "±": r"$\pm$", "−": "-", "∆": r"$\Delta$", "⋅": r"$\cdot$", "∴": r"$\therefore$",
              "α": r"$\alpha$", "β": r"$\beta$", "γ": r"$\gamma$", "δ": r"$\delta$", "ε": r"$\varepsilon$",
              "θ": r"$\theta$", "λ": r"$\lambda$", "μ": r"$\mu$", "π": r"$\pi$", "ρ": r"$\rho$", "σ": r"$\sigma$",
              "τ": r"$\tau$", "φ": r"$\phi$", "ω": r"$\omega$", "Δ": r"$\Delta$", "Σ": r"$\Sigma$", "Ω": r"$\Omega$",
              "Φ": r"$\Phi$", "γ": r"$\gamma$", "η": r"$\eta$", "ν": r"$\nu$", "ξ": r"$\xi$", "ψ": r"$\psi$",
              "⁰": r"\textsuperscript{0}", "¹": r"\textsuperscript{1}", "⁴": r"\textsuperscript{4}",
              "⁵": r"\textsuperscript{5}", "⁶": r"\textsuperscript{6}", "⁷": r"\textsuperscript{7}",
              "⁸": r"\textsuperscript{8}", "⁹": r"\textsuperscript{9}", "⁻": r"\textsuperscript{-}",
              "₀": r"\textsubscript{0}", "₁": r"\textsubscript{1}", "₂": r"\textsubscript{2}", "₃": r"\textsubscript{3}"}


def esc(t, n=None):
    t = re.sub(r"\s+", " ", str(t if t is not None else "")).strip()
    t = t.replace("⌀", "Ø")
    t = "".join(ch for ch in t if (ord(ch) < 0x2190 and not 0x370 <= ord(ch) < 0x400) or ch in "–—…•"
                or ch in MATEMATICA)   # sem emojis nem letras gregas que a fonte não tem
    t = "".join(ch for ch in t if unicodedata.category(ch) != "So"
                and (unicodedata.category(ch) not in ("Cf", "Cc") or ch in MATEMATICA))   # invisíveis abortam o pdflatex
    t = t.replace("“", "``").replace("”", "''")
    if n:
        t = R.curto(t, n)
    return "".join(MATEMATICA.get(ch) or SUBST.get(ch, ch) for ch in t)


def campos_assunto_processo(numero, raiz=None, *, dados=None, analise=None, completo=False):
    """Classificação, especificação e origem na unidade ativa, ou None sem registro."""
    raiz = raiz or sei_unidades.raiz()
    numero = R.formatar_numero(numero)
    chave = numero.replace(".", "_")
    estado = raiz / "estado" / f"{chave}.json"
    est = R.ler_json(estado)
    est = est if isinstance(est, dict) else {}
    if not (est or estado.is_file() or dados or analise):
        return None
    caminho = est.get("pasta") or est.get("pasta_lista")
    pasta = Path(caminho) if caminho else None

    def ler_registro(arq):
        registro = R.ler_json(arq)
        return registro if isinstance(registro, dict) else {}

    reg = ler_registro(pasta / "dados.json") if pasta else {}
    atual = ler_registro(pasta / "analise.json") if pasta else {}
    anterior = ler_registro(pasta / "analise_anterior.json") if pasta else {}
    if pasta and est.get("pasta_lista"):
        lista = Path(est["pasta_lista"])
        if lista.parent.name > pasta.parent.name:
            reg_lista = ler_registro(lista / "dados.json")
            if reg_lista:
                reg = reg_lista
    reg = {**(dados or {}), **{k: v for k, v in reg.items() if v}}
    classe = ((analise or {}).get("classificacao") or (atual or anterior).get("classificacao")
              or reg.get("classe"))
    origem = ""
    espec = (reg.get("especificacao") or "").strip()
    tipo = reg.get("tipo", "")
    if not espec:                 # preserva o objeto de uma leitura anterior, dentro da mesma unidade
        caixa = raiz / "caixa"
        leituras = sorted((*caixa.glob(f"*/{chave}/dados.json"), *caixa.glob(f"*/{numero}/dados.json")), reverse=True)
        for leitura in leituras:
            outro = ler_registro(leitura)
            if (outro.get("especificacao") or "").strip():
                origem = "Especificação da última leitura disponível."
                espec, tipo = outro["especificacao"].strip(), tipo or outro.get("tipo", "")
                break
    if not espec:                  # nenhuma coleta trouxe a especificação: o pedido lido na análise diz do que se trata
        pedido = (analise or {}).get("pedido") or atual.get("pedido") or anterior.get("pedido")
        espec = re.split(r"(?<=[^\d])[.;](\s|$)", str(pedido or "").strip())[0].strip()
        if espec:
            origem = "Objeto identificado na análise."
    if espec.isupper():
        espec = espec.title()
    classe = " ".join(str(classe or tipo or "").split())
    if not espec and "histórico não carregou" in (reg.get("observacao") or "").lower():
        origem = "Não consegui ler o histórico do SEI."
    espec = " ".join(espec.split())
    if not completo:
        classe = R.curto(classe, 65)
        espec = R.curto(espec, 110)
    return classe, espec, origem


def assunto_do_processo(numero, raiz=None, *, completo=False, com_origem=False):
    """Classificação e especificação disponíveis na última coleta da unidade."""
    classe, espec, origem = campos_assunto_processo(numero, raiz, completo=completo) or ("", "", "")
    desc = " - ".join(filter(None, (classe, espec)))
    return (desc, origem) if com_origem else desc


def assunto_para_identificacao(campos):
    if campos is None:
        return ""
    classe, espec, _ = campos
    return f"{classe or 'Classificação indisponível'} - {espec or 'Especificação indisponível'}"


def num_tex(numero, *, pode_ver=None, **dados):
    """Identificação do processo em uma célula que permite quebra de linha."""
    assunto = assunto_para_identificacao(campos_assunto_processo(numero, completo=True, **dados))
    numero = sem_referencias(numero, pode_ver)
    assunto = sem_referencias(assunto, pode_ver)
    return rf"\textbf{{{esc(numero)}}}" + (f" - {esc(assunto)}" if assunto else "")


def celula(*partes):
    r"""Junta partes de uma célula com \newline, pulando as vazias.

    Um \newline no começo da célula aborta a compilação inteira ("There's no line here to
    end"): bastava um processo sem assunto para derrubar o relatório da semana toda.
    """
    return r"\newline ".join(p for p in partes if p and str(p).strip())


def num(x, casas=0):
    if x is None:
        return "—"
    return f"{x:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pc(x):
    return "—" if x is None else f"{100 * x:.0f}\\%"


def dias(x):
    return "—" if x is None else (f"{x:.1f}".replace(".", ",") if x < 10 else f"{x:.0f}")


def delta(atual, ref, fmt="n", menor_melhor=False):
    """Variação em relação à referência, com seta. Sem cor: o sentido bom vem do texto do indicador."""
    if atual is None or ref is None:
        return "—"
    dif = atual - ref
    if abs(dif) < 1e-9:
        return "="
    seta = r"$\uparrow$" if dif > 0 else r"$\downarrow$"
    if fmt == "%":
        txt = f"{abs(100 * dif):.0f} p.p."
    elif fmt == "d":
        txt = dias(abs(dif)) + " d"
    else:
        txt = num(abs(dif), 1 if abs(dif) < 10 and abs(dif) != int(abs(dif)) else 0)
    return f"{seta}\\,{txt}"


def tabela_contagem(itens, total, titulo, largura="58mm"):
    maximo = max((n for _, n in itens), default=0)
    linhas = [rf"\begin{{tabular}}{{@{{}}L{{{largura}}}r r l@{{}}}}", r"\toprule", rf"{esc(titulo)} & n & \% & \\", r"\midrule"]
    for k, n in itens:
        barra = rf"\textcolor{{serie1}}{{\rule{{{max(0.6, 22 * n / maximo):.1f}mm}}{{1.3ex}}}}" if maximo and n else ""
        linhas.append(rf"{esc(k, 60)} & {n} & {pc(taxa(n, total))} & {barra} \\")
    linhas += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(linhas)


EIXO = (r"axis lines*=left, axis line style={gray!60}, tick style={gray!60}, tick label style={font=\scriptsize}, "
        r"label style={font=\scriptsize}, legend style={draw=none, font=\scriptsize, fill=none}, ymin=0, "
        r"ytick style={draw=none}, major grid style={gray!15}, ymajorgrids")


def grafico_fluxo(semanas, largura="11cm", altura="4.6cm"):
    """Barras agrupadas: chegadas × saídas por semana; semanas de dados parciais com fundo cinza."""
    n = len(semanas)
    ymax = max([s["chegadas"] for s in semanas] + [s["saidas"] for s in semanas] + [1]) * 1.18
    rot = ",".join(f"{s['ini']:%d/%m}" for s in semanas)
    parciais = [i for i, s in enumerate(semanas) if s["parcial"]]
    t = [r"\begin{tikzpicture}",
         rf"\begin{{axis}}[ybar, bar width=5pt, width={largura}, height={altura}, {EIXO}, ymax={ymax:.1f}, "
         rf"xmin=-0.6, xmax={n - 0.4}, xtick={{0,...,{n - 1}}}, xticklabels={{{rot}}}, "
         r"legend columns=2, legend style={at={(0,1.03)}, anchor=south west}, legend image code/.code={\draw[#1,draw=none] (0cm,-0.1cm) rectangle (0.25cm,0.12cm);}, "
         r"nodes near coords, nodes near coords style={font=\tiny, color=black!70}, every node near coord/.append style={yshift=-1pt}]"]
    if parciais:
        t.append(rf"\fill[gray!12] (axis cs:-0.6,0) rectangle (axis cs:{max(parciais) + 0.5},{ymax:.1f});")
    t.append(r"\addplot[fill=serie1, draw=none] coordinates {" + " ".join(f"({i},{s['chegadas']})" for i, s in enumerate(semanas)) + "};")
    t.append(r"\addplot[fill=serie2, draw=none] coordinates {" + " ".join(f"({i},{s['saidas']})" for i, s in enumerate(semanas)) + "};")
    t += [r"\legend{Chegadas, Saídas}", r"\end{axis}", r"\end{tikzpicture}"]
    return "\n".join(t)


def grafico_tempos(semanas, largura="11cm", altura="4.4cm"):
    """Linhas: lead time e cycle time medianos das saídas de cada semana (dias)."""
    def pts(chave):
        return " ".join(f"({i},{s[chave]:.1f})" if s[chave] is not None else f"({i},nan)" for i, s in enumerate(semanas))
    vals = [s[k] for s in semanas for k in ("lead", "cycle") if s[k] is not None]
    if not vals:
        return ""
    n = len(semanas)
    ymax = max(vals) * 1.2 + 1
    rot = ",".join(f"{s['ini']:%d/%m}" for s in semanas)
    parciais = [i for i, s in enumerate(semanas) if s["parcial"]]
    t = [r"\begin{tikzpicture}",
         rf"\begin{{axis}}[width={largura}, height={altura}, {EIXO}, ymax={ymax:.1f}, unbounded coords=jump, "
         rf"xmin=-0.6, xmax={n - 0.4}, xtick={{0,...,{n - 1}}}, xticklabels={{{rot}}}, ylabel={{dias}}, "
         r"legend columns=2, legend style={at={(0,1.03)}, anchor=south west}]"]
    if parciais:
        t.append(rf"\fill[gray!12] (axis cs:-0.6,0) rectangle (axis cs:{max(parciais) + 0.5},{ymax:.1f});")
    t.append(rf"\addplot[serie1, line width=1.2pt, mark=*, mark size=1.6pt, mark options={{draw=white}}] coordinates {{{pts('lead')}}};")
    t.append(rf"\addplot[serie2, line width=1.2pt, mark=square*, mark size=1.5pt, mark options={{draw=white}}] coordinates {{{pts('cycle')}}};")
    t += [r"\legend{Lead time, Cycle time}", r"\end{axis}", r"\end{tikzpicture}"]
    return "\n".join(t)


def grafico_estoque(serie, largura="5.2cm", altura="3.4cm"):
    if len(serie) < 2:
        return ""
    lo = min(n for _, n in serie)
    t = [r"\begin{tikzpicture}",
         rf"\begin{{axis}}[width={largura}, height={altura}, {EIXO.replace('ymin=0, ', '')}, ymin={max(0, lo - 20)}, "
         rf"xtick={{0,{len(serie) - 1}}}, xticklabels={{{serie[0][0]:%d/%m},{serie[-1][0]:%d/%m}}}]",
         r"\addplot[serie1, line width=1pt] coordinates {" + " ".join(f"({i},{n})" for i, (_, n) in enumerate(serie)) + "};",
         rf"\addplot[only marks, mark=*, mark size=1.6pt, serie1, mark options={{draw=white}}] coordinates {{({len(serie) - 1},{serie[-1][1]})}};",
         rf"\node[font=\tiny, anchor=south east] at (axis cs:{len(serie) - 1},{serie[-1][1]}) {{{serie[-1][1]}}};",
         r"\end{axis}", r"\end{tikzpicture}"]
    return "\n".join(t)


def grafico_idade(faixas, largura="5.2cm", altura="3.6cm"):
    rot = ",".join(r for r, _ in faixas)
    ymax = max([n for _, n in faixas] + [1]) * 1.25
    return "\n".join([
        r"\begin{tikzpicture}",
        rf"\begin{{axis}}[ybar, bar width=7pt, width={largura}, height={altura}, {EIXO}, ymax={ymax:.0f}, "
        rf"xtick={{0,...,{len(faixas) - 1}}}, xticklabels={{{rot}}}, xticklabel style={{font=\tiny}}, "
        r"nodes near coords, nodes near coords style={font=\tiny}, xlabel={dias na unidade}, enlarge x limits=0.15]",
        r"\addplot[fill=serie1, draw=none] coordinates {" + " ".join(f"({i},{n})" for i, (_, n) in enumerate(faixas)) + "};",
        r"\end{axis}", r"\end{tikzpicture}"])


def grafico_equipe(equipe, n_jan, largura="11cm"):
    """Barras horizontais por servidor: saídas na semana × média semanal da janela."""
    gente = [x for x in equipe if x["saidas"] or x["media"]][:12]
    if not gente:
        return ""
    gente = list(reversed(gente))
    altura = 0.62 * len(gente) + 1.4
    rot = ",".join("{" + esc(x["nome"], 26) + "}" for x in gente)
    xmax = max([x["saidas"] for x in gente] + [x["media"] for x in gente] + [1]) * 1.2
    return "\n".join([
        r"\begin{tikzpicture}",
        rf"\begin{{axis}}[xbar, bar width=4pt, width={largura}, height={altura:.1f}cm, axis lines*=left, "
        r"axis line style={gray!60}, tick label style={font=\scriptsize}, xmin=0, "
        rf"xmax={xmax:.1f}, ytick={{0,...,{len(gente) - 1}}}, yticklabels={{{rot}}}, ytick style={{draw=none}}, "
        r"xmajorgrids, major grid style={gray!15}, enlarge y limits=0.08, "
        r"legend style={draw=none, font=\scriptsize, fill=none, at={(0,1.02)}, anchor=south west}, legend columns=2, "
        r"legend image code/.code={\draw[#1,draw=none] (0cm,-0.1cm) rectangle (0.25cm,0.12cm);}, reverse legend]",
        r"\addplot[fill=serie2, draw=none] coordinates {" + " ".join(f"({x['media']:.2f},{i})" for i, x in enumerate(gente)) + "};",
        r"\addplot[fill=serie1, draw=none] coordinates {" + " ".join(f"({x['saidas']},{i})" for i, x in enumerate(gente)) + "};",
        rf"\legend{{Média semanal ({n_jan} sem.), Saídas na semana}}",
        r"\end{axis}", r"\end{tikzpicture}"])


def linha_kpi(rotulo, chave, d, fmt="n", menor_melhor=False, nota=""):
    at, an, me = d["atual"][chave], d["anterior"][chave], d["media"].get(chave)
    f = {"n": lambda x: num(x), "d": dias, "%": pc, "s": lambda x: ("+" if x and x > 0 else "") + num(x)}[fmt]
    f_med = {"n": lambda x: num(x, 1), "d": dias, "%": pc, "s": lambda x: ("+" if x and x > 0 else "") + num(x, 1)}[fmt]
    ref_fmt = "%" if fmt == "%" else ("d" if fmt == "d" else "n")
    return (rf"{rotulo}{nota} & \textbf{{{f(at)}}} & {f(an)} & {delta(at, an, ref_fmt)} & {f_med(me)} & "
            rf"{delta(at, me, ref_fmt)} \\")


def gerar_tex(d, *, pode_ver=None):
    identificacao = num_tex if pode_ver is None else functools.partial(num_tex, pode_ver=pode_ver)
    geral = pode_ver is not None
    ini, fim = d["ini"], d["fim"]
    per = f"{ini:%d/%m} a {fim:%d/%m/%Y}"
    at, an = d["atual"], d["anterior"]
    t = []
    a = t.append
    a(r"""\documentclass[a4paper,nobib]{tufte-handout}
\usepackage[utf8]{inputenc}
\usepackage[T1]{fontenc}
\usepackage[brazil]{babel}
\usepackage{lmodern}
\renewcommand{\familydefault}{\sfdefault}
\usepackage{booktabs,longtable,array,tikz,xcolor,graphicx,pgfplots,titlesec}
\pgfplotsset{compat=1.18}
% Cores institucionais do manual da marca Prefeitura de Goiânia.
% A logomarca oficial vem do manual (modelos/marca_prefeitura.png): não é recriada.
\definecolor{institucionalverde}{HTML}{006B3F}
\definecolor{institucionalamarelo}{HTML}{FFDD00}
\colorlet{serie1}{institucionalverde}
% O amarelo institucional (#FFDD00) sobre branco quase não se lê: nos gráficos entra o âmbar,
% que é a mesma família e sustenta o contraste. O amarelo segue sendo a cor da marca.
\definecolor{serie2}{HTML}{B8860B}
\colorlet{mapaazul}{institucionalverde}
% Mesmos papéis de texto do modelo comum, para a família de relatórios falar uma língua só.
\definecolor{tinta}{HTML}{1A1A19}
\definecolor{secundario}{HTML}{52514C}
\definecolor{neutro}{HTML}{7B7A73}
\definecolor{fio}{HTML}{DEDEDA}
% A classe Tufte põe título e seções em itálico: com tudo inclinado, nada se destaca.
\titleformat{\section}{\large\bfseries\color{tinta}}{}{0pt}{}[{\color{fio}\titlerule}]
\titlespacing*{\section}{0pt}{18pt}{6pt}
\titleformat{\subsection}{\normalsize\bfseries\color{tinta}}{}{0pt}{}
\titlespacing*{\subsection}{0pt}{12pt}{4pt}
\setcounter{secnumdepth}{0}
\setlength{\tabcolsep}{3pt}
\newcolumntype{L}[1]{>{\raggedright\arraybackslash}p{#1}}
\newcolumntype{R}[1]{>{\raggedleft\arraybackslash}p{#1}}
\renewcommand{\arraystretch}{1.15}
\newcommand{\destaque}[1]{{\large\textbf{#1}}}
\definecolor{ok}{HTML}{2E8B57}\definecolor{atencao}{HTML}{D99A00}\definecolor{problema}{HTML}{C0392B}
\newcommand{\respostaok}{\textcolor{ok}{\rule{5pt}{5pt}}}\newcommand{\respostaat}{\textcolor{atencao}{\rule{5pt}{5pt}}}
\newcommand{\respostanc}{\textcolor{problema}{\rule{5pt}{5pt}}}\newcommand{\respostanr}{\textcolor{gray!50}{\rule{5pt}{5pt}}}""")
    a(rf"\title{{Relatório semanal da {esc(_unidade())}}}")
    a(rf"\author{{Gestão e equipe — semana de {per}}}")
    a(rf"\date{{Já SEI! · gerado em {d['gerado']:%d/%m/%Y às %H:%M}}}")
    a(r"\begin{document}")
    # Mastro igual ao dos demais relatórios, no lugar do \maketitle em itálico da classe Tufte.
    # A marca ocupa a margem larga, à direita do título, sem deslocá-lo.
    a(r"\thispagestyle{empty}")   # o cabeçalho corrente repetia o título na própria página dele
    a(r"{\color{institucionalverde}\rule{\textwidth}{2pt}}\par\vspace{6pt}")
    a(rf"{{\LARGE\color{{tinta}}Relatório semanal da {esc(_unidade())}}}\par\vspace{{4pt}}")
    a(rf"{{\normalsize\color{{secundario}}Gestão e equipe — semana de {per}}}\par\vspace{{2pt}}")
    a(rf"{{\small\color{{neutro}}Já SEI! · gerado em {d['gerado']:%d/%m/%Y às %H:%M}}}\par\vspace{{10pt}}")
    a(r"{\color{fio}\rule{\textwidth}{0.6pt}}\par\vspace{12pt}")
    a(rf"\marginnote[-34mm]{{\includegraphics[width=\linewidth]{{{MARCA.as_posix()}}}}}")

    # ---------- Resumo executivo
    cor_sit = {"crítica": "problema", "atenção": "atencao", "estável": "ok"}.get(d.get("situacao"), "tinta")
    frases = [rf"Situação gerencial: \textbf{{\color{{{cor_sit}}}{d.get('situacao', 'não classificada')}}}. "
              + (rf"Alertas: {esc('; '.join(d.get('alertas_gerenciais', [])))}. " if d.get('alertas_gerenciais') else "")
              + rf"Na semana de {per}, a unidade recebeu \destaque{{{at['chegadas']}}} processos e deu saída em "
              rf"\destaque{{{at['saidas']}}} (saldo {('+' if at['saldo'] > 0 else '')}{at['saldo']}); o estoque "
              rf"{'subiu' if (d['estoque_fim'] or 0) > (d['estoque_ini'] or 0) else 'caiu' if (d['estoque_fim'] or 0) < (d['estoque_ini'] or 0) else 'ficou'} "
              rf"de {num(d['estoque_ini'])} para \destaque{{{num(d['estoque_fim'])}}}."]
    if at["lead"] is not None:
        frases.append(rf"Os processos que saíram ficaram, na mediana, {dias(at['lead'])} dias na unidade "
                      rf"(lead time), dos quais {dias(at['cycle'])} em trabalho (cycle time); {pc(at['no_prazo'])} saíram no prazo.")
    if d["capacidade"]:
        frases.append(rf"A capacidade observada é de {num(d['capacidade'], 1)} saídas por semana para uma demanda de "
                      rf"{num(d['demanda'], 1)}; no ritmo atual, o estoque equivale a "
                      rf"{num(d['semanas_estoque'], 0)} semanas de trabalho.")
    if d["aprovacoes"]:
        frases.append(R.plural(len(d['aprovacoes']), 'aprovação de projeto concluída', 'aprovações de projeto concluídas')
                      + " com o termo assinado.")
    if d["afast_semana"]:
        frases.append(R.plural(len(d['afast_semana']), 'afastamento', 'afastamentos') + " de servidor no período.")
    a(r"\begin{abstract}" + " ".join(frases) + r"\end{abstract}")

    # ---------- Painel de indicadores
    a(r"\section{Painel da gestão}")
    ref_media = f"Média ({d['n_media']} sem.)" if d["n_media"] else "Média"
    a(r"\begin{fullwidth}{\footnotesize\begin{tabular}{@{}L{62mm}R{14mm}R{14mm}R{16mm}R{16mm}R{16mm}@{}}\toprule")
    a(rf"Indicador & Semana & Anterior & $\Delta$ & {ref_media} & $\Delta$ \\ \midrule")
    a(r"\multicolumn{6}{@{}l}{\textit{Fluxo}} \\")
    a(linha_kpi("Chegadas (demanda)", "chegadas", d))
    a(linha_kpi("Saídas (vazão)", "saidas", d))
    a(linha_kpi("Saldo (chegadas $-$ saídas)", "saldo", d, "s"))
    a(r"\multicolumn{6}{@{}l}{\textit{Tempo (mediana das saídas, dias)}} \\")
    a(linha_kpi("Lead time: chegada → saída", "lead", d, "d"))
    a(linha_kpi("Cycle time: início do trabalho → saída", "cycle", d, "d"))
    a(linha_kpi("Espera na fila: chegada → início", "espera", d, "d"))
    a(linha_kpi("Eficiência do fluxo (cycle ÷ lead)", "eficiencia", d, "%"))
    a(r"\multicolumn{6}{@{}l}{\textit{Qualidade e conformidade}} \\")
    a(linha_kpi(f"Saídas no prazo ({PRAZO_PROJETO} d projeto; {PRAZO_PADRAO} d demais)", "no_prazo", d, "%"))
    a(linha_kpi("Respostas corretas (revisão das saídas)", "correta", d, "%"))
    a(linha_kpi("Conformidade da revisão das saídas", "conformidade", d, "%"))
    a(linha_kpi("Taxa de erro: assinaturas canceladas ÷ assinaturas", "erro", d, "%"))
    a(linha_kpi(f"Taxa de retorno: voltaram em até {RETORNO_DIAS} dias", "retorno", d, "%"))
    a(r"\bottomrule\end{tabular}}")
    a(rf"\par{{\scriptsize\itshape \textbf{{Anterior}} e \textbf{{média}}: semanas completas anteriores a esta (até "
      rf"{SEMANAS_MEDIA}). As setas mostram o sentido da variação, não se é bom ou ruim: em tempos, erro e retorno, menor "
      r"é melhor; em saídas, prazo e conformidade, maior é melhor.\par}\end{fullwidth}")
    a(rf"{{\footnotesize Estoque no fim da semana: \textbf{{{num(d['estoque_fim'])}}} processos · idade mediana "
      rf"{num(d['idade_mediana'])} dias · {d['acima_prazo']} acima do prazo de referência · {d['sem_atribuicao']} sem "
      rf"atribuição. Revisões de saída na semana: {at['revisadas']}.\par}}")
    if d["estoque_ini"] is not None and d["estoque_fim"] is not None \
            and abs((d["estoque_fim"] - d["estoque_ini"]) - at["saldo"]) > max(10, at["chegadas"]):
        a(r"\marginnote{\footnotesize A variação do estoque não bate com chegadas menos saídas: a coleta mudou de "
          r"abrangência no período (ex.: primeira varredura completa) ou há saídas ainda não registradas.}")

    # ---------- Fluxo e tempos
    a(r"\section{Fluxo e tempo de atendimento}")
    a(r"\begin{figure}" + grafico_fluxo(d["semanas"])
      + rf"\caption{{Chegadas e saídas por semana (segunda a domingo). Fundo cinza: semanas anteriores a "
        rf"{d['cobertura']:%d/%m}, quando o Já SEI! ainda não acompanhava a caixa inteira — as contagens ficam baixas.}}\end{{figure}}")
    g = grafico_tempos(d["semanas"])
    if g:
        a(r"\begin{figure}" + g + r"\caption{Lead time e cycle time medianos dos processos que saíram em cada semana. "
          r"A distância entre as linhas é a espera na fila, antes de alguém começar a trabalhar no processo.}\end{figure}")
    a(r"\marginnote{\footnotesize \textbf{Lead time}: da chegada à unidade até a saída (remessa ou conclusão). "
      r"\textbf{Cycle time}: da primeira ação da unidade (atribuição, documento gerado, anexado ou assinado) até a saída. "
      rf"\textbf{{Percentil 85}} do lead time na semana: {dias(at['lead_p85'])} dias (85\% saíram em até esse tempo).}}")

    # ---------- Capacidade
    a(r"\section{Capacidade}")
    if d["capacidade"]:
        razao = taxa(d["capacidade"], d["demanda"])
        linhas = [rf"Nas últimas {len([s for s in d['semanas'] if not s['parcial']][-SEMANAS_MEDIA:])} semanas completas, a unidade deu "
                  rf"saída em \textbf{{{num(d['capacidade'], 1)}}} processos por semana e recebeu {num(d['demanda'], 1)} "
                  rf"(capacidade ÷ demanda = {pc(razao)}). Com {d['ativos']} servidores com movimentação no período, são "
                  rf"{num(d['capacidade'] / d['ativos'], 1) if d['ativos'] else '—'} saídas por servidor por semana."]
        if d["semanas_estoque"]:
            linhas.append(rf"O estoque atual ({num(d['estoque_fim'])}) equivale a \textbf{{{num(d['semanas_estoque'], 0)} semanas}} "
                          r"de vazão (lei de Little: tempo médio no sistema = estoque ÷ vazão).")
            if razao is not None and razao < 1:
                linhas.append("Como a demanda supera a vazão, o estoque tende a crescer se nada mudar.")
        if d.get("proxima_semana"):
            p_ini, p_fim = d["proxima_semana"]
            linhas.append(rf"Para a semana de {p_ini:%d/%m} a {p_fim:%d/%m}, as férias e licenças conhecidas tiram "
                          rf"{R.plural(d['dias_fora_prox'], 'dia útil', 'dias úteis')} da equipe: capacidade estimada de "
                          rf"\textbf{{{num(d['capacidade_ajustada'], 1)}}} saídas.")
        a(" ".join(linhas))
    else:
        a("Ainda não há semana completa coletada para medir a capacidade.")
    a(r"\marginnote{\footnotesize Capacidade aqui é a vazão observada (saídas por semana), não a capacidade teórica: "
      r"inclui processos simples (ciência, encaminhamento) e complexos (análise de projeto) com o mesmo peso.}")

    if not geral:
        # ---------- Equipe
        a(r"\section{Equipe}")
        g = grafico_equipe(d["equipe"], d["n_janela"])
        if g:
            a(r"\begin{figure}" + g + rf"\caption{{Saídas por servidor na semana e média semanal desde "
              rf"{d['janela_ini']:%d/%m} ({R.plural(d['n_janela'], 'semana completa', 'semanas completas')}).}}\end{{figure}}")
        if d["equipe"]:
            a(r"\begin{fullwidth}{\scriptsize\begin{longtable}{@{}L{30mm}rrrrrrrrrrL{24mm}@{}}\toprule "
              r"Servidor & Saídas & Média/sem & Lead & Cycle & No prazo & Erro & Revisão & Docs & Carga & {>}30 d & Ausência \\ "
              r"\midrule\endhead")
            for x in d["equipe"]:
                rc = f"{x['conformes']}/{x['revisadas']}" if x["revisadas"] else "—"
                erro = f"{x['canc']}/{x['assinados']}" if x["assinados"] else "—"
                aus = "; ".join(f"{p['tipo'].split('-')[0].split(' ')[0].lower()} {p['ini']:%d/%m}–{p['fim']:%d/%m}"
                                for p in x["ausente"])
                a(rf"{esc(x['nome'], 30)} & {x['saidas']} & {num(x['media'], 1)} & {dias(x['lead'])} & {dias(x['cycle'])} & "
                  rf"{pc(x['no_prazo'])} & {erro} & {rc} & {x['gerados_sem']} & {x['carga']} & {x['antigos'] or ''} & {esc(aus)} \\")
            a(r"\bottomrule\end{longtable}}")
            a(rf"{{\scriptsize\itshape \textbf{{Saídas}}: na semana. \textbf{{Média/sem}}, \textbf{{Lead}}, \textbf{{Cycle}}, "
              rf"\textbf{{No prazo}}, \textbf{{Erro}} e \textbf{{Revisão}}: desde {d['janela_ini']:%d/%m}. \textbf{{Erro}}: "
              r"assinaturas canceladas sobre assinaturas feitas. \textbf{Revisão}: saídas conformes sobre revisadas. "
              r"\textbf{Docs}: documentos gerados na semana. \textbf{Carga}: processos atribuídos hoje; \textbf{>30 d}: "
              r"atribuídos há mais de 30 dias. \textbf{Ausência}: férias e licenças em gozo na semana ou hoje. "
              r"Conta o que aparece no histórico do SEI: mostra movimentação, não mede complexidade nem qualidade técnica.\par}"
              r"\end{fullwidth}")

        # ---------- Afastamentos
        a(r"\section{Férias, licenças e afastamentos}")
        A = d["afast_mod"]
        if d["afast_semana"] or d["afast_hoje"]:
            a(r"{\footnotesize\begin{longtable}{@{}L{30mm}L{26mm}L{24mm}rL{22mm}@{}}\toprule "
              r"Servidor & Tipo & Período & Dias úteis & Situação \\ \midrule\endhead")
            for rotulo, lista in (("Na semana do relatório", d["afast_semana"]), ("Em gozo hoje", d["afast_hoje"])):
                if lista:
                    a(rf"\multicolumn{{5}}{{@{{}}l}}{{\textit{{{rotulo}}}}} \\")
                for p in lista:
                    a(rf"{esc(A.nome_de(p), 30)} & {esc(p['tipo'])} & {p['ini']:%d/%m}–{p['fim']:%d/%m/%Y} & "
                      rf"{A.dias_uteis(p['ini'], p['fim'])} & {esc(p['status'])} \\")
            a(r"\bottomrule\end{longtable}}")
            a(r"\marginnote{\footnotesize Achados nos processos de pessoal da caixa (tipo e especificação do SEI); o período "
              r"vem do resumo da análise ou dos documentos. Se alguma data ou nome estiver desatualizado, peça ao administrador do Já SEI! para ajustar.}")
        else:
            a("Nenhum servidor em férias ou licença na semana do relatório nem hoje.")

    # ---------- Aprovações de projeto concluídas
    a(r"\section{Aprovações de projeto concluídas}")
    ap = d["aprovacoes"]
    if ap:
        pontos = [{"lat": x["local"]["lat"], "lon": x["local"]["lon"], "n": i + 1} for i, x in enumerate(ap) if x.get("local")]
        contexto = [{"lat": x["local"]["lat"], "lon": x["local"]["lon"]} for x in d["aprovacoes_antes"] if x.get("local")]
        mapa = d["mapa_mod"].mapa_tikz(pontos, contexto=contexto) if (pontos and d["mapa_mod"]) else ""
        if mapa:
            a(r"\begin{figure}" + mapa + r"\caption{Empreendimentos com Termo de Aprovação de Projeto assinado na semana "
              r"(números da tabela). Pontos cinza: aprovações anteriores já coletadas.}\end{figure}")
        elif pontos:
            a(r"\marginnote{\footnotesize O mapa não foi gerado (sem acesso aos tiles do OpenStreetMap nesta execução).}")
        a(r"\begin{fullwidth}{\scriptsize\begin{longtable}{@{}rL{60mm}L{18mm}L{44mm}rL{30mm}@{}}\toprule "
          r"\# & Processo e assunto / termo & Interessado & Assinaturas & Dias & Localização \\ \midrule\endhead")
        for i, x in enumerate(ap):
            ass = "; ".join(f"{R.nome_curto(s['nome'])} ({s['data']:%d/%m})" if s.get("data") else R.nome_curto(s["nome"])
                            for s in x["assinaturas"])
            loc = x.get("local")
            onde = (esc(loc["fonte"], 90) + rf" \newline {loc['lat']:.5f}, {loc['lon']:.5f}") if loc else \
                r"\textit{não identificada} (informe em estado/\_localizacoes.json)"
            prazo = "" if x["dias_assinatura"] is None else (r"$^{*}$" if x["dias_assinatura"] > PRAZO_ASSINATURA else "")
            proc = celula(identificacao(x["numero"], dados={**x, "especificacao": x["objeto"] or x["assunto"]}), rf"{{\itshape {esc(x['nome'], 50)}}}" if x.get("nome") else "")
            obj = esc(x["interessado"], 80)
            a(rf"{i + 1} & {proc or '—'} & {obj or '—'} & {esc(ass, 200) if not geral else '—'} & "
              rf"{num(x['dias_assinatura'])}{prazo} & {onde} \\")
        a(r"\bottomrule\end{longtable}}")
        a(rf"{{\scriptsize\itshape Termo finalizado: assinado pela Diretoria de Políticas e Programação de Obras, sem "
          rf"assinatura cancelada depois e sem bloco de assinatura em aberto. \textbf{{Dias}}: da criação do termo à última "
          rf"assinatura; $^{{*}}$ acima dos {PRAZO_ASSINATURA} dias da IN-01/2024 (procedimento interno).\par}}\end{{fullwidth}}")
    else:
        a("Nenhum Termo de Aprovação de Projeto teve todas as assinaturas concluídas nesta semana.")

    # ---------- Perfil da caixa
    a(r"\section{Perfil do estoque}")
    grafico = grafico_estoque(d["serie"])
    estoque = r"Estoque (processos na caixa) nas últimas coletas:\\[2pt]" + grafico + r"\\[6pt]" if grafico else ""
    a(r"\marginnote{\footnotesize " + estoque + r"Processos por tempo na unidade:\\[2pt]"
      + grafico_idade(d["faixas"]) + "}")
    a(rf"Coleta de {esc(d['caixa_coleta'])}: \textbf{{{d['caixa_n']}}} processos, mediana de {num(d['idade_mediana'])} dias na "
      rf"unidade, {d['sem_atribuicao']} sem atribuição.")
    a(r"\par\medskip" + tabela_contagem(d["por_classe"][:9], d["caixa_n"], "Classificação"))

    # ---------- Pontos de atenção
    a(r"\section{Pontos de atenção}")
    if d["controle"]:
        a(rf"\paragraph{{Diligências de órgão de controle ({len(d['controle'])}).}}")
        a(r"\begin{itemize}")
        for v in d["controle"][:8]:
            a(rf"\item {identificacao(v['Processo'])} — {esc(v.get('Pedido', ''), 110)} ({esc(v['Dias na unidade'])} dias)")
        a(r"\end{itemize}")
    if d["prontos"]:
        a(rf"\paragraph{{Documento pronto na {sei_unidades.ativa()}, aguardando assinatura ou envio ({len(d['prontos'])}).}}")
        a(r"\begin{itemize}")
        for v in d["prontos"][:10]:
            a(rf"\item {identificacao(v['Processo'])} — {esc(v.get('Situação na GEREST', ''), 90)}"
              + (rf" · {esc(R.atribuido(v))}" if not geral and R.atribuido(v) else ""))
        a(r"\end{itemize}")
    if d["mais_antigos"]:
        a(r"\paragraph{Há mais tempo na unidade.}")
        a(r"\begin{itemize}")
        for v in d["mais_antigos"]:
            a(rf"\item {identificacao(v['Processo'])} — {esc(v['Dias na unidade'])} dias"
              + (rf" · {esc(R.atribuido(v))}" if not geral and R.atribuido(v) else (" · sem atribuição" if not R.atribuido(v) else "")))
        a(r"\end{itemize}")
    if d["rel_chegadas"]:
        a(rf"\paragraph{{Chegadas com possíveis processos relacionados ({len(d['rel_chegadas'])}).}}")
        a(r"\begin{itemize}")
        for x, rel in d["rel_chegadas"][:6]:
            a(rf"\item {identificacao(x['numero'], dados={**x, 'especificacao': x.get('assunto')})}")
            a(r"\begin{itemize}")
            for r in rel[:3]:
                a(rf"\item {identificacao(r['processo'])}\newline Situação · {esc(r['situacao'])}")
            a(r"\end{itemize}")
        a(r"\end{itemize}")
    rob = d["robo"]
    a(rf"\marginnote{{\footnotesize Apoio do Já SEI! na semana: {rob['varreduras']} varreduras, {rob['analises']} análises, "
      rf"{rob['profundas']} análises aprofundadas e {rob['revisoes']} revisões de saída — rascunhos para o servidor conferir.}}")

    # ---------- Anexo: movimentação
    a(r"\section{Anexo: movimentação da semana}")
    ch, sa = at["lista_chegadas"], at["lista_saidas"]
    a(r"\paragraph{Chegadas.}")
    if ch:
        a(r"{\scriptsize\begin{longtable}{@{}L{77mm}L{22mm}L{10mm}@{}}\toprule "
          r"Processo e assunto & De & Prior. \\ \midrule\endhead")
        for x in sorted(ch, key=lambda p: p["chegada"])[:MAX_LINHAS]:
            processo = identificacao(x["numero"], dados={**x, "especificacao": x.get("assunto")})
            if "Especificação indisponível" in processo:
                processo += " — conferir no SEI"
            a(rf"{processo} {{\tiny {x['chegada']:%d/%m}}} & {esc(x['de'], 22)} & {esc(x['prioridade'])} \\")
        if len(ch) > MAX_LINHAS:
            a(rf"\multicolumn{{3}}{{@{{}}l}}{{\itshape … e mais {len(ch) - MAX_LINHAS}}} \\")
        a(r"\bottomrule\end{longtable}}")
    else:
        a("Nenhuma chegada.")
    a(r"\paragraph{Saídas.}")
    if sa:
        tabela = "L{50mm}L{18mm}" if geral else "L{36mm}L{18mm}L{14mm}"
        servidor = "" if geral else "Servidor & "
        a(rf"{{\scriptsize\begin{{longtable}}{{@{{}}{tabela}rrL{{13mm}}L{{9mm}}@{{}}}}\toprule "
          rf"Processo e assunto & Destino & {servidor}Lead & Cycle & Revisão & Resp. \\ \midrule\endhead")
        for x in sorted(sa, key=lambda p: p["saida"])[:MAX_LINHAS]:
            destino = "concluído" if x["como"] == "Concluído" else (x.get("destino") or "enviado")
            quem = "" if geral else f"{esc(nome_de(x['usuario'], d['nomes']), 30)} & "
            a(rf"{identificacao(x['numero'], dados={**x, 'especificacao': x.get('assunto')})} {{\tiny {x['saida']:%d/%m}}} & {esc(destino, 40)} & "
              rf"{quem}{dias(x['lead'])} & {dias(x.get('cycle'))} & {esc(x['revisao'])} & "
              rf"{RESPOSTA[(x.get('resposta') or {}).get('nivel', 'nao_revisada')][2]} \\")
        if len(sa) > MAX_LINHAS:
            a(rf"\multicolumn{{{6 if geral else 7}}}{{@{{}}l}}{{\itshape … e mais {len(sa) - MAX_LINHAS}}} \\")
        a(r"\bottomrule\end{longtable}}")
    else:
        a("Nenhuma saída.")
    rs = at["respostas"]
    a(r"\marginnote{\footnotesize Fonte: históricos do SEI coletados pelo Já SEI! Chegada e saída contam pela data do "
      r"andamento no SEI; a saída registrada pelo Já SEI! completa o histórico dos processos que já não estão na caixa.\\[3pt]"
      rf"\textbf{{Resposta}} (a unidade respondeu de forma correta?, pela revisão da saída): \respostaok\ {rs['correta']} "
      rf"{'correta' if rs['correta'] == 1 else 'corretas'}, \respostaat\ {rs['ressalvas']} "
      rf"{'correta' if rs['ressalvas'] == 1 else 'corretas'} com ressalva, \respostanc\ {rs['incorreta']} com problema, "
      rf"\respostanr\ {rs['nao_revisada']} sem revisão. Saída sem data de chegada conhecida fica fora dos tempos.}}")
    a(r"\end{document}")
    return "\n".join(t) + "\n"


# ------------------------------------------------------------ PDF
def compilar(tex, destino):
    """Compila com pdflatex (2×) numa pasta temporária. Devolve (ok, log_resumido)."""
    with tempfile.TemporaryDirectory() as tmp:
        arq = Path(tmp) / "relatorio.tex"
        arq.write_text(tex, encoding="utf-8")
        # pdflatex 2× (longtable e margens acertam na segunda); o latexmk tentaria o BibTeX do natbib da classe Tufte
        cmds = [["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "relatorio.tex"]] * 2
        log = ""
        for c in cmds:
            try:
                r = subprocess.run(c, cwd=tmp, capture_output=True, text=True, errors="replace", timeout=300)
            except subprocess.TimeoutExpired:
                # 2026-12-05.8 (dono): retorna o erro ao chamador do relatório.
                return False, "pdflatex: tempo esgotado"
            except FileNotFoundError:
                return False, "LaTeX não instalado (sudo apt-get install texlive-latex-extra texlive-fonts-recommended " \
                              "texlive-lang-portuguese texlive-pictures latexmk)"
            log = (r.stdout or "")[-3000:]
            if r.returncode != 0:
                erros = [l for l in log.splitlines() if l.startswith("!") or "Error" in l]
                return False, "\n".join(erros[-8:]) or log[-800:]
        pdf = Path(tmp) / "relatorio.pdf"
        if not pdf.exists():
            return False, log[-800:]
        destino.parent.mkdir(parents=True, exist_ok=True)
        with caminho_atomico(destino) as temporario:
            shutil.copy2(pdf, temporario)
        return True, ""


def gerar(ini=None, so_tex=False, *, pode_ver=None, diretorio=None):
    """Gera o relatório da semana que começa em ini (padrão: a semana anterior). Devolve (caminho, erro)."""
    ini = ini or semana_anterior()[0]
    fim = ini + timedelta(days=6)
    opcoes = {"pode_ver": pode_ver} if pode_ver is not None else {}
    tex = gerar_tex(dados_da_semana(ini, fim, **opcoes), **opcoes)
    tex = sem_referencias(tex, pode_ver)
    pasta = diretorio or pasta_saida()
    pasta.mkdir(parents=True, exist_ok=True)
    nome = f"relatorio_semanal_{ini.isoformat()}"
    gravar_atomico(pasta / f"{nome}.tex", tex)
    if so_tex:
        return pasta / f"{nome}.tex", ""
    destino = pasta / f"{nome}.pdf"
    ok, erro = compilar(tex, destino)
    return (destino if ok else None), erro


def texto_semana(ini=None, *, pode_ver=None):
    """M-20261107-9: versão em texto do semanal, para quando o PDF falhar (os números principais da semana)."""
    ini = ini or semana_anterior()[0]
    fim = ini + timedelta(days=6)
    d = dados_da_semana(ini, fim, **({"pode_ver": pode_ver} if pode_ver is not None else {}))
    at, an = d["atual"], d["anterior"]
    pct = lambda x: "—" if x is None else f"{x:.0%}"
    dd = lambda x: "—" if x is None else f"{x:.1f}".replace(".", ",")
    return "\n".join([
        f"Semana de {ini:%d/%m} a {fim:%d/%m/%Y} (anterior entre parênteses)",
        f"• Chegadas {at['chegadas']} ({an['chegadas']}) · saídas {at['saidas']} ({an['saidas']}) · saldo {at['saldo']:+d}",
        f"• Lead time mediano {dd(at['lead'])} d ({dd(an['lead'])}) · no prazo {pct(at['no_prazo'])} ({pct(an['no_prazo'])})",
        f"• Resposta correta {pct(at['correta'])} ({pct(an['correta'])}) · retorno {pct(at['retorno'])} · "
        f"conformidade {pct(at['conformidade'])} em {at['revisadas']} revisadas"])


def resumo_semana(ini=None, *, pode_ver=None):
    """2026-12-07.4 (dono): os pontos principais do semanal numa mensagem curta, para ler sem abrir o PDF.
    Texto simples (quem manda escapa o HTML), uma informação por linha."""
    ini = ini or semana_anterior()[0]
    fim = ini + timedelta(days=6)
    d = dados_da_semana(ini, fim, **({"pode_ver": pode_ver} if pode_ver is not None else {}))
    at, an = d["atual"], d["anterior"]
    linhas = [f"Semana de {ini:%d/%m} a {fim:%d/%m/%Y}",
              f"📥 Chegaram: {at['chegadas']} (semana anterior: {an['chegadas']})",
              f"📤 Saíram: {at['saidas']} (semana anterior: {an['saidas']})"]
    caixa = f"📦 Na caixa: {d['caixa_n']}"
    if d.get("acima_prazo"):
        caixa += f" · {d['acima_prazo']} acima do prazo"
    linhas.append(caixa)
    if at.get("lead") is not None:
        linhas.append(f"⏱️ Tempo mediano até sair: {at['lead']:.1f} dias".replace(".", ","))
    if at.get("correta") is not None:
        linhas.append(f"✅ Respostas corretas: {at['correta']:.0%}")
    situacao = f"🚦 Situação: {d['situacao']}"
    if d.get("alertas_gerenciais"):
        situacao += " · " + " · ".join(d["alertas_gerenciais"][:3])
    linhas.append(situacao)
    return "\n".join(linhas)


def main():
    args = sys.argv[1:]
    ini = next((date.fromisoformat(a) for a in args if re.fullmatch(r"\d{4}-\d{2}-\d{2}", a)), None)
    if ini and ini.weekday() != 0:
        ini -= timedelta(days=ini.weekday())
    caminho, erro = gerar(ini, so_tex="--tex" in args)
    print(caminho or f"Não gerei o PDF: {erro}")
    return 0 if caminho else 1


if __name__ == "__main__":
    sys.exit(main())
