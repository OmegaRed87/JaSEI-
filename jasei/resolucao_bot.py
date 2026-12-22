"""Menu de revisão. As propostas não autorizam gravação no SEI."""
import re
from datetime import datetime
import secrets
import tempfile
import threading
import time
from pathlib import Path
from textwrap import shorten

import sei_unidades
from sei_texto import so_digitos
from sei_visibilidade import limpar_dados
from jasei import nucleo as N, usuarios as US
from jasei.resolucao import levantar, ler, GRUPOS
from jasei.resolucao_arquivos import planilha, pdf

_SESSOES = {}
_TRAVA = threading.Lock()
TAMANHO = 5


def _ultima_lista():
    try:
        lista = ler(sei_unidades.raiz() / "estado/_ordem_conferida.json")
        if lista and (not isinstance(lista, dict) or not isinstance(lista.get("em"), str)):
            raise ValueError("Lista conferida inválida")
        return lista
    except (OSError, ValueError) as erro:
        N.evento("erro", onde="lista conferida", erro=repr(erro)[:200])
        N.enviar("Não consegui ler a última lista da caixa. Avise o administrador.")
        return None


def abrir():
    sigla = sei_unidades.ativa()
    if not US.pode_ver_demandas(N.chat_atual(), sigla):
        return US.avisar_bloqueio("rc:abrir")
    lista = _ultima_lista()
    if lista is None:
        return
    if not lista:
        return N.enviar("Ainda não há lista conferida. Atualize a caixa pelo Já SEI! primeiro.")
    N.enviar(f"Resolução de caixa · {sigla}\nÚltima conferência em {lista['em'][:16].replace('T', ' ')}.\n"
             "Use a última lista para fazer a triagem ou compare as listas disponíveis no período. "
             "Atualize a caixa antes se houve movimentação. A primeira lista disponível define o início real.\n"
             "A planilha e a pauta respeitam seu acesso. Gerar os arquivos não altera o SEI.",
             botoes={"inline_keyboard": [[N.b(rotulo, f"rc:gerar:{sigla}:{dias}")] for dias, rotulo in
                      [(0, "Última lista"), (7, "Últimos 7 dias"), (30, "Últimos 30 dias")]]})


def gerar(dias):
    chat, sigla = N.chat_atual(), sei_unidades.ativa()
    if not US.pode_ver_demandas(chat, sigla):
        return
    N.enviar(f"Conferindo a caixa {sigla} e preparando a pauta…")
    try:
        rodada = levantar(sei_unidades.raiz(), sigla, dias, US.filtro_exportacao(chat))
        with tempfile.TemporaryDirectory(prefix="jasei-resolucao-") as tmp:
            base = Path(tmp) / f"Resolucao_{sigla}_{rodada.fim[:10]}"
            planilha(rodada, base.with_suffix(".xlsx"))
            pdf(rodada, base.with_suffix(".pdf"))
            periodo = f"{sigla} · {rodada.inicio[:16]} a {rodada.fim[:16]}"
            for extensao, titulo in ((".xlsx", "Resolução de caixa"), (".pdf", "Pauta de revisão")):
                filtro = US.filtro_exportacao(chat)
                if not US.pode_ver_demandas(chat, sigla) or filtro and any(
                        not filtro(i.numero) or limpar_dados(vars(i), filtro) != vars(i) for i in rodada.itens):
                    return N.enviar("O acesso mudou. Gere novamente a resolução.")
                N.enviar_arquivo(base.with_suffix(extensao), f"{titulo} · {periodo}")
    except Exception as erro:
        N.evento("erro", onde="resolução de caixa", erro=repr(erro)[:200])
        return N.enviar("Não consegui concluir a resolução. Confira a coleta da caixa e tente novamente.")
    botoes = []
    if chat == N.CHAT_ID and rodada.pauta:
        token = secrets.token_hex(6)
        with _TRAVA:
            _SESSOES[chat] = (token, sigla, time.monotonic()+1800, rodada, {})
        for grupo in GRUPOS:
            pos = next((k for k, i in enumerate(rodada.pauta) if i.grupo == grupo), None)
            if pos is not None:
                botoes.append([N.b(grupo, f"rc:ver:{token}:{pos}")])
    N.enviar(periodo + "\n" + "\n".join(f"{k} · {v}" for k, v in rodada.resumo()[:12])
             + ("\nSelecione um grupo para revisar as propostas." if botoes else ""),
             botoes={"inline_keyboard": botoes} if botoes else None)


def nota(i):
    ref = re.search(r"\((\d{7,9})\)$", i.documento)
    if len(so_digitos(i.numero)) not in (13, 14) or i.grupo != GRUPOS[0] or not i.minuta or not ref or not i.alerta.startswith("Validar minuta"):
        return ""
    return f"Revisão com a chefia • {i.destino} • SEI {ref[1]}\nProposta para avaliação — " + shorten(
        i.proposta, 320, placeholder="…")


def mostrar(rodada, token, pos, aprovacoes):
    itens = rodada.pauta
    if not 0 <= pos < len(itens):
        return
    grupo = itens[pos].grupo
    pagina = [i for i in itens[pos:pos+TAMANHO] if i.grupo == grupo]
    linhas, botoes, plano = [f"{rodada.unidade} · {grupo}"], [], []
    for k, i in enumerate(pagina, pos):
        data = i.prazo or (f"Minuta {i.prazo_minuta}" if i.prazo_minuta else "")
        linhas.append(f"{k+1:03} · {i.numero} · {i.documento or i.destino[:50]}  {data}")
        if texto := nota(i):
            linhas.append(texto)
            plano.append({"numero": i.numero, "nota_revisao": texto})
        else:
            linhas.append(shorten(i.proposta, 250, placeholder="…"))
        linha = [N.b(f"📂 {k+1:03} · Processo", "pc:" + so_digitos(i.numero))]
        if not i.minuta and not i.documento and len(so_digitos(i.numero)) in (13, 14):
            linha.append(N.b("Redigir despacho", f"rc:redigir:{token}:{k}"))
        botoes.append(linha)
    with _TRAVA:
        for anterior in list(aprovacoes):
            if isinstance(anterior, str):
                del aprovacoes[anterior]
        if plano:
            chave = secrets.token_hex(5)
            aprovacoes[chave] = plano
            linhas.append("Ao confirmar, acrescento somente as notas acima iniciadas por “Revisão com a chefia”. "
                          "Preservo o texto anterior e a prioridade. Nenhum processo será enviado.")
            botoes.append([N.b(f"Confirmar {len(plano)} anotações no SEI", f"rc:notas:{token}:{chave}")])
    navegacao = []
    if pos:
        navegacao.append(N.b("Anterior", f"rc:ver:{token}:{max(0, pos-TAMANHO)}"))
    if pos+len(pagina) < len(itens):
        navegacao.append(N.b("Próxima", f"rc:ver:{token}:{pos+len(pagina)}"))
    if navegacao:
        botoes.append(navegacao)
    N.enviar("\n\n".join(linhas), botoes={"inline_keyboard": botoes}, enriquecer=False)


def aplicar(plano, painel):
    from jasei import processo_novo as PN
    try:
        with tempfile.TemporaryDirectory(prefix="jasei-notas-") as tmp:
            arq = Path(tmp) / "notas.json"
            N._gravar_json_atomico(arq, plano, modo=0o600)
            resultado = PN.rodar_preparar(["aplicar-lote", str(arq), str(arq.with_name("resultado.json"))],
                                          painel, chat_distribuicao=N.chat_atual())
        feitos = {i["numero"]: i for i in resultado.get("itens", [])}
        linhas = []
        for item in plano:
            n = item["numero"]
            feito = feitos.get(n, {})
            msg = feito.get("anotacao") or feito.get("pulado") or "sem confirmação, confira no SEI"
            linhas.append(f"{n} · {msg}")
            N.evento("resolução de caixa", processo=n, resultado=msg)
            if msg.startswith(("anotação gravada", "já havia nota")):
                pasta = sei_unidades.raiz() / "estado/resolucao/notas"
                pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
                N._gravar_json_atomico(pasta / (n.replace(".", "_") + ".json"), {
                    "em": datetime.now().isoformat(timespec="seconds"), "resultado": msg,
                    "documento": item["nota_revisao"].splitlines()[0].split(" • ")[-1]}, modo=0o600)
        painel.concluir(N.h_("\n".join(linhas)), "✅" if resultado.get("ok") else "⚠️")
    except Exception as erro:
        N.evento("erro", onde="anotação de revisão", erro=repr(erro)[:200])
        painel.concluir("Execução interrompida. Confira as anotações no SEI.", "⚠️")


def tratar(resto):
    chat, sigla = N.chat_atual(), sei_unidades.ativa()
    if resto == "abrir":
        return abrir()
    acao, _, dados = resto.partition(":")
    token, _, arg = dados.partition(":")
    if acao == "gerar" and token == sigla and arg in ("0", "7", "30"):
        return N.em_thread(gerar, int(arg))
    sessao = _SESSOES.get(chat)
    expirou = "Esta revisão expirou ou a caixa mudou. Abra /resolver_caixa novamente."
    if chat != N.CHAT_ID or not sessao or sessao[:2] != (token, sigla) or sessao[2] < time.monotonic():
        return N.enviar(expirou)
    rodada, aprovacoes = sessao[3:]
    lista = _ultima_lista()
    if lista is None:
        return
    if lista.get("em") != rodada.fim:
        return N.enviar(expirou)
    if acao == "notas":
        with _TRAVA:
            plano = aprovacoes.pop(arg, None)
        if not plano:
            return N.enviar(expirou)
        painel = N.Painel("Anotações de revisão · " + sigla, "📝")
        if not N.tarefa_atual().ocupar("anotações de revisão", painel, True):
            return painel.concluir(N.msg_ocupado(), "⏳")
        return N.em_thread(aplicar, plano, painel, _entregar_tarefa=True)
    if not arg.isdigit() or not 0 <= int(arg) < len(rodada.pauta):
        return N.enviar(expirou)
    if acao == "ver":
        return mostrar(rodada, token, int(arg), aprovacoes)
    if acao == "redigir":
        from jasei import redacao as RD
        i = rodada.pauta[int(arg)]
        if i.documento or i.minuta or len(so_digitos(i.numero)) not in (13, 14) or not US.pode_ver_processo(chat, i.numero):
            return N.enviar(expirou)
        with _TRAVA:
            if aprovacoes.get(("redigido", arg)):
                return N.enviar("A redação já foi iniciada. Consulte /minutas.")
            aprovacoes[("redigido", arg)] = True
        m = RD.nova_minuta(so_digitos(i.numero), "Despacho", "redigir")
        RD.pedir_orientacao(m)
