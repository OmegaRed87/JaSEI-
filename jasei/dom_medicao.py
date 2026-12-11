"""Compara marcas por ato com a leitura guardada do Opus."""

import re
from collections import defaultdict
from statistics import mean


_UNIDADES_SEINFRA = re.compile(r"\b(?:SEINFRA|Infraestrutura\s+Urbana|SUPOSI|DIRPPO|GEREST|GERAAM)\b", re.I)
_GERCON = re.compile(r"\bGERCON\b", re.I)
_NOME_SAUDE = r"(?:Secretaria\s+(?:Municipal\s+)?de\s+)?Sa[úu]de"
_SAUDE = rf"\b(?:SMS|{_NOME_SAUDE})\b"
_SECAO_SAUDE = re.compile(rf"(?:SMS|{_NOME_SAUDE}(?:\s*\(\s*SMS\s*\))?)", re.I)
_GERCON_SAUDE = re.compile(
    rf"\bGERCON\b(?:\)?\s*[/·–-]\s*|\s*\(\s*|\s+da\s+){_SAUDE}"
    rf"|{_SAUDE}\s*[/·–-]\s*\bGERCON\b", re.I,
)
_NOME_SEINFRA = r"(?:Secretaria\s+Municipal\s+de\s+)?Infraestrutura\s+Urbana\b"
_VINCULO_NEGADO = r"é\s+(?:a\s+)?da"
_NOMES_SEINFRA = (rf"(?:SEINFRA\b(?:\s*\(\s*{_NOME_SEINFRA}\s*\))?"
                 rf"|{_NOME_SEINFRA}(?:\s*\(\s*SEINFRA\s*\))?)")
_SEINFRA_NEGADA = re.compile(
    rf"\bnão\s+(?:(?P<vinculo>{_VINCULO_NEGADO})|à)\s+{_NOMES_SEINFRA}", re.I,
)
_GERCON_NEGADA = re.compile(rf"\bnão\s+(?:à|{_VINCULO_NEGADO})\s+GERCON\b", re.I)
_LIMITE_ORACAO = re.compile(r"[.!?;\n]+|\b(?:mas|porém|contudo)\b", re.I)


def eh_seinfra(texto: str, *, gercon_da_saude: bool = False) -> bool:
    if _UNIDADES_SEINFRA.search(_SEINFRA_NEGADA.sub("", texto)):
        return True
    if gercon_da_saude:
        return False
    for oracao in _LIMITE_ORACAO.split(texto):
        gercon = _GERCON_SAUDE.sub("", _GERCON_NEGADA.sub("", oracao))
        if _GERCON.search(gercon) and not any(
                negacao["vinculo"] for negacao in _SEINFRA_NEGADA.finditer(oracao)):
            return True
    return False


def comparar_marcas(gold: dict, teste: dict, atos: dict) -> dict:
    """IDs ausentes contam como erros, mesmo se a marca esperada for ·."""
    perdidas, a_mais, pulados, perdidas_seinfra = [], [], [], []
    iguais = estrelas_gold = 0
    for uid, (marca, anotacao) in gold.items():
        estrelas_gold += marca
        nova = teste.get(uid)
        if nova is None:
            pulados.append(uid)
        elif nova[0] == marca:
            iguais += 1
            continue
        elif nova[0]:
            a_mais.append(uid)
        if marca:
            perdidas.append(uid)
            ato = atos.get(uid, {})
            titulo, secao = ato.get("titulo", ""), ato.get("secao", "")
            gercon_da_saude = bool(_GERCON_SAUDE.search(titulo) and _SECAO_SAUDE.fullmatch(secao.strip()))
            if eh_seinfra(" ".join((titulo, secao, anotacao)), gercon_da_saude=gercon_da_saude):
                perdidas_seinfra.append(uid)
    return {"concordancia": iguais / len(gold) if gold else 0.0, "estrelas_gold": estrelas_gold,
            "perdidas": perdidas, "a_mais": a_mais, "pulados": pulados, "perdidas_seinfra": perdidas_seinfra}


def _marca(linha):
    if linha is None:
        return "sem linha"
    return "★" if linha[0] else "·"


def relatorio_md(resultados: list[dict]) -> str:
    """Cada resultado tem dia e modelo, com a medição ou o motivo da falha."""
    por_modelo = defaultdict(list)
    avisos, detalhes, divergencias = [], [], []
    campos = (("perdidas", "★ perdidas"), ("a_mais", "★ a mais"), ("pulados", "IDs pulados"),
              ("perdidas_seinfra", "★ perdidas da SEINFRA"))
    for r in resultados:
        dia, modelo = r["dia"], r.get("modelo")
        if modelo:
            medidas = por_modelo[modelo]
        if r.get("motivo"):
            aviso = f"{modelo}: não terminou ({r['motivo']})" if modelo else r["motivo"]
            avisos.append(f"- {dia}: {aviso}")
            continue
        medida = r["medida"]
        medidas.append((dia, medida))
        ids = [f"{titulo}: {', '.join(medida[campo])}" for campo, titulo in campos if medida[campo]]
        if ids:
            detalhes.append(f"- {dia} · {modelo} · {' · '.join(ids)}")
        if modelo == "opus":
            divergentes = set(medida["perdidas"] + medida["a_mais"] + medida["pulados"])
            for uid, antiga in r["gold"].items():
                if uid not in divergentes:
                    continue
                nova = r["linhas"].get(uid)
                titulo = r["atos"].get(uid, {}).get("titulo", uid)
                divergencias.extend((
                    f"- {dia} · {uid} · {titulo} · {_marca(antiga)} → {_marca(nova)}",
                    f"  - Guardada: {antiga[1]}",
                    f"  - Com roteiro: {nova[1] if nova else '—'}",
                ))

    linhas = ["# Medição de modelos do Diário Oficial"]
    for modelo, medidas in por_modelo.items():
        linhas.extend(("", f"## {modelo}", "",
                       "| Edição | Concordância | ★ perdidas | ★ a mais | IDs pulados | ★ perdidas da SEINFRA |",
                       "| --- | ---: | ---: | ---: | ---: | ---: |"))
        for dia, medida in medidas:
            contagens = " | ".join(str(len(medida[campo])) for campo, _ in campos)
            linhas.append(f"| {dia} | {medida['concordancia']:.1%} | {contagens} |")
        media = f"{mean(m['concordancia'] for _, m in medidas):.1%}" if medidas else "—"
        totais = " | ".join(str(sum(len(m[campo]) for _, m in medidas)) for campo, _ in campos)
        linhas.append(f"| Total de edições: {len(medidas)} | Média: {media} | {totais} |")
    if avisos:
        linhas.extend(["", "## Edições puladas e modelos que não terminaram", "", *avisos])
    if detalhes:
        linhas.extend(["", "## IDs por edição e modelo", "", *detalhes])
    sem_divergencias = ("Nenhuma divergência encontrada." if por_modelo.get("opus") else
                        "Nenhuma edição foi comparada com Opus.")
    linhas.extend(["", "## Divergências do Opus com roteiro e do Opus guardado", "",
                   *(divergencias or [sem_divergencias]), ""])
    return "\n".join(linhas)
