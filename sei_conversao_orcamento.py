"""Conversão de planilhas do orçamento, com perfil e processo descartáveis por arquivo."""
from pathlib import Path
import os
import sys
import tempfile
import time
import zlib
from zipfile import BadZipFile, ZipFile


def _validar(arquivo):
    if not arquivo.is_file() or arquivo.is_symlink():
        return False
    try:
        if arquivo.suffix.lower() == ".pdf":
            with arquivo.open("rb") as f:
                if f.read(5) != b"%PDF-":
                    return False
                f.seek(max(0, arquivo.stat().st_size - 1024))
                return f.read().rstrip().endswith(b"%%EOF")
        with ZipFile(arquivo) as pacote:
            return ({"[Content_Types].xml", "xl/workbook.xml"} <= set(pacote.namelist())
                    and pacote.testzip() is None)
    except (OSError, BadZipFile, RuntimeError, EOFError, zlib.error):
        return False


def converter_xlsx(entrada, pasta, *, executar=None, timeout=600):
    return _converter(entrada, Path(pasta) / (Path(entrada).stem + ".xlsx"), executar, timeout)


def exportar_pdf(entrada, destino, *, executar=None, timeout=1800):
    destino = Path(destino)
    if destino.suffix.lower() != ".pdf":
        raise ValueError("O destino da exportação precisa ter extensão .pdf.")
    destino.parent.mkdir(parents=True, exist_ok=True)
    return _converter(entrada, destino, executar, timeout)


def _converter(entrada, destino, executar, timeout):
    """Nunca confia em arquivo de uma tentativa anterior nem em saída parcial do conversor."""
    if executar is None:
        from sei_arquivo import rodar_em_grupo as executar
    entrada = Path(entrada).resolve(strict=True)
    formato = destino.suffix[1:].lower()
    if destino.resolve() == entrada:
        raise ValueError("A planilha de entrada precisa ficar fora do destino da conversão.")
    with tempfile.TemporaryDirectory(dir=destino.parent, prefix=".calc-") as tmp:
        trabalho = Path(tmp).resolve()
        perfil = (trabalho / "perfil").as_uri()
        novo = trabalho / (entrada.stem + "." + formato)
        inicio = time.monotonic()
        try:
            proc = executar(["nice", "-n", "19", "soffice", f"-env:UserInstallation={perfil}",
                             "--headless", "--convert-to", formato, "--outdir", str(trabalho), str(entrada)],
                            capture_output=True, timeout=timeout)
            codigo = proc.returncode
        except FileNotFoundError:
            codigo = 127
        # Em ambientes sem comunicação local o soffice pode falhar antes de abrir o arquivo.
        # A biblioteca do Calc roda em outro processo. Não tente aproveitar uma conversão parcial.
        restante = timeout - (time.monotonic() - inicio)
        if codigo in (1, 127) and not novo.exists() and restante > 0 and _biblioteca():
            proc = executar(["nice", "-n", "19", sys.executable, "-I", str(Path(__file__).resolve()),
                             str(entrada), str(novo)], capture_output=True, timeout=restante)
            codigo = proc.returncode
        if codigo or not _validar(novo):
            raise RuntimeError(f"O LibreOffice não gerou o {formato.upper()} de {entrada.name} (saída {codigo}). "
                               "Confira o LibreOffice e a pasta temporária no ambiente do serviço.")
        novo.replace(destino)
    return destino


def _biblioteca():
    for pasta in ("/usr/lib/libreoffice/program", "/usr/lib64/libreoffice/program"):
        for nome in ("libmergedlo.so", "libsofficeapp.so"):
            caminho = Path(pasta) / nome
            if caminho.is_file():
                return caminho
    return None


def _converter_local(entrada, saida):
    """Somente no subprocesso. Prefixos da API estável de LibreOfficeKit.h."""
    import ctypes as c

    biblioteca = _biblioteca()
    if not biblioteca:
        raise RuntimeError("LibreOfficeKit indisponível.")
    ponteiro, texto = c.c_void_p, c.c_char_p
    destruir = c.CFUNCTYPE(None, ponteiro)

    class Aplicativo(c.Structure):
        _fields_ = [("tamanho", c.c_size_t), ("destruir", destruir),
                    ("abrir", c.CFUNCTYPE(ponteiro, ponteiro, texto))]

    class Planilha(c.Structure):
        _fields_ = [("tamanho", c.c_size_t), ("destruir", destruir),
                    ("salvar", c.CFUNCTYPE(c.c_int, ponteiro, texto, texto, texto))]

    def interface(objeto, classe):
        if not objeto:
            raise RuntimeError("O LibreOfficeKit não conseguiu inicializar ou abrir o arquivo.")
        metodos = c.cast(objeto, c.POINTER(c.POINTER(classe)))[0].contents
        if metodos.tamanho < c.sizeof(classe):
            raise RuntimeError("Versão do LibreOfficeKit incompatível.")
        return metodos

    lib = c.CDLL(str(biblioteca), mode=c.RTLD_GLOBAL)
    iniciar = lib.libreofficekit_hook_2
    iniciar.argtypes = [texto, texto]
    iniciar.restype = ponteiro
    perfil = (saida.parent / "perfil-kit").as_uri().encode()
    office = iniciar(os.fsencode(biblioteca.parent), perfil)
    app = interface(office, Aplicativo)
    try:
        doc = app.abrir(office, entrada.as_uri().encode())
        planilha = interface(doc, Planilha)
        try:
            formato = {".pdf": b"pdf", ".xlsx": b"xlsx"}[saida.suffix.lower()]
            if not planilha.salvar(doc, saida.as_uri().encode(), formato, None):
                raise RuntimeError("O LibreOfficeKit não salvou o arquivo.")
        finally:
            planilha.destruir(doc)
    finally:
        app.destruir(office)


if __name__ == "__main__":
    _converter_local(Path(sys.argv[1]), Path(sys.argv[2]))
    # O documento e o aplicativo já foram fechados no finally. Em alguns XLS,
    # o LibreOfficeKit no ARM tenta liberar LocaleDataWrapper outra vez no
    # atexit da libc. Encerre só este processo descartável depois do sucesso.
    # O processo pai ainda valida o arquivo inteiro antes de publicá-lo.
    os._exit(0)
