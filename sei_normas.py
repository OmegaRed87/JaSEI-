"""
sei_normas.py - Citações de normas por extenso.

Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.

Lê um texto da análise (fundamentação, competência, sugestão…), reconhece as citações
("Lei 9.511/2014, art. 15, II", "Regimento SEINFRA art. 23, VIII", "Portaria 043/2021, art. 2º")
e devolve, para cada uma, o NOME COMPLETO da norma e o TEXTO do artigo (caput e o inciso ou
parágrafo citado), tirados dos arquivos de normas/ — não do modelo, para não haver transcrição
errada. Usado pelo Completo do robô.
"""
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent
N = BASE / "normas"

# (padrão que reconhece a norma no texto, nome completo, arquivo(s) relativo(s) a normas/)
# palavras soltas do catálogo: só valem como norma citada quando o artigo vem colado ao nome
SOLTAS = re.compile(r"plano\s+diretor|c[óo]digo\s+de\s+obras|parcelamento\s+do\s+solo|\breurb\b|acessibilidade|\bAPP\b|\bSPDA\b",
                    re.I)

CATALOGO = [
    (r"regimento\s+(interno\s+)?(da\s+)?seinfra|regimento\s+interno(?!\s+da\s+secretaria\s+municipal\s+d[aoe]\s+(?!infra))",
     "Regimento Interno da Secretaria Municipal de Infraestrutura Urbana – SEINFRA (2021)", "regimento"),
    (r"lei\s*(municipal\s*)?(n[ºo°.]*\s*)?9\.?511",
     "Lei Municipal nº 9.511, de 15 de dezembro de 2014 — estabelece regras de Controle de Águas Pluviais e "
     "Drenagem Urbana", "lei_9511_2014_drenagem.txt"),
    (r"portaria\s*(seinfra\s*)?(n[ºo°.]*\s*)?0?43\s*/\s*2021",
     "Portaria SEINFRA nº 043/2021 — Diretrizes Básicas para Cálculos Hidráulicos de vazão de Microbacia "
     "(método do Hidrograma Unitário Triangular – HUT) para Obras de Arte Corrente e Especial",
     "portaria_043_2021_HUT.txt"),
    (r"decreto\s*(municipal\s*)?(n[ºo°.]*\s*)?2\.?827",
     "Decreto Municipal nº 2.827, de 02 de setembro de 2025 — reserva de área para futura adequação da rede "
     "viária do entorno de empreendimentos em vazios urbanos", "decreto_2827_2025_adequacao_viaria.txt"),
    (r"decreto\s*(municipal\s*)?(n[ºo°.]*\s*)?2\.?845",
     "Decreto Municipal nº 2.845, de 8 de outubro de 2025 — aprovação e implantação de condomínios de lotes",
     "biblioteca/decreto_2845_2025_condominios_de_lotes.txt"),
    (r"(lei\s+complementar|\blc)\s*(n[ºo°.]*\s*)?349|plano\s+diretor",
     "Lei Complementar nº 349, de 4 de março de 2022 — Plano Diretor do Município de Goiânia",
     "biblioteca/lc_349_2022_plano_diretor.txt"),
    (r"(lei\s+complementar|\blc)\s*(n[ºo°.]*\s*)?364|c[óo]digo\s+de\s+obras",
     "Lei Complementar nº 364, de 13 de janeiro de 2023 — Código de Obras e Edificações do Município de Goiânia",
     "biblioteca/lc_364_2023_codigo_de_obras.txt"),
    (r"(lei\s+complementar|\blc)\s*(n[ºo°.]*\s*)?0{0,2}11\s*/\s*1992|estatuto\s+dos\s+servidores",
     "Lei Complementar nº 011, de 11 de maio de 1992 — Estatuto dos Servidores Públicos do Município de Goiânia "
     "(texto consolidado até dezembro/2011)", "biblioteca/lc_011_1992_estatuto_servidores.txt"),
    (r"(lei\s+complementar|\blc)\s*(n[ºo°.]*\s*)?371",
     "Lei Complementar nº 371, de 4 de janeiro de 2024 — vazios urbanos", "biblioteca/lc_371_2024_vazios_urbanos.txt"),
    (r"(lei\s+complementar|\blc)\s*(n[ºo°.]*\s*)?379",
     "Lei Complementar nº 379/2024 — parâmetros urbanísticos para Habitação de Interesse Social (HIS)",
     "biblioteca/lc_379_2024_his.txt"),
    (r"(lei\s+complementar|\blc)\s*(n[ºo°.]*\s*)?382",
     "Lei Complementar nº 382, de 30 de dezembro de 2024 — altera a LC nº 335/2021 (organização administrativa "
     "do Poder Executivo Municipal)", "regimentos_prefeitura/lc_382_2024_organizacao_secretarias.txt"),
    (r"portaria\s*(seinfra\s*)?(n[ºo°.]*\s*)?0?85\s*/\s*2022",
     "Portaria SEINFRA nº 085/2022 — normas de aprovação de projetos", "biblioteca/portaria_085_2022_seinfra_normas_aprovacao.txt"),
    (r"portaria\s*(seinfra\s*)?(n[ºo°.]*\s*)?262\s*/\s*2020",
     "Portaria SEINFRA nº 262/2020 — especificação de serviço: agregado reciclado",
     "biblioteca/portaria_262_2020_seinfra_agregado_reciclado.txt"),
    (r"crit[ée]rios\s+(para\s+)?or[çc]amento.*GOINFRA|GOINFRA.*crit[ée]rios",
     "GOINFRA (PL-GECOC), Critérios para Orçamento de Obras Civis, de 29 de setembro de 2025",
     "biblioteca/criterios_orcamento_goinfra_2025_09.txt"),
    (r"diretrizes?.{0,45}?(micro)?drenagem",
     "Diretrizes Básicas de Elaboração de Projetos de Microdrenagem Superficial Urbana (AMOB, 2010)",
     "diretrizes_microdrenagem_2010.txt"),
    (r"diretrizes?.{0,45}?pavimenta[çc][ãa]o",
     "Diretrizes Básicas de Elaboração de Projetos de Pavimentação Urbana (AMOB, 2010)",
     "diretrizes_pavimentacao_2010.txt"),
    (r"\bIN[\s-]*0?1(/2024)?\b.*gerest|instru[çc][ãa]o\s+normativa\s+(in[\s-]*)?0?1",
     "IN-01/2024 da GEREST — procedimento INTERNO de análise de projetos (não é norma oficial)",
     "biblioteca/in_01_2024_gerest_procedimento_interno.txt"),
    # --- normas da pasta "Enviar ao PI" (conferidas em 03/11/2026; ver nota de vigência no topo de cada arquivo)
    (r"(lei\s+)?(federal\s*)?(n[ºo°.]*\s*)?6\.?766|parcelamento\s+do\s+solo",
     "Lei Federal nº 6.766, de 19 de dezembro de 1979 — Parcelamento do Solo Urbano",
     "biblioteca/lei_6766_1979_parcelamento_do_solo.txt"),
    (r"(lei\s+complementar|\blc)\s*(n[ºo°.]*\s*)?324|lei\s+das\s+cal[çc]adas",
     "Lei Complementar nº 324, de 28 de novembro de 2019 — construção, modificação, adaptação e manutenção "
     "das calçadas do Município de Goiânia", "biblioteca/lc_324_2019_calcadas.txt"),
    (r"(lei\s*)?(municipal\s*)?(n[ºo°.]*\s*)?8\.?834|\bAEIS\b|[áa]reas?\s+especiais?\s+de\s+interesse\s+social",
     "Lei Municipal nº 8.834, de 22 de julho de 2009 — Áreas Especiais de Interesse Social (AEIS); o art. 33 "
     "foi revogado pelo art. 303, IV da LC 349/2022",
     "biblioteca/lei_8834_2009_aeis.txt"),
    (r"(lei\s+)?(federal\s*)?(n[ºo°.]*\s*)?13\.?465|\breurb\b|regulariza[çc][ãa]o\s+fundi[áa]ria",
     "Lei Federal nº 13.465, de 11 de julho de 2017 — regularização fundiária rural e urbana (Reurb)",
     "biblioteca/lei_13465_2017_regularizacao_fundiaria.txt"),
    (r"decreto\s*(federal\s*)?(n[ºo°.]*\s*)?9\.?310",
     "Decreto Federal nº 9.310, de 15 de março de 2018 — normas gerais e procedimentos da Reurb "
     "(arquivo: publicação original; confira a redação vigente)",
     "biblioteca/decreto_9310_2018_reurb.txt"),
    (r"(lei\s+)?(federal\s*)?(n[ºo°.]*\s*)?12\.?651|c[óo]digo\s+florestal|[áa]rea\s+de\s+preserva[çc][ãa]o\s+permanente|\bAPP\b",
     "Lei Federal nº 12.651, de 25 de maio de 2012 — proteção da vegetação nativa (Código Florestal)",
     "biblioteca/lei_12651_2012_codigo_florestal.txt"),
    (r"portaria\s*(seplanh\s*)?(n[ºo°.]*\s*)?0?55\s*/\s*2019",
     "Portaria nº 055/2019 – SEPLANH — procedimentos administrativos para análise e aprovação dos processos "
     "de Regularização Fundiária (rito da SEPLANH, não da SEINFRA)",
     "biblioteca/portaria_055_2019_seplanh_regularizacao_fundiaria.txt"),
    (r"decreto\s*(municipal\s*)?(n[ºo°.]*\s*)?3\.?186",
     "Decreto Municipal nº 3.186, de 27 de dezembro de 2016 — aprovação de regularização fundiária "
     "(caso concreto; base legal substituída, vale como precedente administrativo)",
     "biblioteca/decreto_3186_2016_regularizacao_fundiaria.txt"),
    (r"(lei\s*)?(municipal\s*)?(n[ºo°.]*\s*)?8\.?534",
     "Lei Municipal nº 8.534, de 31 de maio de 2007 — doação de unidades habitacionais ou lotes a famílias "
     "de baixa renda no Programa Municipal de Habitação de Interesse Social",
     "biblioteca/lei_8534_2007_doacao_habitacao_social.txt"),
    # --- normas da planilha normativas_GEREST.xlsx, baixadas das fontes oficiais em 03/11/2026
    (r"(lei\s+complementar|\blc)\s*(n[ºo°.]*\s*)?368|c[óo]digo\s+de\s+posturas",
     "Lei Complementar nº 368, de 15 de dezembro de 2023 — Código de Posturas do Município de Goiânia",
     "biblioteca/lc_368_2023_codigo_de_posturas.txt"),
    (r"(lei\s+complementar|\blc)\s*(n[ºo°.]*\s*)?374|arboriza[çc][ãa]o\s+urbana",
     "Lei Complementar nº 374, de 24 de janeiro de 2024 — Plano Diretor de Arborização Urbana de Goiânia",
     "biblioteca/lc_374_2024_arborizacao_urbana.txt"),
    (r"(lei\s*)?(municipal\s*)?(n[ºo°.]*\s*)?10\.?845",
     "Lei Municipal nº 10.845, de 4 de novembro de 2022 — controle das atividades econômicas na Macrozona "
     "Construída do Município de Goiânia", "biblioteca/lei_10845_2022_atividades_macrozona.txt"),
    (r"(lei\s+)?(federal\s*)?(n[ºo°.]*\s*)?13\.?146|estatuto\s+da\s+pessoa\s+com\s+defici[êe]ncia",
     "Lei Federal nº 13.146, de 6 de julho de 2015 — Lei Brasileira de Inclusão da Pessoa com Deficiência "
     "(Estatuto da Pessoa com Deficiência)", "biblioteca/lei_13146_2015_inclusao_pcd.txt"),
    (r"(lei\s+)?(federal\s*)?(n[ºo°.]*\s*)?10\.?098|acessibilidade",
     "Lei Federal nº 10.098, de 19 de dezembro de 2000 — normas gerais e critérios básicos de acessibilidade",
     "biblioteca/lei_10098_2000_acessibilidade.txt"),
    (r"(lei\s*)?(estadual\s*)?(n[ºo°.]*\s*)?15\.?802|c[óo]digo\s+estadual\s+de\s+seguran[çc]a\s+contra\s+inc[êe]ndio",
     "Lei Estadual (GO) nº 15.802, de 11 de setembro de 2006 — Código Estadual de Segurança contra Incêndio e Pânico",
     "biblioteca/lei_estadual_15802_2006_incendio.txt"),
    (r"resolu[çc][ãa]o\s*(do\s*)?(contran\s*)?(n[ºo°.]*\s*)?303",
     "Resolução CONTRAN nº 303, de 18 de dezembro de 2008 — vagas de estacionamento para pessoas idosas",
     "biblioteca/contran_303_2008_vagas_idosos.txt"),
    (r"\bNT[\s-]*18(/20\d\d)?\b|ilumina[çc][ãa]o\s+de\s+emerg[êe]ncia",
     "Norma Técnica nº 18/2022 do Corpo de Bombeiros Militar de Goiás — iluminação de emergência",
     "biblioteca/nt_18_2022_cbmgo_iluminacao_emergencia.txt"),
    (r"\bNT[\s-]*19(/20\d\d)?\b|detec[çc][ãa]o\s+e\s+alarme\s+de\s+inc[êe]ndio",
     "Norma Técnica nº 19/2022 do Corpo de Bombeiros Militar de Goiás — sistemas de detecção e alarme de incêndio",
     "biblioteca/nt_19_2022_cbmgo_deteccao_alarme.txt"),
    (r"\bNT[\s-]*37(/20\d\d)?\b|subesta[çc][ãa]o\s+el[ée]trica",
     "Norma Técnica nº 37/2014 do Corpo de Bombeiros Militar de Goiás — subestação elétrica",
     "biblioteca/nt_37_2014_cbmgo_subestacao.txt"),
    (r"\bNT[\s-]*40(/20\d\d)?\b|\bSPDA\b|descargas\s+atmosf[ée]ricas",
     "Norma Técnica nº 40/2019 do Corpo de Bombeiros Militar de Goiás — sistema de proteção contra descargas "
     "atmosféricas (SPDA)", "biblioteca/nt_40_2019_cbmgo_spda.txt"),
    (r"\bIPR[\s-]*715\b|manual\s+de\s+hidrologia",
     "DNIT, Publicação IPR-715 — Manual de Hidrologia Básica para Estruturas de Drenagem",
     "biblioteca/dnit_ipr_715_hidrologia_basica.txt"),
    (r"\bIPR[\s-]*724\b|manual\s+de\s+drenagem\s+de\s+rodovias",
     "DNIT, Publicação IPR-724 — Manual de Drenagem de Rodovias",
     "biblioteca/dnit_ipr_724_drenagem_rodovias.txt"),
    (r"\bIPR[\s-]*714\b|pavimentos?\s+r[íi]gidos?",
     "DNIT, Publicação IPR-714 — Manual de Pavimentos Rígidos",
     "biblioteca/dnit_ipr_714_pavimentos_rigidos.txt"),
    (r"\bIPR[\s-]*720\b|restaura[çc][ãa]o\s+de\s+pavimentos\s+asf[áa]lticos",
     "DNIT, Publicação IPR-720 — Manual de Restauração de Pavimentos Asfálticos",
     "biblioteca/dnit_ipr_720_restauracao_asfalticos.txt"),
    (r"\bIPR[\s-]*736\b|[áa]lbum\s+de\s+projetos",
     "DNIT, Publicação IPR-736 — Álbum de Projetos-Tipo de Dispositivos de Drenagem (5ª ed.); as dimensões "
     "estão nas pranchas, que não acompanham o texto",
     "biblioteca/dnit_ipr_736_album_dispositivos_drenagem.txt"),
]

_ROM = r"(?-i:[IVXLC]{1,6})\b(?!\s*[\d/])"          # inciso em maiúsculas ("civil" não é inciso; "LC 349" não é "LC")
ART = re.compile(r"\bart(?:igo)?s?\.?\s*(\d{1,3})(?:\s*[º°o](?!\w))?(?:\s*-\s*([A-Z])\b)?"
                 rf"((?:\s*,\s*(?:inc(?:iso)?s?\.?\s*)?{_ROM}(?:\s*(?:,|e|ou|a)\s*{_ROM})*"
                 rf"|\s*,?\s*inc(?:iso)?s?\.?\s+{_ROM}(?:\s*(?:,|e|ou|a)\s*{_ROM})*"
                 r"|\s*,?\s*§\s*\d+[º°]?|\s*,?\s*par[áa]grafo\s+[úu]nico"
                 r"|\s*,?\s*al[íi]neas?\s+[a-z]\b(?:\s*(?:,|e|ou)\s*[b-df-np-z]\b)*|\s*,\s*[a-z]\))*)"
                 r"((?:\s*(?:,|e)\s*\d{1,3}(?:\s*[º°o](?!\w))?(?![\d/]))*)", re.I)   # grupo 4: "arts. 15 e 16"
ITEM = re.compile(r"\bite(?:m|ns)\s+(\d+(?:\.\d+){0,3})(?:,?\s+(?:inciso\s+)?([IVXLC]{1,6})\b(?!\w))?", re.I)


def _ler(rel):
    arq = N / rel
    try:
        return arq.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _regimento_regional(trecho):
    """'Regimento da Secretaria Municipal da Fazenda' -> (nome, arquivo) entre os regimentos da Prefeitura."""
    m = re.search(r"regimento\s+(?:interno\s+)?d[aoe]s?\s+(secretaria\s+municipal\s+d[aoe]s?\s+[a-zçãâêéíóõôú ]{4,60}|"
                  r"gabinete\s+do\s+prefeito)", trecho, re.I)
    if not m:
        return None
    alvo = re.sub(r"\s+", " ", m.group(1).lower()).strip()
    pasta = N / "regimentos_prefeitura"
    melhor = None
    for arq in sorted(pasta.glob("regimento_*.txt")):
        titulo = arq.read_text(encoding="utf-8", errors="ignore").split("\n", 1)[0].strip()
        palavras = [p for p in re.findall(r"[a-zçãâêéíóõôú]{4,}", alvo) if p not in ("secretaria", "municipal")]
        if palavras and all(p in titulo.lower() for p in palavras[:3]):
            melhor = (f"Regimento Interno da {titulo}", f"regimentos_prefeitura/{arq.name}")
            break
    return melhor


def linhas_do_artigo(rel, numero, letra=""):
    """Linhas do artigo: [caput, inciso/§/alínea…], na ordem do texto. [] se não achar."""
    numero = int(numero)
    if rel == "regimento":
        arqs = sorted((N / "regimento").glob(f"art_{numero:03d}_*.txt"))
        texto = arqs[0].read_text(encoding="utf-8", errors="ignore") if arqs else ""
    else:
        corpo = _ler(rel)
        m = re.search(rf"(?m)^\s*Art\.?\s*{numero}(?:\s*[º°o])?{('-' + letra) if letra else ''}(?!\d)\s*[.\-–]?\s", corpo)
        if not m:
            return []
        fim = re.search(r"(?m)^\s*Art\.?\s*\d+", corpo[m.end():])
        texto = corpo[m.start(): m.end() + (fim.start() if fim else 4000)]
    texto = re.sub(r"[ \t]+", " ", re.sub(r"\n(?!\s*(?:[IVXLC]{1,6}\s*[-–]|§|Par[áa]grafo|[a-z]\)|Art))", " ", texto)).strip()
    return [l.strip() for l in texto.split("\n") if l.strip()]


def _expande(d):
    """"I a III" -> "I, II, III" (para o inciso do meio não se perder)."""
    d = re.sub(r"\bal[íi]neas\s+([a-z]\b(?:(?:\s*,\s*|\s+e\s+)[a-z]\b)*)",
               lambda m: " ".join("alínea " + letra for letra in re.split(r"\s*,\s*|\s+e\s+", m[1], flags=re.I)),
               d or "", flags=re.I)
    return re.sub(r"\b([IVXLC]{1,6})\s+a\s+([IVXLC]{1,6})\b",
                  lambda m: ", ".join(_ROMANOS[k] for k in range(_romano(m.group(1)), _romano(m.group(2)) + 1))
                  if 0 < _romano(m.group(1)) < _romano(m.group(2)) < 40 else m.group(0), d or "")


_ROMANOS = {i: r for i, r in enumerate(
    "- I II III IV V VI VII VIII IX X XI XII XIII XIV XV XVI XVII XVIII XIX XX XXI XXII XXIII XXIV XXV XXVI XXVII XXVIII "
    "XXIX XXX XXXI XXXII XXXIII XXXIV XXXV XXXVI XXXVII XXXVIII XXXIX".split())}


_TOK_DETALHE = re.compile(
    r"§\s*(\d+)|par[áa]grafo\s+[úu]nico|al[íi]nea\s+([a-z])\b|\b([a-z])\)|\b((?-i:[IVXLC]{1,6}))\b",
    re.I,
)


def selecionar(linhas, detalhe=""):
    """Índices das linhas pedidas no detalhe ("V, alínea c", "§ 2º", "II e IV"). A alínea vale para o inciso
    citado antes dela (há uma alínea "c" em cada inciso). Sem detalhe: as primeiras linhas do artigo."""
    if not linhas:
        return []
    eh_inciso = lambda l: re.match(r"[IVXLC]{1,6}\s*[-–]", l)
    idx, inciso_atual, pediu = [0], None, False
    for tok in _TOK_DETALHE.finditer(_expande(detalhe)):
        pediu = True
        par, al1, al2, inc = tok.group(1), tok.group(2), tok.group(3), tok.group(4)
        if inc:
            i = next((k for k, l in enumerate(linhas) if k and re.match(rf"{inc}\s*[-–]", l)), None)
            if i is not None:
                idx.append(i)
                inciso_atual = i
        elif par:
            # 2026-12-22 (auditoria): no regex Unicode do Python não há \b entre dígito e "º".
            idx += [k for k, l in enumerate(linhas) if k and re.match(rf"§\s*{par}(?!\d)[º°]?", l)][:1]
        elif al1 or al2:
            letra_al = (al1 or al2).lower()
            ini = inciso_atual + 1 if inciso_atual is not None else 1
            for k in range(ini, len(linhas)):
                if inciso_atual is not None and k > inciso_atual and eh_inciso(linhas[k]):
                    break
                if re.match(rf"{letra_al}\)", linhas[k]):
                    idx.append(k)
                    break
        else:
            idx += [k for k, l in enumerate(linhas) if k and re.match(r"Par[áa]grafo\s+[úu]nico", l, re.I)][:1]
    if len(idx) == 1 and not pediu:
        idx += list(range(1, min(len(linhas), 6)))
    return sorted(set(idx))


def _formatar_artigo(linhas, idx, detalhe, limite):
    if not linhas:
        return ""
    final = "\n".join(linhas[i] for i in idx)
    if len(idx) == 1 and _TOK_DETALHE.search(_expande(detalhe)):
        final += "\n[dispositivo citado não encontrado no arquivo]"
    return final[:limite] + ("…" if len(final) > limite else "")


def texto_do_artigo(rel, numero, letra="", detalhe=""):
    """Caput do artigo e, se citado, o inciso/parágrafo/alínea. Devolve '' se não achar."""
    linhas = linhas_do_artigo(rel, numero, letra)
    return _formatar_artigo(linhas, selecionar(linhas, detalhe), detalhe, 1800)


def texto_do_item(rel, item, inc=""):
    """Itens numerados das diretrizes (ex.: 4.9 III, 4.5.4)."""
    corpo = _ler(rel)
    m = None
    for cand in re.finditer(rf"(?m)^\s*{re.escape(item)}\s*(?:\n|\s)", corpo):
        if "....." not in corpo[cand.end(): cand.end() + 160]:      # pula o sumário
            m = cand
            break
    if not m:
        return ""
    prox = re.search(r"(?m)^\s*\d+(?:\.\d+){1,3}\s*$|^\s*\d+(?:\.\d+){1,3}\s+[A-ZÁÉÍÓÚ]", corpo[m.end():])
    trecho = corpo[m.start(): m.end() + (prox.start() if prox else 2500)]
    trecho = re.sub(r"[ \t]+", " ", trecho)
    if inc:
        sub = re.search(rf"(?m)^\s*{inc}\)\s.*?(?=^\s*[IVXLC]{{1,6}}\)|\Z)", trecho, re.S)
        if sub:
            trecho = f"{item}\n{sub.group(0)}"
    trecho = re.sub(r"(?m)^\s*(DIRETRIZES BÁSICAS (?:DE|PARA) ELABORAÇÃO DE PROJETOS.*|SUPERFICIAL URBANA|URBANA|"
                    r"PAVIMENTAÇÃO URBANA)\s*$", "", trecho)      # cabeçalho repetido das páginas do PDF
    trecho = re.sub(r"\n\s*\n+", "\n", trecho).strip()
    return trecho[:1500] + ("…" if len(trecho) > 1500 else "")


def _mencoes(texto):
    """Posição de cada menção a uma norma no texto: [(início, nome, arquivo, fim, palavra_solta)]."""
    mencoes = []
    for m in re.finditer(r"regimento\s+(?:interno\s+)?d[aoe]s?\s+(?:secretaria\s+municipal\s+d[aoe]s?\s+[a-zçãâêéíóõôú ]{4,60}|"
                         r"gabinete\s+do\s+prefeito)", texto, re.I):
        reg = _regimento_regional(m.group(0))
        if reg and "infraestrutura" not in m.group(0).lower():
            mencoes.append((m.start(), reg[0], reg[1], m.end(), False))
    for padrao, nome, rel in CATALOGO:
        for m in re.finditer(padrao, texto, re.I):
            if not any(abs(m.start() - x[0]) < 3 for x in mencoes):
                mencoes.append((m.start(), nome, rel, m.end(), bool(SOLTAS.fullmatch(m.group()))))
    return sorted(mencoes)


def citacoes(texto, limite=10):
    """Lista de {norma, referencia, texto, arquivo}: cada artigo/item fica com a norma citada mais
    perto ANTES dele no texto (ou logo depois, se a frase começa pelo artigo: "art. 23 do Regimento")."""
    if not texto:
        return []
    mencoes = _mencoes(texto)
    if not mencoes:
        return []

    def norma_de(m):
        antes = [x for x in mencoes if x[0] <= m.start()]
        # palavra solta ("acessibilidade") só vale se o artigo vem colado: "..., art. 5" ou "de Goiânia, art. 5"
        antes = [x for x in antes if not x[4] or re.fullmatch(r"[\s,;:()–-]*(?:de\s+\w+[\s,;:()–-]*)?",
                                                              texto[x[3]: m.start()])]
        depois = [x for x in mencoes if x[0] >= m.end()]
        # "art. 23, VIII, do Regimento": o artigo vem antes e o texto o liga à norma seguinte
        if depois and re.match(r"^[\s,]*(?:d[oa]s?|da|do|na|no)\s", texto[m.end(): depois[0][0]] + " ") \
                and depois[0][0] - m.end() < 25:
            return depois[0]
        # "art. 15 do Código Civil": o artigo é de outra norma, não da última citada
        if re.match(r"(?:[\s,]|(?-i:[IVXLC]{1,6})\b|§\s*\d+[º°]?|inc\w*\.?|al[íi]nea\s+[a-z]\b){0,40}?d[oa]s?\s+"
                    r"(?!(?i:lei|decreto|portaria|resolu|instru|regimento|mesm|referid|supracit))"
                    r"(?:[A-ZÁÉÍÓÚÂÊÔÃÕÇ]|(?i:c[óo]digo|constitui))", texto[m.end(): m.end() + 60]):
            return None
        return antes[-1] if antes else None

    achados, vistos = [], set()
    alvos = [(m.start(), "art", m, (m.group(1), m.group(2) or "", (m.group(3) or "").strip(" ,")))
             for m in ART.finditer(texto)]
    for m in ART.finditer(texto):        # "arts. 15 e 16": cada número da lista é um artigo
        if m.group(4) and m.group(0).lower().startswith("arts"):
            alvos += [(m.start(), "art", m, (n, "", "")) for n in re.findall(r"\d+", m.group(4))]
    alvos += [(m.start(), "item", m, None) for m in ITEM.finditer(texto)]
    for pos, tipo, m, art in sorted(alvos, key=lambda x: x[0]):
        norma = norma_de(m)
        if not norma:
            continue
        nome, rel = norma[1], norma[2]
        if tipo == "art":
            num, letra, det = art
            ref = f"art. {num}{'º' if int(num) < 10 else ''}{('-' + letra) if letra else ''}" + (f", {det}" if det else "")
            corpo = texto_do_artigo(rel, num, letra, det)
        else:
            # Vale para qualquer norma numerada por item (diretrizes AMOB, NT do CBMGO, manuais
            # DNIT/GOINFRA). Antes exigia nome começando por "diretrizes", e as demais ficavam
            # mudas. O filtro agora é o resultado: sem item achado no arquivo, não vira citação.
            ref = f"item {m.group(1)}" + (f" {m.group(2)}" if m.group(2) else "")
            corpo = texto_do_item(rel, m.group(1), m.group(2) or "")
            if not corpo.strip():
                continue
        chave = (rel, ref.lower())
        if chave in vistos:
            continue
        vistos.add(chave)
        achados.append({"norma": nome, "referencia": ref, "arquivo": rel, "texto": corpo})
        if len(achados) >= limite:
            break
    return achados


def _romano(r):
    v = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
    t = 0
    for i, ch in enumerate(r):
        n = v.get(ch, 0)
        t += -n if i + 1 < len(r) and v.get(r[i + 1], 0) > n else n
    return t


def _junta_detalhes(dets):
    """["V, alínea c", "II", "§ 2º"] -> "inc. II; inc. V, al. c; § 2º" (ordem do artigo, sem repetir)."""
    incisos, outros = {}, []
    for d in dets:
        atual = None
        for tok in re.finditer(r"§\s*(\d+)|(par[áa]grafo\s+[úu]nico)|al[íi]nea\s+([a-z])\b|\b([a-z])\)|\b((?-i:[IVXLC]{1,6}))\b",
                               _expande(d), re.I):
            par, pu, al1, al2, inc = tok.groups()
            if inc:
                atual = inc.upper()
                incisos.setdefault(atual, [])
            elif al1 or al2:
                letra = (al1 or al2).lower()
                if atual and letra not in incisos[atual]:
                    incisos[atual].append(letra)
                elif not atual and f"al. {letra}" not in outros:
                    outros.append(f"al. {letra}")
            elif par and f"§ {par}º" not in outros:
                outros.append(f"§ {par}º")
            elif pu and "parágrafo único" not in outros:
                outros.append("parágrafo único")
    partes = [f"inc. {r}" + (f", al. {', '.join(sorted(incisos[r]))}" if incisos[r] else "")
              for r in sorted(incisos, key=_romano)]
    return "; ".join(partes + outros)


def citacoes_agrupadas(texto, limite=12):
    """Como citacoes(), mas agrupando: cada norma aparece uma vez e cada artigo uma vez, com o caput uma só vez
    e só os incisos/parágrafos/alíneas citados (sem repetir trecho), na ordem do artigo.
    Devolve [{norma, arquivo, dispositivos: [{referencia, texto}]}]."""
    brutas = citacoes(texto, limite=60)
    grupos, ordem = {}, []
    for c in brutas:
        rel = c["arquivo"]
        g = grupos.get(rel)
        if not g:
            g = grupos[rel] = {"norma": c["norma"], "arquivo": rel, "_arts": {}, "_ordem": []}
            ordem.append(rel)
        m = re.match(r"art\. (\d+)[º]?(?:-([A-Z]))?(?:, (.*))?$", c["referencia"])
        chave = (m.group(1), m.group(2) or "") if m else ("item", c["referencia"])
        if chave not in g["_arts"]:
            g["_arts"][chave] = {"dets": [], "texto": c["texto"], "ref": c["referencia"]}
            g["_ordem"].append(chave)
        if m and m.group(3):
            g["_arts"][chave]["dets"].append(m.group(3))
    saida, total = [], 0
    for rel in ordem:
        g = grupos[rel]
        disp = []
        for chave in g["_ordem"]:
            if total >= limite:
                break
            info = g["_arts"][chave]
            if chave[0] == "item":
                disp.append({"referencia": info["ref"], "texto": info["texto"]})
            else:
                num, letra = chave
                linhas = linhas_do_artigo(rel, num, letra)
                idx = sorted(set(i for d in (info["dets"] or [""]) for i in selecionar(linhas, d)))
                corpo = _formatar_artigo(linhas, idx, "; ".join(info["dets"]), 2400)
                ref = f"art. {num}{'º' if int(num) < 10 else ''}{('-' + letra) if letra else ''}"
                dets = _junta_detalhes(info["dets"])
                disp.append({"referencia": ref + (f", {dets}" if dets else ""), "texto": corpo})
            total += 1
        if disp:
            saida.append({"norma": g["norma"], "arquivo": rel, "dispositivos": disp})
    return saida

