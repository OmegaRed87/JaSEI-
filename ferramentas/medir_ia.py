"""Compara consumo previsto e medido, consultas, entregas e espera. Só lê registros locais.

Execute com o Python do Já SEI! e duas datas inclusivas no horário local.
--detalhar separa tarefa, modelo, porte e capacidade. --janelas usa a próxima
virada registrada antes da chamada. Um histórico antigo pode não ter viradas.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
import json
import math
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
PERIODOS = ("janela", "semana")


def registros(arquivo, inicio, fim, cobertura=None):
    with arquivo.open(encoding="utf-8", errors="replace") as linhas:
        for linha in linhas:
            try:
                registro = json.loads(linha)
                instante = datetime.fromisoformat(registro["t"])
            except (KeyError, TypeError, ValueError):
                continue
            if cobertura is not None:
                horario = instante.isoformat(timespec="seconds")
                cobertura["inicio"] = min(horario, cobertura.get("inicio", horario))
                cobertura["fim"] = max(horario, cobertura.get("fim", horario))
            if inicio <= instante.date() <= fim:
                yield registro


def _numero(n):
    return type(n) in (int, float) and math.isfinite(n) and n >= 0


def _deltas(r):
    partes = [r.get(k) for k in ("antes", "depois", "custo_previsto")]
    if r.get("virada") or r.get("concorrente") or not all(isinstance(d, dict) for d in partes):
        return
    for periodo in PERIODOS:
        inicial, final, previsto = [d.get(periodo) for d in partes]
        if not all(_numero(n) for n in (inicial, final, previsto)) or not inicial <= final <= 1:
            return
        yield periodo, previsto, round(final - inicial, 12)


def comparar(chamadas, *, detalhar=False, janelas=False):
    """Usa apenas chamadas com os dois períodos comparáveis. Mantém os zeros no agregado."""
    totais = Counter(tentativas=0, comparaveis=0)
    grupos = defaultdict(Counter)
    for r in chamadas:
        totais["tentativas"] += 1
        totais["resultado_ok"] += int(r.get("resultado") == "ok")
        totais["recusas"] += int(r.get("resultado") == "limite")
        deltas = list(_deltas(r))
        if len(deltas) != len(PERIODOS):
            continue
        totais["comparaveis"] += 1
        for periodo, previsto, medido in deltas:
            chave = [periodo]
            if janelas:
                viradas = r.get("viradas_previstas")
                try:
                    vira = datetime.fromisoformat(viradas[periodo])
                    instante = datetime.fromisoformat(r["t"])
                    if vira <= instante:
                        raise ValueError
                except (KeyError, TypeError, ValueError):
                    totais[periodo + "_sem_virada"] += 1
                    continue
                chave.extend((str(r.get("conta") or "?"), vira.isoformat(timespec="minutes")))
            if detalhar:
                chave.extend(str(r.get(k) or "?") for k in ("tarefa", "modelo", "faixa", "capacidade"))
            g = grupos[tuple(chave)]
            g["amostras"] += 1
            g["previsto_pp"] += 100 * previsto
            g["medido_pp"] += 100 * medido
            g["acima"] += int(medido > previsto + 1e-10)
            g["sem_variacao"] += int(medido == 0)
    return dict(totais), [{"grupo": list(chave), **{k: round(v, 4) for k, v in grupo.items()}}
                           for chave, grupo in sorted(grupos.items())]


def operacao(eventos):
    totais, esperas, entregas = Counter(), [], Counter()
    contextos = defaultdict(Counter)
    for r in eventos:
        tipo = r.get("tipo")
        if tipo in ("chamada_ia", "claude") and r.get("executada") is not False:
            totais["consultas" if r.get("finalidade") == "plano" else "trabalho"] += 1
        elif tipo in ("analise_processo", "analise_noite") and r.get("resultado") == "ok":
            entregas[(str(r.get("unidade") or "?"), str(r.get("analise") or "?"))] += 1
        elif tipo == "inicio_pedido" and _numero(r.get("espera_s")):
            esperas.append(r["espera_s"])
        elif tipo == "consultas_ia" and r.get("etapa") == "previa":
            for k in ("candidatas", "novas", "liberadas", "poupadas", "reconsultas"):
                if _numero(r.get(k)):
                    totais[k] += r[k]
        elif tipo == "contexto_ia":
            g = contextos[str(r.get("roteiro") or "?")]
            g["preparos"] += 1
            for k in ("arquivos", "bytes", "outros_arquivos", "outros_bytes", "segundos"):
                if _numero(r.get(k)):
                    g[k] += r[k]
    return {**totais, "entregas_registradas": sum(entregas.values()),
            "entregas": [{"unidade": u, "leitura": a, "total": n} for (u, a), n in sorted(entregas.items())],
            "consultas_por_entrega": round(totais["consultas"] / sum(entregas.values()), 2) if entregas else None,
            "pedidos_medidos": len(esperas),
            "espera_ate_inicio_p95_s": sorted(esperas)[math.ceil(0.95 * len(esperas)) - 1] if esperas else None,
            "contextos": dict(contextos)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inicio", type=date.fromisoformat)
    parser.add_argument("fim", type=date.fromisoformat)
    parser.add_argument("--detalhar", action="store_true")
    parser.add_argument("--janelas", action="store_true")
    op = parser.parse_args()
    if op.inicio > op.fim:
        parser.error("A data inicial precisa ser anterior ou igual à final.")
    try:
        cobertura = {"historico": {}, "eventos": {}}
        chamadas = registros(BASE / "estado/gestao_ia_historico.jsonl", op.inicio, op.fim, cobertura["historico"])
        totais, grupos = comparar(chamadas, detalhar=op.detalhar, janelas=op.janelas)
        eventos = operacao(registros(BASE / "logs/eventos.jsonl", op.inicio, op.fim, cobertura["eventos"]))
    except OSError as erro:
        parser.error(f"Não consegui ler os registros locais ({erro.strerror}).")
    print(json.dumps({"intervalos_disponiveis": cobertura, "chamadas": totais, "consumo": grupos, "operacao": eventos},
                     indent=2, ensure_ascii=False))
    print("O registro rotativo pode conter só parte do período. Entregas são as marcadas como concluídas.")
    print("Os pontos percentuais somados medem as chamadas comparáveis, sem estimar o consumo total da conta.")
    print("Uma variação zero pode refletir o arredondamento do provedor.")


if __name__ == "__main__":
    main()
