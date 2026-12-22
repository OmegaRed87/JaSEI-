"""Apresentação dos quadros gerados pelo Já SEI! e da cópia destinada ao PDF."""
from pathlib import Path
from textwrap import wrap

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


DINHEIRO = "[$-416]#,##0.00"
PERCENTUAL = "[$-416]0.00%"
ANEXOS = {"onerado": "Anexo V   |   Orçamento onerado",
          "desonerado": "Anexo V   |   Orçamento desonerado",
          "memoria": "Anexo VIII   |   Memória de cálculo"}
LARGURAS = {
    "Orçamento": (24, 14, 14, 17, 53, 8, 13, 15, 11, 15, 18, 12, 24, 20),
    "Memorial": (20, 13, 17, 47, 16, 12, 9, 10, 12, 16, 13, 22, 12, 12, 15, 16),
    "Composições": (24, 16, 49, 9, 14, 16, 17, 29, 35),
    "ABC": (28, 78, 19, 18),
    "BDI": (38, 16, 16, 62, 28, 15),
}


def _altura(texto, largura):
    largura = max(5, int(largura * 0.80))
    linhas = sum(max(1, len(wrap(t, largura))) for t in texto.splitlines())
    return min(405, 8 + 16 * linhas)


def fonte_documento(valor):
    """O caminho local completo fica no registro interno da montagem."""
    if isinstance(valor, (str, Path)) and Path(valor).is_absolute():
        return Path(valor).name
    return valor


def _pagina(ws, meta):
    ws.page_margins.left = ws.page_margins.right = 0.33
    ws.page_margins.top, ws.page_margins.bottom = 0.64, 0.53
    ws.page_margins.header = ws.page_margins.footer = 0.24
    ws.print_options.horizontalCentered = True
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.oddHeader.left.text = ANEXOS[meta["papel"]]
    ws.oddHeader.right.text = ws.title
    ws.oddFooter.left.text = f"Processo {meta['numero']}   |   R{meta['rev']}"
    ws.oddFooter.right.text = "Página &P de &N"
    if meta["papel"] != "memoria":
        ws.oddFooter.center.text = "Valores em R$"
    for faixa, tamanho in ((ws.oddHeader, 10), (ws.oddFooter, 9)):
        for item in (faixa.left, faixa.right):
            item.color = "24496A"
            item.size = tamanho


def _titulo_orcamento(ws):
    # A coluna A contém os identificadores internos e fica fora da impressão.
    if ws["A2"].value != "ID" or ws["E2"].value != "Descrição dos serviços":
        return
    if not ws["B1"].value and ws["A1"].data_type == "s":
        ws["B1"].value, ws["B1"].data_type = ws["A1"].value, "s"
        ws["A1"].value = None
    if not ws["B1"].value or any(c.value is not None for c in ws[1][2:14]):
        return
    ws.merge_cells("B1:N1")
    c = ws["B1"]
    c.font = Font(size=16, bold=True, color="FFFFFF")
    c.fill = PatternFill("solid", fgColor="16364E")
    c.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
    ws.row_dimensions[1].height = max(40, _altura(str(c.value), 145) * 1.4)


def formatar(wb, meta, *, copia_pdf=False, descricoes_abc=None):
    """Preserva todas as fórmulas e as posições das células que recebem devoluções."""
    if meta["papel"] not in ANEXOS:
        return
    orc = wb["Orçamento"] if "Orçamento" in wb else None
    pendente = orc is not None and orc.cell(orc.max_row, 5).value == "TOTAL PENDENTE"
    for ws in wb:
        nome = ws.title
        if nome not in LARGURAS and nome not in ("Mapa", "Cronograma"):
            continue
        if copia_pdf and nome in ("Mapa", "Composições") and ws.max_row <= 1:
            ws.sheet_state = "hidden"
            ws.print_area = []
            continue
        _pagina(ws, meta)
        if nome == "Orçamento":
            _titulo_orcamento(ws)
        larguras = LARGURAS.get(nome, ())
        if nome == "Cronograma":
            larguras = (31, 30, *([16] * (ws.max_column - 2)))
        for i, largura in enumerate(larguras, 1):
            ws.column_dimensions[get_column_letter(i)].width = largura
        inicio = 3 if nome in ("Orçamento", "Cronograma") else 2
        ws.row_dimensions[inicio - 1].height = 40
        max_col = len(larguras) or 12
        for n, linha in enumerate(ws.iter_rows(min_row=inicio, max_col=max_col), inicio):
            altura = 26
            for c in linha:
                if c.value is None:
                    continue
                if nome == "BDI" and c.column == 4 and c.data_type == "s":
                    c.value, c.data_type = fonte_documento(c.value), "s"
                if (nome == "Orçamento" and c.column in (8, 10, 11)
                        or nome == "Cronograma" and c.column >= 3
                        or nome == "ABC" and c.column == 3
                        or nome == "Mapa" and c.column == 6
                        or nome == "Composições" and c.column in (6, 7)):
                    c.number_format = DINHEIRO
                    if pendente and (nome == "Orçamento" and c.column == 11 or nome in ("ABC", "Cronograma")):
                        # As fórmulas continuam numéricas para a conferência pelo Calc.
                        c.number_format = f'{DINHEIRO};-{DINHEIRO};"Pendente"'
                elif (nome == "Orçamento" and c.column == 9) or (nome == "ABC" and c.column == 4):
                    c.number_format = PERCENTUAL
                elif nome == "BDI" and c.column == 2 and "%" in c.number_format:
                    c.number_format = PERCENTUAL
                texto = c.value if c.data_type == "s" else None
                if nome == "ABC" and c.column == 2 and c.data_type == "f":
                    texto = (descricoes_abc or {}).get(n, "")
                    if not texto:
                        altura = max(altura, 56)
                if isinstance(texto, str):
                    largura = ws.column_dimensions[c.column_letter].width
                    altura = max(altura, _altura(texto, largura))
                    central = nome == "Orçamento" and c.column in (6, 12)
                    c.alignment = Alignment(vertical="center", wrap_text=True,
                                            horizontal="center" if central else "left")
                else:
                    c.alignment = Alignment(vertical="center", horizontal="right")
            ws.row_dimensions[n].height = altura
