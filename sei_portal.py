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
from sei_arquivo import caminho_atomico
import hmac
import html
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
import unicodedata
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

BASE = Path.home() / "sei_coleta"
PASTA = BASE / "portal"
PAGINA = Path.home() / "portal-gerest"            # a página, servida também daqui (teste no próprio Pi)
ESTATICOS = {"/": ("index.html", "text/html; charset=utf-8"), "/motor.js": ("motor.js", "text/javascript; charset=utf-8"),
             "/marca_prefeitura.png": ("marca_prefeitura.png", "image/png")}
ORIGENS = {"https://omegared87.github.io"} | set(filter(None, os.environ.get("PORTAL_ORIGENS", "").split(",")))

MAX_JSON = 64 * 1024
MAX_PARTE = 32 * 1024 * 1024                      # por pedido HTTP (o túnel limita o tamanho de cada um)
MAX_ARQUIVO = 300 * 1024 * 1024
MAX_PEDIDO = 2 * 1024 * 1024 * 1024
MAX_POR_DOCUMENTO = 20                            # arquivos num mesmo campo
MAX_ABERTOS = 40                                  # pedidos em andamento ao mesmo tempo
MAX_POR_HORA = 10                                 # pedidos novos por endereço de rede
MAX_POR_DIA = 20                                  # pedidos completos por dia, de todos os endereços (cada um vira processo no SEI)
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

_trava = threading.Lock()                         # pedido.json e contagens: um de cada vez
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


def _doc(ident, nome, padrao, ext=("pdf",), varios=False, obrigatorio=True, restrito=False):
    return {"id": ident, "nome": nome, "padrao": padrao, "ext": list(ext), "varios": varios,
            "obrigatorio": obrigatorio, "restrito": restrito}


def documentos_esperados(p):
    """Os campos de documento que o pedido p tem de trazer, na ordem em que entram no processo."""
    predial = p["tipo"] == "predial"
    docs = []
    if p["reaprovacao"]:
        docs.append(_doc("justificativa", "Justificativa da reaprovação", "Justificativa da Reaprovação", ("pdf", "docx")))
    docs += [
        _doc("licenca", "Licença ambiental",
             "Licença Ambiental Prévia" if p["licenca"] == "previa" else "Licença Ambiental de Instalação"),
        _doc("identificacao", "Documento de identificação do proponente", "Identificação do Proponente", restrito=True),
        _doc("terreno", "Comprovante de propriedade ou posse do terreno", "Comprovante de Propriedade", restrito=True),
        _doc("procuracao", "Procuração", "Procuração", obrigatorio=False, restrito=True)]
    if p["servidao"]:
        docs += [_doc("termo", "Termo de Servidão", "Termo de Servidão", restrito=True),
                 _doc("area", "Comprovante de propriedade da área de servidão", "Comprovante da Área de Servidão", restrito=True)]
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


def _gravar(pasta, pedido, nome="pedido.json"):
    tmp = pasta / f"{nome}.tmp"
    tmp.write_text(json.dumps(pedido, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, pasta / nome)


def conferir_teto_do_dia():
    hoje = f"{datetime.now():%Y%m%d}-"
    if sum(1 for sub in ("fila", "abertos") for _ in (PASTA / sub).glob(hoje + "*")) >= MAX_POR_DIA:
        raise Recusa(429, "O limite diário de envios pelo portal foi atingido. Tente de novo amanhã.")


def criar_pedido(dados, ip):
    p = validar_pedido(dados)
    agora = time.time()
    with _trava:
        conferir_teto_do_dia()
        (PASTA / "recebendo").mkdir(parents=True, exist_ok=True)
        for velho in (PASTA / "recebendo").iterdir():          # envio abandonado não ocupa disco para sempre
            if agora - velho.stat().st_mtime > VALIDADE_ABERTO:
                shutil.rmtree(velho, ignore_errors=True)
        for chave in [origem for origem, datas in _novos.items() if not datas or agora - datas[-1] >= 3600]:
            _novos.pop(chave)
        recentes = [t for t in _novos.get(ip, []) if agora - t < 3600]
        if len(recentes) >= MAX_POR_HORA or sum(1 for _ in (PASTA / "recebendo").iterdir()) >= MAX_ABERTOS:
            raise Recusa(429, "Há muitos envios em andamento. Tente de novo em alguns minutos.")
        _novos[ip] = recentes + [agora]
        ident = f"{datetime.now():%Y%m%d}-{secrets.token_hex(4)}"
        pasta = PASTA / "recebendo" / ident
        pasta.mkdir()
        pedido = {"id": ident, "token": secrets.token_urlsafe(24), "estado": "recebendo", "ip": ip,
                  "criado_em": datetime.now().isoformat(timespec="seconds"), "requerimento": p, "arquivos": {}}
        _gravar(pasta, pedido)
    return {"id": ident, "token": pedido["token"], "documentos": documentos_esperados(p)}


def abrir_pedido(ident, token):
    """Pasta e dados de um pedido em andamento, conferido o token."""
    pasta = PASTA / "recebendo" / ident
    if not RE_ID.match(ident) or not (pasta / "pedido.json").exists():
        raise Recusa(404, "Envio não encontrado ou expirado. Recomece o envio.")
    pedido = _ler(pasta)
    if not hmac.compare_digest(pedido["token"], token or ""):
        raise Recusa(403, "Envio não autorizado.")
    return pasta, pedido


def receber_parte(ident, token, doc_id, n, pos, total, nome, entrada, tamanho):
    """Grava uma parte de um arquivo. Na última, confere e dá ao arquivo o nome padronizado."""
    with _trava:
        pasta, pedido = abrir_pedido(ident, token)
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
        chave = f"{doc_id}/{n}"
        parte = pasta / f".{doc_id}.{n}.parte"
        outros = sum(a["tamanho"] for c, a in pedido["arquivos"].items() if c != chave)
        outros += sum(f.stat().st_size for f in pasta.glob(".*.parte") if f != parte)   # envios ainda pela metade
        if outros + total > MAX_PEDIDO:
            raise Recusa(413, f"O pedido passa de {MAX_PEDIDO // 2**30} GB no total.")
        if pos == 0:
            parte.unlink(missing_ok=True)
        if pos != (parte.stat().st_size if parte.exists() else 0) or pos + tamanho > total:
            raise Recusa(409, f"{doc['nome']}: o envio do arquivo saiu de ordem. Tente de novo.")
        inicio = entrada.read(min(tamanho, 8)) if pos == 0 else b""
        if pos == 0 and not any(inicio.startswith(a) for a in ASSINATURAS[ext]):
            raise Recusa(415, f"{doc['nome']}: o conteúdo de {limpo(nome, 60)} não é um arquivo {ext.upper()} válido.")
        with open(parte, "ab") as f:
            f.write(inicio)
            falta = tamanho - len(inicio)
            while falta:
                bloco = entrada.read(min(falta, 256 * 1024))
                if not bloco:
                    raise Recusa(400, "A conexão caiu no meio do arquivo. Tente de novo.")
                f.write(bloco)
                falta -= len(bloco)
        if pos + tamanho < total:
            return {"recebido": pos + tamanho}
        final = f"{doc['padrao']} - {nome_de_arquivo(pedido['requerimento']['empreendimento'])}{f' {n + 1}' if n else ''}.{ext}"
        antigo = pedido["arquivos"].get(chave)
        if antigo:
            (pasta / antigo["arquivo"]).unlink(missing_ok=True)
        usados = {a["arquivo"] for c, a in pedido["arquivos"].items() if c != chave}
        base, k = final[:-len(ext) - 1], 2
        while final in usados:                                 # outro campo com o mesmo nome padronizado
            final, k = f"{base} ({k}).{ext}", k + 1
        os.replace(parte, pasta / final)
        pedido["arquivos"][chave] = {"documento": doc_id, "arquivo": final, "original": limpo(nome, 120),
                                     "tamanho": total, "restrito": doc["restrito"]}
        _gravar(pasta, pedido)
        return {"recebido": total, "arquivo": final}


def enviar_pedido(ident, token):
    """Fecha o pedido: só passa para a fila com todos os documentos obrigatórios."""
    with _trava:
        pasta, pedido = abrir_pedido(ident, token)
        tem = {a["documento"] for a in pedido["arquivos"].values()}
        faltam = [d["nome"] for d in documentos_esperados(pedido["requerimento"]) if d["obrigatorio"] and d["id"] not in tem]
        if not any(campo.startswith("art-") for campo in tem):
            faltam.append("ART ou RRT (ao menos uma)")
        conferir_teto_do_dia()
        if faltam:
            raise Recusa(422, "Faltam documentos obrigatórios.", pendencias=faltam)
        for sobra in pasta.glob(".*.parte"):
            sobra.unlink(missing_ok=True)
        # reaprovação não abre sozinha: um analista confere antes o processo original
        pedido.update(estado="aguardando_analista" if pedido["requerimento"]["reaprovacao"] else "aguardando_admin",
                      recebido_em=datetime.now().isoformat(timespec="seconds"))
        _gravar(pasta, pedido)
        (PASTA / "fila").mkdir(parents=True, exist_ok=True)
        os.replace(pasta, PASTA / "fila" / ident)
    return {"protocolo": ident.upper(), "recebido_em": pedido["recebido_em"], "documentos": len(pedido["arquivos"])}


# ------------------------------------------------------------ da fila ao processo no SEI (usado pelo robô)
def aprovar(ident, quem):
    """Libera para abertura um pedido que aguarda a decisão do administrador."""
    if not isinstance(ident, str) or not RE_ID.fullmatch(ident):
        return None
    pasta = PASTA / "fila" / ident
    with _trava:
        try:
            pedido = _ler(pasta)
        except FileNotFoundError:
            return None
        if pedido.get("estado") != "aguardando_admin":
            return None
        pedido.update(estado="recebido", aprovado_por=quem, aprovado_em=datetime.now().isoformat(timespec="seconds"))
        _gravar(pasta, pedido)
        return pedido


def recusar(ident, quem):
    """Arquiva com os documentos um pedido que aguarda a decisão do administrador."""
    if not isinstance(ident, str) or not RE_ID.fullmatch(ident):
        return None
    pasta = PASTA / "fila" / ident
    with _trava:
        try:
            pedido = _ler(pasta)
        except FileNotFoundError:
            return None
        if pedido.get("estado") != "aguardando_admin":
            return None
        destino = PASTA / "recusados"
        destino.mkdir(parents=True, exist_ok=True)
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
        novo.setdefault("numero", pedido["processo_sei"])
    hoje = datetime.now().strftime("%d/%m/%Y")
    requerimento = gerar_requerimento(pasta)
    docs = [{"arquivo": requerimento, "caminho": str(pasta / requerimento), "tipo_sei": "Requerimento", "nome_arvore": "",
             "formato": "nato-digital", "nivel": "Restrito", "data": hoje}]
    varias_art = sum(1 for a in pedido["arquivos"].values() if a["documento"].startswith("art-")) > 1
    ordem = {d["id"]: i for i, d in enumerate(documentos_esperados(p))}
    for chave, a in sorted(pedido["arquivos"].items(), key=lambda x: (ordem.get(x[1]["documento"], 99), int(x[0].split("/")[1]))):
        campo = a["documento"]
        tipo, numero = nome_no_sei(campo, int(chave.split("/")[1]), a["arquivo"], p, varias_art)
        docs.append({"arquivo": a["arquivo"], "caminho": str(pasta / a["arquivo"]), "tipo_sei": tipo, "nome_arvore": numero,
                     "formato": "digitalizado" if campo in DIGITALIZADOS else "nato-digital",
                     "nivel": "Restrito" if a["restrito"] else "Público", "data": hoje})
    novo.update({"id": pedido["id"], "tipo_processo": TIPO_PROCESSO, "assunto": ASSUNTO, "interessado": p["nome"],
                 "especificacao": f"Análise de Empreendimentos - {p['empreendimento']}"[:100], "classificacao": docs})
    _gravar(pasta, novo, "novo.json")
    return arq


def anotar(pasta, **campos):
    """Atualiza pedido.json (estado, tentativas, número do processo…)."""
    with _trava:
        pedido = _ler(pasta)
        pedido.update(campos)
        _gravar(pasta, pedido)
    return pedido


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
    anotar(pasta, estado="aberto", processo_sei=numero, aberto_em=datetime.now().isoformat(timespec="seconds"))
    (PASTA / "abertos").mkdir(parents=True, exist_ok=True)
    destino = PASTA / "abertos" / pasta.name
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


class Atendente(BaseHTTPRequestHandler):
    timeout = 120                                              # conexão parada não segura uma linha para sempre

    def log_message(self, *a):
        pass

    def _ip(self):
        if self.client_address[0] in ("127.0.0.1", "::1"):      # atrás do túnel, o endereço real vem no cabeçalho
            # só o último item do X-Forwarded-For é do túnel (Tailscale Funnel); o resto, e o CF-Connecting-IP, quem pede escolhe
            real = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
            if real:
                return real[:64]
        return self.client_address[0]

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
        self.end_headers()
        self.wfile.write(dados)

    def _atender(self, acao):
        self._lido = 0
        try:
            tamanho = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._responder(400, {"erro": "Pedido mal formado."})
        if tamanho < 0:
            return self._responder(400, {"erro": "Pedido mal formado."})
        try:
            self._responder(200, acao(tamanho))
        except Recusa as e:
            resto = tamanho - self._lido                       # lê o que sobrou para a página receber a resposta
            if 0 < resto <= MAX_PARTE:
                try:
                    while resto:
                        bloco = self.rfile.read(min(resto, 256 * 1024))
                        if not bloco:
                            break
                        resto -= len(bloco)
                except OSError:
                    pass
            self._responder(e.codigo, e.corpo)
        except Exception as e:                                 # nada do erro interno vai para fora
            print(f"[portal] erro em {self.command} {self.path.split('?')[0]}: {type(e).__name__}: {e}", flush=True)
            self._responder(500, {"erro": "O serviço teve um problema. Tente de novo em alguns minutos."})

    def _json(self, tamanho):
        if tamanho < 0:
            raise Recusa(400, "O requerimento não veio no formato esperado.")
        if tamanho > MAX_JSON:
            raise Recusa(413, "Requerimento grande demais.")
        self._lido = tamanho
        try:
            return json.loads(self.rfile.read(tamanho) or b"{}")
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
            return self._atender(lambda t: enviar_pedido(partes[1], self.headers.get("X-Pedido-Token")))
        self._responder(404, {"erro": "Não encontrado."})

    def do_PUT(self):
        url = urlsplit(self.path)
        partes, q = url.path.strip("/").split("/"), parse_qs(url.query)
        if len(partes) != 5 or partes[0] != "pedidos" or partes[2] != "arquivos":
            return self._responder(404, {"erro": "Não encontrado."})

        def acao(tamanho):
            try:
                n, pos, total = int(partes[4]), int(q["pos"][0]), int(q["total"][0])
                nome = q["nome"][0]
            except (KeyError, ValueError):
                raise Recusa(400, "Pedido de envio de arquivo incompleto.") from None
            if not 0 < tamanho <= MAX_PARTE:
                raise Recusa(413, "Parte do arquivo grande demais.")

            token = self.headers.get("X-Pedido-Token")
            with _trava:
                abrir_pedido(partes[1], token)
            # Lê a rede antes de tomar a trava de disco, sem acumular o corpo em memória.
            with tempfile.TemporaryFile() as entrada:
                while self._lido < tamanho:
                    bloco = self.rfile.read(min(tamanho - self._lido, 256 * 1024))
                    if not bloco:
                        raise Recusa(400, "A conexão caiu no meio do arquivo. Tente de novo.")
                    self._lido += len(bloco)
                    entrada.write(bloco)
                entrada.seek(0)
                return receber_parte(partes[1], token, partes[3], n, pos, total, nome, entrada, tamanho)
        self._atender(acao)


def servir(porta=8787, endereco="127.0.0.1"):
    servidor = ThreadingHTTPServer((endereco, porta), Atendente)
    servidor.daemon_threads = True
    return servidor


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] != "servir":
        print(__doc__)
        sys.exit(1)
    s = servir(int(sys.argv[2]) if len(sys.argv) > 2 else 8787)
    print(f"[portal] recebendo pedidos em http://127.0.0.1:{s.server_address[1]}", flush=True)
    s.serve_forever()
