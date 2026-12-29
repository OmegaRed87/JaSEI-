"""Distribuição de processos pela chefia, com revisão e confirmação no Telegram."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime
import fcntl
import json
from math import log, sqrt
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
    atribuicoes: tuple = ()          # ((unidade, quem, para), ...) do andamento, da mais antiga à mais nova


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
    aprendida: "BaseAprendida | None" = None
    pulados: set = field(default_factory=set)
    sugestoes: dict = field(default_factory=dict)

    def base_aprendida(self):
        if self.aprendida is None and self.unidade in _UNIDADES_APRENDIDAS:
            with sei_unidades.usar(self.unidade):
                caixa = processos_da_caixa(N.chat_atual(), self.marcadores, apenas_pendentes=False)
            self.aprendida = BaseAprendida(self.unidade, self.equipe, caixa.values())
        return self.aprendida


_SESSOES = {}
_UNIDADES_APRENDIDAS = ("GEREST", "GERCON")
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
                    R.texto(analise.get("pedido")), _atribuicoes(dados))


def _atribuicoes(dados):
    def quando(a):
        achado = re.match(r"(\d\d)/(\d\d)/(\d{4}) (\d\d:\d\d)", a.get("data") or "")
        return achado.group(3, 2, 1, 4) if achado else ()
    lista = []
    # 2026-12-22 (auditoria): o SEI lista primeiro a atribuição mais recente, inclusive nos empates.
    for a in reversed(dados.get("andamentos") or []):
        achado = isinstance(a, dict) and re.match(r"Processo atribuído para (m\d+)", a.get("descricao") or "")
        if achado and quando(a):
            lista.append((quando(a), (a.get("unidade") or "", a.get("usuario") or "", achado.group(1))))
    return tuple(item for _, item in sorted(lista, key=lambda x: x[0]))


def _ler_caixa(catalogo):
    processos = {}
    caixa = (sei_unidades.raiz() / "caixa").resolve()
    for pasta in R.pastas_da_caixa():
        if not pasta.resolve().is_relative_to(caixa):
            continue
        p = _processo_da_pasta(pasta, catalogo)
        if p:
            processos[p.numero] = p
    return processos


def processos_da_caixa(chat, catalogo, *, apenas_pendentes=True, carga=None):
    processos = _ler_caixa(catalogo)
    if carga is not None:
        carga.update(p.responsavel for p in processos.values() if p.responsavel)
    pode_ver = US.filtro_processos(chat)
    return {n: p for n, p in processos.items()
            if not (apenas_pendentes and p.marcadores and p.responsavel)
            and (pode_ver is None or pode_ver(n))}


def _base_sugestao(processo):
    return {"marcadores": sorted(processo.marcadores), "sugestao": processo.sugestao,
            "classificacao": processo.classificacao}


def sugestao_vigente_no_disco(item, *, chat=None):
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
    catalogo = sei_unidades.marcadores(unidade)
    p = _processo_da_pasta(pasta, catalogo)
    equipe, assuntos = sei_unidades.equipe(unidade)
    if not p or p.numero != item["numero"]:
        return False
    aprendida = None
    numeros = (item.get("base_sugestao") or {}).get("processos_aprendizado")
    if item.get("matricula") and numeros and unidade in _UNIDADES_APRENDIDAS:
        # Relê a caixa a cada item: um exemplo pode ter mudado de responsável no meio do lote (Astra, dist2).
        quem = N.chat_atual() if chat is None else chat
        caixa = processos_da_caixa(quem, catalogo, apenas_pendentes=False)
        aprendida = _base_dos_exemplos(unidade, equipe, caixa, numeros)
    return _item_vigente(p, item, equipe, assuntos, unidade, aprendida, validar_destino=True)


def equipe_sei(equipe):
    return {m: p for m, p in equipe.items() if p.get("usa_sei") is True and re.fullmatch(r"m\d+", m)}


_PESSOAL = (r"pessoal|rh|recursos humanos|estagio probatorio|progressao (?:horizontal|funcional)|"
            r"frequencia funcional|folha de pagamento|ferias|licenca (?:premio|medica|maternidade|paternidade)")
_DRENAGEM = r"drenag\w*|corregos?|galerias? (?:de )?(?:aguas )?pluvia(?:l|is)|bocas? de lobo"
_PAVIMENTACAO = r"paviment\w*|terraplen\w*|recape\w*|asfalt\w*"
_ARQUITETURA = r"arquitet\w*"
_EDIFICACAO = r"escolas?|cmeis?|predios?|pracas?|edific\w*|imovel|imoveis|parques?"
# "Fundação" é ambígua (estrutura × instituição, ex.: Fundação Municipal de Ensino): sempre escolha manual.
_FUNDACAO = r"fundac(?:ao|oes)"
_PEDE_PROJETO = "Elaboração de estudo, projeto ou termo de referência"
# 12/12 (dono): projeto ligado a bombeiros (incêndio e pânico) vai para as arquitetas Bethânia, Cylaine e Débora.
_BOMBEIROS = r"bombeiros?|cbm-?go|incendios?|panico|pscip|ppci|prevencao e combate"
_ARQUITETAS_BOMBEIROS = ("m892220", "m842745", "m890669")
_ORCAMENTO_PEDIDO = (r"^(?:(?:solicita\w*|elabora\w*|analisa\w*|revisa\w*|atualiza\w*) (?:[oa]s? |d[eo] )?)*"
                     r"orcamentos?\b")
_ADMINISTRATIVO = (r"^(?:(?:solicita\w*|encaminha\w*) (?:[oa]s? |d[aeo] )?)*"
                   r"(?:(?:compra(?:r)?|adquirir|aquisicao) (?:de )?materia(?:l|is)|"
                   r"materia(?:l|is) de expediente|"
                   r"expediente (?:administrativ\w*|d[ao]s? \w+)|"
                   r"(?:rotina|assunto|demanda|gestao) administrativ\w*)\b")
_ORCAMENTOS = {"infraestrutura": rf"{_DRENAGEM}|{_PAVIMENTACAO}|oaes?|taludes?|pontes?|viadutos?",
               "civil": rf"{_ARQUITETURA}|{_EDIFICACAO}"}
_ORCAMENTOS_GENERICOS = {"infraestrutura": r"infraestrutura|infra", "civil": r"civil|reformas?"}
_PALAVRAS_COMUNS = frozenset(
    "de da do das dos e a o as os em no na nos nas para por com sobre que se ao aos um uma pedido unidade "
    "interessado chefia despacho manda gerest gercon seinfra informacoes informacao processo".split()
)


def _normalizar(texto):
    return normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()


def _tem(texto, palavras):
    return re.search(rf"\b(?:{palavras})\b", texto) is not None


def _disciplinas(regras, texto):
    return [nome for nome, palavras in regras.items() if _tem(texto, palavras)]


def _texto_pedido(processo):
    return _normalizar(f"{processo.pedido} {processo.pedido_completo}")


def _termos(processo):
    texto = f"{_texto_pedido(processo)} {_normalizar(' '.join(processo.marcadores))}"
    return Counter(palavra for palavra in re.findall(r"[a-z]{4,}", texto) if palavra not in _PALAVRAS_COMUNS)


def _vetor(termos, pesos, peso_inedito=0):
    vetor = {palavra: quantidade * pesos.get(palavra, peso_inedito) for palavra, quantidade in termos.items()}
    norma = sqrt(sum(peso * peso for peso in vetor.values())) or 1
    return {palavra: peso / norma for palavra, peso in vetor.items() if peso}


def _alvo_do_exemplo(processo, unidade, atribuidores):
    """Responsável que ensina a base: com quem atribui marcado na equipe (GEREST: Paulo Everardo), a última
    atribuição feita por ele; senão o responsável atual."""
    if not atribuidores:
        return processo.responsavel
    feitas = [para for un, quem, para in processo.atribuicoes if quem in atribuidores and un.split("/")[-1] == unidade]
    return feitas[-1] if feitas else ""


def _arquivo_decisoes(unidade):
    return sei_unidades.estado("_distribuicao_aprendida.json", unidade)


def _guardar_decisoes(unidade, novas):
    arq = _arquivo_decisoes(unidade)
    arq.parent.mkdir(parents=True, exist_ok=True)
    with arq.with_suffix(".lock").open("a") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        anteriores = R.ler_json_estrito(arq) if arq.exists() else []
        if not isinstance(anteriores, list):
            raise ValueError("Histórico de distribuição inválido")
        N._gravar_json_atomico(arq, (anteriores + novas)[-2000:], modo=0o600)


class BaseAprendida:
    def __init__(self, unidade, equipe, processos):
        # 11/12 (dono): aprende com quem faz as atribuições, não com as que o robô gravou (erro 45% → 31%).
        atribuidores = {m for m, p in equipe.items() if p.get("atribui") is True}
        equipe = equipe_sei(equipe)
        processos = list(processos)
        self.responsaveis = {p.numero: p.responsavel for p in processos if p.responsavel in equipe}
        historico = R.ler_json(_arquivo_decisoes(unidade))
        self.decisoes = historico if isinstance(historico, list) else []
        # 29/12/2026 (dono): a última escolha do administrador ensina mesmo sem atribuição do Paulo.
        decisoes = {d["numero"]: d for d in self.decisoes}
        self.corrigidas = {n for n, d in decisoes.items() if d["origem"] == "corrigido"}
        alvos = {p.numero: decisoes[p.numero]["escolhido"] if p.numero in decisoes
                 else _alvo_do_exemplo(p, unidade, atribuidores) for p in processos}
        exemplos = {p.numero: replace(p, responsavel=alvos[p.numero]) for p in processos
                    if alvos[p.numero] in equipe and equipe[alvos[p.numero]].get("especialidade")}
        self.numeros = sorted(exemplos)
        self.fontes = sorted(exemplos.keys() | self.responsaveis.keys())
        self.especialidades = {n: _perfil(equipe, exemplos[n].responsavel) for n in self.numeros}
        # A ordem dos números desempata vizinhos com a mesma similaridade.
        if unidade == "GEREST":
            termos = {n: _termos(exemplos[n]) for n in self.numeros}
            frequencias = Counter(palavra for contagem in termos.values() for palavra in contagem)
            self.pesos = {palavra: log(len(termos) / frequencia) for palavra, frequencia in frequencias.items()}
            # Com um único pedido aprendido, todos os termos teriam peso zero.
            if decisoes.keys() & exemplos.keys() and not any(self.pesos.values()):
                self.pesos = dict.fromkeys(frequencias, 1)
            self.vetores = {n: _vetor(contagem, self.pesos) for n, contagem in termos.items()}
        else:
            self.marcadores = defaultdict(list)
            self.disciplinas = defaultdict(list)
            for n in self.numeros:
                p = exemplos[n]
                self.marcadores[tuple(sorted(p.marcadores))].append(n)
                self.disciplinas[tuple(_disciplinas(_ORCAMENTOS, _texto_pedido(p)))].append(n)

    def parecidos(self, processo):
        # Termos inéditos contam na norma do pedido como palavras raras, sem aumentar a similaridade.
        vetor = _vetor(_termos(processo), self.pesos, log(len(self.numeros) + 1))
        vizinhos = []
        for numero, exemplo in self.vetores.items():
            if numero != processo.numero:
                peso = sum(valor * exemplo.get(palavra, 0) for palavra, valor in vetor.items())
                if peso >= 0.25:
                    vizinhos.append((numero, peso))
        vizinhos.sort(key=lambda vizinho: (-vizinho[1], vizinho[0]))
        vizinhos = vizinhos[:5]
        votos = Counter()
        for numero, peso in vizinhos:
            votos[self.especialidades[numero]] += peso * (2 if numero in self.corrigidas else 1)
        if votos:
            especialidade, peso = votos.most_common(1)[0]
            if peso >= 0.8 * sum(votos.values()):
                return especialidade, [n for n, _ in vizinhos if self.especialidades[n] == especialidade]
        return "", []

    def maioria(self, indice, chave, numero):
        if chave:
            votos = Counter()
            for n in indice.get(chave, ()):
                if n != numero:
                    votos[self.especialidades[n]] += 2 if n in self.corrigidas else 1
            (especialidade, primeiro), (_, segundo) = (votos.most_common(2) + [("", 0)] * 2)[:2]
            if primeiro >= 2 and primeiro >= 2 * segundo:
                return especialidade
        return ""


def _base_dos_exemplos(unidade, equipe, caixa, numeros):
    return BaseAprendida(unidade, equipe, [caixa[n] for n in numeros if n in caixa])


def destinos(equipe, assuntos, processo, marcador="", *, unidade=None, aprendida=None):
    return _destinos_com_motivo(equipe, assuntos, processo, marcador, unidade or sei_unidades.ativa(), aprendida)[0]


def _destinos_com_motivo(equipe, assuntos, processo, marcador, unidade, aprendida, *, pode_citar=None):
    if unidade == "DIRPPO":
        return [], ""
    equipe = equipe_sei(equipe)
    if unidade in _UNIDADES_APRENDIDAS:
        pedido = _texto_pedido(processo)
        marcador = marcador or processo.sugestao
        nomes = processo.marcadores or ((marcador,) if marcador else ())
        marcadores = _normalizar(" ".join(nomes))
        pessoal = _tem(pedido, _PESSOAL) or _tem(marcadores, _PESSOAL)
        # 12/12 (dono): processo que volta à unidade vai para quem já cuidou dele aqui (última atribuição na unidade).
        anteriores = [para for un, _quem, para in processo.atribuicoes if un.split("/")[-1] == unidade and para in equipe]
        # Só sem responsável: o histórico de andamentos do disco pode ser mais velho que a atribuição atual.
        if anteriores and not processo.responsavel:
            return [anteriores[-1]], f"já esteve com {equipe[anteriores[-1]]['nome'].split()[0]}"

        def mesmo_caso(permitidos):
            if aprendida and aprendida.responsaveis and not processo.responsavel and not anteriores:
                with sei_unidades.usar(unidade):
                    relacionados = R.relacionados_auto(processo.numero)
                for r in relacionados:
                    n = r["processo"]
                    m = aprendida.responsaveis.get(n)
                    if r.get("tipo") == "mesmo caso" and n != processo.numero and m in permitidos:
                        origem = f" do {n}" if pode_citar is None or pode_citar(n) else ""
                        return [m], f"mesmo caso{origem}, com {equipe[m]['nome'].split()[0]}"

        resumo = _normalizar(processo.pedido)   # bombeiros: pelo pedido resumido (o completo cita incêndio em laudos)
        if unidade == "GEREST" and not pessoal and _tem(resumo, _BOMBEIROS) and not resumo.startswith("ciencia"):
            arquitetas = [m for m in _ARQUITETAS_BOMBEIROS if m in equipe]
            if arquitetas:
                return mesmo_caso(arquitetas) or (arquitetas, "projeto ligado a bombeiros: arquitetas")
        if unidade == "GEREST":
            # Regra do dono (11/12/2026, perfil da GEREST): projetista só recebe pedido de projeto, na especialidade
            # que o aprendido com o Paulo Everardo indicar; o resto vai para os analistas e pessoal para o administrativo.
            if pessoal:
                administrativo = [m for m, p in equipe.items() if p.get("area") == "Administrativo"]
                return mesmo_caso(administrativo) or (administrativo, "assunto de pessoal")
            if processo.classificacao != _PEDE_PROJETO:
                analistas = [m for m, p in equipe.items() if p.get("especialidade", "").startswith("Analista")]
                motivo = f"não pede projeto ({processo.classificacao or 'sem classificação'}): analistas"
                return mesmo_caso(analistas) or (analistas, motivo)
            if _tem(pedido, _FUNDACAO):
                return [], ""
            if aprendida:
                projetistas = [m for m, p in equipe.items() if p.get("especialidade", "").startswith("Projetista")]
                if caso := mesmo_caso(projetistas):
                    return caso
                especialidade, exemplos = aprendida.parecidos(processo)
                if especialidade.startswith("Projetista"):
                    citados = [n for n in exemplos if pode_citar is None or pode_citar(n)][:2]
                    motivo = f"parecido com {' e '.join(citados)}" if citados else "pedidos parecidos"
                    motivo = f"{motivo} ({especialidade})"
                    return _por_especialidade(equipe, especialidade), motivo
            return [], ""
        return _destinos_gercon(equipe, processo, pedido, nomes, marcadores, pessoal, aprendida, mesmo_caso)
    for nome in (*processo.marcadores, marcador or processo.sugestao):
        candidatos = assuntos.get(nome)
        if isinstance(candidatos, list):
            validos = [m for m in candidatos if m in equipe]
            if validos:
                return validos, f"marcador {nome}"
    return [], ""


def _perfil(equipe, matricula):
    """Especialidade; com a área quando ela se repete em áreas diferentes (GERCON: Orçamentista Civil × Infra)."""
    pessoa = equipe[matricula]
    esp = pessoa.get("especialidade", "")
    areas = {p.get("area") for p in equipe.values() if p.get("especialidade") == esp}
    return f"{esp} · {pessoa.get('area', '')}" if len(areas) > 1 else esp


def _por_especialidade(equipe, especialidade):
    """Quem tem a especialidade; a "reserva" (equipe.json) só entra quando não há ninguém dela (dono, 17/12/2026:
    Genésio é reserva do elétrico). Na escolha manual a equipe inteira continua nos botões."""
    titulares = [m for m in equipe if _perfil(equipe, m) == especialidade]
    return titulares or [m for m, p in equipe.items() if especialidade in (p.get("reserva") or [])]


def _destinos_gercon(equipe, processo, pedido, nomes, marcadores, pessoal, aprendida, mesmo_caso):
    finalidades = [_normalizar(t.strip()) for t in (processo.pedido, processo.pedido_completo)]
    disciplinas = _disciplinas(_ORCAMENTOS, pedido)
    orcamento_tecnico = disciplinas and any(re.match(_ORCAMENTO_PEDIDO, t) for t in finalidades)
    if pessoal or (not orcamento_tecnico and (_tem(marcadores, r"licitac\w*|administrativ\w*")
                                              or any(re.match(_ADMINISTRATIVO, t) for t in finalidades))):
        motivo = "assunto de pessoal" if pessoal else "licitação ou expediente administrativo"
        gerencia = [m for m, p in equipe.items() if p.get("area") == "Gerência"]
        return mesmo_caso(gerencia) or (gerencia, motivo)
    objeto = disciplinas or _disciplinas(_ORCAMENTOS_GENERICOS, pedido)
    tecnicos = [m for m, p in equipe.items() if _normalizar(p.get("area", "")) in objeto
                and _normalizar(p.get("especialidade", "")).startswith("orcamentista")]
    if caso := mesmo_caso(tecnicos if objeto else equipe):
        return caso
    if aprendida:
        chave = tuple(sorted(nomes))
        if especialidade := aprendida.maioria(aprendida.marcadores, chave, processo.numero):
            return _por_especialidade(equipe, especialidade), f"marcador {', '.join(chave)}"
        if especialidade := aprendida.maioria(aprendida.disciplinas, tuple(disciplinas), processo.numero):
            return _por_especialidade(equipe, especialidade), _motivo_orcamento(disciplinas)
    if len(objeto) == 1:
        return tecnicos, _motivo_orcamento(objeto)
    return [], ""


def _motivo_orcamento(disciplinas):
    return f"{' e '.join(disciplinas)} no pedido"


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


def _sugestao(revisao, processo, marcador=""):
    return _destinos_com_motivo(revisao.equipe, revisao.assuntos, processo, marcador, revisao.unidade,
                                revisao.base_aprendida(), pode_citar=lambda n: US.pode_ver_processo(N.chat_atual(), n))


def sugerir_plano(revisao, rodizio):
    ultimos = rodizio.copy()
    aprendida = revisao.base_aprendida()
    carga = (revisao.carga.copy() if revisao.carga is not None
             else Counter(p.responsavel for p in revisao.processos if p.responsavel))
    carga.update(escolha["matricula"] for n, escolha in revisao.escolhas.items()
                 if n not in revisao.pulados and escolha.get("matricula"))
    plano = []
    for processo in revisao.processos:
        if not processo.visualizado or processo.numero in revisao.pulados:
            continue
        # O usuário também pode ter desmarcado a única opção. Não repor uma sugestão nesse caso.
        if processo.numero in revisao.escolhas:
            manual = montar_item(processo, revisao.escolhas[processo.numero], revisao.equipe)
            if manual:
                plano.append(manual)
            continue
        escolhas = {}
        if not processo.marcadores and processo.sugestao:
            escolhas["marcador"] = processo.sugestao
        candidatos, motivo = ([], "") if processo.responsavel else _sugestao(revisao, processo)
        if candidatos:
            chave = _chave_rodizio(candidatos)
            ultimo = ultimos.get(chave)
            i = (candidatos.index(ultimo) + 1) % len(candidatos) if ultimo in candidatos else 0
            preferencia = candidatos[i:] + candidatos[:i]
            escolhido = preferencia[0]
            if revisao.unidade in _UNIDADES_APRENDIDAS:
                escolhido = min(preferencia, key=lambda m: carga[m])
                carga[escolhido] += 1
            escolhas["matricula"] = escolhido
            revisao.sugestoes[processo.numero] = escolhido, motivo
            if len(candidatos) > 1:
                ultimos[chave] = escolhido
        if item := montar_item(processo, escolhas, revisao.equipe):
            base = _base_sugestao(processo)
            if aprendida is not None and "matricula" in item:
                # A validação relê estes exemplos, sem incorporar processos que chegaram depois.
                base["processos_aprendizado"] = aprendida.fontes
            plano.append({**item, "base_sugestao": base})
    return plano


def _rodizio():
    return sei_unidades.estado("_rodizio_distribuicao.json")


def _responder(msg_id, texto, linhas=()):
    return N.editar(msg_id, texto, html=True, botoes={"inline_keyboard": linhas}, enriquecer=False)


def abrir(msg_id=None):
    chat = N.chat_atual()
    unidade = sei_unidades.ativa()
    if unidade == "DIRPPO":
        return _responder(msg_id, "ℹ️ Na DIRPPO os processos ficam sem responsável: o diretor não os designa. Marcador e nota continuam no cartão de cada processo.")
    if not US.pode_distribuir(chat, unidade):
        return _responder(msg_id, "🔒 Distribuição disponível para a chefia desta unidade.")
    equipe, assuntos = sei_unidades.equipe(unidade)
    marcadores = sei_unidades.marcadores(unidade)
    carga = Counter()
    caixa = processos_da_caixa(chat, marcadores, apenas_pendentes=False, carga=carga)
    processos = [p for p in caixa.values() if not (p.marcadores and p.responsavel)]
    if not processos:
        _SESSOES.pop(chat, None)
        return _responder(msg_id, f"Todos os processos disponíveis da {unidade} têm responsável e marcador.")
    revisao = Revisao(unidade, processos, marcadores, equipe, assuntos, carga=carga)
    if unidade in _UNIDADES_APRENDIDAS:
        revisao.aprendida = BaseAprendida(unidade, equipe, caixa.values())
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
             f"{N.identificacao_processo(processo.numero)}\n{N.h_(processo.pedido or 'Pedido não informado')}\n"
             f"Marcador: {N.h_(marcador)}\nResponsável: {N.h_(nome or 'Sem responsável')}")
    if processo.numero in revisao.pulados:
        texto += "\n⏭ Pulado. As sugestões não incluirão este processo."
    elif processo.numero in revisao.escolhas:
        texto += "\n✍️ Escolha manual. As sugestões respeitarão esta seleção."
    linhas = []
    if not processo.visualizado:
        texto += "\nProcesso ainda não visualizado no SEI."
    else:
        if not processo.marcadores:
            for i, m in enumerate(revisao.marcadores):
                prefixo = "✓ " if escolhas.get("marcador") == m else "⭐ " if m == processo.sugestao else ""
                linhas.append([botao(prefixo + m, f"m:{i}")])
        if not processo.responsavel:
            sugeridos, motivo = _sugestao(revisao, processo, escolhas.get("marcador", ""))
            if revisao.carga is not None and revisao.unidade in _UNIDADES_APRENDIDAS:
                sugeridos.sort(key=lambda m: revisao.carga[m])
            equipe = list(equipe_sei(revisao.equipe).items())
            grupos = defaultdict(list)
            if sugeridos:
                if not responsavel:
                    sugerido, _ = revisao.sugestoes.setdefault(processo.numero, (sugeridos[0], motivo))
                    if sugerido in sugeridos:
                        sugeridos.insert(0, sugeridos.pop(sugeridos.index(sugerido)))
                primeiro = revisao.equipe[sugeridos[0]]["nome"].split()[0]
                texto += f"\nSugestão: {N.h_(primeiro)} · {N.h_(motivo)}"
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


def resumir(revisao, msg_id, pagina=0):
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
    if len("\n".join(linhas)) > 1000:
        linhas = linhas[:2]
    if chat == N.CHAT_ID and revisao.base_aprendida():
        decisoes = revisao.aprendida.decisoes
        corrigidas = sum(d["origem"] == "corrigido" for d in decisoes)
        total = N.plural(len(decisoes), "decisão sua", "decisões suas")
        linhas.append(f"Aprendi com {total} ({N.plural(corrigidas, 'corrigida')}).")
    linhas.append(f"Primeiro processo: {plano[0]['numero']} · pulados: {len(revisao.pulados)}")
    paginas = [[]]
    tamanho = 0
    for indice, item in enumerate(plano, 1):
        origem = "Sugestão" if "base_sugestao" in item else "Manual"
        detalhes = [f"\n{indice}. {N.identificacao_processo(item['numero'])} · {origem}"]
        if "matricula" in item:
            m = item["matricula"]
            detalhes.append(f"Responsável: {N.h_(revisao.equipe[m]['nome'])} ({N.h_(m)})")
            numero = item["numero"]
            if numero in revisao.sugestoes:
                sugerido, _ = revisao.sugestoes[numero]
                candidatos, motivo = _sugestao(revisao, processos[numero], item.get("marcador", ""))
                if sugerido in candidatos:
                    detalhes.append(f"Sugestão para {N.h_(revisao.equipe[sugerido]['nome'])}: {N.h_(motivo)}")
        if "marcador" in item:
            detalhes.append("Marcador: " + N.h_(item["marcador"]))
        if "anotacao" in item:
            detalhes.append("Nota: " + N.h_(item["anotacao"]))
        bloco = "\n".join(detalhes)
        if tamanho + len(bloco) > 2400 and paginas[-1]:
            paginas.append([])
            tamanho = 0
        paginas[-1].append(bloco)
        tamanho += len(bloco) + 1
    pagina = min(max(0, pagina), len(paginas) - 1)
    linhas.extend(paginas[pagina])
    prefixo = f"dca:{revisao.token}:{revisao.versao}:"
    botoes, navegar = [], []
    if len(paginas) > 1:
        linhas.append(f"\nPágina {pagina + 1}/{len(paginas)}")
        if pagina:
            navegar.append(N.b("◀️ Anterior", prefixo + f"resumo:{pagina-1}"))
        if pagina + 1 < len(paginas):
            navegar.append(N.b("Próxima ▶️", prefixo + f"resumo:{pagina+1}"))
        botoes.append(navegar)
    botoes += [[N.b("🧪 Aplicar só o 1º", prefixo + "primeiro"), N.b("✅ Aplicar todos", prefixo + "todos")],
              [N.b("◀️ Voltar ao plano", prefixo + "voltar"), N.b("❌ Cancelar", prefixo + "cancelar")]]
    return _responder(msg_id, "\n".join(linhas), botoes)


def tratar_botao(dado, msg_id):
    chat = N.chat_atual()
    unidade = sei_unidades.ativa()
    if dado == "abrir":
        return abrir(msg_id)
    if not US.pode_distribuir(chat, unidade):
        return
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
    if revisao.plano and re.fullmatch(r"resumo:[0-9]{1,6}", acao):
        return resumir(revisao, msg_id, int(acao.partition(":")[2]))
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
            revisao.pulados.discard(processo.numero)
            escolhas = revisao.escolhas.setdefault(processo.numero, {})
            if campo == "m" and not escolhas.get("matricula"):
                revisao.sugestoes.pop(processo.numero, None)
            valor = catalogo[int(indice)]
            if escolhas.get(chave) == valor:
                escolhas.pop(chave)
            else:
                escolhas[chave] = valor
    elif acao == "anterior":
        revisao.pagina = max(0, revisao.pagina - 1)
    elif acao in ("pular", "proximo"):
        if acao == "pular":
            revisao.pulados.add(processo.numero)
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


def _item_vigente(p, item, equipe, assuntos, unidade, aprendida=None, *, validar_destino=False):
    if not p or not p.visualizado or (item.get("marcador") and p.marcadores) or (item.get("matricula") and p.responsavel):
        return False
    base = item.get("base_sugestao")
    if base is not None and {k: v for k, v in base.items() if k != "processos_aprendizado"} != _base_sugestao(p):
        return False
    if (validar_destino or base is not None) and item.get("matricula") and item["matricula"] not in destinos(
            equipe, assuntos, p, item.get("marcador", ""), unidade=unidade, aprendida=aprendida):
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
    decisoes = []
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
        if chat == N.CHAT_ID and "atribuicao_aplicada" in registros:
            escolhido = item["matricula"]
            sugerido, motivo = revisao.sugestoes.get(numero, ("", ""))
            origem = "corrigido" if sugerido and sugerido != escolhido else "aprovado"
            decisoes.append(dict(numero=numero, sugerido=sugerido, escolhido=escolhido, quando=em,
                                 motivo_sugestao=motivo, origem=origem))
        if rodizio is not None and "base_sugestao" in item and "atribuicao_aplicada" in registros:
            candidatos = destinos(revisao.equipe, revisao.assuntos, atuais[numero], item.get("marcador", ""),
                                  unidade=revisao.unidade, aprendida=revisao.aprendida)
            if len(candidatos) > 1:
                rodizio[_chave_rodizio(candidatos)] = item["matricula"]
    if decisoes:
        try:
            _guardar_decisoes(revisao.unidade, decisoes)
        except (OSError, ValueError) as erro:
            N.evento("erro", onde="aprendizado da distribuição", erro=str(erro)[:200])
            falhas.extend(d["numero"] for d in decisoes if d["numero"] not in falhas)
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
        aprendida = None
        if revisao.aprendida is not None:
            aprendida = _base_dos_exemplos(revisao.unidade, revisao.equipe, atuais, revisao.aprendida.fontes)
        aptos = [item for item in plano if _item_vigente(atuais.get(item["numero"]), item, revisao.equipe,
                                                       revisao.assuntos, revisao.unidade, aprendida)]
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
