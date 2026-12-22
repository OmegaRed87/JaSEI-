"""Planilha de trabalho e pauta de reunião da mesma rodada."""
from textwrap import shorten
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE



def planilha(r, arquivo):
    livro = Workbook()
    livro.remove(livro.active)

    def aba(nome, campos, linhas, editaveis=()):
        folha = livro.create_sheet(nome)
        folha.sheet_view.showGridLines = False
        folha.freeze_panes = "B2"
        for j, (titulo, largura) in enumerate(campos, 1):
            folha.column_dimensions[get_column_letter(j)].width = largura
        for k, linha in enumerate([list(zip(*campos))[0], *linhas], 1):
            folha.row_dimensions[k].height = 32 if k == 1 else (78 if nome != "Painel" else 28)
            for j, valor in enumerate(linha, 1):
                cel = folha.cell(k, j)
                if isinstance(valor, str):
                    cel.value = ILLEGAL_CHARACTERS_RE.sub("", valor)
                    cel.data_type = "s"
                else:
                    cel.value = valor
                verde = j in editaveis
                cor = ("096B60" if verde else "16374C") if k == 1 else (
                    "DBF3E8" if verde else "EFF5F9" if k % 2 == 0 else "FFFFFF")
                cel.fill = PatternFill("solid", fgColor=cor)
                cel.font = Font(name="Calibri", size=11, bold=k == 1, color="FFFFFF" if k == 1 else "183C52")
                cel.alignment = Alignment(vertical="center", wrap_text=True)
        if nome != "Painel":
            folha.auto_filter.ref = folha.dimensions
        folha.sheet_properties.pageSetUpPr.fitToPage = True
        folha.page_setup.orientation = "landscape"
        folha.page_setup.fitToWidth = 1
        folha.page_setup.fitToHeight = 0
        folha.print_title_rows = "1:1"

    aba("Painel", [(f"Resolução da caixa • {r.unidade}", 42), ("Recorte autorizado", 72)],
        [("Primeira lista", r.inicio[:16]), ("Última conferência", r.fim[:16]), *r.resumo(),
         ("Reunião", "Registre as decisões nas colunas verdes. Editar a planilha não muda o SEI."),
         ("Conferência", "Ausências sem andamento comprovado ficam fora das saídas. Conclusões valem apenas nesta unidade.")])
    numero = ("Processo", 25)
    assunto = ("Assunto", 46)
    doc = ("Documento", 30)
    proposta = ("Providência a avaliar", 75)
    aba("Processos", [numero, ("Origem", 15), assunto, ("Situação", 24), ("Destino efetivo", 24),
                      ("Data da saída", 22), doc, ("Revisão", 26), ("Destino proposto", 26), proposta],
        [(i.numero, i.origem, i.assunto, i.situacao, i.destino_real, i.data_saida, i.documento,
          i.grupo, i.destino, i.proposta) for i in r.itens])
    aba("Reunião", [numero, ("Grupo", 26), assunto, ("Destino proposto", 24), doc, proposta,
                    ("Pontos de atenção", 55), ("Decisão", 35), ("Responsável", 24), ("Prazo interno", 20),
                    ("Observação", 40), ("Prioridade", 16), ("Prazo cadastrado", 20), ("Item", 10),
                    ("Data na minuta", 20), ("Última anotação de revisão", 42)],
        [(i.numero, i.grupo, i.assunto, i.destino, i.documento, i.proposta, i.alerta, "", "", "", "",
          i.prioridade, i.prazo, k, i.prazo_minuta, i.anotacao) for k, i in enumerate(r.pauta, 1)], (8, 9, 10, 11))
    aba("Saídas", [numero, ("Data", 23), ("Movimento", 20), ("Destino efetivo", 28), assunto, doc, ("Andamento", 55)],
        [(i.numero, i.data_saida, i.situacao, i.destino_real, i.assunto, i.documento, i.evidencia)
         for i in r.itens if i.data_saida])
    aba("Etapas", [numero, ("Primeira presença", 24), ("Última presença", 24), ("Coluna", 18),
                   ("Situação", 25), doc, ("Minuta sem assinatura", 22), ("Alerta", 55)],
        [(i.numero, i.primeira[:16], i.ultima[:16], i.coluna, i.situacao, i.documento, "Sim" if i.minuta else "", i.alerta)
         for i in r.itens])
    aba("Triagem", [numero, assunto, ("Grupo atual", 26), ("Prioridade", 16), ("Análise em", 24), proposta],
        [(i.numero, i.assunto, i.grupo, i.prioridade, i.evidencia, i.proposta) for i in r.pauta])
    livro.save(arquivo)


def pdf(r, arquivo):
    import pymupdf as fitz
    azul, verde = (0.08, .21, .31), (.03, .42, .39)
    with fitz.open() as doc:
        def pagina(titulo):
            p = doc.new_page(width=595, height=842)
            p.draw_rect((0, 0, 595, 93), fill=azul, color=None)
            p.insert_text((32, 31), f"JÁ SEI!   /   {r.unidade}     ·     {r.inicio[:16]}   a   {r.fim[:16]}",
                          fontsize=10, color=(1, 1, 1))
            p.insert_text((32, 69), titulo, fontname="hebo", fontsize=20, color=(1, 1, 1))
            p.insert_text((32, 816), f"USO INTERNO    /    Propostas para revisão. Veja o texto completo na aba Reunião.      {len(doc)}",
                          color=azul, fontsize=9)
            return p

        p = pagina("Resolução da caixa")
        y = 125
        for nome, valor in r.resumo():
            if y > 775:
                p, y = pagina("Destinos"), 125
            p.insert_text((34, y), nome[:65], fontsize=12, color=azul)
            p.insert_text((502, y), str(valor), fontname="hebo", fontsize=13, color=verde)
            p.draw_line((34, y+9), (560, y+9), color=(.8, .85, .9))
            y += 31
        grupo = None
        for k, i in enumerate(r.pauta, 1):
            if grupo != i.grupo or y > 660:
                grupo, p, y = i.grupo, pagina(i.grupo), 119
            data = i.prazo or (f"Minuta {i.prazo_minuta}" if i.prazo_minuta else "")
            p.insert_text((32, y), f"{k:03}    {i.numero}    /    {i.destino[:25]}    {data}", fontname="hebo", fontsize=11, color=verde)
            for offset, valor, limite in [(10, i.assunto or i.documento, 86), (39, i.proposta, 255), (94, i.alerta, 93)]:
                caixa = fitz.Rect(32, y+offset, 562, y+offset+(53 if offset == 39 else 28))
                for tamanho in (10, 9, 8, 7):
                    if p.insert_textbox(caixa, shorten(valor, limite, placeholder="..."), fontsize=tamanho, color=azul) >= 0:
                        break
            p.draw_line((32, y+125), (562, y+125), color=(.8, .85, .9))
            y += 139
        doc.save(arquivo, deflate=True)
