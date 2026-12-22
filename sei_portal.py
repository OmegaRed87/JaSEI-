#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_portal.py - Recebe os pedidos do portal do empreendedor (a página pública da GEREST): confere o
requerimento, guarda cada arquivo com o nome padronizado e só aceita o envio com toda a documentação
obrigatória. O serviço só recebe e guarda. Quem abre o processo no SEI é o robô (sei_bot.py), que lê a fila
e usa daqui o requerimento em PDF (gerar_requerimento), a lista de documentos no formato do sei_preparar.py
(preparar_abertura) e o texto do e-mail (mensagem_do_processo).

  python sei_portal.py servir [PORTA]     sobe o serviço em 127.0.0.1 (porta padrão 8787)

Conversa com a página:
  POST /pedidos                                  requerimento em JSON  → {"id", "token", "documentos"}
  PUT  /pedidos/ID/arquivos/DOC/N?pos=&total=&nome=   um arquivo, em partes de até 32 MB (cabeçalho X-Pedido-Token)
  POST /pedidos/ID/enviar                        confere se está completo → {"protocolo", "recebido_em"}

Onde fica: ~/sei_coleta/portal/recebendo/ID (em andamento; some depois de 24 h) e portal/fila/ID (completo,
esperando a abertura do processo), cada um com pedido.json e os arquivos; portal/abertos/ID depois de aberto.
"""
from sei_arquivo import apagar, caminho_atomico
from jasei import anexos
import fcntl
import hmac
import html
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import sys
import threading
import time
import unicodedata
import zipfile
import zlib
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

BASE = Path.home() / "sei_coleta"
PASTA = BASE / "portal"
PAGINA = Path.home() / "portal-gerest"            # a página, servida também daqui (teste no próprio Pi)
ESTATICOS = {"/": ("index.html", "text/html; charset=utf-8"), "/motor.js": ("motor.js", "text/javascript; charset=utf-8"),
             "/marca_prefeitura.png": ("marca_prefeitura.png", "image/png")}
ORIGEM_FUNNEL = "https://raspberrypi.tail15eb19.ts.net"
ORIGENS = {"https://omegared87.github.io", ORIGEM_FUNNEL} | set(filter(None, os.environ.get("PORTAL_ORIGENS", "").split(",")))

MAX_JSON = 64 * 1024
MAX_PARTE = 32 * 1024 * 1024                      # por pedido HTTP (o túnel limita o tamanho de cada um)
MAX_ARQUIVO = 300 * 1024 * 1024
MAX_PEDIDO = 2 * 1024 * 1024 * 1024
MAX_POR_DOCUMENTO = 20                            # arquivos num mesmo campo
MAX_ABERTOS_POR_IP = 3
MAX_ABERTOS = 40                                  # pedidos em andamento ao mesmo tempo
MAX_POR_HORA = 10                                 # pedidos novos por endereço de rede
MAX_POR_DIA = 20                                  # pedidos completos por dia, de todos os endereços (cada um vira processo no SEI)
MAX_ENVIOS_POR_IP = 3
MIN_DISCO_LIVRE = 20 * 2**30
MAX_SIMULTANEAS = 16
MAX_POR_IP = 8
VALIDADE_ABERTO = 24 * 3600

RE_ID = re.compile(r"^\d{8}-[0-9a-f]{8}$")
RE_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ASSINATURAS = {"pdf": (b"%PDF-",), "dwg": (b"AC10",), "docx": (b"PK\x03\x04",), "xlsx": (b"PK\x03\x04",),
               "xls": (b"\xd0\xcf\x11\xe0",)}

# Mesma lista e mesmas regras da página (fonte/Main.dc.html do portal): mudou lá, muda aqui.
PROJETOS = {"terraplenagem": ("Terraplenagem", "Terraplenagem"), "pavimentacao": ("Pavimentação Asfáltica", "Pavimentação"),
            "galeria": ("Galeria de Águas Pluviais (GAP)", "GAP"),
            "amortecimento": ("Sistema de Amortecimento de Águas Pluviais", "Amortecimento"),
            "contencao": ("Contenção", "Contenção"), "gabiao": ("Gabião", "Gabião"),
            "oae": ("Obra de Arte Especial (OAE)", "OAE"), "oac": ("Obra de Arte Corrente (OAC)", "OAC")}


class _TravaPortal:
    def __init__(self):
        self._threads = threading.Lock()

    def locked(self):
        return self._threads.locked()

    def __enter__(self):
        # 2026-12-05.9 (dono): serializa pedido.json e contagens também entre portal e robô.
        self._threads.acquire()
        try:
            fila = PASTA / "fila"
            _mkdir(fila)
            self._arquivo = (fila / ".trava").open("a")
            try:
                fcntl.flock(self._arquivo, fcntl.LOCK_EX)
            except BaseException:
                self._arquivo.close()
                raise
        except BaseException:
            self._threads.release()
            raise

    def __exit__(self, *_):
        try:
            self._arquivo.close()
        finally:
            self._threads.release()


_trava = _TravaPortal()
_uploads = {}                                     # pedido -> bytes reservados para a parte em curso
_novos = {}                                       # endereço de rede -> horários dos pedidos novos


class Recusa(Exception):
    def __init__(self, codigo, mensagem, **extra):
        super().__init__(mensagem)
        self.codigo, self.corpo = codigo, {"erro": mensagem, **extra}


def limpo(texto, maximo=200):
    """Texto de uma linha, sem caracteres de controle."""
    t = "".join(c for c in str(texto or "") if unicodedata.category(c)[0] != "C")
    return " ".join(t.split())[:maximo]


def nome_de_arquivo(texto):
    """Nome do empreendimento em forma segura para nome de arquivo."""
    return re.sub(r'[\\/:*?"<>|]', "", limpo(texto, 80)).strip(" .") or "empreendimento"


def _doc(ident, nome, padrao, ext=("pdf",), varios=False, obrigatorio=True):
    return {"id": ident, "nome": nome, "padrao": padrao, "ext": list(ext), "varios": varios,
            "obrigatorio": obrigatorio, "restrito": ident in anexos.CAMPOS_RESTRITOS}


def documentos_esperados(p):
    """Os campos de documento que o pedido p tem de trazer, na ordem em que entram no processo."""
    predial = p["tipo"] == "predial"
    docs = []
    if p["reaprovacao"]:
        docs.append(_doc("justificativa", "Justificativa da reaprovação", "Justificativa da Reaprovação", ("pdf", "docx")))
    docs += [
        _doc("licenca", "Licença ambiental",
             "Licença Ambiental Prévia" if p["licenca"] == "previa" else "Licença Ambiental de Instalação"),
        _doc("identificacao", "Documento de identificação do proponente", "Identificação do Proponente"),
        _doc("terreno", "Comprovante de propriedade ou posse do terreno", "Comprovante de Propriedade"),
        _doc("procuracao", "Procuração", "Procuração", obrigatorio=False)]
    if p["servidao"]:
        docs += [_doc("termo", "Termo de Servidão", "Termo de Servidão"),
                 _doc("area", "Comprovante de propriedade da área de servidão", "Comprovante da Área de Servidão")]
    if predial:
        docs += [_doc("alvara", "Alvará de construção ou de modificação", "Alvará de Construção"),
                 _doc("urbanistico", "Projeto urbanístico aprovado", "Projeto Urbanístico Aprovado", ("pdf", "dwg"), varios=True)]
    disciplinas = [(k, *PROJETOS[k]) for k in PROJETOS if k in p["projetos"]]
    if p["outro_projeto"]:
        disciplinas.append(("outro", p["outro_projeto"], nome_de_arquivo(p["outro_projeto"])))   # o curto vira nome de arquivo
    for k, nome, curto in disciplinas:
        docs += [_doc(f"memorial-{k}", f"Memorial descritivo: {nome}", f"Memorial Descritivo de {curto}"),
                 _doc(f"dwg-{k}", f"Projeto técnico em DWG: {nome}", f"Projeto de {curto}", ("dwg",), varios=True),
                 _doc(f"pdf-{k}", f"Projeto técnico em PDF: {nome}", f"Projeto de {curto}")]
    if not predial:
        docs.append(_doc("planta", "Planta urbanística aprovada", "Planta Urbanística Aprovada"))
    docs += [
        _doc("topografia", "Levantamento topográfico planialtimétrico", "Levantamento Topográfico", ("dwg",), obrigatorio=not predial),
        _doc("ensaios", "Relatório de sondagens e ensaios", "Relatório de Ensaios", obrigatorio=not predial),
        _doc("dimensionamento", "Memórias e planilhas de dimensionamento", "Memória de Cálculo", ("pdf", "xlsx", "xls"), varios=True)]
    # uma ART pode cobrir vários projetos: cada projeto tem o seu campo, e o envio exige ao menos uma (enviar_pedido)
    docs += [_doc(f"art-{k}", f"ART ou RRT: {nome}", f"ART de {curto}", obrigatorio=False) for k, nome, curto in disciplinas]
    docs += [
        _doc("outros", "Outros documentos", "Documento Complementar", ("pdf", "dwg", "docx", "xlsx", "xls"), varios=True, obrigatorio=False)]
    return docs


def validar_pedido(d):
    """Confere o requerimento vindo da página. Devolve o pedido normalizado ou levanta Recusa com a lista de erros."""
    if not isinstance(d, dict):
        raise Recusa(400, "O requerimento não veio no formato esperado.")
    erros = []
    p = {k: limpo(d.get(k)) for k in ("nome", "doc", "endereco", "representante", "docRep", "email", "telefone",
                                      "empreendimento", "processo", "outro_projeto")}
    p["natureza"] = "fisica" if d.get("natureza") == "fisica" else "juridica"
    p["tipo"] = "predial" if d.get("tipo") == "predial" else "loteamento"
    p["modalidade"] = d.get("modalidade") if d.get("modalidade") in ("aberto", "controlado") else ""
    p["licenca"] = "instalacao" if d.get("licenca") == "instalacao" else "previa"
    p["reaprovacao"], p["servidao"] = d.get("reaprovacao") is True, d.get("servidao") is True
    marcados = d.get("projetos") if isinstance(d.get("projetos"), list) else []
    p["projetos"] = [k for k in PROJETOS if k in marcados]
    validades = d.get("validades") if isinstance(d.get("validades"), dict) else {}
    p["validades"] = {k: v for k, v in validades.items()
                      if k in ("licenca", "alvara") and isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v)}
    for campo, rotulo in (("nome", "nome ou razão social"), ("endereco", "endereço do requerente"),
                          ("representante", "nome do representante"), ("empreendimento", "nome do empreendimento")):
        if not p[campo]:
            erros.append(f"Falta o {rotulo}.")
    digitos = len(re.sub(r"\D", "", p["doc"]))
    if digitos != (11 if p["natureza"] == "fisica" else 14):
        erros.append("O CPF precisa ter 11 dígitos." if p["natureza"] == "fisica" else "O CNPJ precisa ter 14 dígitos.")
    if len(re.sub(r"\D", "", p["docRep"])) != 11:
        erros.append("O CPF do representante precisa ter 11 dígitos.")
    if not RE_EMAIL.match(p["email"]):
        erros.append("O e-mail informado não é válido.")
    if not p["projetos"] and not p["outro_projeto"]:
        erros.append("Marque ao menos um projeto submetido à análise.")
    if p["tipo"] == "loteamento" and not p["modalidade"]:
        erros.append("Informe a modalidade do loteamento.")
    if p["reaprovacao"] and not p["processo"]:
        erros.append("Na reaprovação, informe o número do processo original.")
    if d.get("declarou") is not True:
        erros.append("É preciso confirmar a declaração de responsabilidade.")
    if erros:
        raise Recusa(422, "O requerimento tem pendências.", pendencias=erros)
    return p


def _ler(pasta):
    return json.loads((pasta / "pedido.json").read_text(encoding="utf-8"))


ler_pedido = _ler


def _mkdir(pasta):
    PASTA.mkdir(mode=0o700, exist_ok=True)
    pasta.mkdir(mode=0o700, exist_ok=True)


def _gravar(pasta, pedido, nome="pedido.json"):
    with caminho_atomico(pasta / nome, modo=0o600) as tmp:
        tmp.write_text(json.dumps(pedido, ensure_ascii=False, indent=1), encoding="utf-8")


def conferir_teto_do_dia(ip=None, hoje=None):
    hoje = hoje or datetime.now().date().isoformat()
    enviados = {}
    for sub in ("fila", "abertos", "recusados"):
        for pasta in (PASTA / sub).iterdir() if (PASTA / sub).is_dir() else ():
            try:
                pedido = _ler(pasta)
            except (FileNotFoundError, NotADirectoryError, ValueError):
                continue
            if pedido.get("recebido_em", "").startswith(hoje + "T"):
                enviados[pasta.name] = pedido.get("ip_envio", pedido.get("ip"))
    if len(enviados) >= MAX_POR_DIA:
        raise Recusa(429, "O limite diário de envios pelo portal foi atingido. Tente de novo amanhã.")
    if ip is not None and sum(_ip_cota(origem) == ip for origem in enviados.values()) >= MAX_ENVIOS_POR_IP:
        raise Recusa(429, "Este endereço atingiu o limite diário de envios. Tente de novo amanhã.")


def _expirado(pedido, agora):
    try:
        validade = VALIDADE_ABERTO if pedido.get("arquivos") else 3600
        return agora - datetime.fromisoformat(pedido["criado_em"]).timestamp() >= validade
    except (KeyError, ValueError, TypeError):
        return True


def criar_pedido(dados, ip):
    p = validar_pedido(dados)
    agora = time.time()
    with _trava:
        _mkdir(PASTA / "recebendo")
        abertos = 0
        for velho in (PASTA / "recebendo").iterdir():
            if not RE_ID.fullmatch(velho.name):
                continue
            try:
                abandonado = _ler(velho)
            except (FileNotFoundError, NotADirectoryError, ValueError):
                continue
            if velho.name not in _uploads and _expirado(abandonado, agora):
                # 2026-12-06.8 (dono): mede pedidos expirados.
                apagar(velho, "Envios expirados do portal", logs=BASE / "logs", diretorio=True)
            elif _ip_cota(abandonado.get("ip")) == _ip_cota(ip):
                abertos += 1
        conferir_teto_do_dia()
        for chave in [origem for origem, datas in _novos.items() if not datas or agora - datas[-1] >= 3600]:
            _novos.pop(chave)
        recentes = [t for t in _novos.get(ip, []) if agora - t < 3600]
        if (abertos >= MAX_ABERTOS_POR_IP or len(recentes) >= MAX_POR_HORA
                or sum(1 for _ in (PASTA / "recebendo").iterdir()) >= MAX_ABERTOS):
            raise Recusa(429, "Há muitos envios em andamento. Tente de novo em alguns minutos.")
        ident = f"{datetime.now():%Y%m%d}-{secrets.token_hex(4)}"
        pasta = PASTA / "recebendo" / ident
        pasta.mkdir(mode=0o700)
        pedido = {"id": ident, "token": secrets.token_urlsafe(24), "estado": "recebendo", "ip": ip,
                  "criado_em": datetime.now().isoformat(timespec="seconds"), "requerimento": p, "arquivos": {}}
        try:
            _gravar(pasta, pedido)
        except OSError:
            pasta.rmdir()
            raise
        _novos[ip] = recentes + [agora]
    return {"id": ident, "token": pedido["token"], "documentos": documentos_esperados(p)}


def abrir_pedido(ident, token):
    """Pasta e dados de um pedido em andamento, conferido o token."""
    if RE_ID.fullmatch(ident):
        pasta = PASTA / "recebendo" / ident
        try:
            pedido = _ler(pasta)
        except FileNotFoundError:
            pass
        else:
            if (hmac.compare_digest(pedido["token"].encode(), (token or "").encode())
                    and not _expirado(pedido, time.time())):
                return pasta, pedido
    raise Recusa(404, "Pedido não encontrado.")


RE_PDF_STRING = re.compile(r"\\[\s\S]|[()]")
RE_PDF_OBJETO = re.compile(r"%[^\r\n]*|<<|<[\da-fA-F\s]*>|[(]|/[^\s()<>{}\[\]/%]+")


def _acao_pdf(objeto):
    # Dentro de uma string, apenas parênteses e escapes mudam a profundidade.
    nivel = 0
    pos = 0
    while pos < len(objeto):
        tokens = RE_PDF_STRING if nivel else RE_PDF_OBJETO
        m = tokens.search(objeto, pos)
        if m is None:
            break
        token = m[0]
        pos = m.end()
        if token == "(":
            nivel += 1
        elif token == ")":
            nivel -= 1
        elif not nivel and token.startswith("/"):
            nome = re.sub(r"#([a-fA-F0-9]{2})", lambda m: chr(int(m[1], 16)), token)
            if nome in ("/JavaScript", "/JS", "/Launch"):
                return True
    return False


def _validar_arquivo(parte, ext):
    if ext == "pdf":
        import fitz
        try:
            with fitz.open(parte, filetype="pdf") as pdf:
                if pdf.is_encrypted:
                    raise Recusa(415, "Não foi possível abrir o PDF sem a senha.")
                if not pdf.page_count:
                    raise Recusa(415, "O PDF não tem páginas.")
                for xref in range(1, pdf.xref_length()):
                    if _acao_pdf(pdf.xref_object(xref)):
                        raise Recusa(415, "O PDF contém JavaScript ou uma ação de executar programa. Gere o arquivo de "
                                          "novo pela opção Imprimir > Salvar como PDF e envie a nova versão.")
        except (RuntimeError, ValueError) as e:
            raise Recusa(415, "Não foi possível abrir o PDF.") from e
    elif ext in ("docx", "xlsx"):
        principal = "word/document.xml" if ext == "docx" else "xl/workbook.xml"
        try:
            with zipfile.ZipFile(parte) as pacote:
                itens = pacote.infolist()
                if not {"[Content_Types].xml", principal}.issubset(pacote.namelist()):
                    raise Recusa(415, f"O arquivo não tem a estrutura de um {ext.upper()}.")
                nomes = (item.filename.lower().split("/") for item in itens)
                if any("vbaproject.bin" in nome or "activex" in nome for nome in nomes):
                    raise Recusa(415, "O arquivo contém macros VBA ou controles ActiveX.")
                tamanho = sum(item.file_size for item in itens)
                if tamanho > 2**30 or tamanho > 100 * sum(item.compress_size for item in itens):
                    raise Recusa(415, "O arquivo compactado excede o limite de descompressão.")
                # OOXML usa ZIP armazenado ou deflate. Verifica CRC em blocos após os limites.
                if any(item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for item in itens):
                    raise Recusa(415, "O arquivo Office usa uma compactação incompatível.")
                for item in itens:
                    with pacote.open(item) as entrada:
                        while entrada.read(256 * 1024):
                            pass
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, ValueError, zlib.error) as e:
            raise Recusa(415, "Não foi possível abrir o arquivo Office.") from e
    elif ext == "xls":
        marcas = [nome.encode("utf-16le") for nome in ("_VBA_PROJECT", "Macros")]
        anterior = b""
        with parte.open("rb") as f:
            while bloco := f.read(256 * 1024):
                dados = anterior + bloco
                if any(marca in dados for marca in marcas):
                    raise Recusa(415, "A planilha XLS contém macros.")
                anterior = dados[-(max(map(len, marcas)) - 1):]


def receber_parte(ident, token, doc_id, n, pos, total, nome, entrada, tamanho):
    """Grava uma parte de um arquivo. Na última, confere e dá ao arquivo o nome padronizado."""
    with _trava:
        pasta, pedido = abrir_pedido(ident, token)
        if ident in _uploads:
            raise Recusa(409, "Já há uma parte em envio neste pedido. Tente de novo.")
        doc = next((d for d in documentos_esperados(pedido["requerimento"]) if d["id"] == doc_id), None)
        if not doc:
            raise Recusa(400, "Este documento não faz parte do pedido.")
        if not 0 <= n < (MAX_POR_DOCUMENTO if doc["varios"] else 1):
            raise Recusa(400, f"{doc['nome']}: quantidade de arquivos acima do permitido.")
        ext = Path(nome).suffix.lower().lstrip(".")
        if ext not in doc["ext"]:
            raise Recusa(415, f"{doc['nome']}: o arquivo precisa ser {' ou '.join(e.upper() for e in doc['ext'])}.")
        if not 0 < total <= MAX_ARQUIVO:
            raise Recusa(413, f"{doc['nome']}: o arquivo passa de {MAX_ARQUIVO // 2**20} MB ou está vazio.")
        if not 0 < tamanho <= MAX_PARTE:
            raise Recusa(413, "Tamanho da parte do arquivo inválido.")
        chave = f"{doc_id}/{n}"
        parte = pasta / f".{doc_id}.{n}.{ext}.parte"
        partes_deste = set(pasta.glob(f".{doc_id}.{n}.*.parte"))
        legado = pasta / f".{doc_id}.{n}.parte"
        if legado.exists():
            partes_deste.add(legado)
        outros = sum(a["tamanho"] for c, a in pedido["arquivos"].items() if c != chave)
        outros += sum(f.stat().st_size for f in pasta.glob(".*.parte") if f not in partes_deste)
        if outros + total > MAX_PEDIDO:
            raise Recusa(413, f"O pedido passa de {MAX_PEDIDO // 2**30} GB no total.")
        if pos > 0 and partes_deste and parte not in partes_deste:
            raise Recusa(415, "A extensão do arquivo mudou ou o envio é antigo. Recomece o envio deste arquivo.")
        if pos < 0 or (pos > 0 and (not parte.exists() or pos != parte.stat().st_size)) or pos + tamanho > total:
            raise Recusa(409, f"{doc['nome']}: o envio do arquivo saiu de ordem. Tente de novo.")
        if shutil.disk_usage(PASTA).free - sum(_uploads.values()) - tamanho < MIN_DISCO_LIVRE:
            raise Recusa(507, "O portal está com pouco espaço livre. Tente de novo mais tarde.")
        if pos == 0:
            for anterior in partes_deste:
                anterior.unlink()
        _uploads[ident] = tamanho

    try:
        fd = os.open(parte, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "ab") as f:
                falta = tamanho
                while falta:
                    bloco = entrada.read(min(falta, 256 * 1024))
                    if not bloco:
                        raise Recusa(400, "A conexão caiu no meio do arquivo. Tente de novo.")
                    f.write(bloco)
                    falta -= len(bloco)
        except (OSError, Recusa):
            if pos == 0:
                parte.unlink(missing_ok=True)
            else:
                os.truncate(parte, pos)
            raise
        try:
            if pos == 0:
                with parte.open("rb") as f:
                    inicio = f.read(8)
                if not any(inicio.startswith(a) for a in ASSINATURAS[ext]):
                    raise Recusa(415, f"{doc['nome']}: o conteúdo não é um arquivo {ext.upper()} válido.")
            if pos + tamanho < total:
                return {"recebido": pos + tamanho}
            _validar_arquivo(parte, ext)
        except Recusa:
            parte.unlink(missing_ok=True)
            raise
        final = f"{doc['padrao']} - {nome_de_arquivo(pedido['requerimento']['empreendimento'])}{f' {n + 1}' if n else ''}.{ext}"
        antigo = pedido["arquivos"].get(chave)
        usados = {a["arquivo"] for c, a in pedido["arquivos"].items() if c != chave}
        base, k = final[:-len(ext) - 1], 2
        while final in usados:                                 # outro campo com o mesmo nome padronizado
            final, k = f"{base} ({k}).{ext}", k + 1
        os.replace(parte, pasta / final)
        pedido["arquivos"][chave] = {"documento": doc_id, "arquivo": final, "original": limpo(nome, 120),
                                     "tamanho": total, "restrito": doc["restrito"]}
        _gravar(pasta, pedido)
        if antigo and antigo["arquivo"] != final:
            (pasta / antigo["arquivo"]).unlink(missing_ok=True)
        return {"recebido": total, "arquivo": final}
    finally:
        with _trava:
            _uploads.pop(ident)


def enviar_pedido(ident, token, ip=None):
    """Fecha o pedido: só passa para a fila com todos os documentos obrigatórios."""
    with _trava:
        pasta, pedido = abrir_pedido(ident, token)
        if ident in _uploads:
            raise Recusa(409, "Já há uma parte em envio neste pedido. Tente de novo.")
        tem = {a["documento"] for a in pedido["arquivos"].values()}
        faltam = [d["nome"] for d in documentos_esperados(pedido["requerimento"]) if d["obrigatorio"] and d["id"] not in tem]
        if not any(campo.startswith("art-") for campo in tem):
            faltam.append("ART ou RRT (ao menos uma)")
        agora = datetime.now()
        ip = _ip_cota(ip or pedido.get("ip"))
        conferir_teto_do_dia(ip, agora.date().isoformat())
        if faltam:
            raise Recusa(422, "Faltam documentos obrigatórios.", pendencias=faltam)
        for sobra in pasta.glob(".*.parte"):
            sobra.unlink(missing_ok=True)
        # reaprovação não abre sozinha: um analista confere antes o processo original
        recebido = dict(pedido, estado="aguardando_analista" if pedido["requerimento"]["reaprovacao"] else "aguardando_admin",
                        recebido_em=agora.isoformat(timespec="seconds"), ip_envio=ip)
        _mkdir(PASTA / "fila")
        _gravar(pasta, recebido)
        try:
            os.replace(pasta, PASTA / "fila" / ident)
        except OSError:
            _gravar(pasta, pedido)
            raise
    return {"protocolo": ident.upper(), "recebido_em": recebido["recebido_em"], "documentos": len(recebido["arquivos"])}


# ------------------------------------------------------------ da fila ao processo no SEI (usado pelo robô)
def _previa_pendente(ident, versao, *, permitir_indefinidos=False):
    """Valida o cartão do administrador com a trava já adquirida."""
    if not isinstance(ident, str) or not RE_ID.fullmatch(ident) or not versao:
        return None
    pasta = PASTA / "fila" / ident
    try:
        pedido = _ler(pasta)
        novo = json.loads((pasta / "novo.json").read_text(encoding="utf-8"))
        if (pedido.get("estado") != "aguardando_admin" or pedido.get("processo_sei")
                or novo.get("numero") or novo.get("anexados") or novo.get("pendente_sei")):
            return None
        assinatura = _versao_portal(pedido, novo)
        if versao != assinatura[:20] or assinatura != novo.get("versao_portal"):
            return None
        anexos.validar_pedido(novo, verificar_arquivos=False, permitir_indefinidos=permitir_indefinidos)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return pasta, pedido, novo


def rever_niveis(ident, versao, *, escolha=None):
    """Mostra ou corrige um item da prévia. A correção invalida os botões do cartão anterior."""
    if not (PASTA / "fila").is_dir():
        return None
    with _trava:
        dados = _previa_pendente(ident, versao, permitir_indefinidos=True)
        if not dados:
            return None
        pasta, pedido, novo = dados
        if escolha:
            indice, nivel, quem = escolha
            if nivel not in anexos.NIVEIS or not 1 <= indice <= len(novo["classificacao"]):
                return None
            doc = novo["classificacao"][indice - 1]
            doc.update(nivel=nivel, nivel_manual=True, nivel_por=quem, motivo_nivel="escolha do servidor")
            novo["versao_portal"] = _versao_portal(pedido, novo)
            novo.pop("versao_confirmada", None)
            anexos.gravar_duravel(pasta / "novo.json", novo)
            _anotar_sem_trava(pasta, avisado_admin=False)
        return novo


def aprovar(ident, quem, versao=""):
    """Libera para abertura um pedido que aguarda a decisão do administrador."""
    if not (PASTA / "fila").is_dir():
        return None
    with _trava:
        dados = _previa_pendente(ident, versao)
        if not dados:
            return None
        pasta, pedido, novo = dados
        novo["versao_confirmada"] = anexos.versao_envio(novo)
        anexos.gravar_duravel(pasta / "novo.json", novo)
        pedido.update(estado="recebido", aprovado_por=quem, aprovado_em=datetime.now().isoformat(timespec="seconds"),
                      versao_aprovada=novo["versao_portal"])
        _gravar(pasta, pedido)
        return pedido


def recusar(ident, quem):
    """Arquiva com os documentos um pedido que aguarda a decisão do administrador."""
    if not isinstance(ident, str) or not RE_ID.fullmatch(ident):
        return None
    pasta = PASTA / "fila" / ident
    # 2026-12-05.9 (dono): uma decisão sem fila não precisa criá-la.
    if not pasta.parent.is_dir():
        return None
    with _trava:
        try:
            pedido = _ler(pasta)
        except FileNotFoundError:
            return None
        if pedido.get("estado") != "aguardando_admin":
            return None
        destino = PASTA / "recusados"
        _mkdir(destino)
        recusado = dict(pedido, estado="recusado", recusado_por=quem,
                        recusado_em=datetime.now().isoformat(timespec="seconds"))
        _gravar(pasta, recusado)
        try:
            os.replace(pasta, destino / ident)
        except OSError:
            _gravar(pasta, pedido)
            raise
        return recusado


TIPO_PROCESSO = "Estudos, Análise de Documentos"
ASSUNTO = "02.07.03.01"
MAX_TENTATIVAS = 3
MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro")
# Tipo do documento externo no SEI (nome exato da lista do SEI de Goiânia) e complemento em "Nome na Árvore",
# por campo da página; a árvore do processo mostra "tipo + complemento" (ex.: "Documentação de Licença Ambiental").
NOMES_SEI = {"justificativa": ("Justificativa", "da Reaprovação"), "licenca": ("Documentação", "de Licença Ambiental"),
             "identificacao": ("Documentação", "de Identificação do Proponente"), "terreno": ("Certidão", "de Matrícula do Imóvel"),
             "procuracao": ("Procuração", ""), "termo": ("Documentação", "de Termo de Servidão"),
             "area": ("Certidão", "de Matrícula da Área de Servidão"), "alvara": ("Alvará", "de Construção"),
             "urbanistico": ("Projeto", "Urbanístico Aprovado"), "planta": ("Projeto", "Urbanístico Aprovado"),
             "topografia": ("Projeto", "do Levantamento Topográfico"), "ensaios": ("Relatório", "de Ensaios"),
             "dimensionamento": ("Memorial", "de Cálculo"), "outros": ("Documentação", "Complementar")}
# campos de cada projeto marcado: {} recebe o nome do projeto, sem a sigla ("Galeria de Águas Pluviais")
NOMES_SEI_PROJETO = {"memorial": ("Memorial", "Descritivo de {}"), "dwg": ("Projeto", "de {}"), "pdf": ("Projeto", "de {}"),
                     "art": ("Anotação de Responsabilidade Técnica-ART", "de {}")}


def nome_no_sei(campo, n, arquivo, p, varias_art=False):
    """(tipo, nome na árvore) do documento externo do pedido p. O PDF leva "(PDF)" onde o mesmo campo ou o campo
    irmão aceita DWG, e o 2º arquivo em diante de um campo leva a ordem. A ART só tem complemento se vier mais de uma."""
    raiz, _, projeto = campo.partition("-")
    if raiz in NOMES_SEI_PROJETO:
        tipo, molde = NOMES_SEI_PROJETO[raiz]
        nome = re.sub(r"\s*\([A-Z]+\)$", "", PROJETOS[projeto][0]) if projeto in PROJETOS else p["outro_projeto"]
        complemento = "" if raiz == "art" and not varias_art else molde.format(nome)
    else:
        tipo, complemento = NOMES_SEI.get(raiz, ("Documentação", "Complementar"))
    if raiz in ("pdf", "urbanistico") and arquivo.lower().endswith(".pdf"):
        complemento += " (PDF)"
    return tipo, (complemento + (f" {n + 1}" if n else ""))[:50].strip()


DIGITALIZADOS = {"licenca", "identificacao", "terreno", "procuracao", "termo", "area", "alvara"}

# Mesmo texto da declaração da página (fonte/Main.dc.html do portal): mudou lá, muda aqui.
DECLARACAO = (
    ("p", "Como responsável técnico pela elaboração dos Projetos de Infraestrutura do Empreendimento, declaro:"),
    ("A", "Que os projetos foram elaborados conforme as normas, as instruções e as diretrizes técnicas aplicáveis a cada "
          "tipo de projeto, bem como as demais normas vigentes;"),
    ("B", "Que o projeto previu sistema de infraestrutura adequado, de modo a não gerar impactos na infraestrutura urbana "
          "existente nem a terceiros;"),
    ("C", "Estar ciente de que declarações falsas implicarão:"),
    ("a", "Indeferimento do pedido de aprovação dos projetos;"),
    ("b", "Nulidade do Termo de Aprovação de Projetos eventualmente expedido com suporte na declaração;"),
    ("c", "Remessa do processo de aprovação à fiscalização, para a aplicação das penalidades administrativas cabíveis;"),
    ("d", "Responsabilidade profissional do declarante junto ao órgão de controle do exercício da profissão;"),
    ("e", "Remessa de documentos à Procuradoria-Geral do Município, para a apuração da responsabilidade administrativa, "
          "civil e criminal."),
    ("D", "Estar ciente do alcance da análise técnica da Secretaria:"),
    ("a", "A análise confere os cálculos apresentados quanto aos aspectos metodológicos e à razoabilidade dos resultados. "
          "A responsabilidade integral pelos cálculos estruturais, hidráulicos e quantitativos permanece com os "
          "profissionais que os elaboraram;"),
    ("b", "A análise não substitui nem valida as Anotações de Responsabilidade Técnica (ART) ou os Registros de "
          "Responsabilidade Técnica (RRT) e baseia-se exclusivamente na documentação submetida. A eficiência das soluções "
          "propostas, a veracidade das informações e o desempenho das obras são de inteira responsabilidade do "
          "empreendedor e dos responsáveis técnicos;"),
    ("c", "A Secretaria pode solicitar documentação complementar, esclarecimentos adicionais ou reavaliação, conforme a "
          "necessidade identificada. A aprovação não exime o empreendedor de cumprir as demais exigências legais junto a "
          "outros órgãos competentes."),
    ("p", "O declarante responde, civil e penalmente, pela veracidade das declarações ora prestadas, isentando a "
          "Prefeitura de Goiânia de quaisquer responsabilidades por elas e assumindo todas as obrigações, inclusive "
          "eventuais danos causados a terceiros."),
)


def _lista(itens):
    return itens[0] if len(itens) == 1 else ", ".join(itens[:-1]) + " e " + itens[-1]


def texto_do_requerimento(pedido):
    """O requerimento em HTML simples: o pedido, a declaração aceita e o registro do envio eletrônico."""
    p = pedido["requerimento"]
    juridica = p["natureza"] == "juridica"
    projetos = [PROJETOS[k][0] for k in p["projetos"]] + ([p["outro_projeto"]] if p["outro_projeto"] else [])
    quando = datetime.fromisoformat(pedido.get("recebido_em") or pedido["criado_em"])
    e = html.escape
    pedido_txt = (
        f"{e(p['nome'])}, {'pessoa jurídica de direito privado, inscrita no CNPJ' if juridica else 'pessoa física, inscrita no CPF'}"
        f" sob o nº {e(p['doc'])}, {'estabelecida na' if juridica else 'residente na'} {e(p['endereco'])}, por meio de seu "
        f"representante, {e(p['representante'])}, vem solicitar a análise e a {'reaprovação' if p['reaprovacao'] else 'aprovação'} "
        f"dos projetos de {e(_lista(projetos))} do {e(p['empreendimento'])}"
        + (f", aprovados no processo SEI nº {e(p['processo'])}" if p["reaprovacao"] else "") + ".")
    tipo = "Ligação predial" if p["tipo"] == "predial" else \
        f"Loteamento {'de acesso controlado' if p['modalidade'] == 'controlado' else 'aberto'}"
    linhas = [f"<h1>REQUERIMENTO</h1><p class='d'>Goiânia, {quando.day} de {MESES[quando.month - 1]} de {quando.year}</p>",
              f"<p>{pedido_txt}</p><p>Tipo do pedido: {tipo}. Contato: {e(p['email'])}"
              + (f", {e(p['telefone'])}" if p["telefone"] else "") + ".</p><p>Seguem anexos os arquivos solicitados.</p>",
              "<h2>Declaração</h2>"]
    for marca, frase in DECLARACAO:
        classe = "p" if marca == "p" else "i" if marca.isupper() else "s"
        linhas.append(f"<p class='{classe}'>{'' if marca == 'p' else marca + ') '}{e(frase)}</p>")
    linhas.append(
        f"<p class='a'>{e(p['representante'])} · CPF {e(p['docRep'])}<br>{e(p['nome'])} · {'CNPJ' if juridica else 'CPF'} {e(p['doc'])}</p>"
        f"<p class='r'>Requerimento preenchido e enviado eletronicamente pelo portal do empreendedor da SEINFRA/GEREST em "
        f"{quando:%d/%m/%Y} às {quando:%H:%M}, com a confirmação da declaração acima pelo requerente. "
        f"Protocolo do envio: {pedido['id'].upper()}.</p>")
    return "".join(linhas)


def gerar_requerimento(pasta):
    """Grava o requerimento em PDF na pasta do pedido e devolve o nome do arquivo."""
    import pymupdf
    pedido = _ler(pasta)
    nome = f"Requerimento - {nome_de_arquivo(pedido['requerimento']['empreendimento'])}.pdf"
    estilo = ("body{font-family:sans-serif;font-size:11pt;line-height:1.4} h1{font-size:15pt;text-align:center} "
              "h2{font-size:12pt;margin-top:14pt} p{text-align:justify;margin:0 0 7pt} .d{text-align:right} "
              ".i{margin-left:14pt} .s{margin-left:32pt} .a{margin-top:26pt;text-align:center} .r{font-size:9pt;margin-top:18pt}")
    historia = pymupdf.Story(html=texto_do_requerimento(pedido), user_css=estilo)
    folha = pymupdf.paper_rect("a4")
    area = folha + (60, 60, -60, -60)
    with caminho_atomico(pasta / nome) as temporario:
        saida = pymupdf.DocumentWriter(str(temporario))
        try:
            resta = True
            while resta:
                pagina = saida.begin_page(folha)
                resta, _ = historia.place(area)
                historia.draw(pagina)
                saida.end_page()
        finally:
            saida.close()
    return nome


def _versao_portal(pedido, novo):
    return anexos.versao([pedido["id"], pedido["requerimento"], pedido["arquivos"],
                          novo.get("id"), novo.get("unidade"), novo.get("so_conferir"),
                          novo["tipo_processo"], novo["assunto"], novo["especificacao"],
                          novo["interessado"], novo["classificacao"]])


def preparar_abertura(pasta):
    """Gera o requerimento e grava novo.json no formato do sei_preparar.py (iniciar e externo). Chamar de novo não
    perde o que já foi feito (número do processo e documentos incluídos). Devolve o caminho do novo.json."""
    pedido = _ler(pasta)
    p = pedido["requerimento"]
    arq = pasta / "novo.json"
    try:
        novo = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else {}
    except ValueError:                       # recomeçar do zero abriria um 2º processo no SEI
        raise RuntimeError(f"O novo.json do pedido {pasta.name} está corrompido; confira no SEI se o processo "
                           "já foi criado antes de tentar de novo.") from None
    if pedido.get("processo_sei"):
        if novo.get("numero") and novo["numero"] != pedido["processo_sei"]:
            raise ValueError("O número do pedido diverge do registro de abertura. Confira no SEI.")
        novo["numero"] = pedido["processo_sei"]
    if novo.get("pendente_sei"):
        raise ValueError("Há uma gravação sem comprovante. Confira o processo no SEI.")
    if pedido.get("versao_aprovada"):
        if not novo.get("versao_portal") or _versao_portal(pedido, novo) != pedido["versao_aprovada"]:
            raise ValueError("O pedido aprovado mudou. Confira os arquivos e os níveis antes de prosseguir.")
        if novo.get("numero") and novo["numero"] != (novo.get("recibo_abertura") or {}).get("numero"):
            raise ValueError("Confira a abertura no SEI. O processo está sem comprovante.")
        anexos.conferir_envio(novo, "GEREST")
        return arq
    if novo.get("versao_portal") and novo["versao_portal"] == _versao_portal(pedido, novo):
        anexos.validar_pedido(novo, permitir_indefinidos=True)
        return arq
    if novo.get("anexados"):
        raise ValueError("Confira no SEI os documentos já incluídos antes de retomar o pedido antigo.")
    arquivos = pedido.get("arquivos")
    if not isinstance(arquivos, dict):
        raise ValueError("A lista de arquivos do portal precisa de conferência.")
    for chave, a in arquivos.items():
        if (not isinstance(a, dict) or not isinstance(a.get("documento"), str)
                or not re.fullmatch(re.escape(a["documento"]) + r"/[0-9]{1,5}", chave)
                or not isinstance(a.get("arquivo"), str) or not a["arquivo"]
                or a["arquivo"] != Path(a["arquivo"]).name):
            raise ValueError("Confira os identificadores e nomes dos arquivos do portal.")
    hoje = datetime.now().strftime("%d/%m/%Y")
    recebido = datetime.fromisoformat(pedido.get("recebido_em") or pedido["criado_em"])
    requerimento = gerar_requerimento(pasta)
    docs = [{"arquivo": requerimento, "caminho": str(pasta / requerimento), "tipo_sei": "Requerimento", "nome_arvore": "",
             "formato": "nato-digital", "data": recebido.strftime("%d/%m/%Y")}]
    anexos.definir_nivel(docs[0], campo="requerimento")
    varias_art = sum(1 for a in pedido["arquivos"].values() if a["documento"].startswith("art-")) > 1
    ordem = {d["id"]: i for i, d in enumerate(documentos_esperados(p))}
    for chave, a in sorted(pedido["arquivos"].items(), key=lambda x: (ordem.get(x[1]["documento"], 99), int(x[0].split("/")[1]))):
        campo = a["documento"]
        if campo not in ordem or a.get("restrito") != (campo in anexos.CAMPOS_RESTRITOS):
            raise ValueError("O nível de acesso diverge da categoria do portal. Confira o pedido.")
        tipo, numero = nome_no_sei(campo, int(chave.split("/")[1]), a["arquivo"], p, varias_art)
        docs.append({"arquivo": a["arquivo"], "caminho": str(pasta / a["arquivo"]), "tipo_sei": tipo, "nome_arvore": numero[:50],
                     "formato": "digitalizado" if campo in DIGITALIZADOS else "nato-digital", "data": hoje})
        anexos.definir_nivel(docs[-1], campo=campo)
    for doc in docs:
        doc["sha256"] = anexos.resumo_arquivo(doc["caminho"])
    novo.update({"id": pedido["id"], "unidade": "GEREST", "tipo_processo": TIPO_PROCESSO, "assunto": ASSUNTO, "interessado": p["nome"],
                 "especificacao": f"Análise de Empreendimentos - {p['empreendimento']}"[:100], "classificacao": docs})
    anexos.validar_pedido(novo, verificar_arquivos=False, permitir_indefinidos=True)
    novo["versao_portal"] = _versao_portal(pedido, novo)
    with _trava:
        if _ler(pasta).get("estado") != pedido.get("estado"):
            raise ValueError("A situação do pedido mudou desde a prévia.")
        _gravar(pasta, novo, "novo.json")
    return arq


def _anotar_sem_trava(pasta, **campos):
    pedido = _ler(pasta)
    pedido.update(campos)
    _gravar(pasta, pedido)
    return pedido


def anotar(pasta, **campos):
    """Atualiza pedido.json (estado, tentativas, número do processo…)."""
    with _trava:
        return _anotar_sem_trava(pasta, **campos)


def reservar_abertura(pasta):
    """Só uma execução retira o pedido da fila. Uma queda preserva a exigência de conferência."""
    with _trava:
        pedido = _ler(pasta)
        if pedido.get("estado") != "recebido" or pedido.get("tentativas", 0) >= MAX_TENTATIVAS:
            return None
        if not pedido.get("versao_aprovada"):
            # Aprovações anteriores à prévia por arquivo precisam de uma nova decisão.
            conferir = pedido.get("processo_sei") or pedido.get("tentativas")
            _anotar_sem_trava(pasta, estado="conferir" if conferir else "aguardando_admin",
                              avisado_admin=False)
            return None
        return _anotar_sem_trava(pasta, estado="iniciando", tentativas=pedido.get("tentativas", 0) + 1,
                                  avisado_sessao=False, avisado_iniciando=False)


def proximo_da_fila():
    """A pasta do pedido mais antigo em "recebido" com tentativas disponíveis, ou None.
    Pedidos em "aguardando_admin" e reaprovações em "aguardando_analista" ficam de fora."""
    prontos = []
    for pasta in sorted((PASTA / "fila").glob("*")) if (PASTA / "fila").exists() else []:
        try:
            pedido = _ler(pasta)
        except Exception:
            continue
        if pedido.get("estado") == "recebido" and pedido.get("tentativas", 0) < MAX_TENTATIVAS:
            prontos.append((pedido.get("recebido_em", ""), pasta))
    return min(prontos)[1] if prontos else None


def concluir(pasta, numero):
    """Processo aberto e documentos incluídos: o pedido sai da fila."""
    # 2026-12-05.10 (dono): anota e move o pedido com a mesma trava.
    with _trava:
        _mkdir(PASTA / "abertos")
        destino = PASTA / "abertos" / pasta.name
        _anotar_sem_trava(pasta, estado="aberto", processo_sei=numero,
                          aberto_em=datetime.now().isoformat(timespec="seconds"))
        os.replace(pasta, destino)
    return destino


PESQUISA_PUBLICA = ("https://sei.goiania.go.gov.br/sei/modulos/pesquisa/md_pesq_processo_pesquisar.php?acao_externa="
                    "protocolo_pesquisar&acao_origem_externa=protocolo_pesquisar&id_orgao_acesso_externo=0")


def mensagem_do_processo(pedido, numero):
    """(assunto, texto, html) do e-mail que informa o número do processo ao requerente; o html traz o link da
    pesquisa pública do SEI em "acompanhe por aqui"."""
    p = pedido["requerimento"]
    paragrafos = [
        f"Prezado(a) {p['representante']},",
        f"Recebemos o pedido de {'reaprovação' if p['reaprovacao'] else 'aprovação'} dos projetos de infraestrutura do "
        f"{p['empreendimento']}, com {len(pedido['arquivos'])} arquivos, e abrimos o processo SEI nº {numero} na Gerência de "
        "Estudos e Projetos (GEREST) da Secretaria Municipal de Infraestrutura Urbana (SEINFRA).",
        "Guarde esse número: é por ele que se acompanha o processo. As comunicações da análise técnica serão enviadas "
        "a este endereço de e-mail.",
        None,                                                    # o parágrafo do acompanhamento, diferente em cada versão
        f"Protocolo do envio pelo portal: {pedido['id'].upper()}.",
        "Esta é uma mensagem automática."]
    assinatura = ["Gerência de Estudos e Projetos", "Secretaria Municipal de Infraestrutura Urbana", "Prefeitura de Goiânia"]
    acompanhe = "Para consultar o andamento na pesquisa pública do SEI, informando o número do processo, acompanhe por "
    texto = "\n\n".join(x if x else acompanhe + f"este endereço:\n{PESQUISA_PUBLICA}" for x in paragrafos) \
        + "\n\n" + "\n".join(assinatura)
    e = html.escape
    corpo = "".join(f"<p>{e(x)}</p>" if x else f'<p>{e(acompanhe)}<a href="{e(PESQUISA_PUBLICA)}">aqui</a>.</p>' for x in paragrafos)
    return (f"Processo SEI nº {numero} - {p['empreendimento']}", texto,
            f"<html><body>{corpo}<p>{'<br>'.join(e(x) for x in assinatura)}</p></body></html>")


CABECALHOS_SEGURANCA = {
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
}
RECUSAS_REGISTRADAS = {403, 404, 413, 415, 429, 503, 507}


def _normalizar_ip(valor):
    try:
        ip = ipaddress.ip_address(valor)
    except ValueError:
        return None
    if ip.version == 6:
        return str(ipaddress.IPv6Network((int(ip), 64), strict=False))
    return str(ip)


def _ip_cota(ip):
    # Os registros atuais já guardam o prefixo IPv6 e os anteriores podem conter o IP inteiro.
    return _normalizar_ip(ip.removesuffix("/64") if ip else None)


def _registrar_recusa(ip, rota, codigo):
    try:
        pasta = BASE / "logs"
        pasta.mkdir(mode=0o700, exist_ok=True)
        linha = json.dumps({"hora": datetime.now().astimezone().isoformat(timespec="seconds"),
                            "ip": ip, "rota": rota, "codigo": codigo})
        fd = os.open(pasta / "portal_seguranca.jsonl",
                     os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(linha + "\n")
    except OSError as e:
        print(f"[portal] falha no registro de segurança: {e.strerror}", flush=True)


class _Corpo:
    """O corpo do envio; recebido o último byte, cancela o prazo (conferir um PDF grande pode demorar)."""

    def __init__(self, entrada, falta, prazo):
        self._entrada, self._falta, self._prazo = entrada, falta, prazo

    def read(self, n):
        dados = self._entrada.read(n)
        self._falta -= len(dados)
        if self._falta <= 0:
            self._prazo.cancel()
        return dados


class Atendente(BaseHTTPRequestHandler):
    timeout = 120

    _por_ip = {}
    _trava_ip = threading.Lock()
    _ip_reservado = None

    def parse_request(self):
        if not super().parse_request():
            return False
        ip = self._ip()
        with self._trava_ip:
            total = self._por_ip.get(ip, 0)
            if total < MAX_POR_IP:
                self._por_ip[ip] = total + 1
                self._ip_reservado = ip
                if self.command not in ("POST", "PUT"):
                    self._prazo.cancel()
                return True
        self._responder(429, {"erro": "Há muitas conexões deste endereço. Tente de novo em instantes."})
        return False

    def _encerrar(self):
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def handle(self):
        self._inicio = time.monotonic()
        self._prazo = threading.Timer(self.timeout, self._encerrar)
        try:
            self._prazo.start()
            super().handle()
        finally:
            self._prazo.cancel()
            if self._ip_reservado is not None:
                with self._trava_ip:
                    ip = self._ip_reservado
                    self._por_ip[ip] -= 1
                    if not self._por_ip[ip]:
                        del self._por_ip[ip]

    def log_message(self, *a):
        pass

    def _ip(self):
        cliente = self.client_address[0]
        if cliente in ("127.0.0.1", "::1"):
            encaminhados = self.headers.get_all("X-Forwarded-For") or []
            if encaminhados:
                real = _normalizar_ip(encaminhados[-1].split(",")[-1].strip())
                if real is not None:
                    return real
        return _normalizar_ip(cliente) or cliente

    def end_headers(self):
        for nome, valor in CABECALHOS_SEGURANCA.items():
            self.send_header(nome, valor)
        super().end_headers()

    def _responder(self, codigo, corpo=None, tipo="application/json; charset=utf-8"):
        dados = corpo if isinstance(corpo, bytes) else json.dumps(corpo or {}, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        origem = self.headers.get("Origin")
        if origem in ORIGENS:
            self.send_header("Access-Control-Allow-Origin", origem)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "POST, PUT, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Pedido-Token")
            self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if tipo.startswith("application/json"):
            self.send_header("Cache-Control", "no-store")
        if codigo >= 400:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(dados)

    def _atender(self, acao, rota="/pedidos"):
        try:
            origens = self.headers.get_all("Origin") or []
            if any(origem not in ORIGENS for origem in origens):
                raise Recusa(403, "Origem não autorizada.")
            comprimentos = self.headers.get_all("Content-Length") or ["0"]
            if (len(comprimentos) != 1 or not re.fullmatch(r"[0-9]+", comprimentos[0])
                    or self.headers.get("Transfer-Encoding") is not None):
                raise Recusa(400, "Pedido mal formado.")
            try:
                tamanho = int(comprimentos[0])
            except ValueError:
                raise Recusa(400, "Pedido mal formado.") from None
            self._responder(200, acao(tamanho))
        except Recusa as e:
            if e.codigo in RECUSAS_REGISTRADAS and (e.codigo != 404 or rota != "/"):
                _registrar_recusa(self._ip(), rota, e.codigo)
            self._responder(e.codigo, e.corpo)
        except Exception as e:
            print(f"[portal] erro em {self.command} {rota}: {type(e).__name__}", flush=True)
            self._responder(500, {"erro": "O serviço teve um problema. Tente de novo em alguns minutos."})

    def _json(self, tamanho):
        if tamanho < 0:
            raise Recusa(400, "O requerimento não veio no formato esperado.")
        if tamanho > MAX_JSON:
            raise Recusa(413, "Requerimento grande demais.")
        try:
            corpo = self.rfile.read(tamanho)
            self._prazo.cancel()                 # recebido: o prazo é da conexão, não do trabalho do servidor
            return json.loads(corpo or b"{}")
        except ValueError:
            raise Recusa(400, "O requerimento não veio no formato esperado.") from None

    def do_OPTIONS(self):
        self._responder(204, b"")

    def do_GET(self):
        arquivo, tipo = ESTATICOS.get(urlsplit(self.path).path, (None, None))
        if not arquivo or not (PAGINA / arquivo).exists():
            return self._responder(404, {"erro": "Não encontrado."})
        dados = (PAGINA / arquivo).read_bytes()
        if arquivo == "index.html":                             # servida daqui, a página envia para este mesmo serviço
            dados = dados.replace(b'<script src="motor.js">', b'<script>window.PORTAL_API = "";</script><script src="motor.js">', 1)
        self._responder(200, dados, tipo)

    def do_POST(self):
        partes = urlsplit(self.path).path.strip("/").split("/")
        if partes == ["pedidos"]:
            return self._atender(lambda t: criar_pedido(self._json(t), self._ip()))
        if len(partes) == 3 and partes[0] == "pedidos" and partes[2] == "enviar":
            return self._atender(lambda t: enviar_pedido(partes[1], self.headers.get("X-Pedido-Token"), self._ip()),
                                 "/pedidos/ID/enviar")
        self._atender(self._rota_inexistente, "/")

    @staticmethod
    def _rota_inexistente(tamanho):
        raise Recusa(404, "Não encontrado.")

    def do_PUT(self):
        url = urlsplit(self.path)
        partes = url.path.strip("/").split("/")
        if len(partes) != 5 or partes[0] != "pedidos" or partes[2] != "arquivos":
            return self._atender(self._rota_inexistente, "/")

        def acao(tamanho):
            try:
                q = parse_qs(url.query, max_num_fields=16)
                n, pos, total = int(partes[4]), int(q["pos"][0]), int(q["total"][0])
                nome = q["nome"][0]
            except (KeyError, ValueError):
                raise Recusa(400, "Pedido de envio de arquivo incompleto.") from None
            if 0 < tamanho <= MAX_PARTE:
                restante = self._inicio + self.timeout + tamanho / (50 * 1024) - time.monotonic()
                self._prazo.cancel()
                self._prazo = threading.Timer(restante, self._encerrar)
                self._prazo.start()
            return receber_parte(partes[1], self.headers.get("X-Pedido-Token"), partes[3], n, pos,
                                 total, nome, _Corpo(self.rfile, tamanho, self._prazo), tamanho)
        self._atender(acao, "/pedidos/ID/arquivos/DOC/N")


class ServidorPortal(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, endereco, atendente):
        self.vagas = threading.BoundedSemaphore(MAX_SIMULTANEAS)
        super().__init__(endereco, atendente)

    def process_request(self, request, client_address):
        if self.vagas.acquire(blocking=False):
            try:
                return super().process_request(request, client_address)
            except Exception:
                self.vagas.release()
                raise
        # Rejeita antes de criar uma thread ou esperar pelos cabeçalhos do cliente.
        dados = b'{"erro":"O portal esta ocupado. Tente de novo em instantes."}'
        cabecalhos = {**CABECALHOS_SEGURANCA, "Cache-Control": "no-store", "Connection": "close",
                      "Content-Type": "application/json; charset=utf-8", "Content-Length": str(len(dados))}
        resposta = "HTTP/1.1 503 Service Unavailable\r\n" + "".join(f"{k}: {v}\r\n" for k, v in cabecalhos.items())
        try:
            request.settimeout(0.1)
            request.sendall(resposta.encode("ascii") + b"\r\n" + dados)
        except OSError:
            pass
        finally:
            self.shutdown_request(request)
            _registrar_recusa(_normalizar_ip(client_address[0]), "/", 503)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.vagas.release()


def consertar_permissoes():
    if PASTA.is_symlink() or not PASTA.exists():
        return
    for raiz, _, arquivos in os.walk(PASTA):
        pasta = Path(raiz)
        pasta.chmod(0o700)
        for nome in arquivos:
            arquivo = pasta / nome
            if not arquivo.is_symlink() and arquivo.is_file():
                arquivo.chmod(0o600)


def servir(porta=8787, endereco="127.0.0.1"):
    os.umask(0o077)
    consertar_permissoes()
    return ServidorPortal((endereco, porta), Atendente)


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] != "servir":
        print(__doc__)
        sys.exit(1)
    s = servir(int(sys.argv[2]) if len(sys.argv) > 2 else 8787)
    print(f"[portal] recebendo pedidos em http://127.0.0.1:{s.server_address[1]}", flush=True)
    s.serve_forever()
