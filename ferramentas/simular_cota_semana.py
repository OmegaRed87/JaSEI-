#!/usr/bin/env python3
"""Simula uma semana por conta. Escolha a versão da política com PYTHONPATH."""

import argparse
from datetime import datetime, timedelta

from jasei.ia import cotas


SEMANA = timedelta(days=7)
CONTAS = {
    **{conta: (4, 1, 5) for conta in ("codex", "codex2", "codex3", "codex4", "codex5")},
    "codex6": (1, 17, 35),
    "agy": (6, 3, 35),
    "agy2": (6, 4, 24),
    "conta1": (6, 20, 0),
    "conta2": (4, 17, 0),
    "conta3": (0, 4, 0),
}


def simular(conta, args):
    passo = timedelta(minutes=args.passo)
    janela_duracao = timedelta(hours=args.janela_h)
    inicio = args.inicio
    agora = inicio - SEMANA * args.aquecimento
    dia, hora, minuto = CONTAS[conta]
    segunda = agora.replace(hour=0, minute=0) - timedelta(days=agora.weekday())
    semana_vira = segunda + timedelta(days=dia, hours=hora, minutes=minuto)
    if semana_vira <= agora:
        semana_vira += SEMANA
    janela_vira = None
    janela = semana = horas_sem_caber = 0.0
    noites, sobras, folgas_manha = [], [], []
    horas_passo = args.passo / 60
    taxa = args.humano_codex if conta.startswith("codex") else args.humano_claude_gemini
    consumo_humano = taxa * horas_passo

    while agora < inicio + SEMANA:
        if semana_vira <= agora:
            if agora >= inicio:
                sobras.append(1 - semana)
            semana_vira += SEMANA
            semana = 0.0
        if janela_vira is not None and janela_vira <= agora:
            janela = 0.0
            janela_vira = None

        if agora >= inicio:
            if agora.hour == 6 and agora.minute == 0:
                noites.append(semana)
            if agora.hour == 8 and agora.minute == 0:
                folgas_manha.append(1 - janela)

        noite = agora.hour >= 22 or agora.hour < 6
        expediente = agora.weekday() < 5 and 8 <= agora.hour < 18
        for interativo in (True, False) if expediente else (False,):
            leitura = {"conta": conta, "valida": True, "janela": janela, "semana": semana,
                       "janela_vira": janela_vira or agora + janela_duracao, "semana_vira": semana_vira}
            tetos = cotas.tetos(leitura, agora, noite=noite, interativo=interativo,
                                margem=args.margem_humana_dia if interativo else 0.0,
                                queima_diurna=not (noite or interativo))
            disponivel = min(min(tetos["janela"], cotas.LIMITE_REAL) - janela,
                             (min(tetos["semana"], cotas.LIMITE_REAL) - semana) * args.razao)
            if interativo and agora >= inicio and disponivel + 1e-12 < args.pedido:
                horas_sem_caber += horas_passo
            gasto = max(0.0, min(disponivel, consumo_humano) if interativo else disponivel)
            if gasto > 1e-12:
                janela_vira = leitura["janela_vira"]
                janela += gasto
                semana += gasto / args.razao
        agora += passo

    return noites, sobras, min(folgas_manha), horas_sem_caber


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inicio", type=datetime.fromisoformat, default=datetime(2026, 12, 7),
                        help="início às 00:00, no horário local (padrão 2026-12-07)")
    parser.add_argument("--passo", type=int, default=15, help="minutos por passo, divisor de 60")
    parser.add_argument("--janela-h", type=float, default=5, help="duração de uma janela em horas")
    parser.add_argument("--aquecimento", type=int, default=1, help="semanas simuladas antes de medir")
    parser.add_argument("--razao", type=float, default=12, help="fração semanal = fração da janela ÷ razão")
    parser.add_argument("--humano-claude-gemini", type=float, default=0.015, help="fração da janela por hora")
    parser.add_argument("--humano-codex", type=float, default=0.005, help="fração da janela por hora")
    parser.add_argument("--pedido", type=float, default=0.05, help="fração da janela para testar se um pedido cabe")
    parser.add_argument("--margem-humana-dia", type=float, default=0.10,
                        help="argumento histórico de tetos para pedido diurno")
    parser.add_argument("--contas", nargs="+", choices=CONTAS, default=list(CONTAS))
    args = parser.parse_args()
    if (args.inicio != args.inicio.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
            or args.passo <= 0 or 60 % args.passo or args.janela_h <= 0 or args.razao <= 0
            or args.aquecimento < 0 or not all(0 <= v <= 1 for v in
                                               (args.pedido, args.humano_codex, args.humano_claude_gemini,
                                                args.margem_humana_dia))):
        parser.error("informe início local à meia-noite e parâmetros positivos ou frações válidas")

    print(f"{args.inicio:%d/%m/%Y} a {(args.inicio + SEMANA):%d/%m/%Y} (fim exclusivo) · "
          f"passo {args.passo} min · aquecimento {args.aquecimento} sem · pedido {args.pedido:.1%} da janela")
    dias = "seg ter qua qui sex sáb dom".split()
    datas = [args.inicio + timedelta(days=d) for d in range(7)]
    print("Conta    " + " ".join(f"{dias[d.weekday()]} {d:%d/%m}" for d in datas)
          + " | Sobra   Folga 08h  Humano sem caber")
    for conta in args.contas:
        noites, sobras, folga, horas = simular(conta, args)
        fim_noites = " ".join(f"{uso:9.1%}" for uso in noites)
        sobra = ", ".join(f"{valor:.1%}" for valor in sobras) or "—"
        print(f"{conta:8} {fim_noites} | {sobra:>6}   {folga:>8.1%}   {horas:6.2f} h")


if __name__ == "__main__":
    main()
