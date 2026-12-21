"""Identificação da intervenção e do recorte solicitado à GERCON."""
from pathlib import Path
import re

from sei_levantamento import norm_rotulo


class EscopoCivilIncompleto(ValueError):
    pass


CIVIL = r"\b(?:edificac\w*|predi(?:o|al|ais)|cmei|escola|pec|unidade de saude|ubs|creche|hospital|ginasio|quadra poliesportiva|obras? civis|obra civil|unidade escolar|posto de saude|centro municipal de educacao infantil)\b"
INFRA = r"\b(?:pavimentac\w*|recape\w*|drenag\w*|terraplenag\w*|asfalt\w*|infraestrutura|bueiro\w*|galeria\w*|rodovi\w*|sistema viario)\b"
TIPOS = {"retomada": r"retomada|remanescentes?|conclusao|saldo a executar",
         "reforma": r"reforma|readequacao|revitalizacao|modernizacao",
         "ampliação": r"ampliacao|expansao", "manutenção": r"manutencao|reparos?|conservacao",
         "demolição": r"demolicao", "obra nova": r"obra nova|construcao|implantacao"}
RESTRICAO = r"\b(?:somente|apenas|exclusivamente|exceto|excluindo|limitad[oa] a|parcial|sem incluir)\b"


_REGIME_EXECUCAO = re.compile(
    r"^(?:\d+(?:\.\d+)*[.)]?\s+)?"
    r"(?:(?:o\s+)?(?:regime|modalidade) (?:de execucao|da empreitada)"
    r"(?: (?:da obra|do contrato))?(?:\s*[:=-]\s*| (?:e|sera) )"
    r"|(?:a obra|o objeto) sera executad[ao] (?:sob (?:o )?|no )regime de (?=empreitada\b)"
    r"|(?:a )?contratacao sera (?:realizada )?(?:por |sob (?:o )?regime de )"
    r"(?=empreitada\b|preco\b|global\b|unitario\b|p\.?\s*u\b)"
    r"|(?=empreitada\b))"
)
_TIPO_EMPREITADA = re.compile(
    r"(?:empreitada (?:por |a )?)?(?:preco )?(?:(?P<global>global)|unitario|p\.?\s*u\.?)"
)


def modalidade_documentada(textos):
    from sei_catalogo_edificacao import _descricao
    evidencias, consultados = [], []
    for documento, texto in textos:
        cabecalho, separador, corpo = texto.partition("=" * 70)
        linhas = [linha.strip() for linha in (corpo if separador else cabecalho).splitlines() if linha.strip()]
        consultados.append(f"{documento} — {linhas[0][:250] if linhas else 'sem trecho legível'}")
        for linha in linhas:
            normal = _descricao(linha)
            rotulo = _REGIME_EXECUCAO.match(normal)
            if rotulo:
                tipo = _TIPO_EMPREITADA.fullmatch(normal[rotulo.end():])
                modalidade = ("GLOBAL" if tipo["global"] else "P.U.") if tipo else None
                evidencias.append((modalidade, f"{documento} — {linha}"))
    modalidades = {modalidade for modalidade, _ in evidencias}
    if len(modalidades) == 1 and None not in modalidades:
        return modalidades.pop(), [trecho for _, trecho in evidencias], None
    trechos = [trecho for _, trecho in evidencias] or consultados
    pergunta = "BDI a confirmar. Qual é o regime de execução da obra (preço unitário ou global)?"
    if trechos:
        pergunta += " Documentos do recorte — " + " / ".join(trechos)
    else:
        pergunta += " O recorte não tem texto admitido para confirmar a modalidade."
    return None, trechos, pergunta


def pedidos(pasta, documentos, leitor, *, textos_bdi=None):
    """Lê os pedidos expressos do mais recente ao mais antigo."""
    for doc in reversed(documentos):
        if doc.get("riscado") or doc.get("tipo") == "cancelado":
            continue
        nome = " ".join(str(doc.get(k) or "") for k in ("titulo", "tipo", "nome", "arquivo"))
        if not re.search(r"despacho|oficio|memorando|solicitacao|formalizacao|\bdfd\b", norm_rotulo(nome)):
            continue
        arquivo = Path(doc.get("arquivo") or "").name
        texto = str(doc.get("texto") or "")
        if pasta:
            fontes = [pasta / "documentos" / arquivo] if arquivo else []
            if doc.get("original"):
                fontes.append(pasta / doc["original"])
            for fonte in fontes:
                if not fonte.is_file() or fonte.suffix.lower() not in {".txt", ".pdf", ".docx", ".odt"}:
                    continue
                try:
                    if fonte.suffix.lower() == ".txt":
                        conteudo = fonte.read_text(encoding="utf-8", errors="replace")
                    elif leitor:
                        st = fonte.stat()
                        conteudo, _ = leitor(fonte, (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
                    else:
                        continue
                except (OSError, ValueError, RuntimeError):
                    continue
                if conteudo.strip():
                    texto = conteudo
                    if re.search(r"orca(?:r|ment)", norm_rotulo(texto)):
                        break
        if textos_bdi is not None:
            textos_bdi.append((str(doc.get("ordem") or arquivo or nome.strip()), texto))
        for trecho in reversed(re.split(r"(?<=[.!?])\s+", " ".join(texto.split()))):
            t = norm_rotulo(trecho)
            if (re.search(r"\b(?:solicit\w*|reque\w*|elabor\w*|orc[aá]r|encaminh\w*|providenc\w*)\b", t)
                    and re.search(r"\borca(?:r|ment\w*)\b", t)):
                yield trecho, str(doc.get("ordem") or arquivo or nome.strip())
                break


def identificar(analise, documentos, pasta, enviados, info, *, leitor=None):
    demanda = analise.get("demanda")
    demanda = demanda if isinstance(demanda, dict) else {}
    textos_bdi = []
    atos = list(pedidos(pasta, documentos, leitor, textos_bdi=textos_bdi))
    pedido, origem = atos[0] if atos else ("", "")
    obra = norm_rotulo(demanda.get("obra"))
    peca = norm_rotulo(demanda.get("peca"))
    if (peca.startswith(("analise", "atualizacao", "revisao", "conferencia", "termo de referencia",
                         "estudo tecnico", "pesquisa de precos", "projeto basico"))
            or norm_rotulo(demanda.get("escopo")) == "nao se aplica"):
        raise EscopoCivilIncompleto("A demanda não indica elaboração de orçamento novo. Confira a peça solicitada.")
    if demanda.get("escopo") == "a confirmar" and not info.get("escopo"):
        raise EscopoCivilIncompleto("A análise registra escopo a confirmar. Confira os documentos e informe o escopo.")
    if len(atos) > 1:
        recortes = {m[0].rstrip(".") for t, _ in atos if (m := re.search(RESTRICAO + r".*", norm_rotulo(t)))}
        if len(recortes) > 1:
            raise EscopoCivilIncompleto("Os despachos delimitam grupos diferentes. Confira o que deve entrar.")
        intervencoes = [{tipo for tipo, padrao in TIPOS.items() if re.search(r"\b(?:" + padrao + r")\b", norm_rotulo(t))}
                        for t, _ in atos]
        if len({frozenset(i) for i in intervencoes if i}) > 1:
            raise EscopoCivilIncompleto("Os pedidos do processo indicam intervenções diferentes. Confira os despachos.")

    objeto = " ".join(str(d.get(k) or "") for d in (analise, demanda) for k in ("objeto", "tipo_obra")).strip()
    # A classificação da peça pode dizer "obra nova" mesmo quando o objeto é uma reforma.
    especifica = "" if peca == "orcamento de obra nova" else demanda.get("peca")
    resumo = " ".join(str(x or "") for x in (objeto, analise.get("pedido"), especifica, demanda.get("natureza"),
                                              demanda.get("intervencao"), demanda.get("o_que_entra"))).strip()
    nomes = " ".join(a.stem.replace("_", " ") for a in enviados)
    alvo = norm_rotulo(pedido or objeto or resumo or nomes)
    if not re.search(CIVIL + "|" + INFRA, alvo):
        alvo = norm_rotulo(" ".join([alvo, resumo, nomes]))
    alvo = re.sub(r"\bsecretaria (?:municipal |estadual )?de infraestrutura\b", " ", alvo)
    alvo = re.sub(r"\b(?:acesso|entorno|frente|imediacoes|proxim\w+)\s+(?:a|ao|as|aos|da|do|das|dos|de)\s+(?:\w+\s+){0,2}?" + CIVIL, " ", alvo)
    contexto = norm_rotulo(pedido or resumo or nomes)
    if pedido and not any(re.search(r"\b(?:" + padrao + r")\b", contexto) for padrao in TIPOS.values()):
        contexto += " " + norm_rotulo(resumo)
    if re.search(r"\b(?:nao|dispensad[ao])\b.{0,40}\b(?:orcamento|orcar)\b", norm_rotulo(pedido)):
        raise EscopoCivilIncompleto("Há uma ressalva no pedido de orçamento. Confira o último despacho.")
    classificacao = norm_rotulo(analise.get("classificacao"))
    if re.search(r"\b(?:analise|conferencia|aprovacao|atualizacao|revisao) (?:d[aeo] )?(?:planilha|orcamento|data-base)|nao (?:elaborar|orcar)", contexto + " " + classificacao):
        raise EscopoCivilIncompleto("O pedido indica conferência ou revisão. Confira a demanda antes de elaborar um orçamento novo.")
    if obra == "infraestrutura" and not re.search(CIVIL, alvo):
        return None
    if obra == "infraestrutura" and re.search(CIVIL, alvo):
        raise EscopoCivilIncompleto("A análise indica infraestrutura e o pedido menciona edificação. Confira o objeto.")
    if obra != "civil" and not re.search(CIVIL, alvo):
        if pedido and not re.search(INFRA, alvo) and not re.search(r"\b(?:avenida|via|rua|ponte|estrada)\b", alvo):
            raise EscopoCivilIncompleto("O pedido não identifica se a obra é civil ou de infraestrutura. Confira a análise.")
        return None
    if re.search(INFRA, alvo) and not re.search(r"\b(?:predial|interna|do patio)\b", alvo):
        raise EscopoCivilIncompleto("O pedido mistura edificação e infraestrutura. Separe os levantamentos por disciplina.")
    escopo = info.get("escopo") or demanda.get("escopo")
    if demanda.get("escopo") == "parcial":
        escopo = "parcial"
    tipos = [nome for nome, padrao in TIPOS.items() if re.search(r"\b(?:" + padrao + r")\b", contexto)]
    if not tipos and peca == "orcamento de obra nova" and escopo == "tudo" and not info.get("intervencao"):
        tipos = ["obra nova"]
    if "obra nova" in tipos and any(t in tipos for t in ("ampliação", "reforma", "manutenção")) and "obra nova" not in contexto:
        tipos.remove("obra nova")
    if (escopo == "remanescente" or info.get("escopo") == "remanescente") and "retomada" not in tipos:
        if pedido and tipos:
            raise EscopoCivilIncompleto("O pedido diverge do escopo remanescente. Confira o despacho e os dados da obra.")
        tipos.insert(0, "retomada")
    if "retomada" in tipos:
        if escopo == "tudo" or info.get("escopo") == "tudo":
            raise EscopoCivilIncompleto("O processo menciona retomada e o escopo indica tudo. Confirme o saldo a executar.")
        tipos = ["retomada"]
    elif not tipos and escopo == "tudo":
        tipos = ["intervenção integral"]
    manual = info.get("intervencao")
    if manual:
        if manual not in TIPOS:
            raise EscopoCivilIncompleto("Confira a intervenção informada em Dados da obra.")
        if (manual == "retomada") != (escopo == "remanescente") or (
                pedido and tipos and tipos != ["intervenção integral"] and manual not in tipos):
            raise EscopoCivilIncompleto("A intervenção informada diverge do despacho ou do escopo. Confira os dados.")
        if tipos in ([], ["intervenção integral"]) or not pedido:
            tipos = [manual]
    if not tipos or escopo == "a confirmar" or (not manual and norm_rotulo(demanda.get("intervencao")) == "a confirmar"):
        raise EscopoCivilIncompleto("Identifique a intervenção em Dados da obra antes de orçar a edificação.")
    if pedido and demanda.get("intervencao") and norm_rotulo(demanda["intervencao"]) not in ("a confirmar", "outra"):
        if norm_rotulo(demanda["intervencao"]) != norm_rotulo(" e ".join(tipos)):
            raise EscopoCivilIncompleto("A intervenção do despacho diverge da análise. Confira o pedido.")
    grupo = ""
    if escopo == "parcial" or re.search(RESTRICAO, contexto + " " + norm_rotulo(demanda.get("o_que_entra"))):
        recorte = pedido if re.search(RESTRICAO, norm_rotulo(pedido)) else str(demanda.get("o_que_entra") or "")
        if not recorte and escopo == "parcial":
            raise EscopoCivilIncompleto("O processo pede orçamento parcial sem indicar os serviços incluídos.")
        m = re.search(r"(?:somente|apenas|exclusivamente)\s+(?:(?:o|a) )?(?:grupo\s+)?([^.;]+)[.]?$", recorte, re.I)
        if not m and escopo == "parcial" and re.fullmatch(r"[\wÀ-ÿ ]{2,60}", recorte):
            m = re.fullmatch(r"(.+)", recorte)
        if not m or re.search(r"\b(exceto|excluindo|sem incluir)\b", norm_rotulo(contexto)):
            raise EscopoCivilIncompleto("Pedido parcial. Identifique o grupo exato do levantamento em ‘o que entra’, por exemplo ‘somente grupo Pintura’.")
        grupo = m[1].strip()
    if re.search(r"\b(?:exceto|sem incluir|excluindo)\b", norm_rotulo(str(demanda.get("o_que_entra") or ""))):
        raise EscopoCivilIncompleto("Há exclusões no pedido. Delimite os serviços antes de calcular.")
    modo, evidencias, _ = modalidade_documentada(textos_bdi)
    return {"modalidade_bdi": modo, "fontes_bdi": [t.split(" — ", 1)[0] for t in evidencias] if modo else [],
            "tipo": " e ".join(tipos), "saldo": "retomada" in tipos, "grupo": grupo,
            "fonte": ("Dados da obra" if manual else origem or
                      str(demanda.get("fonte") or ("análise do processo" if resumo else "arquivos enviados"))),
            "condicoes": [str(c) for c in demanda.get("condicoes", []) if c] if isinstance(demanda.get("condicoes"), list) else [],
            "pedido": (pedido or resumo or nomes)[:500]}
