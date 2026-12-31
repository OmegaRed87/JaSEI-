"""Reinicia o Já SEI! sem cortar análise (24/12/2026, dono).

    python ferramentas/reiniciar.py [--instalar BRANCH] [--max 60] [--retomar-rotina]

Liga a trava: o robô termina as análises em andamento e não começa outra automática. Os pedidos das pessoas
continuam e também são esperados. Com tudo parado, instala o branch (se pedido) e reinicia o serviço.
Se o prazo acabar antes, solta a trava e não reinicia."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
LIVRES = 3                               # retratos seguidos sem trabalho: dá tempo de gravar a última análise


def esperar(retrato, limite, dormir=time.sleep, agora=time.time):
    """True quando LIVRES retratos novos seguidos não têm chamada de IA, minuta nem pedido de pessoa."""
    livres, visto, mostrado = 0, retrato.stat().st_mtime_ns if retrato.exists() else None, None
    while agora() < limite:
        dormir(2)
        try:
            marca = retrato.stat().st_mtime_ns
            if marca == visto:
                continue
            dados = json.loads(retrato.read_text(encoding="utf-8"))
            chamadas, pedidos = dados["chamadas_ia"], dados["pedidos"]
        except (OSError, ValueError):
            continue
        visto = marca
        if (chamadas, pedidos) != mostrado:
            mostrado = chamadas, pedidos
            print(f"{time.strftime('%H:%M:%S')} análises terminando: {chamadas}; pedido de pessoa: {'sim' if pedidos else 'não'}",
                  flush=True)
        livres = 0 if chamadas or pedidos or dados.get("minutas") else livres + 1
        if livres >= LIVRES:
            return True
    return False


def main():
    opcoes = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    opcoes.add_argument("--instalar", metavar="BRANCH")
    opcoes.add_argument("--max", type=int, default=60, help="minutos de espera")
    opcoes.add_argument("--retomar-rotina", action="store_true", help="continua a rotina da noite que parou antes do fim")
    opcoes = opcoes.parse_args()
    trava = RAIZ / "estado" / "_reinicio.json"
    limite = time.time() + opcoes.max * 60
    feito = False
    try:
        # folga: a trava ainda vale na partida, que assim sabe que o reinício foi combinado
        trava.write_text(json.dumps({"ate": limite + 300, "retomar_rotina": opcoes.retomar_rotina}), encoding="utf-8")
        if not esperar(RAIZ / "estado" / "_execucao.json", limite):
            print("O prazo acabou com trabalho em andamento. Soltei a trava e não reiniciei.")
            return 1
        if opcoes.instalar:
            subprocess.run(["git", "merge", "--ff-only", opcoes.instalar], cwd=RAIZ, check=True)
        subprocess.run(["systemctl", "--user", "restart", "sei-bot"], check=True)
        feito = True
        print(f"{time.strftime('%H:%M:%S')} reiniciado na versão {(RAIZ / 'VERSAO.txt').read_text().strip()}")
        return 0
    finally:
        if not feito:
            trava.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
