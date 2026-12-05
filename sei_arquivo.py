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
