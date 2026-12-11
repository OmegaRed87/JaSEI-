"""Distribuição de processos pela chefia, com revisão e confirmação no Telegram."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import monotonic
from unicodedata import normalize
from uuid import uuid4

import sei_resumo as R
import sei_unidades
from jasei import nucleo as N, processo_novo as PN, rotinas as RT, usuarios as US


@dataclass(frozen=True)
class Processo:
    numero: str
    pasta: Path
    pedido: str
    marcadores: tuple
    sugestao: str
    responsavel: str
    anotado: bool
    visualizado: bool
    classificacao: str = ""
    pedido_completo: str = ""


@dataclass
class Revisao:
    unidade: str
    processos: list
    marcadores: list
    equipe: dict
    assuntos: dict
    token: str = field(default_factory=lambda: uuid4().hex[:12])
    ate: float = field(default_factory=lambda: monotonic() + 1800)
    pagina: int = 0
    versao: int = 0
    escolhas: dict = field(default_factory=dict)
    plano: list | None = None
    rodizio: dict | None = None
    carga: Counter | None = None


_SESSOES = {}
_GRAVACOES = (("marcador", "marcador", "marcador_aplicado", "marcador '"),
             ("atribuir", "matricula", "atribuicao_aplicada", "atribuído a "),
             ("anotacao", "anotacao", "anotacao_aplicada", "anotação gravada"))


def _registro_recente(registros, campo, dados):
    registro = registros.get(campo) or {}
    coletado = dados.get("coletado_em")
    if not coletado or registro.get("em", "") >= coletado:
        return registro.get("valor") or ""
    return ""


def _processo_da_pasta(pasta, catalogo):
    from sei_planilha import com_distribuicao

    dados = R.ler_json(pasta / "dados.json")
    numero = dados.get("numero", "")
    if not re.fullmatch(r"\d{2}\.\d{1,2}\.\d{9}-\d", numero):
        return None
    estado = R.estado_do_processo(numero)
    if estado.get("em_caixa") is False or dados.get("em_caixa") is False:
        return None
    lista = R.listagem_mais_nova(pasta, dados, estado)
    if lista.get("em_caixa") is False:
        return None
    dados.update({k: lista[k] for k in ("marcadores", "atribuido_a", "anotacao", "nao_visualizado", "coletado_em")
                  if k in lista})
    dados = com_distribuicao(dados)
    registros = R.ler_json(R.arquivo_distribuicao(numero))
    marcadores = tuple(dados.get("marcadores") or ())
    responsavel = dados.get("atribuido_a") or ""
    analise, _ = R.analise_de(pasta, dados)
    sugestao = analise.get("marcador_sugerido")
    pedido = analise.get("pedido_curto")
    anotado = dados.get("anotacao") or _registro_recente(registros, "anotacao_aplicada", dados)
    return Processo(numero, pasta, " ".join(pedido.split())[:160] if isinstance(pedido, str) else "",
                    marcadores, sugestao if sugestao in catalogo else "", responsavel, bool(anotado),
                    not dados.get("nao_visualizado"), str(analise.get("classificacao") or ""),
                    R.texto(analise.get("pedido")))


def processos_da_caixa(chat, catalogo, *, apenas_pendentes=True, carga=None):
    processos = {}
    caixa = (sei_unidades.raiz() / "caixa").resolve()
    for pasta in R.pastas_da_caixa():
        if not pasta.resolve().is_relative_to(caixa):
            continue
        p = _processo_da_pasta(pasta, catalogo)
        if p:
            processos[p.numero] = p
    if carga is not None:
        carga.update(p.responsavel for p in processos.values() if p.responsavel)
    return {n: p for n, p in processos.items()
            if not (apenas_pendentes and p.marcadores and p.responsavel) and US.pode_ver_processo(chat, n)}


def _base_sugestao(processo):
    return {"marcadores": sorted(processo.marcadores), "sugestao": processo.sugestao,
            "classificacao": processo.classificacao}


def sugestao_vigente_no_disco(item):
    estado = R.estado_do_processo(item["numero"])
    caixa = (sei_unidades.raiz() / "caixa").resolve()
    candidatas = [Path(estado[k]) for k in ("pasta", "pasta_lista") if estado.get(k)]
    if not candidatas:
        anterior = R.achar_pasta(item["numero"])
        if anterior:
            candidatas.append(anterior)
    pasta = next((p for p in candidatas if p.resolve().is_relative_to(caixa) and (p / "dados.json").is_file()), None)
    if pasta is None:
        return False
    unidade = sei_unidades.ativa()
    p = _processo_da_pasta(pasta, sei_unidades.marcadores(unidade))
    equipe, assuntos = sei_unidades.equipe(unidade)
    if not p or p.numero != item["numero"] or not _item_vigente(p, item, equipe):
        return False
    return not item.get("matricula") or item["matricula"] in destinos(equipe, assuntos, p, unidade=unidade)


def equipe_sei(equipe):
    return {m: p for m, p in equipe.items() if p.get("usa_sei") is True and re.fullmatch(r"m\d+", m)}


_PESSOAL = (r"pessoal|rh|recursos humanos|estagio probatorio|progressao (?:horizontal|funcional)|"
            r"frequencia funcional|folha de pagamento|ferias|licenca (?:premio|medica|maternidade|paternidade)")
_DRENAGEM = r"drenag\w*|corregos?|galerias? (?:de )?(?:aguas )?pluvia(?:l|is)|bocas? de lobo"
_PAVIMENTACAO = r"paviment\w*|terraplen\w*|recape\w*|asfalt\w*"
_ARQUITETURA = r"arquitet\w*"
_EDIFICACAO = r"escolas?|cmeis?|predios?|pracas?|edific\w*|imovel|imoveis|parques?"
_FUNDACAO = r"fundac(?:ao|oes)"
_FUNDACAO_TIPO = r"profundas?|rasas?|superficiais?|estruturais?"
_FUNDACAO_INSTITUCIONAL = re.compile(
    rf"\bFundação(?=\s+(?:d[aeo]s?\s+)?(?!(?i:{_FUNDACAO_TIPO})\b)[A-ZÀ-ÖØ-Þ])")
_FUNDACAO_TECNICA = (rf"projetos? de {_FUNDACAO}|"
                    rf"(?:dimensionamento|execucao|reforco) (?:das? |de ){_FUNDACAO}|"
                    rf"{_FUNDACAO} (?:{_FUNDACAO_TIPO})")
_ORCAMENTO_PEDIDO = (r"^(?:(?:solicita\w*|elabora\w*|analisa\w*|revisa\w*|atualiza\w*) (?:[oa]s? |d[eo] )?)*"
                     r"orcamentos?\b")
_ADMINISTRATIVO = (r"^(?:(?:solicita\w*|encaminha\w*) (?:[oa]s? |d[aeo] )?)*"
                   r"(?:(?:compra(?:r)?|adquirir|aquisicao) (?:de )?materia(?:l|is) de expediente|"
                   r"materia(?:l|is) de expediente|"
                   r"expediente (?:administrativ\w*|d[ao]s? \w+)|"
                   r"(?:rotina|assunto|demanda|gestao) administrativ\w*)\b")
_PROJETOS = {
    "arquitetura": _ARQUITETURA,
    "drenagem": _DRENAGEM,
    "pavimentacao": _PAVIMENTACAO,
    "eletrico": r"eletri\w*|iluminacao|subestac\w*",
    "estrutural": rf"estrutur\w*|{_FUNDACAO_TECNICA}",
    "hidrossanitario": r"hidrossanit\w*|sanitar\w*|esgot\w*|instalac\w* hidraul\w*",
    "acessibilidade": r"acessib\w*|piso tatil",
}
_ORCAMENTOS = {"infraestrutura": rf"{_DRENAGEM}|{_PAVIMENTACAO}|oaes?|taludes?|pontes?|viadutos?",
               "civil": rf"{_ARQUITETURA}|{_EDIFICACAO}"}
_ORCAMENTOS_GENERICOS = {"infraestrutura": r"infraestrutura|infra", "civil": r"civil|reformas?"}


def _normalizar(texto):
    return normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()


def _tem(texto, palavras):
    return re.search(rf"\b(?:{palavras})\b", texto) is not None


def _disciplinas(regras, texto):
    return [nome for nome, palavras in regras.items() if _tem(texto, palavras)]


def destinos(equipe, assuntos, processo, marcador="", *, unidade=None):
    equipe = equipe_sei(equipe)
    unidade = unidade or sei_unidades.ativa()
    if unidade in ("GEREST", "GERCON"):
        texto = f"{processo.pedido} {processo.pedido_completo}"
        pedido = _normalizar(texto)
        marcadores = _normalizar(" ".join(processo.marcadores or (marcador or processo.sugestao,)))
        pessoal = _tem(pedido, _PESSOAL) or _tem(marcadores, _PESSOAL)
        if unidade == "GEREST":
            if pessoal:
                return [m for m, p in equipe.items() if p.get("area") == "Administrativo"]
            if _normalizar(processo.classificacao) != "elaboracao de estudo, projeto ou termo de referencia":
                return [m for m, p in equipe.items() if p.get("especialidade", "").startswith("Analista")]
            disciplinas = _disciplinas(_PROJETOS, _normalizar(_FUNDACAO_INSTITUCIONAL.sub("instituição", texto)))
            if not disciplinas and _tem(pedido, _FUNDACAO):
                return []
            disciplinas = disciplinas or _disciplinas(_PROJETOS, marcadores)
            if not disciplinas and _tem(pedido, rf"{_EDIFICACAO}|reformas?"):
                disciplinas = ["arquitetura"]
            if len(disciplinas) == 1:
                return [m for m, p in equipe.items()
                        if (especialidade := _normalizar(p.get("especialidade", ""))).startswith("projetista")
                        and _tem(especialidade, disciplinas[0])]
        else:
            finalidades = [_normalizar(t.strip()) for t in (processo.pedido, processo.pedido_completo)]
            disciplinas = _disciplinas(_ORCAMENTOS, pedido)
            orcamento_tecnico = disciplinas and any(re.match(_ORCAMENTO_PEDIDO, t) for t in finalidades)
            if not orcamento_tecnico and (pessoal or _tem(marcadores, r"licitac\w*|administrativ\w*")
                                          or any(re.match(_ADMINISTRATIVO, t) for t in finalidades)):
                return [m for m, p in equipe.items() if p.get("area") == "Gerência"]
            disciplinas = disciplinas or _disciplinas(_ORCAMENTOS_GENERICOS, pedido)
            if len(disciplinas) == 1:
                return [m for m, p in equipe.items() if _normalizar(p.get("area", "")) == disciplinas[0]
                        and _normalizar(p.get("especialidade", "")).startswith("orcamentista")]
        return []
    for nome in (*processo.marcadores, marcador or processo.sugestao):
        candidatos = assuntos.get(nome)
        if isinstance(candidatos, list):
            validos = [m for m in candidatos if m in equipe]
            if validos:
                return validos
    return []


def montar_item(processo, escolhas, equipe):
    item = {"numero": processo.numero, **escolhas}
    if not processo.visualizado or not escolhas:
        return {}
    responsavel = escolhas.get("matricula") or processo.responsavel
    if not processo.anotado and processo.pedido and responsavel in equipe:
        primeiro = equipe[responsavel]["nome"].split()[0]
        item.update(anotacao=f"{processo.pedido.rstrip('.')}. Fila: {primeiro}", responsavel_nota=responsavel)
    return item


def _chave_rodizio(candidatos):
    # Os assuntos atendidos pela mesma dupla compartilham a vez.
    return ",".join(sorted(candidatos))


def sugerir_plano(revisao, rodizio):
    ultimos = rodizio.copy()
    carga = (revisao.carga.copy() if revisao.carga is not None
             else Counter(p.responsavel for p in revisao.processos if p.responsavel))
    plano = []
    for processo in revisao.processos:
        if not processo.visualizado:
            continue
        escolhas = {}
        if not processo.marcadores and processo.sugestao:
            escolhas["marcador"] = processo.sugestao
        candidatos = destinos(revisao.equipe, revisao.assuntos, processo, unidade=revisao.unidade)
        if not processo.responsavel and candidatos:
            chave = _chave_rodizio(candidatos)
            ultimo = ultimos.get(chave)
            i = (candidatos.index(ultimo) + 1) % len(candidatos) if ultimo in candidatos else 0
            preferencia = candidatos[i:] + candidatos[:i]
            escolhido = preferencia[0]
            if revisao.unidade in ("GEREST", "GERCON"):
                escolhido = min(preferencia, key=lambda m: carga[m])
                carga[escolhido] += 1
            escolhas["matricula"] = escolhido
            if len(candidatos) > 1:
                ultimos[chave] = escolhido
        if item := montar_item(processo, escolhas, revisao.equipe):
            plano.append({**item, "base_sugestao": _base_sugestao(processo)})
    return plano


def _rodizio():
    return sei_unidades.estado("_rodizio_distribuicao.json")


def _responder(msg_id, texto, linhas=()):
    return N.editar(msg_id, texto, html=True, botoes={"inline_keyboard": linhas}, enriquecer=False)


def abrir(msg_id=None):
    chat = N.chat_atual()
    unidade = sei_unidades.ativa()
    if not US.pode_distribuir(chat, unidade):
        return _responder(msg_id, "🔒 Distribuição disponível para a chefia desta unidade.")
    equipe, assuntos = sei_unidades.equipe(unidade)
    marcadores = sei_unidades.marcadores(unidade)
    carga = Counter()
    processos = list(processos_da_caixa(chat, marcadores, carga=carga).values())
    if not processos:
        _SESSOES.pop(chat, None)
        return _responder(msg_id, f"Todos os processos disponíveis da {unidade} têm responsável e marcador.")
    revisao = Revisao(unidade, processos, marcadores, equipe, assuntos, carga=carga)
    _SESSOES[chat] = revisao
    return mostrar(revisao, msg_id)


def mostrar(revisao, msg_id):
    chat = N.chat_atual()
    if not US.pode_distribuir(chat, revisao.unidade):
        return _responder(msg_id, "🔒 A chefia da unidade precisa abrir a distribuição.")
    processo = revisao.processos[revisao.pagina]
    if not US.pode_ver_processo(chat, processo.numero):
        _SESSOES.pop(chat, None)
        return _responder(msg_id, "🔒 Seu acesso mudou. Abra novamente a distribuição.")
    escolhas = revisao.escolhas.get(processo.numero, {})
    revisao.versao += 1

    def botao(texto, acao):
        return N.b(texto, f"dca:{revisao.token}:{revisao.versao}:{acao}")

    marcador = ", ".join(processo.marcadores) or escolhas.get("marcador")
    marcador = marcador or (f"{processo.sugestao} (sugerido)" if processo.sugestao else "Sem marcador")
    responsavel = escolhas.get("matricula") or processo.responsavel
    nome = revisao.equipe.get(responsavel, {}).get("nome", responsavel)
    texto = (f"🗂️ <b>Distribuir processos · {revisao.unidade}</b> · {revisao.pagina + 1}/{len(revisao.processos)}\n"
             f"<b>{processo.numero}</b>\n{N.h_(processo.pedido or 'Pedido não informado')}\n"
             f"Marcador: {N.h_(marcador)}\nResponsável: {N.h_(nome or 'Sem responsável')}")
    linhas = []
    if not processo.visualizado:
        texto += "\nProcesso ainda não visualizado no SEI."
    else:
        if not processo.marcadores:
            for i, m in enumerate(revisao.marcadores):
                prefixo = "✓ " if escolhas.get("marcador") == m else "⭐ " if m == processo.sugestao else ""
                linhas.append([botao(prefixo + m, f"m:{i}")])
        if not processo.responsavel:
            sugeridos = destinos(revisao.equipe, revisao.assuntos, processo, escolhas.get("marcador", ""),
                                 unidade=revisao.unidade)
            if revisao.carga is not None and revisao.unidade in ("GEREST", "GERCON"):
                sugeridos.sort(key=lambda m: revisao.carga[m])
            equipe = list(equipe_sei(revisao.equipe).items())
            grupos = defaultdict(list)
            if sugeridos:
                indices = {m: i for i, (m, _) in enumerate(equipe)}
                grupos["Sugestões de responsável"] = [botao(("✓ " if m == responsavel else "⭐ ") + revisao.equipe[m]["nome"],
                                                           f"s:{indices[m]}") for m in sugeridos]
            for i, (matricula, pessoa) in enumerate(equipe):
                if matricula not in sugeridos:
                    texto_botao = ("✓ " if matricula == responsavel else "") + pessoa["nome"]
                    grupos[pessoa.get("area") or "Equipe"].append(botao(texto_botao, f"s:{i}"))
            for area, botoes in grupos.items():
                linhas.append([N.b(area, "noop")])
                linhas.extend([b] for b in botoes)
    navegacao = []
    if revisao.pagina:
        navegacao.append(botao("◀️ Anterior", "anterior"))
    navegacao.append(botao("Pular", "pular"))
    navegacao.append(botao("▶️ Próximo" if revisao.pagina < len(revisao.processos) - 1 else "Revisar plano", "proximo"))
    linhas.extend([navegacao, [botao("⚡ Aplicar sugestões", "sugerir"), botao("Revisar plano", "revisar")]])
    return _responder(msg_id, texto, linhas)


def resumir(revisao, msg_id):
    revisao.versao += 1
    plano = revisao.plano
    if not plano:
        revisao.plano = None
        mostrar(revisao, msg_id)
        return N.enviar("O plano está vazio. Selecione um marcador ou um responsável para continuar.")
    chat = N.chat_atual()
    if any(not US.pode_ver_processo(chat, item["numero"]) for item in plano):
        _SESSOES.pop(chat, None)
        return _responder(msg_id, "🔒 Seu acesso mudou. Abra novamente a distribuição.")
    processos = {p.numero: p for p in revisao.processos}
    por_servidor = defaultdict(Counter)
    for item in plano:
        m = item.get("matricula") or processos[item["numero"]].responsavel
        por_servidor[m].update(chave for chave in ("marcador", "matricula", "anotacao") if chave in item)
    marcadores = sum("marcador" in item for item in plano)
    atribuicoes = sum("matricula" in item for item in plano)
    notas = sum("anotacao" in item for item in plano)
    linhas = [f"<b>Confirmar distribuição · {revisao.unidade}</b>",
              f"{len(plano)} processo(s) · {marcadores} marcador(es) · "
              f"{atribuicoes} atribuição(ões) · {notas} nota(s)"]
    for m, quantidades in por_servidor.items():
        nome = revisao.equipe.get(m, {}).get("nome", m or "Sem responsável")
        linhas.append(f"• {N.h_(nome)} · {quantidades['marcador']} marc. · {quantidades['matricula']} atrib. · "
                      f"{quantidades['anotacao']} notas")
    linhas.append(f"Primeiro processo: {plano[0]['numero']}")
    prefixo = f"dca:{revisao.token}:{revisao.versao}:"
    return _responder(msg_id, "\n".join(linhas), [
        [N.b("🧪 Aplicar só o 1º", prefixo + "primeiro"), N.b("✅ Aplicar todos", prefixo + "todos")],
        [N.b("◀️ Voltar ao plano", prefixo + "voltar"), N.b("❌ Cancelar", prefixo + "cancelar")],
    ])


def tratar_botao(dado, msg_id):
    chat = N.chat_atual()
    unidade = sei_unidades.ativa()
    if not US.pode_distribuir(chat, unidade):
        return
    if dado == "abrir":
        return abrir(msg_id)
    token, _, acao = dado.partition(":")
    versao, _, acao = acao.partition(":")
    revisao = _SESSOES.get(chat)
    if (not revisao or revisao.token != token or str(revisao.versao) != versao
            or revisao.unidade != unidade or revisao.ate < monotonic()):
        return N.enviar("Abra a distribuição da unidade novamente. Este botão expirou.")
    if acao == "cancelar":
        _SESSOES.pop(chat, None)
        return _responder(msg_id, "❌ Distribuição cancelada.")
    if acao in ("primeiro", "todos"):
        if revisao.plano:
            return confirmar(revisao, msg_id, primeiro=acao == "primeiro")
        return
    if acao == "voltar":
        revisao.plano = revisao.rodizio = None
        return mostrar(revisao, msg_id)
    if revisao.plano is not None:
        return
    processo = revisao.processos[revisao.pagina]
    if acao.startswith(("m:", "s:")) and processo.visualizado:
        campo, _, indice = acao.partition(":")
        catalogo = revisao.marcadores if campo == "m" else list(equipe_sei(revisao.equipe))
        livre = not (processo.marcadores if campo == "m" else processo.responsavel)
        if livre and indice.isascii() and indice.isdigit() and int(indice) < len(catalogo):
            chave = "marcador" if campo == "m" else "matricula"
            escolhas = revisao.escolhas.setdefault(processo.numero, {})
            valor = catalogo[int(indice)]
            if escolhas.get(chave) == valor:
                escolhas.pop(chave)
            else:
                escolhas[chave] = valor
    elif acao == "anterior":
        revisao.pagina = max(0, revisao.pagina - 1)
    elif acao in ("pular", "proximo"):
        if acao == "pular":
            revisao.escolhas.pop(processo.numero, None)
        if revisao.pagina < len(revisao.processos) - 1:
            revisao.pagina += 1
        else:
            acao = "revisar"
    if acao == "sugerir":
        revisao.rodizio = R.ler_json(_rodizio())
        revisao.plano = sugerir_plano(revisao, revisao.rodizio)
        return resumir(revisao, msg_id)
    if acao == "revisar":
        revisao.rodizio = None
        revisao.plano = [item for p in revisao.processos
                         if (item := montar_item(p, revisao.escolhas.get(p.numero, {}), revisao.equipe))]
        return resumir(revisao, msg_id)
    return mostrar(revisao, msg_id)


def confirmar(revisao, msg_id, *, primeiro):
    tarefa = N.tarefa_atual()
    painel = N.Painel(f"Distribuição de processos · {revisao.unidade}", "🗂️")
    if not tarefa.ocupar("distribuição de processos", painel, True):
        return painel.concluir(N.msg_ocupado(), "⏳")
    plano = revisao.plano[:1] if primeiro else revisao.plano
    _SESSOES.pop(N.chat_atual(), None)
    try:
        _responder(msg_id, "Distribuição confirmada. Acompanhe o andamento na próxima mensagem.")
        N.em_thread(executar, revisao, plano, painel, _entregar_tarefa=True)
    except Exception:
        tarefa.liberar()
        raise


def _caixa_para_executar(revisao, chat):
    equipe, assuntos = sei_unidades.equipe(revisao.unidade)
    marcadores = sei_unidades.marcadores(revisao.unidade)
    if (equipe, assuntos, marcadores) != (revisao.equipe, revisao.assuntos, revisao.marcadores):
        return {}
    if revisao.rodizio is not None and R.ler_json(_rodizio()) != revisao.rodizio:
        return {}
    return processos_da_caixa(chat, marcadores, apenas_pendentes=False)


def _item_vigente(p, item, equipe):
    if not p or not p.visualizado or (item.get("marcador") and p.marcadores) or (item.get("matricula") and p.responsavel):
        return False
    base = item.get("base_sugestao")
    if base is not None and base != _base_sugestao(p):
        return False
    escolhas = {k: item[k] for k in ("marcador", "matricula") if k in item}
    aplicado = {k: v for k, v in item.items() if k != "base_sugestao"}
    return montar_item(p, escolhas, equipe) == aplicado


def registrar_resultado(plano, atuais, resultado, chat, revisao):
    itens = {item["numero"]: item for item in plano}
    por = str(chat)
    em = datetime.now().isoformat(timespec="seconds")
    rodizio = revisao.rodizio.copy() if revisao.rodizio is not None else None
    falhas = []
    for feito in resultado.get("itens") or []:
        numero = feito.get("numero")
        if numero not in itens:
            continue
        item = itens[numero]
        registros = {campo: {"valor": item[chave], "em": em, "por": por}
                     for acao, chave, campo, prefixo in _GRAVACOES
                     if chave in item and feito.get(acao, "").startswith(prefixo)}
        if not registros:
            continue
        arq = R.arquivo_distribuicao(numero)
        try:
            with RT.trava_campos_da_analise(numero):
                N._gravar_json_atomico(arq, {**R.ler_json(arq), **registros}, modo=0o600)
        except (OSError, ValueError) as erro:
            N.evento("erro", onde="registro da distribuição", processo=numero, erro=str(erro)[:200])
            falhas.append(numero)
        if rodizio is not None and "atribuicao_aplicada" in registros:
            candidatos = destinos(revisao.equipe, revisao.assuntos, atuais[numero], item.get("marcador", ""),
                                  unidade=revisao.unidade)
            if len(candidatos) > 1:
                rodizio[_chave_rodizio(candidatos)] = item["matricula"]
    if rodizio is not None and rodizio != revisao.rodizio:
        N._gravar_json_atomico(_rodizio(), rodizio, modo=0o600)
    return falhas


def _relatorio(resultado, chat):
    detalhes = []
    diagnostico = resultado.get("diagnostico")
    for item in resultado.get("itens") or []:
        diagnostico = item.get("diagnostico") or diagnostico
        dados = [item[k] for k in ("marcador", "atribuir", "anotacao", "pulado", "conferência") if item.get(k)]
        detalhes.append(f"• {item['numero']} · " + " · ".join(dados))
    if diagnostico:
        tela = Path(diagnostico) / "tela.png"
        detalhes.append(f"Tela de diagnóstico: {tela}")
        # A captura pode mostrar a sessão inteira. Só o administrador recebe o arquivo.
        if chat == N.CHAT_ID and tela.is_file():
            N.enviar_arquivo(tela, "Tela onde a distribuição parou")
    return "\n".join(detalhes)


def executar(revisao, plano, painel):
    chat = N.chat_atual()
    try:
        if not US.pode_distribuir(chat, revisao.unidade):
            return painel.concluir("A chefia da unidade precisa confirmar a distribuição.", "🔒")
        atuais = _caixa_para_executar(revisao, chat)
        if not atuais:
            return painel.concluir("A caixa, o acesso ou a fila do rodízio mudou. Abra a distribuição e revise o plano atualizado.", "⚠️")
        aptos = [item for item in plano if _item_vigente(atuais.get(item["numero"]), item, revisao.equipe)]
        descartados = len(plano) - len(aptos)
        if not aptos:
            return painel.concluir("A caixa ou o acesso mudou. Abra a distribuição e revise o plano atualizado.", "⚠️")
        painel.atualizar(0.0, etapa="Aplicando o plano confirmado…", forcar=True)
        with TemporaryDirectory(prefix="jasei-distribuicao-") as tmp:
            entrada = Path(tmp) / "plano.json"
            N._gravar_json_atomico(entrada, aptos, modo=0o600)
            resultado = PN.rodar_preparar(["aplicar-lote", str(entrada), str(entrada.with_name("resultado.json"))],
                                         painel, chat_distribuicao=chat)
        falhas = registrar_resultado(aptos, atuais, resultado, chat, revisao)
        if (not US.pode_distribuir(chat, revisao.unidade)
                or any(not US.pode_ver_processo(chat, item["numero"]) for item in plano)):
            confirmados = sum(any(i.get(k, "").startswith(prefixo) for k, _, _, prefixo in _GRAVACOES)
                              for i in resultado.get("itens", []))
            return painel.concluir(f"Seu acesso mudou durante a execução. Processos com gravações confirmadas: {confirmados}.", "🔒")
        mensagem = resultado.get("mensagem", "A execução terminou.")
        if descartados:
            mensagem += f" {descartados} item(ns) descartado(s) por mudança na caixa ou no acesso."
        if falhas:
            mensagem += f" Registro local pendente para {len(falhas)} processo(s)."
        pulados = descartados or any(item.get("pulado") for item in resultado.get("itens", []))
        painel.concluir(N.h_(mensagem), "✅" if resultado.get("ok") and not (falhas or pulados) else "⚠️")
        if detalhes := _relatorio(resultado, chat):
            N.enviar(detalhes, enriquecer=False)
    except (OSError, ValueError) as erro:
        N.evento("erro", onde="distribuição", erro=repr(erro)[:300])
        painel.concluir("A distribuição parou. Consulte o registro do robô antes de repetir.", "⚠️")
