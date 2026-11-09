# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_classes.py - Categoria de cada documento do processo, a partir do nome no SEI, do formato
e do tamanho das folhas. Usado pela coleta (sei_caixa) e pelo robô (sei_resumo), para os dois
classificarem igual.

Ordem das regras (a primeira que bate decide):
  1. normativo   - instrução normativa, instrução de projeto (IP-..), portaria, decreto, lei,
                   resolução, norma, manual, especificação, diretriz, regimento
  2. ato         - documento produzido no SEI: despacho, ofício, memorando, nota técnica, parecer...
  3. desenho     - DWG/DXF, folha maior que A3, ou nome de prancha/planta/corte/perfil...
                   ("projeto" sozinho NÃO é desenho: "Instrução de Projetos" é normativo,
                   "Projeto de drenagem" pode ser memorial)
  4. tecnico     - memorial, planilha, orçamento, relatório, laudo, ensaio, sondagem, ART, cronograma
  5. pessoal     - documentos de identificação, procuração, contrato social, matrícula do imóvel
  6. anexo       - o resto
"""
import re

NORMATIVO = re.compile(
    r"\b(instru[çc][ãa]o\s+normativa|instru[çc][ãa]o\s+(de\s+)?projetos?|instru[çc][ãa]o\s+t[ée]cnica|"
    r"\bIN[\s-]*\d|\bIP[\s-]*\d|portaria|decreto|\blei\b|lei\s+complementar|resolu[çc][ãa]o|"
    r"\bnorma\b|\bnbr\b|manual|especifica[çc][ãa]o\s+(t[ée]cnica|de\s+servi[çc]o)|diretriz|regimento|"
    r"procedimento\s+operacional|\bpop\b)", re.I)
ATO = re.compile(
    r"^\s*(despacho|of[íi]cio|memorando|mem\b|nota\s+t[ée]cnica|parecer|informa[çc][ãa]o|"
    r"termo\s+de\s+(atesto|recebimento|refer[êe]ncia|aprova[çc][ãa]o|compromisso|aditivo)|"
    r"requisi[çc][ãa]o|solicita[çc][ãa]o|comunica[çc][ãa]o|certid[ãa]o|declara[çc][ãa]o|ata\b|"
    r"decis[ãa]o|encaminhamento|e-?mail|circular|justificativa|manifesta[çc][ãa]o|minuta|"
    r"an[áa]lise\s+t[ée]cnica|an[áa]lise\s+de\s+projeto|informe\b)", re.I)
DESENHO = re.compile(
    r"\b(dwg|dxf|prancha|planta(\s+baixa|\s+de\s+situa[çc][ãa]o|\s+geral)?|desenho|layout|"
    r"corte|fachada|perfil(\s+longitudinal)?|se[çc][ãa]o\s+transversal|implanta[çc][ãa]o|"
    r"detalhamento|as.?built|levantamento\s+(topogr[áa]fico|planialtim[ée]trico)|croqui)", re.I)
TECNICO = re.compile(
    r"\b(memorial|planilha|or[çc]amento|relat[óo]rio|laudo|ensaio|sondagem|\bART\b|\bRRT\b|"
    r"cronograma|composi[çc][ãa]o|mem[óo]ria\s+de\s+c[áa]lculo|estudo|nota\s+de\s+servi[çc]o|"
    r"medi[çc][ãa]o|boletim|nota\s+fiscal|fatura)", re.I)
PESSOAL = re.compile(
    r"\b(rg\b|cpf|cnh|cnpj|identidade|procura[çc][ãa]o|contrato\s+social|matr[íi]cula\s+do\s+im[óo]vel|"
    r"certid[ãa]o\s+de\s+(inteiro\s+teor|matr[íi]cula)|comprovante|escritura)", re.I)

ROTULO = {"normativo": "normativo", "ato": "ato do SEI", "desenho": "desenho/prancha",
          "tecnico": "documento técnico", "pessoal": "documento pessoal/cadastral", "anexo": "anexo"}
ICONE = {"normativo": "⚖️", "desenho": "📐", "tecnico": "📊", "pessoal": "👤", "anexo": "📄"}


def categoria(nome, formato="", folha_grande=False, interno=None):
    """Categoria do documento. folha_grande = alguma página maior que A3 (prancha). interno = a árvore do SEI
    mostra o ícone de documento interno (gerado no editor do SEI): é ato, qualquer que seja o nome."""
    nome = re.sub(r"\(\d{6,9}\)\s*$", "", nome or "").strip()
    fmt = (formato or "").lower()
    if NORMATIVO.search(nome) and not interno:
        return "normativo"
    if ATO.match(nome) or interno:
        return "ato"
    if fmt in ("dwg", "dxf") or DESENHO.search(nome) or folha_grande:
        return "desenho"
    if TECNICO.search(nome):
        return "tecnico"
    if PESSOAL.search(nome):
        return "pessoal"
    return "anexo"
