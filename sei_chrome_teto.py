#!/usr/bin/env python3
"""Teto da aba do SEI (Chrome da automação, porta 9222). Roda a cada 5 min (sei-chrome-teto.timer).

Se o processo de página (renderer) do Chrome do SEI passar do teto, o vigia encerra esse processo e recarrega a aba
(Page.reload). A sessão do SEI continua logada. Dois tetos:
  - memória acima de TETO_MB (a aba degradada de 17/11/2026 tinha ~550 MB; recém-aberta, ~180 MB);
  - CPU acima de TETO_CPU % com o navegador parado, em CHECAGENS_CPU checagens seguidas (aba girando sozinha).
Só age com o navegador livre: segura a trava .sei_caixa.lock durante a troca, então nenhuma coleta, preparo de
documento ou leitura do plano começa no meio. Encerrar a aba com uma coleta rodando estragou 8 processos em
17/11/2026. Usa só a biblioteca padrão e o node (que tem WebSocket) para o Page.reload.
"""
from sei_arquivo import gravar_atomico
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
TETO_MB = 450
TETO_CPU = 50            # % de um núcleo, medido em AMOSTRA_S segundos
CHECAGENS_CPU = 2
AMOSTRA_S = 5
PORTA = 9222
ARQ_ESTADO = BASE / "estado" / "_chrome_teto.json"
HZ = os.sysconf("SC_CLK_TCK")


def _ler(pid, arq):
    try:
        return Path(f"/proc/{pid}/{arq}").read_bytes()
    except OSError:
        return b""


def processos():
    """{pid: (ppid, linha de comando)}. O Chromium reescreve a dele como um texto só, separado por espaços."""
    r = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            stat = _ler(d, "stat").decode(errors="replace")
            if stat:
                r[int(d)] = (int(stat.rsplit(")", 1)[1].split()[1]), _ler(d, "cmdline").decode(errors="replace").replace("\0", " "))
    return r


def renderers_do_sei(procs):
    """Renderers (abas) do Chrome com --remote-debugging-port=9222; ignora os da interface do próprio Chrome."""
    nav = {p for p, (_, a) in procs.items() if f"--remote-debugging-port={PORTA}" in a and "--type=" not in a}

    def descende(p):
        for _ in range(10):
            if p in nav:
                return True
            p = procs.get(p, (0,))[0]
            if p <= 1:
                return False
        return False

    return [p for p, (_, a) in procs.items() if "--type=renderer" in a and "--top-chrome-webui" not in a
            and "--extension-process" not in a and descende(p)]


def cpu_ticks(pid):
    s = _ler(pid, "stat").decode(errors="replace")
    if not s:
        return None
    campos = s.rsplit(")", 1)[1].split()
    return int(campos[11]) + int(campos[12])       # utime + stime


def rss_mb(pid):
    for linha in _ler(pid, "status").decode(errors="replace").splitlines():
        if linha.startswith("VmRSS:"):
            return int(linha.split()[1]) // 1024
    return 0


def medir(pids):
    antes = {p: cpu_ticks(p) for p in pids}
    time.sleep(AMOSTRA_S)
    r = {}
    for p in pids:
        depois = cpu_ticks(p)
        if antes[p] is not None and depois is not None:
            r[p] = {"mb": rss_mb(p), "cpu": round((depois - antes[p]) / HZ / AMOSTRA_S * 100)}
    return r


def decidir(medidas, seguidas):
    """Quais renderers passaram do teto. seguidas = {pid: checagens seguidas acima do teto de CPU}; é atualizado."""
    estourados, novas = {}, {}
    for p, m in medidas.items():
        if m["cpu"] > TETO_CPU:
            novas[p] = seguidas.get(p, 0) + 1
        if m["mb"] > TETO_MB:
            estourados[p] = f"memória {m['mb']} MB (teto {TETO_MB})"
        elif novas.get(p, 0) >= CHECAGENS_CPU:
            estourados[p] = f"CPU {m['cpu']}% com o navegador parado, {novas[p]} checagens seguidas (teto {TETO_CPU}%)"
    seguidas.clear()
    seguidas.update(novas)
    return estourados


def recarregar_abas_do_sei():
    alvos = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORTA}/json/list", timeout=5).read())
    ok = 0
    for t in alvos:
        # recarregar o editor trava a aba e pendura todo connect_over_cdp (20/11/2026: robô cego por 10 h)
        if t.get("type") == "page" and "sei.goiania.go.gov.br" in t.get("url", "") and "acao=editor_" not in t["url"]:
            r = subprocess.run(["node", "-e", """const w=new WebSocket(process.argv[1]);
w.onopen=()=>w.send(JSON.stringify({id:1,method:'Page.reload'}));
w.onmessage=m=>{process.exit(String(m.data).includes('"id":1')?0:1)};setTimeout(()=>process.exit(2),20000)""",
                                t["webSocketDebuggerUrl"]], capture_output=True, timeout=30)
            ok += r.returncode == 0
    return ok


def evento(**campos):
    try:
        with open(BASE / "logs" / "eventos.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": datetime.now().isoformat(timespec="seconds"), "tipo": "chrome_teto", **campos},
                               ensure_ascii=False) + "\n")
    except OSError:
        pass


def main():
    pids = renderers_do_sei(processos())
    if not pids:
        return 0
    with open(BASE / ".sei_caixa.lock", "a") as trava:
        try:
            fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0                                 # navegador em uso: CPU alta é trabalho, não trava
        try:
            seguidas = {int(k): v for k, v in json.loads(ARQ_ESTADO.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError):
            seguidas = {}
        medidas = medir(pids)
        estourados = decidir(medidas, seguidas)
        gravar_atomico(ARQ_ESTADO, json.dumps(seguidas))
        if not estourados:
            return 0
        for p in estourados:
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass
        time.sleep(3)
        try:
            recarregadas = recarregar_abas_do_sei()
        except Exception as e:
            recarregadas = f"falhou: {e}"
        time.sleep(10)                               # a aba termina de carregar antes de soltar a trava
        motivos = "; ".join(estourados.values())
        print(f"Aba do SEI reiniciada: {motivos}. Abas recarregadas: {recarregadas}.", flush=True)
        evento(motivo=motivos, medidas={str(p): m for p, m in medidas.items()}, recarregadas=recarregadas)
    return 0


if __name__ == "__main__":
    sys.exit(main())
