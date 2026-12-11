"""Publicação atômica de arquivos no mesmo sistema de arquivos do destino."""
from contextlib import contextmanager
import os
import signal
import stat
import subprocess
from pathlib import Path
from threading import get_ident
from uuid import uuid4


@contextmanager
def trava_arquivo_analise(numero):
    import fcntl

    import sei_unidades
    from sei_texto import so_digitos

    chave = so_digitos(numero)
    if not chave:
        raise ValueError("Número de processo inválido.")
    pasta = sei_unidades.estado("_travas_analise")
    pasta.mkdir(parents=True, exist_ok=True)
    with (pasta / f"{chave}.lock").open("ab") as arquivo:
        fcntl.flock(arquivo, fcntl.LOCK_EX)
        yield


@contextmanager
def caminho_atomico(destino, modo=None):
    destino = Path(destino)
    temporario = destino.with_name(f".{destino.stem}-{get_ident()}-{uuid4().hex}.tmp{destino.suffix}")
    try:
        modo_existente = stat.S_IMODE(destino.stat().st_mode)
    except FileNotFoundError:
        modo_existente = None
    permissao = modo if modo is not None else modo_existente
    fd = os.open(temporario, os.O_WRONLY | os.O_CREAT | os.O_EXCL, permissao if permissao is not None else 0o666)
    os.close(fd)
    try:
        yield temporario
        if permissao is not None:
            temporario.chmod(permissao)
        os.replace(temporario, destino)
    finally:
        temporario.unlink(missing_ok=True)


def gravar_atomico(destino, conteudo, modo=None):
    with caminho_atomico(destino, modo) as temporario:
        if isinstance(conteudo, (bytes, bytearray)):
            temporario.write_bytes(conteudo)
        else:
            temporario.write_text(conteudo, encoding="utf-8")


def rodar_em_grupo(cmd, timeout, *, capture_output=False, check=False, input=None, **kw):
    """Executa como subprocess.run, em uma sessão própria."""
    if input is not None:
        if kw.get("stdin") is not None:
            raise ValueError("stdin e input são mutuamente exclusivos")
        kw["stdin"] = subprocess.PIPE
    if capture_output:
        if kw.get("stdout") is not None or kw.get("stderr") is not None:
            raise ValueError("capture_output não pode ser usado com stdout ou stderr")
        kw["stdout"] = kw["stderr"] = subprocess.PIPE
    with subprocess.Popen(cmd, start_new_session=True, **kw) as p:
        try:
            stdout, stderr = p.communicate(input, timeout=timeout)
        except subprocess.TimeoutExpired:
            # 2026-12-05.8 (dono): mata também os descendentes no tempo esgotado.
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait()
            raise
        resultado = subprocess.CompletedProcess(p.args, p.returncode, stdout, stderr)
        if check:
            resultado.check_returncode()
        return resultado


# 2026-12-06.8 (dono): mede limpezas também nos scripts que não carregam o Telegram.
def registrar_limpeza(motivo, bytes_apagados, itens, *, logs):
    import fcntl
    import json
    import sys
    from datetime import datetime

    import sei_unidades

    if "unittest" in sys.modules and not os.environ.get("SEI_EVENTOS_REAIS"):
        import tempfile
        logs = Path(tempfile.gettempdir()) / "sei_bot_testes_logs"
    try:
        logs.mkdir(parents=True, exist_ok=True)
        linha = json.dumps({"t": datetime.now().isoformat(timespec="seconds"), "tipo": "limpeza",
                            "unidade": sei_unidades.ativa(), "motivo": motivo,
                            "bytes": bytes_apagados, "itens": itens}, ensure_ascii=False)
        with (logs / "eventos.lock").open("a") as trava:
            fcntl.flock(trava, fcntl.LOCK_EX)
            with (logs / "eventos.jsonl").open("a", encoding="utf-8") as f:
                f.write(linha + "\n")
    except OSError:
        pass


def apagar(caminho, motivo, *, logs, diretorio=False, ignore_errors=False, missing_ok=False):
    import shutil
    from collections import Counter

    caminho = Path(caminho)
    blocos, links = {}, Counter()
    itens = 0
    medicao_ok = True

    def medir(p):
        nonlocal itens, medicao_ok
        try:
            info = p.lstat()
        except OSError:
            medicao_ok = False
            return
        itens += 1
        if stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
            chave = info.st_dev, info.st_ino
            links[chave] += 1
            blocos[chave] = info.st_size, info.st_nlink

    medir(caminho)
    if diretorio and caminho.is_dir() and not caminho.is_symlink():
        def erro_medicao(_):
            nonlocal medicao_ok
            medicao_ok = False

        for pasta, subpastas, arquivos in os.walk(caminho, onerror=erro_medicao):
            for nome in (*subpastas, *arquivos):
                medir(Path(pasta) / nome)
    if diretorio:
        shutil.rmtree(caminho, ignore_errors=ignore_errors)
    else:
        caminho.unlink(missing_ok=missing_ok)
    if itens and medicao_ok and not os.path.lexists(caminho):
        tamanho = sum(n for chave, (n, total) in blocos.items() if links[chave] == total)
        registrar_limpeza(motivo, tamanho, itens, logs=logs)
