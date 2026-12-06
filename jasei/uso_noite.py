"""2026-12-06.7 (dono): prestação de contas das análises feitas na janela da noite."""
from collections import defaultdict
from datetime import timedelta

from jasei import antigravity as AG, contas_claude as CC, nucleo as N
from sei_resumo import formatar_numero
from sei_texto import so_digitos

TIPOS = {"triagem": "triagem", "completa": "completa", "minuciosa": "aprofundada",
         "aprofundada": "aprofundada", "continuação": "continuação", "caixa": "análise da caixa"}
RESULTADOS = {"ok": "✅ Concluída", "parcial": "🟡 Parcial", "erro": "❌ Erro",
              "indefinido": "❔ Resultado não registrado"}
FUNDOS = {"minuciosa_fundo", "minuciosa_continua", "minuciosa_virada"}
CHAMADAS = {"claude", "chamada_ia"}
TROCAS = {"usar", "troca_auto"}
SEM_CONTA = "conta não registrada"


def troca(e):
    return e.get("tipo") == "conta_claude" and e.get("etapa") in TROCAS and e.get("para")


def leitura(e):
    if e.get("tipo") != "cota" or e.get("ok") is False:
        return {}
    uso = CC._resumo_uso_troca(e)
    for campo in ("sessao", "semana"):
        if e.get(campo) is not None:
            uso[f"{campo}_pct"] = e[campo]
    return uso


def tipo_analise(e):
    tipo, comando = e.get("tipo"), (e.get("comando") or "").lower()
    if tipo == "analise_noite" and e.get("processo"):
        return e.get("analise") or "completa"
    if e.get("processo") and (tipo in FUNDOS or (tipo == "rotina" and e.get("etapa") == "minuciosa")):
        return e.get("analise") or "aprofundada"
    if tipo == "chamada_ia" and (e.get("analise") or comando.startswith("analisar") or comando == "atualizar-analise.md"):
        return e.get("analise") or ("aprofundada" if "minucios" in comando else "completa")
    if tipo == "claude" and (e.get("analise") or e.get("chamada") in ("analise", "minuciosa", "caixa", "triagem")
                             or comando.startswith(("analis", "triag", "faça a análise"))):
        return e.get("analise") or {"minuciosa": "aprofundada", "caixa": "caixa",
                                   "triagem": "triagem"}.get(e.get("chamada"), "completa")
    return ""


def _processo(e):
    numero = e.get("processo")
    if not numero and e.get("tipo") == "claude":
        numeros = N.numeros_do_texto(e.get("tarefa") or "")
        numero = numeros[0] if len(numeros) == 1 else ""
    numero = str(numero or "")
    unidade, separador, processo = numero.partition(":")
    return (unidade if separador else e.get("unidade"), so_digitos(processo if separador else numero))


def _motivo(e):
    if e.get("limite") or e.get("resultado") == "limite":
        return "limite do plano"
    if e.get("codigo") == 124:
        return "passou do prazo"
    if e.get("parado"):
        return "interrompida"
    return str(e.get("motivo") or "")[:120]


def _resultado(e):
    if e.get("resultado"):
        return e["resultado"] if e["resultado"] in RESULTADOS else "erro"
    if "ok" in e or e.get("codigo") is not None:
        return "ok" if e.get("ok", e.get("codigo") == 0) else "erro"
    return "indefinido"


def _agrupar(eventos, ativo):
    analises, gastos, pendentes, por_processo, lotes = [], defaultdict(list), defaultdict(list), {}, defaultdict(list)
    for e in eventos:
        if troca(e):
            ativo = e["para"]
        rotulo = tipo_analise(e)
        if not rotulo:
            continue
        tipo = e["tipo"]
        if e.get("resultado") in ("pulado", "reservada") and tipo in FUNDOS:
            continue
        chave = _processo(e)
        pid = e.get("conta")
        dados = {**e, "analise": rotulo, "resultado": _resultado(e), "motivo": _motivo(e)}
        if tipo in CHAMADAS:
            if not pid and tipo == "claude":
                pid = ativo
            dados["conta"] = pid or SEM_CONTA
            gastos[dados["conta"]].append(dados)
            analises.append(dados)
            if chave[1]:
                pendentes[chave].append(dados)
            elif tipo == "claude":
                lote = lotes[chave[0], dados["conta"]]
                proximos = [item for item in lote
                            if CC._hora(e["t"]) - CC._hora(item["t"]) <= timedelta(seconds=5)]
                if proximos:
                    analises.remove(dados)
                    for item in proximos:
                        item.setdefault("segundos", e.get("segundos"))
                        item["motivo"] = item["motivo"] or dados["motivo"]
                lote.clear()
            continue

        anterior = por_processo.get(chave)
        complemento = tipo == "rotina" or (tipo in FUNDOS and e.get("motor") == "gemini")
        if complemento and anterior and anterior["tipo"] == "analise_noite":
            intervalo = CC._hora(e["t"]) - CC._hora(anterior["t"])
            if intervalo <= timedelta(seconds=5):
                anterior.setdefault("segundos", e.get("segundos"))
                continue

        # O evento de resultado vem logo após a chamada e confirma a análise gravada.
        duracao = e.get("segundos")
        tolerancia = timedelta(seconds=max(duracao + 2, 300) if isinstance(duracao, (int, float)) else 300)
        chamada = next((c for c in reversed(pendentes.pop(chave, []))
                        if (not pid or pid == c["conta"])
                        and (e.get("motor") != "gemini" or c["conta"] in AG.CONTAS)
                        and CC._hora(e["t"]) - CC._hora(c["t"]) <= tolerancia), None)
        if chamada:
            analises.remove(chamada)
            dados["motivo"] = dados["motivo"] or chamada["motivo"]
            if chamada["analise"] == "continuação":
                dados["analise"] = chamada["analise"]
            if dados.get("segundos") is None:
                dados["segundos"] = chamada.get("segundos")
        conta_claude = ativo if e.get("motor") != "gemini" else None
        dados["conta"] = pid or (chamada and chamada["conta"]) or conta_claude or SEM_CONTA
        if tipo == "analise_noite" and not chamada:
            lotes[chave[0], dados["conta"]].append(dados)
        if tipo not in CHAMADAS and (not chamada or "tk_entrada" not in chamada):
            if any(k.startswith("tk_") or k == "consumo" for k in dados):
                gastos[dados["conta"]].append(dados)
        por_processo[chave] = dados
        analises.append(dados)
    return analises, gastos


def _numero(valor, casas=1):
    return f"{valor:,.{casas}f}".translate(str.maketrans(",.", ".,"))


def _tokens(n):
    if n >= 1_000_000:
        return f"{_numero(n / 1_000_000)} mi"
    if n >= 1000:
        return f"{_numero(n / 1000)} mil"
    return _numero(n, 0)


def _pct(valor):
    return f"{valor * 100:.0f} %" if isinstance(valor, (int, float)) else "não lido"


def _gasto(eventos, consumos):
    campos = (("tk_entrada", "de entrada"), ("tk_gravado", "gravados no cache"),
              ("tk_lido", "lidos do cache"), ("tk_saida", "de saída"))
    tokens = [f"{_tokens(sum(numeros))} {rotulo}" for campo, rotulo in campos
              if (numeros := [e[campo] for e in eventos if isinstance(e.get(campo), (int, float))])]
    custo = [e["consumo"] for e in eventos if isinstance(e.get("consumo"), (int, float))] + consumos
    return ["Tokens: " + (" · ".join(tokens) if tokens else "não informado"),
            "Custo estimado: " + (f"US$ {_numero(sum(custo), 2)}" if custo else "não informado")]


def _consumo_sem_chamada(eventos, gastos):
    """O registro de cota pode repetir o custo informado pela chamada."""
    por_conta = defaultdict(list)
    valores = [e for grupo in gastos.values() for e in grupo if isinstance(e.get("consumo"), (int, float))]
    for e in eventos:
        custo = e.get("consumo")
        if (e.get("tipo") != "cota" or e.get("etapa") != "consumo" or not isinstance(custo, (int, float))
                or e.get("chamada") not in (None, "minuciosa", "analise", "caixa", "triagem")):
            continue
        duplicado = next((c for c in valores if abs(c["consumo"] - custo) < 0.0001
                          and abs(CC._hora(c["t"]) - CC._hora(e["t"])) <= timedelta(seconds=5)), None)
        if duplicado:
            valores.remove(duplicado)
        elif e.get("conta"):
            por_conta[e["conta"]].append(custo)
    return por_conta


def _janela(virada, inicio, fim):
    return virada and virada > inicio and virada - timedelta(hours=5) < fim


def _janelas(pid, leituras, eventos, trocas, inicio, fim):
    pausas, janelas = defaultdict(list), defaultdict(list)
    for em, uso in leituras:
        virada = CC._hora(uso.get("sessao_reinicia"))
        if _janela(virada, inicio, fim):
            janelas[virada].append((em, uso.get("sessao_pct")))
    for e in eventos:
        if (e.get("tipo") == "conta_claude" and e.get("etapa") == "virada_5h_todas" and e.get("gatilho") == pid):
            virada = CC._hora(e.get("reiniciou_em"))
            if _janela(virada, inicio, fim):
                janelas.setdefault(virada, [])
    for e in trocas:
        motivo = e.get("motivo") or e.get("por") or ""
        if e.get("de") != pid or ("teto" not in motivo.lower() and "limite" not in motivo.lower()):
            continue
        em = CC._hora(e["t"])
        for virada in sorted(janelas):
            if virada - timedelta(hours=5) <= em < virada:
                causa = "teto" if "teto" in motivo.lower() else "limite"
                if "teto do dia" in motivo.lower():
                    causa = "teto do dia"
                pausas[virada].append(f"parou no {causa} às {em:%H:%M}")
                break
    linhas = []
    for virada, medidas in sorted(janelas.items()):
        pico = max((pct for _, pct in medidas if isinstance(pct, (int, float))), default=None)
        linha = f"{virada - timedelta(hours=5):%H:%M}–{virada:%H:%M} · pico {_pct(pico)}"
        linhas.append(" · ".join([linha, *dict.fromkeys(pausas[virada])]))
    return linhas


def _formatar_analise(e):
    _, numero = _processo(e)
    rotulo = TIPOS.get(e["analise"], "análise")
    linha = RESULTADOS[e["resultado"]]
    if numero:
        linha += f" · <code>{N.esc(formatar_numero(numero))}</code>"
    linha += f" · {rotulo}"
    segundos = e.get("segundos")
    if isinstance(segundos, (int, float)):
        minutos, resto = divmod(round(segundos), 60)
        linha += f" · {minutos} min {resto:02d} s" if minutos else f" · {resto} s"
    else:
        linha += " · duração não registrada"
    if e["motivo"]:
        linha += f" · {N.esc(e['motivo'])}"
    return linha


def blocos(inicio, fim, eventos, registro, uso_inicio, *, anteriores=(), identidade_claude=None, identidade_outras=None):
    """Monta blocos HTML que podem ser paginados nos divisores do Telegram."""
    identidade_claude = identidade_claude or CC.identidade
    identidade_outras = identidade_outras or AG.identidade
    ordem = sorted(eventos, key=lambda e: e["t"])
    ativo = next((e["para"] for e in reversed(anteriores) if troca(e)), None)
    analises, gastos = _agrupar(ordem, ativo)
    if not analises:
        return []
    custos = _consumo_sem_chamada(ordem, gastos)
    por_conta = defaultdict(list)
    for e in analises:
        por_conta[e["conta"]].append(e)

    nomes = {p["id"]: f"Claude · {p.get('nome') or CC.nome(p['id'])}" for p in registro.get("perfis", [])}
    nomes.update({pid: c["nome"] for pid, c in AG.CONTAS.items()})
    leituras = defaultdict(list)
    for e in (*anteriores, *ordem):
        if e.get("conta") and (uso := leitura(e)):
            leituras[e["conta"]].append((CC._hora(e["t"]), uso))

    trocas = {}
    for e in ordem:
        if troca(e) and e.get("de") != e["para"]:
            chave = (e["t"][:16], e.get("de"), e["para"])
            if chave not in trocas or e.get("motivo"):
                trocas[chave] = e
    for t in registro.get("trocas") or []:
        em = CC._hora(t.get("em"))
        if em and inicio <= em <= fim:
            trocas[t["em"][:16], t.get("de"), t["para"]] = {**t, "t": t["em"]}
    trocas = sorted(trocas.values(), key=lambda e: e["t"])
    uso_fim = registro.get("uso") or {}
    blocos = [f"📊 <b>Uso das contas · noite de {inicio:%d/%m}</b>"]
    for pid in dict.fromkeys([*nomes, *por_conta, *gastos, *custos, *leituras, *uso_inicio, *uso_fim]):
        medidas = leituras[pid].copy()
        antes, depois = {}, {}
        for em, uso in medidas:
            if em < inicio:
                antes.update(uso)
        antes.update(uso_inicio.get(pid, {}))
        depois.update(antes)
        for em, uso in medidas:
            if inicio <= em <= fim:
                for chave, valor in uso.items():
                    antes.setdefault(chave, valor)
                depois.update(uso)
        final = uso_fim.get(pid, {})
        lido = CC._hora(final.get("lido_em"))
        if (not lido or lido >= inicio) and final:
            depois.update(final)
            if not lido or lido <= fim:
                medidas.append((lido or fim, final))
        if uso_inicio.get(pid):
            medidas.append((inicio, uso_inicio[pid]))
        mudou = any(antes.get(k) is not None and antes.get(k) != depois.get(k) for k in
                    ("sessao_pct", "semana_pct", "sessao_reinicia", "semana_reinicia"))
        if not (por_conta[pid] or gastos[pid] or custos[pid] or mudou):
            continue
        nome = nomes.get(pid, pid)
        ident = identidade_outras if pid in AG.CONTAS else identidade_claude
        email = (ident(pid) or {}).get("email") if pid in nomes else ""
        linhas = [f"<b>{N.esc(nome)}</b>", f"Login: {N.esc(email or 'não lido')}"]
        linhas += _gasto(gastos[pid], custos[pid])
        linhas.append(f"5 h: {_pct(antes.get('sessao_pct'))} → {_pct(depois.get('sessao_pct'))}")
        semana = depois.get("semana_pct")
        virada = CC._hora(depois.get("semana_reinicia"))
        restante = f" · restam {_pct(max(0, 1 - semana))}" if isinstance(semana, (int, float)) else ""
        if restante and virada:
            restante += f" até {virada:%d/%m %H:%M}"
        linhas.append(f"Semana: {_pct(antes.get('semana_pct'))} → {_pct(semana)}{restante}")
        linhas += _janelas(pid, medidas, ordem, trocas, inicio, fim)
        # as tentativas de troca de 20 em 20 min só poluíam; os processos ficam no bloco da própria conta
        processos = [_formatar_analise(e) for e in por_conta[pid]]
        blocos.append("\n".join(linhas + ([""] + processos[:15] if processos else [])))
        for i in range(15, len(processos), 15):
            blocos.append("\n".join(processos[i:i + 15]))

    parada = "fim da janela da noite"
    for e in ordem:
        if e["tipo"] == "uso_noite_parada" or (e["tipo"] == "rotina" and e.get("etapa") == "minuciosas_fim"):
            parada = e.get("motivo") or "fim da janela da noite"
    concluidas = sum(e["resultado"] == "ok" for e in analises)
    blocos.append(f"{N.plural(len(analises), 'análise', 'análises')} · {concluidas} concluídas\n"
                  f"Encerramento: {N.esc(parada[:160])}")
    return blocos
