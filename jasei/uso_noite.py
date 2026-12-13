"""2026-12-06.8 (dono): prestação de contas diária e semanal de IA."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from jasei import antigravity as AG, contas_claude as CC, nucleo as N, usuarios as US
from jasei.formato_relatorios import indicador, secao
from jasei.ia import catalogo, cotas, piloto
from sei_resumo import formatar_numero
from sei_texto import so_digitos

TIPOS = {"triagem": "triagem", "completa": "completa", "minuciosa": "aprofundada",
         "aprofundada": "aprofundada", "continuação": "continuação", "caixa": "análise da caixa"}
RESULTADOS = {"ok": "✅", "parcial": "🟡", "erro": "❌", "indefinido": "❔"}
RESULTADOS_PROCESSO = {"analise_noite", "analise_processo"}
FUNDOS = {"minuciosa_fundo", "minuciosa_continua", "minuciosa_virada"}
CHAMADAS = {"claude", "chamada_ia"}
TROCAS = {"usar", "troca_auto"}
SEM_CONTA = "conta não registrada"


def troca(e):
    return e.get("tipo") == "conta_claude" and e.get("etapa") in TROCAS and e.get("para")


def leitura(e):
    if e.get("tipo") != "cota" or e.get("ok") is False:
        return {}
    if e.get("etapa") in ("consumo", "janela_aberta"):
        return {}
    uso = CC._resumo_uso_troca(e)
    for campo in ("sessao", "semana"):
        if e.get(campo) is not None:
            uso[f"{campo}_pct"] = e[campo]
    return uso


def tipo_analise(e):
    tipo, comando = e.get("tipo"), (e.get("comando") or "").lower()
    if tipo in RESULTADOS_PROCESSO and e.get("processo"):
        return e.get("analise") or "completa"
    if e.get("processo") and (tipo in FUNDOS or (tipo == "rotina" and e.get("etapa") == "minuciosa")):
        return e.get("analise") or "aprofundada"
    if tipo == "chamada_ia" and (e.get("analise") or comando.startswith("analisar") or comando == "atualizar-analise.md"):
        return e.get("analise") or ("aprofundada" if "minucios" in comando else "completa")
    if tipo == "claude" and (e.get("finalidade") in ("analise", "triagem") or e.get("analise") or e.get("chamada") in ("analise", "minuciosa", "caixa", "triagem")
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
    # Mostra apenas motivos operacionais conhecidos. O histórico pode conter texto de saída da IA.
    motivo = e.get("motivo")
    return motivo if motivo in ("comando negado", "passou do prazo", "fim da janela da noite",
                                "teto da análise", "interrompida", "limite do plano") else ""


def _resultado(e):
    if e.get("resultado"):
        return e["resultado"] if e["resultado"] in RESULTADOS else "erro"
    if "ok" in e or e.get("codigo") is not None:
        return "ok" if e.get("ok", e.get("codigo") == 0) else "erro"
    return "indefinido"


FINALIDADES = {
    "analise": "🧠 Análises", "triagem": "📥 Triagens de entrada",
    "pergunta": "💬 Pergunte", "pensar": "💬 Pensar junto", "dom": "📰 Diário Oficial",
    "redacao": "📝 Redação de documentos", "revisao": "🔎 Revisões",
    "conferencia": "📐 Conferências",
    "janela": "⏳ Abertura de janela", "melhoria": "🔎 Avaliação e melhorias",
    "leitura_plano": "📋 Leitura do plano", "pedido_curto": "📝 Pedidos curtos",
    "contexto": "🔗 Contexto de relacionados", "medicao": "📏 Medições", "minuciosa": "🔬 Análises aprofundadas",
    "orcamento": "📐 Sugestões de orçamento", "parecer_pensar": "💬 Pareceres do Pensar junto",
    "outros": "Outros",
}
CAMPOS_TOKENS = ("tk_entrada", "tk_gravado", "tk_lido", "tk_saida")


def finalidade(e):
    # 13/12/2026 (dono): as sondas do Claude também registram "plano" nos eventos antigos.
    if e.get("finalidade") == "plano" and e.get("tipo") == "chamada_ia" and e.get("modelo") == "haiku":
        return "leitura_plano"
    if e.get("finalidade"):
        nome = catalogo.normalizar_tarefa(e["finalidade"])
        return nome if nome in FINALIDADES else "outros"
    chamada = catalogo.normalizar_tarefa(e.get("chamada"))
    if chamada in FINALIDADES:
        return chamada
    tipo = e.get("tipo")
    comando = (e.get("comando") or "").lower()
    tarefa = (e.get("tarefa") or "").lower()
    tarefa_norm = catalogo.normalizar_tarefa(tarefa)
    if tarefa_norm != tarefa and tarefa_norm in FINALIDADES:
        return tarefa_norm
    if tipo == "pergunta" or comando == "consulta":
        return "pergunta"
    if e.get("chamada") == "ponto" or "confer" in comando or "confer" in tarefa:
        return "conferencia"
    if "triag" in comando or "processo novo" in tarefa:
        return "triagem"
    if comando.startswith(("redij", "redig")):
        return "redacao"
    if comando.startswith("revis"):
        return "revisao"
    if tipo_analise(e) or e.get("chamada") in ("caixa", "minuciosa", "documento"):
        return "analise"
    return "outros"


def _chamada(e):
    tipo = e.get("tipo")
    if e.get("executada") is False:
        return False
    return (tipo in CHAMADAS or tipo == "pergunta"
            or tipo in FUNDOS and e.get("motor") not in ("gemini", "carrossel") and e.get("processo")
            and e.get("resultado") not in ("reservada", "pulado")
            or tipo == "cota" and e.get("etapa") == "janela_aberta")


def relevante(e):
    if e.get("resultado") == "espera":
        return False
    return (e.get("tipo") in CHAMADAS | FUNDOS | RESULTADOS_PROCESSO | {"cota", "conta_claude", "pergunta", "claude_reservado", "dom", "uso_noite_parada", "ia_pausa"}
            or e.get("tipo") == "rotina" and e.get("etapa") in ("inicio", "minuciosa"))


def _tipo_consumo(e):
    tipo = e.get("tipo")
    if tipo == "cota" and e.get("etapa") == "janela_aberta":
        return "janela"
    if tipo in FUNDOS:
        return "minuciosa"
    return e.get("chamada") or e.get("finalidade") or tipo


def _sonda_historica(e):
    # As leituras antigas do Claude registravam a medição, mas o campo consumo era da tarefa anterior.
    return (e.get("tipo") == "cota" and e.get("etapa") == "leitura_auto" and "depois" in e
            and e.get("ok") is True and not e.get("detalhado"))


def _preparar(eventos, ativo):
    """Concilia o consumo auxiliar histórico com a chamada correspondente da mesma conta."""
    dados, consumos, consultas = [], defaultdict(list), defaultdict(list)
    for e in eventos:
        if troca(e):
            ativo = e["para"]
        if e.get("tipo") == "cota" and e.get("etapa") == "consumo":
            if e.get("detalhado"):
                continue
            item = dict(e)
            consumos[_tipo_consumo(e)].append(item)
            dados.append(item)
        elif _sonda_historica(e):
            dados.append(dict(t=e["t"], tipo="chamada_ia", finalidade="leitura_plano", chat=0,
                              conta=e.get("conta") or ativo, modelo="haiku", resultado="ok"))
        elif _chamada(e):
            item = dict(e)
            if e.get("tipo") != "chamada_ia" and not e.get("conta"):
                item["conta"] = ativo
            dados.append(item)
            if e.get("comando") == "consulta" and not e.get("finalidade"):
                consultas[e.get("conta")].append(item)
        else:
            dados.append(e)

    for e in dados:
        if not _chamada(e) or e.get("comando") == "consulta" and not e.get("finalidade"):
            continue
        custo = e.get("consumo")
        em = CC._hora(e["t"])
        candidatos = [(abs((em - CC._hora(c["t"])).total_seconds()), c)
                      for c in consumos.get(_tipo_consumo(e), ())
                      if not c.get("_conciliado") and isinstance(c.get("consumo"), (int, float))
                      and (not e.get("conta") or e["conta"] == c.get("conta"))
                      and (custo is None or abs(custo - c["consumo"]) < 0.0001)]
        if candidatos:
            intervalo, consumo = min(candidatos, key=lambda item: item[0])
            if intervalo <= 5:
                consumo["_conciliado"] = True
                if custo is None:
                    e["consumo"] = consumo["consumo"]
                if not e.get("conta"):
                    e["conta"] = consumo.get("conta")
        if finalidade(e) in ("pergunta", "pensar") and isinstance(e.get("segundos"), (int, float)):
            comeco = em - timedelta(seconds=e["segundos"])
            marcadores = [c for conta in (e.get("conta"), None, "")
                          for c in consultas.get(conta, ()) if not c.get("_conciliado")
                          and comeco - timedelta(seconds=2) <= CC._hora(c["t"]) <= em]
            if marcadores:
                max(marcadores, key=lambda c: c["t"])["_conciliado"] = True
    return [e for e in dados if not e.get("_conciliado")]


def _agrupar(eventos, ativo):
    analises, gastos, pendentes, por_processo, lotes = [], defaultdict(list), defaultdict(list), {}, defaultdict(list)
    for e in eventos:
        if troca(e):
            ativo = e["para"]
        tipo = e["tipo"]
        uso = _chamada(e) or tipo == "cota" and e.get("etapa") == "consumo"
        fim_analise = tipo not in CHAMADAS and tipo_analise(e)
        rotulo = tipo_analise(e) if fim_analise or finalidade(e) in ("analise", "triagem") else ""
        if not uso and (not rotulo or tipo in CHAMADAS):
            continue
        if e.get("resultado") in ("pulado", "reservada") and tipo in FUNDOS:
            continue
        chave = _processo(e)
        pid = e.get("conta")
        dados = {**e, "analise": rotulo, "resultado": _resultado(e), "motivo": _motivo(e)}
        dados["finalidade"] = finalidade(e)
        if uso and not rotulo:
            dados["conta"] = pid or SEM_CONTA
            gastos[dados["conta"]].append(dados)
            continue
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
            chamada["_processo_confirmado"] = dados
            if tipo in FUNDOS:
                chamada["automatico"] = True
            for campo in ("chat", "modelo", "consumo", *CAMPOS_TOKENS):
                if dados.get(campo) is None:
                    dados[campo] = chamada.get(campo)
                elif chamada.get(campo) is None:
                    chamada[campo] = dados[campo]
            dados["motivo"] = dados["motivo"] or chamada["motivo"]
            if chamada["analise"] == "continuação":
                dados["analise"] = chamada["analise"]
            if dados.get("segundos") is None:
                dados["segundos"] = chamada.get("segundos")
            if chamada.get("segundos") is None:
                chamada["segundos"] = dados.get("segundos")
        conta_claude = ativo if e.get("motor") != "gemini" else None
        dados["conta"] = pid or (chamada and chamada["conta"]) or conta_claude or SEM_CONTA
        if tipo in RESULTADOS_PROCESSO and not chamada:
            if e.get("lote") or tipo == "analise_noite" and "finalidade" not in e:
                lotes[chave[0], dados["conta"]].append(dados)
            elif not uso:
                continue
        if not chamada and (uso or tipo in FUNDOS and e.get("motor") != "gemini"):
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


def _gasto(eventos):
    campos = (("tk_entrada", "de entrada"), ("tk_gravado", "gravados no cache"),
              ("tk_lido", "lidos do cache"), ("tk_saida", "de saída"))
    tokens = [f"{_tokens(sum(numeros))} {rotulo}" for campo, rotulo in campos
              if (numeros := [e[campo] for e in eventos if isinstance(e.get(campo), (int, float))])]
    custo = [e["consumo"] for e in eventos if isinstance(e.get("consumo"), (int, float))]
    return (["📋 Tokens · " + " · ".join(tokens)] if tokens else []) + (
        [f"💰 US$ {_numero(sum(custo), 2)}"] if custo else [])


def _janela(virada, inicio, fim):
    return virada and virada > inicio and virada - timedelta(hours=5) < fim


def _paradas(pid, trocas, chamadas, eventos):
    paradas = {}
    for e in (*chamadas, *eventos, *trocas):
        if e.get("tipo") == "claude_reservado" or e.get("de") == pid or e.get("limite") is True:
            if (e.get("de") or e.get("conta")) != pid:
                continue
            motivo = str(e.get("motivo") or e.get("por") or "").lower()
            causa = ("teto do dia" if "teto do dia" in motivo else "teto" if "teto" in motivo else
                     "limite" if "limite" in motivo or e.get("limite") else "")
            if causa:
                paradas[e["t"][:16], causa] = CC._hora(e["t"])
    # 2026-12-06.8 (dono): minutos consecutivos da mesma causa são uma parada.
    grupos, ultimo = {}, {}
    for (minuto, causa), em in sorted(paradas.items()):
        em_minuto = em.replace(second=0, microsecond=0)
        if causa not in ultimo or em_minuto - ultimo[causa] > timedelta(minutes=1):
            grupos[minuto, causa] = em
        ultimo[causa] = em_minuto
    return grupos


def _janelas(pid, leituras, eventos, trocas, inicio, fim, chamadas, *, compactas=False, semanal=False):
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
    sem_janela = []
    for (_, causa), em in sorted(_paradas(pid, trocas, chamadas, eventos).items()):
        for virada in sorted(janelas):
            if virada - timedelta(hours=5) <= em < virada:
                pausas[virada].append(f"parou no {causa} às {em:%H:%M}")
                break
        else:
            data = f"{em:%d/%m} " if semanal else ""
            sem_janela.append(f"Parou no {causa} às {data}{em:%H:%M}")
    por_dia = defaultdict(list)
    for virada, medidas in sorted(janelas.items()):
        pico = max((pct for _, pct in medidas if isinstance(pct, (int, float))), default=None)
        if not pico and not pausas[virada]:
            continue
        linha = f"{virada - timedelta(hours=5):%H:%M}–{virada:%H:%M}"
        if pico is not None:
            linha += f" {_pct(pico)}" if compactas else f" · pico {indicador(pico)} {_pct(pico)}"
        linha = " · ".join([linha, *dict.fromkeys(pausas[virada])])
        por_dia[f"{virada:%d/%m}" if semanal else ""].append(linha)
    linhas = []
    for dia, itens in por_dia.items():
        if compactas:
            rotulo = f"Picos 5 h (viradas de {dia})" if dia else "Picos 5 h"
            linhas.append(f"{rotulo} · " + " / ".join(itens))
        else:
            linhas.extend(itens)
    return linhas + sem_janela


def _formatar_analise(e, mostrar_tipo):
    _, numero = _processo(e)
    rotulo = TIPOS.get(e["analise"], "análise")
    linha = RESULTADOS[e["resultado"]]
    if numero:
        linha += f" · <code>{N.esc(formatar_numero(numero))}</code>"
    if mostrar_tipo:
        linha += f" · {rotulo}"
    segundos = e.get("segundos")
    if isinstance(segundos, (int, float)):
        minutos, resto = divmod(round(segundos), 60)
        linha += f" · {minutos} min {resto:02d} s" if minutos else f" · {resto} s"
    if e.get("modelo"):
        linha += f" · {N.esc(e['modelo'])}"
    if isinstance(e.get("consumo"), (int, float)):
        linha += f" · US$ {_numero(e['consumo'], 2)}"
    if e["motivo"]:
        linha += f" · {N.esc(e['motivo'])}"
    return linha


def _pessoa(e, usuarios):
    chat = e.get("chat")
    if chat is not None:
        if not chat:
            return "🔄 automático"
        nome = usuarios.get(str(chat), {}).get("nome")
        return nome or ("Administrador" if str(chat) == str(N.CHAT_ID) else "Pessoa não cadastrada")
    if e.get("rotina") or e.get("automatico") or e.get("tipo") in FUNDOS | {"analise_noite"}:
        return "🔄 automático"
    return "Não registrada"


# 2026-12-06.8 (dono): resumo de consumo e placar sem contagens zeradas.
def _consumo(eventos):
    tokens = [e[k] for e in eventos for k in CAMPOS_TOKENS if isinstance(e.get(k), (float, int))]
    custos = [e["consumo"] for e in eventos if isinstance(e.get("consumo"), (int, float))]
    return ([f"US$ {_numero(sum(custos), 2)}"] if custos else []) + (
        [f"{_tokens(sum(tokens))} tokens"] if tokens else [])


def _total(eventos):
    return " · ".join([_numero(len(eventos), 0), *_consumo(eventos)])


def _placar(resultados):
    rotulos = {"ok": ("", ""), "parcial": (" parcial", " parciais"),
               "erro": (" erro", " erros"), "indefinido": (" sem registro", " sem registro")}
    return [f"{RESULTADOS[chave]} {_numero(n, 0)}{rotulos[chave][n != 1]}"
            for chave in RESULTADOS if (n := resultados[chave])]


def _grupos(eventos, chave):
    grupos = defaultdict(list)
    for e in eventos:
        grupos[chave(e)].append(e)
    return sorted(grupos.items(), key=lambda par: (-len(par[1]), par[0]))


def blocos(inicio, fim, eventos, registro, uso_inicio, *, anteriores=(), semanal=False,
           identidade_claude=None, identidade_outras=None, usuarios=None):
    """Monta blocos HTML pagináveis para o administrador."""
    identidade_claude = identidade_claude or CC.identidade
    identidade_outras = identidade_outras or AG.identidade
    ordem = sorted(eventos, key=lambda e: e["t"])
    ativo = next((e["para"] for e in reversed(anteriores) if troca(e)), None)
    analises, gastos = _agrupar(_preparar(ordem, ativo), ativo)
    chamadas = [e for grupo in gastos.values() for e in grupo]
    pausas = [e for e in ordem if e.get("tipo") == "uso_noite_parada" and e.get("etapa") != "retomou"]
    retomadas = sum(e.get("tipo") == "uso_noite_parada" and e.get("etapa") == "retomou" for e in ordem)
    pausas_contas = sum(e.get("tipo") == "ia_pausa" and e.get("etapa") != "fim" for e in ordem)
    if not chamadas and not pausas and not retomadas and not pausas_contas:
        return []
    if usuarios is None:
        usuarios = US.ler_usuarios()["usuarios"]
    nomes = {p["id"]: f"Claude · {p.get('nome') or CC.nome(p['id'])}" for p in registro.get("perfis", [])}
    nomes.update({pid: c["nome"] for pid, c in AG.CONTAS.items()})
    por_conta = defaultdict(list)
    for e in analises:
        por_conta[e["conta"]].append(e)

    def por_modelo(e):
        return e.get("modelo") or AG.CONTAS.get(e.get("conta"), {}).get("modelo") or "Modelo não registrado"

    titulo = (f"📅 <b>Uso de IA · semana {inicio:%d/%m} → {fim:%d/%m}</b>" if semanal else
              f"📊 <b>Uso de IA · {inicio:%d/%m %H:%M} → {fim:%d/%m %H:%M}</b>")
    leituras_plano = sum(e["finalidade"] == "leitura_plano" for e in chamadas)
    quantidade = f"<b>{_numero(len(chamadas), 0)}</b> " + ("chamada" if len(chamadas) == 1 else "chamadas")
    if leituras_plano:
        quantidade += f" ({_numero(leituras_plano, 0)} leituras do plano)"
    resumo = [titulo, "", " · ".join([f"🧠 <b>{_numero(len(analises), 0)}</b> " + ("análise" if len(analises) == 1 else "análises"),
                                      *_placar(Counter(e["resultado"] for e in analises))]),
              "📊 " + " · ".join([*(f"<b>{item}</b>" for item in _consumo(chamadas)), quantidade])]
    if pausas or retomadas:
        resumo.append(f"⏳ Esperas da rotina: {len(pausas)} · Retomadas: {retomadas}")
    if pausas_contas:
        # 12/12 (dono): a pausa não manda mais mensagem; aqui diz quais contas e até quando.
        ultimas = {}
        for e in ordem:
            if e.get("tipo") == "ia_pausa" and e.get("etapa") != "fim":
                ultimas[e.get("conta")] = e
        contas = []
        for conta, e in ultimas.items():
            nome = N.esc(AG.CONTAS.get(conta, {}).get("nome") or nomes.get(conta) or str(conta))
            try:
                nome += f" até {datetime.fromisoformat(e['ate']):%d/%m %H:%M}"
            except (KeyError, TypeError, ValueError):
                pass
            contas.append(nome)
        resumo.append(f"⏸️ Pausas de conta ao atingir a margem: {pausas_contas} · " + ", ".join(contas)
                      + " · libere em 🎠 IAs")
    funcoes = ["Por função", *(f"• {FINALIDADES[rotulo]} · {_total(grupo)}"
                               for rotulo, grupo in _grupos(chamadas, lambda e: e["finalidade"])
                               if rotulo != "leitura_plano")]
    if leituras_plano:
        funcoes.append(f"• {FINALIDADES['leitura_plano']} · {_total([e for e in chamadas if e['finalidade'] == 'leitura_plano'])}")
    pessoas = ["👤 Por origem"]
    for pessoa, grupo in _grupos(chamadas, lambda e: _pessoa(e, usuarios)):
        pessoas.append(f"• {N.esc(pessoa)} · {_total(grupo)}")
        for rotulo, itens in _grupos(grupo, lambda e: e["finalidade"]):
            if rotulo in ("pergunta", "pensar"):
                pessoas.append(f"   ↳ {FINALIDADES[rotulo]} · {_total(itens)}")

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
        if em and inicio <= em < fim:
            trocas[t["em"][:16], t.get("de"), t["para"]] = {**t, "t": t["em"]}
    trocas = sorted(trocas.values(), key=lambda e: e["t"])
    uso_fim = registro.get("uso") or {}
    limites = []
    exibir_teto = piloto.ligado()
    contas = []
    ordem_resultado = {"erro": 0, "parcial": 1, "ok": 2, "indefinido": 3}
    for pid in dict.fromkeys([*gastos, *por_conta, *leituras, *uso_fim, *uso_inicio,
                              *(p["id"] for p in registro.get("perfis", []))]):
        medidas = leituras[pid].copy()
        antes = {}
        for em, uso in medidas:
            if em <= inicio:
                antes.update(uso)
        antes.update(uso_inicio.get(pid, {}))
        depois = dict(antes)
        for em, uso in medidas:
            if inicio < em <= fim:
                depois.update(uso)
        final = uso_fim.get(pid, {})
        lido = CC._hora(final.get("lido_em"))
        if lido and inicio <= lido <= fim and lido >= max((em for em, _ in medidas), default=inicio):
            depois.update(final)
            medidas.append((lido, final))
        nome = nomes.get(pid, pid)
        pct = depois.get("semana_pct")
        limites.append((pct, _medida(nome, "semana", {}, depois, referencia=fim if exibir_teto else None)))
        if pid not in gastos and pid not in por_conta:
            continue
        ident = identidade_outras if pid in AG.CONTAS else identidade_claude
        email = (ident(pid) or {}).get("email") if pid in nomes else ""
        grupo = gastos[pid]
        itens = por_conta[pid]
        so_plano = bool(grupo) and all(e["finalidade"] == "leitura_plano" for e in grupo) and not itens
        cabecalho = f"{'📋' if so_plano else '🧠'} <b>{N.esc(nome)}</b>"
        if email:
            cabecalho += f" · {N.esc(email)}"
        funcoes_conta = [f"{FINALIDADES[rotulo]} {len(chamadas_funcao)}"
                         for rotulo, chamadas_funcao in _grupos(grupo, lambda e: e["finalidade"])]
        linhas = [f"📊 {N.plural(len(grupo), 'chamada')}" + (" · " + " · ".join(funcoes_conta) if funcoes_conta else "")]
        if grupo:
            linhas.append("👤 Origem · " + " · ".join(f"{N.esc(p)} ({len(itens_pessoa)})"
                          for p, itens_pessoa in _grupos(grupo, lambda e: _pessoa(e, usuarios))))
            linhas.append("📋 Modelos · " + " · ".join(f"{N.esc(m)} ({len(modelos)})"
                                                       for m, modelos in _grupos(grupo, por_modelo)))
        linhas += _gasto(grupo)
        duracoes = [e["segundos"] for e in grupo if isinstance(e.get("segundos"), (int, float))]
        if duracoes:
            linhas.append(f"⏳ {N.duracao(sum(duracoes))}")
        placar = _placar(Counter(e.get("_processo_confirmado", e)["resultado"] for e in grupo))
        if placar:
            linhas.append("Chamadas · " + " · ".join(placar))
        linhas += [_medida("5 h", "sessao", antes, depois),
                   _medida("Semana", "semana", antes, depois, referencia=fim if exibir_teto else None)]
        if semanal and (paradas := _paradas(pid, trocas, grupo, ordem)):
            linhas.append(f"🛑 Tetos ou limites · {len(paradas)}")
        linhas += _janelas(pid, medidas, ordem, trocas, inicio, fim, grupo,
                           compactas=so_plano or semanal, semanal=semanal)
        if not semanal and itens:
            mostrar_tipo = len({TIPOS.get(e["analise"], "análise") for e in itens}) > 1
            linhas += ["", f"Análises da conta ({len(itens)})"]
            linhas += [_formatar_analise(e, mostrar_tipo)
                       for e in sorted(itens, key=lambda e: ordem_resultado[e["resultado"]])]
        contas.append((so_plano, cabecalho, linhas))

    resumo.append("\nLimites semanais")
    resumo.extend(linha for _, linha in sorted(limites, key=lambda item: (
        item[0] is None, -(item[0] or 0))))
    blocos = list(secao(titulo, resumo[1:]))
    blocos.extend(secao(funcoes[0], funcoes[1:]))
    blocos.extend(secao(pessoas[0], pessoas[1:]))
    for _, cabecalho, linhas in sorted(contas, key=lambda conta: conta[0]):
        blocos.extend(secao(cabecalho, linhas))
    if semanal:
        blocos.extend(secao("📋 Por modelo", (f"{N.esc(m)} · {_total(g)}"
                                            for m, g in _grupos(chamadas, por_modelo))))
        dias = ["📅 Por dia"]
        for i in range(7):
            dia = inicio + timedelta(days=i)
            dia_fim = dia + timedelta(days=1)
            grupo = [e for e in chamadas if dia <= CC._hora(e["t"]) < dia_fim]
            feitas = [e for e in analises if dia <= CC._hora(e["t"]) < dia_fim]
            concluidas = sum(e["resultado"] == "ok" for e in feitas)
            metricas = [f"{dia:%d/%m}", N.plural(len(feitas), "análise", "análises"),
                        N.plural(len(grupo), "chamada")]
            custos = [e["consumo"] for e in grupo if isinstance(e.get("consumo"), (int, float))]
            if custos:
                metricas.append(f"US$ {_numero(sum(custos), 2)}")
            if concluidas:
                metricas.append(N.plural(concluidas, "análise concluída", "análises concluídas"))
            dias.append(" · ".join(metricas))
        blocos.append("\n".join(dias))
        custos_processos = defaultdict(float)
        for e in chamadas:
            processo = _processo(e.get("_processo_confirmado", e))
            if e.get("analise") and processo[1] and isinstance(e.get("consumo"), (int, float)):
                custos_processos[processo] += e["consumo"]
        caros = sorted(custos_processos.items(), key=lambda item: item[1], reverse=True)[:5]
        if caros:
            blocos.append("\n".join(["💰 Processos com maior custo registrado",
                                      *(f"<code>{N.esc(formatar_numero(numero))}</code> · US$ {_numero(custo, 2)}"
                                        for (_, numero), custo in caros)]))
    return blocos


def _medida(rotulo, campo, antes, depois, *, referencia=None):
    pct = depois.get(f"{campo}_pct")
    virada = CC._hora(depois.get(f"{campo}_reinicia"))
    prefixo = f"{N.esc(rotulo)} · " if rotulo else ""
    if not isinstance(pct, (int, float)):
        return f"{prefixo}❔ sem leitura de limite" + (f" · vira {virada:%d/%m %H:%M}" if virada else "")
    anterior = antes.get(f"{campo}_pct")
    exibido = f"{_pct(anterior)} → " if isinstance(anterior, (int, float)) and anterior != pct else ""
    saldo = _pct(max(0, 1 - pct))
    restante = f" · saldo até 100 %: {saldo}"
    if virada and virada.tzinfo is not None:
        virada = virada.astimezone().replace(tzinfo=None)
    if referencia and referencia.tzinfo is not None:
        referencia = referencia.astimezone().replace(tzinfo=None)
    if referencia and virada and virada > referencia:
        teto = cotas.tetos({"semana_vira": virada}, referencia,
                          noite=cotas.noite(referencia), interativo=True)["semana"]
        restante = f" · teto semanal base {_pct(teto)} · folga até o teto {_pct(max(0, teto - pct))}"
    if virada:
        restante += f" · vira {virada:%d/%m %H:%M}"
    return f"{prefixo}{indicador(pct)} {exibido}{_pct(pct)}{restante}"
