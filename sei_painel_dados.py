"""Painel do gestor, camada 3: os números de uma unidade.

Só LÊ o que o robô já coleta, pelos módulos que o robô já usa (sei_resumo, sei_relatorio, sei_relatorio_periodo,
sei_afastamentos); nenhuma conta nova de mérito. Nada é gravado aqui.
"""
import csv
import statistics
import threading
import time
from datetime import date, datetime, timedelta

import sei_afastamentos as A
import sei_relatorio as S
import sei_relatorio_periodo as P
import sei_resumo as R
import sei_unidades as U
from sei_visibilidade import sem_referencias


_CACHE = {}
_CACHE_LOCK = threading.Lock()
FAIXAS = (("até 30", 0, 30), ("31 a 90", 31, 90), ("mais de 90", 91, 10 ** 9))
AVISO = ("Cada unidade tem uma função e um período de dados diferentes; os números não são para comparar "
         "nem ordenar quem vai melhor. As unidades aparecem sempre na mesma ordem.")


def _dias_completos():
    """Pastas dos dias de coleta que têm _indice.tsv (varredura completa), do mais antigo ao mais novo."""
    raiz = R.caixa_dir()
    dias = sorted(raiz.glob("????-??-??")) if raiz.exists() else []
    return [d for d in dias if (d / "_indice.tsv").exists()]


def _hora_do_indice(pasta):
    """Quando o _indice.tsv foi gravado, se foi no próprio dia da pasta (senão None)."""
    try:
        quando = datetime.fromtimestamp((pasta / "_indice.tsv").stat().st_mtime)
    except OSError:
        return None
    return quando if quando.date().isoformat() == pasta.name else None


def _serie(pode_ver=None):
    return [[dia.isoformat(), n] for dia, n in S.serie_da_caixa(pode_ver=pode_ver)]


def _afastamentos(hoje):
    """Só nome e período dos afastamentos em curso ou que começam em até 30 dias."""
    # o arquivo de afastamentos é um só e não diz a unidade: fica só quem tem processo no estado/ desta unidade
    nossos = {R.so_digitos(a.stem) for a in R.estado_dir().glob("*.json") if not a.name.startswith("_")}
    s = A.situacao(hoje, A.registros())
    return [{"nome": p["servidor"], "de": p["ini"].isoformat(), "ate": p["fim"].isoformat()}
            for p in sorted(s["em_curso"] + s["proximos"], key=lambda p: (p["ini"], p["servidor"]))
            if R.so_digitos(p["numero"]) in nossos]


def _por_servidor(todas, agora):
    """{nome, saidas (no mês), em_carga}: saídas de metricas() do mês, carga de carga_por_responsavel."""
    ini = agora.date().replace(day=1)
    passagens, eventos, _, nomes = S.ler_tudo()      # as mesmas contas de dados(), sem o A.atualizar() que ele regrava
    gente = {}
    for p in S.metricas(passagens, eventos, ini, P.fim_do_mes(ini.year, ini.month))["lista_saidas"]:
        nome = S.nome_de(p.get("usuario"), {**{p.get("usuario"): p.get("usuario_nome")}, **nomes})
        gente.setdefault(nome, {"nome": nome, "saidas": 0, "em_carga": 0})["saidas"] += 1
    for nome, q in R.carga_por_responsavel(todas):
        gente.setdefault(nome, {"nome": nome, "saidas": 0, "em_carga": 0})["em_carga"] = q
    return sorted(gente.values(), key=lambda g: (-g["em_carga"], -g["saidas"], g["nome"]))


def _item(v, hoje, pessoas):
    p = v.get("_prazo")
    item = {"processo": v["Processo"], "especificacao": v.get("_espec", ""),
            "dias_na_unidade": v["_dias"] if v["_dias"] >= 0 else None,
            "prazo": None, "etapa": R.ETAPAS[v["_etapa"]]}
    if p:  # o motivo do prazo é texto livre e pode ter nome: só sai para quem vê pessoas
        item["prazo"] = R.prazo_txt(p, hoje) if pessoas else R.prazo_txt({**p, "motivo": ""}, hoje)
    if pessoas:
        item["responsavel"] = v.get("_resp", "")
    return item


def unidade(sigla, pessoas, agora=None, *, pode_ver=None, incluir_serie=True):
    """Números da unidade para o painel. pessoas=False tira todo dado de pessoa (chaves removidas, não zeradas).
    Sem coleta completa: {"sigla", "nome", "sem_leitura": True}. Bloco opcional que falhar sai do resultado e vira aviso."""
    if sigla not in U.perfis():
        raise ValueError(f"unidade desconhecida: {sigla}")
    agora = agora or datetime.now()
    hoje = agora.date()
    with U.usar(sigla):
        dias = _dias_completos()
        nome = U.perfis()[sigla].get("nome", sigla)
        if not dias:
            return {"sigla": sigla, "nome": nome, "sem_leitura": True}
        dia = dias[-1]
        lido = _hora_do_indice(dia) or datetime.combine(date.fromisoformat(dia.name), datetime.min.time())
        todas = R.linhas_visiveis(R.processos_na_caixa(), pode_ver)
        r = {"sigla": sigla, "nome": nome, "lido_em": lido.isoformat(), "dias_de_dados": len(dias), "caixa": len(todas),
             "grupos": [{"rotulo": rot, "quantidade": n} for rot, n in
                        ((rot, len(R.filtrar_caixa(todas, f)[0])) for f, rot in R.PAINEL_GRUPOS) if n],
             "prioritarios": [_item(v, hoje, pessoas) for v in R.filtrar_caixa(todas, "@alta")[0]],
             "atrasados": [_item(v, hoje, pessoas) for v in todas if v.get("_prazo") and v["_prazo"]["_data"] < hoje],
             "gargalos": [{"etapa": k, "quantidade": len(grupo), "dias_medios": sum(dd) / len(dd) if dd else None}
                          for k, _, grupo, dd, _ in R.estoque_por_etapa(todas, agora)]}
        if pode_ver is not None:
            for item in r["prioritarios"] + r["atrasados"]:
                item["especificacao"] = sem_referencias(item["especificacao"], pode_ver)
        avisos = []
        blocos = [("serie", "série da caixa", lambda: _serie(pode_ver))] if incluir_serie else []
        if pessoas:
            blocos += [("afastamentos", "afastamentos", lambda: _afastamentos(hoje)),
                       ("por_servidor", "números por servidor", lambda: _por_servidor(todas, agora))]
        for chave, rotulo, ler in blocos:
            try:
                r[chave] = ler()
            except Exception:
                avisos.append(f"Não consegui ler {rotulo}.")
        if avisos:
            r["avisos"] = avisos
        return r


def _marca(siglas):
    """Inclui as mudanças do estado entre duas varreduras completas, como as da lista do Telegram."""
    marcas = []
    for sigla in siglas:
        with U.usar(sigla):
            dias = _dias_completos()
            marcas.append(str(((dias[-1] / "_indice.tsv").stat().st_mtime_ns, R._assinatura_caixa())) if dias else "-")
    return ",".join(marcas)


def em_cache(chave, funcao, validade=300, agora=None, siglas=()):
    """Guarda em memória o resultado de funcao() por `validade` segundos (agora: segundos como time.time(), para teste).
    Com siglas, a marca do _indice.tsv delas entra na chave: varredura terminada refaz a conta antes do prazo.
    Exceção não é guardada. Segura a trava durante a conta (uma só por chave, mesmo com várias conexões)."""
    agora = time.time() if agora is None else agora
    with _CACHE_LOCK:
        chave = f"{chave}|{_marca(siglas)}"
        guardado = _CACHE.get(chave)
        if guardado and agora - guardado[0] < validade:
            return guardado[1]
        valor = funcao()
        for k in [k for k, v in _CACHE.items() if agora - v[0] >= v[2]]:    # sem isto a marca nova acumula chaves velhas
            del _CACHE[k]
        _CACHE[chave] = (agora, valor, validade)
        return valor


def _total_minutas(pasta, pode_ver):
    """Conta os arquivos de trabalho sem incluir as travas e os recibos de criação."""
    total = 0
    for arquivo in pasta.rglob("*"):
        partes = arquivo.relative_to(pasta).parts
        if any(p.startswith(".") for p in partes) or arquivo.suffix in {".lock", ".tmp"}:
            continue
        if arquivo.is_symlink() or not arquivo.is_file():
            continue
        processo = partes[1] if partes[0] == "orcamento" and len(partes) > 2 else arquivo.stem.split("_", 1)[0]
        if pode_ver is None or pode_ver(processo):
            total += 1
    return total


def _contas(sigla, agora, pode_ver=None):
    """Contas da unidade que a camada 3 não traz: faixas de parados, mediana, fluxo da semana e do mês, lidos,
    análises e minutas. Sem nenhuma pessoa nem número de processo."""
    hoje = agora.date()
    with U.usar(sigla):
        dias = _dias_completos()
        todas = R.linhas_visiveis(R.processos_na_caixa(), pode_ver)
        passagens, eventos, _, _ = S.ler_tudo(pode_ver=pode_ver)
        ini_mes = hoje.replace(day=1)
        sem = S.metricas(passagens, eventos, hoje - timedelta(days=6), hoje)
        mes = S.metricas(passagens, eventos, ini_mes, P.fim_do_mes(ini_mes.year, ini_mes.month))
        dd = [v["_dias"] for v in todas if v["_dias"] >= 0]
        lidos = 0
        with open(dias[-1] / "_indice.tsv", encoding="utf-8", newline="") as f:
            for linha in csv.DictReader(f, delimiter="\t"):
                if pode_ver is not None and not pode_ver(linha.get("Processo")):
                    continue
                lidos += int(linha.get("Lidos") or 0) if str(linha.get("Lidos") or "0").isdigit() else 0
        return {"parados": {r: sum(1 for d in dd if a <= d <= b) for r, a, b in FAIXAS},
                "dias_medianos_na_unidade": statistics.median(dd) if dd else None,
                "entradas_semana": sem["chegadas"], "saidas_semana": sem["saidas"],
                "entradas_mes": mes["chegadas"], "saidas_mes": mes["saidas"],
                "documentos_lidos": lidos, "dias": dd,
                "analises_feitas": sum(1 for a in dias[-1].glob("*/analise.json")
                                      if (pode_ver is None or pode_ver(a.parent.name)) and R.tem_analise(a.parent)),
                "minutas_preparadas": _total_minutas(U.raiz() / "minutas", pode_ver)}


def comparativo(siglas, agora=None, *, pode_ver=None):
    """Camada 2: as unidades lado a lado, na ordem dos perfis, sem ordenar por resultado e sem nome de pessoa."""
    agora = agora or datetime.now()
    linhas = []
    for sigla in (s for s in U.perfis() if s in siglas):
        linha = {"sigla": sigla, "nome": U.perfis()[sigla].get("nome", sigla)}
        u = unidade(sigla, False, agora, pode_ver=pode_ver, incluir_serie=False)
        if u.get("sem_leitura"):
            linha["sem_leitura"] = True
        else:
            c = _contas(sigla, agora, pode_ver)
            linha.update(lido_em=u["lido_em"], caixa=u["caixa"], prioridade_alta=len(u["prioritarios"]), prazo_vencido=len(u["atrasados"]),
                         dias_de_dados=u["dias_de_dados"], parados=c["parados"],
                         dias_medianos_na_unidade=c["dias_medianos_na_unidade"],
                         entradas_semana=c["entradas_semana"], saidas_semana=c["saidas_semana"])
        linhas.append(linha)
    return {"unidades": linhas, "aviso": AVISO}


def geral(agora=None, *, pode_ver=None):
    """Camada 1: números gerais somados nas unidades com leitura (as sem leitura ficam de fora, inclusive de `desde`)."""
    agora = agora or datetime.now()
    g = {"unidades": 0, "processos_acompanhados": 0, "prioridade_alta": 0, "documentos_lidos": 0, "analises_feitas": 0,
         "minutas_preparadas": 0, "entradas_mes": 0, "saidas_mes": 0, "dias_medianos_na_unidade": None, "desde": {}, "lido_em": None}
    todos = []
    for sigla in U.perfis():
        u = unidade(sigla, False, agora, pode_ver=pode_ver, incluir_serie=False)
        if u.get("sem_leitura"):
            continue
        c = _contas(sigla, agora, pode_ver)
        g["unidades"] += 1
        g["lido_em"] = max(g["lido_em"] or "", u["lido_em"])   # a leitura mais recente entre as unidades com dados
        g["processos_acompanhados"] += u["caixa"]
        g["prioridade_alta"] += len(u["prioritarios"])
        for k in ("documentos_lidos", "analises_feitas", "minutas_preparadas", "entradas_mes", "saidas_mes"):
            g[k] += c[k]
        todos += c["dias"]
        with U.usar(sigla):
            g["desde"][sigla] = _dias_completos()[0].name
    if todos:
        g["dias_medianos_na_unidade"] = statistics.median(todos)
    return g
