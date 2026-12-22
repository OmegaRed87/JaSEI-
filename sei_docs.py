#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_docs.py - Localiza documentos de um processo já coletado e prepara o arquivo
para o robô do Telegram. Não abre o SEI.

  python sei_docs.py listar   NUMERO              lista os documentos (JSON)
  python sei_docs.py procurar NUMERO TERMO...     ex.: despacho 466 | 11638599 | 12 | planta
  python sei_docs.py extrair  NUMERO ORDEM        recorta o documento do PDF do processo já baixado
  python sei_docs.py preparar ARQUIVO             divide PDFs grandes para caber no Telegram
  python sei_docs.py pdf_de_html ARQUIVO.html     documento nativo do SEI (HTML) em PDF

Sempre responde em JSON (saída padrão). Quando o documento não está no PDF já
baixado, o robô pede ao sei_caixa.py --baixar-doc para abri-lo no SEI.
"""
from sei_arquivo import caminho_atomico
import hashlib
import json
import re
import shutil
import sys
import unicodedata
from pathlib import Path

BASE = Path.home() / "sei_coleta"
from sei_resumo import achar_pasta, formatar_numero, ler_json  # noqa: E402
import sei_unidades  # noqa: E402
from sei_texto import slug  # noqa: E402

LIMITE_MB = 45                  # o Telegram aceita arquivos de até 50 MB enviados por robô
LIDOS = ("pdf_processo", "html", "pdf", "doc", "docx", "odt", "rtf", "xls", "xlsx", "ods", "imagem_ocr")
INDISPONIVEIS = {"fora_do_pdf": "não incluído no PDF do SEI (em geral, de outra unidade e sem assinatura)",
                 "sem_acesso": "sem acesso para a unidade", "cancelado": "cancelado no SEI"}




def sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFD", (t or "").lower()) if unicodedata.category(c) != "Mn")


def numero_sei(texto):
    m = re.search(r"\((\d{6,})\)\s*$", texto or "")
    return m.group(1) if m else ""


def carregar(numero):
    pasta = achar_pasta(numero)
    if not pasta:
        return None, {}
    return pasta, ler_json(pasta / "dados.json")


def pdf_do_processo(reg):
    arq = BASE / "cache_pdf" / f"{slug(reg.get('numero', ''))}.pdf"
    return arq if arq.exists() else None


def descrever(reg, d, identidade=None):
    pdf = pdf_do_processo(reg)
    tipo = d.get("tipo", "")
    original = d.get("original", "")
    if tipo in INDISPONIVEIS:
        via = "indisponivel"
    elif original and Path(original).exists():
        via = "pdf_baixado"                      # arquivo original guardado na coleta: sai na hora
    elif (d.get("paginas_pdf") and pdf and eh_nativo(d)
          and (not d.get("pdf_sha256") or d["pdf_sha256"] == identidade)):
        via = "pdf_baixado"                      # nativo do SEI: recorte em PDF do processo, sem abrir o SEI
    else:
        via = "sei"                              # externo: busca no SEI o próprio arquivo (PDF, DWG, planilha…)
    return {"ordem": d.get("ordem"), "id": d.get("id", ""), "nome": d.get("nome", ""), "tipo": tipo,
            "numsei": numero_sei(d.get("nome", "")), "paginas_pdf": d.get("paginas_pdf", ""),
            "arquivo_txt": d.get("arquivo", ""), "via": via, "data": d.get("data", ""),
            "motivo": INDISPONIVEIS.get(tipo, d.get("motivo", "")),
            "desenho": categoria_atual(d) == "desenho",
            "folha_grande": bool(d.get("folha_grande")), "categoria": categoria_atual(d), "interno": d.get("interno"),
            "formato": d.get("formato", "") or ("pdf" if tipo in ("pdf_processo", "pdf", "digitalizado") else
                                                "html" if tipo == "html" else ""),
            "tamanho": d.get("tamanho", 0), "imagens": d.get("imagens", []), "original": original,
            "assinado": d.get("assinado"), "unidade": d.get("unidade_geradora", "")}


def categoria_atual(d):
    """A mesma categoria que o cartão usa (sei_resumo.categoria_de): nome, formato, folha e ícone da árvore."""
    return __import__("sei_classes").categoria(d.get("nome", ""), d.get("formato", ""),
                                               bool(d.get("folha_grande", d.get("desenho"))), d.get("interno"))


def listar(numero):
    pasta, reg = carregar(numero)
    if not pasta:
        return {"erro": f"Processo {formatar_numero(numero)} não encontrado nas coletas."}
    docs = reg.get("documentos", [])
    pdf = pdf_do_processo(reg)
    identidade = None
    if pdf and any(d.get("pdf_sha256") for d in docs):
        try:
            with pdf.open("rb") as f:
                identidade = hashlib.file_digest(f, "sha256").hexdigest()
        except OSError:
            pass
    return {"numero": reg.get("numero", ""), "pasta": str(pasta),
            "documentos": [descrever(reg, d, identidade) for d in docs]}


def procurar(numero, termo):
    """Por ordem na árvore (até 3 dígitos), por número SEI (6+ dígitos) ou por palavras do
    nome; se nenhum nome bater, procura as palavras no início do texto do documento."""
    lst = listar(numero)
    if "erro" in lst:
        return lst
    docs, termo = lst["documentos"], (termo or "").strip()
    if not termo:
        return {**lst, "achados": []}
    achados = []
    if re.fullmatch(r"\d{1,3}", termo):
        achados = [d for d in docs if str(d["ordem"]) == termo]
    elif re.fullmatch(r"\d{6,}", termo):
        achados = [d for d in docs if d["numsei"] == termo or termo in d["nome"]]
    if not achados and not re.fullmatch(r"\d{6,}", termo):   # número curto sem ordem igual cai nas palavras ("Despacho 466")
        palavras = [p for p in re.split(r"[\s,;]+", sem_acento(termo)) if p]
        achados = [d for d in docs if all(p in sem_acento(d["nome"]) for p in palavras)]
        if not achados:
            for d in docs:
                arq = Path(lst["pasta"]) / "documentos" / d["arquivo_txt"]
                try:
                    inicio = sem_acento(arq.read_text(encoding="utf-8")[:2500])
                except Exception:
                    continue
                if all(p in inicio for p in palavras):
                    achados.append({**d, "achado_no_texto": True})
    return {**lst, "achados": achados}


def dividir_pdf(arq, limite=None):
    """Divide um PDF por páginas até cada parte caber no limite. Devolve (partes, erro)."""
    from pypdf import PdfReader, PdfWriter
    limite = limite or LIMITE_MB * 1_000_000
    leitor = PdfReader(str(arq))
    n = len(leitor.pages)
    pendentes, partes = [(0, n)], []
    while pendentes:
        ini, fim = pendentes.pop(0)
        w = PdfWriter()
        for i in range(ini, fim):
            w.add_page(leitor.pages[i])
        destino = arq.with_name(f"{arq.stem}_pag{ini + 1}-{fim}.pdf")
        with caminho_atomico(destino) as temporario, temporario.open("wb") as f:
            w.write(f)
        if destino.stat().st_size <= limite:
            partes.append((ini, destino))
        elif fim - ini == 1:
            destino.unlink()
            for _, q in partes:
                q.unlink(missing_ok=True)
            return [], f"a página {ini + 1} sozinha tem mais de {LIMITE_MB} MB"
        else:
            destino.unlink()
            meio = (ini + fim) // 2
            pendentes[:0] = [(ini, meio), (meio, fim)]
    return [str(p) for _, p in sorted(partes)], ""


def preparar(caminho):
    arq = Path(caminho)
    if not arq.exists():
        return {"erro": "arquivo não encontrado"}
    if arq.stat().st_size <= LIMITE_MB * 1_000_000:
        return {"arquivos": [str(arq)]}
    if arq.suffix.lower() != ".pdf":
        return {"erro": f"arquivo de {arq.stat().st_size / 1e6:.0f} MB, acima do limite do Telegram "
                        f"(50 MB), e não é PDF para dividir. Ele ficou salvo em {arq}"}
    partes, erro = dividir_pdf(arq)
    if erro:
        return {"erro": f"{erro}; o arquivo inteiro ficou salvo em {arq}"}
    return {"arquivos": partes, "dividido": True}


META_CHARSET = re.compile(r"(?is)<meta\b[^>]*charset[^>]*>")
MOJIBAKE = re.compile(r"Ã[\x80-\xbf¡-¿]|Â[º°ª§\xa0]")


def utf8_sem_mojibake(html):
    """O SEI declara ISO-8859-1 na página, mas o Chrome entrega o texto já em Unicode e o arquivo é gravado
    em UTF-8: com a declaração antiga, "Goiânia" virava "GoiÃ¢nia". Troca a declaração por UTF-8 e, se o
    texto já veio estragado, desfaz a dupla codificação."""
    html = META_CHARSET.sub("", html)
    if len(MOJIBAKE.findall(html)) >= 3:
        try:
            html = html.encode("latin-1", errors="strict").decode("utf-8", errors="strict")
        except (UnicodeEncodeError, UnicodeDecodeError):
            html = re.sub(r"[ÃÂ][\x80-\xbf¡-ÿ]", lambda m: _desfaz(m.group(0)), html)
    return re.sub(r"(?i)<head\b[^>]*>", lambda m: m.group(0) + '<meta charset="utf-8">', html, count=1)


def _desfaz(par):
    try:
        return par.encode("latin-1").decode("utf-8")
    except Exception:
        return par


def html_para_pdf(caminho):
    """Converte a página HTML de um documento nativo do SEI em PDF (A4), com o PyMuPDF (já instalado para a
    leitura dos PDFs). Tira scripts, estilos externos e formulários; mantém texto, tabelas e imagens embutidas.
    Devolve o caminho do PDF ou None (aí o robô envia o HTML)."""
    arq = Path(caminho)
    try:
        import pymupdf as fitz
        html = utf8_sem_mojibake(arq.read_text(encoding="utf-8", errors="ignore"))
        html = re.sub(r"(?is)<(script|noscript|iframe|form|button|select)\b.*?</\1>", "", html)
        html = re.sub(r"(?is)<link\b[^>]*>", "", html)
        html = re.sub(r"(?is)<img\b(?![^>]*src=[\"']data:)[^>]*>", "", html)   # imagens externas não carregam
        css = ("body{font-family:sans-serif;font-size:11pt;line-height:1.3} table{border-collapse:collapse} "
               "td,th{border:0.5pt solid #999;padding:2pt 4pt;vertical-align:top} p{margin:0 0 6pt 0}")
        story = fitz.Story(html=html, user_css=css)
        saida = arq.with_suffix(".pdf")
        with caminho_atomico(saida) as temporario:
            writer = fitz.DocumentWriter(str(temporario))
            try:
                pagina = fitz.paper_rect("a4")
                area = pagina + (50, 50, -50, -50)
                mais, n = 1, 0
                while mais and n < 300:
                    dev = writer.begin_page(pagina)
                    mais, _ = story.place(area)
                    story.draw(dev)
                    writer.end_page()
                    n += 1
            finally:
                writer.close()
            if mais or temporario.stat().st_size <= 800:
                raise ValueError("PDF incompleto")
        return str(saida)
    except Exception:
        pass
    return None


def eh_nativo(d):
    """Documento feito no editor do SEI: ícone de documento interno na árvore ou, em coletas antigas, ato pelo nome."""
    if d.get("interno") is not None:
        return bool(d["interno"])
    return __import__("sei_classes").categoria(d.get("nome", "")) == "ato"


def extrair(numero, ordem):
    """Recorta as páginas do documento do PDF do processo já baixado (cache_pdf)."""
    from pypdf import PdfReader, PdfWriter
    pasta, reg = carregar(numero)
    if not pasta:
        return {"erro": f"Processo {formatar_numero(numero)} não encontrado nas coletas."}
    d = next((x for x in reg.get("documentos", []) if str(x.get("ordem")) == str(ordem)), None)
    if not d:
        return {"erro": f"documento {ordem} não existe nesse processo"}
    if d.get("original") and Path(d["original"]).exists():     # anexo guardado na coleta (PDF, DWG…)
        destino = sei_unidades.raiz() / "envios" / slug(reg["numero"])
        destino.mkdir(parents=True, exist_ok=True)
        ext = Path(d["original"]).suffix
        arq = destino / f"{d['ordem']:03d}_{slug(d['nome'])}{ext}"
        shutil.copyfile(d["original"], arq)          # sem carregar o anexo inteiro na RAM
        return {**preparar(arq), "nome": d["nome"], "paginas": "", "pdf_de": "coleta"}
    pdf = pdf_do_processo(reg)
    m = re.fullmatch(r"(\d+)-(\d+)", d.get("paginas_pdf") or "")
    if not (pdf and m):
        return {"erro": "documento fora do PDF já baixado", "via": "sei"}
    try:
        fonte = pdf.open("rb")
    except OSError:
        return {"erro": "Não consegui abrir o PDF do processo.", "via": "sei"}
    with fonte:
        if d.get("pdf_sha256") and hashlib.file_digest(fonte, "sha256").hexdigest() != d["pdf_sha256"]:
            return {"erro": "O PDF do processo mudou desde a coleta.", "via": "sei"}
        fonte.seek(0)
        leitor = PdfReader(fonte)
        ini, fim = int(m[1]), min(int(m[2]), len(leitor.pages))
        w = PdfWriter()
        for i in range(ini - 1, fim):
            w.add_page(leitor.pages[i])
    destino = sei_unidades.raiz() / "envios" / slug(reg["numero"])
    destino.mkdir(parents=True, exist_ok=True)
    arq = destino / f"{d['ordem']:03d}_{slug(d['nome'])}.pdf"
    with caminho_atomico(arq) as temporario, temporario.open("wb") as f:
        w.write(f)
    manifesto = ler_json(BASE / "cache_pdf" / f"{slug(reg['numero'])}.json")
    return {**preparar(arq), "nome": d["nome"], "paginas": f"{ini}-{fim}",
            "pdf_de": (manifesto.get("gerado_em") or "")[:16].replace("T", " ")}


if __name__ == "__main__":
    a = sys.argv[1:]
    try:
        if len(a) >= 2 and a[0] == "listar":
            r = listar(a[1])
        elif len(a) >= 2 and a[0] == "procurar":
            r = procurar(a[1], " ".join(a[2:]))
        elif len(a) == 3 and a[0] == "extrair":
            r = extrair(a[1], a[2])
        elif len(a) == 2 and a[0] == "preparar":
            r = preparar(a[1])
        elif len(a) == 2 and a[0] == "pdf_de_html":
            r = {"arquivo": html_para_pdf(a[1])}
        else:
            r = {"erro": __doc__.strip()}
    except Exception as e:
        r = {"erro": f"{type(e).__name__}: {e}"}
    print(json.dumps(r, ensure_ascii=False))
