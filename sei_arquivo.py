"""Publicação atômica de arquivos no mesmo sistema de arquivos do destino."""
from contextlib import contextmanager
import os
import stat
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
