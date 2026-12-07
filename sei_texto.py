"""Funções de texto usadas por vários módulos do Já SEI! (antes copiadas, idênticas, em cada um)."""
import re


def so_digitos(texto):
    return re.sub(r"\D", "", texto or "")


def slug(texto):
    return re.sub(r"[^\w\-]+", "_", texto, flags=re.UNICODE).strip("_")[:80]


def documento_interno(doc):
    if "interno" in doc:
        return doc["interno"]
    icones = [x.get("src", "") for x in doc.get("icone", [])
              if not re.search(r"(join|line|plus|minus)\w*\.gif", x.get("src", ""))]
    if icones:
        return "documento_interno" in icones[0] or "documento_cancelado" in icones[0]
    return None


def documento_editavel(doc):
    """Documento interno sem assinatura, com acesso para leitura."""
    if (doc.get("assinado") or doc.get("assinado_arvore") or doc.get("riscado") or doc.get("pular")
            or doc.get("pulado") or doc.get("tipo") == "cancelado"):
        return False
    situacao = doc.get("situacao") or doc.get("situacao_arvore")
    if situacao == "sigiloso" or (situacao == "sem_assinatura" and doc.get("tipo") in
                                  ("fora_do_pdf", "sem_acesso", "nao_abriu")):
        return False
    interno = documento_interno(doc)
    return interno if interno is not None else doc.get("tipo") in ("html", "pdf_processo")
