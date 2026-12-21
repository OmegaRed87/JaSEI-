"""Modelos de entrada para o levantamento de edificações e infraestrutura."""
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation


def nome_modelo(infra):
    return "Quantitativos_infraestrutura.xlsx" if infra else "Quantitativos_edificacao.xlsx"


def modelo_quantitativos(destino, *, infra):
    """Uma aba, sem linhas de exemplo que possam entrar por acidente no orçamento."""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    livro = Workbook()
    aba = livro.active
    aba.title = "Quantitativos"
    livro.properties.creator = "Já SEI! • GERCON"
    tipo = "infraestrutura" if infra else "edificação"
    livro.properties.title = f"Levantamento de quantitativos de {tipo}"
    aba.freeze_panes = "D2"
    aba.sheet_properties.pageSetUpPr.fitToPage = True
    aba.sheet_properties.tabColor = "09786B"
    aba.page_setup.orientation = "landscape"
    aba.page_setup.paperSize = aba.PAPERSIZE_A3
    aba.page_setup.fitToWidth = 1
    aba.page_setup.fitToHeight = 0
    aba.print_title_rows = "1:1"
    aba.oddFooter.left.text = f"Já SEI!   |   Quantitativos de {tipo}"
    aba.oddFooter.right.text = "Página &P de &N"
    aba.sheet_view.zoomScale = 85
    aba.row_dimensions[1].height = 38
    sistemas = "SINAPI,SICRO,GOINFRA_INFRA" if infra else "SINAPI,GOINFRA_CIVIS,ORSE"
    colunas = [
        ("Item", 9, "Numeração opcional. Preencha uma linha para cada serviço e localização."),
        ("Lote" if infra else "Bloco", 16, "Identifique o lote ou bloco. Para um único bloco, escreva Único."),
        ("Disciplina" if infra else "Grupo", 23,
         "Use o nome da disciplina, como Drenagem ou Pavimentação." if infra else
         "Use um grupo de serviços, como Alvenaria ou Pintura."),
        ("Código", 16, "Opcional. Digite o código como texto para preservar os zeros à esquerda."),
        ("Tabela", 20, "Quando indicar uma referência, informe também a tabela e a descrição completa."),
        ("Descrição do serviço", 58, "Copie a descrição oficial, com material, dimensões e condições de execução."),
        ("Trecho" if infra else "Localização", 24, "Identifique o local exato para distinguir medições."),
        ("Unidade", 12, "Use a unidade da composição. Exemplos de unidades são m, m², m³, kg e un."),
        ("Projeto", 16, "Quantidade total prevista para o serviço na intervenção."),
        ("Executado", 16, "Quantidade já realizada no mesmo local, para conferência do saldo."),
        ("Saldo", 16, "Na retomada, preencha expressamente a quantidade a concluir. Use valores medidos."),
    ]
    for numero, (nome, largura, ajuda) in enumerate(colunas, 1):
        letra = get_column_letter(numero)
        aba.column_dimensions[letra].width = largura
        celula = aba.cell(1, numero, nome)
        cor = "183857" if numero <= 3 else "14586C" if numero <= 8 else "09786B"
        celula.fill = PatternFill("solid", fgColor=cor)
        celula.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        celula.alignment = Alignment(vertical="center", horizontal="center", wrap_text=True)
        celula.comment = Comment(ajuda, "Já SEI! • GERCON", width=295, height=85)
        if numero in (1, 4):
            aba.column_dimensions[letra].number_format = "@"
        if numero >= 9:
            aba.column_dimensions[letra].number_format = "#,##0.00##"
    fontes = DataValidation(type="list", formula1=f'"{sistemas}"', allow_blank=True)
    quantidades = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0",
                                allow_blank=True, showErrorMessage=True)
    quantidades.errorTitle = "Revise a quantidade"
    quantidades.error = "Informe um número igual ou superior a zero."
    for regra, intervalo in ((fontes, "E2:E10001"), (quantidades, "I2:K10001")):
        aba.add_data_validation(regra)
        regra.add(intervalo)
    aba.conditional_formatting.add("I2:K10001", FormulaRule(
        formula=["AND(COUNT($I2:$K2)=3,ABS($I2-$J2-$K2)>0.01)"],
        fill=PatternFill("solid", fgColor="FFD6BD")))
    try:
        with TemporaryDirectory(dir=destino.parent) as tmp:
            arquivo = Path(tmp) / destino.name
            livro.save(arquivo)
            arquivo.replace(destino)
    finally:
        livro.close()
    return destino
