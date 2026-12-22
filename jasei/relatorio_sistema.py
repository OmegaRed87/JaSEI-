"""2026-12-06.8 (dono): prestação de contas da coleta e do computador."""
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from html import escape
from math import ceil
from pathlib import Path
import json
import re
import shutil
import subprocess

from jasei.formato_relatorios import indicador, secao
from sei_arquivo import gravar_atomico, rodar_em_grupo

PRIORIDADE = ("nice", "-n", "19", "ionice", "-c3")
MODOS = ("aberto", "reaproveitado", "nao_visualizado")
CAMPOS_EVENTOS = {
    "cad": ("unidade", "lidos", "dwg_lidos", "dxf_lidos", "falhas", "sem_arquivo", "tempo"),
    "conferencia_leve": ("unidade", "novos"),
    "inicio_servico": ("reinicio", "interrompidas"),
    "chrome": ("reaberto", "ok"),
    "login": ("ok",),
    "lento": (),
    "erro": ("onde",),
    "parar": (),
    "profunda_interrompida": (),
    "limpeza": ("motivo", "bytes", "itens"),
    "manutencao": ("liberados", "apagados", "limpeza_detalhada"),
    "memoria": ("disponivel_min",),
    # 2026-12-06.8 (dono): tempo das análises de IA por unidade
    "claude": ("unidade", "segundos", "chamada", "finalidade", "processo", "tarefa"),
    "chamada_ia": ("unidade", "segundos", "comando", "finalidade", "processo"),
    "minuciosa_fundo": ("unidade", "segundos", "motor", "processo"),
    "minuciosa_continua": ("unidade", "segundos", "motor", "processo"),
    "minuciosa_virada": ("unidade", "segundos", "motor", "processo"),
}
CHAMADAS_ANALISE = {"analise", "minuciosa", "caixa", "triagem"}


def ler_registros(arquivo, campo, inicio, fim):
    """Lê JSONL aos poucos. O início entra no período e o fim pertence ao próximo."""
    inicio, fim = inicio.isoformat(), fim.isoformat()
    try:
        with arquivo.open(encoding="utf-8", errors="replace") as linhas:
            for linha in linhas:
                try:
                    dado = json.loads(linha)
                    if isinstance(dado, dict) and inicio <= dado.get(campo, "") < fim:
                        yield dado
                except (ValueError, TypeError):
                    continue
    except FileNotFoundError:
        pass


def _medir(*args):
    resultado = rodar_em_grupo([*PRIORIDADE, *args], timeout=300, capture_output=True,
                              check=True, text=True)
    return resultado.stdout


def medir_pastas(base, arquivo, inicio, fim):
    # GEREST usa a raiz da instalação. Sua caixa e seus caches entram em «Instalação (resto)».
    unidades, estado, logs = (base / nome for nome in ("unidades", "estado", "logs"))
    agy = arquivo / "agy_areas"
    grupos = {"Unidades": (unidades, ()), "Estado": (estado, ()), "Registros": (logs, ()),
              "Instalação (resto)": (base, (unidades, estado, logs)),
              "Áreas do agy": (agy, ()), "Arquivo (resto)": (arquivo, (agy,))}
    totais, gravados = {}, {}
    # O find usa >. Deslocar cada limite em 1 ns dá o mesmo intervalo dos registros.
    desde, ate = ((dt - timedelta(seconds=1)).isoformat(timespec="seconds") + ".999999999"
                  for dt in (inicio, fim))
    for nome, (pasta, excluir) in grupos.items():
        try:
            pasta.stat()
        except FileNotFoundError:
            totais[nome] = gravados[nome] = 0
            continue
        except OSError:
            continue
        try:
            totais[nome] = int(_medir("du", "-sb", *(f"--exclude={p}" for p in excluir),
                                     "--", str(pasta)).split()[0])
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            pass
        poda = [parte for p in excluir for parte in ("-path", str(p), "-prune", "-o")]
        try:
            gravados[nome] = sum(int(n) for n in _medir(
                "find", str(pasta), *poda, "-type", "f", "-newermt", desde,
                "!", "-newermt", ate, "-printf", "%s\n").splitlines())
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    return totais, gravados


def _ler_json(caminho):
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def _maquina(base):
    amostra = {}
    try:
        amostra["ligado"] = float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        pass
    try:
        for linha in Path("/proc/meminfo").read_text().splitlines():
            if linha.startswith("MemAvailable:"):
                amostra["memoria"] = int(linha.split()[1]) * 1024
                break
    except (OSError, ValueError, IndexError):
        pass
    temperaturas = []
    for sensor in sorted(Path("/sys/class/thermal").glob("thermal_zone*/temp")):
        try:
            temperaturas.append(int(sensor.read_text()) / 1000)
        except (OSError, ValueError):
            continue
    if temperaturas:
        amostra["temperatura"] = max(temperaturas)
    from jasei.varreduras import resumo as resumo_varredura
    import sei_unidades
    estados = {sei_unidades.PADRAO: base / "estado"}
    estados.update({p.parent.name: p for p in (base / "unidades").glob("*/estado") if p.is_dir()})
    amostra["varreduras"] = {sigla: resumo_varredura(estado) for sigla, estado in estados.items() if estado.is_dir()}
    amostra["fila_detalhe"] = _medir_filas(base)
    amostra["fila"] = amostra["fila_detalhe"]["total"]   # compatibilidade com as fotos anteriores
    return amostra


def _medir_filas(base):
    """Soma por unidade e não conta duas vezes uma inscrição também presente nas triagens."""
    import sei_unidades
    from jasei import analise

    totais = Counter(total=0, ativos=0, suspensos=0, atendidos=0, incertos=0)
    unidades = [(sei_unidades.PADRAO, base)]
    unidades.extend((p.name, p) for p in (base / "unidades").glob("*") if p.is_dir())
    for sigla, pasta in unidades:
        arquivos = [pasta / "estado" / nome for nome in ("_analisar_a_noite.json", "_triagens_antigas.json")]
        if not any(arq.is_file() for arq in arquivos):
            continue
        if (base == sei_unidades.BASE and sigla in sei_unidades.perfis()
                and (sigla != sei_unidades.PADRAO or pasta == base)):
            with sei_unidades.usar(sigla):
                try:
                    totais.update(analise.resumo_fila_da_noite(com_triagens=True))
                    continue
                except (ValueError, OSError):
                    pass
        # Ao inspecionar um arquivo externo, nunca consultar a caixa da instalação.
        numeros = set()
        for arq in arquivos:
            fila = _ler_json(arq).get("processos")
            if isinstance(fila, dict):
                numeros.update(fila)
        totais.update(total=len(numeros), incertos=len(numeros))
    return dict(totais)


def _eventos_mecanicos(logs, inicio, fim):
    for evento in ler_registros(logs / "eventos.jsonl", "t", inicio, fim):
        tipo = evento.get("tipo")
        if tipo not in CAMPOS_EVENTOS:
            continue
        if tipo == "login" and str(evento.get("motivo")).startswith("não tentou:"):
            continue
        campos = CAMPOS_EVENTOS[tipo]
        dados = {"tipo": tipo, "t": evento["t"], **{campo: evento[campo] for campo in campos if campo in evento}}
        if tipo == "parar":
            dados["quantidade"] = len(evento.get("parados") or [])
        yield dados


def _eventos_periodo(logs, inicio, fim, fotos):
    # Os dias já fechados sobrevivem à rotação do registro entre o diário e o semanal.
    cortes = [(inicio + timedelta(days=i)).isoformat() for i in range((fim - inicio).days + 1)]
    guardados = {corte: fotos[seguinte]["eventos"]
                 for corte, seguinte in zip(cortes, cortes[1:]) if "eventos" in fotos.get(seguinte, {})}
    eventos = [evento for grupo in guardados.values() for evento in grupo]
    if len(guardados) < len(cortes) - 1:
        for evento in _eventos_mecanicos(logs, inicio, fim):
            corte = cortes[bisect_right(cortes, evento["t"]) - 1]
            if corte not in guardados:
                eventos.append(evento)
    return sorted(eventos, key=lambda e: e["t"])


def fotos_do_disco(base, arquivo, fim, *, semanal=False, logs=None):
    """Guarda uma foto por corte e reutiliza a foto no reenvio e no semanal."""
    caminho = base / "estado" / "_relatorio_sistema_disco.json"
    fotos = _ler_json(caminho)
    chave = fim.isoformat()
    if not semanal and chave not in fotos:
        inicio = fim - timedelta(days=1)
        medido_em = datetime.now().isoformat(timespec="seconds")
        disco = shutil.disk_usage("/")
        maquina = _maquina(base)
        eventos = list(_eventos_mecanicos(logs if logs is not None else base / "logs", inicio, fim))
        totais, gravados = medir_pastas(base, arquivo, inicio, fim)
        fotos[chave] = dict(pastas=totais, gravados=gravados, livre=disco.free, usado=disco.used,
                            medido_em=medido_em, eventos=eventos, **maquina)
        fotos = dict(sorted(fotos.items())[-15:])
        caminho.parent.mkdir(parents=True, exist_ok=True)
        gravar_atomico(caminho, json.dumps(fotos, ensure_ascii=False), modo=0o600)
    return fotos


def _num(n, casas=0):
    return f"{n:,.{casas}f}".translate(str.maketrans(",.", ".,"))


def _tam(n):
    if abs(n) < 2**20:                     # 2026-12-06.8: "428 KB" em vez de "0,428 MB"
        return f"{_num(n / 1024, 0 if abs(n) >= 10 * 1024 else 1)} KB"
    divisor, unidade = (2**30, "GB") if abs(n) >= 2**30 else (2**20, "MB")
    return f"{_num(n / divisor, 1)} {unidade}"


def _variacao(n):
    return ("+" if n > 0 else "") + _tam(n)


def _tempo(segundos):
    minutos, s = divmod(round(segundos), 60)
    horas, m = divmod(minutos, 60)
    if horas:
        return f"{_num(horas)} h {m:02d} min"
    if minutos:
        return f"{m} min {s:02d} s"
    return f"{_num(s)} s"


def _unidade(dado):
    return dado.get("unidade") or "Unidade não registrada"


def _contagens(varreduras, processos, eventos):
    unidades = defaultdict(Counter)
    unidades_processos = {_unidade(p) for p in processos if p.get("modo") in MODOS}
    for v in varreduras:
        unidade = _unidade(v)
        cont = unidades[unidade]
        cont["varreduras"] += 1
        cont["varredura_s"] += round((v.get("total_min") or 0) * 60)   # 2026-12-06.8 (dono)
        modo = "completas" if v.get("completa") else "leves" if v.get("leve") else "outras"
        cont[modo] += 1
        if unidade not in unidades_processos:
            for modo in MODOS:
                cont[modo] += v.get(modo, 0)
    for p in processos:
        cont = unidades[_unidade(p)]
        if p.get("modo") in MODOS:
            cont[p["modo"]] += 1
        if p.get("modo") == "aberto":
            cont["documentos"] += p.get("lidos", 0)
            cont["falhas_coleta"] += bool(p.get("erro"))
            if "falhas_leitura" in p:
                cont["falhas_documentos"] += p["falhas_leitura"]
    for e in eventos:
        tipo = e["tipo"]
        if tipo == "cad":
            cont = unidades[_unidade(e)]
            if "dwg_lidos" in e:
                cont["dwg"] += e["dwg_lidos"]
                cont["dxf"] += e.get("dxf_lidos", 0)
            cont["cad_sem_formato"] += e.get("lidos", 0) - e.get("dwg_lidos", 0) - e.get("dxf_lidos", 0)
            cont["falhas_cad"] += e.get("falhas", 0)
            cont["cad_sem_arquivo"] += e.get("sem_arquivo", 0)
            cont["cad_pendentes"] += e.get("tempo", 0)
        elif tipo == "conferencia_leve" and "novos" in e:
            unidades[_unidade(e)]["novos"] += e["novos"]
        elif _e_analise_ia(e) and isinstance(e.get("segundos"), (int, float)):
            cont = unidades[_unidade(e)]
            cont["analises_ia"] += 1
            cont["analise_s"] += e["segundos"]
    return unidades


def _e_analise_ia(e):
    """Uma chamada de IA de análise, contada uma vez: o Claude de fundo legado só tem minuciosa_* sem motor;
    Gemini e carrossel já registram a chamada individual."""
    tipo = e["tipo"]
    if tipo == "claude":
        return e.get("chamada") in CHAMADAS_ANALISE or e.get("finalidade") in ("analise", "minuciosa")
    if tipo == "chamada_ia":
        return (str(e.get("comando") or "").startswith(("analisar", "atualizar-analise"))
                or e.get("finalidade") in ("analise", "minuciosa"))
    # 2026-12-22 (auditoria): ignora encerramento agregado de carrossel para não contar a mesma análise duas vezes.
    return tipo.startswith("minuciosa_") and e.get("motor") not in ("gemini", "carrossel")


NOITE_INICIO, NOITE_FIM = "22:00", "07:00"     # = N.ROTINA_HORA / N.ROTINA_FIM (sem importar o núcleo aqui)
NUMERO_PROC = re.compile(r"\d{2}\.\d{1,2}\.\d{9}-\d")


def _de_noite(t):
    hm = t[11:16]
    return hm >= NOITE_INICIO or hm < NOITE_FIM


def _linhas_analises(eventos, unidade):
    """2026-12-06.8 (dono): análises rápidas do dia e completas da noite, com o tempo de cada e a média."""
    grupos = {"dia": [], "noite": []}
    for e in eventos:
        if _unidade(e) == unidade and _e_analise_ia(e) and isinstance(e.get("segundos"), (int, float)):
            numero = e.get("processo") or next(iter(NUMERO_PROC.findall(e.get("tarefa") or "")), "")
            grupos["noite" if _de_noite(e["t"]) else "dia"].append((e["t"][11:16], str(numero).split(":")[-1], e["segundos"]))
    linhas = []
    for chave, titulo in (("dia", "Dia"), ("noite", "🌙 Noite")):
        itens = grupos[chave]
        if not itens:
            continue
        total = sum(s for *_, s in itens)
        singular, plural = ("rápida", "rápidas") if chave == "dia" else ("completa", "completas")
        tipo = singular if len(itens) == 1 else plural
        linhas.append(f"• {titulo} ({_num(len(itens))} {tipo}) · média {_tempo(total / len(itens))}"
                      f" · total {_tempo(total)}")
        if chave == "dia":
            horarios = [hora if not numero else f"{hora} · <code>{escape(numero)}</code> · {_tempo(seg)}"
                        for hora, numero, seg in itens]
            for i in range(0, len(horarios), 12):
                linhas.append("↳ " + " / ".join(horarios[i:i + 12]))
        else:
            for hora, numero, seg in itens:
                proc = f" · <code>{escape(numero)}</code>" if numero else ""
                linhas.append(f"↳ {hora}{proc} · {_tempo(seg)}")
    return linhas


# 2026-12-06.8 (dono): métricas da coleta agrupadas por assunto e valores zerados omitidos.
def _linhas_coleta(cont, *, resumo=False):
    def numero(n):
        return f"<b>{_num(n)}</b>" if resumo else _num(n)

    linhas = []
    if cont["varreduras"]:
        modalidades = [f"{_num(cont[k])} {singular if cont[k] == 1 else plural}" for k, singular, plural in (
            ("leves", "verificação", "verificações"), ("completas", "completa", "completas"),
            ("outras", "outra", "outras")) if cont[k]]
        rotulo = "varredura" if cont["varreduras"] == 1 else "varreduras"
        linhas.append(f"🔄 {numero(cont['varreduras'])} {rotulo} ({' · '.join(modalidades)})"
                      f" · ⏳ {_tempo(cont['varredura_s'])}")
    coleta = [f"{numero(cont[k])} {singular if cont[k] == 1 else plural}" for k, singular, plural in (
        ("aberto", "aberto", "abertos"), ("reaproveitado", "reaproveitado", "reaproveitados"),
        ("documentos", "doc", "docs"), ("novos", "entrada", "entradas"),
        ("nao_visualizado", "não visualizado", "não visualizados")) if cont[k]]
    if coleta:
        linhas.append("🗂️ " + " · ".join(coleta))
    if cont["analises_ia"]:
        rotulo = "análise" if cont["analises_ia"] == 1 else "análises"
        linhas.append(f"🧠 {numero(cont['analises_ia'])} {rotulo} · ⏳ {_tempo(cont['analise_s'])}")
    desenhos = [f"{_num(cont[k])} {rotulo}" for k, rotulo in (
        ("dwg", "DWG"), ("dxf", "DXF"), ("cad_sem_formato", "sem formato discriminado"),
        ("cad_sem_arquivo", "sem arquivo"), ("cad_pendentes", "sem tempo")) if cont[k]]
    if desenhos:
        linhas.append("📐 Desenhos · " + " · ".join(desenhos))
    falhas = [f"{_num(cont[k])} {rotulo}" for k, rotulo in (
        ("falhas_coleta", "processos"), ("falhas_cad", "desenhos"), ("falhas_documentos", "documentos")) if cont[k]]
    if falhas and not resumo:
        linhas.append("❌ Falhas de leitura · " + " · ".join(falhas))
    return linhas


def _linhas_disco(inicio, fim, fotos):
    atual = fotos.get(fim.isoformat())
    if atual is None:
        return ["Disco no fechamento · sem medição para o período"]
    anterior = fotos.get(inicio.isoformat(), {})
    em = atual.get("medido_em")
    contexto = []
    if em and em[:16] != fim.isoformat()[:16]:
        contexto.append(f"medido em {datetime.fromisoformat(em):%d/%m às %H:%M}")
    if "usado" not in anterior:
        contexto.append("sem foto inicial")
    ocupado = atual["usado"] + atual["livre"]
    pct = atual["usado"] / ocupado if ocupado else None
    uso = f" {pct:.0%}".replace("%", " %") + " usado · " if pct is not None else " · "
    linhas = [f"Disco / · {indicador(pct)}{uso}{_tam(atual['livre'])} livres ({_tam(atual['usado'])} usados)"]
    if contexto:
        linhas.insert(0, " · ".join(contexto))
    if "usado" in anterior:
        linhas.append(f"Variação do espaço usado em / · {_variacao(atual['usado'] - anterior['usado'])}")
    dias = (fim - inicio).days
    amostras = [fotos.get((inicio + timedelta(days=i)).isoformat(), {}) for i in range(1, dias + 1)]
    pastas = atual["pastas"]
    for nome in dict.fromkeys([*pastas, *atual["gravados"]]):
        medidas = [foto["gravados"][nome] for foto in amostras if nome in foto.get("gravados", {})]
        gravado = f" · gravado {_tam(sum(medidas))}" if medidas else ""
        if 0 < len(medidas) < dias:
            gravado += f" em {_num(len(medidas))} de {_num(dias)} dias"
        total = f" · {_tam(pastas[nome])}" if nome in pastas else ""
        antes = anterior.get("pastas", {}).get(nome)
        delta = f" · crescimento {_variacao(pastas[nome] - antes)}" if antes is not None and nome in pastas else ""
        linhas.append(f"• {nome}{total}{gravado}{delta}")
    return linhas


def _linhas_mecanicas(processos, eventos, inicio, fim, fotos):
    duracoes = [p for p in processos if isinstance(p.get("segundos"), (int, float))]
    duracoes.sort(key=lambda p: p["segundos"], reverse=True)
    abertos = sorted(p["segundos"] for p in duracoes if p.get("modo") == "aberto")
    linhas = []
    if abertos:
        p95 = abertos[ceil(len(abertos) * .95) - 1]
        linhas.append(f"Tempo por processo aberto · média {_tempo(sum(abertos) / len(abertos))} · "
                      f"95 % em até {_tempo(p95)}")
    lentos = {}
    for p in duracoes:
        if p.get("processo"):
            lentos.setdefault((_unidade(p), p["processo"]), p["segundos"])
    for (unidade, numero), segundos in list(lentos.items())[:3]:
        linhas.append(f"Processo lento · {escape(unidade)} · <code>{escape(str(numero))}</code> · {_tempo(segundos)}")
    tipos = Counter(e["tipo"] for e in eventos)
    erros = Counter(e.get("onde") or "local não registrado" for e in eventos if e["tipo"] == "erro")
    if tipos["lento"]:
        linhas.append(f"⏳ Lentidões · {_num(tipos['lento'])}")
    if erros:
        linhas.append(f"❌ Erros registrados · {_num(tipos['erro'])}")
        linhas.extend(f"• {escape(str(onde))} · {_num(cont)}" for onde, cont in erros.most_common(5))
    inicios = [e for e in eventos if e["tipo"] == "inicio_servico"]
    reabertos = sum(e.get("reaberto") is True and e.get("ok") is True for e in eventos if e["tipo"] == "chrome")
    logins = Counter(e.get("ok") for e in eventos if e["tipo"] == "login")
    sei = [f"{_num(n)} {singular if n == 1 else plural}" for n, singular, plural in (
        (logins[True], "login ok", "logins ok"), (logins[False], "login com falha", "logins com falha"),
        (reabertos, "reabertura do navegador", "reaberturas do navegador")) if n]
    if sei:
        linhas.append("🔑 SEI · " + " · ".join(sei))
    if reinicios := sum(e.get("reinicio") is True for e in inicios):
        linhas.append(f"Reinícios do serviço · {_num(reinicios)}")
    paradas = sum(e["quantidade"] for e in eventos if e["tipo"] == "parar")
    interrupcoes = [f"{_num(n)} {rotulo}" for n, rotulo in (
        (paradas, "por comando"), (sum(e.get("interrompidas", 0) for e in inicios), "no início do serviço"),
        (tipos["profunda_interrompida"], "análises pelo teto")) if n]
    if interrupcoes:
        linhas.append("🛑 Interrupções · " + " · ".join(interrupcoes))
    memoria = [foto["memoria"] for em, foto in fotos.items()
               if inicio.isoformat() < em <= fim.isoformat() and "memoria" in foto]
    memoria.extend(e["disponivel_min"] for e in eventos
                   if e["tipo"] == "memoria" and isinstance(e.get("disponivel_min"), int))
    if memoria:
        linhas.append(f"Menor RAM disponível · {_tam(min(memoria))}")
    return linhas


def _linhas_limpeza(eventos):
    motivos = defaultdict(Counter)
    for e in eventos:
        if e["tipo"] == "limpeza":
            motivo = motivos[e["motivo"]]
            motivo["bytes"] += e["bytes"]
            motivo["itens"] += e["itens"]
    # A manutenção antiga já informava totais. Conta-os apenas no formato anterior à instrumentação.
    for e in eventos:
        if e["tipo"] == "manutencao" and "liberados" in e and not e.get("limpeza_detalhada"):
            motivos["Manutenção (registro antigo)"]["bytes"] += e["liberados"]
            motivos["Manutenção (registro antigo)"]["itens"] += e["apagados"]
    if not motivos:
        return ["Excluído · sem limpeza registrada"]
    total = sum(m["bytes"] for m in motivos.values())
    return [f"Excluído registrado · {_tam(total)}", *(f"• {escape(motivo)} · {_tam(m['bytes'])} · "
            f"{_num(m['itens'])} itens" for motivo, m in sorted(motivos.items()))]


def blocos(inicio, fim, logs, fotos=None):
    fotos = fotos or {}
    eventos = _eventos_periodo(logs, inicio, fim, fotos)
    varreduras = list(ler_registros(logs / "varreduras.jsonl", "fim", inicio, fim))
    processos = list(ler_registros(logs / "processos.jsonl", "t", inicio, fim))
    unidades = _contagens(varreduras, processos, eventos)
    total = Counter()
    for cont in unidades.values():
        total.update(cont)
    # 2026-12-06.8 (dono): resumo visual antes do detalhamento por unidade.
    atual = fotos.get(fim.isoformat(), {})
    titulo = f"📊 <b>Já SEI! · coleta e máquina · {inicio:%d/%m %H:%M} → {fim:%d/%m %H:%M}</b>"
    resumo = _linhas_coleta(total, resumo=True)
    if not varreduras:
        resumo.insert(0, "❔ sem varredura no período")
    if "fila" in atual:
        fila = f"🌙 Fila da noite · <b>{_num(atual['fila'])}</b>"
        if detalhe := atual.get("fila_detalhe"):
            fila += " no total"
            for campo, nome in (("ativos", "ativo"), ("suspensos", "suspenso"), ("atendidos", "atendido")):
                n = detalhe[campo]
                fila += f" · {_num(n)} {nome}{'' if n == 1 else 's'}"
            fila += f" · {_num(detalhe['incertos'])} a confirmar"
        if total["analises_ia"]:
            i = next(i for i, linha in enumerate(resumo) if linha.startswith("🧠"))
            resumo[i] += f" · {fila}"
        else:
            resumo.append(fila)
    atencao = [f"{_num(n)} {singular if n == 1 else plural}" for n, singular, plural in (
        (sum(e["tipo"] == "login" and e.get("ok") is False for e in eventos), "falha de login", "falhas de login"),
        (sum(total[k] for k in ("falhas_coleta", "falhas_cad", "falhas_documentos")), "falha de leitura", "falhas de leitura"),
        (sum(e["tipo"] == "lento" for e in eventos), "lentidão", "lentidões"),
        (sum(e["tipo"] == "erro" for e in eventos), "erro", "erros")) if n]
    if atencao:
        resumo.append("⚠️ Atenção · " + " · ".join(atencao))
    maquina = [fmt(atual[chave]) for chave, fmt in (
        ("livre", lambda n: f"<b>{_tam(n)}</b> livres no disco"),
        ("memoria", lambda n: f"{_tam(n)} de RAM livre"),
        ("temperatura", lambda n: f"{_num(n, 1)} °C"),
        ("ligado", lambda n: f"ligado há {_tempo(n)}")) if chave in atual]
    if maquina:
        resumo.append("Máquina · " + " · ".join(maquina))
    if atual.get("varreduras"):
        resumo.extend(f"• {escape(sigla)} · {escape(linha)}" for sigla, linha in atual["varreduras"].items())
    blocos = list(secao(titulo, ["", *resumo]))
    for unidade, cont in sorted(unidades.items()):
        if any(cont.values()):
            blocos.extend(secao(f"📍 <b>{escape(unidade)}</b>",
                                [*_linhas_coleta(cont), *_linhas_analises(eventos, unidade)]))
    blocos.extend(secao("📋 Disco e limpeza", [*_linhas_disco(inicio, fim, fotos), *_linhas_limpeza(eventos)]))
    funcionamento = _linhas_mecanicas(processos, eventos, inicio, fim, fotos)
    if funcionamento:
        blocos.extend(secao("⏳ Funcionamento", funcionamento))
    return blocos
