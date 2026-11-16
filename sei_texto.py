"""Funções de texto usadas por vários módulos do Já SEI! (antes copiadas, idênticas, em cada um)."""
import re


def so_digitos(texto):
    return re.sub(r"\D", "", texto or "")


def slug(texto):
    return re.sub(r"[^\w\-]+", "_", texto, flags=re.UNICODE).strip("_")[:80]
