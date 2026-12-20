"""Indicadores locais de chamadas à IA. Usa apenas a biblioteca padrão.

Exemplo de execução na raiz do Já SEI!
    python3 -I -B docs/reproducoes_2026-12-19/metricas.py 2026-12-15 2026-12-18

Os dois dias estão incluídos. Só imprime agregados. O arquivo de eventos gira
por tamanho, portanto a janela disponível pode não cobrir o período solicitado.
"""
import argparse
import json
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median


def carregar(arquivo, inicio, fim):
    chamadas, esperas = [], []
    ignoradas = 0
    minimo = maximo = None
    with arquivo.open(encoding="utf-8", errors="replace") as registros:
        for linha in registros:
            try:
                reg = json.loads(linha)
                instante = datetime.fromisoformat(reg["t"])
                tipo = reg["tipo"]
            except (ValueError, KeyError, TypeError):
                ignoradas += 1
                continue
            if minimo is None or instante < minimo:
                minimo = instante
            if maximo is None or instante > maximo:
                maximo = instante
            if not inicio <= instante.date() <= fim:
                continue
            if tipo in ("chamada_ia", "claude") and reg.get("executada") is not False:
                chamadas.append((instante, reg.get("conta"), reg.get("finalidade") == "plano",
                                 reg.get("segundos"), reg.get("codigo"), reg.get("tk_entrada")))
            if tipo == "analise_processo" and reg.get("analise") == "aprofundada" and reg.get("resultado") == "espera":
                esperas.append((reg.get("unidade"), reg.get("processo")))
    return sorted(chamadas, key=lambda r: r[0]), esperas, minimo, maximo, ignoradas


def contagem(valor):
    return f"{valor:,}".replace(",", ".")


def repetir(chamadas, limite, *, simular=False):
    """No cenário, a referência passa a ser a última consulta mantida com sucesso.

    Trata como sinal de trabalho apenas o registro do próprio bot na mesma conta.
    Não conhece mudanças de cota, uso externo, viradas nem consultas manuais.
    """
    ultima = {}
    repetidas = 0
    for instante, conta, plano, _, codigo, _ in chamadas:
        if not conta:
            continue
        if not plano:
            ultima.pop(conta, None)
            continue
        if conta in ultima and (instante - ultima[conta]).total_seconds() < limite:
            repetidas += 1
            if simular:
                continue
        if not simular or codigo == 0:
            ultima[conta] = instante
    return repetidas


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inicio", type=date.fromisoformat, help="Primeiro dia em AAAA-MM-DD")
    parser.add_argument("fim", type=date.fromisoformat, help="Último dia em AAAA-MM-DD")
    parser.add_argument("--arquivo", type=Path, default=Path(__file__).resolve().parents[2] / "logs/eventos.jsonl")
    args = parser.parse_args()
    if args.inicio > args.fim:
        parser.error("O primeiro dia deve anteceder ou coincidir com o último.")
    dados, esperas, primeiro, ultimo, ignoradas = carregar(args.arquivo, args.inicio, args.fim)
    if primeiro is None:
        parser.error("Nenhum registro legível.")
    print(f"Registros entre {primeiro:%d/%m/%Y %Hh%M} e {ultimo:%d/%m/%Y %Hh%M}. Linhas ignoradas {ignoradas}.")
    print(f"Recorte de {args.inicio:%d/%m/%Y} a {args.fim:%d/%m/%Y} inclusive.")
    if primeiro.date() >= args.inicio or ultimo.date() < args.fim + timedelta(days=1):
        print("Atenção, o arquivo pode cobrir só parte do recorte.")
    if not dados:
        print("Sem chamadas registradas no recorte.")
        return
    dias = Counter((r[0].date(), r[2]) for r in dados)
    print("Dia         Consultas     Trabalho")
    for d in sorted({r[0].date() for r in dados}):
        print(f"{d:%d/%m/%Y} {contagem(dias[d, True]):>10} {contagem(dias[d, False]):>12}")
    sondas = sum(r[2] for r in dados)
    parcela = f"{100 * sondas / len(dados):.1f}".replace(".", ",")
    print(f"Consultas de plano representam {parcela}% das {contagem(len(dados))} chamadas.")
    for grupo, nome in ((True, "Consultas"), (False, "Trabalho")):
        parte = [r for r in dados if r[2] == grupo]
        tempos = [r[3] for r in parte if isinstance(r[3], (float, int))]
        entradas = [r[5] for r in parte if isinstance(r[5], (float, int))]
        print(nome, contagem(len(parte)))
        if tempos:
            print("  Duração mediana em segundos", median(tempos))
            print("  Soma em segundos com sobreposições", contagem(sum(tempos)))
        print("  Tokens de entrada registrados", contagem(sum(entradas)), "em", contagem(len(entradas)), "chamadas")
    print("Consultas com código de saída diferente de zero", sum(r[2] and r[4] not in (None, 0) for r in dados))
    print("Esperas por análise aprofundada", contagem(len(esperas)), "em", len(set(esperas)), "pares de unidade e processo")
    print("Consultas repetidas em menos de 5 min sem trabalho intermediário na conta", contagem(repetir(dados, 300)))
    print("Simulação de intervalo mínimo a partir da última consulta mantida com sucesso.")
    print("Supõe demanda fixa e ignora viradas e uso externo. Serve apenas para dimensionar um teste.")
    for minutos in (2, 5, 10, 15):
        omitidas = repetir(dados, minutos * 60, simular=True)
        print(f"  {minutos:2d} min  {contagem(omitidas)} consultas omitidas e {contagem(sondas - omitidas)} mantidas")


if __name__ == "__main__":
    main()
