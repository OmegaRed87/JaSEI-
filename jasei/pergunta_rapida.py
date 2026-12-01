"""Triagem de perguntas normativas e filtragem das respostas em streaming."""

import re
import unicodedata

from sei_texto import so_digitos
from sei_visibilidade import NUMERO_SEI

_SINAL_DE_PROCESSO = re.compile(
    r"\d{7,}|/p_|\bsei\s*(?:n(?:\s*[º°.]|o\b|umero\b)|(?=\d))"
    r"|\b(?:processos?|caixas?|andamentos?|tramitac(?:ao|oes)|tramita(?:ndo|m)"
    r"|atribuid[oa]s?|pendentes?|prazo[s]?\s+vencid[oa]s?|parad[oa]s?"
    r"|quant[oa]s|quantidade|totais|total|listas?|listar|liste|relacao"
    r"|dirppo|gerest|gercon|geraam|tcm|procuradoria|interessad[oa]s?"
    r"|requerentes?|empreendimentos?|medic(?:ao|oes)"
    r"|despachos?|pareceres|parecer|oficios?|memorandos?|contratos?|licitac(?:ao|oes)|projetos?|empresas?"
    r"|alvaras?|embargos?|notificac(?:ao|oes)|requerimentos?|vistorias?|corredor)\b"
    r"|\b(?:da\s+semad|do\s+mp|ministerio\s+publico|orcamento\s+do"
    r"|situacao\s+d[oa]|(?:na|no|em)\s+(?:semad|mp|seinfra))\b"
    r"|\b(?:contrato|licitacao)\s+(?:n(?:\s*[º°.]|o\b|umero\b)|\d)"
    r"|\bmeus\b(?!\s+estudos\b)"
    r"|\bloteamento\s+(?!(?:e|em|de|do|da|ser|deve|pode|precisa|urbano|"
    r"urbana|regular|irregular)\b)[a-z]"
)
_SINAL_NORMATIVO = re.compile(
    r"\b(?:normas?|leis?|decretos?|regimentos?|codigos?|manua(?:l|is)"
    r"|portarias?|resoluc(?:ao|oes)|art(?:igo)?s?"
    r"|obrigac(?:ao|oes)|obrigatori[oa]s?|afastamentos?|licenciamento\s+ambiental"
    r"|(?:largura|altura|distancia|declividade)\s+(?:minima|maxima)"
    r"|requisitos?|criterios?)\b"
)


def so_normas(pergunta: str) -> bool:
    """Indica se há assunto normativo e nenhum indício de consulta às caixas."""
    normalizada = unicodedata.normalize("NFD", pergunta.casefold())
    normalizada = "".join(c for c in normalizada if not unicodedata.combining(c))
    return (
        NUMERO_SEI.search(normalizada) is None
        and _SINAL_DE_PROCESSO.search(normalizada) is None
        and _SINAL_NORMATIVO.search(normalizada) is not None
    )


_NUMERO_COM_SEPARADORES = re.compile(r"\d+(?:[._/\s\-–—]+\d+)*")
_PARTES_NUMERICAS = re.compile(r"[^\s/–—]+")   # partes entre espaço, "/" e travessões: pega "26.18.000000002/2026"
_SEPARADORES = "._/-–—"
_SUBSTITUICAO = "[processo não disponível]"


class FiltroParcial:
    """Retém números em formação e mascara identificadores ocultos."""

    def __init__(self, ocultos: set[str]):
        self._texto = ""
        self._ocultos = frozenset(ocultos)
        self._fragmentos = {
            fragmento
            for numero in self._ocultos
            for tamanho in range(8, len(numero) + 1)
            for fragmento in (numero[:tamanho], numero[-tamanho:])
        }
        self._limite = 0
        self._seguro = ""

    def adicionar(self, delta: str):
        self._texto += delta

    def _mascarar_sequencia(self, trecho: re.Match) -> str:
        texto = trecho[0]
        if so_digitos(texto) in self._fragmentos:
            return _SUBSTITUICAO

        # Uma quebra de linha pode dividir o número ou separar números distintos.
        # Procura candidatos inteiros entre separadores de espaço.
        partes = list(_PARTES_NUMERICAS.finditer(texto))
        digitos_por_parte = [so_digitos(parte[0]) for parte in partes]
        substituicoes = []
        for inicio, parte in enumerate(partes):
            digitos = ""
            for fim in range(inicio, min(inicio + 17, len(partes))):
                digitos += digitos_por_parte[fim]
                if len(digitos) > 17:
                    break
                if digitos in self._fragmentos:
                    fim_trecho = partes[fim].end()
                    if substituicoes and parte.start() < substituicoes[-1][1]:
                        inicio_anterior, fim_anterior = substituicoes[-1]
                        substituicoes[-1] = (inicio_anterior, max(fim_anterior, fim_trecho))
                    else:
                        substituicoes.append((parte.start(), fim_trecho))

        blocos = []
        cursor = 0
        for inicio, fim in substituicoes:
            blocos.extend((texto[cursor:inicio], _SUBSTITUICAO))
            cursor = fim
        blocos.append(texto[cursor:])
        return "".join(blocos)

    def _filtrar(self, texto: str) -> str:
        if not self._ocultos:
            return texto
        texto = _NUMERO_COM_SEPARADORES.sub(self._mascarar_sequencia, texto)
        return NUMERO_SEI.sub(
            lambda numero: (
                _SUBSTITUICAO if so_digitos(numero[0]) in self._ocultos else numero[0]
            ),
            texto,
        )

    def seguro(self) -> str:
        limite = len(self._texto)
        inicio = limite
        while inicio > self._limite:
            c = self._texto[inicio - 1]
            if not (c.isdecimal() or c.isspace() or c in _SEPARADORES):
                break
            inicio -= 1
            if c.isdecimal():
                limite = inicio
        if limite != self._limite:
            self._seguro += self._filtrar(self._texto[self._limite:limite])
            self._limite = limite
        return self._seguro

    def final(self) -> str:
        return self._filtrar(self._texto)

    def final_de(self, texto: str) -> str:
        """Filtra um texto avulso (ex.: o status "lendo …") com os mesmos ocultos."""
        return self._filtrar(texto)
