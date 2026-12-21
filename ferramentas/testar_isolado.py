"""Executa unittest numa cópia temporária com usuário e Telegram fictícios.

Use somente para testes confiáveis do projeto. O bloqueio de conexões é
aplicado ao processo Python e não constitui isolamento de programas externos.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[1]


def arquivos():
    """Os mesmos arquivos que o Git considera, incluindo código novo ainda sem commit."""
    itens = subprocess.check_output(["git", "-C", str(BASE), "ls-files", "-z", "--cached",
                                     "--others", "--exclude-standard"])
    for nome in itens.split(b"\0"):
        if not nome:
            continue
        relativo = Path(os.fsdecode(nome))
        if relativo.is_absolute() or ".." in relativo.parts:
            raise ValueError("Caminho fora do repositório.")
        if relativo.parts[0] == "unidades" and len(relativo.parts) >= 3 and relativo.parts[2] == "medicoes":
            continue
        origem = BASE / relativo
        if origem.is_file() and origem.resolve() == origem:
            yield relativo


def executar(raiz, nomes, detalhes):
    app = raiz / "sei_coleta"
    for relativo in arquivos():
        destino = app / relativo
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BASE / relativo, destino)
    configuracao = raiz / ".config" / "sei_coleta"
    configuracao.mkdir(parents=True, mode=0o700)
    (configuracao / "telegram.json").write_text(json.dumps({"chat_id": 123456789, "token": "teste-isolado"}))
    usuario = Path.home()
    for chave in list(os.environ):
        if chave.startswith(("SEI_", "JASEI_")):
            os.environ.pop(chave)
    os.environ.update(HOME=str(raiz), TMPDIR=str(raiz), XDG_CONFIG_HOME=str(raiz / ".config"),
                      XDG_CACHE_HOME=str(raiz / ".cache"), PYTHONDONTWRITEBYTECODE="1")
    tempfile.tempdir = str(raiz)
    sys.dont_write_bytecode = True
    os.chdir(app)
    sys.path[:0] = [str(app), str(app / "tests")]

    def proteger(evento, args):
        if evento in ("socket.connect", "socket.getaddrinfo"):
            raise OSError("Os testes estão sem rede.")
        if evento == "open" and isinstance(args[0], (str, bytes)):
            alvo = os.fsdecode(args[0])
            if not alvo.startswith(str(usuario) + os.sep):
                return
            if (args[2] & (os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_RDWR)
                    or alvo.startswith((str(usuario / ".config") + os.sep, str(usuario / ".claude"),
                                        str(usuario / ".codex"), str(BASE) + os.sep))):
                raise PermissionError("Acesso à instalação em uso fora da cópia de testes.")
        if evento in ("os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.chmod", "os.truncate"):
            if any(isinstance(a, (str, bytes)) and os.fsdecode(a).startswith(str(usuario) + os.sep) for a in args[:2]):
                raise PermissionError("Gravação fora da cópia de testes.")

    sys.addaudithook(proteger)
    loader = unittest.defaultTestLoader
    testes = loader.loadTestsFromNames(nomes) if nomes else loader.discover("tests")
    print(f"{testes.countTestCases()} testes na cópia temporária.", flush=True)
    resultado = unittest.TextTestRunner(verbosity=2 if detalhes else 1).run(testes)
    return 0 if resultado.wasSuccessful() else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("testes", nargs="*", help="Módulos test_... ou métodos de teste")
    parser.add_argument("-v", "--detalhes", action="store_true")
    op = parser.parse_args()
    nomes = [n.removesuffix(".py").replace("/", ".").removeprefix("tests.") for n in op.testes]
    inicial = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="jasei-isolado-", dir="/tmp") as temporaria:
        try:
            return executar(Path(temporaria), nomes, op.detalhes)
        finally:
            os.chdir(inicial)


if __name__ == "__main__":
    sys.exit(main())
