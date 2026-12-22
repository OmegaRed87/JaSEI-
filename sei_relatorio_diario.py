#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""Relatório diário da unidade: mensagens HTML do Telegram e um PDF (modelos/relatorio_gerest.tex) com o que
chegou, o que saiu (e se a resposta da unidade estava correta, pela revisão da saída) e o que a unidade fez.
Processo de férias, licença ou afastamento traz o nome do servidor e o período.

Só sai em dia útil (segunda a sexta, fora dos feriados), com o dia útil anterior; na segunda, a sexta (o que houver
no fim de semana vem junto). O título só cita os dias úteis da janela.

Janela: entre duas varreduras completas da caixa (do início de uma ao início da seguinte). O que aconteceu
depois do início da última varredura entra no relatório seguinte, então nada é contado duas vezes nem fica de
fora entre um relatório e outro. Sem varredura nova (a rotina não roda às sextas e sábados à noite), não há
relatório: a movimentação acumulada vai no próximo.

Só lê os arquivos da coleta (caixa/, estado/, logs/): não abre o SEI e não usa o Claude.

Uso:  python sei_relatorio_diario.py                     → última janela (penúltima → última varredura) + PDF
      python sei_relatorio_diario.py 2026-10-20          → janela que termina na varredura daquela noite
      python sei_relatorio_diario.py --desde 2026-10-19T20:00
"""
from sei_arquivo import gravar_atomico
import html
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

BASE = Path.home() / "sei_coleta"


def pasta_pdf():
    return sei_unidades.raiz() / "relatorios" / "diario"
import sei_resumo as R  # noqa: E402
import sei_relatorio as S  # noqa: E402
import sei_unidades
from sei_visibilidade import CAMPO_SERVIDORES_DONO, NUMERO_SEI, limpar_dados, ocorrencias_servidores, sem_referencias



def _unidade():
    """Unidade ativa no SEI (ex.: SEINFRA/GERCON), lida na hora: o módulo fica carregado entre unidades."""
    return R.sei_un()


def __getattr__(nome):          # compatibilidade: modulo.UNIDADE segue a unidade ativa
    if nome == "UNIDADE":
        return _unidade()
    raise AttributeError(nome)


def _da_unidade(e):
    """Linha dos logs globais (processos.jsonl, varreduras.jsonl) é da unidade ativa? Sem o campo, é da GEREST
    (o histórico antigo é todo dela)."""
    return (e.get("unidade") or "GEREST") == sei_unidades.ativa()

VARREDURA_MIN = 50              # varredura com menos processos que isto é de processos escolhidos, não da caixa
COBERTURA_MIN = 0.9             # a varredura precisa ter passado por esta fração da caixa para servir de limite
FOLGA_CORTE_MIN = 3             # o corte é o início da varredura menos isto (a lista da caixa é lida antes)
LIMITE_MSG = 3900               # tamanho de cada mensagem do Telegram
DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]

RE_GERADO = re.compile(r"^gerad[oa] documento \w+\s+(\d{6,9})\b\s*(?:\(([^)]*)\))?", re.I)
RE_ASSINADO = re.compile(r"^assinad[oa] documento\s+(\d{6,9})\b\s*(?:\(([^)]*)\))?", re.I)
RE_EXTERNO = re.compile(r"^registro de documento externo", re.I)
RE_BLOCO = re.compile(r"^bloco (\d+) disponibilizado para (.+)", re.I)
RE_ATRIBUI = re.compile(r"^processo atribu[íi]do para (\S+)", re.I)
RE_CANCELA = re.compile(r"^cancelamento de assinatura", re.I)
RE_EXCLUI = re.compile(r"^exclus[ãa]o do documento", re.I)
RE_SOBRESTA = re.compile(r"^sobrestamento", re.I)
RE_RETOMA = re.compile(r"^remo[çc][ãa]o de sobrestamento", re.I)


def h(t):
    return html.escape(str(t if t is not None else ""), quote=False)


# ------------------------------------------------------------ varreduras e janela
def varreduras():
    """Varreduras da caixa inteira, em ordem: início (do logs/processos.jsonl), fim (logs/varreduras.jsonl),
    tamanho da caixa, modos (aberto, reaproveitado, não visualizado), erros e o conjunto de processos vistos.
    Só entram as que passaram por quase toda a caixa e terminaram (a consulta das saídas é a última etapa)."""
    grupos = {}
    try:
        linhas = (BASE / "logs" / "processos.jsonl").read_text(encoding="utf-8").splitlines()
    except Exception:
        linhas = []
    for l in linhas:
        try:
            e = json.loads(l)
        except Exception:
            continue
        if not _da_unidade(e):
            continue
        g = grupos.setdefault(e.get("varredura", ""), {"de": 0, "modos": {}, "erros": 0, "processos": set()})
        g["de"] = max(g["de"], e.get("de") or 0)
        g["modos"][e.get("modo", "")] = g["modos"].get(e.get("modo", ""), 0) + 1
        g["erros"] += 1 if e.get("erro") else 0
        g["processos"].add(e.get("processo", ""))
    fins = []
    try:
        for l in (BASE / "logs" / "varreduras.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                v = json.loads(l)
                if not _da_unidade(v):
                    continue
                fim = datetime.fromisoformat(v["fim"])
                fins.append((fim - timedelta(minutes=v.get("total_min") or 0), fim, v))
            except Exception:
                continue
    except Exception:
        pass
    saida = []
    for ini_txt, g in grupos.items():
        try:
            ini = datetime.fromisoformat(ini_txt)
        except ValueError:
            continue
        if g["de"] <= 0 or len(g["processos"]) < COBERTURA_MIN * g["de"]:
            continue
        fim = next((f for i, f, _ in fins if abs((i - ini).total_seconds()) <= 300 and f >= ini), None)
        if not fim:
            continue                          # interrompida: as saídas dela não foram consultadas
        v = next(v for i, f, v in fins if f == fim)
        # 2026-12-22 (auditoria): exige cobertura integral pelo modo efetivo; heurística de tamanho só no legado.
        if "caixa_inteira" in v:
            if not v.get("caixa_inteira"):
                continue
        elif v.get("leve"):
            continue
        elif not v.get("completa") and g["de"] < VARREDURA_MIN:
            continue
        saida.append({"inicio": ini, "fim": fim, "corte": ini.replace(second=0) - timedelta(minutes=FOLGA_CORTE_MIN),
                      "de": g["de"], "modos": g["modos"], "erros": g["erros"], "processos": g["processos"],
                      "completa": bool(v.get("completa")), "dia": v.get("dia", "")})
    return sorted(saida, key=lambda v: v["inicio"])


def janela(desde=None, dia=None, agora=None):
    """(varredura inicial, varredura final) do relatório.
    desde: o corte do relatório anterior (a janela começa na varredura desse corte);
    dia: a janela que termina na primeira varredura iniciada depois das 17h desse dia;
    nenhum: a última janela (penúltima → última varredura). None se não houver varredura nova."""
    vs = [v for v in varreduras() if v["fim"] <= (agora or datetime.now())]
    if len(vs) < 2:
        return None
    if dia:
        fim = next((v for v in vs if v["inicio"] >= datetime.combine(dia, datetime.min.time()) + timedelta(hours=17)), None)
    else:
        fim = vs[-1]
    if not fim:
        return None
    antes = [v for v in vs if v["inicio"] < fim["inicio"]]
    if desde:
        if fim["corte"] <= desde:
            return None                       # nada coletado depois do último relatório
        ini = next((v for v in reversed(antes) if v["corte"] <= desde), None) or (antes[0] if antes else None)
    else:
        ini = antes[-1] if antes else None
    return (ini, fim) if ini else None


def dias_cobertos(ini, fim):
    """Dias úteis cujo expediente (7h às 19h) cai dentro da janela [ini, fim): sábado, domingo e feriado não têm
    expediente e ficam fora do título (o que houver neles entra no relatório do dia útil)."""
    d, saida = ini.date(), []
    while d <= fim.date():
        if datetime.combine(d, datetime.min.time()) + timedelta(hours=19) > ini and \
                datetime.combine(d, datetime.min.time()) + timedelta(hours=7) < fim and S.dia_util(d):
            saida.append(d)
        d += timedelta(days=1)
    return saida


def titulo_dos_dias(dias):
    if not dias:
        return ""
    if len(dias) == 1:
        return f"{DIAS[dias[0].weekday()]}, {dias[0]:%d/%m/%Y}".capitalize()
    return f"{DIAS[dias[0].weekday()]} {dias[0]:%d/%m} a {DIAS[dias[-1].weekday()]} {dias[-1]:%d/%m/%Y}".capitalize()


# ------------------------------------------------------------ dados
def nome(usuario, nomes):
    return R.nome_curto(nomes.get(usuario) or usuario or "")


def info_processo(numero, estado):
    """Tipo, especificação e atribuição de um processo que não foi aberto, pela lista da caixa mais recente."""
    for chave in ("pasta_lista", "pasta"):
        reg = R.ler_json(Path(estado.get(chave, "") or "/nao") / "dados.json")
        if reg:
            return reg
    return {"numero": numero}


def dados(ini_v, fim_v, *, pode_ver=None, caixa=None):
    """Tudo o que o relatório mostra, da janela [ini_v["corte"], fim_v["corte"])."""
    if pode_ver is not None:
        def filtrar(v):
            numeros = {n for n in v["processos"] if pode_ver(n)}
            return {**v, "processos": numeros, "de": len(numeros), "erros": 0, "modos": {}}

        ini_v, fim_v = filtrar(ini_v), filtrar(fim_v)
    ini, fim = ini_v["corte"], fim_v["corte"]
    fim_ini = fim_v.get("inicio") or fim
    dentro = lambda q: bool(q) and ini <= q < fim                                   # noqa: E731
    # 2026-12-22 (auditoria): movimento conhecido entre o corte e o início da varredura fica para a próxima janela.
    pos_corte = lambda q: bool(q) and fim <= q <= fim_ini                           # noqa: E731
    ch_pos, sa_pos = set(), set()
    d = {"ini": ini, "fim": fim, "ini_v": ini_v, "fim_v": fim_v, "dias": dias_cobertos(ini, fim),
         "chegadas": [], "saidas": [], "sobrestados": [], "retomados": [], "termos": [],
         "por_servidor": {}, "totais": {}, "atribuicoes": {}, "gerado": datetime.now()}
    nomes, por_num = {}, {}
    tot = d["totais"]
    for pasta, reg, estado, a, ands, ps in S.processos(**({"pode_ver": pode_ver} if pode_ver is not None else {})):
        num = reg["numero"]
        por_num[R.so_digitos(num)] = (pasta, reg, estado, a)
        for x in ands:
            if x.get("usuario_nome"):
                nomes[x.get("usuario", "")] = x["usuario_nome"]
        base = {"numero": num, "assunto": reg.get("especificacao") or reg.get("tipo", ""), "tipo": reg.get("tipo", ""),
                "classe": a.get("classificacao", ""), "prioridade": R.prioridade_de(a, reg),
                "confianca": S.confianca_curta(a) if a else "", "profundidade": R.profundidade_de(a),
                "tipo_leitura_inicial": R.tipo_leitura_inicial(a), "pedido": a.get("pedido"), "atribuido": "", "pasta": pasta}
        ultima = next((q for q in reversed(ps) if q.get("saida")), None)   # a revisão processual é da última saída
        for p in ps:
            if dentro(p.get("chegada")):
                d["chegadas"].append({**base, "quando": p["chegada"], "de": p.get("de", ""), "entrada": p.get("entrada", ""),
                                      "fonte": "historico"})
            elif pos_corte(p.get("chegada")):
                ch_pos.add(R.so_digitos(num))
            if dentro(p.get("saida")):
                d["saidas"].append({**base, **{k: p.get(k) for k in ("saida", "usuario", "usuario_nome", "como",
                                                                     "destino", "nivel", "nivel_motivo", "lead",
                                                                     "fonte_saida", "registro")},
                                    "documento_gerest": a.get("documento_gerest") if p is ultima else None,
                                    "provavel_resposta": a.get("provavel_resposta") if p is ultima else None,
                                    "revisao": S.revisao_da_saida(pasta, p["saida"])[0] if pasta and p is ultima else "sem revisão",
                                    "resposta": S.resposta_da_saida(pasta if p is ultima else None, p["saida"],
                                                                    a if p is ultima else {})})
            elif pos_corte(p.get("saida")):
                sa_pos.add(R.so_digitos(num))
        # o que a unidade fez na janela
        arvore = S.nomes_da_arvore(reg)
        for x in ands:
            q = R.data_flex(x.get("data"))
            if x.get("unidade") != _unidade() or not dentro(q):
                continue
            desc, quem = x.get("descricao", ""), x.get("usuario", "")
            s = d["por_servidor"].setdefault(quem, {"gerados": [], "assinados": 0, "externos": 0, "blocos": 0,
                                                    "saidas": 0, "processos": set(), "cancelados": 0})
            m = RE_GERADO.match(desc)
            if m:
                s["gerados"].append(m[2] or arvore.get(m[1]) or f"documento {m[1]}")
                tot["gerados"] = tot.get("gerados", 0) + 1
            elif RE_ASSINADO.match(desc):
                s["assinados"] += 1
                tot["assinados"] = tot.get("assinados", 0) + 1
            elif RE_EXTERNO.match(desc):
                s["externos"] += 1
                tot["externos"] = tot.get("externos", 0) + 1
            elif RE_BLOCO.match(desc):
                s["blocos"] += 1
                tot["blocos"] = tot.get("blocos", 0) + 1
            elif RE_CANCELA.match(desc):
                s["cancelados"] += 1
                tot["cancelados"] = tot.get("cancelados", 0) + 1
            elif RE_EXCLUI.match(desc):
                pass                              # não tem total próprio, mas conta como trabalho no processo
            elif RE_ATRIBUI.match(desc):
                alvo = RE_ATRIBUI.match(desc)[1]
                d["atribuicoes"][alvo] = d["atribuicoes"].get(alvo, 0) + 1
                tot["atribuicoes"] = tot.get("atribuicoes", 0) + 1
                continue                          # distribuição é da chefia: não conta como trabalho no processo
            elif RE_SOBRESTA.match(desc):
                d["sobrestados"].append({**base, "quando": q, "usuario": quem, "motivo": desc.split(".", 1)[-1].strip()})
            elif RE_RETOMA.match(desc):
                d["retomados"].append({**base, "quando": q, "usuario": quem})
            else:
                continue
            s["processos"].add(num)
        if pasta:
            for t in S.termos_de_aprovacao(reg, pasta):
                if t["finalizado"] and dentro(t["data_final"]):
                    d["termos"].append({**t, "numero": num, "assunto": base["assunto"]})
    for x in d["saidas"]:
        s = d["por_servidor"].setdefault(x["usuario"], {"gerados": [], "assinados": 0, "externos": 0, "blocos": 0,
                                                       "saidas": 0, "processos": set(), "cancelados": 0})
        s["saidas"] += 1
        s["processos"].add(x["numero"])

    # Conferência com a lista da caixa: quem entrou e quem sumiu entre as duas varreduras
    antes, depois = ini_v["processos"], fim_v["processos"]
    ch_hist = {R.so_digitos(x["numero"]) for x in d["chegadas"]}
    sa_hist = {R.so_digitos(x["numero"]) for x in d["saidas"]}
    sob = {R.so_digitos(x["numero"]) for x in d["sobrestados"] + d["retomados"]}   # sobrestado some da lista
    for n in sorted(depois - antes):
        if R.so_digitos(n) in ch_hist or R.so_digitos(n) in ch_pos or R.so_digitos(n) in sob:
            continue
        # Não visualizado (em vermelho) ou com erro: só a lista da caixa, sem histórico (origem e data desconhecidas).
        # A análise que houver é da passagem anterior.
        lista_ = info_processo(n, R.ler_json(sei_unidades.raiz() / "estado" / f"{n.replace('.', '_')}.json"))
        d["chegadas"].append({"numero": n, "assunto": lista_.get("especificacao") or lista_.get("tipo", ""),
                              "tipo": lista_.get("tipo", ""), "classe": "", "prioridade": "", "confianca": "",
                              "profundidade": "", "quando": None, "de": "", "fonte": "lista",
                              "atribuido": lista_.get("atribuido_a", "")})
    for n in sorted(antes - depois):
        if R.so_digitos(n) in sa_hist or R.so_digitos(n) in sa_pos or R.so_digitos(n) in sob:
            continue
        pasta, reg, estado, a = por_num.get(R.so_digitos(n)) or (None, {"numero": n}, {}, {})
        sd = (estado or {}).get("saida") or {}
        if pos_corte(R.data_flex(sd.get("data"))):
            continue
        if re.match(r"sobrest", sd.get("como") or sd.get("acao", ""), re.I):
            continue
        d["saidas"].append({"numero": n, "assunto": reg.get("especificacao") or reg.get("tipo", "") or sd.get("especificacao", ""),
                            "tipo": reg.get("tipo", ""), "classe": (a or {}).get("classificacao", ""), "prioridade": R.prioridade_de(a, reg),
                            "confianca": "", "profundidade": "", "pasta": pasta, "saida": R.data_flex(sd.get("data")),
                            "usuario": sd.get("usuario", ""), "usuario_nome": sd.get("usuario_nome", ""),
                            "como": sd.get("como", "Saiu"), "destino": sd.get("destino", ""), "nivel": "baixa",
                            "nivel_motivo": ("sumiu da caixa; " + (sd.get("acao") or "sem registro da consulta ao SEI")).strip(),
                            "lead": None, "fonte_saida": "lista", "registro": sd, "revisao": "sem revisão",
                            "resposta": S.resposta_da_saida(None, None, {})})

    # Atribuição atual de quem chegou (pela lista da caixa do fim da janela)
    linhas = R.processos_na_caixa() if caixa is None else caixa
    caixa = {R.so_digitos(v["Processo"]): v for v in R.linhas_visiveis(linhas, pode_ver)}
    for x in d["chegadas"]:
        v = caixa.get(R.so_digitos(x["numero"]))
        if v and x["fonte"] == "historico":
            x["atribuido"] = R.atribuido(v)
            x["classe"] = x["classe"] or v.get("Classificação", "")
    for x in d["chegadas"]:
        if x["fonte"] == "lista" and x["atribuido"]:
            x["atribuido"] = nome(x["atribuido"].split(" ")[0] if re.match(r"m\d+$", x["atribuido"]) else x["atribuido"], nomes)
    d["nomes"] = nomes
    d["chegadas"].sort(key=lambda x: (x["quando"] is None, x["quando"] or fim))
    d["saidas"].sort(key=lambda x: (x["saida"] is None, x["saida"] or fim))
    d["respostas"] = S.contar_respostas(d["saidas"])
    d["aviso_coleta"] = aviso_coleta(d)
    d["ausentes"], afast = [], {}
    try:
        import sei_afastamentos as A
        regs = A.atualizar() if pode_ver is None else [r for r in A.registros() if pode_ver(r.get("numero"))]
        hoje = date.today()
        d["ausentes"] = [(A.nome_de(p), p) for p in A.no_intervalo(hoje, hoje, regs)]
        afast = {R.so_digitos(r["numero"]): r for r in regs}
    except Exception as e:
        print(f"(afastamentos: {e})", file=sys.stderr)
    for x in d["chegadas"] + d["saidas"] + d["sobrestados"] + d["retomados"]:
        r = afast.get(R.so_digitos(x["numero"]))
        if r:
            x["afastamento"] = texto_afastamento(r)
    if pode_ver is not None:
        d.update(geral=True, por_servidor={}, atribuicoes={}, ausentes=[], nomes={})
        for x in d["chegadas"] + d["saidas"] + d["sobrestados"] + d["retomados"]:
            for campo in ("usuario", "usuario_nome", "afastamento"):
                x[campo] = ""
            if "atribuido" in x:
                x["atribuido"] = "Sim" if x["atribuido"] else ""
    return limpar_dados(d, pode_ver)


def texto_afastamento(r):
    """'Licença-prêmio de Marcus Magalhães: 04/01/2027 a 02/02/2027 (solicitado)' — processo de pessoal."""
    import sei_afastamentos as A
    per = "; ".join(f"{date.fromisoformat(i):%d/%m/%Y} a {date.fromisoformat(f):%d/%m/%Y}" for i, f in r.get("periodos") or [])
    return (f"{r.get('tipo') or 'Afastamento'} de {A.nome_de(r)}: {per or 'período não identificado nos documentos'}"
            + (f" ({r['status']})" if r.get("status") and r["status"] != "deferido" else ""))


def aviso_coleta(d):
    """Aviso curto quando a varredura do fim da janela não cobriu a caixa (o relatório pode estar incompleto)."""
    v = d["fim_v"]
    total, vistos = max(v["de"], 1), len(v["processos"])
    partes = []
    if vistos < 0.97 * total:
        partes.append(f"a varredura passou por {vistos} de {total} processos")
    if v["erros"] > 0.02 * total:
        partes.append(f"{v['erros']} processos com erro na coleta")
    if v["modos"].get("reaproveitado"):
        partes.append(f"varredura rápida: {v['modos']['reaproveitado']} processos parados não foram reabertos")
    return "; ".join(partes)


# ------------------------------------------------------------ texto (Telegram)
MAX_LINHAS_MSG = 10             # chegadas e saídas listadas na mensagem; o resto vira "e mais N"


def acao_saida(x):
    if x["como"] == "Concluído":
        return "concluído na unidade"
    if x.get("destino"):
        return f"enviado para {x['destino']}"
    return (x.get("como") or "saiu").lower()


def unidade_curta(u):
    """'SEINFRA/DIRPPO' → 'DIRPPO' (dentro da secretaria a sigla basta); outras secretarias ficam por extenso."""
    return re.sub(r"^SEINFRA/", "", u or "")


def plural(n, um, varios):
    return f"{n} {um if n == 1 else varios}"


def gente_do_dia(d):
    nomes = d["nomes"]
    return sorted(((u, s) for u, s in d["por_servidor"].items() if s["processos"]),
                  key=lambda us: (-us[1]["saidas"], -len(us[1]["gerados"]), -us[1]["assinados"], nome(us[0], nomes)))


def texto_ausente(n, p):
    return f"{n} ({p.get('tipo', '').lower()} de {p['ini']:%d/%m} a {p['fim']:%d/%m})"


def nivel_resposta(x):
    if x.get("fonte_saida") == "lista":
        return "sem_registro"
    return (x.get("resposta") or {}).get("nivel", "nao_revisada")


ROTULO_RESPOSTA = {"correta": ("✅", "resposta correta"), "ressalvas": ("⚠️", "resposta correta, com ressalva"),
                   "incorreta": ("❌", "resposta com problema"), "nao_revisada": ("❔", "resposta ainda não conferida"),
                   "sem_registro": ("🔴", "saída sem registro no SEI")}


CONFIANCA = R.CONFIANCA
CONFIANCA_SAIDA = {"correta": "alta", "ressalvas": "média", "incorreta": "baixa"}
RESUMO_SAIDAS = {"correta": ("correta", "corretas"), "ressalvas": ("com ressalva", "com ressalva"),
                 "incorreta": ("com problema", "com problema"),
                 "nao_revisada": ("a conferir", "a conferir"), "sem_registro": ("sem registro", "sem registro")}


def resumo_saidas(saidas):
    contagem = {}
    for x in saidas:
        nivel = nivel_resposta(x)
        contagem[nivel] = contagem.get(nivel, 0) + 1
    return " · ".join(f"{ROTULO_RESPOSTA[nivel][0]} {plural(contagem[nivel], *rotulos)}"
                      for nivel, rotulos in RESUMO_SAIDAS.items() if contagem.get(nivel))


def frase_resumo(d):
    ch, sa = len(d["chegadas"]), len(d["saidas"])
    est, saldo = d["fim_v"]["de"], d["fim_v"]["de"] - d["ini_v"]["de"]
    if ch or sa:
        mov = (f"{'Chegou' if ch == 1 else 'Chegaram'} {plural(ch, 'processo', 'processos')} e "
               f"{'saiu' if sa == 1 else 'saíram'} {sa}; a caixa fechou com {est}"
               + (f" ({'+' if saldo > 0 else '−'}{abs(saldo)} no dia)." if saldo else " (sem variação)."))
    else:
        mov = f"Nenhum processo entrou ou saiu; a caixa segue com {est}."
    frases = [mov]
    if sa:
        rs = d["respostas"]
        ress, prob = rs.get("ressalvas", 0), rs.get("incorreta", 0)
        plenamente = rs.get("correta", 0)
        pend = sa - plenamente - ress - prob
        partes = []
        if plenamente:
            partes.append(f"{plenamente} plenamente correta{'s' if plenamente != 1 else ''}")
        if ress:
            partes.append(f"{ress} correta{'s' if ress != 1 else ''}, com ressalva")
        if prob:
            partes.append(f"{prob} com problema")
        if pend > 0:
            partes.append(f"{pend} ainda sem conferência")
        if not partes:
            partes.append(f"{sa} ainda sem conferência")
        inferidas = sum(1 for x in d["saidas"] if x.get("fonte_saida") == "lista")
        confirmadas = sa - inferidas
        saida = (f"{confirmadas} saída{'s' if confirmadas != 1 else ''} confirmada{'s' if confirmadas != 1 else ''}"
                 + (f" e {inferidas} inferida{'s' if inferidas != 1 else ''}" if inferidas else ""))
        frases.append(f"Das {saida}: " + ", ".join(partes) + ".")
    parcial = bool((d.get("aviso_coleta") or "").strip())
    sem_responsavel = sum(1 for x in d["chegadas"] if not x.get("atribuido"))
    situacao, alertas = S.situacao_gerencial(parcial=parcial, sem_responsavel=sem_responsavel)
    frases.append(f"Situação na {unidade_curta(_unidade())}: {situacao}." + (" " + "; ".join(alertas) + "." if alertas else ""))
    t = d["totais"]
    gente = len(gente_do_dia(d))
    feito = [plural(t[k], um, varios) for k, um, varios in (("gerados", "documento produzido", "documentos produzidos"),
                                                             ("assinados", "assinatura", "assinaturas")) if t.get(k)]
    if feito:
        frases.append("A equipe registrou " + " e ".join(feito)
                      + (f" ({plural(gente, 'servidor', 'servidores')} com atividade)." if gente else "."))
    elif not (ch or sa):
        frases.append("Nenhum documento produzido no SEI.")
    return " ".join(frases)


def dados_assunto(x):
    espec = x.get("especificacao") or x.get("objeto") or x.get("assunto")
    return {**x, "especificacao": espec if espec != x.get("tipo") else ""}


def numero_relatorio(numero):
    """04/12 (dono): só o número; um toque copia (sem /p_ e sem abrir o robô). O cartão abre pelo botão."""
    return R.numero_clicavel(numero)


def identificacao(x):
    return R.identificacao_processo(x["numero"], dados=dados_assunto(x), espacado=True)


def nome_do_processo(x, limite=24, *, pode_ver=None):
    """Rótulo do botão: o empreendimento (projeto) ou quem pediu; sem eles, o fim do número."""
    campos = S.campos_assunto_processo(x["numero"], dados=dados_assunto(x))      # a mesma fonte da identificação
    classe, espec = (campos[0], campos[1]) if campos else (x.get("classe", ""), "")
    # 2026-12-22 (auditoria): campos_assunto_processo relê o disco; limpa referências antes e depois de abreviar.
    classe = sem_referencias(classe, pode_ver)
    espec = sem_referencias(espec, pode_ver)
    pedido = sem_referencias(x.get("pedido") or "", pode_ver)
    return sem_referencias(R.nome_botao(x["numero"], classe, espec, pedido, limite), pode_ver)


def identificacao_tex(x, *, pode_ver=None):
    return S.num_tex(x["numero"], pode_ver=pode_ver, dados=dados_assunto(x))


def pede_atencao(d):
    itens = []
    for x in d["saidas"]:
        if nivel_resposta(x) == "incorreta":
            quem = nome(x.get("usuario"), d["nomes"]) or R.nome_curto(x.get("usuario_nome", ""))
            ponto = (x.get("resposta") or {}).get("ponto")
            acao = unidade_curta(acao_saida(x).replace('para SEINFRA/', 'para ')).replace("na unidade", f"na {unidade_curta(_unidade())}")
            itens.append(f"\n{identificacao(x)}\n📤 {h(acao[:1].upper() + acao[1:])}"
                         + (f" por {h(quem)}" if quem else "") + "\n❌ Problema na resposta"
                         + (f": <i>{h(R.curto(ponto, 160))}</i>" if ponto else ""))
    sem_reg = [x for x in d["saidas"] if nivel_resposta(x) == "sem_registro"]
    if sem_reg:
        titulo = ("⚠️ <b>Saídas a confirmar no SEI</b>\n"
                  f"A lista da caixa indica {plural(len(sem_reg), 'saída', 'saídas')}. "
                  "Não encontrei o registro de envio no histórico.")
        itens.insert(0, R.limitar_itens(titulo, [identificacao(x) for x in sem_reg], 1550, separador=R.ENTRE_ITENS))
    falhas = [p for p in (d["aviso_coleta"] or "").split("; ") if p and not p.startswith("varredura rápida")]
    if falhas:                                    # a varredura rápida é o normal: não é falha para a chefia
        itens.append(f"⚠️ A leitura da caixa à noite ficou incompleta ({h('; '.join(falhas))}); os números podem mudar.")
    return itens


def linha_chegada(x):
    if x.get("de"):
        origem = f"de {h(unidade_curta(x['de']))}"
    elif x.get("entrada") in ("reabertura", "gerado"):
        origem = "reaberto na unidade" if x["entrada"] == "reabertura" else "criado na unidade"
    else:
        origem = "ainda não aberto na unidade"
    situacao = []                                         # 04/12 (dono): cartão em blocos separados por linha em branco
    prioridade = x.get("prioridade")
    if prioridade in R.ICONE_PRIORIDADE:
        situacao.append(f"{R.ICONE_PRIORIDADE[prioridade]} Prioridade {h(prioridade.replace('media', 'média'))}")
    situacao.append("📥 " + origem[:1].upper() + origem[1:])
    if origem != "ainda não aberto na unidade":           # não visualizado: ainda não recebido, sem atribuição
        situacao.append(("👤 Com atribuição" if x["atribuido"] == "Sim" else f"👤 Atribuído a {h(x['atribuido'])}")
                        if x.get("atribuido") else "👤 Sem responsável")
    if x.get("afastamento"):
        situacao.append(f"📅 {h(x['afastamento'])}")
    blocos_ = [identificacao(x), "\n".join(situacao)]
    if x.get("pedido"):                                   # 📌: 💬 já é o ícone de "Manifestação técnica"
        blocos_.append(f"📌 <b>Do que se trata</b>\n<i>{h(R.curto(x['pedido'], 220))}</i>")
    confianca = CONFIANCA.get(x.get("confianca"))
    tipo = x.get("tipo_leitura_inicial")
    if tipo:
        blocos_.append(f"{tipo} · confiança {confianca}" if confianca else tipo)
    elif confianca:
        blocos_.append(f"🎯 Confiança da análise: {confianca}")
    return "\n\n".join(blocos_)


def linha_saida(x, nomes):
    quem = nome(x.get("usuario"), nomes) or R.nome_curto(x.get("usuario_nome", ""))
    nivel = nivel_resposta(x)
    ic, rot = ROTULO_RESPOSTA.get(nivel, ROTULO_RESPOSTA["nao_revisada"])
    destino = unidade_curta(x.get("destino", ""))
    acao = (f"Concluído na {unidade_curta(_unidade())}" if x.get("como") == "Concluído" else f"Enviado para {destino}" if destino
            else (x.get("como") or "saiu").lower())
    nota = (x.get("registro") or {}).get("nota")
    if nota:
        acao += f" ({R.curto(nota, 90)})"
    saida = [f"📤 {h(acao)}" + (f" por {h(quem)}" if quem else "")]
    doc = x.get("documento_gerest") or {}
    documento = doc.get("documento") or doc.get("tipo")
    if documento:
        atende = R.atende_de(x)
        saida.append(f"📝 {h(documento)}" + (f" · atende: {h(atende)}" if atende else ""))
    blocos_ = [identificacao(x), "\n".join(saida)]
    feito = doc.get("observacao") or x.get("provavel_resposta")
    if feito:
        blocos_.append(f"🛠️ <b>O que foi feito</b>\n<i>{h(R.curto(feito, 220))}</i>")
    ponto = (x.get("resposta") or {}).get("ponto")
    confianca = CONFIANCA.get(CONFIANCA_SAIDA.get(nivel), "⚪⚪⚪ ainda não avaliada")
    blocos_.append(f"{ic} <i>{rot}</i>" + (f"\n<i>{h(R.curto(ponto, 160))}</i>" if ponto else "")
                   + f"\n🎯 Confiança na saída: {confianca}")
    return "\n\n".join(blocos_)


def lista(titulo, itens, fazer):
    if not itens:
        return []
    vezes = {}                                   # 02/12: o mesmo processo duas vezes na janela (reaberto 2×) sai uma vez só
    for x in itens[:MAX_LINHAS_MSG]:
        texto = fazer(x)
        vezes[texto] = vezes.get(texto, 0) + 1
    b = [titulo] + [("\n" if i == 0 else f"\n{R.DIVISOR}\n\n") + texto + (f"\n🔁 {n} vezes na janela" if n > 1 else "")
                    for i, (texto, n) in enumerate(vezes.items())]
    if len(itens) > MAX_LINHAS_MSG:
        b.append(f"<i>… e mais {len(itens) - MAX_LINHAS_MSG} (lista completa no PDF, a pedido)</i>")
    return b


def linha_servidor(u, s, nomes, maior):
    n = len(s["processos"])
    azuis = max(1, round(5 * n / maior)) if n else 0
    barra = "🟦" * azuis + "▫️" * (5 - azuis)
    partes = [f"{icone} {plural(qtd, um, varios)}" for qtd, icone, um, varios in (
        (s["saidas"], "📤", "saída", "saídas"), (len(s["gerados"]), "📝", "doc", "docs"),
        (s["assinados"], "✍️", "assinatura", "assinaturas"), (s["externos"], "📎", "anexo", "anexos"),
    ) if qtd]
    linhas = [f"<b>{h(nome(u, nomes) or 'sem usuário')}</b>",
              f"{barra} <b>{plural(n, 'processo', 'processos')}</b>"]
    if partes:
        linhas.append(" · ".join(partes))
    return "\n".join(linhas)


TITULO_SERVIDORES = "Servidores (só para você)"


def servidores_na_janela(ini, fim):
    """Busca também análises atualizadas na janela em pastas de coletas anteriores."""
    encontrados = {}
    for arq in (sei_unidades.raiz() / "caixa").glob("????-??-??/*/analise.json"):
        if any(p.is_symlink() for p in (arq, arq.parent, arq.parent.parent)):
            continue
        if not NUMERO_SEI.fullmatch(arq.parent.name):
            continue
        analise = R.ler_json(arq)
        if not isinstance(analise, dict) or CAMPO_SERVIDORES_DONO not in analise:
            continue
        try:
            quando = datetime.fromisoformat(analise.get("analisado_em", ""))
        except (TypeError, ValueError):
            continue
        if quando.tzinfo is not None or not ini <= quando < fim:
            continue
        numero = R.formatar_numero(arq.parent.name)
        itens = ocorrencias_servidores(analise[CAMPO_SERVIDORES_DONO])
        if itens and (numero not in encontrados or quando > encontrados[numero][0]):
            encontrados[numero] = quando, _unidade(), itens
    return [(numero, unidade, itens) for numero, (_, unidade, itens) in sorted(encontrados.items())]


def linhas_gestao_ia(gestao):
    fila = gestao["fila"]
    linhas = ["Fila de aprofundamento indisponível"]
    if fila is not None:
        por_caixa = fila["por_caixa"]
        total = sum(por_caixa.values())
        caixas = " · ".join(f"{sigla} {quantidade}" for sigla, quantidade in por_caixa.items())
        detalhe = f" ({caixas})" if caixas else ""
        hora = f" às {fila['as']}" if fila.get("as") else ""
        linhas = [f"Fila de aprofundamento: {plural(total, 'processo', 'processos')}{detalhe}, "
                  f"{fila['em_andamento']} em andamento{hora}"]
    problemas = gestao["problemas"]
    if problemas:
        linhas.append("Contas de IA com problema")
        linhas.extend(f"• {conta}: {dados['motivo']}" for conta, dados in sorted(problemas.items()))
    return linhas


def blocos(d, alerta="", *, servidores=()):
    """Pedaços de HTML agrupados em chegadas, saídas e equipe."""
    nomes = d["nomes"]
    data = titulo_dos_dias(d["dias"]) or "Sem dia útil na janela"
    chegadas = [f"📊 <b>Relatório diário · {h(unidade_curta(_unidade()))}</b>\n📅 <i>{h(data)}</i>\n\n"
                f"📥 {plural(len(d['chegadas']), 'entrada', 'entradas')} · 📤 {plural(len(d['saidas']), 'saída', 'saídas')}"]
    if gestao := d.get("gestao_ia"):
        fila, *saude = linhas_gestao_ia(gestao)
        chegadas.append(f"🔬 {h(fila)}")
        chegadas.extend(h(linha) for linha in saude)
    if servidores:
        chegadas.append(f"\n👤 <b>{TITULO_SERVIDORES}</b>")
        for numero, unidade, itens in servidores:
            chegadas.append(f"{numero_relatorio(numero)} · {h(unidade)}")
            chegadas.extend(f"• <b>{h(servidor)}</b> — {h(como)}\n<i>{h(documento)}</i>"
                     for servidor, como, documento in itens)
    atencao = pede_atencao(d)
    if alerta or atencao:
        itens = ([alerta] if alerta else []) + atencao[:MAX_LINHAS_MSG]
        chegadas.append("\n\n🔎 <b>Atenção hoje</b>\n\n" + itens[0])
        chegadas.extend(itens[1:])
        if len(atencao) > MAX_LINHAS_MSG:
            chegadas.append(f"<i>… e mais {len(atencao) - MAX_LINHAS_MSG} (lista completa no PDF, a pedido)</i>")
    chegadas += lista(f"\n\n📥 <b>Chegaram ({len(d['chegadas'])})</b>", d["chegadas"], linha_chegada)
    titulo = f"📤 <b>Saíram ({len(d['saidas'])})</b>\n{resumo_saidas(d['saidas'])}"
    saidas = lista(titulo, d["saidas"], lambda x: linha_saida(x, nomes))
    if d["termos"]:
        saidas.append(f"\n✅ <b>Aprovações de projeto concluídas ({len(d['termos'])})</b>")
        for i, x in enumerate(d["termos"]):
            separador = R.ENTRE_ITENS if i else "\n"
            saidas.append(f"{separador}{identificacao(x)}\n✅ {h(x['nome'])} assinado em {x['data_final']:%d/%m}")
    if d["sobrestados"] or d["retomados"]:
        saidas.append("\n⏳ <b>Sobrestamentos</b> (processo parado à espera de outra providência)")
        for i, x in enumerate(d["sobrestados"]):
            separador = R.ENTRE_ITENS if i else "\n"
            saidas.append(f"{separador}{identificacao(x)}\n⏸️ Sobrestado"
                     + (f" por {h(nome(x['usuario'], nomes))}" if not d.get("geral") else "")
                     + (f"\n<i>{h(R.curto(x['motivo'], 120))}</i>" if x.get("motivo") else ""))
        for i, x in enumerate(d["retomados"]):
            separador = R.ENTRE_ITENS if i or d["sobrestados"] else "\n"
            saidas.append(f"{separador}{identificacao(x)}\n▶️ Retomado"
                     + (f" por {h(nome(x['usuario'], nomes))}" if not d.get("geral") else ""))
    equipe = []
    gente = gente_do_dia(d)
    if gente:
        maior = max(len(s["processos"]) for _, s in gente)
        equipe.append("👥 <b>Atuação da equipe</b>")
        equipe.extend("\n" + linha_servidor(u, s, nomes, maior) for u, s in gente)
    if d.get("geral") and d["totais"].get("atribuicoes"):
        equipe.append(f"\n📋 Distribuídos: {d['totais']['atribuicoes']}")
    elif d["atribuicoes"]:
        dist = ", ".join(f"{h(nome(u, nomes))} {n}" for u, n in sorted(d["atribuicoes"].items(), key=lambda kv: -kv[1]))
        equipe.append(f"\n📋 Distribuídos: {d['totais'].get('atribuicoes', 0)} ({dist})")
    if d["ausentes"]:
        equipe.append("\n📅 <b>Ausentes hoje</b>: " + "; ".join(h(texto_ausente(n, p)) for n, p in d["ausentes"]))
    equipe.append("\n<i>A planilha completa da caixa sai quando você pedir: /planilha</i>")
    return chegadas, saidas, equipe


# ------------------------------------------------------------ PDF (modelos/relatorio_gerest.tex)
def tex_resposta(x):
    if x.get("fonte_saida") == "lista":
        return r"\textcolor{problema}{\rule{6pt}{6pt}}\ \textit{saída não confirmada no histórico do SEI}"
    r = x.get("resposta") or {}
    marca = S.RESPOSTA.get(r.get("nivel", "nao_revisada"), S.RESPOSTA["nao_revisada"])[2]
    txt = rf"{marca}\ \textbf{{{S.esc(r.get('rotulo', 'resposta não revisada'))}}}"
    if r.get("fonte") == "análise":
        tipo = r.get("tipo_leitura_inicial")
        origem = {"📋 Triagem inicial": "triagem inicial", "🪙 Análise econômica": "análise econômica"}
        txt += rf" {{\scriptsize(pela {origem.get(tipo, 'análise')})}}"
    if r.get("ponto"):
        txt += rf"\newline{{\scriptsize {S.esc(r['ponto'], 260)}}}"
    return txt


def gerar_tex(d, *, pode_ver=None, servidores=(), bot_nome=""):
    esc = S.esc
    nomes = d["nomes"]
    est_ini, est_fim = d["ini_v"]["de"], d["fim_v"]["de"]
    saldo = est_fim - est_ini
    rs = d["respostas"]
    av = rs["correta"] + rs["ressalvas"] + rs["incorreta"]
    c = []
    a = c.append
    a(r"\begin{kpis}{4}")
    a(rf"\kpi{{{len(d['chegadas'])}}}{{chegaram}}{{}} & \kpi{{{len(d['saidas'])}}}{{saíram}}{{}} & "
      rf"\kpi{{{est_fim}}}{{na caixa}}{{{'+' if saldo > 0 else ''}{saldo} na janela}} & "
      rf"\kpi[{'problema' if rs.get('incorreta') else 'atencao' if rs.get('ressalvas') else 'ok' if rs.get('correta') else 'tinta'}]"
      rf"{{{S.corretas(rs)}/{av}}}{{respostas corretas}}"
      rf"{{{' · '.join(t for t in (f'{rs[k]} {r}' if rs[k] else '' for k, r in (('ressalvas', 'c/ ressalva'), ('incorreta', 'c/ problema'), ('nao_revisada', 'sem revisão'))) if t)}}} \\")
    a(r"\end{kpis}")
    if d["aviso_coleta"]:
        a(rf"\aviso{{\textbf{{Coleta incompleta}}: {esc(d['aviso_coleta'])}.}}")
    if gestao := d.get("gestao_ia"):
        for linha in linhas_gestao_ia(gestao):
            a(rf"{esc(linha)}\par")

    if servidores:
        a(rf"\section{{{esc(TITULO_SERVIDORES)}}}")
        for numero, unidade, itens in servidores:
            rotulo = esc(numero)
            if bot_nome:
                rotulo = rf"\href{{https://t.me/{bot_nome}?start=p_{R.so_digitos(numero)}}}{{{rotulo}}}"
            a(rf"\textbf{{{rotulo}}} · {esc(unidade)}\par")
            for servidor, como, documento in itens:
                a(rf"{esc(servidor)} — {esc(como)} ({esc(documento)})\par")

    a(rf"\section{{Chegadas ({len(d['chegadas'])})}}")
    if d["chegadas"]:
        a(r"{\small\begin{longtable}{@{}L{108mm}L{36mm}L{26mm}@{}}\toprule "
          r"Processo e assunto & Origem & Atribuído a \\ \midrule\endhead")
        for x in d["chegadas"]:
            origem = (f"de {x['de']}" if x.get("de") else "reaberto na unidade" if x.get("entrada") == "reabertura"
                      else "criado na unidade" if x.get("entrada") == "gerado" else "não aberto ainda (em vermelho)")
            quando = rf"\newline{{\scriptsize {x['quando']:%d/%m %H:%M}}}" if x.get("quando") else ""
            det = f"prioridade {esc(x['prioridade'])}" if x.get("prioridade") else ""
            assunto = S.celula(identificacao_tex(x, pode_ver=pode_ver),
                               rf"\textbf{{{esc(x['afastamento'])}}}" if x.get("afastamento") else "",
                               rf"{{\scriptsize\itshape {det}}}" if det else "")
            a(rf"{assunto} & {esc(origem, 40)}{quando} & {esc(x.get('atribuido') or '—', 30)} \\")
        a(r"\bottomrule\end{longtable}}")
    else:
        a("Nenhuma chegada.")

    a(rf"\section{{Saídas ({len(d['saidas'])})}}")
    if d["saidas"]:
        a(r"{\small\begin{longtable}{@{}L{88mm}L{38mm}L{48mm}@{}}\toprule "
          r"Processo e assunto & Saída & A resposta estava correta? \\ \midrule\endhead")
        for x in d["saidas"]:
            quem = nome(x.get("usuario"), nomes) or R.nome_curto(x.get("usuario_nome", ""))
            quando = f"{x['saida']:%d/%m %H:%M}" if x.get("saida") else "data incerta"
            assunto = S.celula(identificacao_tex(x, pode_ver=pode_ver),
                               rf"\textbf{{{esc(x['afastamento'])}}}" if x.get("afastamento") else "")
            acao = S.celula(esc(acao_saida(x), 50), rf"{{\scriptsize por {esc(quem)}}}" if quem else "",
                            rf"{{\scriptsize {quando}}}")
            a(rf"{assunto} & {acao} & {tex_resposta(x)} \\")
        a(r"\bottomrule\end{longtable}}")
    else:
        a("Nenhuma saída.")

    if d["sobrestados"] or d["retomados"]:
        a(r"\section{Sobrestamentos}")
        a(r"\begin{itemize}")
        for x in d["sobrestados"]:
            a(rf"\item {identificacao_tex(x, pode_ver=pode_ver)} — sobrestado {('por ' + esc(nome(x['usuario'], nomes)) + ' ') if not d.get('geral') else ''}em {x['quando']:%d/%m}"
              + (rf": \textit{{{esc(x['motivo'], 160)}}}" if x.get("motivo") else "")
              + (rf"\newline\textbf{{{esc(x['afastamento'])}}}" if x.get("afastamento") else ""))
        for x in d["retomados"]:
            a(rf"\item {identificacao_tex(x, pode_ver=pode_ver)} — retomado {('por ' + esc(nome(x['usuario'], nomes)) + ' ') if not d.get('geral') else ''}em {x['quando']:%d/%m}")
        a(r"\end{itemize}")

    a(r"\section{O que a unidade fez}")
    t = d["totais"]
    a(f"{plural(t.get('gerados', 0), 'documento gerado', 'documentos gerados')} · "
      f"{plural(t.get('assinados', 0), 'assinatura', 'assinaturas')} · "
      f"{plural(t.get('externos', 0), 'documento externo', 'documentos externos')} · "
      f"{plural(t.get('blocos', 0), 'bloco', 'blocos')} para assinatura"
      + (f" · {plural(t['cancelados'], 'assinatura cancelada', 'assinaturas canceladas')}" if t.get("cancelados") else "")
      + (f" · {plural(t['atribuicoes'], 'atribuição', 'atribuições')}" if t.get("atribuicoes") else "") + ".")
    gente = gente_do_dia(d)
    if gente:
        a(r"{\small\begin{longtable}{@{}L{38mm}rrrrrL{62mm}@{}}\toprule "
          r"Servidor & Saídas & Docs & Assin. & Ext. & Proc. & Documentos gerados \\ \midrule\endhead")
        for u, s_ in gente:
            docs = ", ".join(R.curto(n, 40) for n in s_["gerados"][:6]) + (f" e mais {len(s_['gerados']) - 6}" if len(s_["gerados"]) > 6 else "")
            a(rf"{esc(nome(u, nomes) or 'sem usuário', 34)} & {s_['saidas']} & {len(s_['gerados'])} & {s_['assinados']} & "
              rf"{s_['externos']} & {len(s_['processos'])} & {{\scriptsize {esc(docs)}}} \\")
        a(r"\bottomrule\end{longtable}}")
    elif not d.get("geral"):
        a(r"\textit{Nenhuma ação da unidade registrada no histórico dos processos.}")

    if d["termos"]:
        a(rf"\section{{Aprovações de projeto concluídas ({len(d['termos'])})}}")
        a(r"\begin{itemize}")
        for x in d["termos"]:
            a(rf"\item {identificacao_tex(x, pode_ver=pode_ver)} — {esc(x['nome'])}, assinado em {x['data_final']:%d/%m}")
        a(r"\end{itemize}")
    if d["ausentes"]:
        a(r"\section{Férias, licenças e afastamentos}")
        a("Ausentes hoje: " + "; ".join(esc(texto_ausente(n, p)) for n, p in d["ausentes"]) + ".")
    a(r"\notarodape{Fonte: históricos do SEI coletados pelo Já SEI! entre duas varreduras completas da caixa. "
      r"A resposta é avaliada pela revisão processual que o Já SEI! faz de cada saída.}")
    titulo_dia = titulo_dos_dias(d["dias"]) or f"{d['fim']:%d/%m/%Y}"
    return S.documento_latex("Relatório diário", esc(titulo_dia),
                             esc(f"Movimentação de {d['ini']:%d/%m %H:%M} a {d['fim']:%d/%m %H:%M}"),
                             "\n".join(c), d["gerado"])


def gerar_pdf(d, *, diretorio=None, pode_ver=None, servidores=(), bot_nome=""):
    """Compila o PDF do relatório. Devolve (caminho, erro)."""
    dia = (d["dias"][-1] if d["dias"] else d["fim"].date()).isoformat()
    if (pode_ver is not None or servidores) and diretorio is None:
        raise ValueError("Informe um diretório próprio para o PDF destinado a um chat específico.")
    pasta = diretorio or pasta_pdf()
    destino = pasta / f"relatorio_diario_{dia}.pdf"
    opcoes = {"pode_ver": pode_ver} if pode_ver is not None else {}
    if servidores:
        opcoes.update(servidores=servidores, bot_nome=bot_nome)
    tex = sem_referencias(gerar_tex(d, **opcoes), pode_ver)
    pasta.mkdir(parents=True, exist_ok=True)
    gravar_atomico(pasta / f"relatorio_diario_{dia}.tex", tex)
    ok, erro = S.compilar(tex, destino)
    return (destino if ok else None), erro


def _cortar_html(p, limite):
    """Corta o pedaço em linha inteira (ou no meio da linha, se ela sozinha estoura), sem deixar tag nem entidade
    aberta: o Telegram recusa a mensagem inteira com HTML quebrado."""
    corpo, folga = "", limite - 40            # folga para o "…" e as tags a fechar
    for ln in p.split("\n"):
        if len(corpo) + len(ln) + 1 > folga:
            corpo = corpo or ln[:folga]
            break
        corpo += ln + "\n"
    corpo = re.sub(r"<[^>]*$|&#?\w*$", "", corpo.rstrip("\n"))
    abertas = []
    for fecha, tag in re.findall(r"<(/?)(b|i|u|s|code|pre|a)\b[^>]*>", corpo):
        if not fecha:
            abertas.append(tag)
        elif tag in abertas:
            abertas.remove(tag)
    return corpo + "…" + "".join(f"</{t}>" for t in reversed(abertas))


def montar_mensagens(pedacos, limite=LIMITE_MSG):
    msgs, atual = [], ""
    for p in pedacos:
        if len(p) > limite:
            p = _cortar_html(p, limite)
        if atual and len(atual) + 1 + len(p) > limite:
            msgs.append(atual)
            atual = p.lstrip("\n")
        else:
            atual = f"{atual}\n{p}" if atual else p
    if atual:
        msgs.append(atual)
    return msgs


def botoes_processos(texto, candidatos, pode_ver):
    botoes = []
    vistos = set()
    for numero, icone, nome in candidatos:
        if not NUMERO_SEI.fullmatch(numero):
            continue
        digitos = R.so_digitos(numero)
        # Confira a identificação renderizada após o recorte e o corte por tamanho.
        if (digitos in vistos or sem_referencias(numero, pode_ver) != numero
                or numero_relatorio(numero) not in texto):
            continue
        vistos.add(digitos)
        botoes.append({"text": f"{icone} {sem_referencias(nome, pode_ver)}", "callback_data": f"pc:{digitos}"})
        if len(botoes) == 10:
            break
    return {"inline_keyboard": [botoes[i:i + 2] for i in range(0, len(botoes), 2)]} if botoes else None   # nomes: 2 por linha


def mensagens_telegram(d, alerta, servidores, pode_ver):
    chegadas, saidas, equipe = blocos(d, alerta, servidores=servidores)
    nomes_proc = {x["numero"]: nome_do_processo(x, pode_ver=pode_ver)
                  for g in ("chegadas", "saidas", "termos", "sobrestados", "retomados") for x in d[g]}
    candidatos_chegadas = [(x["numero"], "🔴" if x.get("prioridade") == "alta"
                            else "🗂️" if x.get("atribuido") else "👤") for x in d["chegadas"][:MAX_LINHAS_MSG]]
    ordem = {"incorreta": 0, "sem_registro": 1, "ressalvas": 2, "nao_revisada": 3, "correta": 4}
    niveis = {}
    for x in d["saidas"][:MAX_LINHAS_MSG]:
        numero, nivel = x["numero"], nivel_resposta(x)
        if numero not in niveis or ordem.get(nivel, 3) < ordem.get(niveis[numero], 3):
            niveis[numero] = nivel
    for grupo in ("termos", "sobrestados", "retomados"):
        for x in d[grupo]:
            niveis.setdefault(x["numero"], "nao_revisada")
    candidatos_saidas = sorted(niveis.items(), key=lambda x: ordem.get(x[1], 3))
    candidatos_saidas = [(numero, ROTULO_RESPOSTA.get(nivel, ROTULO_RESPOSTA["nao_revisada"])[0])
                         for numero, nivel in candidatos_saidas]
    candidatos_chegadas += [(x["numero"], ROTULO_RESPOSTA[nivel_resposta(x)][0]) for x in d["saidas"]
                            if nivel_resposta(x) in ("incorreta", "sem_registro")]
    candidatos_chegadas += [(numero, "🗂️") for numero, _, _ in servidores]
    com_nome = lambda cs: [(n, ic, nomes_proc.get(n) or R.formatar_numero(n)[-9:]) for n, ic in cs]  # noqa: E731
    candidatos_chegadas, candidatos_saidas = com_nome(candidatos_chegadas), com_nome(candidatos_saidas)
    mensagens = []
    for pedacos, candidatos in ((chegadas, candidatos_chegadas), (saidas, candidatos_saidas)):
        for texto in montar_mensagens([sem_referencias(b, pode_ver) for b in pedacos]):
            mensagens.append((texto, botoes_processos(texto, candidatos, pode_ver)))
    equipe = montar_mensagens([sem_referencias(b, pode_ver) for b in equipe])
    mensagens.extend((texto, None) for texto in equipe[:-1])
    if equipe:
        mensagens.append((equipe[-1], {"inline_keyboard": [[{"text": "📊 Planilha", "callback_data": "go:planilha"}]]}))
    return mensagens


def gerar(desde=None, dia=None, pdf=True, alerta_prazos=None, *, pode_ver=None, diretorio=None, destinatario=None,
          gestao_ia=None):
    """(lista de pares (texto, teclado), corte final, caminho do PDF ou None) ou (None, motivo, None) quando não há varredura nova."""
    relatorio_admin, relatorio_dono, bot_nome = False, False, ""
    if destinatario is not None:
        from jasei import nucleo as N

        relatorio_admin = bool(N.CHAT_ID and destinatario == N.CHAT_ID and pode_ver is None)
        if relatorio_admin and N.SERVIDORES_DONO_ATIVO:
            relatorio_dono = True
            bot_nome = N.BOT_NOME
    if pdf and (pode_ver is not None or relatorio_dono or (relatorio_admin and gestao_ia)) and diretorio is None:
        raise ValueError("Informe um diretório próprio para o PDF destinado a um chat específico.")
    j = janela(desde=desde, dia=dia)
    if not j:
        return None, "sem varredura nova", None
    d = dados(*j, **({"pode_ver": pode_ver} if pode_ver is not None else {}))
    if relatorio_admin and gestao_ia:
        d = {**d, "gestao_ia": gestao_ia()}
    servidores = servidores_na_janela(d["ini"], d["fim"]) if relatorio_dono else []
    privativo = {"servidores": servidores, "bot_nome": bot_nome} if servidores else {}
    caminho = None
    if pdf:
        try:
            caminho, erro = gerar_pdf(d, **({"diretorio": diretorio} if diretorio is not None else {}),
                                      **({"pode_ver": pode_ver} if pode_ver is not None else {}), **privativo)
            if not caminho:
                detalhe = "falha ao compilar a versão do dono" if servidores else erro
                print(f"(PDF do relatório diário: {detalhe})", file=sys.stderr)
        except Exception as e:
            detalhe = type(e).__name__ if servidores else repr(e)
            print(f"(PDF do relatório diário: {detalhe})", file=sys.stderr)
    alerta = alerta_prazos() if alerta_prazos else ""
    return mensagens_telegram(d, alerta, servidores, pode_ver), j[1]["corte"], caminho


def main():
    args = sys.argv[1:]
    dia = next((date.fromisoformat(a) for a in args if re.fullmatch(r"\d{4}-\d{2}-\d{2}", a)), None)
    desde = None
    if "--desde" in args:
        desde = datetime.fromisoformat(args[args.index("--desde") + 1])
    msgs, corte, pdf = gerar(desde=desde, dia=dia, pdf="--sem-pdf" not in args)
    if not msgs:
        print(f"Sem relatório: {corte}")
        return 1
    for m, _ in msgs:
        print(re.sub(r"<[^>]+>", "", m))
        print("-" * 60)
    print(f"(corte: {corte:%d/%m/%Y %H:%M}; {len(msgs)} mensagem(ns), {sum(len(m) for m, _ in msgs)} caracteres; PDF: {pdf})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
