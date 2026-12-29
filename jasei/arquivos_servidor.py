"""Arquivos internos enviados pelo administrador para instruir uma resposta."""
import re
import tempfile
import threading
import time
from pathlib import Path

import sei_resumo as R
import sei_unidades as U
from sei_arquivo import gravar_atomico
from sei_historia import visivel
from sei_visibilidade import filtro_restritos
from jasei import nucleo as N

FORMATOS = ("pdf", "docx", "xlsx", "txt", "jpg", "png", "dwg")
_TRAVA = threading.Lock()


def _estado(digitos):
    if not re.fullmatch(r"[0-9]{13,17}", digitos):
        raise ValueError("Número de processo inválido.")
    raiz = U.estado("arquivos_servidor")
    pasta = raiz / digitos
    if raiz.parent.is_symlink() or raiz.is_symlink() or pasta.is_symlink():
        raise ValueError("Pasta de arquivos inválida.")
    return pasta


def arquivos(pasta):
    digitos = R.so_digitos(pasta.name)
    local = pasta / "arquivos_servidor"
    if pasta.is_symlink() or local.is_symlink():
        raise ValueError("Pasta de arquivos inválida.")
    fontes = [local]
    if 13 <= len(digitos) <= 17:
        fontes.append(_estado(digitos))
    encontrados = {}
    for origem in fontes:
        if origem.is_dir():
            for arq in origem.iterdir():
                if arq.is_symlink() or arq.is_dir():
                    raise ValueError("Arquivo fora do processo.")
                if arq.is_file() and not arq.name.startswith(".") and arq.suffix.lower()[1:] in FORMATOS:
                    encontrados[arq.name] = arq
    return encontrados


def preparar(pasta):
    """A análise geral lê a pasta do dia, que pode ter mudado desde o envio."""
    destino = pasta / "arquivos_servidor"
    with _TRAVA:
        fontes = arquivos(pasta)
        if not fontes:
            return False
        pode_ver = filtro_restritos(pasta.name)
        for nome, arq in list(fontes.items()):
            texto = arq.read_text(encoding="utf-8-sig", errors="replace") if arq.suffix.lower() == ".txt" else ""
            if not visivel(nome + "\n" + texto, pode_ver):       # o processo citado virou restrito depois do envio
                for fora in [n for n in fontes if Path(n).stem == arq.stem]:
                    fontes.pop(fora)
                    (destino / fora).unlink(missing_ok=True)
        if not fontes:
            return False
        destino.mkdir(exist_ok=True, mode=0o700)
        for nome, origem in fontes.items():
            if not origem.exists():
                continue
            alvo = destino / nome
            if not alvo.exists():
                alvo.hardlink_to(origem)
            elif not alvo.samefile(origem) and alvo.read_bytes() != origem.read_bytes():
                gravar_atomico(alvo, origem.read_bytes(), modo=0o600)
    return True


def _extrair(arq, dados):
    import sei_caixa as C

    fmt = arq.suffix[1:]
    if fmt == "pdf":
        return C.pdf_para_texto(dados)
    if fmt == "dwg":
        import sei_dwg
        sei_dwg.ler_um(arq, arq, arq.name)
        return arq.with_suffix(".txt").read_text(encoding="utf-8")
    return C.texto_de_escritorio(dados, fmt)


def guardar(digitos, nome, dados):
    from jasei import processo_novo as PN

    fmt = Path(nome).suffix.lower()[1:]
    if fmt not in FORMATOS or not 0 < len(dados) <= PN.LIMITE_TELEGRAM_MB * 1048576:
        raise ValueError("Formato ou tamanho inválido.")
    estado = _estado(digitos)
    pasta = R.achar_pasta(digitos)
    if (not pasta or pasta.is_symlink() or R.so_digitos(pasta.name) != digitos
            or R.so_digitos(R.ler_json(pasta / "dados.json").get("numero", "")) != digitos):
        raise ValueError("Coleta indisponível.")
    base = re.sub(r"[^\w -]", "_", Path(nome.replace("\\", "/")).stem).strip(" -_")[:75] or "arquivo"
    with tempfile.TemporaryDirectory() as tmp:
        arq = Path(tmp) / f"{base}.{fmt}"
        arq.write_bytes(dados)
        if fmt == "txt":
            texto = dados.decode("utf-8-sig", errors="replace")
        else:
            try:
                texto = _extrair(arq, dados)
            except Exception:
                texto = ""
        if not visivel(nome + "\n" + texto, filtro_restritos(digitos)):
            raise ValueError("Referência a outro processo restrito.")
        with _TRAVA:
            estado.mkdir(mode=0o700, parents=True, exist_ok=True)
            existentes = arquivos(pasta)
            alvo = PN.nome_livre(estado, arq.name)
            i = 2
            while alvo.name in existentes or alvo.with_suffix(".txt").name in existentes:
                alvo = estado / f"{base}_{i}.{fmt}"
                i += 1
            if fmt != "txt":                          # o texto antes: original sozinho escaparia da conferência
                gravar_atomico(alvo.with_suffix(".txt"), texto or "[Não foi possível extrair texto. Confira o original.]",
                               modo=0o600)
            gravar_atomico(alvo, dados, modo=0o600)
    preparar(pasta)
    return bool(texto.strip())


def pedir(digitos):
    N.ESPERAS[N.chat_atual()] = {"acao": "ha", "extra": digitos, "ate": time.time() + 600, "unidade": U.ativa()}
    N.enviar(f"{N.identificacao_processo(R.formatar_numero(digitos))}\n📎 Mande um arquivo de até 20 MB "
             "(PDF, DOCX, XLSX, TXT, JPG, PNG ou DWG). Ele fica só com o robô.", html=True,
             botoes={"inline_keyboard": [[N.b("↩️ Voltar ao cartão", f"pc:{digitos}")]]})


RECEBENDO = set()                                 # ferramentas/reiniciar.py espera o arquivo terminar de ser guardado


def receber(msg, digitos):
    ficha = object()
    RECEBENDO.add(ficha)
    try:
        _receber(msg, digitos)
    finally:
        RECEBENDO.discard(ficha)


def _receber(msg, digitos):
    from jasei import processo_novo as PN, usuarios as US

    if US.nivel_de(N.chat_atual()) != "admin":
        return
    doc = msg.get("document") or msg["photo"][-1]
    nome = doc.get("file_name", "") if msg.get("document") else "foto.jpg"
    try:
        if (Path(nome).suffix.lower()[1:] not in FORMATOS or
                doc.get("file_size", 0) > PN.LIMITE_TELEGRAM_MB * 1048576):
            raise ValueError("Formato ou tamanho inválido.")
        lido = guardar(digitos, nome, PN.baixar_do_telegram(doc["file_id"]))
    except Exception as erro:
        print(f"(arquivo do servidor: {type(erro).__name__})", flush=True)
        N.enviar("⚠️ Não consegui guardar o arquivo. Confira o formato, o tamanho e o acesso ao processo.",
                 botoes={"inline_keyboard": [[N.b("📎 Mandar o arquivo", f"ha:{digitos}:{U.ativa()}")]]})
        return
    N.enviar(N.identificacao_processo(R.formatar_numero(digitos)) + "\n📎 Arquivo guardado."
             + ("" if lido else " Não consegui extrair o texto. Confira o original."), html=True,
             botoes={"inline_keyboard": [[N.b("🧠 Reanalisar", f"anl:{digitos}"), N.b("🗂️ Cartão", f"pc:{digitos}")]]})
