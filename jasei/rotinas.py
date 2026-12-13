"""jasei/rotinas.py - parte do robô do Já SEI! separada do sei_bot.py.
O que ainda mora no sei_bot.py é chamado por B.nome; o de outros módulos, pelo alias deles."""
from contextlib import contextmanager
from sei_arquivo import trava_arquivo_analise
import functools
import hashlib
import sei_unidades
from sei_texto import so_digitos  # noqa: E402
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter
from datetime import date, datetime, timedelta
from itertools import islice
from pathlib import Path

import jasei.admissao as ADM
import jasei.antigravity as AG
import jasei.fila_pedidos as FP
import jasei.nucleo as N  # noqa: E402,F401
import jasei.dom as D  # noqa: E402,F401
import jasei.unidades.gercon as G  # noqa: E402,F401
import jasei.relatorios as R  # noqa: E402,F401
import jasei.mensagem_do_dia as MD
import jasei.pergunte as PG  # noqa: E402,F401
import jasei.unidades.gerest as E  # noqa: E402,F401
import jasei.processo_novo as PN  # noqa: E402,F401
import jasei.redacao as RD  # noqa: E402,F401
import jasei.sei_chrome as SC  # noqa: E402,F401
import jasei.uso_noite as UN
from jasei import relatorio_sistema as RS
from jasei.ia import catalogo, cotas
import jasei.cota_claude as Q  # noqa: E402,F401


# Pedido do Gustavo (22/10/2026): se a conexão cair no meio de uma análise, o robô espera a rede voltar e
# pergunta no Telegram se continua de onde parou. Uma pergunta só, mesmo com várias análises paradas.
CONEXAO_TESTE = (("api.anthropic.com", 443), ("api.telegram.org", 443))
CONEXAO_TESTE_S = 30            # sem rede: confere de novo a cada N s
CONEXAO_AUTO_MIN = 5            # sem resposta à pergunta em 5 min, continua de onde parou (pedido de 22/10/2026)
RE_FALHA_CONEXAO = re.compile(
    r"connection error|connection (refused|reset|closed)|econnreset|econnrefused|etimedout|enotfound|eai_again|"
    r"enetunreach|ehostunreach|enetdown|socket hang up|fetch failed|network (error|is unreachable)|getaddrinfo|"
    r"unable to connect|could not resolve|request timed out|und_err_", re.I)
QUEDA = {"id": 0, "msg": None, "evento": None, "decisao": "", "o_que": [], "desde": None, "voltou": None}
QUEDA_TRAVA = threading.Lock()


def tem_internet(timeout=5):
    for alvo in CONEXAO_TESTE:
        try:
            socket.create_connection(alvo, timeout=timeout).close()
            return True
        except OSError:
            pass
    return False


def falha_de_conexao(codigo, saida):
    """A chamada ao Claude falhou porque a rede caiu (e não por limite, cota ou erro da análise)?"""
    if codigo in (0, -3) or Q.limite_do_plano(saida) or "TRAVADO:" in (saida or ""):
        return False
    return bool(RE_FALHA_CONEXAO.search(saida or "")) or not tem_internet()


def aguardar_conexao(o_que, parar=None):
    """Quem teve a análise interrompida pela queda chama aqui e fica parado até a decisão: espera a rede voltar,
    pergunta ao administrador e devolve True para continuar de onde parou (False: encerrar o que parou)."""
    with QUEDA_TRAVA:
        if QUEDA["evento"] is None:              # a primeira análise a cair abre a pergunta
            QUEDA.update(id=QUEDA["id"] + 1, evento=threading.Event(), decisao="", o_que=[], msg=None,
                         desde=datetime.now(), voltou=None)
            N.evento("conexao", etapa="queda", o_que=o_que)
            threading.Thread(target=_queda_perguntar, args=(QUEDA["id"],), daemon=True).start()
        if o_que not in QUEDA["o_que"]:
            QUEDA["o_que"].append(o_que)
        ev = QUEDA["evento"]
    # 2026-12-04.11 (dono): uma parada local libera apenas quem recebeu o pedido.
    while not ev.wait(timeout=0.2):
        if (parar and parar()) or N.tarefa_interrompida():
            return False
    return ev.decisao == "continuar" and not (parar and parar()) and not N.tarefa_interrompida()


def _queda_perguntar(qid):
    while not tem_internet():
        if QUEDA["id"] != qid or QUEDA["evento"] is None:
            return                               # já decidido (🛑 Parar TUDO)
        time.sleep(CONEXAO_TESTE_S)
    with QUEDA_TRAVA:
        if QUEDA["id"] != qid or QUEDA["evento"] is None:
            return
        desde, voltou = QUEDA["desde"], datetime.now()
        QUEDA["voltou"] = voltou
        lista = "\n".join(f"• {N.h_(x)}" for x in QUEDA["o_que"])
    N.evento("conexao", etapa="voltou", fora_min=round((voltou - desde).total_seconds() / 60, 1))
    N.ATUAL.chat = N.CHAT_ID
    msg = N.enviar(
        f"⚠️ <b>A internet caiu no meio das análises</b>\n\nCaiu às {desde:%H:%M} e voltou às "
        f"{voltou:%H:%M}. Estas tarefas pararam e esperam a sua decisão:\n{lista}\n\n"
        "O que já foi gravado ficou salvo. A análise da caixa continua nos processos que faltam; uma análise "
        "aprofundada interrompida recomeça aquele processo.\n\n"
        "Continuo de onde parei?"
        + (f" Sem resposta em {CONEXAO_AUTO_MIN} min, continuo sozinho." if CONEXAO_AUTO_MIN else ""),
        html=True, chat=N.CHAT_ID,
        botoes={"inline_keyboard": [[N.b("▶️ Continuar", f"cx:continuar:{qid}"), N.b("✖️ Não continuar", f"cx:encerrar:{qid}")],
                                    [N.b("🛑 Parar TUDO", "ks:pedir")]]})
    with QUEDA_TRAVA:
        vigente = QUEDA["id"] == qid and QUEDA["evento"] is not None
        if vigente:
            QUEDA["msg"] = msg
    if not vigente:
        if msg:
            CM.trocar_botoes(msg, {"inline_keyboard": []})
        return
    if CONEXAO_AUTO_MIN:
        time.sleep(CONEXAO_AUTO_MIN * 60)
        resolver_queda("continuar", automatico=True, qid=qid)


def resolver_queda(decisao, automatico=False, qid=None):
    """Botão cx: da pergunta (ou o tempo esgotado, 🛑 Parar TUDO): libera quem está esperando."""
    with QUEDA_TRAVA:
        ev = QUEDA["evento"]
        if ev is None or (qid is not None and QUEDA["id"] != qid):
            return False
        QUEDA.update(decisao=decisao, evento=None)
        msg, o_que = QUEDA.get("msg"), list(QUEDA["o_que"])
        ev.decisao = decisao
        ev.set()
    N.evento("conexao", etapa="decisao", decisao=decisao, automatico=automatico, o_que=o_que)
    if msg:
        CM.trocar_botoes(msg, {"inline_keyboard": []})
    if decisao == "continuar":
        N.enviar(("Sem resposta em " + str(CONEXAO_AUTO_MIN) + " min: c" if automatico else "C")
               + "ontinuo de onde parei.", chat=N.CHAT_ID)
    elif decisao == "encerrar":
        N.enviar("🛑 Encerrei as tarefas que pararam na queda da internet. O resto segue normalmente.", chat=N.CHAT_ID)
    return True


ROTINA = {"em_curso": False, "ultima": "", "etapa": "", "inicio": ""}
ROTINA_TRAVA = threading.RLock()
RETOMANDO_IA = threading.Lock()
ETAPAS_ROTINA = {"varredura": "1. varredura completa das caixas", "analise": "2. análise dos processos novos e alterados",
                 "saidas": "3. conferência das saídas", "profundas": "4. análises aprofundadas",
                 "pontos": "5. conferência dos pontos"}
RETOMADA = {"id": 0, "msg": None, "escolhido": False}


def _gravar_estado_rotina(estado):
    try:
        (N.BASE / "estado").mkdir(parents=True, exist_ok=True)
        N._gravar_json_atomico(N.BASE / "estado" / "_rotina.json", estado)
    except Exception as e:
        print(f"(não gravei o estado da rotina: {e})")


def gravar_rotina(**campos):
    """Guarda em estado/_rotina.json a noite, se a rotina está em curso e em que etapa: é o que permite retomá-la
    quando o robô reinicia (reinstalação, queda de energia, serviço reiniciado)."""
    with ROTINA_TRAVA:
        if not ROTINA.get("_carregado"):
            # 2026-12-09 (dono): depois de reiniciar, parte do que está no arquivo (noite recuperada, etapa "fim").
            # Sem isso, a primeira gravação do dia (ex.: espera do fundo) apagava esses campos e o robô perguntava
            # de novo pela noite já terminada a cada reinício.
            try:
                salvo = json.loads((N.BASE / "estado" / "_rotina.json").read_text(encoding="utf-8"))
            except Exception:
                salvo = {}
            for k, v in salvo.items():
                if k not in campos and ROTINA.get(k) in (None, "", False):
                    ROTINA[k] = v
            ROTINA["_carregado"] = True
        ROTINA.update(campos)
        campos = ("ultima", "em_curso", "etapa", "inicio", "parou_em", "recuperada", "recuperacao_em_curso",
                  "espera_ia", "espera_fundo_ia", "espera_continua_ia", "saidas_feitas", "caixas_feitas",
                  "revisoes_por_caixa", "revisoes_validas", "revisoes_alertas")
        _gravar_estado_rotina({k: ROTINA.get(k, "") for k in campos})


def _hora_local(prazo):
    try:
        hora = datetime.fromisoformat(prazo) if isinstance(prazo, str) else prazo
        return hora.astimezone().replace(tzinfo=None) if hora.tzinfo is not None else hora
    except (AttributeError, OverflowError, OSError, TypeError, ValueError):
        return None


def _hora_espera(espera):
    return _hora_local(espera.get("espera_ate")) or datetime.now()


def prazo_da_espera(previsao, agora):
    hora = _hora_local(previsao)
    if hora is not None and hora > agora:
        return min(hora, agora + timedelta(minutes=30))
    intervalo = max(5, min(N.LEITURA_USO_MIN or 30, 30))
    return agora + timedelta(minutes=intervalo)


def espera_rotina_ativa(espera):
    # 2026-12-09 (dono): desligar a tarefa também desativa a espera que ela deixou gravada.
    if not espera:
        return False
    etapa = espera.get("etapa")
    if etapa in ("varredura", "analise", "novidades", "fila"):
        return AN.piloto.no_piloto("analise") or AN.piloto.no_piloto("analise_empreendimento")
    tarefa = {"triagem": "triagem", "saidas": "revisao", "profundas": "minuciosa", "pontos": "conferencia"}.get(etapa)
    return bool(tarefa and AN.piloto.no_piloto(tarefa))


def _estado_espera(espera, noite, etapa):
    agora = datetime.now()
    previsao = _hora_local(espera.espera_ate)
    ate = prazo_da_espera(espera.proxima_tentativa or previsao, agora)
    return {"noite": noite, "etapa": etapa, "unidade": espera.unidade, "item": espera.item,
            "motivo": espera.motivo, "espera_ate": ate.isoformat(),
            "previsao_virada": previsao.isoformat() if previsao else None}


def pausar_rotina_ia(espera):
    # 2026-12-09 (dono): a espera sobrevive à liberação da vaga e ao reinício.
    with ROTINA_TRAVA:
        etapa = ROTINA.get("etapa") or "analise"
        registro = _estado_espera(espera, ROTINA["ultima"], espera.etapa or etapa)
        registro["etapa_rotina"] = etapa
        anterior = ROTINA.get("espera_ia")
        nova_pausa = registro != anterior
        gravar_rotina(espera_ia=registro, em_curso=False, parou_em=etapa)
        if nova_pausa:
            N.evento("uso_noite_parada", **registro)


def seguir_sem_ia(espera):
    """12/12 (dono): sem IA na rotina, não espera; pula o que pede IA e segue as etapas. O que ficou vai para a
    repescagem do fim da rotina (_repescar_sem_ia), tentada até o fim do horário; o resto, para a próxima noite."""
    with ROTINA_TRAVA:
        registro = _estado_espera(espera, ROTINA.get("ultima", ""), espera.etapa or ROTINA.get("etapa") or "analise")
        grupo = "profundas" if registro["etapa"] == "profundas" else None if registro["etapa"] == "saidas" else "caixas"
        repescar = set(ROTINA.get("repescar") or []) | ({grupo} if grupo else set())
        gravar_rotina(espera_ia=None, repescar=sorted(repescar))
    N.evento("rotina_sem_ia", **registro)
    _avisar_recusa_repetida(espera, registro["noite"], registro["etapa"])


_AVISO_RECUSAS_TRAVA = threading.Lock()


def adiar_fila_sem_ia(espera, etapa):
    # 13/12/2026 (dono): uma fila chamada de dia fora da rotina não abre uma nova noite de recusa.
    with ROTINA_TRAVA:
        noite = ROTINA.get("ultima") if ROTINA.get("em_curso") else None
        if noite:
            grupo = "profundas" if etapa == "profundas" else "caixas"
            repescar = set(ROTINA.get("repescar") or [])
            if grupo not in repescar:
                gravar_rotina(repescar=sorted(repescar | {grupo}))
    if not noite and AN.dentro_da_rotina():
        noite = f"noite {AN.data_da_noite()}"
    N.evento("fila_noite_adiada", processo=espera.item, unidade=espera.unidade, noite=noite,
             etapa=etapa, motivo=espera.motivo)
    _avisar_recusa_repetida(espera, noite, etapa)


def _avisar_recusa_repetida(espera, noite, etapa):
    # 13/12/2026 (dono): repescagens da mesma noite contam uma vez; o número identifica o processo entre unidades.
    numero = N.modulo_resumo().formatar_numero(so_digitos(espera.item)) if espera.item else ""
    if not noite or not N.RE_NUM_PROC.fullmatch(numero):
        return
    chave = so_digitos(numero)
    arq = N.BASE / "estado" / "_avisos_recusa_ia.json"
    try:
        with _AVISO_RECUSAS_TRAVA:
            estado = AN.ler_json(arq)
            if not isinstance(estado, dict):
                estado = {}
            registro = estado.setdefault(chave, {"noites": [], "avisado": False})
            if registro["avisado"]:
                return
            noites = registro["noites"]
            if noite not in noites and len(noites) < 2:
                noites.append(noite)
                N._gravar_json_atomico(arq, estado)
            if len(noites) < 2:
                return
            if N.enviar(_mensagem_recusa_ia(espera, numero, etapa), chat=N.CHAT_ID):
                registro["avisado"] = True
                N._gravar_json_atomico(arq, estado)
    except OSError as erro:
        print(f"(aviso de recusa de IA para {numero}: {erro})", flush=True)


def _mensagem_recusa_ia(espera, numero, etapa):
    from jasei.ia.historico import faixa_de_tamanho

    d = espera.diagnostico
    tarefa = d.get("tarefa") or etapa
    tamanho = d.get("tamanho") or {}
    porte = faixa_de_tamanho(tamanho) or "indisponível"
    if "arquivos" in tamanho and "bytes" in tamanho:
        porte += f" ({tamanho['arquivos']} arquivos, {tamanho['bytes']} bytes)"
    texto = (f"⚠️ Sem oferta de IA em duas noites para {espera.unidade} · {numero}\n"
             f"Tarefa {tarefa} · porte {porte}\n{espera.motivo}")
    melhor = d.get("melhor_oferta")
    if not melhor:
        return texto + "\nPrevisão de custo e folga indisponíveis."
    custo, folga = melhor["previsto"], melhor["folga"]
    return (texto + f"\nMelhor oferta {melhor['conta']}/{melhor['modelo']}\n"
            f"Custo previsto: janela {custo['janela']:.1%}, semana {custo['semana']:.1%}\n"
            f"Folga: janela {folga['janela']:.1%}, semana {folga['semana']:.1%}")


REPESCAGEM_MIN = 20     # intervalo entre as tentativas da fila sem IA no fim da rotina
REPESCAR_NOS_TESTES = False     # nos testes, a rotina inteira não espera a repescagem (os testes dela ligam)


def _repescar_sem_ia():
    """12/12 (dono): no fim da rotina, o que ficou sem IA é tentado de novo a cada REPESCAGEM_MIN até o fim do horário."""
    if "unittest" in sys.modules and not REPESCAR_NOS_TESTES:
        return
    painel = None
    while ROTINA.get("repescar") and ROTINA.get("em_curso") and not N.tarefa_interrompida():
        if not AN.dentro_da_rotina(margem_min=REPESCAGEM_MIN + 5):
            break
        if painel is None:
            painel = N.Painel("Rotina da noite · fila sem IA", "🔁")
            N.tarefa.painel = painel
        painel.atualizar(None, etapa="O que ficou sem IA espera uma conta livre…",
                         detalhe=f"nova tentativa em {REPESCAGEM_MIN} min · até as {N.ROTINA_FIM}", forcar=True)
        for _ in range(REPESCAGEM_MIN * 12):
            if N.tarefa_interrompida() or not ROTINA.get("em_curso"):
                return
            time.sleep(5)
        pendentes = set(ROTINA.get("repescar") or [])
        gravar_rotina(repescar=[])
        N.evento("rotina", etapa="repescagem", pendentes=sorted(pendentes))
        if "caixas" in pendentes:
            ROTINA["analisando_caixas"] = True     # a análise da caixa não chama rotina_continuar de novo
            try:
                with N.usar_tarefa(N.analise_da_fila):
                    for sigla in CM.unidades_coletadas():
                        if N.tarefa_interrompida() or not AN.dentro_da_rotina(margem_min=5):
                            break
                        resultado = CM.analisar_novos_da_unidade(sigla, na_rotina=True)
                        if isinstance(resultado, AN.EsperaIA):
                            seguir_sem_ia(resultado)
            finally:
                ROTINA["analisando_caixas"] = False
        if "profundas" in pendentes and AN.dentro_da_rotina(margem_min=5):
            try:
                aprofundar_ate_o_fim(painel)
            except AN.EsperaIA as espera:
                seguir_sem_ia(espera)
    if painel is not None:
        resto = ROTINA.get("repescar")
        painel.concluir("Fila sem IA: " + ("o que ainda faltou fica para a próxima noite." if resto else "concluída."),
                        "⏭️" if resto else "✅")


def priorizar_item_ia(itens, etapa, chave):
    espera = ROTINA.get("espera_ia") or {}
    if not ROTINA.get("retomando_ia") or espera.get("etapa") != etapa:
        return itens
    return sorted(itens, key=lambda item: chave(item) != espera.get("item"))


def registrar_retomada_ia(item):
    with ROTINA_TRAVA:
        espera = ROTINA.get("espera_ia") or {}
        if not ROTINA.get("retomando_ia") or not espera or espera.get("retomou") or not item:
            return
        esperado = sei_unidades.ativa() == espera.get("unidade") and item == espera.get("item")
        if esperado or N.tarefa_atual().grupo == "rotina":
            gravar_rotina(espera_ia={**espera, "retomou": True})
            N.evento("uso_noite_parada", etapa="retomou", origem=espera["etapa"],
                     noite=espera["noite"], unidade=espera["unidade"], item=item)


AVISO_ROTINA = {"noite": "", "chats": set()}      # quem já recebeu o aviso da rotina nesta noite


def avisar_rotina_em_curso(chat):
    """Avisa uma vez por noite que as respostas podem demorar."""
    if not ROTINA.get("em_curso") or str(chat) == str(N.CHAT_ID):
        return
    if AVISO_ROTINA["noite"] != ROTINA.get("ultima"):
        AVISO_ROTINA["noite"], AVISO_ROTINA["chats"] = ROTINA.get("ultima"), set()
    if chat in AVISO_ROTINA["chats"]:
        return
    AVISO_ROTINA["chats"].add(chat)
    N.enviar(f"🌙 Estou na <b>rotina da noite</b> até as {N.ROTINA_FIM}.\nOs pedidos têm prioridade entre as tarefas da rotina.",
           html=True, chat=chat)


# Duas formas, ambas pelas mesmas regras do plano (cota_permite: limite esgotado e regra da manhã):
#  - fundo gradual (laco_fundo, automático): à noite, enquanto o uso da semana estiver abaixo do teto do dia; a
#    qualquer hora, nos últimos VIRADA_MIN min de uma janela de 5 h com sobra (viradas); na reta final (rotina da
#    véspera do reinício semanal), tudo o que sobrar. A rotina faz as suas pela mesma regra (aprofundar_ate_o_fim).
#  - contínua (🔬 Aprofundar todas, /minuciosa ou /profunda, administrador): sem as travas do plano (dono, 26/11/2026;
#    a 2026-11-22.7 tinha posto de volta a pausa semanal e o teto da janela): não segue o teto da semana nem da
#    janela de 5 h, a previsão de consumo, a regra da manhã, a pausa semanal, a rotina ou outra tarefa. Só espera
#    quando o limite do plano acabou de fato. Cada processo segue com o teto de consumo (TETO_CONSUMO_PROFUNDA_AUTO).
MINUC_TRAVA = threading.Lock()
MINUC = {"ativa": False, "parar": False, "feitos": 0, "falhas": 0, "atual": "", "fila": 0, "inicio": 0.0,
         "proc": None, "msg": None, "situacao": ""}
FUNDO = {"atual": "", "chave": None, "proc": None, "ultima": ""}
FUNDO_ESTADO = threading.Lock()
FUNDO_TRAVA = threading.Lock()                  # uma minuciosa de fundo por vez
_TRAVAS_PROCESSO = {}
_TRAVAS_PROCESSO_LOCK = threading.Lock()


def _chave_processo(numero):
    return sei_unidades.ativa(), so_digitos(numero) or numero


def trava_processo(numero):
    chave = _chave_processo(numero)
    with _TRAVAS_PROCESSO_LOCK:
        if chave not in _TRAVAS_PROCESSO:
            _TRAVAS_PROCESSO[chave] = threading.Lock()
        return _TRAVAS_PROCESSO[chave]


@contextmanager
def trava_campos_da_analise(numero):
    """Serializa a transação da análise com os demais gravadores."""
    with trava_processo(numero), trava_arquivo_analise(numero):
        yield


def _status_minuc():
    if not MINUC["ativa"]:
        return ""
    return (f"🔬 Análises aprofundadas em sequência: {N.plural(MINUC['feitos'], 'feita')}, {MINUC['fila']} na fila"
            + (f" · agora: {MINUC['atual']}" if MINUC["atual"] else "")
            + (f"\n   {MINUC['situacao']}" if MINUC["situacao"] else ""))


def _painel_minuc(final=False):
    texto = ("🔬 <b>Análises aprofundadas em sequência</b>\n" + ("🏁 Terminou" if final else "▶️ Em andamento") + "\n\n"
             f"✅ {N.plural(MINUC['feitos'], 'feita')}\n❌ {MINUC['falhas']} com erro\n⏳ {MINUC['fila']} na fila\n"
             + (f"\n🔎 Agora: {MINUC['atual']}\n" if MINUC["atual"] and not final else "")
             + (f"💬 {MINUC['situacao']}\n" if MINUC["situacao"] and not final else "")
             + f"\n🕒 Tempo: {N.duracao(time.time() - MINUC['inicio'])}\n\n"
             + ("<i>Confiro os limites antes de cada análise. Se a próxima precisar esperar, guardo o lugar na fila.</i>"
                if AN.piloto.no_piloto("minuciosa") else
                "<i>Usam o limite do plano sem as pausas que poupam a semana e a janela de 5 h, junto com a rotina e as "
             f"outras tarefas. Só esperam quando nenhuma conta de IA tem limite (tento de novo a cada "
             f"{N.ROTINA_ESPERA_LIMITE_MIN} min).</i>"))
    painel = MINUC["painel"]
    if final:
        painel.concluir(texto.split("\n", 1)[1], "🔬")
    else:
        painel.msg = N.editar(painel.msg, texto, botoes=N.botoes_painel(painel.id),
                              chat=painel.chat, so_editar=bool(painel.msg)) or painel.msg
        MINUC["msg"] = painel.msg


def _esperar(segundos, situacao):
    MINUC["situacao"] = situacao
    _painel_minuc()
    for _ in range(int(segundos // 5)):
        if MINUC["parar"]:
            return
        time.sleep(5)


CONTINUACOES_SEM_AVANCO = 2    # 2026-11-30: rodadas seguidas sem reduzir o conjunto de pendências
DISJUNTOR_FALHAS = 3            # M-20261107-4: falhas "vazias" seguidas (sem tokens) que param a fila de profundas


def arq_parcial(numero):
    return sei_unidades.estado(f"minuciosas_parciais/{so_digitos(numero)}.json")


def estado_parcial(numero, ids):
    try:
        estado = json.loads(arq_parcial(numero).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(estado, dict) or not isinstance(estado.get("ids"), list):
        return ""
    if set(ids).difference(estado["ids"]):
        return "documento_novo"
    return "esgotada" if int(estado.get("sem_avanco") or 0) >= CONTINUACOES_SEM_AVANCO else "continuar"


def _mesma_folha(nome, indisponiveis):
    """2026-11-27.4: "X (6930588), folha 1/4 (01/04, pág. 14)" e "X (6930588), folha 01/04 (pág. 14)" são a mesma folha:
    vale o nome igual ou o mesmo número SEI com a mesma página."""
    # 2026-12-01.4: o Claude às vezes escreve o número SEI sem parênteses ("X 9076350, folha ?/?"); folha sem número
    # de página (arquivo inteiro ilegível) só casava pelo nome idêntico e a profunda ficava parcial à toa (196-8)
    def sem_parenteses(texto):
        return re.sub(r"\((\d{6,})\)", r"\1", texto).casefold().strip()

    if nome.casefold() in indisponiveis or sem_parenteses(nome) in {sem_parenteses(i) for i in indisponiveis}:
        return True
    sei, pag = re.search(r"\(?(\d{6,})\)?", nome), re.search(r"p[áa]g\.?\s*(\d+)", nome, re.I)
    return bool(sei and pag) and any(
        re.search(rf"(?<!\d){sei.group(1)}(?!\d)", i) and (m := re.search(r"p[áa]g\.?\s*(\d+)", i, re.I))
        and m.group(1) == pag.group(1)
        for i in indisponiveis)


def chave_item_minuciosa(nome):
    sei = re.search(r"\((?:SEI\s+)?(\d{6,})\)|\bSEI\s+(\d{6,})\b", nome, re.I)
    folha = re.search(r",\s*folha\s+(.+)$", nome, re.I)
    pag = re.search(r"p[áa]g\.?\s*(\d+)", folha[1], re.I) if folha else None
    carimbo = re.match(r"0*(\d+)\s*(?:/|$)", folha[1]) if folha else None
    doc = (sei[1] or sei[2]) if sei else " ".join((nome[:folha.start()] if folha else nome).casefold().split())
    if pag:
        return f"{doc}/pág. {int(pag[1])}"
    if folha:
        return f"{doc}/folha {int(carimbo[1]) if carimbo else ' '.join(folha[1].casefold().split())}"
    return doc


def itens_da_parcial(pasta, analise):
    """2026-11-30: inventário de retomada. Os motivos não identificam itens."""
    cobertura = analise.get("cobertura")
    cobertura = cobertura if isinstance(cobertura, dict) else {}
    pendentes, conferidos = {}, {}
    reg, _ = _documentos_da_pasta(pasta)

    lacunas = {}
    nao_lidos = cobertura.get("nao_lidos")
    for item in nao_lidos if isinstance(nao_lidos, list) else []:
        if not isinstance(item, dict) or not item.get("documento"):
            continue
        nome, motivo = str(item["documento"]), str(item.get("motivo") or "motivo não registrado")
        lacunas[chave_item_minuciosa(nome)] = (nome, motivo)
        if not re.match(r"indispon[ií]vel:\s*\S", motivo, re.I):
            pendentes[chave_item_minuciosa(nome)] = f"{nome}: {motivo}"

    docs = {chave_item_minuciosa(nome): nome for d in (reg or {}).get("documentos", [])
            if d.get("tipo") != "cancelado" and (nome := d.get("nome"))}
    registro = cobertura.get("documentos_conferidos")
    lidos = {chave_item_minuciosa(n) for n in registro if isinstance(n, str)} if isinstance(registro, list) else set()
    # 2026-11-30: só deduz leituras antigas quando o inventário e as contagens fecham.
    por_ler = {k.split("/", 1)[0] for k in lacunas}
    if ("documentos_conferidos" not in cobertura and cobertura.get("documentos_total") == len(docs)
            and cobertura.get("documentos_lidos") == len(docs.keys() - por_ler)):
        lidos = docs.keys() - por_ler
    for k, nome in docs.items():
        if k in lidos and k not in lacunas:
            conferidos[k] = nome
        elif k not in por_ler:
            pendentes[k] = f"{nome}: confirmar leitura integral"

    tecnica = analise.get("conferencia_tecnica")
    pranchas = analise.get("pranchas") or (tecnica.get("pranchas") if isinstance(tecnica, dict) else None)
    pranchas = pranchas if isinstance(pranchas, list) else []
    rel = CM.modulo_conferencia()
    registro_pranchas = {"pranchas": pranchas}
    reabrir = set(rel.pranchas_a_reabrir(pasta, registro_pranchas))
    indisponiveis = {nome.casefold() for k, (nome, _) in lacunas.items() if k not in pendentes}
    for nome in sorted(reabrir):
        if not _mesma_folha(nome, indisponiveis):
            pendentes.setdefault(chave_item_minuciosa(nome), f"{nome}: reabrir com os recortes e o texto do CAD")
    for linha in pranchas:
        if not isinstance(linha, dict) or not linha.get("documento") or not linha.get("folha"):
            continue
        nome = f"{linha['documento']}, folha {linha['folha']}"
        k = chave_item_minuciosa(nome)
        resultado = str(linha.get("resultado") or "").strip().casefold()
        if nome not in reabrir and k not in lacunas and resultado in ("confere", "atenção", "não confere"):
            conferidos[k] = f"{nome}: {linha.get('conferido') or resultado}"

    for falta in rel.pranchas_faltando(pasta, registro_pranchas, detalhar=True):
        desenho = falta["desenho"]
        n = falta["esperado"] - falta["achado"]
        if falta.get("carimbos"):
            for folha in falta["carimbos"]:
                nome = f"{desenho}, folha {folha}"
                pendentes.setdefault(chave_item_minuciosa(nome), f"{nome}: falta a linha em pranchas")
            continue
        encontrados = set()
        for doc, fontes in falta.get("fontes", []):
            for folha, arquivo in fontes.items():
                nome = f"{doc}, {folha}" if folha.startswith("folha ") else f"{doc}, folha {folha}"
                k = chave_item_minuciosa(nome)
                if k not in conferidos and k not in lacunas:
                    encontrados.add(k)
                    pendentes.setdefault(k, f"{nome} ({arquivo}): conciliar com o carimbo e registrar a prancha")
        if len(encontrados) != n:
            pendentes[f"inventário/{desenho.casefold()}"] = (
                f"{desenho}: faltam {n} linhas em pranchas. Cruze as fontes com os carimbos já registrados.")
    if not pendentes and not cobertura_suficiente(analise, pasta):
        pendentes["cobertura"] = ("A cobertura não fecha. Concilie as contagens com o inventário e identifique "
                                  "cada lacuna por documento SEI ou folha, preservando o que já foi conferido.")
    return pendentes, conferidos


def cobertura_suficiente(a, pasta):
    c = a.get("cobertura")
    if not isinstance(c, dict):
        return False
    doc, lidos, pran, conferidas = (c.get(k) for k in
        ("documentos_total", "documentos_lidos", "pranchas_total", "pranchas_conferidas"))
    if any(type(n) is not int or n < 0 for n in (doc, lidos, pran, conferidas)):
        return False
    reg, _ = _documentos_da_pasta(pasta)
    if reg and doc < sum(d.get("tipo") != "cancelado" for d in reg.get("documentos", [])):
        return False
    faltam = c.get("nao_lidos")
    indisponiveis = set()
    # 2026-11-27.1: uma entrada pode cobrir documento e prancha (PDF de desenho) e pode apontar lacuna indisponível
    # dentro de documento lido; o que não pode é haver documento ou prancha em aberto sem entrada
    if not isinstance(faltam, list) or lidos > doc or conferidas > pran or len(faltam) < max(doc - lidos, pran - conferidas):
        return False
    for item in faltam:
        if not isinstance(item, dict):
            return False
        nome, motivo = item.get("documento"), item.get("motivo")
        if not isinstance(nome, str) or not nome.strip() or not isinstance(motivo, str):
            return False
        if not re.match(r"indispon[ií]vel:\s*\S", motivo, re.I):
            return False
        indisponiveis.add(nome.strip().casefold())
    pranchas = a.get("pranchas") or []
    if (len(indisponiveis) != len(faltam) or not isinstance(pranchas, list)
            or sum(isinstance(p, dict) for p in pranchas) < conferidas):
        return False
    relatorio = CM.modulo_conferencia()
    reabrir = relatorio.pranchas_a_reabrir(pasta, a)
    return (len(reabrir) <= pran - conferidas
            and all(_mesma_folha(nome, indisponiveis) for nome in reabrir)
            and not relatorio.pranchas_faltando(pasta, a))


TAREFA_MINUCIOSA = "minuciosa"


def _documentos_minuciosa(pasta):
    reg, _ = _documentos_da_pasta(pasta)
    for posicao, doc in enumerate((reg or {}).get("documentos", []), 1):
        if doc.get("tipo") != "cancelado":
            ident = doc.get("id")
            ordem = doc.get("ordem") or posicao
            yield f"doc/{ident}" if ident else f"coleta/{ordem}", doc, ordem


def _folhas_minuciosa(falta):
    # O relatório agrupa PDF e DWG equivalentes. As fontes mais completas dão a numeração.
    doc, folhas = max(falta.get("fontes", []),
                      key=lambda fonte: (len(fonte[1]), any("_img_p" in f for f in fonte[1].values())),
                      default=(falta["desenho"], {}))
    folhas = {folha.removeprefix("folha "): fonte for folha, fonte in folhas.items()}
    for n in range(len(folhas) + 1, falta["esperado"] + 1):
        folhas[f"? (inventário {n}/{falta['esperado']})"] = None
    return doc, folhas


def inventario_minuciosa(pasta):
    """2026-12-09 (dono): vincula cada confirmação ao ID SEI e à versão das fontes da coleta."""
    itens, docs, versoes = {}, {}, {}

    def versao(nome):
        if nome not in versoes:
            arq = pasta / "documentos" / nome
            try:
                if Path(nome).name != nome or arq.is_symlink() or not arq.is_file():
                    versoes[nome] = None
                else:
                    with arq.open("rb") as f:
                        versoes[nome] = hashlib.file_digest(f, "sha256").hexdigest()
            except FileNotFoundError:
                versoes[nome] = None
        return versoes[nome]

    for chave, doc, ordem in _documentos_minuciosa(pasta):
        ident = doc.get("id")
        nome = doc.get("nome") or f"Documento SEI {ident or ordem}"
        arquivo = doc.get("arquivo")
        anexos = list(doc.get("imagens") or [])
        if doc.get("formato") in ("dwg", "dxf"):
            anexos.extend(f.name for f in (pasta / "documentos").glob(f"{int(doc.get('ordem') or 0):03d}_dwg*"))
        fontes = {f: versao(f) for f in sorted(set([arquivo, *anexos]) - {None, ""})}
        itens[chave] = {"documento": nome, "id": ident, "fonte": arquivo, "versoes": fontes}
        docs.setdefault(nome, []).append(chave)

    rel = CM.modulo_conferencia()
    for falta in rel.pranchas_faltando(pasta, {}, detalhar=True, contar_folhas_sem_imagem=True):
        doc, folhas = _folhas_minuciosa(falta)
        textos_cad = {arq: digest for nome, _ in falta.get("fontes", []) for k in docs.get(nome, [])
                      for arq, digest in itens[k]["versoes"].items() if arq.endswith("_dwg.txt")}
        for folha, fonte in folhas.items():
            candidatos = docs.get(doc, [])
            chave_doc = next((k for k in candidatos if fonte in itens[k]["versoes"]),
                             candidatos[0] if candidatos else None)
            sufixo = chave_item_minuciosa(f"doc, folha {folha}").removeprefix("doc/")
            chave = f"{chave_doc or chave_item_minuciosa(doc)}/{sufixo}"
            if chave in itens:
                chave = f"{chave}/{fonte or folha}"
            arquivo_doc = itens[chave_doc]["fonte"] if chave_doc else None
            fontes = {**textos_cad, **{f: versao(f) for f in (fonte, arquivo_doc) if f}}
            if chave_doc and fonte:
                prefixo = Path(fonte).stem + "_q"
                fontes.update({f: digest for f, digest in itens[chave_doc]["versoes"].items()
                               if f.startswith(prefixo)})
            itens[chave] = {"documento": doc, "folha": folha, "fonte": fonte, "versoes": fontes}
    return itens


def estimar_lote_minuciosa(pasta, manifesto):
    # 13/12/2026 (dono): usa o inventário salvo ou os documentos e as folhas que já constam da coleta.
    # O preparo pode encontrar outras folhas. A admissão usa o lote recalculado depois dele.
    assinatura = manifesto.get("assinatura_insumos")
    if isinstance(assinatura, dict):
        pendentes = (assinatura[k] for k in manifesto.get("pendentes", []) if k in assinatura)
        return porte_lote_minuciosa(pasta, pendentes)
    docs = list(islice(_documentos_minuciosa(pasta), N.MINUCIOSA_LOTE_ITENS))
    lote = [{"fonte": doc.get("arquivo")} for _, doc, _ in docs]
    disponiveis = N.MINUCIOSA_LOTE_ITENS - len(lote)
    if disponiveis and any(doc.get("desenho") for _, doc, _ in docs):
        rel = CM.modulo_conferencia()
        folhas = (fonte for falta in rel.pranchas_faltando(pasta, {}, detalhar=True)
                  for fonte in _folhas_minuciosa(falta)[1].values())
        lote.extend({"fonte": fonte} for fonte in islice(folhas, disponiveis))
    return porte_lote_minuciosa(pasta, lote)


def porte_lote_minuciosa(pasta, pendentes):
    # 13/12/2026 (dono): mede a fonte de cada documento ou folha. Quadrantes e outras imagens são apoio à leitura.
    fontes = {item["fonte"] for item in islice(pendentes, N.MINUCIOSA_LOTE_ITENS) if item.get("fonte")}
    return AN._porte_dos_arquivos(pasta / "documentos" / fonte for fonte in fontes if Path(fonte).name == fonte)


def estado_minuciosa(numero, pasta, ids):
    if AN.piloto.no_piloto(TAREFA_MINUCIOSA):
        from jasei.ia import etapas

        manifesto = etapas.ler(numero, TAREFA_MINUCIOSA)
        if manifesto:
            # 13/12/2026 (dono): a fila pode retomar uma análise em curso sem reler toda a coleta.
            if (manifesto.get("assinatura_insumos") is None
                    or manifesto.get("sem_avanco", 0) < CONTINUACOES_SEM_AVANCO):
                return "continuar"
            if manifesto.get("assinatura_insumos") != inventario_minuciosa(pasta):
                return "documento_novo"
            return "esgotada"
    return estado_parcial(numero, ids)


def _ler_objeto(arq, *, limite=None):
    try:
        dados = json.loads(AG.ler_saida_tarefa(arq.parent, arq.name, limite=limite))
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _digest_insumos(insumos):
    canonico = json.dumps(insumos, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


class EtapasMinuciosa:
    """Artefatos locais vinculados às chaves do manifesto. O chamador tem a trava do processo."""

    def __init__(self, numero, pasta):
        from jasei.ia import etapas

        self.etapas = etapas
        self.numero, self.pasta = numero, pasta
        self.itens = inventario_minuciosa(pasta)
        self.assinatura = _digest_insumos(self.itens)
        self.registros, self.rodada = self.caminhos(numero)
        self.area = self.rodada / "trabalho"
        anterior = self.manifesto()
        etapas.abrir(numero, TAREFA_MINUCIOSA, assinatura=self.itens, pendentes=list(self.itens))
        if not anterior:
            if self.registros.is_dir():
                shutil.rmtree(self.registros)
        # 2026-12-09 (dono): a parcial legada serve de contexto; só o artefato da versão atual comprova leitura.
        # Uma chave pode permanecer no inventário depois de a fonte mudar.
        concluidos = self.manifesto().get("concluidos") or {}
        invalidos = concluidos.keys() - self.confirmados().keys()
        if invalidos:
            validos = {chave: item for chave, item in self.itens.items() if chave not in invalidos}
            etapas.abrir(numero, TAREFA_MINUCIOSA, assinatura=validos, pendentes=list(validos))
            etapas.abrir(numero, TAREFA_MINUCIOSA, assinatura=self.itens, pendentes=list(self.itens))
        self.recolher()

    @staticmethod
    def caminhos(numero):
        pai = sei_unidades.estado(f"ia_etapas/{so_digitos(numero)}").resolve()
        ident = hashlib.sha256(os.fsencode(pai)).hexdigest()
        # O Claude avulso bloqueia a leitura da instalação. A área privada fica em disco, ao lado dela.
        return pai / "minuciosa_itens", N.BASE.resolve().parent / f".jasei-minuciosa-{ident}"

    def manifesto(self):
        return self.etapas.ler(self.numero, TAREFA_MINUCIOSA) or {}

    def faltam(self):
        return [chave for chave in self.etapas.faltam(self.numero, TAREFA_MINUCIOSA) if chave in self.itens]

    @staticmethod
    def nome_item(chave):
        return hashlib.sha256(chave.encode("utf-8")).hexdigest() + ".json"

    def registrar(self, avancou, motivo=""):
        self.etapas.registrar_tentativa(self.numero, TAREFA_MINUCIOSA, avancou=avancou,
                                        motivo=motivo)

    @classmethod
    def pedido(cls, numero, *, interativo, restricoes=None):
        arq = cls.caminhos(numero)[0] / "pedido.json"
        if interativo:
            N._gravar_json_atomico(arq, {"interativo": True, "restricoes": restricoes})
            return interativo, restricoes
        salvo = _ler_objeto(arq)
        return bool(salvo.get("interativo")), restricoes or salvo.get("restricoes")

    def _confirmar(self, chave, achado, conta=None, modelo=None):
        arq = self.registros / self.nome_item(chave)
        N._gravar_json_atomico(arq, {**achado, "insumo": self.itens[chave]})
        self.etapas.confirmar(self.numero, TAREFA_MINUCIOSA, chave,
                             ref=f"{self.registros.name}/{arq.name}", conta=conta, modelo=modelo)

    def _valido(self, chave, dado):
        def texto(valor):
            return isinstance(valor, str) and bool(valor.strip())

        if dado.get("chave") != chave or not texto(dado.get("achado")):
            return False
        if "indisponivel" in dado and not texto(dado["indisponivel"]):
            return False
        item = self.itens[chave]
        prancha = dado.get("prancha")
        evidencia = dado.get("evidencia")
        if "folha" not in item:
            # 2026-12-09 (dono): nome do documento e contagem legada não são evidência de leitura.
            fontes = {f"processo/documentos/{f}" for f, versao in item["versoes"].items() if versao}
            if not fontes or dado.get("indisponivel"):
                fontes.add("processo/dados.json")
            return (prancha is None and isinstance(evidencia, dict) and texto(evidencia.get("fonte"))
                    and evidencia["fonte"] in fontes and texto(evidencia.get("localizacao"))
                    and dado["achado"].strip().casefold().rstrip(".") not in {
                        "conferido", "lido", "ok", "conferência registrada na análise parcial anterior"})
        if not texto(evidencia):
            return False
        if dado.get("indisponivel") and prancha is None:
            return True
        if not isinstance(prancha, dict) or not all(
                texto(prancha.get(k)) for k in ("documento", "folha", "titulo", "conferido")):
            return False
        fonte = chave_item_minuciosa(f"{prancha['documento']}, folha {prancha['folha']}")
        if fonte != chave_item_minuciosa(f"{item['documento']}, folha {item['folha']}"):
            return False
        return (prancha.get("resultado") == "não verificada" if dado.get("indisponivel")
                else prancha.get("resultado") in ("confere", "atenção", "não confere")
                and not CM.modulo_conferencia().pranchas_a_reabrir(self.pasta, {"pranchas": [prancha]}))

    def recolher(self, *, executou=None, motivo=""):
        # Na volta de uma queda, sobra o inventário da rodada. Aceita somente os arquivos completos dessa versão.
        if not self.rodada.is_dir() or self.rodada.is_symlink():
            return False
        registro = _ler_objeto(self.rodada / "tentativa.json")
        pedidos = registro.get("itens")
        if not isinstance(pedidos, dict):
            pedidos = {}
        if not self.area.is_symlink():
            for chave in self.faltam():
                if chave not in pedidos:
                    continue
                item = self.itens[chave]
                if pedidos[chave] != item and pedidos[chave] != _digest_insumos(item):
                    continue
                dado = _ler_objeto(self.area / "itens" / self.nome_item(chave))
                if self._valido(chave, dado):
                    self._confirmar(chave, dado, registro.get("conta"), registro.get("modelo"))
        faltam = set(self.faltam())
        avancou = bool((pedidos.keys() & self.itens.keys()) - faltam)
        mesma_coleta = registro.get("assinatura") in (self.assinatura, self.itens)
        completa = mesma_coleta and not self.area.is_symlink() and self._guardar_saidas(registro, faltam)
        avancou = avancou or completa
        if (executou if executou is not None else registro.get("iniciada")):
            antes = registro.get("sem_avanco", 0)
            if avancou or (mesma_coleta and self.manifesto().get("sem_avanco", 0) <= antes):
                self.registrar(avancou, motivo=motivo or "rodada interrompida")
        shutil.rmtree(self.rodada)
        return avancou

    def confirmados(self, *, copiar_para=None):
        concluidos = self.manifesto().get("concluidos") or {}
        achados = {}
        # 2026-12-09 (dono): limita o texto acumulado por processo; o manifesto aponta para o arquivo integral.
        limite = min(2048, 256 * 1024 // max(1, 8 * len(concluidos)))

        def resumo(valor):
            return valor[:limite] if isinstance(valor, str) else ""

        for chave in self.itens:
            if chave not in concluidos:
                continue
            arq = self.registros / self.nome_item(chave)
            dado = _ler_objeto(arq)
            item = self.itens[chave]
            if dado.get("insumo") != item or not self._valido(chave, dado):
                continue
            evidencia = dado["evidencia"]
            if isinstance(evidencia, dict):
                evidencia = {"fonte": evidencia["fonte"], "localizacao": resumo(evidencia["localizacao"])}
            else:
                evidencia = resumo(evidencia)
            achado = {"chave": chave, "evidencia": evidencia, "achado": resumo(dado["achado"])}
            if dado.get("indisponivel"):
                achado["indisponivel"] = resumo(dado["indisponivel"]) or "ver achado do item"
            if prancha := dado.get("prancha"):
                linha = {"documento": item["documento"], "folha": item["folha"], "resultado": prancha["resultado"]}
                linha.update({k: resumo(prancha[k]) for k in ("titulo", "conferido", "observacao") if k in prancha})
                achado["prancha"] = linha
            if copiar_para is not None:
                shutil.copyfile(arq, copiar_para / arq.name)
                achado["ref"] = f"{copiar_para.name}/{arq.name}"
            achados[chave] = achado
        return achados

    def diario(self, confirmados):
        linhas = ["# Pranchas conferidas na análise aprofundada"]
        for chave, dado in confirmados.items():
            item = self.itens[chave]
            if "folha" in item:
                linhas.append(f"- {item['documento']}, folha {item['folha']} — {dado['evidencia']} — {dado['achado']}")
        return "\n".join(linhas) + "\n"

    def lote(self):
        # 13/12/2026 (dono): a mesma lista determina o porte e os itens entregues à IA.
        return {chave: self.itens[chave] for chave in self.faltam()[:N.MINUCIOSA_LOTE_ITENS]}

    @staticmethod
    def _assinaturas_do_lote(lote):
        return {chave: _digest_insumos(item) for chave, item in lote.items()}

    def preparar_rodada(self, decisao):
        self.rodada.mkdir(mode=0o700)
        for pasta in (self.area, self.area / "itens", self.rodada / "home", self.rodada / "sessions"):
            pasta.mkdir(mode=0o700)
        faltam = self.lote()
        registro = {"itens": self._assinaturas_do_lote(faltam), "assinatura": self.assinatura,
                    "conta": decisao["conta"], "modelo": decisao["id_cli"],
                    "decisao": {k: decisao.get(k) for k in ("conta", "fabricante", "id_cli", "esforco")},
                    "sem_avanco": self.manifesto().get("sem_avanco", 0)}
        N._gravar_json_atomico(self.rodada / "tentativa.json", registro)
        integrais = self.area / "itens_confirmados"
        integrais.mkdir(mode=0o700)
        confirmados = self.confirmados(copiar_para=integrais)
        N._gravar_json_atomico(self.area / "itens_confirmados.json", confirmados)
        N._gravar_json_atomico(self.area / "itens_pendentes.json", {
            chave: dict(item, saida=f"itens/{self.nome_item(chave)}") for chave, item in faltam.items()})
        N._gravar_texto_atomico(self.area / "pranchas_conferidas.md", self.diario(confirmados))
        parcial = self.parcial()
        if parcial.get("analise"):
            N._gravar_json_atomico(self.area / "minuciosa_parcial.json", parcial["analise"])
        if parcial.get("calculos"):
            N._gravar_json_atomico(self.area / "calculos_parciais.json", parcial["calculos"])
        return registro

    def ler_rodada(self, decisao):
        registro = _ler_objeto(self.rodada / "tentativa.json")
        if (registro.get("assinatura") != self.assinatura
                or registro.get("itens") != self._assinaturas_do_lote(self.lote())
                or registro.get("conta") != decisao["conta"] or registro.get("modelo") != decisao["id_cli"]):
            raise ValueError("Registro da rodada de análise inválido ou ilegível.")
        return registro

    def iniciar(self, registro):
        N._gravar_json_atomico(self.rodada / "tentativa.json", {**registro, "iniciada": True})

    def executou(self):
        return _ler_objeto(self.rodada / "tentativa.json").get("iniciada", False)

    def parcial(self):
        parcial = _ler_objeto(self.registros / "parcial.json", limite=4 * AG.LIMITE_SAIDA)
        return parcial if parcial.get("assinatura") in (self.assinatura, self.itens) else {}

    def _guardar_saidas(self, registro, faltam):
        # 2026-12-09 (dono): guarda a síntese e os cálculos em disco antes de descartar a rodada.
        candidata = _ler_objeto(self.area / "analise.json")
        calculos = _ler_objeto(self.area / "calculos_entrada.json")
        tem_sintese = (candidata.get("profundidade") in ("minuciosa", "minuciosa parcial")
                       and isinstance(candidata.get("pedido"), str) and bool(candidata["pedido"].strip()))
        if not tem_sintese and not calculos:
            return False
        parcial = self.parcial()
        atual = self.consolidar(candidata) if tem_sintese and not faltam else None
        if tem_sintese:
            conta, modelo = registro.get("conta"), registro.get("modelo")
            decisao = registro.get("decisao") or {}
            parcial.update(analise=atual if atual is not None else candidata, completa=atual is not None,
                           decisao={**decisao, "conta": conta, "id_cli": modelo,
                                    "fabricante": decisao.get("fabricante") or AG.CONTAS.get(conta, {}).get("tipo", "claude")})
        if calculos:
            parcial["calculos"] = calculos
        N._gravar_json_atomico(self.registros / "parcial.json", {**parcial, "assinatura": self.assinatura})
        return atual is not None

    def consolidar(self, candidata):
        achados = self.confirmados()
        if achados.keys() != self.itens.keys() or not self.etapas.concluido(self.numero, TAREFA_MINUCIOSA):
            return None
        lidos, nao_lidos, pranchas = [], [], []
        nomes_docs = Counter(item["documento"].strip().casefold() for item in self.itens.values() if "folha" not in item)
        total_pranchas = conferidas = 0
        for chave, dado in achados.items():
            item = self.itens[chave]
            documento, folha = item["documento"], item.get("folha")
            indisponivel = dado.get("indisponivel")
            if indisponivel:
                nome = f"{documento}, folha {folha}" if folha else documento
                if not folha and nomes_docs[documento.strip().casefold()] > 1:
                    nome = f"{nome} ({chave})"
                nao_lidos.append({"documento": nome, "motivo": "indisponível: " + indisponivel})
            if folha:
                total_pranchas += 1
                conferidas += not indisponivel
                pranchas.append(dado.get("prancha") or {"documento": documento, "folha": folha,
                                                        "resultado": "não verificada", "observacao": indisponivel})
            elif not indisponivel:
                lidos.append(documento)
        # Em documentos mistos, preserve a linha de texto sem contá-la como prancha.
        docs_lidos = {chave_item_minuciosa(nome) for nome in lidos}
        textos = {}
        linhas = candidata.get("pranchas")
        for linha in linhas if isinstance(linhas, list) else []:
            if not isinstance(linha, dict) or linha.get("tipo") != "texto":
                continue
            doc = linha.get("documento")
            if isinstance(doc, str) and chave_item_minuciosa(doc) in docs_lidos:
                textos[chave_item_minuciosa(doc)] = linha
        pranchas.extend(textos.values())
        atual = {**candidata, "profundidade": "minuciosa", "pranchas": pranchas, "achados_por_item": achados,
                 "cobertura": {"documentos_total": len(self.itens) - total_pranchas, "documentos_lidos": len(lidos),
                               "documentos_conferidos": lidos, "pranchas_total": total_pranchas,
                               "pranchas_conferidas": conferidas, "nao_lidos": nao_lidos}}
        return atual if cobertura_suficiente(atual, self.pasta) else None

    def encerrar(self):
        self.etapas.encerrar(self.numero, TAREFA_MINUCIOSA)
        limpar_parcial(self.numero)
        if self.registros.is_dir():
            shutil.rmtree(self.registros)


class _ArquivoVigente:
    """Cópia de um arquivo publicado antes da tentativa."""

    def __init__(self, arq):
        self.arq = arq
        try:
            with arq.open("rb") as f:
                self.conteudo = f.read()
                self.stat = os.fstat(f.fileno())
        except FileNotFoundError:
            self.conteudo = self.stat = None

    def versao_atual(self):
        try:
            return self._versao(self.arq.stat())
        except FileNotFoundError:
            return None

    def mudou(self):
        return self.versao_atual() != self._versao(self.stat)

    @staticmethod
    def _versao(st):
        return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size) if st else None

    def _ainda_e(self, versao):
        return self.versao_atual() == versao

    def restaurar(self, versao):
        if versao == self._versao(self.stat):
            return self._ainda_e(versao)
        if self.conteudo is None:
            if not self._ainda_e(versao):
                return False
            self.arq.unlink(missing_ok=True)
            return True
        temporario = self.arq.with_name(f".{self.arq.name}-{uuid.uuid4().hex}.tmp")
        try:
            temporario.write_bytes(self.conteudo)
            temporario.chmod(self.stat.st_mode & 0o777)
            os.utime(temporario, ns=(self.stat.st_atime_ns, self.stat.st_mtime_ns))
            if not self._ainda_e(versao):
                return False
            os.replace(temporario, self.arq)
            self.stat = self.arq.stat()
            return True
        finally:
            temporario.unlink(missing_ok=True)


class SaidaVigente(_ArquivoVigente):
    """Saída avulsa que pode ser restaurada entre tentativas do Claude."""

    def restaurar(self):
        return super().restaurar(self.versao_atual())


class AnaliseVigente(_ArquivoVigente):
    """Arquivos que a análise pode sobrescrever sob a trava do processo."""

    def __init__(self, arq, *, preservar_analise_simples=True, incluir_diario=False):
        super().__init__(arq)
        self.preservar_analise_simples = preservar_analise_simples
        self.calculos = [_ArquivoVigente(arq.with_name(nome)) for nome in
                         ("calculos_entrada.json", "conferencia_calculos.json", "conferencia_calculos.xlsx")]
        # 2026-12-08 (dono): o diário importado acompanha a restauração da minuciosa.
        diario = arq.with_name("pranchas_conferidas.md")
        self.diario = SaidaVigente(diario) if incluir_diario and not diario.is_symlink() else None

    def restaurar(self):
        versao = self.versao_atual()
        if self.preservar_analise_simples and versao is not None and versao != self._versao(self.stat):
            try:
                with self.arq.open("rb") as f:
                    versao = self._versao(os.fstat(f.fileno()))
                    atual = json.loads(f.read().decode("utf-8"))
            except FileNotFoundError:
                versao = None
            except (PermissionError, ValueError):
                pass                        # rascunho ilegível ou vazio
            else:
                # publicação concorrente válida traz "pedido"; o rascunho da tentativa sem ele é restaurado
                if (isinstance(atual, dict) and atual.get("profundidade") in ("triagem", "completa", "rapida", "rápida")
                        and isinstance(atual.get("pedido"), str) and atual["pedido"].strip()):
                    return
        if super().restaurar(versao):
            for arquivo in self.calculos:
                arquivo.restaurar(arquivo.versao_atual())
            if self.diario is not None:
                self.diario.restaurar()


def resultado_minuciosa(vigente, numero, estado, ids, codigo, *, interrompida=False):
    """Só uma gravação nova, válida e terminada normalmente altera a continuação."""
    arq = vigente.arq
    try:
        atual = json.loads(arq.read_text(encoding="utf-8")) if codigo == 0 and not interrompida and vigente.mudou() else None
    except (OSError, ValueError):
        atual = None
    if isinstance(atual, dict) and atual.get("profundidade") == "minuciosa parcial" and estado == "continuar":
        atual["profundidade"] = "minuciosa"   # 2026-11-27.2: a continuação edita a parcial e esquecia o rótulo; antes perdia a rodada
        try:
            N._gravar_json_atomico(arq, atual, indent=2)
        except Exception:
            vigente.restaurar()
            raise
    if not isinstance(atual, dict) or atual.get("profundidade") != "minuciosa":
        vigente.restaurar()
        return "erro"
    pedido = atual.get("pedido")
    if not isinstance(pedido, str) or not pedido.strip():
        vigente.restaurar()
        return "erro"
    try:                                    # continuada: quantas continuações já rodaram (antes era True/False)
        anterior = json.loads(arq_parcial(numero).read_text(encoding="utf-8")) if estado == "continuar" else {}
        continuada = int(anterior.get("continuada") or 0) + 1 if estado == "continuar" else 0
    except (OSError, ValueError, AttributeError, TypeError):
        anterior, continuada = {}, 1 if estado == "continuar" else 0
    try:
        if cobertura_suficiente(atual, arq.parent):
            limpar_parcial(numero)
            return "ok"
        pendentes, _ = itens_da_parcial(arq.parent, atual)
        sem_avanco = 0
        if estado == "continuar":
            anteriores = anterior.get("pendentes")
            if not isinstance(anteriores, list):
                # 2026-11-30: recupera a referência da parcial gravada antes da migração.
                try:
                    antes = json.loads(vigente.conteudo or b"{}")
                except ValueError:
                    antes = {}
                anteriores, _ = itens_da_parcial(arq.parent, antes if isinstance(antes, dict) else {})
            if not set(pendentes) < set(anteriores):
                sem_avanco = int(anterior.get("sem_avanco") or 0) + 1
        atual["profundidade"] = "minuciosa parcial"
        N._gravar_json_atomico(arq, atual, indent=2)
        N._gravar_json_atomico(arq_parcial(numero), {"ids": ids, "continuada": continuada,
                                                     "pendentes": sorted(pendentes), "sem_avanco": sem_avanco})
    except Exception:
        vigente.restaurar()
        raise
    if sem_avanco >= CONTINUACOES_SEM_AVANCO:
        N.enviar(f"⚠️ A análise aprofundada de {numero} parou parcial: {sem_avanco} rodadas seguidas sem reduzir as pendências "
                 f"({continuada} continuações ao todo).", chat=N.CHAT_ID)
    return "parcial"


def limpar_parcial(numero):
    arq_parcial(numero).unlink(missing_ok=True)


def minuciosa_de_fundo(numero, origem="fundo", *, so_gemini=False):
    """Uma análise profunda fora da fila de tarefas (não ocupa o robô). Confere antes se o processo ainda
    precisa dela. Devolve "ok", "limite", "pulado" ou "erro"."""
    vaga = N.analise_de_fundo
    if not FP.aguardar_vaga(vaga, "análise aprofundada automática",
                            lambda: N.KILL["ativo"] or (origem == "continua" and MINUC["parar"])):
        return "parado"
    try:
        with N.usar_tarefa(vaga):
            return _minuciosa_de_fundo_com_vaga(numero, origem, so_gemini=so_gemini)
    finally:
        vaga.liberar()


def _minuciosa_de_fundo_com_vaga(numero, origem, *, so_gemini=False):
    with FUNDO_TRAVA, trava_processo(numero):
        r = N.modulo_resumo()
        pasta = AN.pasta_do_processo(numero)
        if not pasta:
            return "pulado"
        try:
            atual = json.loads((pasta / "analise.json").read_text(encoding="utf-8"))
        except Exception:
            atual = {}
        reg, ids = _documentos_da_pasta(pasta)
        estado = estado_minuciosa(numero, pasta, ids)
        reapresentado = reg and bool(projeto_novo(reg, ler_profundas())) if r.profundidade_de(atual) == "minuciosa" else False
        if (estado == "esgotada" or not atual
                or (r.profundidade_de(atual) == "minuciosa" and not (estado or reapresentado))):
            return "pulado"                       # já feita (por outra via) ou sem análise base
        FUNDO["chave"] = _chave_processo(numero)
        try:
            while True:
                res = _minuciosa_de_fundo(r, numero, origem, pasta, so_gemini=so_gemini)
                if res != "conexao":
                    return res
                opcoes = {"parar": lambda: MINUC["parar"]} if origem == "continua" else {}
                if not aguardar_conexao(f"análise aprofundada de {numero}", **opcoes):
                    if origem == "continua" and N.tarefa_atual().parada_local and not MINUC["parar"]:
                        return "pulado"
                    return "parado"               # a queda conta como parada, não como falha
        finally:
            FUNDO["chave"] = None


def _leitura_velha_com_teto(pid, agora=None, minutos=3):
    """Há regra do dono com teto para a conta e o uso gravado tem mais de `minutos`."""
    d = CC.ler()
    r = (d.get("restricoes") or {}).get(pid) or {}
    if r.get("sessao_max") is None and r.get("semana_max") is None:
        return False
    try:
        lido = datetime.fromisoformat(((d.get("uso") or {}).get(pid) or {}).get("lido_em") or "")
    except (TypeError, ValueError):
        return True
    return (agora or datetime.now()) - lido > timedelta(minutes=minutos)


def _cota_minuciosa_de_fundo(origem):
    if origem == "continua":            # 🔬 Aprofundar todas (dono, 26/11/2026): sem as travas do plano; só o limite real
        if CC.arq().exists() and _leitura_velha_com_teto(CC.ativo()):
            CC.ler_uso(CC.ativo())      # 2026-11-29.2: a regra do dono conferida com a leitura antiga deixou passar de 70 %
        mot_r = CC.restricao(CC.ativo()) if CC.arq().exists() else ""
        if mot_r:                       # 2026-11-28.7: regra temporária da conta (teto por conta do dono): troca ou espera
            if CC.trocar_se_esgotada(previsto=Q.custo_previsto("minuciosa"), regra_manha=False, so_limite_real=True):
                return True
            MINUC["situacao"] = mot_r
            return False
        # 2026-11-30: sem os tetos do plano, mas não começa a chamada que não cabe no limite real (pct + previsto)
        pode, mot = Q.cota_permite(previsto=Q.custo_previsto("minuciosa"), regra_manha=False, so_limite_real=True)
        if not pode:
            if CC.trocar_se_esgotada(previsto=Q.custo_previsto("minuciosa"), regra_manha=False, so_limite_real=True):
                return True
            MINUC["situacao"] = mot
            return False
        try:
            volta = datetime.fromisoformat(Q.ler_cota().get("bloqueado_ate") or "")
        except (TypeError, ValueError):
            return True
        if volta <= datetime.now():
            return True
        if CC.trocar_se_esgotada(previsto=Q.custo_previsto("minuciosa"), regra_manha=False, so_limite_real=True):
            return True                     # outra conta do Claude sem o limite batido: segue sem esperar
        MINUC["situacao"] = f"A próxima análise aguarda uma IA disponível. Previsão: {Q.quando_tentar(volta)}."
        return False
    pode, motivo = Q.cota_permite(previsto=Q.custo_previsto("minuciosa"), regra_manha=False)
    if not pode and origem == "continua":
        MINUC["situacao"] = motivo
    return pode


def _minuciosa_de_fundo(_r, numero, origem, pasta, *, so_gemini=False):
    if N.KILL["ativo"]:
        return "parado"
    if AN.piloto.no_piloto("minuciosa"):
        return _minuciosa_de_fundo_comum(numero, origem)
    if not so_gemini and _cota_minuciosa_de_fundo(origem):
        if N.AGY_MODO == "rodizio" and (
                AN.escolher_motor(False, True, N.AGY_MODO, N.AGY_CONTA) in AG.CONTAS
                or (not AN.achar_claude() and AN.gemini_no_rodizio())):
            return _minuciosa_de_fundo_gemini(numero, origem)
        resultado = _minuciosa_de_fundo_claude(numero, origem, pasta)
        if resultado != "reservada":
            return resultado
    if not AN.gemini_no_rodizio(so_gemini=True):
        return "reservada"
    return _minuciosa_de_fundo_gemini(numero, origem)


def _minuciosa_de_fundo_gemini(numero, origem):
    return _minuciosa_de_fundo_comum(numero, origem, so_gemini=True)


def _minuciosa_de_fundo_comum(numero, origem, *, so_gemini=False):
    tarefa = N.tarefa_atual()
    inicio, nome = time.time(), tarefa.nome
    with FUNDO_ESTADO:
        if N.tarefa_interrompida() or (origem == "continua" and MINUC["parar"]):
            return "parado"
        if origem != "continua" and ROTINA.get("em_curso"):
            return "parado"
        FUNDO.update(atual=numero, origem=origem, inicio=inicio, tarefa_gemini=tarefa)
    try:
        AN.PROFUNDA_AUTO.ativa = True
        ok, erro = AN.analisar_processo_agora(numero, None, comando="analisar-minucioso.md",
                                              processo_travado=True, so_gemini=so_gemini)
    except Exception as e:
        ok, erro = False, repr(e)
    finally:
        AN.PROFUNDA_AUTO.ativa = False
        with FUNDO_ESTADO:
            parado = FUNDO.pop("parado", False) or N.tarefa_interrompida()
            local = FUNDO.pop("parada_local", False) or tarefa.parada_local
            FUNDO.pop("tarefa_gemini")
            FUNDO["atual"] = ""
        tarefa.nome = nome
    if parado:
        resultado = "pulado" if local and origem == "continua" and not (MINUC["parar"] or N.KILL["ativo"]) else "parado"
    elif isinstance(erro, AN.EsperaIA):
        return erro
    elif ok:
        FUNDO["ultima"] = f"{numero} às {datetime.now():%H:%M}"
        resultado = "ok"
    elif erro in ("parcial", "reservada", "limite"):
        resultado = erro
    elif Q.limite_do_plano(erro):
        resultado = "limite"
    else:
        FUNDO["ultimo_erro"] = erro
        resultado = "erro"
    # 2026-12-07 (dono): inclui o Codex. O marcador histórico agrupa as chamadas externas
    # nos relatórios; analisar_processo_agora registra a conta que executou a análise.
    N.evento("minuciosa_" + origem, processo=numero, motor="gemini" if so_gemini else "carrossel", finalidade="analise", chat=0, ok=resultado == "ok",
             resultado=resultado, parado=parado, limite=resultado == "limite", segundos=round(time.time() - inicio))
    return resultado


def _minuciosa_de_fundo_claude(numero, origem, pasta):
    if True:
        with FUNDO_ESTADO:
            FUNDO.update(atual=numero, origem=origem, inicio=time.time())
        inicio, saida, codigo = time.time(), "", None
        conta = ""  # 2026-12-06.7 (dono): conta do ambiente usado pelo subprocesso.
        _, ids = _documentos_da_pasta(pasta)
        estado = estado_parcial(numero, ids)
        vigente = None

        def parar():
            return N.tarefa_interrompida() or FUNDO.get("parado") or (origem == "continua" and MINUC["parar"])

        def resultado_parada():
            vaga = N.tarefa_atual()
            local = FUNDO.get("parada_local") or (vaga is N.analise_de_fundo and vaga.parada_local)
            if local and origem == "continua" and not (MINUC["parar"] or N.KILL["ativo"]):
                return "pulado"
            return "parado"

        try:
            AN.PROFUNDA_AUTO.ativa = True
            try:
                cmd = AN.comando_claude(AN.instrucao_de("analisar-minucioso.md", numero, pasta))
            finally:
                AN.PROFUNDA_AUTO.ativa = False
            vigente = AnaliseVigente(pasta / "analise.json")
            if not _cota_minuciosa_de_fundo(origem):   # o preparo de pranchas e CAD pode demorar
                return "reservada"
            with N.vez_do_claude(parar) as livre:
                if not livre or parar():
                    return resultado_parada()
                if origem != "continua" and ROTINA.get("em_curso"):
                    return "parado"
                if not _cota_minuciosa_de_fundo(origem):
                    return "reservada"
                with FUNDO_ESTADO:
                    if parar():
                        return resultado_parada()
                    env = AN.ambiente_claude()
                    conta = getattr(AN.USO_MODELO, "conta", "")
                    proc = subprocess.Popen(cmd, cwd=N.cwd_claude(),
                                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
                    FUNDO["proc"] = proc
                    if origem == "continua":
                        MINUC["proc"] = proc
                try:
                    saida, _ = proc.communicate(timeout=AN.teto_profunda_min(pasta) * 60)
                    codigo = proc.returncode
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                    saida, codigo = "tempo esgotado", 124
        except Exception as e:
            saida, codigo = repr(e), -1
        finally:
            with FUNDO_ESTADO:
                estado_parada = resultado_parada()
                parado = FUNDO.pop("parado", False)
                FUNDO.pop("parada_local", None)
                FUNDO.update(proc=None, atual="")
                MINUC["proc"] = None
        texto, custo = AN.resultado_claude(saida)
        lim = Q.limite_do_plano(texto)
        teto = AN.interrompida_pelo_teto(texto, saida, custo if codigo else None)
        parado = parado or N.KILL["ativo"]
        resultado = resultado_minuciosa(vigente, numero, estado, ids, codigo,
                                         interrompida=parado or lim or teto) if vigente else "erro"
        if parado:
            Q.registrar_uso_claude(inicio, texto, False, custo, "minuciosa", detalhado=True)
            N.evento("minuciosa_" + origem, processo=numero, conta=conta, finalidade="analise", chat=0, ok=False, parado=True,
                     segundos=round(time.time() - inicio), consumo=custo,
                     modelo=getattr(AN.USO_MODELO, "nome", ""), **AN.tokens_ultimos())
            return estado_parada
        Q.registrar_uso_claude(inicio, texto, lim, custo, "minuciosa", detalhado=True)
        ok = resultado == "ok"
        tk = AN.tokens_ultimos()
        segundos = round(time.time() - inicio)
        print(f"[profunda {origem}] {numero} · código={codigo} · ok={ok} · limite={lim} · {segundos}s", flush=True)
        N.evento("minuciosa_" + origem, processo=numero, conta=conta, finalidade="analise", chat=0, ok=ok, resultado=resultado,
                 analise="continuação" if estado == "continuar" else "aprofundada",
                 codigo=codigo, segundos=segundos, motivo="teto da análise" if teto else "",
                 limite=lim, consumo=custo, modelo=getattr(AN.USO_MODELO, "nome", ""), **tk)
        if resultado == "parcial":
            return resultado
        if not ok and not lim and falha_de_conexao(codigo, texto):
            return "conexao"
        if ok:
            AN.carimbar_modelo(numero, inicio)
            AN.aplicar_calculos(numero, processo_travado=True)
            FUNDO["ultima"] = f"{numero} às {datetime.now():%H:%M}"
            return "ok"
        if lim:
            return "limite"
        if teto:
            AN.marcar_interrompida(numero, custo)
            return "erro"
        # falha "vazia": o Claude Code nem trabalhou (sem tokens, poucos segundos) → problema do ambiente, não do processo
        vazia = codigo != 0 and not any(v for k, v in tk.items() if "entrada" in k or "saida" in k) and not custo and segundos < 60
        FUNDO["ultimo_erro"] = ("terminou sem gravar análise válida" if codigo == 0
                               else f"código {codigo} ({'sem trabalho registrado' if vazia else 'análise não concluída'})")
        return "erro_vazio" if vazia else "erro"


def triagem_prioritaria(pend, motivo_virada=""):
    """Processos sem análise vêm antes das profundas no fundo, nas viradas e na reta final: um lote de análise
    padrão (Sonnet), na vaga de tarefas, para que cheguem analisados ao reinício do limite."""
    if N.tarefa.ocupada():
        return
    qtd = min(pend, N.LOTE_ANALISE)
    N.ATUAL.chat = N.CHAT_ID
    N.evento("cota", etapa="triagem_prioritaria", pendentes=pend, motivo=(motivo_virada or "fundo")[:160])
    if not N.tarefa.ocupar(f"análise de {N.plural(qtd, 'processo')} sem análise"):
        return False
    AN.analisar_caixa_em_lotes(lotes_max=1, lote=qtd, pular_novidades=True, planilha=False)
    return True


def contas_da_queima_diurna(agora):
    # 13/12/2026 (dono): o relógio usa a leitura local das contas com login, inclusive dos grupos Gemini.
    if cotas.noite(agora) or AN.rotina_estendida(agora) or not AN.piloto.ligado():
        return {}
    leituras = AN.piloto.leituras_com_login(AN.piloto.contas_com_login(catalogo.ler_piloto()), agora)
    contas = {}
    for conta, leitura in leituras.items():
        # 13/12/2026: conta já no limite da semana não entra (senão suspende o fundo das outras até a virada).
        viradas = [vira for uso in (leitura, *(leitura.get("grupos") or {}).values())
                   if cotas._leitura_valida(uso) and (vira := cotas.virada_da_queima_diurna(uso, agora))
                   and uso["semana"] < cotas.tetos(uso, agora, noite=False, interativo=False)["semana"]]
        if viradas:
            contas[conta] = max(viradas)
    return contas


RECUSAS_QUEIMA_DIURNA = {}


def _alvo_da_queima_diurna():
    # 13/12/2026 (dono): termina a fila guardada de todas as caixas antes de inscrever triagens antigas.
    agora = datetime.now()
    for alvo, ate in list(RECUSAS_QUEIMA_DIURNA.items()):
        if ate <= agora:
            del RECUSAS_QUEIMA_DIURNA[alvo]

    def disponivel(unidade, numero, comando):
        return (unidade, numero, comando) not in RECUSAS_QUEIMA_DIURNA and AN.pasta_em_caixa(numero)

    unidades = CM.unidades_coletadas()
    resolvidos = set()
    if AN.piloto.no_piloto("analise") or AN.piloto.no_piloto("analise_empreendimento"):
        comando = "analisar-processo.md"
        primeiro = None
        for unidade in unidades:
            with sei_unidades.usar(unidade):
                retirados = AN.retirar_resolvidos_da_fila(AN.ler_fila_da_noite())
                resolvidos.update((unidade, so_digitos(n)) for n in retirados)
                if primeiro is None:
                    numero = next((n for n in AN.pendentes_da_noite() if disponivel(unidade, n, comando)), None)
                    if numero is not None:
                        primeiro = unidade, numero, comando
        if primeiro is not None:
            return primeiro
        for unidade in unidades:
            with sei_unidades.usar(unidade):
                inscritas = AN.inscrever_triagens_antigas(queima_diurna=True)
                for numero in inscritas:
                    if disponivel(unidade, numero, comando):
                        return unidade, numero, comando
    if AN.piloto.no_piloto("minuciosa"):
        comando = "analisar-minucioso.md"
        for unidade, numero in candidatos_minuciosa():
            # 13/12/2026 (dono): retirar um processo já analisado da fila dispensa IA nessa passagem.
            if (unidade, so_digitos(numero)) in resolvidos:
                continue
            with sei_unidades.usar(unidade):
                if disponivel(unidade, numero, comando):
                    return unidade, numero, comando
    return None


def _analisar_na_queima(unidade, numero, comando, restricoes):
    trava = trava_processo(numero)
    if not trava.acquire(blocking=False):
        return False
    quando = None
    try:
        if not AN.pasta_em_caixa(numero):
            return False
        if comando == "analisar-processo.md":
            quando = AN.ler_fila_da_noite().get(numero)
            if quando is None or AN._fila_noite_validada(numero, quando):
                return False
        ok, erro = AN.analisar_processo_agora(numero, comando=comando, processo_travado=True, restricoes=restricoes)
        avancou = erro == "parcial"     # 13/12/2026 (Astra): lote da profunda com progresso volta em 20 s, não em 5 min
        if isinstance(erro, AN.EsperaIA):
            agora = datetime.now()
            prazos = (_hora_local(hora) for hora in (erro.proxima_tentativa, erro.espera_ate))
            RECUSAS_QUEIMA_DIURNA[unidade, numero, comando] = next(
                (ate for ate in prazos if ate is not None and ate > agora), agora + timedelta(minutes=30))
        if ok and quando is not None:
            AN.retirar_resolvidos_da_fila({numero: quando})
    finally:
        trava.release()
    if ok and AN.piloto.no_piloto("pedido_curto") and AN.pasta_em_caixa(numero):
        from ferramentas.pedido_curto import preencher_pedidos_curtos

        try:
            preencher_pedidos_curtos(unidade, numero_alvo=numero, restricoes=restricoes)
        except Exception as erro:
            N.evento("erro", onde="pedido curto na queima diurna", processo=numero, erro=repr(erro)[:300])
    return ok or avancou


def queima_diurna(contas):
    # 13/12/2026 (dono): só uma análise local por passagem, na vaga que cede a pedidos dos servidores.
    alvo = _alvo_da_queima_diurna()
    if not alvo:
        return False
    unidade, numero, comando = alvo
    restricoes = {"contas": list(contas), "queima_diurna": True}
    vaga = N.analise_da_fila
    with sei_unidades.usar(unidade), N.usar_tarefa(vaga):
        with FP.trava:
            if (N.tarefa.ocupada() or N.analise_de_fundo.ocupada()
                    or not vaga.ocupar(f"análise de {numero}")):
                return False
        prazo_anterior = vaga.prazo_claude
        try:
            limite = max(contas.values())
            # 13/12/2026 (dono): a vaga é devolvida na abertura da próxima noite, mesmo com cota diurna restante.
            inicio_noite = Q.proxima(N.ROTINA_HORA, datetime.now())
            if cotas.noite(inicio_noite):
                limite = min(limite, inicio_noite)
            vaga.prazo_claude = limite.timestamp()

            def parar():
                agora = datetime.now()
                return (N.KILL["ativo"] or ROTINA.get("em_curso") or agora >= limite
                        or cotas.noite(agora) or AN.rotina_estendida(agora))

            if not FP.ceder(vaga, parar):
                return False
            evento = dict(contas=list(contas), unidade=unidade, processo=numero)
            N.evento("queima_diurna", etapa="inicio", processos=1, **evento)
            ok = False
            try:
                ok = _analisar_na_queima(unidade, numero, comando, restricoes)
                return ok
            finally:
                N.evento("queima_diurna", etapa="fim", processos=int(ok), **evento)
        finally:
            vaga.prazo_claude = prazo_anterior
            vaga.liberar()


def laco_fundo():
    """Thread: a cada 5 min, se a cota de fundo e o plano permitem e o robô está livre, faz uma minuciosa."""
    time.sleep(180)
    falhas = {}
    ultima_pausa = ""
    while True:
        try:
            # 13/12/2026 (dono): a passagem da queima fica com a lista de contas em reta, mesmo se faltar folga.
            contas = contas_da_queima_diurna(datetime.now()) if N.ANALISE_ATIVA and not N.KILL["ativo"] else {}
            if contas:
                fez = (not ROTINA.get("em_curso") and not MINUC["ativa"] and not N.tarefa.ocupada()
                       and time.time() >= CM.fundo_pausado_ate() and queima_diurna(contas))
                time.sleep(20 if fez else 300)
                continue
            usar_piloto = AN.piloto.no_piloto("minuciosa")
            aguardando_noite = espera_rotina_ativa(ROTINA.get("espera_ia")) and AN.dentro_da_rotina()
            if (N.ANALISE_ATIVA and not N.KILL["ativo"] and not ROTINA.get("em_curso") and not aguardando_noite
                    and not MINUC["ativa"] and not FUNDO["atual"]
                    and not N.tarefa.ocupada() and time.time() >= CM.fundo_pausado_ate()
                    and (usar_piloto or AN.achar_claude() or AN.gemini_no_rodizio())):
                if usar_piloto:
                    _fundo_pelo_piloto(falhas)
                    espera = ROTINA.get("espera_fundo_ia")
                    prazo = (_hora_espera(espera) - datetime.now()).total_seconds() if espera else 300
                    time.sleep(max(20, min(300, prazo)))
                    continue
                Q.plano_atualizado(N.PLANO_AUTO_MIN)
                pode_f, motivo_f = Q.fundo_permite()
                pode_v, motivo_v = (False, "") if pode_f else Q.virada_permite()
                priorizou_triagem = False
                if (pode_f or pode_v) and (Q.cota_permite(previsto=Q.custo_previsto("analise"))[0]
                                           or AN.gemini_no_rodizio()):
                    for sigla in CM.unidades_coletadas():
                        chave = ("_triagem_ate", sigla)
                        if time.time() <= falhas.get(chave, 0):
                            continue
                        with sei_unidades.usar(sigla):
                            pend = AN.contar_sem_analise()
                            if not pend:
                                falhas[chave] = time.time() + 1800
                                continue
                            if (triagem_prioritaria(pend, motivo_v if pode_v else "")
                                    and AN.contar_sem_analise() >= pend):
                                falhas[chave] = time.time() + 3600
                        priorizou_triagem = True
                        break
                if priorizou_triagem:
                    time.sleep(20)
                    continue
                cabe, motivo_cota = (Q.cota_permite(previsto=Q.custo_previsto("minuciosa"))
                                     if pode_f or pode_v else (False, motivo_f))
                if cabe or ((pode_f or pode_v or Q.periodo_atual() == "noturna")
                           and AN.gemini_no_rodizio(so_gemini=True)):
                    if ultima_pausa and AN.dentro_da_rotina():
                        N.evento("uso_noite_parada", etapa="retomou")
                    ultima_pausa = ""
                    fila = [n for n in candidatos_minuciosa() if falhas.get(n, 0) < 2]
                    j = Q.janela_atual()
                    if fila:
                        unidade, numero = fila[0]
                        if pode_v:
                            N.evento("cota", etapa="virada", processo=numero, unidade=unidade, motivo=motivo_v[:160])
                        with sei_unidades.usar(unidade):
                            res = minuciosa_de_fundo(numero, "virada" if pode_v else "fundo",
                                                     **({"so_gemini": True} if not cabe else {}))
                        if res == "ok":
                            Q.contar_fundo()
                            if pode_v and j:
                                Q.contar_virada(j[1])
                        elif res == "erro":
                            falhas[fila[0]] = 2       # M-20261107-4: falhou depois de trabalhar: vai para o fim
                            falhas["_vazias"] = 0
                        elif res == "erro_vazio":
                            falhas["_vazias"] = falhas.get("_vazias", 0) + 1
                            if falhas["_vazias"] >= DISJUNTOR_FALHAS:
                                falhas["_vazias"] = 0
                                CM.pausar_fundo(time.time() + 3600)
                                N.enviar(f"⚠️ <b>Análises aprofundadas automáticas pausadas por 1 h</b>: {DISJUNTOR_FALHAS} tentativas "
                                       "seguidas sem resultado. Volto a tentar sozinho.\nÚltimo erro: "
                                       f"<code>{N.h_(FUNDO.get('ultimo_erro', '')[:250])}</code>", chat=N.CHAT_ID, html=True)
                        elif res == "pulado":
                            falhas[fila[0]] = 99      # já tinha profunda (ou não tem análise base): não insiste
                        if res in ("ok", "pulado"):
                            falhas["_vazias"] = 0
                        if res in ("ok", "pulado"):
                            time.sleep(20)
                            continue              # ainda cabe outra? confere já, sem esperar 5 min
                elif AN.dentro_da_rotina() and motivo_cota and motivo_cota != ultima_pausa:
                    # 2026-12-06.7 (dono): registra a pausa sem repetir a cada volta do relógio.
                    ultima_pausa = motivo_cota
                    N.evento("uso_noite_parada", motivo=motivo_cota[:160])
        except Exception:
            N.evento("erro", onde="laco_fundo", erro="falha_minuciosa")
        time.sleep(300)


def _fundo_pelo_piloto(falhas):
    # 2026-12-09 (dono): preserva a prioridade da triagem e consulta a cota por candidato.
    espera = ROTINA.get("espera_fundo_ia") or {}
    agora = datetime.now()
    origem = "fundo"                            # 2026-12-09 (dono): a oferta do piloto já considera as viradas.
    if espera and espera["noite"] and espera["noite"] != f"noite {AN.data_da_noite(agora).isoformat()}":
        gravar_rotina(espera_fundo_ia=None)
        espera = {}
    if espera:
        if _hora_espera(espera) > agora or espera["noite"] and not AN.dentro_da_rotina(agora=agora):
            return
        unidade, numero = espera["unidade"], espera["item"]
        ler_uso_de_todas(frescas=True)
    else:
        if AN.piloto.no_piloto("triagem"):
            for sigla in CM.unidades_coletadas():
                chave = ("_triagem_ate", sigla)
                if time.time() <= falhas.get(chave, 0):
                    continue
                with sei_unidades.usar(sigla):
                    pend = AN.contar_sem_analise()
                    if pend:
                        triagem_prioritaria(pend)
                        falhas[chave] = time.time() + 1800
                        return
        fila = [n for n in candidatos_minuciosa() if falhas.get(n, 0) < 2]
        if not fila:
            return
        unidade, numero = fila[0]
    with sei_unidades.usar(unidade):
        if espera and (unidade, numero) not in candidatos_minuciosa():
            gravar_rotina(espera_fundo_ia=None)
            return
        res = minuciosa_de_fundo(numero, origem)
    if isinstance(res, AN.EsperaIA):
        noite = f"noite {AN.data_da_noite(agora).isoformat()}" if AN.dentro_da_rotina(agora=agora) else ""
        nova = _estado_espera(res, noite, origem)
        if nova != espera:
            gravar_rotina(espera_fundo_ia=nova)
            if noite:
                N.evento("uso_noite_parada", **nova)
    elif res != "parado":
        if espera:
            gravar_rotina(espera_fundo_ia=None)
            if espera["noite"]:
                N.evento("uso_noite_parada", etapa="retomou", origem=origem, noite=espera["noite"],
                         unidade=unidade, item=numero)
        if res in ("erro", "pulado"):
            falhas[unidade, numero] = 2


def minuciosa_continua():
    """Análise profunda dos processos da caixa, um a um, sem ocupar a vaga das tarefas.
    Sem as travas do plano (dono, 26/11/2026): ignora pausa semanal, tetos da semana e da janela, previsão de consumo,
    reserva da manhã, rotina e outras tarefas. Só espera o limite real: o reinício já informado pelo Claude
    (bloqueado_ate) ou, se o Claude responder que o limite acabou, ROTINA_ESPERA_LIMITE_MIN antes de tentar de novo.
    A fila é recalculada a cada processo (nada é refeito). Para com ⏹️ ou quando não houver mais o que aprofundar."""
    if not MINUC_TRAVA.acquire(blocking=False):
        N.enviar("🔬 As análises aprofundadas em sequência já estão rodando.", chat=N.CHAT_ID)
        return
    try:
        return _minuciosa_continua()
    finally:
        MINUC_TRAVA.release()


def _minuciosa_continua():
    if N.KILL["ativo"]:
        N.enviar(Q.explicar_claude(-3, CM.TRAVADO), html=True, chat=N.CHAT_ID)
        return
    N.ATUAL.chat = N.CHAT_ID
    painel = N.Painel("Análises aprofundadas em sequência", "🔬")
    with FUNDO_ESTADO:
        MINUC.update(ativa=True, parar=False, feitos=0, falhas=0, atual="", situacao="", inicio=time.time(),
                     msg=None, painel=painel)
    gravar_execucao()
    N.evento("minuciosa_continua", etapa="inicio")
    falhas, vazias = {}, 0
    try:
        _painel_minuc()
        while not MINUC["parar"]:
            fila = [n for n in candidatos_minuciosa() if falhas.get(n, 0) < 2]
            MINUC["fila"] = len(fila)
            if not fila:
                break
            espera = ROTINA.get("espera_continua_ia") if AN.piloto.no_piloto("minuciosa") else None
            guardado = (espera["unidade"], espera["item"]) if espera else None
            if espera and guardado not in fila:
                gravar_rotina(espera_continua_ia=None)
                espera = None
            unidade, numero = candidato = guardado if espera else fila[0]
            if espera:
                segundos = (_hora_espera(espera) - datetime.now()).total_seconds()
                if segundos > 0:
                    MINUC["atual"] = numero
                    _esperar(segundos, f"Próxima tentativa em {Q.quando_tentar(espera['espera_ate'])}.")
                    continue
                ler_uso_de_todas(frescas=True)
            MINUC.update(atual=numero, situacao="")
            _painel_minuc()
            inicio_p = time.time()
            with sei_unidades.usar(unidade):
                res = minuciosa_de_fundo(numero, origem="continua")
            if isinstance(res, AN.EsperaIA):
                noite = f"noite {AN.data_da_noite().isoformat()}" if AN.dentro_da_rotina() else ""
                estado = _estado_espera(res, noite, "continua")
                if estado != espera:
                    gravar_rotina(espera_continua_ia=estado)
                    if noite:
                        N.evento("uso_noite_parada", **estado)
                _esperar(max(1, (_hora_espera(estado) - datetime.now()).total_seconds()),
                         f"Tarefa guardada. Próxima tentativa em {Q.quando_tentar(estado['espera_ate'])}.")
                continue
            if espera:
                gravar_rotina(espera_continua_ia=None)
                if espera["noite"] and AN.dentro_da_rotina() and res not in ("pulado", "parado"):
                    N.evento("uso_noite_parada", etapa="retomou", origem="continua", noite=espera["noite"],
                             unidade=unidade, item=numero)
            corte = AN.corte_de_memoria(inicio_p) if res in ("erro", "erro_vazio") and not MINUC["parar"] else None
            if corte and falhas.get(candidato, 0) > -AN.TENTATIVAS_MEMORIA:   # 2026-11-14.4: não é falha do processo
                falhas[candidato] = falhas.get(candidato, 0) - 1
                if not AN.aguardar_memoria(corte, nome=f"análise aprofundada de {numero}",
                                           parar=lambda: MINUC["parar"]):
                    break
                continue
            if res == "parado":
                MINUC["parar"] = True
                break
            if res == "ok":
                MINUC["feitos"] += 1
            elif res == "reservada" and not MINUC["parar"]:
                _esperar(300, f"⏳ {MINUC['situacao']}")
                continue
            elif res == "limite" and not MINUC["parar"]:
                MINUC["atual"] = ""
                if (not AN.piloto.no_piloto("minuciosa")
                        and CC.trocar_se_esgotada(previsto=Q.custo_previsto("minuciosa"), regra_manha=False, so_limite_real=True)):
                    continue                    # outra conta do Claude: segue na hora, sem esperar
                _esperar(N.ROTINA_ESPERA_LIMITE_MIN * 60, f"⏳ nenhuma conta de IA disponível; tento de novo em "
                                                        f"{N.ROTINA_ESPERA_LIMITE_MIN} min")
                continue
            elif res == "erro" and not MINUC["parar"]:
                MINUC["falhas"] += 1
                falhas[candidato] = 2                # M-20261107-4: falhou depois de trabalhar: fim da fila, sem repetir já
                vazias = 0
            elif res == "erro_vazio" and not MINUC["parar"]:
                vazias += 1                       # não conta contra o processo: o problema é do ambiente
                if vazias >= DISJUNTOR_FALHAS:
                    N.evento("minuciosa_continua", etapa="disjuntor", falhas=vazias)
                    N.enviar(f"⚠️ <b>Análises aprofundadas em sequência paradas</b>: {DISJUNTOR_FALHAS} tentativas seguidas sem resultado.\n"
                           f"Confira o registro e peça de novo com /profunda.\nÚltimo erro: <code>{N.h_(FUNDO.get('ultimo_erro', '')[:250])}</code>",
                           chat=N.CHAT_ID, html=True)
                    break
            elif res == "pulado":
                falhas[candidato] = 99
            if res in ("ok", "pulado"):
                vazias = 0
            MINUC["atual"] = ""
    except Exception as e:
        N.evento("erro", onde="minuciosa_continua", erro="falha_minuciosa")
        N.enviar(f"⚠️ As análises aprofundadas em sequência pararam por erro. Peça de novo com /profunda.\n{e}", chat=N.CHAT_ID)
    finally:
        with FUNDO_ESTADO:
            MINUC.update(ativa=False, atual="", situacao="")
        if ROTINA.get("espera_continua_ia"):
            gravar_rotina(espera_continua_ia=None)
        gravar_execucao()
        try:
            _painel_minuc(final=True)
        finally:
            MINUC.pop("painel", None)
            N.PAINEIS.pop(painel.id, None)
        N.evento("minuciosa_continua", etapa="fim", feitos=MINUC["feitos"], falhas=MINUC["falhas"])
        N.enviar(f"🔬 Análises aprofundadas em sequência {'paradas' if MINUC['parar'] else 'concluídas'}: "
               f"{N.plural(MINUC['feitos'], 'processo analisado', 'processos analisados')}"
               + (f", {MINUC['falhas']} com erro" if MINUC["falhas"] else "") + ".",
               chat=N.CHAT_ID, botoes={"inline_keyboard": [[N.b("📥 Caixa", "go:caixa"), N.b("🏠 Início", "aj:inicio")]]})


def interromper_minuciosa(painel=None):
    with FUNDO_ESTADO:
        if not MINUC["ativa"] or (painel is not None and MINUC.get("painel") is not painel):
            return False
        MINUC["parar"] = True
        if FUNDO.get("origem") == "continua" and (tarefa := FUNDO.get("tarefa_gemini")):
            FUNDO["parado"] = True
            tarefa.interromper(signal.SIGKILL)
        if proc := MINUC.get("proc"):
            FUNDO["parado"] = True
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        return True


def parar_minuciosa():
    if interromper_minuciosa():
        N.enviar("🛑 Parando as análises aprofundadas em sequência. O que já foi feito fica salvo.")
    else:
        N.enviar("ℹ️ As análises aprofundadas em sequência não estão rodando; nada a parar.")


# 2026-12-04.11 (dono): a profunda avulsa tem seu próprio processo e o pedido vale só para ele.
def interromper_fundo(inicio=None, *, local=False):
    with FUNDO_ESTADO:
        if not FUNDO["atual"] or (inicio is not None and FUNDO.get("inicio") != inicio):
            return False
        FUNDO["parado"], FUNDO["parada_local"] = True, local
        if tarefa := FUNDO.get("tarefa_gemini"):
            tarefa.interromper(signal.SIGKILL, local=local)
        if proc := FUNDO.get("proc"):
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        return True


def dias_sem_andamento(reg):
    datas = []
    for a in reg.get("andamentos", []):
        try:
            datas.append(datetime.strptime(str(a.get("data", ""))[:10], "%d/%m/%Y"))
        except ValueError:
            pass
    return (datetime.now() - max(datas)).days if datas else 9999


# 2026-10-24.6: processo com análise profunda que recebe documento de projeto novo (reapresentação com planta,
# memorial, memória de cálculo…) volta à fila de profundas. A incremental mantém a etiqueta "minuciosa", mas é feita
# no nível da completa: sem isto, a conferência técnica ficava a da versão antiga e a fila não pegava o processo.
def arq_profundas():   # dígitos -> {"em", "ids"}: documentos da última profunda
    return sei_unidades.raiz() / "estado" / "_profundas.json"
PROFUNDAS_TRAVA = threading.Lock()
DOC_LEGIVEL = ("pdf_processo", "html", "pdf", "digitalizado")
DOC_PROJETO = re.compile(r"memorial|mem[óo]ria\s+de\s+c[áa]lculo|planilha|estudo|sondagem|ensaio|laudo|"
                         r"relat[óo]rio|projeto", re.I)
DOC_NAO_PROJETO = re.compile(r"nota\s+fiscal|fatura|medi[çc][ãa]o|boletim|cronograma|or[çc]amento|"
                             r"composi[çc][ãa]o|\bART\b|\bRRT\b", re.I)


def doc_de_projeto(d):
    """Desenho (planta, perfil, prancha, DWG) ou documento técnico de projeto (memorial, memória de cálculo,
    planilha, estudo, sondagem, ensaio, laudo, relatório), já legível. Nota fiscal, medição, orçamento e ART não."""
    if d.get("tipo") not in DOC_LEGIVEL:
        return False
    nome = d.get("nome", "")
    return d.get("categoria") == "desenho" or (d.get("categoria") == "tecnico" and bool(DOC_PROJETO.search(nome))
                                              and not DOC_NAO_PROJETO.search(nome))


def _documentos_da_pasta(pasta):
    """(dados.json, ids dos documentos) da coleta."""
    try:
        reg = json.loads((pasta / "dados.json").read_text(encoding="utf-8"))
    except Exception:
        return None, []
    return reg, [d["id"] for d in reg.get("documentos", []) if d.get("id")]


def pastas_recentes():
    """{dígitos: pasta da coleta mais recente} de todos os processos coletados, numa passada só pelos dias da caixa.
    2026-10-24.6: achar_pasta processo a processo custava ~5 s de CPU a cada montagem da fila de profundas."""
    ultima = {}
    for dia in sorted((sei_unidades.raiz() / "caixa").glob("????-??-??")):
        for p in dia.iterdir():
            if p.is_dir() and (p / "dados.json").exists():
                ultima[so_digitos(p.name)] = p
    return ultima


def _gravar_profundas(dados):
    N._gravar_json_atomico(arq_profundas(), dados)


def ler_profundas():
    """Registro das profundas. Na primeira vez (ou se o arquivo se perder), parte das profundas que já existem na
    caixa, com os documentos de agora: reapresentações anteriores ao registro não voltam à fila."""
    with PROFUNDAS_TRAVA:
        try:
            return json.loads(arq_profundas().read_text(encoding="utf-8"))
        except Exception:
            pass
        dados, r = {}, N.modulo_resumo()
        ultima = pastas_recentes()                   # a profunda grava na coleta mais recente do processo
        for pasta in r.pastas_da_caixa():
            pasta = ultima.get(so_digitos(pasta.name), pasta)
            a = r.ler_json(pasta / "analise.json") if (pasta / "analise.json").exists() else {}
            if r.profundidade_de(a) != "minuciosa":
                continue
            reg, ids = _documentos_da_pasta(pasta)
            if reg:
                dados[so_digitos(reg.get("numero", "") or pasta.name)] = {"em": str(a.get("analisado_em", "")),
                                                                          "ids": ids}
        arq_profundas().parent.mkdir(parents=True, exist_ok=True)
        _gravar_profundas(dados)
        return dados


def registrar_profunda(pasta):
    """Guarda os documentos que o processo tinha quando a profunda terminou (para saber depois o que é novo)."""
    reg, ids = _documentos_da_pasta(pasta)
    if not reg:
        return
    dados = ler_profundas()                          # cria o registro inicial, se ainda não existe
    with PROFUNDAS_TRAVA:
        try:
            dados = json.loads(arq_profundas().read_text(encoding="utf-8"))
        except Exception:
            pass
        dados[so_digitos(reg.get("numero", "") or pasta.name)] = {"em": datetime.now().strftime("%Y-%m-%d %H:%M"),
                                                                  "ids": ids}
        _gravar_profundas(dados)
    inter = AN.ler_interrompidas()                      # profunda concluída: deixa de estar "interrompida pelo teto"
    numero = reg.get("numero", "") or pasta.name
    if inter.pop(so_digitos(numero), None) is not None:
        N._gravar_json_atomico(AN.arq_interrompidas(), inter)


def projeto_novo(reg, profundas):
    """Documentos de projeto (doc_de_projeto) que entraram no processo depois da última profunda dele."""
    vista = profundas.get(so_digitos(reg.get("numero", "")))
    if not vista:
        return []
    ja = set(vista.get("ids") or [])
    return [d for d in reg.get("documentos", []) if d.get("id") and d["id"] not in ja and doc_de_projeto(d)]


def correcoes_pendentes():
    """Dígitos dos processos cuja correcao.json (na pasta mais recente que a tem) é mais nova que o analise.json:
    a correção do servidor ainda não entrou na análise (2026-10-24.4). As cópias entre dias guardam as datas."""
    ultimas = {}
    for c in sorted((sei_unidades.raiz() / "caixa").glob("????-??-??/*/correcao.json")):
        ultimas[c.parent.name] = c                     # em ordem de dia: fica a mais recente
    pendentes = set()
    for nome, c in ultimas.items():
        a = c.parent / "analise.json"
        try:
            if not a.exists() or c.stat().st_mtime > a.stat().st_mtime:
                pendentes.add(so_digitos(nome))
        except OSError:
            continue
    return pendentes


def candidatos_minuciosa():
    """Fila automática na ordem das caixas, com a unidade de cada processo."""
    fila = []
    for sigla in CM.unidades_coletadas():
        with sei_unidades.usar(sigla):
            fila.extend((sigla, numero) for numero in _candidatos_da_unidade())
    return fila


# 2026-12-09 (dono): elegibilidade pela natureza do trabalho, independente do modelo.
CLASSES_PROFUNDA_AUTO = (
    "Análise/aprovação de projeto", "Vistoria / laudo técnico",
    "Diligência de órgão de controle", "Aditivo / reprogramação contratual",
    "Orçamento: elaboração a partir de projeto", "Orçamento: análise/aprovação",
    "Orçamento: atualização de data-base / revisão",
    "TR / ETP / ECO / Projeto Básico / instrução de licitação",
    "Elaboração de estudo, projeto ou termo de referência",
)


def _candidatos_da_unidade():
    """Processos da caixa com análise que ainda pode melhorar, do mais urgente ao menos.
    Na frente, os que têm correção do servidor ainda fora da análise; logo atrás, os que receberam documento de
    projeto depois da última profunda (projeto_novo). Os dois voltam mesmo que já tenham profunda.
    Depois, primeiro os que andaram há pouco (até 30 dias, depois até 90; os parados por último), porque quase toda
    a caixa é "alta" pela regra dos 15 dias na unidade; ciência/arquivamento e fora da competência vão para o fim.
    Dentro de cada grupo: prioridade alta, confiança baixa, triagem, há mais tempo na unidade.
    Lido na hora (nada é refeito)."""
    r = N.modulo_resumo()
    lista = []
    corrigidos = correcoes_pendentes()
    profundas = ler_profundas()
    interrompidas = AN.ler_interrompidas()
    recentes = pastas_recentes()
    for pasta in r.pastas_da_caixa():
        try:
            a = json.loads((pasta / "analise.json").read_text(encoding="utf-8")) if (pasta / "analise.json").exists() else {}
            reg = json.loads((pasta / "dados.json").read_text(encoding="utf-8"))
        except Exception:
            continue
        corrigida = so_digitos(reg.get("numero", "")) in corrigidos
        recente = recentes.get(so_digitos(reg.get("numero", "")))
        reg_recente, ids = _documentos_da_pasta(recente or pasta)
        estado = estado_minuciosa(reg.get("numero", ""), recente or pasta, ids)
        if estado == "esgotada":
            continue
        reapresentado = r.profundidade_de(a) == "minuciosa" and bool(projeto_novo(reg_recente or reg, profundas))
        volta = corrigida or reapresentado or bool(estado)
        if so_digitos(reg.get("numero", "")) in interrompidas and not volta:
            continue                              # M-20261107-5: passou do teto; só com pedido manual
        if not a or (r.profundidade_de(a) == "minuciosa" and not volta) or reg.get("em_caixa") is False:
            continue
        if not volta and a.get("classificacao") and a["classificacao"] not in CLASSES_PROFUNDA_AUTO:
            continue                              # 2026-11-09: a profunda automática só onde a profundidade vale
        if recente and recente != pasta:                  # pode ser mais nova que a do estado/: confere a análise dela
            a2 = r.ler_json(recente / "analise.json") if (recente / "analise.json").exists() else {}
            if r.profundidade_de(a2) == "minuciosa" and not volta:
                continue
        prio = r.ORDEM_PRIORIDADE.get(r.prioridade_de(a, reg), 3)
        conf = str(a.get("confianca", "")).lower()
        conf_n = 0 if conf.startswith("baixa") else (1 if conf.startswith("m") else 2)
        prof = 0 if r.profundidade_de(a) == "triagem" else 1
        dias = int(reg["dias_na_unidade"]) if str(reg.get("dias_na_unidade", "")).isdigit() else 0
        parado = dias_sem_andamento(reg)
        faixa = 0 if parado <= 30 else 1 if parado <= 90 else 2
        cls = str(a.get("classificacao", ""))
        fim_da_fila = int("Ciência" in cls or "Não é competência" in cls
                          or str(a.get("competencia_gerest", "")).lower().startswith("não"))
        lista.append((0 if corrigida else 1 if reapresentado else 2, fim_da_fila, faixa, prio, conf_n, prof, -dias,
                      reg["numero"]))
    lista.sort()
    # Sem duas análises do mesmo processo ao mesmo tempo (a contínua roda junto com a rotina e as tarefas).
    em_curso = {FUNDO["chave"], N.tarefa.chave_analise, N.analise_da_fila.chave_analise}
    return [x[-1] for x in lista if _chave_processo(x[-1]) not in em_curso]


def aprofundar_ate_o_fim(painel):
    """Rotina: análises profundas, uma a uma, enquanto a cota de fundo (teto do dia, virada ou reta final) e o
    plano permitirem, até ROTINA_FIM. A fila é relida a cada processo; limite do plano encerra a etapa."""
    feitos, tentados, motivo = 0, set(), ""
    primeira_espera, recusas_seguidas = None, 0
    total = len(candidatos_minuciosa())
    while True:
        if N.tarefa.parar or not AN.dentro_da_rotina(margem_min=5):
            motivo = "fim do horário da rotina"
            break
        if not FP.ceder(N.tarefa, lambda: N.KILL["ativo"] or not AN.dentro_da_rotina(margem_min=5)):
            # 2026-12-04.21 (dono): registra por que a etapa parou antes de retomar a fila.
            motivo = "rotina interrompida" if N.tarefa.parar or N.KILL["ativo"] else "fim do horário da rotina"
            break
        usar_piloto = AN.piloto.no_piloto("minuciosa")
        virada, j = False, None
        if not usar_piloto:
            fundo_ativo = ADM.conta_ativa()
            CC.rever_noite()                          # 2026-11-26.11: outra conta passou à frente no plano da noite?
            Q.plano_atualizado(15)
            pode_f, motivo = Q.fundo_permite()
            if not pode_f and CC.trocar_se_esgotada(previsto=Q.custo_previsto("minuciosa")):
                pode_f, motivo = Q.fundo_permite()   # outra conta do Claude com folga (troca automática)
            virada = False
            if not pode_f and not AN.gemini_no_rodizio():
                virada, motivo_v = Q.virada_permite()   # janela de 5 h acabando com sobra: aproveita antes do reinício
                if not virada:
                    ADM.observar("fundo_permite", "fundo", False, "claude", motivo,
                                 escopo="claude", fundo_ativo=fundo_ativo)
                    break
                motivo = motivo_v
            j = Q.janela_atual()
            pode, motivo = CC.permite_com_troca(previsto=Q.custo_previsto("minuciosa"))
            if not pode and not AN.gemini_no_rodizio():
                ADM.observar("fundo_permite", "fundo", False, "claude", motivo,
                             escopo="claude", fundo_ativo=fundo_ativo)
                break
        fila = [n for n in candidatos_minuciosa() if n not in tentados]
        if not fila:
            motivo = "não há mais processos para a análise aprofundada"
            break
        unidade, numero = candidato = priorizar_item_ia(fila, "profundas", lambda n: n[1])[0]
        if not usar_piloto:
            ADM.observar("fundo_permite", "fundo", True, "claude" if pode else None, motivo,
                         escopo="claude", fundo_ativo=fundo_ativo)
        tentados.add(candidato)
        with sei_unidades.usar(unidade):
            painel.atualizar(None, etapa=f"Análise aprofundada: {numero} ({feitos + 1}ª desta noite)…",
                             detalhe=f"até as {N.ROTINA_FIM} · {len(fila)} na fila", forcar=True)
            inicio = time.time()
            with trava_processo(numero):
                if N.tarefa.consumir_parada_local():
                    continue
                if N.tarefa.parar or not AN.dentro_da_rotina(margem_min=5):
                    motivo = "fim do horário da rotina"
                    break
                if numero not in _candidatos_da_unidade():
                    continue
                tarefa = N.tarefa.nome
                AN.PROFUNDA_AUTO.ativa = True
                try:
                    ok, erro = AN.analisar_processo_agora(numero, painel, comando="analisar-minucioso.md",
                                                          processo_travado=True)
                    corte = (None if ok or isinstance(erro, AN.EsperaIA) or erro == "parcial" or N.tarefa.parar
                             else AN.corte_de_memoria(inicio))
                    if corte and AN.aguardar_memoria(corte, painel, f"análise aprofundada de {numero}"):
                        ok, erro = AN.analisar_processo_agora(numero, painel, comando="analisar-minucioso.md",
                                                              processo_travado=True)
                finally:
                    AN.PROFUNDA_AUTO.ativa = False
                    N.tarefa.nome = tarefa
            if isinstance(erro, AN.EsperaIA):
                erro.etapa = "profundas"
                adiar_fila_sem_ia(erro, "profundas")
                primeira_espera = primeira_espera or erro
                recusas_seguidas += 1
                if recusas_seguidas >= AN.FILA_RECUSAS_SEGUIDAS:
                    primeira_espera.progresso_profundas = feitos, total
                    raise primeira_espera
                continue
            recusas_seguidas = 0
            if N.tarefa.consumir_parada_local():
                continue
            resultado = "ok" if ok else "parcial" if erro == "parcial" else "erro"
            N.evento("rotina", etapa="minuciosa", processo=numero, ok=ok, resultado=resultado,
                     segundos=round(time.time() - inicio))
            if resultado == "parcial":
                pasta = AN.pasta_do_processo(numero)
                _, ids = _documentos_da_pasta(pasta) if pasta else (None, [])
                if pasta and estado_minuciosa(numero, pasta, ids) == "continuar":
                    tentados.discard(candidato)
                continue
            if not ok and "budget" in (erro or "").lower():
                AN.marcar_interrompida(numero)
            if ok:
                feitos += 1
                Q.contar_fundo()
                if virada and j:
                    Q.contar_virada(j[1])
                continue
            t = (erro or "").lower()
            if not usar_piloto and (Q.limite_do_plano(erro) or "não chamado" in t or "cota_reservada" in t):
                motivo = "limite do plano" if Q.limite_do_plano(erro) else "cota reservada"
                break                                 # limite ou folga da manhã: para aqui (o laço de fundo continua depois)
    N.evento("rotina", etapa="minuciosas_fim", feitos=feitos, motivo=motivo[:160])
    return feitos, total


def ocupar_na_rotina(nome):
    """Rotina da noite: espera a vaga ficar livre e a ocupa de verdade. Antes escrevia tarefa.nome por cima de quem
    estivesse: a rotina e o pedido de um usuário rodavam juntos e o fim de um soltava a vaga do outro.
    Devolve False se a rotina foi encerrada, se o robô foi travado ou se a janela da noite acabou esperando."""
    avisou = False
    while ROTINA.get("em_curso") and not N.KILL["ativo"]:
        if (ROTINA.get("retomando_ia") and N.tarefa.dono is threading.current_thread()) or N.tarefa.ocupar(nome):
            return True
        if not AN.dentro_da_rotina(margem_min=5):     # a noite acabou esperando: encerra a rotina, sem atropelar ninguém
            N.evento("rotina", etapa="vaga_nao_liberou", tarefa=N.tarefa.nome, queria=nome)
            N.enviar(f"🌙 A rotina da noite terminou sem a etapa \"{nome}\": estava fazendo outra tarefa "
                   f"({N.tarefa.nome}) até o fim do horário. O que faltou fica para a próxima noite.", chat=N.CHAT_ID)
            gravar_rotina(em_curso=False, etapa="fim")
            return False
        if not avisou:
            avisou = True
            N.evento("rotina", etapa="esperando_vaga", tarefa=N.tarefa.nome, queria=nome)
        time.sleep(2)
    return False


def rotina_noturna():
    """Erro no meio deixava ROTINA["em_curso"] ligado até reiniciar: travava a conferência de 2 em 2 h, a
    recuperação da manhã, as análises de fundo e o Pergunte de quem não é administrador (agy r4 A5)."""
    N.ATUAL.rotina = True                         # 2026-12-03.1: só a thread da rotina para no teto semanal (rodar_claude)
    try:
        _rotina_noturna()
    except Exception as e:
        N.evento("erro", onde="rotina_noturna", erro=repr(e)[:300])
        if ROTINA.get("em_curso"):
            gravar_rotina(em_curso=False, etapa="interrompida", parou_em=ROTINA.get("etapa", "varredura"))
        N.enviar("⚠️ A rotina desta noite parou por um erro e foi encerrada. A recuperação da manhã cuida do que "
                 f"faltou.\n<code>{N.h_(repr(e))[:200]}</code>", html=True, chat=N.CHAT_ID)
    finally:
        N.ATUAL.rotina = False


def _rotina_noturna():
    """Na ROTINA_HORA, começa pela completa e pela análise das caixas em ordem."""
    if N.KILL["ativo"]:
        return
    if ROTINA.get("em_curso"):
        N.evento("rotina", etapa="duplicada_recusada", em=ROTINA.get("etapa", ""), tarefa=N.tarefa.nome)
        N.enviar(f"🌙 A rotina desta noite já está em andamento (etapa {ETAPAS_ROTINA.get(ROTINA.get('etapa'), '?')}"
               + (f", tarefa: {N.tarefa.nome}" if N.tarefa.nome else "") + "). Não comecei outra.", chat=N.CHAT_ID)
        return
    agora_r = datetime.now()
    gravar_rotina(em_curso=True, etapa="varredura", recuperacao_em_curso="", espera_ia=None, repescar=[],
                  caixas_feitas=[], revisoes_por_caixa={}, revisoes_validas=0, revisoes_alertas=0,
                  ultima=f"noite {AN.data_da_noite(agora_r).isoformat()}",
                  inicio=agora_r.isoformat(timespec="seconds"))
    ler_uso_de_todas()  # 2026-12-06.8 (dono): as medições já ficam nos eventos.
    N.ATUAL.chat = N.CHAT_ID
    N.evento("rotina", etapa="inicio", resumo_por_conta=True)
    if AN.piloto.ligado():
        limites = ["<b>Limites automáticos das contas de IA agora</b>"]
        cfg = catalogo.ler_piloto()
        for conta, leitura in cotas.leituras(agora_r).items():
            if not catalogo.conta_ligada(cfg, conta) or not cotas._leitura_valida(leitura):
                continue
            tetos = cotas.tetos({**leitura, "conta": conta}, agora_r, noite=cotas.noite(agora_r), interativo=False)
            limites.append(f"• {N.esc(CC.nome(conta))} · 5 h {tetos['janela']:.0%} · semana {tetos['semana']:.1%}")
        texto_limites = ("\n".join(limites) + "\nConfiro a cota antes de cada tarefa. Se precisar esperar, guardo a etapa para retomar.\n"
                         "Processos sem análise têm prioridade.")
    else:
        c_r = Q.ler_cota()
        teto_r = Q.teto_semana(agora_r, c_r)
        regra_semana = ("<b>Reta final da semana:</b> o limite semanal restante pode ser usado até o reinício."
                        if Q.na_reta_final(agora_r, c_r) else
                        f"As análises aprofundadas param quando o uso semanal chegar a {teto_r:.0%}."
                        if teto_r is not None else "As análises aprofundadas seguem o teto semanal previsto para o dia.")
        texto_limites = "<b>Limite de uso do Claude</b>\n"
        if not Q.na_reta_final(agora_r, c_r):
            texto_limites += (f"• Às {N.COTA_LIVRE_AS}, a reserva do expediente é de {N.COTA_LIVRE_FRACAO:.0%} "
                              "do limite de 5 h.\n")
        texto_limites += f"• Processos sem análise têm prioridade.\n• {regra_semana}"
    N.enviar(f"🌙 <b>Rotina da noite iniciada</b>\n\n🕒 {agora_r:%d/%m} às {agora_r:%H:%M}\n🏁 Término previsto às {N.ROTINA_FIM}\n\n"
           "<b>Etapas</b>\n\n"
           "1. Varredura completa na ordem DIRPPO → GEREST → GERCON → GERAAM, uma caixa por vez.\n"
           "2. Enquanto a próxima caixa é lida, análise da caixa já varrida, uma por vez. Inclui novidades, pendentes do dia e processos sem análise.\n"
           "3. Conferência dos processos que saíram da caixa\n"
           "4. Análises aprofundadas\n"
           "5. Conferência dos pontos levantados no Pensar junto\n"
           "6. Autodiagnóstico e limpeza de arquivos (resultado no resumo final)\n\n"
           + texto_limites, html=True)
    varrer_na_rotina()


def analisar_caixas_na_rotina(*, noite_completa=None, preparar=None):
    """Analisa as caixas em ordem e aguarda a fila antes de continuar a rotina."""
    if not ROTINA.get("em_curso") or N.KILL["ativo"]:
        return
    gravar_rotina(etapa="varredura" if noite_completa is not None else "analise")
    ROTINA["analisando_caixas"] = True
    try:
        terminou = CM.rotina_outras_unidades(completa=noite_completa is not None, noite=noite_completa,
                                            preparar=preparar, seguir_sem_sei=True)
        if isinstance(terminou, AN.EsperaIA):
            seguir_sem_ia(terminou)
            rotina_continuar(da_fila=True)
        elif terminou:
            rotina_continuar(da_fila=True)
        elif ROTINA.get("em_curso"):
            gravar_rotina(em_curso=False, etapa="interrompida", parou_em=ROTINA["etapa"], espera_ia=None)
    finally:
        ROTINA.pop("analisando_caixas", None)


TRAVA_VARREDURA_NOTURNA = threading.Lock()


def varrer_na_rotina():
    """Aguarda varreduras em curso e retoma a completa a partir do estado de cada caixa."""
    if not TRAVA_VARREDURA_NOTURNA.acquire(blocking=False):
        return
    try:
        if not ROTINA.get("em_curso") or N.KILL["ativo"]:
            return
        gravar_rotina(etapa="varredura")
        avisou = False
        while CM.varredura_rodando() or N.tarefa.ocupada():
            if not ROTINA.get("em_curso") or N.KILL["ativo"]:
                return
            if not AN.dentro_da_rotina(margem_min=5):
                gravar_rotina(em_curso=False, etapa="interrompida", parou_em="varredura")
                return
            if not avisou:
                N.evento("rotina", etapa="espera_outra_execucao", tarefa=N.tarefa.nome)
                N.enviar("⏳ Há outra varredura ou tarefa em andamento. A rotina da noite espera ela terminar e continua.",
                         chat=N.CHAT_ID)
                avisou = True
            time.sleep(60)
        if not ROTINA.get("em_curso") or N.KILL["ativo"]:
            return
        inicio = datetime.fromisoformat(ROTINA["inicio"]) if ROTINA.get("inicio") else None
        analisar_caixas_na_rotina(noite_completa=AN.data_da_noite(inicio), preparar=preparar_sei_da_noite)
    except Exception as e:
        N.evento("erro", onde="varrer_na_rotina", erro=repr(e)[:300])
        if ROTINA.get("em_curso"):
            gravar_rotina(em_curso=False, etapa="interrompida", parou_em=ROTINA.get("etapa", "varredura"))
        raise
    finally:
        TRAVA_VARREDURA_NOTURNA.release()


def preparar_sei_da_noite():
    """Prepara a sessão dentro da vaga da rotina, respeitando a parada entre as tentativas."""
    for tentativa in range(N.ROTINA_SEI_TENTATIVAS):
        if N.tarefa.parar or N.KILL["ativo"]:
            return False
        codigo = sei_pronto_para_rotina(vaga_reservada=True)
        if codigo == 0:
            return True
        if tentativa + 1 == N.ROTINA_SEI_TENTATIVAS or not AN.dentro_da_rotina(margem_min=120):
            break
        # 12/12 (dono): outra execução ocupa o Chrome por pouco tempo.
        if tentativa == 0 and codigo != 6:
            N.enviar("⚠️ Rotina da noite: o SEI não está acessível agora. Tento de novo em 10 min.")
        for _ in range(120 if codigo == 6 else 600):
            if N.tarefa.parar or N.KILL["ativo"]:
                return False
            time.sleep(1)
    if codigo == 6:
        N.enviar("⚠️ Rotina da noite: o navegador do SEI ficou ocupado. Sigo com a análise do que já foi lido.")
        return False
    N.enviar("⚠️ Rotina da noite: o SEI não está acessível. Sigo com a análise do que já foi lido.",
             botoes={"inline_keyboard": [[N.b("🔑 Abrir o navegador", "go:chrome"), N.b("🔑 Entrar SEI", "go:entrar")]]})
    return False


def sei_pronto_para_rotina(codigo=None, *, vaga_reservada=False):
    """Confere a sessão; com o Chrome fechado, abre; com a sessão caída, entra. Devolve o código da conferência."""
    codigo = N.verificar_sessao() if codigo is None else codigo
    if vaga_reservada and (N.tarefa.parar or N.KILL["ativo"]):
        return codigo
    if codigo == 4:
        if SC.reabrir_chrome_fechado(vaga_reservada=vaga_reservada) and not (vaga_reservada and N.tarefa.parar):
            codigo = N.verificar_sessao()
    elif codigo == 5 and (N.BASE / "abrir_chrome_sei.sh").exists() \
            and not (codigo == 5 and FUNDO.get("proc")):          # Chrome fechado ou travado: abre (não sob a profunda)
        import os
        try:
            subprocess.run(["bash", str(N.BASE / "abrir_chrome_sei.sh")], capture_output=True, timeout=90,
                           env={**os.environ, "DISPLAY": os.environ.get("DISPLAY", ":0")})
        except Exception as e:
            print(f"(abrir o navegador na rotina: {e})")
        time.sleep(10)
        codigo = N.verificar_sessao()
    if codigo in (2, 3) and SC.tem_credencial() and not (vaga_reservada and N.tarefa.parar):
        SC.entrar_no_sei(avisar=False, vaga_reservada=vaga_reservada)
        codigo = N.verificar_sessao()
    N.evento("rotina", etapa="sei", codigo=codigo)
    return codigo


def manutencao_da_rotina():
    """2026-10-23.2: fim da rotina → 🩺 autodiagnóstico e 🧹 limpeza (sei_manutencao.py), em texto para o resumo.
    Nunca derruba o resumo: qualquer erro vira uma linha de aviso."""
    if N.tarefa_interrompida():
        return ""
    try:
        import importlib, sei_manutencao
        M = N._recarregar(sei_manutencao)
        limpeza = M.limpar()
        M.registrar_limpeza(limpeza)
        PJ.limpar_antigos()
        if N.tarefa_interrompida():
            return ""
        codigo = N.verificar_sessao()
        desde = None
        try:
            desde = datetime.fromisoformat(ROTINA.get("inicio") or "")
        except ValueError:
            pass
        itens = M.diagnosticar(sessao_codigo=codigo, sessao_texto=re.sub(r"\s*[✅❌⚠️⏳]+", "", N.DESCR_SESSAO.get(codigo, str(codigo))),
                               desde=desde, claude_ok=bool(AN.achar_claude()))
        N.evento("manutencao", alertas=sum(1 for ok, _ in itens if not ok), liberados=limpeza["bytes"], limpeza_detalhada=True,
               apagados=sum(n for n, _ in limpeza["categorias"].values()), erros=len(limpeza["erros"]))
        tabelas = "" if N.tarefa_interrompida() else G.atualizar_tabelas_precos()
        return "\n\n" + M.texto(itens, limpeza) + tabelas
    except Exception as e:
        N.evento("manutencao", erro=repr(e)[:200])
        return f"\n\n⚠️ O autodiagnóstico não rodou; tento de novo na próxima noite. {N.h_(repr(e))[:200]}"


def arq_completa():
    return sei_unidades.raiz() / "estado" / "_completa_noite.json"


def _estado_da_completa(dia):
    try:
        registro = json.loads(arq_completa().read_text(encoding="utf-8"))
        if registro.get("dia") == dia.isoformat():
            return registro
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def completa_registrada(dia):
    registro = _estado_da_completa(dia)
    return registro.get("codigo", 0) if registro else None


def novidades_da_completa_enviadas(dia):
    registro = _estado_da_completa(dia)
    return bool(registro.get("novidades_enviadas") or registro.get("notificada"))


def completa_notificada(dia):
    return bool(_estado_da_completa(dia).get("notificada"))


def data_dados_da_completa(dia):
    return _estado_da_completa(dia).get("dia_dados") or dia.isoformat()


def marcar_completa(dia, *, codigo=0, notificada=False, novidades_enviadas=False, dia_dados=None):
    N._gravar_json_atomico(arq_completa(), {"dia": dia.isoformat(), "codigo": codigo, "notificada": notificada,
                                          "novidades_enviadas": novidades_enviadas or notificada,
                                          "dia_dados": dia_dados or dia.isoformat(),
                                          "em": datetime.now().isoformat(timespec="minutes")})


def ler_uso_de_todas(*, frescas=False):
    """05/12 (dono): todas as contas lidas como as do Claude: Gemini e Codex na hora; Claude se a leitura envelheceu."""
    if "unittest" in sys.modules:                # os testes nunca chamam as contas de verdade (como N.evento)
        return
    claude = (lambda: CC.atualizar_leituras(todas=True)) if frescas else CC.atualizar_leituras
    for ler in (lambda: CC.atualizar_gemini(todas=True), claude):
        try:
            ler()
        except Exception as e:
            N.evento("erro", onde="ler_uso_de_todas", erro=repr(e)[:200])


def eventos_da_noite(inicio, fim, arq=None, *, anteriores=None):
    if not inicio:
        return []
    eventos, ultimos = [], {}
    try:
        with (arq or (N.PASTA_LOGS / "eventos.jsonl")).open(encoding="utf-8") as arquivo:
            for linha in arquivo:
                try:
                    evento = json.loads(linha)
                    em = evento["t"]
                    if CC._hora(em) is None:
                        continue
                    if inicio <= em < fim and UN.relevante(evento):
                        eventos.append(evento)
                    elif anteriores is not None and em < inicio:
                        if UN.troca(evento):
                            ultimos["troca", ""] = evento
                        elif UN.leitura(evento) and evento.get("conta"):
                            ultimos["uso", evento["conta"]] = evento
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
    except FileNotFoundError:
        pass
    if anteriores is not None:
        anteriores.extend(sorted(ultimos.values(), key=lambda e: e["t"]))
    return eventos


TIPOS_RESUMO_NOITE = {"triagem": "Triagem", "completa": "Análise completa",
                      "aprofundada": "Análise aprofundada", "continuação": "Continuação"}


def _partes_resumo_noite(blocos):
    # 2026-12-06.8 (dono): empacota seções inteiras até 3.500 caracteres.
    from jasei.formato_relatorios import LIMITE

    texto = N.ENTRE_ITENS.join(blocos)
    if len(texto) <= LIMITE:
        return [texto]
    partes = N.partes_html(texto, limite=LIMITE)
    if partes:
        return partes
    # Blocos de manutenção podem ter texto externo maior do que uma mensagem.
    return [parte for bloco in blocos for parte in (
        [bloco] if len(bloco) <= LIMITE else
        [N.esc(t) for t in N.partes_do_telegram(N.sem_tags(bloco), 680)])]


def montar_resumo_noite(inicio, fim, eventos, registro, uso_inicio, *, saidas, problemas, fila,
                        calibrar="", manutencao="", janela=None, anteriores=(), sistema=()):
    eventos_rotina = [e for e in eventos if e["t"] >= inicio]
    analises = [e for e in eventos_rotina if e.get("tipo") == "analise_noite" and e.get("processo")]
    if not analises:  # rotina iniciada antes da atualização
        analises = [{**e, "analise": "aprofundada"} for e in eventos_rotina
                    if e.get("tipo") == "rotina" and e.get("etapa") == "minuciosa" and e.get("processo")]
    totais = Counter(e.get("analise") for e in analises)
    resultados = Counter(e.get("resultado") for e in analises)
    instrumentada = any(e.get("tipo") == "rotina" and e.get("etapa") == "inicio" and e.get("resumo_por_conta")
                        for e in eventos_rotina)
    cab = [f"🌙 <b>Resumo da rotina da noite</b>\n🕒 {fim:%d/%m às %H:%M}", "",
           f"🧠 Análises registradas: {len(analises)}" if analises or instrumentada else "🧠 Análises registradas: não lido"]
    cab.extend(f"• {rotulo}: {totais[tipo]}" for tipo, rotulo in TIPOS_RESUMO_NOITE.items() if totais[tipo])
    if analises:
        cab += [f"• Concluídas: {resultados['ok']}", f"• Parciais: {resultados['parcial']}",
                f"• Com erro: {resultados['erro']}"]
    cab += ["", f"📤 Saídas conferidas: {saidas}", f"⚠️ Com ponto de atenção: {problemas}",
            f"⏳ Na fila para as próximas noites: {fila}"]
    ultima_espera = next((e for e in reversed(eventos_rotina) if e.get("tipo") == "uso_noite_parada"
                          and e.get("espera_ate") and e.get("etapa")
                          and e["etapa"] not in ("continua", "fundo")), None)
    if ultima_espera:
        etapa = ultima_espera["etapa"]
        etapa = ETAPAS_ROTINA.get(etapa, etapa)
        cab += ["", f"⏳ Última espera registrada em {N.esc(etapa)} às {ultima_espera['t'][11:16]}.",
                f"Motivo: {N.esc(ultima_espera.get('motivo', ''))}"]
        if previsao := ultima_espera.get("previsao_virada", ultima_espera["espera_ate"]):
            cab.append(f"Previsão de virada: {Q.quando_tentar(previsao)}.")
        cab.append(f"Próxima tentativa registrada: {Q.quando_tentar(ultima_espera['espera_ate'])}.")
    # 2026-12-06.8 (dono): os processos já aparecem no relatório diário.
    comeco = janela or CC._hora(inicio) or fim
    contas = UN.blocos(comeco, fim, eventos, registro, uso_inicio, anteriores=anteriores)
    rodape = [bloco.strip() for bloco in (calibrar, manutencao) if bloco.strip()]
    return _partes_resumo_noite(["\n".join(cab), *contas, *rodape, *sistema])


def rotina_continuar(pular_saidas=False, *, da_fila=False, pular_profundas=False):
    """Depois da varredura e da análise da caixa: verifica as saídas e faz análises profundas até ROTINA_FIM.
    Se o limite do plano do Claude acabar, rodar_claude espera e tenta de novo de 10 em 10 minutos.
    pular_saidas: retomada depois de reiniciar já na etapa das profundas."""
    if not ROTINA["em_curso"] or (ROTINA.get("analisando_caixas") and not da_fila):
        return
    N.ATUAL.chat = N.CHAT_ID
    if not ocupar_na_rotina("rotina da noite"):   # antes: esperava 10 min e tomava a vaga mesmo ocupada
        return
    N.tarefa.grupo = "rotina"
    if not ROTINA.get("em_curso") or N.KILL["ativo"]:
        N.tarefa.liberar()
        return
    rev = ROTINA.get("revisoes_validas") or 0
    problemas = ROTINA.get("revisoes_alertas") or 0
    minuc, total = 0, 0
    noite = ROTINA.get("ultima", "")
    pular_saidas = pular_saidas or ROTINA.get("saidas_feitas") == noite
    prazo_anterior = N.tarefa.prazo_claude
    retomar_saidas = AN.piloto.no_piloto("revisao")
    if not retomar_saidas:
        rev = problemas = 0
    if retomar_saidas or any(AN.piloto.no_piloto(t) for t in ("minuciosa", "conferencia")):
        N.tarefa.prazo_claude = AN.fim_da_noite().timestamp()
    try:
        if not pular_saidas:
            gravar_rotina(etapa="saidas")
            N.evento("rotina", etapa="saidas")
            revisoes = dict(ROTINA.get("revisoes_por_caixa") or {}) if retomar_saidas else {}
            for sigla in CM.unidades_coletadas():
                if N.tarefa_interrompida() or not AN.dentro_da_rotina(5):
                    break
                ja_feitas = revisoes.get(sigla, 0)
                limite = N.ROTINA_REVISOES_SAIDA
                if ja_feitas is None or (limite and ja_feitas >= limite):
                    continue
                with sei_unidades.usar(sigla):
                    painel = N.Painel(f"Rotina da noite · saídas · {sigla}", "📤")
                    N.tarefa.painel = painel
                    feitas, alertas, interrompida = AN.revisar_saidas(
                        max(0, limite - ja_feitas), painel=painel, na_rotina=True)
                rev += feitas
                problemas += len(alertas)
                local = N.tarefa.consumir_parada_local()
                if retomar_saidas:
                    revisoes[sigla] = ja_feitas + feitas if interrompida or local else None
                    gravar_rotina(revisoes_por_caixa=revisoes, revisoes_validas=rev, revisoes_alertas=problemas)
                if local:
                    continue
                if isinstance(interrompida, AN.EsperaIA):
                    seguir_sem_ia(interrompida)
                    break
                # 2026-12-09 (dono): uma revisão com erro encerra as saídas; a rotina pode seguir.
                if interrompida:
                    break
            if not N.tarefa_interrompida():
                gravar_rotina(saidas_feitas=noite)
        if N.tarefa_interrompida() or not ROTINA.get("em_curso"):
            return
        if not pular_profundas:
            painel = N.Painel("Rotina da noite · análises aprofundadas", "🔬")
            N.tarefa.painel = painel
            gravar_rotina(etapa="profundas")
            N.evento("rotina", etapa="minuciosas")
            aviso = ""
            try:
                minuc, total = aprofundar_ate_o_fim(painel)
            except AN.EsperaIA as espera:
                seguir_sem_ia(espera)
                minuc, total = getattr(espera, "progresso_profundas", (0, 0))
                aviso = " A análise dos processos restantes fica para a repescagem ou para as próximas noites."
            parada_local = N.tarefa.consumir_parada_local()
            if parada_local or N.tarefa_interrompida() or not ROTINA.get("em_curso"):
                if painel.msg or parada_local:
                    painel.concluir("Análises aprofundadas interrompidas.", "🛑")
                if not parada_local:
                    return
            else:
                painel.concluir(f"{N.plural(minuc, 'análise aprofundada feita', 'análises aprofundadas feitas')}; "
                                f"{max(total - minuc, 0)} na fila para as próximas noites.{aviso}")
        if not N.tarefa_interrompida() and ROTINA.get("em_curso"):   # revisor: não pula o fim da rotina
            if AN.piloto.no_piloto("conferencia"):
                gravar_rotina(etapa="pontos")
            PZ.conferir_pontos_da_noite()
        _repescar_sem_ia()
        if N.tarefa_interrompida() or not ROTINA.get("em_curso"):
            return
        N.evento("rotina", etapa="fim", saidas=rev, profundas=minuc, fila=total)
        calibrar = ""
        try:
            c = Q.ler_cota()
            ini = Q.inicio_da_semana(None, c)
            leu = ini and any(l.get("em", "") >= ini.isoformat() for l in c.get("leituras_semana", [])
                              if l.get("em", "") >= (datetime.now() - timedelta(days=1)).isoformat())
            if (not AN.piloto.no_piloto("minuciosa") and "teto" in Q.fundo_permite()[1]
                    and Q.tamanho_semana(c)[1] != "medido" and not leu):
                calibrar = ("\n\n⚠️ Controle anterior do Claude: o uso semanal é <b>estimado</b> e atingiu o teto previsto. "
                            "Para corrigir a medida, abra 🧠 Modo anterior (Administração) "
                            "ou envie a leitura de claude.ai → Configurações → Uso, por exemplo "
                            "<code>/cota semana 40%</code>.")
        except Exception:
            pass
        if N.tarefa_interrompida() or not ROTINA.get("em_curso"):
            return
        fim = datetime.now()
        inicio = ROTINA.get("inicio", "")
        manutencao = manutencao_da_rotina()
        if N.tarefa_interrompida() or not ROTINA.get("em_curso"):
            return
        resumo = dict(saidas=rev, problemas=problemas, fila=max(total - minuc, 0),
                      calibrar=calibrar, manutencao=manutencao)
        # 2026-12-06.7 (dono): aguarda o corte para reunir a rotina e o trabalho posterior de fundo.
        noite = ROTINA.get("ultima", "").removeprefix("noite ")
        with USO_NOITE_TRAVA:
            N._gravar_json_atomico(_arq_uso_noite("resumo"),
                                  {"noite": noite, "inicio": inicio, "fim": fim.isoformat(), "resumo": resumo})
        if ROTINA.get("em_curso"):
            gravar_rotina(em_curso=False, etapa="fim", espera_ia=None)
    except AN.EsperaIA as espera:   # 12/12 (dono): não deveria chegar aqui; se chegar, encerra sem esperar
        seguir_sem_ia(espera)
        if ROTINA.get("em_curso"):
            gravar_rotina(em_curso=False, etapa="fim", espera_ia=None)
    except Exception as e:
        N.evento("erro", onde="rotina_continuar", erro=repr(e)[:300])
        raise
    finally:
        N.tarefa.prazo_claude = prazo_anterior
        if N.tarefa_interrompida():
            parar_rotina()
        N.tarefa.liberar()


def parar_rotina(*, inicio=None):
    if (ROTINA.get("em_curso") or ROTINA.get("espera_ia")) and (inicio is None or ROTINA.get("inicio", "") == inicio):
        gravar_rotina(em_curso=False, etapa="interrompida", parou_em=ROTINA.get("etapa", ""), espera_ia=None)
        if inicio is not None:
            for tarefa in (N.tarefa, N.analise_da_fila):
                tarefa.interromper(grupo="rotina")
        return True
    return False


def arq_conferencia_leve():   # {"feitas": ["AAAA-MM-DD HH:MM", ...]}
    return sei_unidades.raiz() / "estado" / "_conferencia_leve.json"


def conferencia_leve_relogio(agora):
    """Nos dias úteis, uma conferência leve em cada horário de CONFERENCIA_LEVE_HORARIOS. Robô ocupado (outra
    tarefa, varredura, rotina): tenta de novo a cada giro do relógio, até CONFERENCIA_LEVE_TOLERANCIA_MIN depois."""
    na_janela = [hm for hm in N.CONFERENCIA_LEVE_HORARIOS
                 if timedelta(0) <= agora - datetime.combine(agora.date(), N._hm(hm))
                 < timedelta(minutes=N.CONFERENCIA_LEVE_TOLERANCIA_MIN)]
    if not na_janela or ROTINA.get("em_curso") or N.tarefa.ocupada() or R.varredura_em_curso():
        return                                     # fora do horário (quase sempre): nada a ler
    try:
        feitas = json.loads(arq_conferencia_leve().read_text(encoding="utf-8")).get("feitas", [])
    except Exception:
        feitas = []
    pendentes = [hm for hm in na_janela if f"{agora.date().isoformat()} {hm}" not in feitas]
    if not pendentes:
        return
    try:
        if not R.modulo_relatorio().dia_util(agora.date()):
            return
    except Exception:
        if agora.weekday() >= 5:
            return
    marca = f"{agora.date().isoformat()} {pendentes[0]}"
    N._gravar_json_atomico(arq_conferencia_leve(), {"feitas": (feitas + [marca])[-20:]})
    prazo = datetime.combine(agora.date(), N._hm(pendentes[0])) + timedelta(minutes=N.CONFERENCIA_LEVE_TOLERANCIA_MIN)
    N.em_thread(conferencia_leve, pendentes[0], prazo=prazo)


def conferencia_leve(hm="", tentativa=1, *, prazo=None):
    """Lê só a lista da caixa no SEI (sei_caixa.py --leve) e compara com a da última conferência que olhou todos os
    processos. No SEI, o processo sobe na lista quando a unidade mexe nele (documento, assinatura, anexo, atribuição)
    ou quando chega. Coleta só os novos, os que subiram e os que saíram; os que precisam de análise vão para a rotina
    da noite (2026-10-30.1) e, se ainda não têm análise nenhuma, ganham na hora a triagem inicial (triagem_inicial,
    2026-11-12.4). A completa da madrugada (seg–sex) também só abre quem se mexeu na ordem (2026-11-26.13, dono)."""
    prazo = prazo or (datetime.now() + timedelta(minutes=N.CONFERENCIA_LEVE_TOLERANCIA_MIN))
    while not N.KILL["ativo"]:
        if datetime.now() >= prazo or ROTINA.get("em_curso"):
            N.evento("conferencia_leve", etapa="horario_perdido", horario=hm, tarefa=N.tarefa.nome)
            return
        if N.tarefa.ocupar("verificação de movimentações", chrome=True):
            break
        time.sleep(2)
    else:
        return
    try:
        for sigla in CM.unidades_coletadas():
            if not FP.ceder(N.tarefa, lambda: N.KILL["ativo"]):
                return
            with sei_unidades.usar(sigla):
                codigo = _conferencia_leve_unidade(sigla, hm, tentativa)
                if (codigo == 3 and tentativa == 1 and N.ENTRAR_SOZINHO
                        and not N.tarefa.parar and not N.KILL["ativo"] and SC.tem_credencial()):
                    if SC.entrar_no_sei(avisar=False, vaga_reservada=True):
                        codigo = _conferencia_leve_unidade(sigla, hm, tentativa=2)
                    elif not N.tarefa.parar and not N.KILL["ativo"]:
                        SC.avisar_erro_admin(3, [])
                if codigo not in (0, 7, 8) or N.tarefa.parar:
                    return
    finally:
        N.tarefa.chrome = False
        N.tarefa.liberar()


@FP.pesado("varredura rápida e planilha", botao="go:planilha_atualizar")
def planilha_atualizada():
    """11/12/2026 (dono): varredura rápida só da caixa ativa e, em seguida, a planilha com os dados novos."""
    if not N.tarefa.ocupar("verificação de movimentações", chrome=True):
        N.enviar("⚠️ Não consegui começar a varredura agora. Vou mandar a planilha com os dados da última leitura.")
        CM.gerar_e_enviar_planilha()
        return
    codigo = None
    try:
        sigla = sei_unidades.ativa()
        codigo = _conferencia_leve_unidade(sigla, "")
        if codigo == 3 and N.ENTRAR_SOZINHO and not N.tarefa.parar and SC.tem_credencial() \
                and SC.entrar_no_sei(avisar=False, vaga_reservada=True):
            codigo = _conferencia_leve_unidade(sigla, "", tentativa=2)
    finally:
        N.tarefa.chrome = False
        N.tarefa.liberar()
    if codigo not in (0, 7):
        N.enviar("⚠️ A varredura não terminou. A planilha vai com os dados da última leitura completa.")
    CM.gerar_e_enviar_planilha()


def _conferencia_leve_unidade(sigla, hm, tentativa=1):
    painel = N.Painel(f"Verificação de movimentações · {sigla}" + (f" · {hm}" if hm else ""), "🔄")
    info = {"leve": {}}

    def ao_ler(linha):
        if linha.startswith("LEVE: "):
            try:
                info["leve"] = json.loads(linha[6:])
            except Exception:
                return
            d = info["leve"]
            n = len(d.get("novos", [])) + len(d.get("subiram", [])) + len(d.get("sairam", []))
            painel.atualizar(0.1, etapa=(f"{N.plural(n, 'processo mudou', 'processos mudaram')} na caixa" if n
                                         else "Nada mudou na caixa"),
                             forcar=True)
            return
        m = re.match(r"\[(\d+)/(\d+)\]\s+(\S+)", linha)
        if m:
            i, n = int(m.group(1)), int(m.group(2))
            painel.atualizar(0.1 + 0.5 * (i - 1) / n, etapa=f"Etapa {i} de {n}: lendo o processo no SEI", detalhe=m.group(3))

    def fim(codigo, ultimas):
        # 12/12 (dono): só a conferência agendada traz horário.
        if codigo == 6 and hm:
            N.evento("conferencia_leve", unidade=sigla, codigo=codigo)
            info["codigo"] = codigo
            return
        if codigo == 7:
            info["codigo"] = codigo
            return
        tratar_resultado(codigo, ultimas)
        info["codigo"] = codigo

    def tratar_resultado(codigo, ultimas):
        d = info["leve"]
        novos, subiram, sairam = d.get("novos", []), d.get("subiram", []), d.get("sairam", [])
        if codigo == 3 and tentativa == 1 and N.ENTRAR_SOZINHO and not N.tarefa.parar and SC.tem_credencial():
            painel.concluir("O login no SEI tinha caído. Vou entrar de novo e repetir a verificação.", "🔑")
            return
        if codigo in (3, 4, 8):
            texto_erro, _ = SC.explicar_coleta(codigo, ultimas)
            painel.concluir(texto_erro + " A varredura completa da noite confere tudo.", "⚠️")
            SC.avisar_erro_admin(codigo, ultimas)
            return
        def fechar(texto, icone):
            painel.titulo = f"Verificação de movimentações concluída · {sigla}"
            painel.concluir(texto, icone)
        if codigo != 0:                            # Chrome ocupado ou erro: as outras caixas falhariam igual; ficam para a próxima
            painel.concluir((N.MSG_NAVEGADOR_OCUPADO if codigo == 6 else CM.MSG_LISTA_INCOMPLETA if CM.lista_incompleta(ultimas)
                             else f"A verificação terminou com erro (código {codigo}).")
                            + " Fica para a próxima verificação ou para a varredura da noite.",
                            "⏳" if codigo == 6 else "⚠️")
            N.evento("conferencia_leve", unidade=sigla, codigo=codigo)
            return
        if not (novos or subiram or sairam):
            fechar("Guardei a ordem atual da caixa: a próxima verificação compara com ela."
                   if not d.get("referencia") else "Nada mudou na caixa desde a última verificação.", "✅")
            N.evento("conferencia_leve", unidade=sigla, codigo=0, novos=0, subiram=0, sairam=0)
            return
        # 2026-10-30.1: o que precisa de análise vai para a rotina da noite.
        analisar = [n for n in novos + subiram if AN.precisa_analisar(n)] if N.ANALISE_ATIVA else []
        triagem, triados = [], []
        if analisar:
            AN.guardar_para_a_noite(analisar)
            if N.TRIAGEM_NA_LEVE and not N.tarefa.parar:                    # 2026-11-12.4: quem chegou sem análise ganha a triagem inicial já
                painel.atualizar(0.7, etapa="🧠 Triagem inicial do que chegou", forcar=True,
                                 detalhe="primeira leitura, sem decidir · usa o limite das contas de IA")
                N.tarefa.nome = "triagem inicial"   # o Chrome fica reservado para a próxima caixa
                try:
                    triagem, triados = AN.triagem_inicial(analisar, painel)
                except Exception as e:
                    N.evento("erro", onde="triagem_inicial", erro=repr(e)[:300])
                if N.ANALISE_ECONOMICA and triados:
                    # 2026-12-08 (dono): a análise econômica roda assim que o robô ficar livre.
                    try:
                        AN.agendar_economica(triados)
                    except Exception as e:
                        N.evento("analise_economica", etapa="agendar", erro=repr(e)[:300])
        if N.tarefa_interrompida():
            painel.concluir("Verificação interrompida. A leitura já feita ficou salva.", "🛑")
            return
        resumo = N.modulo_resumo()
        grupos = (("🆕 Entradas", novos), ("🔄 Mudaram de posição na caixa", subiram), ("📤 Saídas", sairam))
        linhas = [resumo.limitar_itens(f"<b>{titulo} ({len(itens)})</b>",
                                      [N.identificacao_processo(n) for n in itens], 1000,
                                      separador=resumo.ENTRE_ITENS)
                  for titulo, itens in grupos if itens]
        if triados:
            linhas.append("<i>Triagem pronta."
                          + (" Quando eu estiver livre, posso fazer a 🪙 análise econômica." if N.ANALISE_ECONOMICA else "")
                          + "</i>")
        elif triagem:
            linhas.extend(triagem)
        if analisar:
            linhas.append(f"🌙 {N.plural(len(analisar), 'processo vai', 'processos vão')} para a análise da rotina da noite.")
        if N.tarefa_interrompida():
            painel.concluir("Verificação interrompida. A leitura já feita ficou salva.", "🛑")
            return
        fechar("\n\n".join(linhas), "✅")
        try:
            if not N.tarefa_interrompida():
                AN.cartoes_da_leve(novos, triados)        # 2026-11-12.5: o cartão de quem chegou, logo depois do resumo
        except Exception as e:
            N.evento("erro", onde="cartoes_da_leve", erro=repr(e)[:300])
        N.evento("conferencia_leve", unidade=sigla, codigo=0, novos=len(novos), subiram=len(subiram), sairam=len(sairam),
               para_a_noite=len(analisar), triagem=len(triados))
        if not N.tarefa_interrompida():
            CM.gerar_planilha_silenciosa()

    N.rodar_em_segundo_plano("verificação de movimentações na caixa", [N.PY, "sei_caixa.py", "--leve", "--unidade", sigla],
                           fim, env=N.env_unidade(sigla), ao_ler=ao_ler, painel=painel, sincrono=True, vaga_reservada=True)
    return info.get("codigo")


def retomar_espera_relogio(agora):
    espera = ROTINA.get("espera_ia")
    if not espera_rotina_ativa(espera) or ROTINA.get("em_curso") or N.KILL["ativo"] or not N.ROTINA_ATIVA:
        return
    if N.tarefa.ocupada() or CM.varredura_rodando() or FP.tem_preferencia():
        return
    if espera["noite"] != f"noite {AN.data_da_noite(agora).isoformat()}" or not AN.dentro_da_rotina(agora=agora):
        return
    if agora >= _hora_espera(espera) and RETOMANDO_IA.acquire(blocking=False):
        try:
            N.em_thread(_retomar_espera_ia, espera)
        except BaseException:
            RETOMANDO_IA.release()
            raise


def _retomar_espera_ia(espera):
    try:
        ler_uso_de_todas(frescas=True)
        if (ROTINA.get("espera_ia") != espera or not espera_rotina_ativa(espera)
                or N.KILL["ativo"] or not AN.dentro_da_rotina()
                or not N.tarefa.ocupar("retomada da rotina da noite")):
            return
        N.ATUAL.chat, N.ATUAL.rotina = N.CHAT_ID, True
        etapa = espera["etapa_rotina"]
        ROTINA["retomando_ia"] = True
        gravar_rotina(em_curso=True, etapa=etapa)
        if etapa in ("varredura", "analise"):
            noite = date.fromisoformat(espera["noite"].removeprefix("noite "))
            analisar_caixas_na_rotina(noite_completa=noite if etapa == "varredura" else None,
                                      preparar=preparar_sei_da_noite if etapa == "varredura" else None)
        else:
            rotina_continuar(pular_saidas=etapa in ("profundas", "pontos"), pular_profundas=etapa == "pontos")
    except Exception as erro:
        N.evento("erro", onde="retomada da rotina", erro=repr(erro)[:300])
        if ROTINA.get("em_curso"):
            gravar_rotina(em_curso=False, etapa="interrompida", parou_em=ROTINA.get("etapa", ""), espera_ia=None)
    finally:
        if N.tarefa.dono is threading.current_thread():
            N.tarefa.liberar()
        if ROTINA.get("retomando_ia") and ROTINA.get("em_curso"):
            gravar_rotina(em_curso=False, etapa="interrompida", parou_em=ROTINA.get("etapa", ""))
        N.ATUAL.rotina = False
        ROTINA.pop("retomando_ia", None)
        RETOMANDO_IA.release()


def noturna_relogio(agora):
    noite = AN.data_da_noite(agora)
    marca = f"noite {noite.isoformat()}"
    if (not N.KILL["ativo"] and N.ROTINA_ATIVA and noite.weekday() in N.ROTINA_DIAS
            and N.noite_de_expediente(noite) and AN.dentro_da_rotina(margem_min=30)
            and ROTINA["ultima"] != marca and not ROTINA.get("em_curso") and not N.tarefa.ocupada()):
        gravar_rotina(ultima=marca)
        N.em_thread(rotina_noturna)


# 2026-12-06.7 (dono): o relógio fecha toda noite, inclusive sem rotina ou expediente.
USO_NOITE_TRAVA = threading.Lock()
USO_NOITE_RELOGIO_TRAVA = threading.Lock()


def _arq_uso_noite(sufixo):
    return N.BASE / "estado" / f"_uso_noite_{sufixo}.json"


def _ler_estado_uso_noite(sufixo):
    try:
        return json.loads(_arq_uso_noite(sufixo).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _entregar_uso(envio, arquivo):
    mensagens = envio.get("mensagens", [])
    for i in range(envio.get("proxima", 0), len(mensagens)):
        botoes = None
        if envio.get("rotina") and i == len(mensagens) - 1:
            botoes = {"inline_keyboard": [[N.b("📋 Novidades", "go:novidades"), N.b("🔎 Revisões", "go:revisoes")],
                                          [N.b("📋 Registro", "go:log"), N.b("📥 Caixa", "go:caixa")],
                                          [N.b("🏠 Início", "aj:inicio")]]}
        if not N.enviar(mensagens[i], chat=N.CHAT_ID, html=True, enriquecer=False, botoes=botoes):
            return False
        envio["proxima"] = i + 1
        if envio["proxima"] == len(mensagens):
            envio.update(mensagens=[], proxima=0)
        N._gravar_json_atomico(arquivo, envio)
    return True


def _fechar_uso(fim, *, semanal=False, noite_rotina=None):
    sufixo = "envio_semanal" if semanal else "envio"
    arquivo = _arq_uso_noite(sufixo)
    envio = _ler_estado_uso_noite(sufixo)
    if not _entregar_uso(envio, arquivo):
        return False
    periodo = fim.isoformat()
    if envio.get("periodo") == periodo:
        return True
    inicio = fim - timedelta(days=7 if semanal else 1)
    # 2026-12-06.8 (dono): inclui o sistema no mesmo envio e reutiliza a foto no semanal.
    fotos = RS.fotos_do_disco(N.BASE, AG.AREAS.parent, fim, semanal=semanal, logs=N.PASTA_LOGS)
    sistema = RS.blocos(inicio, fim, N.PASTA_LOGS, fotos)
    ja_entregue = not semanal and envio.get("noite") == inicio.date().isoformat() and not envio.get("periodo")
    anteriores = []
    eventos = [] if ja_entregue else eventos_da_noite(inicio.isoformat(), fim.isoformat(), anteriores=anteriores)
    pendente = _ler_estado_uso_noite("resumo") if not semanal else {}
    resumo = pendente.get("resumo") if not ja_entregue and pendente.get("noite") == noite_rotina else None
    registro = CC.ler() if eventos else {}
    if resumo is not None:
        mensagens = montar_resumo_noite(pendente["inicio"], fim, eventos, registro, {},
                                       janela=inicio, anteriores=anteriores, sistema=sistema, **resumo)
    else:
        blocos = UN.blocos(inicio, fim, eventos, registro, {}, anteriores=anteriores, semanal=semanal)
        mensagens = _partes_resumo_noite([*blocos, *sistema])
    envio = dict(periodo=periodo, noite=inicio.date().isoformat(), mensagens=mensagens,
                 proxima=0, rotina=resumo is not None)
    N._gravar_json_atomico(arquivo, envio)
    return _entregar_uso(envio, arquivo)


def uso_noite_relogio(agora):
    # 2026-12-06.8 (dono): corte de 24 h. O semanal usa o mesmo corte e sai na segunda às 08:00.
    corte = N._hm(N.ROTINA_FIM)
    fim = datetime.combine(agora.date(), corte)
    if agora < fim:
        fim -= timedelta(days=1)
    hora = N._hm(N.ROTINA_HORA)
    noite = (fim.date() - timedelta(days=hora > corte)).isoformat()
    with USO_NOITE_TRAVA:
        if ROTINA.get("em_curso") and ROTINA.get("ultima") == f"noite {noite}":
            return
        if not _fechar_uso(fim, noite_rotina=noite):
            return
        if agora.weekday() == 0 and fim.date() == agora.date() and agora.time() >= N._hm("08:00"):
            _fechar_uso(fim, semanal=True)


def _disparar_uso_noite(agora):
    if not USO_NOITE_RELOGIO_TRAVA.acquire(blocking=False):
        return

    def rodar():
        try:
            uso_noite_relogio(agora)
        except Exception as e:
            N.evento("erro", onde="uso_noite_relogio", erro=repr(e)[:200])
        finally:
            USO_NOITE_RELOGIO_TRAVA.release()

    try:
        N.em_thread(rodar)
    except BaseException:
        USO_NOITE_RELOGIO_TRAVA.release()
        raise


LEITURA_USO_TRAVA = threading.Lock()
_ultima_leitura_uso = None


def proxima_leitura_uso(agora):
    # 2026-12-09 (dono): usa a próxima rodada do relógio, com a cadência padrão sem leitura anterior.
    intervalo = timedelta(minutes=N.LEITURA_USO_MIN or 30)
    return max(agora, _ultima_leitura_uso + intervalo) if _ultima_leitura_uso and N.LEITURA_USO_MIN else agora + intervalo


def leitura_uso_relogio(agora):
    """2026-12-08 (dono): lê o uso em intervalos fixos, com uma rodada por vez."""
    global _ultima_leitura_uso
    intervalo = N.LEITURA_USO_MIN
    if intervalo <= 0 or N.KILL["ativo"] or not LEITURA_USO_TRAVA.acquire(blocking=False):
        return
    if _ultima_leitura_uso is not None and agora - _ultima_leitura_uso < timedelta(minutes=intervalo):
        LEITURA_USO_TRAVA.release()
        return

    def rodar():
        try:
            CC.atualizar_uso_periodico()
            from jasei.ia import descoberta
            descoberta.atualizar_inventario()       # 2026-12-08 (dono): os modelos de cada conta, pelo /model dela
        finally:
            LEITURA_USO_TRAVA.release()

    anterior, _ultima_leitura_uso = _ultima_leitura_uso, agora
    try:
        N.em_thread(rodar)
    except BaseException:
        _ultima_leitura_uso = anterior
        LEITURA_USO_TRAVA.release()
        raise


def economica_relogio(agora):
    """2026-12-08 (dono): de dia, chama um processo da próxima unidade com fila."""
    if (not N.ANALISE_ATIVA or not N.ANALISE_ECONOMICA or N.KILL["ativo"] or ROTINA.get("em_curso")
            or AN.dentro_da_rotina(agora=agora) or N.tarefa.ocupada() or R.varredura_em_curso()):
        return
    for sigla in sei_unidades.perfis():
        with sei_unidades.usar(sigla):
            if AN.ler_fila_economica():
                N.em_thread(AN.analise_economica_proxima)
                return


_ultimo_teste_ia = None


def teste_ia_relogio(agora):
    """2026-12-08 (dono): de 15 em 15 min, avisa o admin quando o período de teste de uma conta nova acaba."""
    global _ultimo_teste_ia
    if _ultimo_teste_ia is not None and agora - _ultimo_teste_ia < timedelta(minutes=15):
        return
    _ultimo_teste_ia = agora
    from jasei.ia import onboarding
    onboarding.verificar_testes(agora)


def relogio_da_rotina():
    """Thread que dispara a rotina no horário (uma vez por noite), a abertura opcional da janela do
    Claude e as verificações do acompanhamento processual."""
    def recuperacao(agora):
        if not N.KILL["ativo"] and not N.tarefa.ocupada() and not ROTINA.get("em_curso"):
            recuperar_noite(agora)

    def so_destravado(f):                     # 🛑 travado: sem janela nem acompanhamento no SEI
        def g(agora):
            if not N.KILL["ativo"]:
                f(agora)
        g.__name__ = f.__name__
        return g

    def sem_agora(f):
        def g(agora):
            f()
        g.__name__ = f.__name__
        return g

    _restaurar_esperas_ia(ler_interrupcao()[1])
    relogios = (_disparar_uso_noite, retomar_espera_relogio, noturna_relogio, recuperacao, so_destravado(CC.plano_noite_relogio), so_destravado(Q.abrir_janela_se_preciso),
                so_destravado(R.acomp_relogio), so_destravado(conferencia_leve_relogio),
                so_destravado(leitura_uso_relogio), so_destravado(economica_relogio), teste_ia_relogio,
                so_destravado(melhoria_relogio), so_destravado(E.portal_relogio), R.relatorio_relogio, R.relatorio_diario_relogio,
                MD.mensagem_do_dia_relogio, sem_agora(R.relacionados_relogio), sem_agora(R.afastamentos_relogio))
    while True:
        agora = datetime.now()
        for f in relogios:                    # uma falha não pula os relógios seguintes
            try:
                f(agora)
            except Exception as e:
                N.evento("erro", onde=getattr(f, "__name__", "relogio"), erro=repr(e)[:200])
        time.sleep(30)


RECUPERACAO = {"id": 0, "msg": None, "escolhido": False}


def noite_pendente(agora=None):
    """Noite anterior (com rotina prevista) que não chegou ao fim: o robô estava fora do ar no início da rotina e só voltou
    de manhã, ou caiu no meio e voltou depois do ROTINA_FIM. Devolve a data da noite ou None."""
    agora = agora or datetime.now()
    if not N.ROTINA_ATIVA or N.no_intervalo(N.ROTINA_HORA, N.ROTINA_FIM, agora) or agora.time() >= N._hm(N.RECUPERAR_ATE) \
            or AN.rotina_estendida(agora):
        return None
    noite = agora.date() - timedelta(days=1) if N._hm(N.ROTINA_HORA) > N._hm(N.ROTINA_FIM) else agora.date()
    if noite.weekday() not in N.ROTINA_DIAS or not N.noite_de_expediente(noite):   # feriado / ponto facultativo
        return None
    arq = N.BASE / "estado" / "_rotina.json"
    if not arq.exists():
        return None                              # instalação nova: nada a recuperar
    try:
        rot = json.loads(arq.read_text(encoding="utf-8"))
    except Exception:
        return None
    marca = f"noite {noite.isoformat()}"
    if rot.get("recuperacao_em_curso") == marca:
        return noite if RECUPERACAO.get("noite") != noite else None
    if rot.get("recuperada") == marca or (rot.get("ultima") == marca and rot.get("etapa") == "fim"):
        return None
    if rot.get("ultima") == marca and (rot.get("parou_em") or rot.get("etapa")) in ("saidas", "profundas", "pontos"):
        return None                              # varredura e análise feitas; as profundas seguem de dia, pela cota
    return noite


def recuperar_noite(agora=None):
    noite = noite_pendente(agora)
    if not noite:
        return
    marca = f"noite {noite.isoformat()}"
    try:
        rot = json.loads((N.BASE / "estado" / "_rotina.json").read_text(encoding="utf-8"))
    except Exception:
        rot = {}
    gravar_rotina(recuperada=marca, recuperacao_em_curso=rot.get("recuperacao_em_curso", ""),
                  ultima=rot.get("ultima", ROTINA.get("ultima", "")),
                  etapa=rot.get("etapa", ""), parou_em=rot.get("parou_em", ""))
    if rot.get("ultima") == marca:
        o_que = ("parou na etapa <b>" + ETAPAS_ROTINA.get(rot.get("parou_em") or rot.get("etapa"), "?") + "</b>")
    else:
        o_que = "não rodou (o Já SEI! estava fora do ar no horário)"
    N.evento("rotina", etapa="recuperacao", noite=noite.isoformat(), situacao=rot.get("parou_em") or rot.get("etapa") or "")
    N.ATUAL.chat = N.CHAT_ID
    RECUPERACAO.update(id=RECUPERACAO["id"] + 1, escolhido=False, noite=noite)
    rid = RECUPERACAO["id"]
    RECUPERACAO["msg"] = N.enviar(
        f"🌙 A rotina da noite de {noite:%d/%m} {o_que}.\n"
        "Quer rodar a varredura e a análise das novidades agora?\n"
        f"Sem resposta em {N.RETOMAR_AUTO_MIN} min, ficam para a rotina desta noite.",
        html=True, botoes={"inline_keyboard": [[N.b("🔄 Rodar agora", "rq:agora"), N.b("🌙 Só à noite", "rq:noite")]]})
    N.em_thread(_recuperar_automatico, rid)


def _recuperar_automatico(rid):
    time.sleep(N.RETOMAR_AUTO_MIN * 60)
    if RECUPERACAO["id"] == rid and not RECUPERACAO["escolhido"]:
        escolher_recuperacao("noite", automatico=True)   # 2026-10-30.1: de dia, nada automático


def escolher_recuperacao(opcao, automatico=False):
    if RECUPERACAO["escolhido"] or N.KILL["ativo"]:
        return
    RECUPERACAO["escolhido"] = True
    N.ATUAL.chat = N.CHAT_ID
    if RECUPERACAO.get("msg"):
        CM.trocar_botoes(RECUPERACAO["msg"], {"inline_keyboard": []})
    N.evento("rotina", etapa="recuperacao_escolha", opcao=opcao, automatico=automatico)
    if opcao == "noite":
        gravar_rotina(recuperacao_em_curso="")
        N.enviar("🌙 Combinado: a varredura fica para a rotina desta noite.")
        return
    noite = RECUPERACAO.get("noite")
    if noite is None:                           # botão enviado antes de o robô reiniciar
        _, rot = ler_interrupcao()
        try:
            noite = date.fromisoformat(rot.get("recuperada", "").removeprefix("noite "))
        except ValueError:
            N.enviar("Não há uma noite pendente para recuperar por este botão.")
            return
    parada = threading.Event()
    RECUPERACAO["parada"] = parada
    prazo = time.monotonic() + 60
    try:
        while not N.KILL["ativo"] and not parada.is_set():
            if time.monotonic() >= prazo or datetime.now().time() >= N._hm(N.RECUPERAR_ATE):
                N.evento("rotina", etapa="recuperacao_sem_vaga")
                return
            if not N.tarefa.ocupada() and not CM.varredura_rodando():
                break
            parada.wait(2)
        else:
            return
        if parada.is_set() or N.KILL["ativo"]:
            return
        N.enviar("🔄 Rodando a varredura e a análise das novidades da noite perdida.")
        gravar_rotina(recuperacao_em_curso=f"noite {noite.isoformat()}")
        gravar_execucao()
        CM.rotina_outras_unidades(completa=True, noite=noite, recuperacao_diurna=True,
                                prazo_espera=prazo, cancelada=parada)
    finally:
        RECUPERACAO.pop("parada", None)
        gravar_rotina(recuperacao_em_curso="")


def parar_recuperacao(*, esperada=None):
    parada = RECUPERACAO.get("parada")
    if esperada is not None and parada is not esperada:
        return False
    if parada is not None:
        parada.set()
        if esperada is not None:
            for tarefa in (N.tarefa, N.analise_da_fila):
                tarefa.interromper(grupo="recuperacao")
    if ROTINA.get("recuperacao_em_curso"):
        gravar_rotina(recuperacao_em_curso="")
    return parada is not None


ARQ_EXECUCAO = None                     # 2026-11-28.7: None = N.BASE/estado/_execucao.json lido na hora (teste que troca BASE não grava na produção)


def arq_execucao():
    return ARQ_EXECUCAO or N.BASE / "estado" / "_execucao.json"


def gravar_execucao():
    """Retrato do que o robô está fazendo (tarefa, rotina, profunda contínua), regravado a cada 20 s. Se o robô
    cair ou for reinstalado, o retrato que sobra diz o que foi interrompido."""
    try:
        arq = arq_execucao()
        arq.parent.mkdir(parents=True, exist_ok=True)
        N._gravar_json_atomico(arq, {
            "em": datetime.now().isoformat(timespec="seconds"), "tarefa": N.tarefa.nome,
            "tarefa_desde": datetime.fromtimestamp(N.tarefa.inicio).isoformat(timespec="minutes")
            if N.tarefa.nome and N.tarefa.inicio else "",
            "rotina": ROTINA.get("etapa", "") if ROTINA.get("em_curso") else "",
            "recuperacao": ROTINA.get("recuperacao_em_curso", ""),
            "continua": bool(MINUC.get("ativa")) and not MINUC.get("parar")})
    except Exception:
        pass


def laco_execucao():
    while True:
        gravar_execucao()
        time.sleep(20)


def ler_interrupcao():
    """No início do main, antes de o laço regravar: o que estava em andamento quando o robô parou."""
    try:
        ex = json.loads(arq_execucao().read_text(encoding="utf-8"))
    except Exception:
        ex = {}
    try:
        rot = json.loads((N.BASE / "estado" / "_rotina.json").read_text(encoding="utf-8"))
    except Exception:
        rot = {}
    return ex, rot


def _restaurar_esperas_ia(rot):
    # 2026-12-09 (dono): a restauração independe da notificação de início pelo Telegram.
    with ROTINA_TRAVA:
        if ROTINA.get("esperas_carregadas"):
            return
        ROTINA["esperas_carregadas"] = True
        for campo in ("saidas_feitas", "caixas_feitas", "revisoes_por_caixa", "revisoes_validas", "revisoes_alertas",
                      "espera_fundo_ia", "espera_continua_ia"):
            if campo in rot:
                ROTINA[campo] = rot[campo]
        campos_rotina = {}
        if espera := rot.get("espera_ia"):
            campos_rotina = dict(em_curso=False, ultima=rot.get("ultima", ""), etapa=rot.get("etapa", ""),
                                 parou_em=rot.get("parou_em", ""), inicio=rot.get("inicio", ""))
            ROTINA.update(espera_ia=espera, **campos_rotina)
        campos_espera = ("espera_ia", "espera_fundo_ia", "espera_continua_ia")
        if not any(rot.get(campo) for campo in campos_espera):
            return
        agora = datetime.now()
        de_noite = AN.dentro_da_rotina(agora=agora)
        noite = f"noite {AN.data_da_noite(agora).isoformat()}"
        alteradas = {}
        for campo in campos_espera:
            espera = rot.get(campo)
            if not espera:
                continue
            # A contínua também roda de dia: a espera dela é encurtada a qualquer hora e de qualquer noite.
            if campo != "espera_continua_ia" and (not de_noite or espera.get("noite") != noite):
                continue
            previsao = _hora_local(espera.get("previsao_virada", espera.get("espera_ate")))
            tentativa = prazo_da_espera(espera.get("espera_ate"), agora)
            if campo == "espera_fundo_ia":
                # Deixa tempo para o laço acordar antes do corte. A contínua também roda de dia.
                limite = AN.fim_da_noite(agora) - timedelta(seconds=30)
                if agora < limite:
                    tentativa = min(tentativa, limite)
            normalizada = {**espera, "previsao_virada": previsao.isoformat() if previsao else None,
                           "espera_ate": tentativa.isoformat()}
            if normalizada != espera:
                alteradas[campo] = normalizada
        if alteradas:
            if "espera_ia" in alteradas:
                gravar_rotina(**campos_rotina, **alteradas)
            else:
                # A decisão de retomar a execução interrompida usa o retrato salvo.
                ROTINA.update(alteradas)
                _gravar_estado_rotina({**rot, **alteradas})


def retomar_depois_de_reiniciar(ex, rot):
    """Robô religado: se a rotina noturna ou a profunda contínua foram interrompidas, avisa o administrador com
    um menu (continuar, recomeçar, pular etapa, encerrar). Sem resposta em RETOMAR_AUTO_MIN, continua sozinho."""
    N.ATUAL.chat = N.CHAT_ID
    if N.KILL["ativo"]:
        N.enviar(f"🔒 Continuo travado pelo 🛑 Parar TUDO (desde {N.KILL['desde'][11:16]}), então não retomo nada. "
               "Toque em 🔑 Liberar o Já SEI! para voltar a trabalhar.",
               botoes={"inline_keyboard": [[N.b("🔑 Liberar", "ks:liberar")]]})
        return
    agora = datetime.now()
    marca = f"noite {AN.data_da_noite(agora).isoformat()}"
    quando = ex.get("em", "")[11:16]
    parou = f" (parou às {quando})" if quando else ""
    recuperacao = rot.get("recuperacao_em_curso")
    tarefa_antes = "" if recuperacao and ex.get("recuperacao") == recuperacao else ex.get("tarefa", "")
    prefixo = re.match(r"^\[([^\]]+)\] ", tarefa_antes)
    unidade = prefixo[1] if prefixo and prefixo[1] in sei_unidades.perfis() else None
    ROTINA["ultima"] = rot.get("ultima", ROTINA.get("ultima", ""))
    _restaurar_esperas_ia(rot)
    if espera_rotina_ativa(rot.get("espera_ia")):
        return  # o relógio retoma a espera, inclusive nas saídas e nas profundas
    if rot.get("em_curso") and rot.get("etapa") in ETAPAS_ROTINA:
        etapa = rot["etapa"]
        if rot.get("ultima") == marca and AN.dentro_da_rotina(margem_min=5):
            ROTINA.update(em_curso=True, etapa=etapa, ultima=marca, inicio=rot.get("inicio", ""))
            RETOMADA.update(id=RETOMADA["id"] + 1, escolhido=False)
            rid = RETOMADA["id"]
            RETOMADA["msg"] = N.enviar(
                f"🔄 <b>O Já SEI! reiniciou no meio da rotina da noite</b>{parou}.\n"
                f"Etapa interrompida: <b>{ETAPAS_ROTINA[etapa]}</b>"
                + (f" · tarefa: {N.h_(tarefa_antes)}" if tarefa_antes else "") + ".\n\n"
                f"Como continuar? Sem resposta em {N.RETOMAR_AUTO_MIN} min, continuo de onde parou.",
                html=True, botoes={"inline_keyboard": botoes_retomada(etapa)})
            N.em_thread(retomada_automatica, rid, etapa)
            return
        gravar_rotina(em_curso=False, etapa="interrompida", parou_em=etapa)
        return                                  # fora do horário: a recuperação (relógio da rotina) cuida dela
    linhas = []
    if ex.get("continua"):
        linhas.append("🔬 As <b>análises aprofundadas em sequência</b> estavam ligadas.")
    if tarefa_antes:
        linhas.append(f"⏳ Estava em andamento: <b>{N.h_(tarefa_antes)}</b>"
                      + (f" (desde {ex['tarefa_desde'][11:16]})" if ex.get("tarefa_desde") else "") + ".")
    if not linhas:
        return
    bts = []
    if ex.get("continua"):
        bts.append(N.b("🔬 Retomar fila", "rz:continua"))
    if re.search(r"varredura", tarefa_antes, re.I):
        bts.append(N.b("🔄 Revarrer", "rz:varrer"))
    elif re.search(r"análise da caixa|triagem", tarefa_antes, re.I):
        bts.append(N.b("🧠 Continuar", "rz:analise_avulsa"))   # "rz:analise" é o da rotina (agy r4 A1)
    bts.append(N.b("✖️ Deixar assim", "rz:nada"))
    botoes = [bts[i:i + 2] for i in range(0, len(bts), 2)]
    RETOMADA.update(id=RETOMADA["id"] + 1, escolhido=False, unidade=unidade)
    rid = RETOMADA["id"]
    auto = ex.get("continua")              # 2026-11-28.7: o dono ligou a fila; retoma sozinha em qualquer horário
    RETOMADA["msg"] = N.enviar(
        f"🔄 <b>O Já SEI! reiniciou</b>{parou}.\n" + "\n".join(linhas) + (f"\n\nSem resposta em {N.RETOMAR_AUTO_MIN} min, retomo as análises aprofundadas em sequência." if auto else ""),
        html=True, botoes={"inline_keyboard": botoes})
    if auto:
        N.em_thread(retomada_automatica, rid, "continua")


def botoes_retomada(etapa):
    ordem = list(ETAPAS_ROTINA)
    if etapa != "pontos" and not AN.piloto.no_piloto("conferencia"):
        ordem.remove("pontos")
    curto = {"varredura": "varredura", "analise": "análise", "saidas": "saídas", "profundas": "aprofund.", "pontos": "pontos"}
    linhas = [[N.b("▶️ Continuar", f"rz:{etapa}"), N.b("🔄 Recomeçar", "rz:inicio")]]
    depois = [e for e in ordem[ordem.index(etapa) + 1:]]
    if depois:
        linhas.append([N.b(f"▶️ Ir: {curto.get(e, e)}", f"rz:{e}") for e in depois[:2]])
    linhas.append([N.b("🛑 Encerrar", "rz:encerrar")])
    return linhas


def retomada_automatica(rid, etapa):
    time.sleep(N.RETOMAR_AUTO_MIN * 60)
    if RETOMADA["id"] == rid and not RETOMADA["escolhido"]:
        N.evento("rotina", etapa="retomada_auto", ponto=etapa)
        escolher_retomada(etapa, automatico=True)


@FP.pesado("análise da caixa", admin=True)
def analisar_caixa_retomada():
    if N.tarefa.ocupar("análise da caixa"):
        N.em_thread(AN.analisar_caixa_em_lotes, _entregar_tarefa=True)


def escolher_retomada(opcao, automatico=False):
    """Botão rz: do menu de retomada (ou o tempo esgotado)."""
    if RETOMADA["escolhido"] or N.KILL["ativo"]:
        return
    RETOMADA["escolhido"] = True
    if automatico:
        N.ATUAL.chat = N.CHAT_ID
    if RETOMADA.get("msg"):
        CM.trocar_botoes(RETOMADA["msg"], {"inline_keyboard": []})
    quem = f"Sem resposta em {N.RETOMAR_AUTO_MIN} min: " if automatico else ""

    def frase(texto):                          # "Retomando…" ou "Sem resposta em 15 min: retomando…"
        return quem + texto if quem else texto[:1].upper() + texto[1:]
    N.evento("rotina", etapa="retomada", opcao=opcao, automatico=automatico)
    if opcao == "nada":
        N.enviar("✅ Combinado: deixei como está.")
        return
    if opcao == "continua":
        N.enviar("🔬 " + frase("retomando as análises aprofundadas em sequência."))
        N.em_thread(minuciosa_continua)
        return
    if opcao in ("varrer", "analise_avulsa"):
        with sei_unidades.usar(RETOMADA.get("unidade") or sei_unidades.ativa()):
            if opcao == "varrer":
                if automatico:
                    FP.rodar_automatico(CM.cmd_varrer, "/varrer completa")
                else:
                    CM.cmd_varrer("/varrer completa")
            elif automatico:
                FP.rodar_automatico(analisar_caixa_retomada)
            else:
                analisar_caixa_retomada()
        return
    if opcao == "encerrar":
        gravar_rotina(em_curso=False, etapa="fim")
        N.enviar("🛑 Rotina desta noite encerrada. A próxima começa no horário de sempre.")
        return
    if not AN.dentro_da_rotina(margem_min=5):
        gravar_rotina(em_curso=False, etapa="interrompida", parou_em=opcao)
        N.enviar(f"⏳ O horário da rotina ({N.ROTINA_HORA}–{N.ROTINA_FIM}) já acabou. A varredura e a análise das novidades "
               "rodam na recuperação de dia.")
        return
    if opcao == "inicio":
        gravar_rotina(em_curso=False)
        N.enviar("🔄 " + frase("recomeçando a rotina da noite do início."))
        N.em_thread(rotina_noturna)
        return
    gravar_rotina(em_curso=True, etapa=opcao)
    N.enviar("▶️ " + frase(f"retomando a rotina da noite em <b>{ETAPAS_ROTINA[opcao]}</b>."), html=True)
    if opcao == "varredura":
        N.em_thread(varrer_na_rotina)
    elif opcao == "analise":
        N.em_thread(analisar_caixas_na_rotina)
    else:
        opcoes = {"pular_profundas": True} if opcao == "pontos" else {}
        N.em_thread(rotina_continuar, pular_saidas=opcao in ("profundas", "pontos"), **opcoes)


def depois_da_tarefa(funcao, *args):
    """Espera a tarefa atual liberar (ex.: o fim de uma varredura) e então chama a função."""
    for _ in range(120):
        if not N.tarefa.ocupada():
            break
        time.sleep(1)
    time.sleep(2)
    funcao(*args)


NOME_ROBO = "Já SEI!"


# 2026-11-22.4: o que pode carregar texto digitado sai do dossiê; o resto fica legível para a 🧭
def _evento_para_dossie(e):
    if e.get("tipo") == "conta_claude":
        e.pop("antes", None)
        e.pop("agora", None)
    if e.get("tipo") == "lento" and e.get("acao") not in ("botão", "mensagem"):
        e["acao"] = "atendimento"
    if e.get("tipo") == "erro" and e.get("onde") in ("tratar botão", "tratar mensagem"):
        e["erro"] = "falha_atendimento"           # exceção do atendimento pode repetir a mensagem do usuário
    if (str(e.get("tipo", "")).startswith("minuciosa_")
            or (e.get("tipo") == "rotina" and e.get("etapa") in ("minuciosa", "minuciosas_fim"))):
        e.pop("erro", None)                           # registros históricos traziam saída livre
    if e.get("tipo") == "rotina" and e.get("etapa") == "minuciosas_fim":
        e.pop("motivo", None)
    if e.get("tipo") == "erro" and e.get("onde") in ("minuciosa_continua", "laco_fundo"):
        e["erro"] = "falha_minuciosa"
    return e


# Mensagens do robô (nucleo.py, sei_bot.py) e dos coletores que ele retransmite
# (sei_caixa.py, sei_preparar.py). Saídas livres de comandos de terminal ficam fora da lista.
_PREFIXOS_JOURNAL = (
    "(DWG: ", "(DWG de ", "(atalho ", "(não consegui gravar as regras do Claude em ", "(pasta da unidade ",
    "(pasta de consulta: ", "(pessoal ", "(exigências ", "(carimbo do modelo em ", "(carimbo da revisão ",
    "(carimbo de ", "(barreira: ", "(mapa da caixa: ", "(campos novos de ", "(pranchas a reabrir de ",
    "(desenhos: ", "(mais imagens de ", "(conferência dos cálculos de ", "(juntar a conferência ao analise.json de ",
    "(coleta de ", "(coleta da ", "(segurança) ", "(não consegui proteger ", "(barra de progresso: ",
    "(registro de atividade: ", "(não gravei o estado da rotina: ", "(abrir o navegador na rotina: ",
    "(desenho automático da justificativa ", "(desenho da justificativa ", "(PDF de ", "(pedidos anteriores na minuta: ",
    "(contagem da sugestão de resposta de ", "(lacunas de ", "(não consegui trocar os botões: ", "(kill switch: ",
    "(usuários) cadastro ilegível: ", "(aviso de uso do Claude: ", "(teclado fixo: ", "(resumo do Diário em arquivo: ",
    "(Diário para ", "(estado da leitura automática do Diário: ", "(Diário Oficial: ", "(relatório para ",
    "(não gravei o estado do relatório diário: ", "(relacionados: ", "(aviso de relacionados: ", "(afastamentos: ",
    "(pessoal → ", "(pessoal no início: ", "(não consegui trocar o nome do robô no Telegram: ",
    "(não voltei o SEI para a ", "(leitura da árvore simplificada: ", "(tela salva em ", "(OCR da imagem pelo PyMuPDF: ",
    "(leitura do anexo ", "(prévia das páginas: ", "(imagens de ", "(releitura da prancha ", "(OCR de ",
    "(não gravei a lista dos já lidos: ", "(PDF do SEI não veio: ", "(não converti para PDF: ",
    "(não gravei a ordem da caixa: ", "(não registrei a movimentação da caixa: ", "(nova tentativa) ",
    "Crie ", "edição adiada (", "falha ao enviar mensagem: ",
    "formatação recusada, enviando sem formatação: ", "não consegui editar a mensagem (",
    "Outro sei_bot.py já está rodando", "chat_id ainda não configurado:",
    "Telegram indisponível no início: ", "falha no Telegram: ",
    "não consegui registrar o menu de comandos: ",
    "ARQUIVO: ", "Aviso: não consegui definir a pasta de downloads", "CHROME_FECHADO: ",
    "Chrome fechado ou sem a porta 9222.", "Downloads do Chrome em: ", "FALHOU ",
    "GUARDADO ", "IMAGENS: ", "LIDO ", "CORTADAS: ", "OCUPADO: ", "SEM ACESSO: ",
    "SEM_SESSAO: ", "PARADO: ", "SEM CONEXÃO: ", "LISTA INCOMPLETA: ", "TEMPO: ",
    "Coleta concluída: ", "Conferência leve: ", "LEVE: ", "Unidade: ", "Sessão ativa: ",
    "Sessão caiu: ", "Sessão sem resposta: ", "Varredura completa: ", "Varredura rápida: ",
    "Retomando a varredura completa", "Sem limite de tamanho de anexo",
    "Não consegui identificar a unidade", "Não consegui trocar para ",
    "Faça login de novo e rode o mesmo comando", "A aba do SEI está na tela de login.",
    "Nenhuma aba do SEI aberta.", "Raiz do processo: ", "Árvore de ",
    "aviso: ", "erro: ", "erro ao ", "análise de outra unidade não aproveitada: ",
    "OCR de ", "OCR: ", "PDF dividido: ", "PDF do processo falhou ", "SEI perguntou: ",
    "'Gerar' clicado", "formulário do PDF aberto", "aba do SEI com ", "aba do SEI travada:",
    "conexão de volta após ", "histórico com ", "histórico: ", "já coletado antes",
    "já lido nesta varredura completa", "lendo o documento da saída: ", "motivo: ",
    "não consegui abrir aba nova: ", "não consegui ler a árvore do processo: ",
    "não consegui ler o documento da saída: ", "não se mexeu na ordem ", "não visualizado: ",
    "o SEI voltou a mostrar a tela normal", "sem conexão com o SEI", "sem mudanças desde o último PDF",
    "sem andamento, mas ", "sem andamento desde a última coleta: ", "Sem andamento desde a última coleta (",
    "Sem andamento novo;", "Primeira coleta; último andamento", "processo com restrição de acesso ",
    "tentando no navegador os ", "tentando o processo de novo", "travou; voltando ao Controle de Processos",
    "baixando: ", "não baixado: ", "ok: ", "⏱ ", "· ",
    "ETAPA: ", "o SEI avisou: ", "texto na seção editável ", "Parei: ", "Erro inesperado: ",
    "O navegador do SEI está fechado", "O login do Já SEI! não tem acesso à unidade",
)
_FORMAS_JOURNAL = re.compile(
    r"^(?:Traceback\b|  File \"|(?:\w+\.)*\w*(?:Error|Exception)\b"
    r"|\[profunda (?:continua|fundo|virada)\] \S+ · código=-?\d+ · ok=(?:True|False) · limite=(?:True|False) · \d+s$"
    r"|\s*\[(?:\d+/\d+|normal|CANCELADO|SIGILOSO|SEM ASSINATURA|ASSINADO, SEM ACESSO)\] "
    r"|\s+\.\.\. \d+ s\b|\s+processo .+?: leitura rápida no navegador"
    r"|\s+[^:]+: \d+ (?:páginas|processo\(s\))$"
    r"|\s*\d+ (?:processo\(s\) (?:para coletar|saíram da caixa|parado\(s\) reaproveitado\(s\))"
    r"|andamentos, \d+ documentos|documentos(?: seguidos sem acesso|\. Botão 'Gerar)"
    r"|documento\(s\) sem acesso já conhecidos|novo\(s\) andamento\(s\) desde))"
)


def _journal_para_dossie(journal):
    # O journal separava as linhas das respostas antigas da minuciosa.
    emissor = re.compile(r"^(?P<dia>\S+ +\d{1,2}) (?P<hora>\d{2}:\d{2}:\d{2}) (?P<origem>.+?\[\d+\]: )")
    antiga = re.compile(r"(\[profunda (?:continua|fundo|virada)\] [^:\s]+: )(.*)")
    evento_profunda = re.compile(r"\[profunda (?:continua|fundo|virada)\] [^:\s]+ · código=-?\d+"
                                r"(?: · ok=(?:True|False) · limite=(?:True|False) · \d+s)?")
    resposta_antiga = {}
    linhas = []
    for linha in journal.splitlines():
        prefixo_journal = emissor.match(linha)
        origem = prefixo_journal["origem"] if prefixo_journal else ""
        inicio = prefixo_journal.end() if prefixo_journal else 0
        msg = linha[inicio:]
        momento = None
        if prefixo_journal:
            h, m, s = map(int, prefixo_journal["hora"].split(":"))
            momento = (prefixo_journal["dia"], h * 3600 + m * 60 + s)
        if trecho := antiga.fullmatch(msg):
            resposta_antiga[origem] = momento
            linhas.append(linha[:inicio] + trecho[1] + "[saída omitida]")
            continue
        if origem in resposta_antiga:
            anterior = resposta_antiga[origem]
            mudou_hora = momento and anterior and (momento[0] != anterior[0] or momento[1] - anterior[1] > 60)
            if evento_profunda.fullmatch(msg) or mudou_hora:
                del resposta_antiga[origem]
            else:
                resposta_antiga[origem] = momento
                continue
        linha = re.sub(r"\d{8,10}:[A-Za-z0-9_-]{30,}", "[TOKEN]", linha)
        # 2026-11-22.5: só o detalhe descrito pelo botão entra no dossiê.
        prefixo, separador, acao = linha.partition("AÇÃO ")
        cabecalho, ponto, _ = acao.partition(" · ")
        nome, dois_pontos, tipo = cabecalho.rpartition(": ")
        if separador and ponto and dois_pontos and nome and tipo != "botão":
            linha = prefixo + separador + cabecalho + ponto + "[texto omitido]"
        # Respostas antigas do executor comum eram impressas sem prefixo. Para o Python,
        # exporte apenas mensagens com estrutura operacional reconhecível.
        operacional = (msg.lstrip().startswith(_PREFIXOS_JOURNAL) or _FORMAS_JOURNAL.match(msg)
                       or (msg.startswith("AÇÃO ") and ponto and dois_pontos and nome))
        if not operacional and re.search(r"(?:^|/| )python[\d.]*\[\d+\]: $", origem):
            continue
        linhas.append(linha)
    return "\n".join(linhas)


def gerar_log_estudo():
    """Pacote para estudar o funcionamento: resumo com estatísticas + log do serviço (72 h) + eventos.
    Sem token, sem senhas e sem o texto digitado pelos usuários."""
    import zipfile
    import statistics as st
    agora = datetime.now()
    limite = (agora - __import__("datetime").timedelta(days=7)).isoformat()
    ev = []
    for arq in (N.PASTA_LOGS / "eventos.jsonl",):
        if arq.exists():
            for l in arq.read_text(encoding="utf-8").splitlines():
                try:
                    e = json.loads(l)
                    t = datetime.fromisoformat(e["t"])
                    if t.isoformat() >= limite:
                        evento = _evento_para_dossie({**e, "t": t.isoformat(timespec="seconds")})
                        if isinstance(evento.get("ultimas"), list):
                            evento["ultimas"] = [_sanear_texto_dossie(l) if isinstance(l, str) else l
                                                 for l in evento["ultimas"]]
                        ev.append({k: _sanear_texto_dossie(v) if isinstance(v, str) else v
                                   for k, v in evento.items()})
                except Exception:
                    pass
    var = []
    if (N.PASTA_LOGS / "varreduras.jsonl").exists():
        var = [json.loads(l) for l in (N.PASTA_LOGS / "varreduras.jsonl").read_text(encoding="utf-8").splitlines()[-15:] if l.strip()]
    try:
        journal = subprocess.run(["journalctl", "--user", "-u", "sei-bot", "--since", "72 hours ago", "--no-pager",
                                  "--output=short"],
                                 capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        journal = "não consegui ler o journalctl"
    journal = _sanear_texto_dossie(_journal_para_dossie(journal))
    md = ["# Log para estudo — Já SEI!", "", f"Gerado em {agora:%d/%m/%Y %H:%M}. Versão "
          f"{(N.BASE / 'VERSAO.txt').read_text().strip() if (N.BASE / 'VERSAO.txt').exists() else '?'}.", "",
          "## Configuração", ""]
    for k in ("MANTER_SESSAO_MIN", "ENTRAR_SOZINHO", "ANALISE_ATIVA", "ANALISAR_APOS_VARREDURA", "LOTE_ANALISE",
              "TIMEOUT_ANALISE_MIN", "TIMEOUT_PROFUNDA_MIN", "ROTINA_ATIVA", "ROTINA_HORA", "ROTINA_FIM", "ROTINA_DIAS", "ROTINA_REVISOES_SAIDA",
              "ROTINA_ESPERA_LIMITE_MIN", "PROTEGER_COTA", "COTA_LIVRE_AS", "COTA_LIVRE_FRACAO", "JANELA_CLAUDE_H", "COTA_ABRIR_JANELA_AS",
              "CLAUDE_MODELO", "CLAUDE_MODELO_PROFUNDA", "INTERNET_NA_PROFUNDA", "RESET_SEMANAL", "TETO_ULTIMA_NOITE", "TETO_RETA", "RETA_FINAL_H",
              "TETO_JANELA_HUMANO", "TETO_JANELA_AUTO_NOITE", "TETO_JANELA_AUTO_DIA", "TETO_JANELA_AUTO_RETA_DIA",
              "RAMPA_INICIO", "RAMPA_FIM", "TETO_SEMANA_AUTO_CONTA",
              "VIRADA_MIN", "VIRADA_MAX", "VIRADA_SEM_MEDIDA", "FUNDO_DE_DIA",
              "ACOMP_ATIVO", "ACOMP_HORAS", "ACOMP_DIAS"):
        md.append(f"- {k} = {getattr(N, k, None)!r}")          # as constantes de configuração moram no núcleo
    try:
        c_ = Q.ler_cota()
        md += ["", "## Controle anterior do Claude", "", f"- {N.sem_tags(Q.linha_leitura_plano())}"] + [
            f"- {N.sem_tags(l)}" for l in Q.linhas_cota() if l.strip()]
        por_tipo = {}
        for u in c_.get("uso", []):
            if u[0] >= (agora - timedelta(days=7)).isoformat():
                por_tipo.setdefault(u[2], []).append(u[1])
        cap_ = Q.capacidade_janela(c_)
        for t_, v_ in sorted(por_tipo.items()):
            md.append(f"- consumo {t_}: {N.plural(len(v_), 'chamada')}, média {sum(v_) / len(v_):.3f}"
                      + (f" ({sum(v_) / len(v_) / cap_:.0%} de uma janela)" if cap_ else ""))
        md.append(f"- medidas da janela: {c_.get('obs_janela', [])} · da semana: {c_.get('obs_semana', [])} · "
                  f"leituras: janela {c_.get('leituras_janela', [])[-3:]} · semana {c_.get('leituras_semana', [])[-3:]}")
    except Exception as e_:
        md.append(f"(plano: {e_})")
    md += ["", "## Varreduras (últimas)", "", "| fim | total (min) | abertos | média aberto (s) | reaproveitados | completa |",
           "|---|---|---|---|---|---|"]
    md += [f"| {v['fim'][:16]} | {v['total_min']} | {v.get('aberto', '')} | {v.get('media_aberto_s', '')} | "
           f"{v.get('reaproveitado', '')} | {v.get('completa', '')} |" for v in var] or ["| — | | | | | |"]
    if var and var[-1].get("lentos"):
        md += ["", "Mais lentos na última: " + "; ".join(f"{x[0]} ({x[-1]} s, {x[2]} docs)" for x in var[-1]["lentos"])]
    procs = []
    if (N.PASTA_LOGS / "processos.jsonl").exists():
        for l in (N.PASTA_LOGS / "processos.jsonl").read_text(encoding="utf-8").splitlines()[-20000:]:
            try:
                x = json.loads(l)
                if x.get("t", "") >= limite:
                    procs.append(x)
            except Exception:
                pass
    if procs:
        md += ["", "## Processos por varredura (inclui varreduras interrompidas)", "",
               "| início | processos | abertos | média aberto (s) | reaproveitados | erros | mais lentos |", "|---|---|---|---|---|---|---|"]
        por_var = {}
        for x in procs:
            por_var.setdefault(x["varredura"], []).append(x)
        for ini_v, lst in sorted(por_var.items())[-8:]:
            ab = [x for x in lst if x["modo"] == "aberto"]
            lentos = sorted(ab, key=lambda x: -x["segundos"])[:3]
            md.append(f"| {ini_v[:16]} | {len(lst)} de {lst[-1]['de']} | {len(ab)} | "
                      f"{(sum(x['segundos'] for x in ab) / max(len(ab), 1)):.0f} | {sum(1 for x in lst if x['modo'] == 'reaproveitado')} | "
                      f"{sum(1 for x in lst if x.get('erro'))} | " + ", ".join(f"{x['processo']} {x['segundos']:.0f}s" for x in lentos) + " |")
    cl = [e for e in ev if e["tipo"] == "claude"]
    md += ["", "## Chamadas do Claude Code (7 dias)", "",
           f"- chamadas: {len(cl)} · ok: {sum(1 for e in cl if e.get('codigo') == 0)} · limite do plano: "
           f"{sum(1 for e in cl if e.get('limite'))} · outros erros: {sum(1 for e in cl if e.get('codigo') not in (0,) and not e.get('limite'))}"]
    if cl:
        md.append(f"- duração: média {st.mean(e.get('segundos', 0) for e in cl) / 60:.1f} min · máx {max(e.get('segundos', 0) for e in cl) / 60:.1f} min")
        por_cmd = {}
        for e in cl:
            por_cmd.setdefault(e.get("comando", "")[:60], []).append(e.get("segundos", 0))
        md += [f"  - {k}: {len(v)}× · média {st.mean(v) / 60:.1f} min" for k, v in sorted(por_cmd.items(), key=lambda x: -len(x[1]))[:8]]
    tf = [e for e in ev if e["tipo"] == "tarefa"]
    md += ["", "## Tarefas (7 dias)", ""] + [f"- {e['t'][:16]} · {e.get('nome')} · {e.get('minutos')} min · código {e.get('codigo')}"
                                             for e in tf[-25:]] or ["- nenhuma"]
    ro = [e for e in ev if e["tipo"] == "rotina"]
    md += ["", "## Rotina noturna", ""] + [f"- {e['t'][:16]} · {e.get('etapa')} " +
                                                " ".join(f"{k}={v}" for k, v in e.items() if k not in ("t", "tipo", "etapa"))
                                                for e in ro[-40:]] or ["- não rodou nos últimos 7 dias"]
    md += ["", "## Leituras de uso do Claude (7 dias)", ""] + Q.linhas_leituras_plano(ev)
    lg = [e for e in ev if e.get("tipo") == "cota" and str(e.get("etapa", "")).startswith("login_claude")]
    if lg:
        md += ["", "Logins no claude.ai:"] + [f"- {e['t'][:16]} · {e['etapa']} · ok={e.get('ok')} · {e.get('motivo', '')}"
                                            for e in lg[-10:]]
    se = [e for e in ev if e["tipo"] == "sessao"]
    md += ["", "## Sessão do SEI (conferências automáticas)", "",
           f"- {len(se)} conferências · ok {sum(1 for e in se if e.get('codigo') == 0)} · caiu {sum(1 for e in se if e.get('codigo') == 2)} · "
           f"sem aba {sum(1 for e in se if e.get('codigo') == 3)} · Chrome fechado {sum(1 for e in se if e.get('codigo') == 4)}"]
    le = [e for e in ev if e["tipo"] == "lento"]
    md += ["", f"## Respostas lentas (mais de {N.LENTO_SEG} s, 7 dias)", ""]
    if le:
        por = {}
        for e in le:
            chave = re.sub(r"[:_]\d[\d_:]*.*$", "", str(e.get("acao", "")))[:30] or "?"
            por.setdefault(chave, []).append(e.get("segundos", 0))
        md += [f"- {len(le)} respostas lentas"] + [
            f"  - {k}: {len(v)}× · média {sum(v) / len(v):.1f} s · máx {max(v):.1f} s"
            for k, v in sorted(por.items(), key=lambda x: -sum(x[1]))[:12]]
    else:
        md.append("- nenhuma")
    er = [e for e in ev if e["tipo"] == "erro"]
    md += ["", "## Erros", ""] + [f"- {e['t'][:16]} · {e.get('onde')} · {e.get('erro')}" for e in er[-30:]] or ["- nenhum"]
    md += ["", "## Erros e avisos no log do serviço (72 h)", ""]
    md += [f"    {l[:220]}" for l in journal.splitlines()
           if re.search(r"\berro\b|erro:|traceback|exception|\bparado\b|\bfalh|não consegui|adiad|limite do plano|timeout|travou",
                        l, re.I)][-80:] or ["    nenhum"]
    ativ = {}
    if N.ARQ_ATIVIDADE.exists():
        for l in N.ARQ_ATIVIDADE.read_text(encoding="utf-8").splitlines()[-5000:]:
            try:
                e = json.loads(l)
            except Exception:
                continue
            if e.get("t", "") >= limite:
                chave = (e.get("nome", "?"), e.get("acao", "?"))
                ativ[chave] = ativ.get(chave, 0) + 1
    md += ["", "## Uso do robô (7 dias, só contagens)", ""] + [f"- {n} · {a}: {q}" for (n, a), q in
                                                                sorted(ativ.items(), key=lambda x: -x[1])[:40]] or ["- sem uso registrado"]
    destino = N.BASE / "envios" / f"log_estudo_{agora:%Y%m%d_%H%M}.zip"
    destino.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("resumo.md", "\n".join(md))
        z.writestr("journal_72h.txt", journal)
        z.writestr("eventos_7dias.jsonl", "\n".join(json.dumps(e, ensure_ascii=False) for e in ev))
        z.writestr("varreduras.jsonl", "\n".join(json.dumps(v, ensure_ascii=False) for v in var))
        z.writestr("processos_7dias.jsonl", "\n".join(json.dumps(x, ensure_ascii=False) for x in procs))
        for nome in ("plano_pagina.txt", "plano_pagina.png", "claude_login.txt", "claude_login.png"):
            if (N.PASTA_LOGS / nome).exists():       # o que o robô viu no claude.ai (leitura do plano e login)
                z.write(N.PASTA_LOGS / nome, nome)
    return destino


def cmd_log_estudo():
    N.enviar("📋 Montando o registro para estudo (resumo, registro do serviço de 72 h e eventos de 7 dias)…")
    try:
        arq = gerar_log_estudo()
        N.enviar_arquivo(arq, "📋 Registro para estudo · resumo.md tem as estatísticas; journal_72h.txt, o registro completo. "
                            "Sem token, senhas ou textos digitados.")
        N.evento("log_estudo", arquivo=arq.name)
    except Exception as e:
        N.evento("erro", onde="log_estudo", erro=repr(e)[:300])
        N.enviar(f"⚠️ Não consegui montar o registro para estudo. Peça de novo com /log.\n{e}")


PASTA_MELHORIAS = N.BASE / "relatorios" / "melhorias"
ARQ_MELHORIA = N.BASE / "estado" / "_melhorias.json"     # {"feitas": ["AAAA-Www", ...], "tentativa": "iso"}
CORES_PRIORIDADE = {"alta": "#a3332b", "média": "#9a6a12", "baixa": "#3b5a86"}


def ler_melhoria():
    try:
        return json.loads(ARQ_MELHORIA.read_text(encoding="utf-8"))
    except Exception:
        return {}


def gravar_melhoria(d):
    ARQ_MELHORIA.parent.mkdir(parents=True, exist_ok=True)
    N._gravar_json_atomico(ARQ_MELHORIA, d)


def semana_iso(dia):
    a, s, _ = dia.isocalendar()
    return f"{a}-W{s:02d}"


def melhoria_relogio(agora):
    """MELHORIA_APOS_RESET_MIN depois do reinício semanal do plano (lido pelo robô; acompanha quando o plano muda),
    no início de uma janela nova: sem janela em curso (a chamada abre uma) ou janela aberta há até
    MELHORIA_JANELA_NOVA_MIN. Uma vez por semana; robô fora do ar, tenta nos 2 dias seguintes. Reservada pela cota:
    tenta de novo a cada 20 min. Plano sem limite semanal: cai no dia/hora fixos MELHORIA_DIA/MELHORIA_HORA."""
    if not N.MELHORIA_ATIVA:
        return
    d = ler_melhoria()
    cota = Q.ler_cota()
    reset = Q.proximo_reset_semanal(agora, cota)
    if reset:
        # só conta reinício que o robô viu agendado e passar: o "seg 04:00" menos 7 dias, logo depois de o plano
        # mudar de dia, daria um reinício que nunca houve (2026-11-22.2)
        prev = d.get("proximo_reset")
        if prev != reset.isoformat():
            # 2026-11-22.4: a passagem confirma o horário antigo se a agenda avançou um ciclo.
            if prev:
                anterior = datetime.fromisoformat(prev)
                if anterior <= agora and reset == anterior + timedelta(days=7):
                    d["ultimo_reset"] = prev
            d["proximo_reset"] = reset.isoformat()
            gravar_melhoria(d)
        if not d.get("ultimo_reset"):
            return
        inicio = datetime.fromisoformat(d["ultimo_reset"]) + timedelta(minutes=N.MELHORIA_APOS_RESET_MIN)
        chave = d["ultimo_reset"]                  # um por reinício: dois reinícios na mesma semana ISO são dois
    elif Q.controle_semanal(cota):
        return
    else:
        base = agora.date() - timedelta(days=(agora.weekday() - N.MELHORIA_DIA) % 7)
        inicio = datetime.combine(base, N._hm(N.MELHORIA_HORA))
        chave = semana_iso(base)
        if agora.time() < N._hm(N.MELHORIA_HORA):  # dias de recuperação também só a partir da hora fixa
            return
    if not inicio <= agora < inicio + timedelta(days=3) or agora.time() >= N._hm(N.MELHORIA_ATE):
        return
    if ROTINA.get("em_curso") or N.tarefa.ocupada() or R.varredura_em_curso() or noite_pendente(agora):
        return
    if chave in d.get("feitas", []):
        return
    try:
        if agora - datetime.fromisoformat(d.get("tentativa", "")) < timedelta(minutes=20):
            return
    except ValueError:
        pass
    j = Q.janela_atual(agora)
    if not AN.piloto.no_piloto("melhoria") and j and agora - j[0] > timedelta(minutes=N.MELHORIA_JANELA_NOVA_MIN):
        return                                     # janela já gasta pela metade: espera a próxima começar
    d["tentativa"] = agora.isoformat(timespec="seconds")
    gravar_melhoria(d)
    N.em_thread(avaliar_agentes, False, semana_iso(inicio.date()), chave)


_CONTATO_DOSSIE = re.compile(
    r"[\w.+%-]+@[\w.-]+\.[A-Za-z]{2,}"
    r"|(?<!\w)(?:\d{3}\.\d{3}\.\d{3}-\d{2}|\d{11})(?!\w)"
    r"|(?<![\w\d])(?:\+?55[ .-]?)?(?:\(\d{2}\)[ .-]?|\d{2}[ .-]?)?\d{4,5}[- ]?\d{4}(?!\w)"
)


def _sanear_texto_dossie(texto):
    return _CONTATO_DOSSIE.sub("[dado pessoal omitido]", texto)


def dossie_qualidade(desde):
    """O que os servidores corrigiram e como saíram as minutas e as análises na semana (para o 🧭)."""
    md = ["# Qualidade da semana", "", f"Desde {desde:%d/%m/%Y}.", "", "## Correções dos servidores (aprendizados.md)", ""]
    dias = {(desde + timedelta(days=i)).strftime("%d/%m/%Y") for i in range((datetime.now() - desde).days + 1)}
    try:
        linhas = [l for l in (N.BASE / "aprendizados.md").read_text(encoding="utf-8").splitlines()
                  if any(x in l for x in dias)]
    except Exception:
        linhas = []
    md += [_sanear_texto_dossie(linha) for linha in linhas] or ["- nenhuma"]
    md += ["", "## correcao.json alterados na semana", ""]
    vistos = set()
    for arq in sorted((sei_unidades.raiz() / "caixa").glob("*/*/correcao.json"), key=lambda p: -p.stat().st_mtime):
        if arq.stat().st_mtime < desde.timestamp() or arq.parent.name in vistos:
            continue
        vistos.add(arq.parent.name)
        trecho = _sanear_texto_dossie(arq.read_text(encoding="utf-8"))[:600]
        md.append(f"- {arq.parent.name} ({arq.relative_to(N.BASE)}): {trecho}")
    if not vistos:
        md.append("- nenhum")
    md += ["", "## Minutas da semana", "", "| minuta | tipo | modo | status | versões | ajuste pedido | alertas | justif. |",
           "|---|---|---|---|---|---|---|---|"]
    n = 0
    for arq in sorted(RD.pasta_minutas().glob("*.json")):
        try:
            m = json.loads(arq.read_text(encoding="utf-8"))
        except Exception:
            continue
        if (m.get("criado_em") or "") < desde.isoformat(timespec="minutes") and arq.stat().st_mtime < desde.timestamp():
            continue
        n += 1
        tipo = _sanear_texto_dossie(str(m.get("tipo") or ""))[:40]
        ajuste = _sanear_texto_dossie(str(m.get("ajuste") or ""))[:120]
        md.append(f"| {m.get('id')} | {tipo} | {m.get('modo')} | {m.get('status')} | "
                  f"{len(m.get('versoes') or [])} | {ajuste} | {len(m.get('alertas') or [])} | "
                  f"{len(m.get('justificativas') or [])} |")
    if not n:
        md.append("| — | | | | | | | |")
    md += ["", "## Análises gravadas na semana (a mais recente de cada processo)", ""]
    recentes = {}
    for arq in (sei_unidades.raiz() / "caixa").glob("*/*/analise.json"):
        mt = arq.stat().st_mtime
        if mt >= desde.timestamp() and mt > recentes.get(arq.parent.name, (0, None))[0]:
            recentes[arq.parent.name] = (mt, arq)
    md.append(f"- processos: {len(recentes)}")
    cont = {}
    for _, arq in recentes.values():
        try:
            a = json.loads(arq.read_text(encoding="utf-8"))
        except Exception:
            continue
        for chave, valor in (("profundidade", a.get("profundidade")), ("confiança", str(a.get("confianca", "")).split(" ")[0]),
                             ("modelo", a.get("modelo")), ("classificação", a.get("classificacao"))):
            cont.setdefault(chave, {}).setdefault(valor or "?", 0)
            cont[chave][valor or "?"] += 1
    md += [f"- {k}: " + ", ".join(f"{v} {q}" for v, q in sorted(d.items(), key=lambda x: -x[1])) for k, d in cont.items()] or ["- sem análises"]
    md += ["", "## Versões instaladas e backups (14 dias)", "",
           f"- versão atual: {(N.BASE / 'VERSAO.txt').read_text().strip() if (N.BASE / 'VERSAO.txt').exists() else '?'}"]
    corte = (datetime.now() - timedelta(days=14)).strftime("%Y%m%d")
    md += [f"- backup/{p.name}: " + ", ".join(sorted(x.name for x in p.rglob("*") if x.is_file())[:12])
           for p in sorted((N.BASE / "backup").glob("2*")) if p.name[:8] >= corte]
    return "\n".join(md)


@FP.pesado("avaliação dos agentes", admin=True)
def avaliar_agentes_manual():
    if N.tarefa.ocupar("avaliação semanal dos agentes"):
        N.em_thread(avaliar_agentes, True, _entregar_tarefa=True)


def avaliar_agentes(manual=False, semana=None, chave=None):
    """🧭 Monta o dossiê da semana, chama o agente de planejamento (modelo e esforço das diretrizes do agente) e manda as sugestões ao
    administrador. Não muda nada no robô: quem aplica é o administrador."""
    import zipfile
    if not manual:
        N.ATUAL.chat = N.CHAT_ID
    agora = datetime.now()
    semana = semana or semana_iso(agora.date())
    pasta = (PASTA_MELHORIAS / agora.strftime("%Y-%m-%d")).resolve()
    dossie = pasta / "dossie"
    if N.tarefa.dono is not threading.current_thread() and not N.tarefa.ocupar("avaliação semanal dos agentes"):
        return
    painel = N.Painel("Avaliação semanal dos agentes", "📊")
    try:
        painel.atualizar(None, etapa="Montando o dossiê da semana (registros, correções, minutas)…", forcar=True)
        dossie.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(gerar_log_estudo()) as z:
            for nome in ("resumo.md", "journal_72h.txt", "eventos_7dias.jsonl", "varreduras.jsonl"):
                if nome in z.namelist():
                    (dossie / nome).write_bytes(z.read(nome))
        (dossie / "qualidade.md").write_text(dossie_qualidade(agora - timedelta(days=7)), encoding="utf-8")
        anteriores = sorted(p for p in PASTA_MELHORIAS.glob("*/sugestoes.json") if p.parent != pasta)
        if anteriores:
            shutil.copy(anteriores[-1], pasta / "anteriores.json")
        comorodar = ", ".join(x for x in (N.MELHORIA_MODELO or N.CLAUDE_MODELO,
                                          f"esforço {N.MELHORIA_ESFORCO}" if N.MELHORIA_ESFORCO else "") if x)
        executor = "A IA" if AN.piloto.no_piloto("melhoria") else f"O Claude ({comorodar})"
        painel.atualizar(None, etapa=f"{executor} está avaliando a semana…",
                         detalhe="pode levar de 10 a 40 min", forcar=True)
        arq = pasta / "sugestoes.json"
        vigente = SaidaVigente(arq)
        try:
            with AN.admitir_ia("melhoria", interativo=manual, item=semana) as d:
                if d:
                    entradas = [(dossie, "dossie", pasta), (pasta / "anteriores.json", "anteriores.json", pasta)]
                    instr = AN.instrucao_de("avaliar-agentes.md", ".", recorte=True)
                    arquivos = AN.executar_arquivos_avulsos("", instr, "melhoria", entradas, (arq.name,), painel=painel,
                                                            manual=manual, **AN.opcoes_ia_avulsa(d))
                    codigo, saida = 0, ""
                    res = json.loads(arquivos[arq.name])
                else:
                    codigo, saida = AN.rodar_claude(AN.instrucao_de("avaliar-agentes.md", str(pasta)), painel,
                                                 tipo="melhoria", manual=manual, vigente=vigente)
                    if not codigo and (N.tarefa.parar or N.KILL["ativo"] or Q.limite_do_plano(saida)):
                        codigo = 1
                    try:
                        res = json.loads(arq.read_text(encoding="utf-8")) if not codigo and vigente.mudou() else None
                    except (OSError, ValueError):
                        res = None
                valida = (isinstance(res, dict)
                          and all(isinstance(res.get(k), str) and res[k].strip() for k in ("semana", "resumo"))
                          and all(isinstance(res.get(k), list) for k in ("saude", "sugestoes"))
                          and all(isinstance(res.get(k, []), list) for k in ("anteriores", "sem_evidencia"))
                          and all(isinstance(x, dict) and isinstance(x.get(campo, ""), str)
                                  for lista, campo in (("saude", "nota"), ("sugestoes", "prioridade"))
                                  for x in res[lista]))
                if not valida:
                    vigente.restaurar()
                elif d:
                    N._gravar_json_atomico(arq, res)
                    AN.marcar_ia_ok(d)
        except AN.EsperaIA as espera:
            painel.concluir(str(espera), "⏳")
            return
        except BaseException:
            vigente.restaurar()
            raise
        if not valida:
            N.evento("melhoria", ok=False, codigo=codigo, manual=manual)
            if codigo == -3 and not manual:
                painel.concluir("A avaliação precisa esperar. Tento de novo mais tarde.", "⏳")
            else:
                motivo = Q.explicar_claude(codigo, saida) if codigo else "A avaliação terminou sem gravar sugestões válidas."
                painel.concluir(motivo, "⚠️")
            return
        if not enviar_melhorias(pasta, res):
            N.evento("melhoria", ok=False, manual=manual)
            painel.concluir("O PDF ficou pendente de envio. Peça de novo com /melhorias.", "⚠️")
            return
        d = ler_melhoria()
        d["feitas"] = (d.get("feitas", []) + [semana] + ([chave] if chave and chave != semana else []))[-60:]
        gravar_melhoria(d)
        sug = [s for s in res.get("sugestoes") or [] if isinstance(s, dict)]
        N.evento("melhoria", ok=True, sugestoes=len(sug), manual=manual,
               altas=sum(1 for s in sug if s.get("prioridade") == "alta"))
        painel.concluir(f"{N.plural(len(sug), 'sugestão', 'sugestões')}. Os detalhes estão no PDF enviado.")
    except Exception as e:
        N.evento("melhoria", ok=False, erro=repr(e)[:200])
        painel.concluir(f"A avaliação não terminou. Peça de novo com /melhorias.\n<code>{N.h_(repr(e))[:200]}</code>", "⚠️")
    finally:
        N.tarefa.liberar()


def enviar_melhorias(pasta, res):
    import html as _html
    esc = lambda t: _html.escape(str(t or ""), quote=False)
    sug = [s for s in res.get("sugestoes") or [] if isinstance(s, dict)]
    icone = {"bom": "🟢", "atenção": "🟡", "problema": "🔴"}
    linhas = [f"📊 <b>Avaliação semanal dos agentes</b> · {esc(res.get('semana'))}", "", esc(res.get("resumo"))]
    saude = [x for x in res.get("saude") or [] if isinstance(x, dict)]
    if saude:
        linhas += ["", "<b>Saúde por área</b>"] + [f"{icone.get(x.get('nota'), '❔')} {esc(x.get('area'))}: "
                                                   f"{esc(str(x.get('motivo'))[:140])}" for x in saude]
    if sug:
        linhas += ["", "<b>Sugestões</b>"] + [f"{i}. [{esc(s.get('prioridade'))}] {esc(s.get('titulo'))} "
                                             f"<i>({esc(s.get('esforco'))})</i>" for i, s in enumerate(sug[:10], 1)]
    linhas += ["", "<i>Nada foi alterado. Para aplicar, peça ao Claude Code no Pi citando o id (ex.: M-…-1); "
                   f"tudo está em {esc(pasta.relative_to(N.BASE))}/.</i>"]
    N.enviar("\n".join(linhas), html=True)
    cartoes = []
    for s in sug:
        cor = CORES_PRIORIDADE.get(s.get("prioridade"), "#5b6862")
        campos = "".join(f"<dt>{rot}</dt><dd>{esc(s.get(k))}</dd>" for k, rot in (
            ("problema", "Problema"), ("evidencia", "Evidência"), ("proposta", "Proposta"), ("onde", "Onde mudar"),
            ("ganho", "Ganho e como medir"), ("risco", "Risco")) if str(s.get(k) or "").strip())
        cartoes.append(f"<section style='border-left:5px solid {cor}'><h2><span style='background:{cor}'>"
                       f"{esc(s.get('prioridade'))}</span> {esc(s.get('titulo'))}</h2><p class='meta'>{esc(s.get('id'))} · "
                       f"{esc(s.get('area'))} · esforço {esc(s.get('esforco'))}</p><dl>{campos}</dl></section>")
    ant = [a for a in res.get("anteriores") or [] if isinstance(a, dict)]
    ant_html = ("<section><h2>Sugestões da semana anterior</h2><ul>" + "".join(
        f"<li><b>{esc(a.get('id'))}</b>: {esc(a.get('situacao'))}. {esc(a.get('evidencia'))}</li>" for a in ant)
        + "</ul></section>") if ant else ""
    sem = res.get("sem_evidencia") or []
    sem_html = ("<section><h2>Sem dados suficientes</h2><ul>" + "".join(f"<li>{esc(x)}</li>" for x in sem)
                + "</ul></section>") if sem else ""
    html = f"""<!doctype html><html lang="pt-br"><head><meta charset="utf-8"><title>Avaliação dos agentes</title><style>
@page {{ size: A4; margin: 16mm 14mm; }}
body {{ font-family: "DejaVu Sans", sans-serif; font-size: 10.5pt; color: #1d2328; line-height: 1.45; }}
header {{ border-bottom: 2px solid #1d5c4a; margin-bottom: 14px; padding-bottom: 6px; }}
header h1 {{ font-size: 16pt; margin: 0; color: #1d5c4a; }} header p {{ margin: 4px 0; }}
section {{ border: 1px solid #cdd6dd; border-radius: 6px; padding: 8px 12px; margin: 0 0 10px; }}
h2 {{ font-size: 11.5pt; margin: 0 0 4px; }} h2 span {{ color: #fff; border-radius: 4px; padding: 1px 6px; margin-right: 4px; font-size: 9pt; }}
.meta {{ margin: 0 0 6px; color: #5b6862; font-size: 9pt; }}
dl {{ margin: 0; display: grid; grid-template-columns: 38mm 1fr; gap: 3px 10px; }} dt {{ font-weight: bold; color: #1d5c4a; }} dd {{ margin: 0; }}
</style></head><body><header><h1>Avaliação semanal dos agentes</h1><p>{esc(res.get('semana'))}</p><p>{esc(res.get('resumo'))}</p></header>
{''.join(cartoes)}{ant_html}{sem_html}</body></html>"""
    arq = pasta / "sugestoes.html"
    arq.write_text(html, encoding="utf-8")
    return N.enviar_arquivo(RD.html_para_pdf(arq), "📊 Sugestões de melhoria da semana (só leitura: nada foi alterado)")


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.analise as AN  # noqa: E402
import jasei.comandos as CM  # noqa: E402
import jasei.contas_claude as CC  # noqa: E402
import jasei.pensar_ponto as PZ  # noqa: E402
import jasei.pensar as PJ  # noqa: E402
