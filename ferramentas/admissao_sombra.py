#!/usr/bin/env python3
"""Resume decisões de admissão registradas pelo robô em modo sombra."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

ARQUIVO = Path.home() / "sei_coleta" / "estado" / "_admissao_sombra.jsonl"


def relatorio(arquivo=ARQUIVO, dias=7, agora=None):
    agora = agora or datetime.now()
    inicio = agora - timedelta(days=dias)
    tipos = defaultdict(Counter)
    origens = Counter()
    contas_robo, contas_regra = Counter(), Counter()
    repetidas = Counter()
    total = concordam = erros = invalidas = 0
    try:
        linhas = Path(arquivo).open(encoding="utf-8")
    except FileNotFoundError:
        linhas = ()
    try:
        for linha in linhas:
            try:
                dado = json.loads(linha)
                quando = datetime.fromisoformat(dado["t"])
                if not inicio <= quando <= agora:
                    continue
                if "erro" in dado:
                    erros += 1
                    continue
                robo, regra, tipo = dado["robo"], dado["regra"], dado["tipo"]
                atual, sombra = robo["admite"], regra["admite"]
                if type(atual) is not bool or type(sombra) is not bool or not isinstance(tipo, str):
                    raise ValueError("decisão inválida")
                conta_robo, conta_regra = robo.get("conta"), regra.get("conta")
                origem = dado.get("origem", "desconhecida")
                if any(c is not None and not isinstance(c, str) for c in (conta_robo, conta_regra, origem)):
                    raise ValueError("identificador inválido")
            except (KeyError, ValueError, TypeError, AttributeError):
                invalidas += 1
                continue
            total += 1
            concordam += atual == sombra
            origens[origem] += 1
            tipos[tipo]["decisoes"] += 1
            if atual != sombra:
                tipos[tipo]["so_regra" if sombra else "so_robo"] += 1
            if atual and conta_robo:
                contas_robo[conta_robo] += 1
            if sombra and conta_regra:
                contas_regra[conta_regra] += 1
            if dado.get("sem_vaga_repetida"):
                repetidas[tipo] += 1
    finally:
        if linhas:
            linhas.close()
    por_tipo = {tipo: {"decisoes": c["decisoes"], "so_regra": c["so_regra"], "so_robo": c["so_robo"]}
                for tipo, c in tipos.items()}
    return {"dias": dias, "decisoes": total, "concordancia_pct": round(100 * concordam / total, 2) if total else None,
            "divergencias_por_tipo": por_tipo, "decisoes_por_origem": origens,
            "contas_robo": contas_robo, "contas_regra": contas_regra,
            "sem_vaga_repetida": {"total": sum(repetidas.values()), "por_tipo": repetidas},
            "erros_sombra": erros, "linhas_invalidas": invalidas}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="comando", required=True)
    comando = sub.add_parser("relatorio", help="Resume o diário de decisões")
    comando.add_argument("--dias", type=int, default=7)
    comando.add_argument("--arquivo", type=Path, default=ARQUIVO, help="Diário JSONL a ler")
    args = parser.parse_args()
    if args.dias < 1:
        parser.error("--dias deve ser positivo")
    print(json.dumps(relatorio(args.arquivo, args.dias), ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
