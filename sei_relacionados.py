#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""🔗 Processos possivelmente relacionados, sem Claude (só regras sobre o caixa/_mapa.tsv).

Compara todos os processos (na caixa e os que saíram) e soma pontos por sinal, com o motivo:
  - um cita o outro (número do processo no texto)                         +10
  - mesmo contrato (Contrato nº 007/2025)                                   +8
  - mesmo endereço no OBJETO (especificação ou resumo do pedido)            +6
  - especificações parecidas (palavras raras em comum; sozinha não basta)     até +4
  - palavras-chave em comum (as raras valem mais)                           até +3 cada
  - mesmo bairro no objeto                                                  +2
  - mesmo endereço em qualquer parte do texto (sinal fraco)                 +1
Sinais muito comuns (ex.: o endereço da própria SEINFRA no timbre dos documentos) não contam: o peso cai com a
frequência (IDF) e há um teto de frequência. ≥ LIMITE_PROVAVEL = provável; ≥ LIMITE_POSSIVEL = possível.

28/12/2026 (dono): entre_caixas() compara também os processos das quatro caixas entre si e junta os pares do
cruzamento de 28/12 (estado/_cruzamento.json: mesmo caso, mesma obra ou contrato, mesmo local).

Uso:  python sei_relacionados.py               → grava caixa/_relacionados.json e mostra os pares mais fortes
      python sei_relacionados.py 26.18.000000988-8   → candidatos de um processo
"""
from sei_arquivo import gravar_atomico
import json
import math
import re
import sys
import time
import unicodedata
from itertools import combinations
from pathlib import Path

BASE = Path.home() / "sei_coleta"


def arq_relacionados():
    return R.caixa_dir() / "_relacionados.json"


def arq_entre_caixas():
    return sei_unidades.estado("_relacionados_caixas.json")
import sei_resumo as R  # noqa: E402
import sei_unidades
from sei_visibilidade import filtro_restritos, filtro_sem, sem_referencias

LIMITE_PROVAVEL = 8
LIMITE_POSSIVEL = 5
MAX_POR_PROCESSO = 6
MAX_ENTRE_CAIXAS = 10
CRUZAMENTO = {"mesmo caso": (20, "provável"), "mesma obra ou contrato": (9, "provável"), "mesmo local": (6, "possível")}
FRACAO_COMUM = 0.03            # sinal presente em mais que isto dos processos é "comum" (timbre, termos genéricos)
CONTRATO = re.compile(r"contrato\s*(?:n[º°o.]*\s*)?(\d{1,4}/\d{4})", re.I)
VAZIAS = set("""a o as os de da do das dos e em no na nos nas para por com sem um uma ao aos à às que se sobre
 entre pelo pela pelos pelas rua av avenida setor jardim jd bairro residencial goiania goiânia go processo obra obras
 pedido solicitacao solicitação lp li requerimento analise análise projeto projetos n nº""".split())


def norm(t):
    t = unicodedata.normalize("NFD", str(t or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"\bcep\b.*$", "", t)                       # "Bairro X CEP 74000-000 Goiânia" → "bairro x"
    t = re.sub(r"\b(av|avenida)\.?\s", "avenida ", t)
    t = re.sub(r"\b(r)\.\s", "rua ", t)
    t = re.sub(r"\b(jd)\.?\s", "jardim ", t)
    t = re.sub(r"^bairro\s+", "", t.strip())
    t = re.sub(r"[^a-z0-9/ ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def palavras(t):
    return {w for w in norm(t).split() if len(w) > 2 and w not in VAZIAS and not w.isdigit()}


def sinais(linha):
    objeto = " ".join([linha["Especificação"], linha["Resumo"]])
    lista = lambda col: [norm(x) for x in linha[col].split(";") if norm(x)]
    return {
        "numero": linha["Processo"], "situacao": linha["Situação"], "espec": linha["Especificação"],
        "citados": {R.so_digitos(x) for x in linha["Processos citados"].split(";") if R.so_digitos(x)},
        "contratos": {m for m in CONTRATO.findall(" ".join([objeto, linha["Palavras-chave"]]))},
        "end_obj": {norm(x) for x in R.ENDERECO.findall(objeto)},
        "bai_obj": {norm(x) for x in R.BAIRRO.findall(objeto)},
        "end_txt": set(lista("Endereços")),
        "chaves": set(lista("Palavras-chave")),
        "pal_espec": palavras(linha["Especificação"]),
    }


def ler_mapa(arq):
    import csv
    with open(arq, encoding="utf-8") as f:
        # 2026-12-22 (auditoria): o mapa grava TSV literal, sem escape de aspas.
        return [l for l in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE) if l.get("Processo")]


def calcular():
    return comparar(ler_mapa(R.gerar_mapa()))


def comparar(linhas, maximo=MAX_POR_PROCESSO, vale=None):
    """{processo: relacionados}. `vale(numero_a, numero_b)` diz quais pares interessam (sem ele, todos)."""
    if len(linhas) < 2:
        return {}
    ps = [sinais(l) for l in linhas]
    n = len(ps)
    teto = max(3, int(n * FRACAO_COMUM))
    df = {}
    for p in ps:
        for campo in ("end_obj", "bai_obj", "end_txt", "chaves", "contratos", "pal_espec"):
            for x in p[campo]:
                df[(campo, x)] = df.get((campo, x), 0) + 1
    raro = lambda campo, x: df.get((campo, x), 0) <= teto
    idf = lambda campo, x: math.log(n / df[(campo, x)]) / math.log(n)          # 0 (comum) a 1 (único)

    # índice invertido: só compara pares que têm algum sinal em comum
    indice = {}
    for i, p in enumerate(ps):
        chaves = [("num", R.so_digitos(p["numero"]))] + [("cit", c) for c in p["citados"]]
        chaves += [(c, x) for c in ("contratos", "end_obj", "bai_obj", "end_txt", "chaves") for x in p[c] if raro(c, x)]
        chaves += [("pal", w) for w in p["pal_espec"] if raro("pal_espec", w)]
        for k in chaves:
            indice.setdefault(k if k[0] != "cit" else ("num", k[1]), set()).add(i)
    pares = set()
    for grupo in indice.values():
        if 1 < len(grupo) <= teto * 3:
            pares.update(combinations(sorted(grupo), 2))

    rel = {}
    for i, j in pares:
        a, b = ps[i], ps[j]
        if vale and not vale(a["numero"], b["numero"]):
            continue
        pontos, motivos = 0.0, []
        da, db = R.so_digitos(a["numero"]), R.so_digitos(b["numero"])
        if db in a["citados"] or da in b["citados"]:
            pontos += 10
            motivos.append("um cita o outro" if (db in a["citados"] and da in b["citados"])
                           else f"{a['numero'] if db in a['citados'] else b['numero']} cita o outro")
        for x in a["contratos"] & b["contratos"]:
            if raro("contratos", x):
                pontos += 8
                motivos.append(f"mesmo contrato {x}")
        for x in a["end_obj"] & b["end_obj"]:
            if raro("end_obj", x):
                pontos += 6
                motivos.append(f"mesmo endereço no objeto ({x})")
        # só palavras raras da especificação ("estudo", "ofício", "licença ambiental" aparecem em muitos)
        ra = {w for w in a["pal_espec"] if raro("pal_espec", w)}
        rb = {w for w in b["pal_espec"] if raro("pal_espec", w)}
        comuns, uniao = ra & rb, ra | rb
        if uniao and len(comuns) >= 2:
            jac = len(comuns) / len(uniao)
            if jac >= 0.35:
                pontos += round(4 * jac, 1)          # sozinha não chega ao limite: precisa de outro sinal
                motivos.append("especificações parecidas (" + ", ".join(sorted(comuns)[:4]) + ")")
        ch = [x for x in a["chaves"] & b["chaves"] if raro("chaves", x)]
        for x in ch:
            pontos += round(3 * idf("chaves", x), 1)
        if ch:
            motivos.append("palavras-chave: " + ", ".join(sorted(ch)[:4]))
        for x in a["bai_obj"] & b["bai_obj"]:
            if raro("bai_obj", x):
                pontos += 2
                motivos.append(f"mesmo bairro ({x})")
        txt = [x for x in a["end_txt"] & b["end_txt"] if raro("end_txt", x) and x not in a["end_obj"] & b["end_obj"]]
        if txt:
            pontos += min(2, len(txt))
            motivos.append("endereço citado nos dois: " + ", ".join(sorted(txt)[:2]))
        if pontos >= LIMITE_POSSIVEL:
            for x, y in ((a, b), (b, a)):
                rel.setdefault(x["numero"], []).append({
                    "processo": y["numero"], "pontos": round(pontos, 1), "situacao": y["situacao"],
                    "nivel": "provável" if pontos >= LIMITE_PROVAVEL else "possível",
                    "motivo": "; ".join(motivos), "especificacao": y["espec"][:120]})
    for k in rel:
        rel[k] = sorted(rel[k], key=lambda r: -r["pontos"])[:maximo]
    return rel


def entre_caixas():
    """Pares entre caixas diferentes (regras) e os do cruzamento de 28/12. O processo restrito entra (28/12/2026,
    dono), e o par leva em "ve" as unidades que têm acesso aos dois: só elas o veem. O que nenhuma pode ver fica fora."""
    raizes = R.raizes_das_caixas()
    restritos = filtro_restritos().ocultos
    ocultos = {s: filtro_restritos("", [s]).ocultos for s in raizes}
    de_ninguem = restritos.intersection(*ocultos.values())
    linhas, caixas, presentes = {}, {}, {}
    for sigla, raiz in raizes.items():
        try:
            mapa = ler_mapa(raiz / "caixa" / "_mapa.tsv")      # cada caixa refaz o seu; aqui só lê o último
        except FileNotFoundError:
            continue
        for linha in mapa:
            chave = R.so_digitos(linha["Processo"])
            if chave in de_ninguem:
                continue
            caixas.setdefault(chave, set()).add(sigla)
            na_caixa = linha["Situação"] == "na caixa"
            if na_caixa:
                presentes.setdefault(chave, []).append(sigla)
            if chave not in linhas or na_caixa:
                linhas[chave] = linha
    for chave, linha in linhas.items():
        linha["Situação"] = ("na caixa da " + " e da ".join(presentes[chave]) if chave in presentes
                             else "saiu da " + " e da ".join(sorted(caixas[chave])))
    rel = comparar(list(linhas.values()), sys.maxsize,
                   lambda a, b: caixas[R.so_digitos(a)] != caixas[R.so_digitos(b)])
    try:
        pares = json.loads(sei_unidades.estado("_cruzamento.json").read_text(encoding="utf-8"))["pares"]
    except FileNotFoundError:
        pares = []
    for a, b, tipo, motivo in pares:
        a, b = linhas.get(R.so_digitos(a)), linhas.get(R.so_digitos(b))
        if not a or not b:
            continue
        pontos, nivel = CRUZAMENTO[tipo]
        for x, y in ((a, b), (b, a)):
            atuais = rel.setdefault(x["Processo"], [])
            atuais[:] = [r for r in atuais if r["processo"] != y["Processo"]]
            atuais.append({"processo": y["Processo"], "pontos": pontos, "situacao": y["Situação"], "nivel": nivel,
                           "motivo": f"{tipo}: {motivo}", "especificacao": y["Especificação"][:120], "tipo": tipo})
    saida = {}
    for k, v in rel.items():
        fica, vagas = [], dict.fromkeys(raizes, MAX_ENTRE_CAIXAS)      # vagas por unidade: par oculto não toma a do visível
        for r in sorted(v, key=lambda r: -r["pontos"]):
            par = {R.so_digitos(k), R.so_digitos(r["processo"])}
            if par & restritos:
                r["ve"] = [s for s in raizes if not par & ocultos[s]]
            quem = [s for s in r.get("ve", raizes) if vagas[s]]
            if not quem:
                continue
            for s in quem:
                vagas[s] -= 1
            pode_ver = filtro_sem(restritos - par)         # o texto do par pode citar um terceiro restrito
            r["motivo"], r["especificacao"] = (sem_referencias(r[c], pode_ver) for c in ("motivo", "especificacao"))
            fica.append(r)
        if fica:
            saida[k] = fica
    return saida


def atualizar_entre_caixas(max_idade_min=180):
    arq, cruzamento = arq_entre_caixas(), sei_unidades.estado("_cruzamento.json")
    if arq.exists():
        feito = arq.stat().st_mtime
        if time.time() - feito < max_idade_min * 60 and not (cruzamento.exists() and cruzamento.stat().st_mtime > feito):
            return
    gravar_atomico(arq, json.dumps(entre_caixas(), ensure_ascii=False))


def atualizar(max_idade_min=30):
    """Atualiza os da própria caixa e, depois do mapa dela, os de entre as caixas. Devolve os da própria caixa."""
    rel = _atualizar_caixa(max_idade_min)
    try:                                                   # falha entre caixas não derruba os da própria caixa
        atualizar_entre_caixas(*([0] if max_idade_min == 0 else []))
    except Exception as e:
        print(f"(relacionados entre caixas: {e})", file=sys.stderr, flush=True)
    return rel


def _atualizar_caixa(max_idade_min):
    """Recalcula se o arquivo for mais velho que o mapa ou que max_idade_min. Devolve o dicionário."""
    try:
        mapa = R.gerar_mapa()
        if arq_relacionados().exists() and arq_relacionados().stat().st_mtime >= mapa.stat().st_mtime and \
                (time.time() - arq_relacionados().stat().st_mtime) < max_idade_min * 60:
            return json.loads(arq_relacionados().read_text(encoding="utf-8"))
    except Exception:
        pass
    rel = calcular()
    gravar_atomico(arq_relacionados(), json.dumps(rel, ensure_ascii=False))
    return rel


def do_processo(numero):
    alvo = R.so_digitos(numero)
    for k, v in atualizar().items():
        if R.so_digitos(k) == alvo:
            return v
    return []


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if args:
        for r in do_processo(args[0]):
            print(f"{r['nivel']:9} {r['pontos']:5} {r['processo']} ({r['situacao']}) · {r['motivo']}\n"
                  f"          {r['especificacao']}")
        return 0
    rel = atualizar(0)
    pares = {}
    for k, v in rel.items():
        for r in v:
            pares[tuple(sorted((k, r["processo"])))] = r
    print(f"{len(rel)} processos com relacionados · {len(pares)} pares "
          f"({sum(1 for r in pares.values() if r['nivel'] == 'provável')} prováveis)")
    for (a, b), r in sorted(pares.items(), key=lambda kv: -kv[1]["pontos"])[:25]:
        print(f"{r['pontos']:5} {a} × {b} · {r['motivo'][:150]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
