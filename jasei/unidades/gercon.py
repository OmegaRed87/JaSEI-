"""jasei/unidades/gercon.py - parte do robô do Já SEI! separada do sei_bot.py.
O que ainda mora no sei_bot.py é chamado por B.nome; o de outros módulos, pelo alias deles."""
import functools
from sei_escopo_civil import EscopoCivilIncompleto, identificar as identificar_escopo_civil
import hashlib
import sei_unidades
import sei_resumo
from jasei import anexos
from sei_arquivo import caminho_atomico
from sei_texto import so_digitos  # noqa: E402
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import jasei.fila_pedidos as FP
import jasei.nucleo as N  # noqa: E402,F401
import jasei.dom as D  # noqa: E402,F401
from jasei.ia import etapas
from sei_normas_edificacao import MODALIDADE_QUADRO_INFRA, MODALIDADES_TABULARES, VERSAO_REGRAS_MONTAGEM


NOMES_TABELAS = {"sinapi": "SINAPI", "sicro": "SICRO (DNIT)", "goinfra": "GOINFRA", "anp": "ANP"}


def atualizar_tabelas_precos():
    """💰 Fim da rotina: procura edição nova do SINAPI, SICRO, GOINFRA e ANP (sei_tabelas.atualizar); se houver,
    baixa, organiza no layout da GERCON, indexa e avisa quem vê a caixa da GERCON. Linha para o resumo."""
    if not CM.destinatarios_da_unidade("GERCON"):
        return ""
    try:
        import importlib, sei_tabelas
        r = N._recarregar(sei_tabelas).atualizar()
    except Exception as e:
        N.evento("tabelas", erro=repr(e)[:200])
        return f"\n⚠️ Tabelas de preços: a procura por edição nova falhou ({N.h_(repr(e))[:150]})"
    N.evento("tabelas", novidades=r["novidades"], erros=r["erros"])
    N.em_thread(preparar_tabelas_e_planilhas)          # conversão/índice + planilhas, sem segurar o resumo
    def fmt(f, m):
        return f"{NOMES_TABELAS.get(f, f)} " + (", ".join(f"{k} {v}" for k, v in m.items() if v)
                                                if isinstance(m, dict) else str(m or "?"))
    if r["novidades"]:
        aviso = ("💰 <b>Tabela de preços nova</b>\n" + "\n".join("• " + N.h_(fmt(f, m)) for f, m in r["novidades"]) +
                 "\n\nJá está na minha biblioteca (layout <i>40_Tabelas Atuais</i>). Planilha com data-base anterior: "
                 "mande a planilha aqui para ver o que muda.")
        # 12/12 (dono): o administrador recebe na hora; a gerência e o diretor, junto com a próxima mensagem de bom dia.
        for c in CM.destinatarios_da_unidade("GERCON"):
            N.ATUAL.proximo_bom_dia = c != N.CHAT_ID
            try:
                N.enviar(aviso, chat=c, html=True)
            except Exception:
                pass
            finally:
                N.ATUAL.proximo_bom_dia = False
    linhas = [f"💰 Tabelas de preços: {'novas — ' + '; '.join(fmt(f, m) for f, m in r['novidades']) if r['novidades'] else 'sem edição nova'}"]
    if r["erros"]:
        linhas.append("⚠️ Tabelas que falharam: " + ", ".join(f for f, _ in r["erros"]))
    return "\n" + "\n".join(N.h_(l) for l in linhas)


def planilha_para_conferir(msg, nivel):
    """Planilha .xls/.xlsx com a caixa GERCON ativa ou com "conferir" na legenda. O administrador montando
    um processo novo (etapa que recebe arquivos) continua mandando planilhas para o processo."""
    nome = ((msg.get("document") or {}).get("file_name") or "").lower()
    if not nome.endswith((".xls", ".xlsx", ".xlsm")):
        return False
    if "confer" in (msg.get("caption") or "").lower():
        return True
    if not _tem("orcamento"):
        return False
    nid = PN.NOVO_ATIVO.get(N.chat_atual())
    recebendo = nivel == "admin" and nid and (PN.ler_novo(nid) or {}).get("etapa") in PN.ETAPAS_RECEBENDO
    return not recebendo


def conferir_planilha(msg):
    """💰 Confere a planilha orçamentária (sei_orcamento.py) e responde com os achados; o relatório completo
    vai como arquivo quando não cabe na mensagem."""
    d = msg["document"]
    nome = d.get("file_name") or "planilha.xlsx"
    if d.get("file_size", 0) > PN.LIMITE_TELEGRAM_MB * 1048576:
        N.enviar(f"⚠️ {nome} passa de {PN.LIMITE_TELEGRAM_MB} MB, o limite do Telegram para arquivos. Reduza o arquivo "
               "e mande de novo.")
        return
    N.enviar(f"⏳ Conferindo <b>{N.esc(nome)}</b>: contas, BDI (benefícios e despesas indiretas), totais, memória de "
           "cálculo, tabelas vinculadas e data-base. Leva de 1 a 3 min.", html=True)
    try:
        dados = PN.baixar_do_telegram(d["file_id"])
        nome_envio = datetime.now().strftime("%Y%m%d_%H%M%S")
        pasta = sei_unidades.raiz() / "envios" / "orcamentos" / nome_envio
        try:
            pasta.mkdir(parents=True)
        except FileExistsError:
            pasta = pasta.with_name(f"{nome_envio}_{uuid.uuid4().hex[:8]}")
            pasta.mkdir()
        arq = pasta / re.sub(r"[^\w.\- ]", "_", nome)
        arq.write_bytes(dados)
        from sei_planilha_edificacao import planilha_civil

        if planilha_civil(arq):
            _receber_devolucao_civil(arq, msg.get("caption"))
            return
        import importlib, sei_orcamento
        O = N._recarregar(sei_orcamento)
        ref, ult = O.referencias_padrao()
        res = O.conferir(arq, referencias=ref, ultimas=ult)
    except Exception as e:
        N.evento("erro", onde="conferir planilha", erro=repr(e)[:200])
        N.enviar(f"⚠️ Não consegui conferir {nome}. Confira se o arquivo abre no Excel e mande de novo. "
               f"({str(e).replace(N.TOKEN, '***')[:300]})")
        return
    res["chat"] = N.chat_atual()                     # a rotina noturna avisa quem mandou quando sair tabela nova
    N._gravar_json_atomico((pasta / "conferencia.json"), res, indent=1)
    N.registrar("conferir planilha", f"{nome}: {len(res['achados'])} achados")
    try:                                           # 📐 planilha de um orçamento do robô, editada: vira a aprovada?
        aprovar = botoes_aprovacao(nome, msg.get("caption"), pasta.name)
    except Exception:
        aprovar = None
    N.enviar(O.texto(res), html=True, **({"botoes": aprovar} if aprovar else {}))
    if sum(1 for a in res["achados"] if a["nivel"] != "info") > 25:
        completo = pasta / "conferencia.txt"
        completo.write_text(re.sub(r"<[^>]+>", "", O.texto(res, limite=10000)), encoding="utf-8")
        N.enviar_arquivo(completo, "💰 Conferência completa da planilha")
    # 📈 tabela mais nova que a data-base da planilha: simula a revisão R+1 com a última edição de cada fonte
    try:
        enviar_revisao(O, res, pasta, ref, ult)
    except Exception as e:
        N.evento("erro", onde="simular revisão", erro=repr(e)[:200])


def _receber_devolucao_civil(arquivo, legenda):
    from sei_planilha_edificacao import ler_devolucao_civil

    m = re.search(r"\d{2}\.\d{2}\.\d{9}-\d", legenda or "")
    if not m or not AN.acesso_processo_avulso(m[0]):
        N.enviar("⚠️ Informe na legenda o número do processo da planilha civil.")
        return
    digitos = so_digitos(m[0])
    M = _montagem()
    est = M.estado_obra(digitos)
    r = _resultado_montado(M, M.pasta_obra(digitos) / f"R{est.get('rev')}", est.get("rev"))
    if r.get("modalidade") not in MODALIDADES_TABULARES:
        N.enviar("⚠️ Não encontrei a revisão civil deste processo.")
        return
    dev = ler_devolucao_civil(arquivo, r)
    papel = dev["papel"]
    N._gravar_json_atomico(arquivo.parent / "conferencia.json", {"arquivo": arquivo.name, "modalidade": r["modalidade"]})
    N.enviar(f"📐 Devolução da R{dev['rev']} · {papel}. "
             f"{N.plural(len(dev['cotacoes']), 'cotação alterada', 'cotações alteradas')} e "
             f"{N.plural(len(dev['itens']), 'item corrigido', 'itens corrigidos')}. Confirma a revisão?",
             botoes={"inline_keyboard": [[N.b("✅ Confirmar devolução",
                                               f"op:apr:{digitos}:{papel}:{arquivo.parent.name}")]]})


def enviar_revisao(O, res, pasta, ref, ult, chat=None):
    """📈 Simulação R+1 com as tabelas mais novas que a data-base da planilha: texto + comparativo .xlsx.
    Devolve a chave das edições enviadas ou "" se não houve entrega."""
    novos = O.novos_para_revisao(res, ref, ult)
    if not novos:
        return ""
    chave = ", ".join(f"{f} {i['_mes']}" for f, i in sorted(novos.items()))
    comp = pasta / f"comparativo_R+1_{Path(res['arquivo']).stem}.xlsx"
    rev = O.simular_revisao(res, novos, comp)
    if chat is not None and sei_unidades.ativa() not in US.unidades_do_chat(chat):
        return ""
    aviso = N.enviar(O.texto_revisao(rev, chave), chat=chat, html=True)
    anterior = getattr(N.ATUAL, "chat", None)
    if chat is not None:
        N.ATUAL.chat = chat                              # enviar_arquivo manda para a pessoa do atendimento
    try:
        if aviso is None or not N.enviar_arquivo(comp, "📊 Comparativo da revisão (simulação)"):
            return ""
    finally:
        N.ATUAL.chat = anterior
    return chave


def reavaliar_planilhas(dias=120):
    """🌙 Madrugada: planilhas conferidas nos últimos `dias` (a última de cada nome de arquivo) com data-base
    anterior à tabela mais nova ganham a simulação da revisão, uma vez por conjunto de edições, para quem mandou."""
    import importlib, sei_orcamento
    O = N._recarregar(sei_orcamento)
    ref, ult = O.referencias_padrao()
    enviados = 0
    with sei_unidades.usar("GERCON"):
        avisos_arq = sei_unidades.estado("_revisoes_avisadas.json")
        avisados = sei_resumo.ler_estado_do_robo(avisos_arq)
        limite = time.time() - dias * 86400
        ultimas_por_nome = {}
        for conf in sorted((sei_unidades.raiz() / "envios" / "orcamentos").glob("*/conferencia.json")):
            if conf.stat().st_mtime >= limite:
                try:
                    res = json.loads(conf.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if res.get("modalidade") in MODALIDADES_TABULARES:
                    continue
                ultimas_por_nome[Path(res.get("arquivo", "")).name] = (conf, res)   # pastas em ordem de data
        for nome, (conf, res) in ultimas_por_nome.items():
            novos = O.novos_para_revisao(res, ref, ult)
            chave = ", ".join(f"{f} {i['_mes']}" for f, i in sorted(novos.items()))
            if not novos or avisados.get(str(conf.parent)) == chave:
                continue
            chat = res.get("chat") or N.CHAT_ID
            try:
                if sei_unidades.ativa() not in US.unidades_do_chat(chat):
                    continue
                aviso = N.enviar(f"🌙 Saiu uma edição nova das tabelas oficiais de preços depois da conferência de <b>{N.esc(nome)}</b>. "
                       "Simulei a revisão:", chat=chat, html=True)
                if aviso is None or not enviar_revisao(O, res, conf.parent, ref, ult, chat=chat):
                    continue
                avisados[str(conf.parent)] = chave
                enviados += 1
            except Exception as e:
                N.evento("erro", onde="reavaliar planilha", erro=repr(e)[:200])
        N._gravar_json_atomico(avisos_arq, avisados)
    return enviados


def preparar_tabelas_e_planilhas():
    """🌙 Depois da procura de edições (fim da rotina): converte e indexa o que falta (a GOINFRA leva minutos
    por arquivo no Pi, com prioridade baixa) e reavalia as planilhas já conferidas. Roda em segundo plano."""
    try:
        import importlib, sei_tabelas
        r = N._recarregar(sei_tabelas).processar_pendentes()
        N.evento("tabelas", indexados=len(r["feitos"]), erros=r["erros"][:5])
        if r["erros"]:
            N.enviar("⚠️ Tabelas oficiais de preços: não consegui converter ou indexar " + "; ".join(r["erros"][:3])
                   + ". Tento de novo na próxima noite.")
    except Exception as e:
        N.evento("erro", onde="indexar tabelas", erro=repr(e)[:200])
    try:
        n = reavaliar_planilhas()
        if n:
            N.evento("tabelas", planilhas_reavaliadas=n)
    except Exception as e:
        N.evento("erro", onde="reavaliar planilhas", erro=repr(e)[:200])


# Peças por modalidade, na ordem da instrução (spec 5.7). "modelo": id em modelos/gercon/modelos.json; "livre": peça
# sem modelo (o Claude redige pela estrutura habitual do tipo e pelos guias da unidade).
PACOTES = {
    "obra": ("Obra comum (preço unitário ou global)", [
        {"modelo": "memorando_autorizacao"}, {"modelo": "dfd_obra"}, {"modelo": "etp_obra"}, {"modelo": "eco_tr_obra"},
        {"modelo": "gerenciamento_riscos"}, {"modelo": "justificativa_preco"}, {"modelo": "declaracao_compatibilidade"},
        {"livre": "Declaração de Vantajosidade (orçamento onerado × desonerado)", "tipo_sei": "Declaração"}]),
    "integrada": ("Contratação integrada ou semi-integrada", [
        {"modelo": "memorando_autorizacao"}, {"modelo": "dfd_obra"}, {"modelo": "etp_integrada"},
        {"modelo": "projeto_basico_obra"}, {"modelo": "gerenciamento_riscos"}, {"modelo": "justificativa_preco"},
        {"modelo": "declaracao_compatibilidade"},
        {"livre": "Declaração de Vantajosidade (orçamento onerado × desonerado)", "tipo_sei": "Declaração"}]),
    "adesao": ("Adesão a ata de registro de preços", [
        {"modelo": "memorando_autorizacao"}, {"modelo": "dfd_obra"}, {"modelo": "etp_obra"},
        {"livre": "Justificativa da vantagem da adesão à ata (Lei 14.133/2021, art. 86, § 2º)", "tipo_sei": "Justificativa"},
        {"modelo": "justificativa_preco"}, {"modelo": "declaracao_compatibilidade"}]),
    "remanescente": ("Remanescente de obra", [
        {"modelo": "memorando_autorizacao"}, {"modelo": "dfd_obra"}, {"modelo": "etp_obra"}, {"modelo": "eco_tr_obra"},
        {"livre": "Atestado de compatibilidade do projeto com o estágio físico da obra", "tipo_sei": "Declaração"},
        {"modelo": "gerenciamento_riscos"}, {"modelo": "justificativa_preco"}, {"modelo": "declaracao_compatibilidade"}]),
    "emergencial": ("Contratação direta emergencial", [
        {"modelo": "memorando_autorizacao"}, {"modelo": "dfd_obra"},
        {"livre": "Justificativa da situação emergencial (Lei 14.133/2021, art. 72 e art. 75, VIII)", "tipo_sei": "Justificativa"},
        {"modelo": "etp_obra"}, {"modelo": "eco_tr_obra"}, {"modelo": "justificativa_preco"},
        {"modelo": "declaracao_compatibilidade"}]),
}


def arq_pacote(digitos):
    return sei_unidades.raiz() / "minutas" / "licitacao" / f"{digitos}_pacote.json"   # fora do glob das minutas


def ler_pacote(digitos):
    try:
        return sei_resumo.ler_json_objeto(arq_pacote(digitos), opcional=True)
    except (OSError, ValueError) as erro:
        N.evento("erro", onde="pacote de instrução", erro=repr(erro)[:200])
        return None


def menu_pacote(digitos, msg_id=None):
    pac = ler_pacote(digitos)
    linhas = [f"📝 <b>Pacote de instrução</b> · {N.esc(N.modulo_resumo().formatar_numero(digitos))}",
              "Escolha a modalidade. A IA redige as peças em sequência, cada uma lendo as anteriores, para que "
              "objeto, valor, prazos e data-base fiquem iguais em todas. No fim, faço o pré-parecer (conferência da "
              "instrução contra o banco de exigências).",
              "A planilha do orçamento não é redigida aqui: mande-a nesta conversa para eu conferir."]
    if pac and pac.get("fila") and not pac.get("cancelado_em"):
        linhas.append(f"\n⏳ Há um pacote em andamento ({len(pac.get('feitos', []))} de "
                      f"{len(pac.get('feitos', [])) + len(pac['fila'])} peças).")
    rot = {"obra": "Obra comum", "integrada": "Integrada/semi", "adesao": "Adesão a ata",
           "remanescente": "Remanescente", "emergencial": "Emergencial"}
    bts = [N.b(rot.get(k, nome[:14]), f"lm:{digitos}:{k}") for k, (nome, _) in PACOTES.items()]
    teclado = [bts[i:i + 2] for i in range(0, len(bts), 2)]
    if pac and pac.get("fila") and not pac.get("cancelado_em"):
        versao = _hash_json_orcamento(pac)[:16]
        teclado.append([N.b("▶️ Retomar", f"lm:{digitos}:cont:{versao}"),
                        N.b("✖️ Cancelar", f"lx:{digitos}:{versao}")])
    teclado.append([N.b("◀️ Voltar", f"pv:{digitos}"), N.b("🏠 Início", "aj:inicio")])
    N.editar(msg_id, "\n".join(linhas), botoes={"inline_keyboard": teclado}) if msg_id else \
        N.enviar("\n".join(linhas), html=True, botoes={"inline_keyboard": teclado})


def pedir_orientacao_pacote(digitos, modalidade, msg_id=None):
    nome, pecas = PACOTES[modalidade]
    N.ESPERAS[N.chat_atual()] = {"acao": "pacote_orientacao", "extra": f"{digitos}:{modalidade}", "ate": time.time() + 1800,
                                 "unidade": sei_unidades.ativa()}
    lista = "\n".join(f"{i}. {N.esc(rotulo_peca(p))}" for i, p in enumerate(pecas, 1))
    texto = (f"📝 <b>{N.esc(nome)}</b> · {N.plural(len(pecas), 'peça')}\n{lista}\n\n<b>Dados comuns do pacote</b>\nMande o que "
             "vale para todas as peças e não está claro no processo: objeto, valor estimado, data-base, prazo de "
             "execução, regime, critério de julgamento, fonte de recursos. Ou toque em <b>▶️ Seguir assim</b>.")
    botoes = {"inline_keyboard": [[N.b("▶️ Seguir assim", f"lm:{digitos}:{modalidade}:ir")]]}
    N.editar(msg_id, texto, botoes=botoes) if msg_id else N.enviar(texto, html=True, botoes=botoes)


def rotulo_peca(p):
    if p.get("livre"):
        return p["livre"]
    mod = next((m for m in PN.ler_modelos() if m.get("id") == p["modelo"]), None)
    return mod["nome"] if mod else p["modelo"]


def iniciar_pacote(digitos, modalidade, instrucao=""):
    if not US.permitido(US.nivel_de(N.chat_atual()), botao=f"lm:{digitos}:{modalidade}"):
        return US.avisar_bloqueio("lm:")
    nome, pecas = PACOTES[modalidade]
    pac = {"digitos": digitos, "modalidade": modalidade, "nome": nome, "instrucao": instrucao.strip(),
           "fila": list(pecas), "fila_original": list(pecas), "feitos": [], "chat": N.chat_atual(),
           "inicio": datetime.now().isoformat(timespec="microseconds")}
    with _PACOTE_TRAVA:
        atual = ler_pacote(digitos)
        if atual is None:
            return N.enviar("⚠️ Não consegui ler o pacote de instrução. Avise o administrador.")
        if atual.get("fila") and not atual.get("cancelado_em"):
            return N.enviar("⏳ Já há um pacote em andamento para este processo. Cancele-o antes de começar outro.")
        N._gravar_json_atomico(arq_pacote(digitos), pac)
    N.registrar("pacote de instrução", f"{digitos} {nome}")
    N.enviar(f"📝 Pacote <b>{N.esc(nome)}</b> iniciado: {N.plural(len(pecas), 'peça')}, redigidas uma de cada vez (de 1 a 4 "
           "min cada). Cada minuta aparece aqui quando fica pronta; no fim, vem o pré-parecer.", html=True)
    proxima_peca_pacote(digitos)


_PACOTE_TRAVA = threading.RLock()
_PECAS_AGUARDANDO = set()


def proxima_peca_pacote(digitos, versao=None):
    """Redige a próxima peça da fila usando a vaga de redação do robô."""
    with _PACOTE_TRAVA:
        pac = ler_pacote(digitos)
        if versao is not None and (not pac or versao != _hash_json_orcamento(pac)[:16]):
            return N.enviar("⚠️ Este botão perdeu a validade. Abra de novo o pacote de instrução.")
        if not pac or pac.get("cancelado_em") or pac.get("concluido_em"):
            return
        em_redacao = pac.get("em_redacao")
        chave = (sei_unidades.ativa(), digitos, len(pac["feitos"]), len(pac["fila"]))
        duplicada = chave in _PECAS_AGUARDANDO or (em_redacao and RD.redacao_em_andamento(em_redacao))
        if not duplicada:
            _PECAS_AGUARDANDO.add(chave)
    if duplicada:
        N.enviar("⏳ Já há um pedido para redigir esta peça do pacote.")
        return
    try:
        _continuar_pacote(digitos, pac, em_redacao)
    finally:
        with _PACOTE_TRAVA:
            _PECAS_AGUARDANDO.discard(chave)


def _continuar_pacote(digitos, pac, em_redacao):
    if not pac.get("fila"):
        with _PACOTE_TRAVA:
            if ler_pacote(digitos) != pac:
                return
            pac["concluido_em"] = datetime.now().isoformat(timespec="minutes")
            N._gravar_json_atomico(arq_pacote(digitos), pac)
        N.enviar(f"✅ Pacote <b>{N.esc(pac['nome'])}</b>: {N.plural(len(pac['feitos']), 'minuta pronta', 'minutas prontas')}. "
               "Agora faço o pré-parecer.", html=True)
        pre_parecer(digitos, pac.get("modalidade", ""))
        return
    for _ in range(120):                              # até 10 min esperando outra tarefa terminar
        with _PACOTE_TRAVA:
            if ler_pacote(digitos) != pac:
                return
            if not N.tarefa.ocupada():
                _redigir_peca_pacote(digitos, pac, em_redacao)
                return
        time.sleep(5)
    N.enviar("⏳ Fiquei ocupado com outra tarefa por mais de 10 min e o pacote parou. Para continuar, toque em "
             "Pacote de instrução e depois em ▶️ Continuar o pacote.")

def _redigir_peca_pacote(digitos, pac, em_redacao):
    peca, ordem = pac["fila"][0], len(pac["feitos"]) + 1
    total = ordem + len(pac["fila"]) - 1
    m = RD.ler_minuta(em_redacao) if em_redacao else None
    if not m:
        if peca.get("modelo"):
            mod = next((m for m in PN.ler_modelos() if m.get("id") == peca["modelo"]), None)
            if not mod:
                pac["fila"].pop(0)
                N._gravar_json_atomico(arq_pacote(digitos), pac)
                N.enviar(f"⚠️ Não encontrei o modelo {peca['modelo']}; pulei esta peça e sigo com a próxima.")
                return proxima_peca_pacote(digitos)
            m = RD.nova_minuta(digitos, mod["nome"], "redigir")
            tipo_sei = mod.get("tipo_sei") or "Despacho"
            m.update({"tipo_sei": RD.TIPO_SEI_CORRIGIDO.get(tipo_sei, tipo_sei), "modelo": str(PN.PASTA_MODELOS / mod["arquivo"]),
                      "modelo_id": mod.get("id", ""), "numerada": False})
        else:
            m = RD.nova_minuta(digitos, peca["livre"], "redigir")
            m["tipo_sei"] = RD.TIPO_SEI_CORRIGIDO.get(peca.get("tipo_sei", ""), peca.get("tipo_sei") or "Despacho")
        anteriores = [str(RD.caminho_minuta(mid)) for mid in pac["feitos"]]
        m["pacote"] = {"modalidade": pac["nome"], "ordem": ordem, "total": total,
                       "pecas": [rotulo_peca(p) for p in (pac.get("fila_original") or [])] or None,
                       "anteriores": anteriores}
        m["pedido_usuario"] = (
            f"Peça {ordem} de {total} do 📦 pacote de instrução ({pac['nome']}). "
            + (f"Dados comuns informados pelo servidor: {pac['instrucao']}. " if pac.get("instrucao") else "")
            + ("Leia antes as minutas já redigidas deste pacote e mantenha EXATAMENTE os mesmos objeto, número do processo, "
               f"valor total, data-base, prazos, regime e critério de julgamento: {'; '.join(anteriores)}. "
               if anteriores else "É a primeira peça: fixe objeto, valor, data-base e prazos pelos documentos do processo. ")
            + "O modelo é de outro processo: troque tudo o que for daquele caso; o que não estiver no processo fica [CONFERIR: …].")
        RD.gravar_minuta(m)
        pac["em_redacao"] = m["id"]                       # sai da fila só quando o texto fica pronto (falha → ▶️ Continuar)
        N._gravar_json_atomico(arq_pacote(digitos), pac)

    def depois(mid):
        with _PACOTE_TRAVA:
            p2 = ler_pacote(digitos) or {}
            minha = p2.get("em_redacao") == mid and not p2.get("cancelado_em")
            if p2.get("fila") and minha:
                p2["fila"].pop(0)
                p2["feitos"].append(mid)
                p2.pop("em_redacao", None)
                N._gravar_json_atomico(arq_pacote(digitos), p2)
        RD.mostrar_minuta(mid)
        if minha:                                     # peça de outra rodada não dispara a próxima de novo
            N.em_thread(proxima_peca_pacote, digitos)

    RD.processar_minuta(m["id"], f"Peça {ordem} de {total}: {rotulo_peca(peca)[:40]}", depois=depois)


@FP.pesado("pré-parecer", processo=lambda digitos, modalidade="": digitos, botao="lq:", paralelo=True)
def pre_parecer(digitos, modalidade=""):
    """🔎 Confere a instrução (e as minutas do pacote, se houver) contra o checklist da modalidade e o banco de
    exigências (.claude/commands/pre-parecer.md) e mostra o que falta."""
    arq = sei_unidades.raiz() / "minutas" / "licitacao" / f"{digitos}_preparecer.json"
    arq.parent.mkdir(parents=True, exist_ok=True)
    pac = ler_pacote(digitos) or {}
    base = {"modalidade": PACOTES.get(modalidade, (modalidade,))[0] if modalidade else "",
            "minutas": [str(RD.caminho_minuta(mid)) for mid in pac.get("feitos", []) if RD.caminho_minuta(mid).exists()]}
    numero = N.modulo_resumo().formatar_numero(digitos)
    painel = N.Painel(f"Pré-parecer de {numero}", "🔎")
    painel.atualizar(None, etapa="🧠 A IA está conferindo a instrução contra o banco de exigências…",
                     detalhe="costuma levar de 2 a 6 min", forcar=True)

    def alvo():
        try:
            with RT.trava_processo(numero):
                vigente = RT.SaidaVigente(arq)
                try:
                    r = _pre_parecer_avulso(numero, base, painel)
                    mensagem = texto_pre_parecer(numero, r)
                    N._gravar_json_atomico(arq, r)
                except (OSError, ValueError) as erro:
                    vigente.restaurar()
                    painel.concluir(str(erro), "⚠️")
                    return
                except BaseException:
                    vigente.restaurar()
                    raise
            painel.concluir("Pré-parecer pronto: o resultado está na mensagem abaixo.")
            N.enviar(mensagem, html=True)
        finally:
            N.tarefa_atual().liberar()

    if not N.tarefa_atual().ocupar("pré-parecer", painel):
        return
    N.em_thread(alvo, _entregar_tarefa=True)


def _pre_parecer_avulso(numero, base, painel):
    pasta = AN.pasta_do_processo(numero)
    entradas = AN.entradas_processo_avulso(numero, pasta)
    entradas.append((N.BASE / "modelos/gercon/guias", "modelos/gercon/guias", N.BASE))
    aprendidas = "estado/banco_exigencias_aprendidas.md"
    entradas.append((sei_unidades.raiz() / aprendidas, aprendidas, sei_unidades.raiz()))
    insumo = {**base, "minutas": []}
    for nome in base["minutas"]:
        arquivo = Path(nome)
        if arquivo.parent != RD.pasta_minutas() or arquivo.name.split("_", 1)[0] != so_digitos(numero):
            raise ValueError("Minuta fora do recorte do pré-parecer.")
        relativo = f"minutas/{arquivo.name}"
        entradas.append((arquivo, relativo, RD.pasta_minutas()))
        insumo["minutas"].append(relativo)
    instr = AN.instrucao_de("pre-parecer.md", f"{numero} insumos.json", pasta, recorte=True)
    with AN.admitir_ia("conferencia", interativo=True, pasta=pasta, item=numero) as d:
        arquivos = AN.executar_arquivos_avulsos(numero, instr, "conferencia", entradas, ("resultado.json",),
                                               painel=painel, insumos_json={"insumos.json": insumo},
                                               orientacao_saida="Leia modalidade e minutas em insumos.json.", **AN.opcoes_ia_avulsa(d))
        r = json.loads(arquivos["resultado.json"])
        if not _pre_parecer_valido(r) or N.tarefa_interrompida():
            raise ValueError("A tarefa terminou sem gravar um pré-parecer válido e completo.")
        r["minutas"] = base["minutas"]
        if base["modalidade"]:
            r["modalidade"] = base["modalidade"]
        AN.marcar_ia_ok(d)
    return {**r, **AN.metadados_ia_avulsa()}



def _pre_parecer_valido(r):
    if not isinstance(r, dict):
        return False
    for k in ("valores", "pranchas", "feito_em", "modalidade", "modalidade_motivo", "resumo"):
        if r.get(k) is None:
            r.pop(k, None)
    itens = r.get("itens")
    valores = r.get("valores", [])
    if isinstance(valores, list):
        for v in valores:
            if isinstance(v, dict) and v.get("valor") is None:
                v.pop("valor", None)
    return (isinstance(itens, list) and bool(itens)
            and all(isinstance(i, dict) and i.get("situacao") in ("ok", "falta", "conferir")
                    and isinstance(i.get("exigencia"), str) and bool(i["exigencia"].strip()) for i in itens)
            and isinstance(valores, list)
            and all(isinstance(v, dict) and isinstance(v.get("valor", ""), str) for v in valores)
            and all(isinstance(r.get(k, ""), str) for k in ("feito_em", "modalidade", "modalidade_motivo", "resumo"))
            and isinstance(r.get("pranchas", []), list))


def texto_pre_parecer(numero, r, limite=12):   # 12 de cada grupo cabem numa mensagem (2026-11-26.8)
    itens = r.get("itens") or []
    falta = [i for i in itens if i.get("situacao") == "falta"]
    conferir = [i for i in itens if i.get("situacao") == "conferir"]
    ok = [i for i in itens if i.get("situacao") == "ok"]
    linhas = ["🔎 <b>Pré-parecer</b>", "", str(N.identificacao_processo(numero))]
    if rotulo := AN.rotulo_ia_avulsa(r):
        linhas.append(f"🤖 {N.esc(rotulo)}")
    linhas += (["", f"⚖️ {N.esc(r['modalidade'])}"] if r.get("modalidade") else []) + [
              "", f"❌ Falta: {len(falta)}", f"⚠️ A conferir: {len(conferir)}", f"✅ Ok: {len(ok)}", ""]
    for marca, grupo in (("❌", falta), ("⚠️", conferir)):
        if len(grupo) > limite:
            linhas.append(f"\n{marca} <i>… e mais {len(grupo) - limite} nesta situação</i>")
        for i in grupo[:limite]:
            linhas.append(f"\n{marca} {N.esc(i.get('exigencia', ''))}"
                          + (f"\n📍 {N.esc(i['onde'])}" if i.get("onde") else "")
                          + (f"\n🙋 <i>{N.esc(i['quem_cobra'])}</i>" if i.get("quem_cobra") else "")
                          + (f"\n↳ {N.esc(i['providencia'])}" if i.get("providencia") else "")
                          + (f" ({N.esc(i['fundamento'])})" if i.get("fundamento") else ""))
    valores = {v.get("valor") for v in (r.get("valores") or []) if v.get("valor")}
    if len(valores) > 1:
        linhas += ["", "💰 <b>Valores diferentes entre as peças:</b>"] + \
                  [f"• {N.esc(v.get('peca', ''))}: {N.esc(v.get('valor', ''))}" for v in r["valores"]]
    if r.get("resumo"):
        linhas += ["", f"📝 {N.esc(r['resumo'])}"]
    return "\n".join(linhas)


def _tem(ferramenta):
    import jasei.usuarios as US                  # import tardio: usuarios importa este módulo
    return US.tem_ferramenta(ferramenta)


def tratar_botao_licitacao(acao, resto, msg_id):
    if not _tem("licitacao"):
        N.enviar("🔒 O pacote de instrução e o pré-parecer só existem na caixa da GERCON. Para usá-los, troque de caixa "
               "em 📍 Caixas.")
        return
    partes = resto.split(":")
    digitos = partes[0]
    if not digitos.isdigit():                    # botão forjado: o número vira nome de arquivo (arq_pacote)
        return
    if acao == "lp":
        menu_pacote(digitos, msg_id)
    elif acao == "lm" and len(partes) >= 2 and partes[1] == "cont":
        N.editar(msg_id, "▶️ Continuando o pacote…")
        N.em_thread(proxima_peca_pacote, digitos, partes[2] if len(partes) == 3 else "")
    elif acao == "lm" and len(partes) >= 2 and partes[1] in PACOTES:
        atual = ler_pacote(digitos) or {}
        if atual.get("fila") and not atual.get("cancelado_em"):
            N.enviar("⏳ Já há um pacote em andamento para este processo. Cancele-o antes de começar outro.")
        elif len(partes) >= 3 and partes[2] == "ir":
            N.ESPERAS.pop(N.chat_atual(), None)
            N.em_thread(iniciar_pacote, digitos, partes[1], "")
        else:
            pedir_orientacao_pacote(digitos, partes[1], msg_id)
    elif acao == "lx":
        with _PACOTE_TRAVA:
            pac = ler_pacote(digitos)
            if not pac or len(partes) != 2 or partes[1] != _hash_json_orcamento(pac)[:16]:
                return N.enviar("⚠️ Este botão perdeu a validade. Abra de novo o pacote de instrução.")
            pac["fila"] = []
            pac["cancelado_em"] = datetime.now().isoformat(timespec="minutes")
            N._gravar_json_atomico(arq_pacote(digitos), pac)
        N.editar(msg_id, "✖️ Pacote cancelado. As minutas já redigidas continuam em 📝 Minutas.")
    elif acao == "lq":
        modalidade = (ler_pacote(digitos) or {}).get("modalidade", "")
        N.em_thread(pre_parecer, digitos, modalidade)


EXT_CIVIL = (".xls", ".xlsx", ".xlsm", ".pdf", ".txt", ".csv", ".tsv", ".png", ".jpg", ".jpeg", ".webp")
EXT_PROJETO = (".dwg", ".dxf", ".xls", ".xlsx", ".xlsm", ".csv", ".tsv", ".pdf")
MAX_MEMBRO_ZIP = 200 * 1024 * 1024              # zip de projeto: um arquivo de até 200 MB, 600 MB no total (Pi)
MAX_TOTAL_ZIP = 600 * 1024 * 1024
ORCANDO = set()                                  # processos com 📐 orçamento em andamento (toque duplo)
_TRAVA_ORCANDO = threading.Lock()


def _montagem():
    import importlib
    import sei_montagem
    return sei_montagem if "unittest" in sys.modules else N._recarregar(sei_montagem)


def numero_do_processo(digitos):
    pasta = AN.pasta_do_processo(digitos)
    try:
        return json.loads((pasta / "dados.json").read_text(encoding="utf-8"))["numero"]
    except Exception:
        return _montagem().estado_obra(digitos).get("numero") or digitos


def arquivos_do_projeto(digitos, prontos=False):
    """Anexos do processo guardados pela coleta (DWG, planilhas, PDF) + os mandados ao robô (📐 legenda "orçar").
    prontos=True devolve os que ficaram de fora por serem orçamento pronto (onerado, desonerado, memória)."""
    M = _montagem()
    achados = []
    pasta = AN.pasta_do_processo(digitos)
    try:
        docs = json.loads((pasta / "dados.json").read_text(encoding="utf-8")).get("documentos", []) if pasta else []
    except Exception:
        docs = []
    for d in docs:
        if d.get("riscado") or d.get("tipo") == "cancelado":
            continue
        if o := d.get("original"):
            arquivo = pasta / o
            if arquivo.suffix.lower() in EXT_PROJETO and arquivo.is_file():
                achados.append(arquivo)
    mandados = M.pasta_obra(digitos) / "projeto"
    if mandados.exists():
        achados += sorted(a for a in mandados.rglob("*") if a.is_file() and a.suffix.lower() in EXT_PROJETO)
    return [a for a in dict.fromkeys(achados) if bool(M.papel_do_nome(a.name)) == prontos]   # orçamento pronto não é projeto


def modelos_para_orcar(digitos, *, usar_anterior=True):
    """Planilhas-modelo: a versão aprovada/última do robô, senão as do processo, senão os gabaritos da unidade."""
    M = _montagem()
    est = M.estado_obra(digitos)
    if usar_anterior and est.get("ultima"):
        return {p: Path((est.get("aprovada", {}).get(p) or {}).get("arquivo") or est["ultima"][p]) for p in M.PAPEIS}
    for pasta in [M.pasta_obra(digitos) / "projeto", sei_unidades.raiz() / "modelos" / "gercon" / "orcamento"]:
        m = M.modelos_da_obra(pasta) if pasta.exists() else {}
        if len(m) == 3:
            return m
    return {}


def _resumo_civil(escopo):
    medida = "saldo a executar" if escopo["saldo"] else "quantidades da intervenção"
    grupo = f" · somente grupo {escopo['grupo']}" if escopo.get("grupo") else ""
    if escopo.get("infraestrutura"):
        return f"Infraestrutura · {medida}{grupo} · fonte {escopo['fonte']} · BDI por regime"
    modo = escopo.get("modalidade_bdi") or "a confirmar em Dados da obra"
    return f"{escopo['tipo']} · {medida}{grupo} · fonte {escopo['fonte']} · BDI {modo}"


def _fontes_civis(digitos, numero, est):
    """Retorna as fontes do levantamento civil, ou None para seguir a seleção de infraestrutura."""
    M = _montagem()
    pasta = AN.pasta_do_processo(numero)
    analise = _ler_json_orcamento(pasta / "analise.json") if pasta else {}
    if not AN.acesso_processo_avulso(numero):
        raise EscopoCivilIncompleto(AN.US.NEGADO_RESTRITO)
    dados = _ler_json_orcamento(pasta / "dados.json") if pasta else {}
    mandados = M.pasta_obra(digitos) / "projeto"
    enviados = [a for a in mandados.rglob("*") if a.is_file() and not a.name.startswith("~$")]
    escopo = identificar_escopo_civil(analise, dados.get("documentos") or [], pasta, enviados, est.get("info") or {},
                                      leitor=_texto_documento_recurso)
    if escopo is None:
        est.pop("_escopo_civil", None)
        demanda = analise.get("demanda") or {}
        obra = demanda.get("obra") if isinstance(demanda, dict) else None
        infra_enviada = any(re.search(r"\binfraestrutura\b", M.norm_rotulo(a.stem.replace("_", " "))) for a in enviados)
        if obra == "infraestrutura" or (not obra and infra_enviada):
            import sei_quantitativos_infra as Q
            anexos = arquivos_do_projeto(digitos)
            quadros = [a for a in anexos if Q.quadro(a)]
            if quadros:
                est["_escopo_civil"] = {"infraestrutura": True}
                misto = len(quadros) != len(anexos)
                if misto and (est.get("info") or {}).get("levantamento") != "quadro":
                    raise EscopoCivilIncompleto("Há um quadro de serviços e outros projetos. Se o quadro reunir toda a "
                                                "medição, informe ‘levantamento: quadro’ em Dados da obra.")
                try:
                    est["_escopo_civil"] = Q.escopo(analise, est.get("info") or {})
                except Q.LevantamentoInfraIncompleto as erro:
                    raise EscopoCivilIncompleto(str(erro)) from erro
                if misto:
                    est["_escopo_civil"]["condicoes"].insert(
                        0, "Medição consolidada no quadro conforme Dados da obra. Os desenhos ficam fora da soma.")
                return sorted(quadros)
            if (est.get("info") or {}).get("levantamento") == "quadro":
                est["_escopo_civil"] = {"infraestrutura": True}
                raise EscopoCivilIncompleto("O quadro de serviços informado em Dados da obra está ausente ou ilegível.")
        return None
    manual = _modalidade_bdi_civil([], est.get("info") or {})
    if manual:
        escopo["modalidade_bdi"] = manual
        escopo["fontes_bdi"] = ["Dados da obra"]
    est["_escopo_civil"] = escopo
    fontes = []
    extensoes = EXT_CIVIL
    for doc in dados.get("documentos") or []:
        if doc.get("riscado") or doc.get("tipo") == "cancelado":
            continue
        titulo = M.norm_rotulo(" ".join(str(doc.get(k) or "") for k in
                                      ("titulo", "nome", "tipo", "descricao", "arquivo", "original")))
        if (re.search(r"\b(vantajosidade|cotacao|curva abc|planilha orcamentaria)\b", titulo)
                or re.search(r"\borcamento\b", titulo)
                and not re.search(r"levantamento|remanescente|memorial|quantitativ", titulo)):
            continue
        if not escopo["saldo"] and re.search(r"remanescente|medicao|as built|executado|saldo anterior", titulo):
            continue
        if not re.search(r"levantamento|remanescente|memorial (?:de calculo|de revestimento|quantitativo)|"
                         r"memoria de calculo|quantitativ|hidrossanit|eletric", titulo) and not (
                not escopo["saldo"] and re.search(r"projeto|memorial descritivo|quadro de areas|arquitet|estrutural", titulo)):
            continue
        coletados = [pasta / "documentos" / Path(a).name for a in
                     [doc.get("arquivo"), *(doc.get("imagens") or [])] if a]
        original = Path(doc["original"]) if doc.get("original") else None
        if original and not original.is_absolute():
            original = pasta / original
        if original and original.is_file() and original.suffix.lower() in {".xls", ".xlsx", ".xlsm", ".csv", ".tsv"}:
            coletados = [original]
        elif original and not any(a.is_file() for a in coletados):
            coletados = [original]
        fontes.extend(a for a in coletados if a.is_file() and a.suffix.lower() in extensoes and a.stat().st_size)
    for a in enviados:
        nome = M.norm_rotulo(a.stem.replace("_", " "))
        if not escopo["saldo"] and re.search(r"remanescente|medicao|as built|executado|saldo anterior", nome):
            continue
        if (a.suffix.lower() in extensoes and a.stat().st_size
                and not re.search(r"\b(orcamento|onerado|desonerado|cotacao|curva abc|planilha orcamentaria|vantajosidade)\b", nome)
                and M.papel_do_nome(a.name) in (None, "memoria")):
            fontes.append(a)
    fontes = sorted(set(fontes))
    if (est.get("info") or {}).get("levantamento") == "quadro":
        from sei_quantitativos_infra import quadro
        consolidadas = [a for a in fontes if quadro(a)]
        if not consolidadas:
            raise EscopoCivilIncompleto("O quadro de serviços informado em Dados da obra está ausente ou ilegível.")
        escopo["condicoes"].insert(0, "Quantitativos consolidados no quadro conforme Dados da obra.")
        escopo["quadro_consolidado"] = True
        return consolidadas
    return fontes


@functools.lru_cache(maxsize=128)
def _texto_documento_recurso(arquivo, _estado):
    formato = arquivo.suffix.lower()[1:]
    if formato == "txt":
        return arquivo.read_text(encoding="utf-8", errors="replace"), {}
    if formato == "pdf":
        import pymupdf
        from sei_caixa import TEXTO_MINIMO_PAGINA

        with pymupdf.open(arquivo) as pdf:
            paginas = [p.get_text() for p in pdf]
        paginas_curtas = {i: texto for i, texto in enumerate(paginas, 1) if len(texto.strip()) < TEXTO_MINIMO_PAGINA}
        return "\n\n".join(paginas), paginas_curtas
    from sei_caixa import texto_de_escritorio

    texto = texto_de_escritorio(arquivo.read_bytes(), formato, limite_texto=None)
    if not texto.strip():
        raise ValueError("original textual ilegível")
    return texto, {}


def _pdf_recurso_incompleto(texto, paginas_curtas, *, sem_original, digitalizado):
    from sei_caixa import OCR_ADIADO, SEM_TEXTO, TEXTO_MINIMO_PAGINA

    if any(aviso in texto for aviso in (OCR_ADIADO, SEM_TEXTO, "[OCR parou", "sem texto extraível",
                                        "[Erro ao ler PDF")):
        return True
    partes = re.split(r"^--- página (\d+)\b([^\n]*?) ---[ \t]*\n", texto, flags=re.M)
    lidas = set()
    curtas_sem_ocr = set(paginas_curtas)
    for numero, cabecalho, corpo in zip(partes[1::3], partes[2::3], partes[3::3]):
        pagina = int(numero)
        # A coleta antiga marcava OCR tentado mesmo quando reutilizava o texto nativo curto.
        if (cabecalho.endswith(" (OCR)") and corpo.strip()
                and corpo.split() != paginas_curtas.get(pagina, "").split()):
            curtas_sem_ocr.discard(pagina)
        elif len(corpo.strip()) < TEXTO_MINIMO_PAGINA:
            curtas_sem_ocr.add(pagina)
        lidas.add(pagina)
    if curtas_sem_ocr or (sem_original or digitalizado) and not lidas:
        return True
    aviso = re.search(r"PDF de (\d+) página\(s\) com pouco ou nenhum texto", texto)
    ultima = max(lidas, default=0)
    total = int(aviso[1]) if aviso else ultima
    return len(lidas) != total or ultima != total or 0 in lidas or (
        "pouco ou nenhum texto" in texto and not lidas)


def _documentos_recurso(numero, *, pendencias=None):
    from sei_caixa import FORMATOS_PLANILHA, FORMATOS_TEXTO, MAX_CHARS_ESCRITORIO

    pasta = AN.pasta_do_processo(numero)
    documentos = []
    if pasta:
        dados = _ler_json_orcamento(pasta / "dados.json")
        for doc in dados.get("documentos") or []:
            if doc.get("riscado") or doc.get("tipo") == "cancelado":
                continue
            nome = " ".join(str(doc.get(k) or "") for k in ("titulo", "nome", "tipo", "descricao", "assunto"))
            arquivo = str(doc.get("arquivo") or "")
            nome = nome.strip() or arquivo
            documento = doc.get("ordem") or doc.get("id") or arquivo
            textos = [nome]
            texto_coletado = ""
            original = Path(doc["original"]) if doc.get("original") else None
            if original:
                original = pasta / original
            formato = str(doc.get("formato") or (original.suffix[1:] if original else "")).lower()
            tipo = doc.get("tipo")
            conversao_pendente = doc.get("conversao_pendente") or tipo == "nao_lido"
            original_lido = pdf_lido = False
            estado_original = estado_coletado = None
            paginas_curtas = {}
            coletado = pasta / "documentos" / Path(arquivo).name if arquivo else None
            for arq in dict.fromkeys(a for a in (coletado, original) if a is not None):
                converter = (conversao_pendente and arq == original
                             and arq.suffix.lower()[1:] in FORMATOS_TEXTO + FORMATOS_PLANILHA)
                if (not converter and arq.suffix.lower() not in {".txt", ".pdf"}) or not arq.is_file():
                    continue
                pdf = arq.suffix.lower() == ".pdf"
                try:
                    st = arq.stat()
                    estado = st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
                    if arq == original:
                        estado_original = estado
                    if arq == coletado:
                        estado_coletado = estado
                    texto, curtas = _texto_documento_recurso(arq, estado)
                except (OSError, ValueError, RuntimeError):
                    continue
                if pdf:
                    pdf_lido |= bool(texto.strip() or curtas)
                    paginas_curtas.update(curtas)
                elif arq == coletado and not converter:
                    texto_coletado = texto
                    if formato in FORMATOS_TEXTO:
                        marca = f"[Documento {formato.upper()} convertido em texto pelo robô]\n"
                        corpo = texto.partition(marca)[2] if marca in texto else texto
                        if len(corpo.removesuffix("\n")) >= MAX_CHARS_ESCRITORIO:
                            conversao_pendente = True
                            continue
                    if "[… planilha cortada:" in texto:
                        conversao_pendente = True
                        continue
                    if "[Erro ao ler PDF" in texto or conversao_pendente or tipo == "nao_abriu":
                        continue
                original_lido |= bool(converter)
                if texto.strip():
                    textos.append(texto)
            if pendencias is not None and not doc.get("desenho"):
                problema = None
                pdf = formato == "pdf" or tipo in {"pdf", "pdf_processo", "digitalizado"} or (
                    coletado is not None and coletado.suffix.lower() == ".pdf")
                if (tipo == "nao_abriu" or _pdf_recurso_incompleto(
                        texto_coletado, paginas_curtas, sem_original=pdf and not pdf_lido,
                        digitalizado=tipo == "digitalizado")):
                    problema = "documento não abriu ou PDF com páginas sem texto legível"
                elif conversao_pendente and not original_lido or len(textos) == 1:
                    problema = f"original {formato.upper()} ilegível ou incompleto" if formato else "leitura incompleta"
                if problema:
                    pendencias.append({"tipo": "a_confirmar", "documento": documento,
                                       "trecho": f"{nome} — {problema}. Confira o documento.",
                                       "estado_leitura": [estado_coletado, estado_original]})
            documentos.append((documento, "\n\n".join(textos)))
    return documentos


def _recursos_processo(numero):
    from sei_normas_edificacao import confirmar_recurso, identificar_recurso

    pendencias = []
    origem = identificar_recurso(_documentos_recurso(numero, pendencias=pendencias))
    if pendencias:
        return confirmar_recurso({**origem, "tipo": "nao_confirmado",
                                 "evidencias": [*pendencias, *origem["evidencias"]]}, {})
    return origem


_recursos_civis = _recursos_processo


def _origem_do_orcamento(numero, info, detectar):
    from sei_normas_edificacao import confirmar_recurso, identificar_documentos_recurso

    origem = confirmar_recurso(None, info)
    if origem.get("confirmado_no_formulario"):
        return {**origem, **identificar_documentos_recurso(_documentos_recurso(numero))}
    return confirmar_recurso(detectar(numero), info)


def _chave_confirmacao_recurso(origem):
    registros = sorted(_hash_json_orcamento(e) for e in origem.get("evidencias", []))
    return _hash_json_orcamento(registros)[:12]


def _pedir_confirmacao_recurso(digitos, origem):
    from sei_normas_edificacao import recorte_evidencia_recurso

    chave = _chave_confirmacao_recurso(origem)
    botoes = [N.b(rotulo, f"op:fonte:{digitos}:{escolha}:{chave}") for escolha, rotulo in
              (("municipal", "Municipal"), ("uniao", "União"), ("misto", "Misto"))]
    linhas = [N.esc(origem["aviso"]), "", "💰 <b>Quem financia a obra?</b>",
              "Para informar origem municipal, toque em Municipal e preencha ✏️ Dados da obra."]
    linhas.extend(f"• Documento {N.esc(str(e['documento']))} — {N.esc(recorte_evidencia_recurso(e['trecho']))}"
                  for e in origem.get("evidencias", []))
    N.enviar("\n".join(linhas), html=True, botoes={"inline_keyboard": [botoes]})


def _confirmar_origem_do_orcamento(digitos, escolha, chave, msg_id):
    from sei_normas_edificacao import ORIGENS_INFORMADAS

    if not digitos or escolha not in ORIGENS_INFORMADAS:
        return
    numero = numero_do_processo(digitos)
    if not AN.acesso_processo_avulso(numero):
        N.enviar(AN.US.NEGADO_RESTRITO)
        return
    M = _montagem()
    with _TRAVA_ORCANDO:
        if digitos in ORCANDO:
            N.enviar("⏳ Já estou orçando este processo. Aguarde o resultado.")
            return
        est = M.estado_obra(digitos)
        info = est.get("info") or {}
        origem = _origem_do_orcamento(numero, info, _recursos_processo)
        if origem["tipo"] != "nao_confirmado" or chave != _chave_confirmacao_recurso(origem):
            N.editar(msg_id, "A origem ou os documentos mudaram. Use o pedido atual de confirmação.")
            if origem["tipo"] == "nao_confirmado":
                _pedir_confirmacao_recurso(digitos, origem)
            return
        if escolha != "municipal":
            est["info"] = {**info, "recurso_informado": escolha}
            est["info"].pop("confirmacao_recurso", None)
            M.gravar_estado_obra(digitos, est)
    if escolha == "municipal":
        tratar_botao_orcar("op", f"inf:{digitos}", msg_id)
        return
    N.editar(msg_id, "✅ Origem do recurso gravada em Dados da obra. Remontando o orçamento…")
    N.em_thread(orcar_projeto, digitos)


def _incluir_previa(digitos, linhas, teclado):
    from jasei import orcamento_automatico as automatico

    faltantes = _arquivos_pendentes(_montagem().pasta_obra(digitos))
    if faltantes:
        linhas.insert(2, "⚠️ Envio incompleto. Para retomar a prévia automática, reenvie " +
                      N.esc(", ".join(sorted(faltantes)[:6])) + ".")
        return
    reg = automatico.situacao(digitos)
    estado = reg.get("estado")
    if estado == "previa":
        rev = reg["rev"]
        aviso = f"📂 Prévia automática R{rev} disponível para conferência."
        abertas = reg.get("cotacoes")
        if type(abertas) is int and abertas > 0:
            aviso += " " + N.plural(abertas, "cotação aberta", "cotações abertas") + "."
        linhas.insert(2, aviso)
        teclado.insert(0, [N.b(f"📂 Abrir prévia R{rev}", f"op:previa:{digitos}:{rev}")])
    elif estado == "pendente":
        linhas.insert(2, "⚠️ " + N.esc(reg.get("motivo") or "Faltam dados para montar a prévia."))
    elif estado == "executando":
        aviso = "⏳ Montagem automática em andamento."
        if reg.get("progresso"):
            aviso += " " + automatico.texto_progresso(reg["progresso"])
        linhas.insert(2, aviso)
    elif estado in ("aguardando", "erro_temporario"):
        aviso = reg.get("motivo") or ("Falha temporária na montagem." if estado == "erro_temporario"
                                     else "Aguardando uma nova tentativa.")
        quando = reg.get("retomar_em")
        try:
            hora = datetime.fromtimestamp(quando) if isinstance(quando, (int, float)) else None
        except (OSError, OverflowError, ValueError):
            hora = None
        prazo = f"a partir de {hora:%d/%m às %H:%M}" if hora and hora > datetime.now() else "na próxima rodada livre"
        linhas.insert(2, f"⏳ {N.esc(aviso)} A fila tentará de novo {prazo}.")
    elif estado == "falha":
        linhas.insert(2, "⚠️ A montagem parou após tentativas repetidas. Confira os arquivos e toque em Orçar.")
    if reg.get("chave") and (estado == "previa" or reg.get("selo_levantamento")):
        codigo, pendencias = automatico.medicoes_para_conferencia(digitos)
        if pendencias:
            legenda = N.plural(len(pendencias), "linha pendente", "linhas pendentes")
            teclado.insert(int(estado == "previa"), [N.b(f"📋 Conferir levantamento · {legenda}",
                                                        f"op:medicoes:{digitos}:{codigo}")])


def _enviar_medicoes(digitos, codigo):
    from jasei import orcamento_automatico as automatico
    from sei_planilha_edificacao import relatorio_medicoes

    if not _tem("orcamento") or not re.fullmatch(r"[0-9]{14}", digitos):
        return
    aviso = "O levantamento mudou ou está indisponível. Abra Orçar projeto novamente."
    atual, pendencias = automatico.medicoes_para_conferencia(digitos)
    if not pendencias or atual != codigo:
        return N.enviar(aviso)
    with tempfile.TemporaryDirectory() as tmp:
        planilha = relatorio_medicoes(Path(tmp) / "Pendencias_do_levantamento.xlsx", pendencias)
        if N.tarefa_interrompida() or automatico.medicoes_para_conferencia(digitos)[0] != codigo:
            return N.enviar(aviso)
        N.enviar_arquivo(planilha, f"📋 {numero_do_processo(digitos)} · Confira as medições na aba Pendências. "
                         "Corrija o levantamento de origem antes de refazer o orçamento.")


def _botao_modelo(digitos, infra):
    tipo = "infra" if infra else "civil"
    return N.b("📋 Modelo de quantitativos", f"op:modelo:{digitos}:{tipo}")


def _enviar_modelo(digitos, infra):
    from sei_modelo_quantitativos import modelo_quantitativos, nome_modelo
    numero = numero_do_processo(digitos)
    if so_digitos(numero) != digitos or not AN.acesso_processo_avulso(numero):
        return N.enviar(AN.US.NEGADO_RESTRITO)
    with tempfile.TemporaryDirectory() as tmp:
        modelo = modelo_quantitativos(Path(tmp) / nome_modelo(infra), infra=infra)
        N.enviar_arquivo(modelo, "Preencha uma linha por serviço e local. Informe Projeto para o escopo integral "
                         "ou Saldo para o remanescente. Use as quantidades medidas, sem preços. "
                         f"Devolva a planilha com a legenda orçar automático {numero}")


def _entregar_planilhas(numero, r):
    for papel in _montagem().PAPEIS:
        N.enviar_arquivo(r["planilhas"][papel], f"💰 {numero} · R{r['rev']} · {papel}")
    jpr = r.get("justificativa_preco_referencial")
    if jpr:
        N.enviar_arquivo(jpr, f"📄 {numero} · R{r['rev']} · Justificativa do Preço Referencial (rascunho)")


def abrir_previa(digitos, rev=None):
    """Entrega sob pedido. Um botão vencido não dispara um cálculo novo."""
    from jasei import orcamento_automatico as automatico

    if not _tem("orcamento") or not re.fullmatch(r"[0-9]{14}", digitos):
        return
    with _TRAVA_ORCANDO:
        if digitos in ORCANDO:
            return N.enviar("⏳ Já estou orçando este processo. Acompanhe em Orçar projeto.")
        ORCANDO.add(digitos)
    try:
        numero = numero_do_processo(digitos)
        if so_digitos(numero) != digitos or not AN.acesso_processo_avulso(numero):
            return N.enviar(AN.US.NEGADO_RESTRITO)
        resultado = automatico.previa_vigente(digitos, rev)
        if resultado:
            _entregar_planilhas(numero, resultado)
            if not resultado.get("escopo_civil"):
                _, _, frase = escopo_do_orcamento(digitos, _montagem().estado_obra(digitos))
                resultado["escopo_texto"] = frase
            return _enviar_orcamento(numero, resultado, {}, digitos)
        if rev is not None:
            return N.enviar("⚠️ A prévia mudou ou não está mais disponível. Abra Orçar projeto novamente.",
                            botoes={"inline_keyboard": [[N.b("📐 Orçar projeto", f"op:ini:{digitos}")]]})
        return _orcar_projeto(digitos)
    finally:
        with _TRAVA_ORCANDO:
            ORCANDO.discard(digitos)


def _menu_civil(digitos, numero, fontes, est, msg_id):
    from sei_levantamento_edificacao import _FALTA_LEVANTAMENTO

    escopo = est["_escopo_civil"]
    titulo = "Orçar infraestrutura por quantitativos" if escopo.get("infraestrutura") else "Orçar edificação"
    linhas = [f"📐 <b>{titulo}</b>", N.identificacao_processo(numero),
              N.esc(_resumo_civil(escopo)), N.esc(escopo["pedido"]),
              f"📎 {N.plural(len(fontes), 'arquivo local de levantamento', 'arquivos locais de levantamento')}"]
    linhas.extend(f"Conferir · {N.esc(c[:150])}" for c in escopo.get("condicoes", [])[:4])
    linhas.extend(f"• {N.esc(a.name)}" for a in fontes[:12])
    if not fontes:
        linhas.append(_FALTA_LEVANTAMENTO if escopo["saldo"] else "Envie o projeto ou o quadro de quantitativos da intervenção.")
    elif est.get("rev"):
        linhas.append(f"Última revisão R{est['rev']}.")
    for chave, valor in (est.get("info") or {}).items():
        if chave in ("obra", "prazo", "equipe", "canteiro", "data_base"):
            linhas.append(f"• {N.esc(chave)} · {N.esc(_info_txt(valor))}")
    teclado = [[N.b("✏️ Dados obra", f"op:inf:{digitos}"), N.b("✖️ Cancelar", f"op:x:{digitos}")]]
    teclado.insert(0, [_botao_modelo(digitos, escopo.get("infraestrutura"))])
    if fontes:
        teclado.insert(0, [N.b("▶️ Orçar", f"op:ok:{digitos}")])
    _incluir_previa(digitos, linhas, teclado)
    kwargs = {"html": True, "botoes": {"inline_keyboard": teclado}}
    if msg_id:
        N.editar(msg_id, "\n".join(linhas), **kwargs)
    else:
        N.enviar("\n".join(linhas), **kwargs)


def menu_orcar(digitos, msg_id=None):
    M = _montagem()
    est = M.estado_obra(digitos)
    numero = numero_do_processo(digitos)
    try:
        fontes = _fontes_civis(digitos, numero, est)
    except EscopoCivilIncompleto as erro:
        return N.enviar(str(erro), botoes={"inline_keyboard": [[N.b("✏️ Dados obra", f"op:inf:{digitos}")]]})
    if fontes is not None:
        return _menu_civil(digitos, numero, fontes, est, msg_id)
    arqs, mods = arquivos_do_projeto(digitos), modelos_para_orcar(digitos)
    linhas = ["📐 <b>Orçar projeto</b>\n", N.identificacao_processo(numero_do_processo(digitos)) + "\n",
              *([("🔄 Revisão nova sobre a versão " + ("aprovada pelo orçamentista" if est.get("aprovada") else
                                                      f"R{est.get('rev')}, que preparei") + ".")] if est.get("rev") else []),
              f"\n📎 <b>Arquivos do projeto ({len(arqs)})</b>\n"]
    linhas += [f"• {N.esc(a.name)}" for a in arqs[:15]] + ([f"… e mais {len(arqs) - 15}"] if len(arqs) > 15 else [])
    if not arqs:
        linhas.append("Não encontrei DWG, planilha nem PDF de projeto no processo. Mande os arquivos aqui com a legenda "
                      f"<code>orçar {N.esc(numero_do_processo(digitos))}</code>.")
    prontos = arquivos_do_projeto(digitos, prontos=True)
    if prontos:
        linhas.append(f"ℹ️ Ficam fora da medição, por serem orçamento pronto ({len(prontos)}): "
                      + ", ".join(N.esc(a.name) for a in prontos[:6]) + (" …" if len(prontos) > 6 else ""))
    linhas.append("\n📊 <b>Planilha-modelo</b>\n")
    linhas += [f"• {p}: {N.esc(m.name)}" for p, m in mods.items()] or [
        "Nenhuma. Peça ao administrador para pôr as planilhas onerada, desonerada e a memória de um orçamento anterior "
        "em <code>modelos/gercon/orcamento</code>."]
    if mods.get("onerado"):
        try:
            with tempfile.TemporaryDirectory() as tmp:
                prem = M.premissas_do_modelo(M._para_xlsx_modelo(mods["onerado"], tmp))
        except Exception as e:
            prem = []
            N.evento("erro", onde="premissas do modelo", erro=repr(e)[:200])
        if prem:
            linhas.append("\n📋 <b>Premissas que vêm da planilha-modelo</b> (confira; podem ser mudadas na planilha depois)")
            linhas += [f"• {N.esc(n)}: {str(v).replace('.', ',')}" for n, v in prem]
    info = {k: v for k, v in (est.get("info") or {}).items() if v is not None}
    linhas.append("\n📝 <b>Informações da obra</b> " + ("(informadas por você; o resto vem da planilha-modelo)" if info else
                  "(nenhuma informada: vale tudo da planilha-modelo; para informar, toque em 📝 Dados da obra)"))
    linhas += [f"• {N.esc(k)}: {N.esc(_info_txt(v))}" for k, v in info.items()]
    linhas.append("\nMeço o projeto, confiro com as quantidades do projetista e preencho só as abas de levantamento. "
                  "Leva alguns minutos. <b>Nada vai ao SEI</b> sem a sua confirmação.")
    pode = bool(arqs and mods)
    teclado = ([[N.b("▶️ Orçar", f"op:ok:{digitos}"), N.b("✏️ Dados obra", f"op:inf:{digitos}")],
                [N.b("✖️ Cancelar", f"op:x:{digitos}")]] if pode
               else [[N.b("✏️ Dados obra", f"op:inf:{digitos}"), N.b("✖️ Cancelar", f"op:x:{digitos}")]])
    teclado.insert(-1, [_botao_modelo(digitos, True)])
    _incluir_previa(digitos, linhas, teclado)
    texto = "\n".join(x for x in linhas if x)
    if msg_id:
        N.editar(msg_id, texto, html=True, botoes={"inline_keyboard": teclado})
    else:
        N.enviar(texto, html=True, botoes={"inline_keyboard": teclado})


def _info_txt(v):
    return ("sim" if v else "não") if isinstance(v, bool) else str(v).replace(".", ",")


FORM_INFO_OBRA = ("📝 <b>Informações da obra</b>\nCopie o modelo abaixo, preencha e mande de volta (um campo por linha). "
                  "Deixe em branco o que for igual à planilha-modelo: vira premissa e aparece no aviso do orçamento.\n"
                  "<code>obra: \nprazo: \n"
                  "data-base: \norigem do recurso: \ndata do edital: \nbdi: \naterro: \nbrita: \ncascalho: \ncbuq: \nlocal: \nbl simples: \nbl dupla: \n"
                  "bl tripla: \nlaudos: \ntrafego: \neiv: \nvala: \nlargura vala: \nescopo: </code>\nPrazo em meses; "
                  "distâncias de transporte em km; BDI em %; laudos, tráfego e EIV (estudo de impacto de vizinhança): "
                  "sim ou não (“não” zera a seção nas PRELIMINARES).\n"
                  "Vala: largura do fundo da vala proporcional ao tubo, como o projetista (ex.: <code>vala: 1,5 x Dext</code>, "
                  "1,5 vez o diâmetro externo).\n"
                  "Largura vala: largura fixa do fundo da vala em metros (ex.: <code>largura vala: 1,20</code>). "
                  "Use só uma das duas.\n"
                  "Escopo opcional: tudo ou remanescente. Deixe vazio para ler a demanda.\n"
    "Origem do recurso: municipal, união ou misto.\n"
                  "Escopo: <code>tudo</code> (obra nova: orça tudo o que o projeto traz) ou <code>remanescente</code> "
                  "(só o que não foi executado). Vale mais que a análise do processo.")


FORM_INFO_CIVIL = (
    "📝 <b>Dados da edificação</b>\n"
    "Preencha prazo em meses. Repita as linhas de equipe e canteiro para cada recurso. "
    "As tabelas usam a edição mais recente. Competência anterior exige justificativa em Decisões.\n"
    "<code>obra: \nintervenção: \nprazo: \ndata-base: \norigem do recurso: \ndata do edital: \nmodalidade bdi: \nescopo: \n"
    "levantamento: \nequipe: \ncanteiro: </code>\n"
    "Em levantamento, use quadro se a planilha já consolidar as medições dos demais projetos. "
    "Se a intervenção estiver indefinida, informe obra nova, reforma, manutenção, ampliação, demolição ou retomada.\n"
    "Escopo opcional: tudo ou remanescente. Deixe vazio para ler a demanda.\n"
    "Origem do recurso: municipal, união ou misto.\n"
    "Equipe: descrição | horas por mês | pessoas. Canteiro: descrição | unidades por mês."
)


FORM_INFO_QUADRO = (
    "📝 <b>Infraestrutura por quantitativos</b>\n"
    "Use prazo em meses e data-base em AAAA-MM. Para informar BDI, registre os percentuais normal e reduzido "
    "separados por |, a competência e a origem do demonstrativo.\n"
    "<code>obra: \nprazo: \ndata-base: \norigem do recurso: \ndata do edital: \nescopo: \n"
    "levantamento: \nbdi onerado: \nbdi desonerado: \ndata bdi: \nfonte bdi: \nequipe: \ncanteiro: </code>\n"
    "Em levantamento, use quadro quando as quantidades já incluírem todos os desenhos. "
    "Equipe usa descrição | horas por mês | pessoas. Canteiro usa descrição | unidades por mês."
)


def _formulario_civil(digitos, est):
    try:
        return _fontes_civis(digitos, numero_do_processo(digitos), est) is not None
    except EscopoCivilIncompleto:
        return True


def gravar_info_obra(digitos, texto):
    M = _montagem()
    with _TRAVA_ORCANDO:                # o orçamento em andamento grava o estado no fim: o formulário se perderia
        if digitos in ORCANDO:
            N.enviar("⏳ Estou refazendo o orçamento deste processo. Mande as informações de novo quando a revisão chegar.")
            return
        botao = f"op:inf:{digitos}"
        if not US.permitido(US.nivel_de(N.chat_atual()), botao=botao):
            return US.avisar_bloqueio(botao)
        est = M.estado_obra(digitos)
        civil = _formulario_civil(digitos, est)
        quadro = (est.get("_escopo_civil") or {}).get("infraestrutura")
        if quadro:
            novo, erros = M.ler_info(texto, civil=True, quadro_infra=True)
        else:
            novo, erros = M.ler_info(texto, civil=True) if civil else M.ler_info(texto)
        if not erros:
            info = {**(est.get("info") or {}), **novo}
            est["info"] = {k: v for k, v in info.items() if v is not None}
            M.gravar_estado_obra(digitos, est)
    if erros:
        N.enviar("⚠️ Mantive os dados anteriores. Corrija " + N.esc(", ".join(erros)) +
                 " e reenvie o formulário completo.", html=True)
    menu_orcar(digitos)


def sugestoes_do_claude(dir_rev, data_base, *, modalidade=None):
    """Itens e códigos que a planilha-modelo não cobre (.claude/commands/orcar-projeto.md), validados no índice."""
    M = _montagem()
    alvo = M.pedir_sugestoes(dir_rev, data_base)
    vigente = RT.SaidaVigente(alvo)
    painel = N.Painel("Sugestões para o orçamento", "📐")
    publicado = False
    try:
        numero = dir_rev.parent.name
        pasta = AN.pasta_do_processo(numero)
        with AN.admitir_ia("orcamento", interativo=True, pasta=pasta, item=numero) as d:
            origem_recurso = _ler_json_orcamento(dir_rev / "resultado.json").get("origem_recurso")
            sug = _sugestoes_orcamento(dir_rev, painel, decisao=d)
            sug = _validar_sugestoes_orcamento(M, sug, data_base, modalidade=modalidade,
                                               origem_recurso=origem_recurso)
            sug.update(AN.metadados_ia_avulsa())
            N._gravar_json_atomico(alvo, sug, indent=1)
            publicado = True
            AN.marcar_ia_ok(d)
            painel.concluir("Sugestões conferidas.")
            return sug
    except AN.EsperaIA as espera:
        painel.concluir(f"Planilha montada. Sugestões pendentes. {espera}", "⏳")
        raise
    except (OSError, ValueError) as erro:
        painel.concluir(str(erro), "⚠️")
        return {}
    finally:
        if not publicado:
            vigente.restaurar()


def _validar_sugestoes_orcamento(M, sug, data_base, *, modalidade=None, origem_recurso=None, grupo=None):
    if isinstance(sug, dict):
        for k in ("premissas", "pranchas", "resumo"):
            if sug.get(k) is None:
                sug.pop(k, None)
    if (not isinstance(sug, dict) or not isinstance(sug.get("itens_sugeridos"), list)
            or not all(isinstance(i, dict) and isinstance(i.get("descricao"), str) and i["descricao"].strip()
                       for i in sug["itens_sugeridos"])
            or not all(isinstance(sug.get(k, []), list) and all(isinstance(i, dict) for i in sug.get(k, []))
                       for k in ("premissas", "pranchas"))
            or not isinstance(sug.get("resumo", ""), str)
            or N.tarefa_interrompida()):
        raise ValueError("A tarefa terminou sem gravar sugestões válidas para o orçamento.")
    opcoes = {"modalidade": modalidade} if modalidade else {}
    opcoes_validacao = {**opcoes}
    if origem_recurso:
        opcoes_validacao["origem_recurso"] = origem_recurso
    if grupo:
        opcoes_validacao["grupo"] = grupo
    validado = M.validar_sugestoes(sug, data_base, **opcoes_validacao)
    return _precos_por_regime(validado, data_base, **opcoes)


def _ler_json_orcamento(arquivo):
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _indices_das_sugestoes(nomes):
    import sei_tabelas

    for nome in nomes:
        arquivo = Path(nome)
        if arquivo.parent != sei_tabelas.INDICE:
            raise ValueError("Índice fora do recorte do orçamento.")
        if arquivo.is_file():
            yield arquivo, f"tabelas/indice/{arquivo.name}", sei_tabelas.INDICE


def _sugestoes_orcamento(dir_rev, painel, *, decisao, grupo=None):
    numero = dir_rev.parent.name
    if decisao is None:
        raise AN.EsperaIA({"motivo": "Orçamento sem oferta do piloto."}, item=numero)
    if not AN.acesso_processo_avulso(numero):
        raise ValueError(AN.US.NEGADO_RESTRITO)
    pasta = AN.pasta_do_processo(numero)
    pedido = (dict(grupo["pedido"]) if grupo is not None else
              json.loads((dir_rev / "sugestoes_pedido.json").read_text(encoding="utf-8")))
    if grupo is None:
        entradas = AN.entradas_processo_avulso(numero, pasta) + [
            (dir_rev / nome, nome, dir_rev) for nome in ("levantamento.json", "resultado.json")
        ]
        indices = list(_indices_das_sugestoes(pedido.get("indices", [])))
        entradas += indices
    else:
        entradas, indices = grupo["entradas"], grupo["indices"]
    pedido.update(indices=[relativo for _, relativo, _ in indices], levantamento="levantamento.json")
    insumos = {"sugestoes_pedido.json": pedido}
    if grupo is not None:
        pedido["resultado"] = "resultado.json"
        insumos.update({"levantamento.json": pedido["levantamento_dados"], "resultado.json": grupo["resultado"]})
    if "resultado" in pedido:
        pedido["resultado"] = "resultado.json"
    instrucao = AN.instrucao_de("orcar-projeto.md", "sugestoes_pedido.json sugestoes.json", pasta, recorte=True,
                                decisao_piloto=decisao)
    if grupo is not None:
        # 2026-12-09 (dono): o comando legado é usado sem acréscimos fora da retomada por grupos.
        instrucao += (
            "\nUse o recorte do levantamento e do resultado, a planilha-modelo descrita no pedido e as fontes do "
            "processo. Produza sugestões somente para o grupo indicado, dentro de escopo_efetivo. Em drenagem, cubra "
            "redes, ramais, PVs, bocas de lobo e recomposição da vala. Em pavimentacao, cubra pavimentação, "
            "sinalização, restauração e recuperação da pista. Em geral, cubra os demais serviços e as premissas "
            "gerais, como mobilização e administração local. Confira e registre todas as pranchas pertinentes ao "
            'grupo. Se tudo já estiver coberto, grave "itens_sugeridos": [] com o resumo do grupo.'
        )
    arquivos = AN.executar_arquivos_avulsos(
        numero, instrucao, "orcamento", entradas, ("sugestoes.json",), painel=painel,
        insumos_json=insumos, **AN.opcoes_ia_avulsa(decisao))
    return json.loads(arquivos["sugestoes.json"])


def _brl(v):
    return "—" if v is None else f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _precos_por_regime(sug, data_base, *, modalidade=None):
    """Preço onerado e desonerado de cada código sugerido, na data-base da planilha. Sem preço desonerado
    (composição SICRO só publicada onerada), fica "sem referência desonerada": o onerado não vale no desonerado."""
    if modalidade == "retomada_edificacao":
        return _precos_civis_por_regime(sug, data_base)

    import sei_orcamento as O
    import sei_tabelas as T
    from decimal import Decimal, ROUND_DOWN
    from sei_normas_edificacao import preco_tabela

    itens = sug.get("itens_sugeridos") or []
    oficiais = {}
    if any(it.get("cod") and "fonte_validada" not in it for it in itens):
        try:
            ref, _ = O.referencias_padrao()
        except Exception:
            ref = None
        if ref:
            for f, mes in (("SINAPI", data_base.get("SINAPI")), ("SICRO", data_base.get("SICRO")),
                           ("GOINFRA", data_base.get("GOINFRA") or data_base.get("GOINFRA_INFRA"))):
                idx = ref(f, mes) if mes else None
                if idx:
                    oficiais[f] = idx
    indices_validados = {}
    for it in itens:
        if not it.get("cod"):
            continue
        fonte = it.get("fonte_validada")
        categoria = it.get("categoria_validada")
        tabela = it.get("tabela") or ""
        indices = oficiais
        if fonte:
            if categoria is None:
                it.update(preco_onerado=None, preco_desonerado=None)
                continue
            chave = (fonte, it["mes_validado"])
            if chave not in indices_validados:
                indices_validados[chave] = T.indice(*chave)
            tabela = "SINAPI INS." if fonte == "SINAPI" and categoria == "insumo" else fonte
            indices = {O.fonte_da_tabela(tabela): indices_validados[chave]}
        for regime in ("onerado", "desonerado"):
            o = O.oficial_do_item(indices, tabela, str(it["cod"]).strip(), regime, categoria=categoria)
            arredondado = None
            if o:
                registro, fonte_oficial, _ = o
                mediana = registro[3] if fonte_oficial in {"SINAPI", "SICRO"} and len(registro) > 3 else None
                valor = preco_tabela({"fonte": fonte_oficial, "precos": {regime: registro[0]},
                                      "mediana": {regime: mediana}}, regime)
                if valor is not None:
                    arredondado = round(float(valor), 2)
                    if type(mediana) in (int, float) and arredondado > mediana >= 0:
                        arredondado = float(valor.quantize(Decimal("0.01"), rounding=ROUND_DOWN))
            it[f"preco_{regime}"] = arredondado
        if it["preco_onerado"] is not None and it["preco_desonerado"] is None:
            it["situacao"] = (it.get("situacao") or "") + "; sem referência desonerada (cotação ou composição no desonerado)"
    return sug


def _precos_civis_por_regime(sug, data_base):
    from sei_catalogo_edificacao import REGIMES, referencia_sugerida

    indices = {}
    for item in sug.get("itens_sugeridos") or []:
        if not item.get("cod"):
            continue
        consulta = dict(item)
        if item.get("fonte_validada"):
            consulta.update(fonte=item["fonte_validada"], mes=item["mes_validado"],
                            categoria=item["categoria_validada"])
        ref, motivo = referencia_sugerida(consulta, data_base, indices)
        for regime in REGIMES:
            item[f"preco_{regime}"] = ref["precos"][regime] if ref else None
        if motivo:
            item["situacao"] = motivo
        if ref is None:
            for campo in ("fonte_validada", "mes_validado", "categoria_validada", "preco_tabela",
                          "descricao_tabela", "un_tabela"):
                item.pop(campo, None)
            item.update(cod=None, situacao=f"{motivo} (sugerido {consulta['cod']})")
    return sug


LIMITE_ALERTAS = 15
GRUPOS_ALERTA = (("💰", "Preço e conta"), ("📐", "Quantidade"), ("⚠️", "Premissa"))


def _valor_rs(t):
    vals = [float(v.replace(".", "").replace(",", ".")) for v in re.findall(r"R\$\s*([\d.]+,\d{2})", t)]
    return max(vals) if vals else 0.0


def _alertas_orcamento(r):
    """Todos os alertas do orçamento montado (montagem + conferência do onerado e do desonerado), sem repetição,
    como [(emoji do grupo, texto, peso)], do mais importante para o menos: erro de conta ou preço, linha zerada ou
    apagada, depois pelo valor em R$ citado."""
    saida, vistos = [], set()

    def por(grupo, texto, peso):
        if texto not in vistos:
            vistos.add(texto)
            saida.append((grupo, texto, peso))
    sem_tabela = set()
    for a in r.get("alertas") or []:
        txt = re.sub(r"^\[\w+\] ", "", a)
        m = re.match(r"Sem tabela local para (.+?): na conferência", txt)
        if m:
            sem_tabela.add(m[1])
        elif re.match(r"Revisão do projeto|Quantidades herdadas da planilha-modelo", txt):
            por("📐", txt, 0.5)                 # logo abaixo de erro: muda o que foi medido
        elif txt.startswith("Premissa × projetista"):
            por("⚠️", txt, 0.5)
        elif re.search(r"premissa|informado|herdado|RESUMO sem", txt, re.I):
            por("⚠️", txt, 3)
        elif re.search(r"Data-base|BDI|preço|tabela|edição|mediana|cotação|recurso|ART|verba|ISS|fora da ordem|enquadramento",
                       txt, re.I):
            por("💰", txt, 2)
        else:                                   # abas de levantamento: linha, bloco, segmentos
            por("📐", txt, 1 if re.search(r"zerad|apagad|outra obra", txt) else 2)
    if sem_tabela:
        por("💰", f"Sem cópia local de {N.plural(len(sem_tabela), 'tabela vinculada', 'tabelas vinculadas')}: na "
                  "conferência vale o preço guardado na planilha. Confira os vínculos na pasta de tabelas da unidade", 3)
    for a in r.get("nao_coube") or []:
        por("📐", a, 2)
    zeradas = {}
    for c in (r.get("conferencia") or {}).values():
        for a in c.get("achados") or []:
            if a.get("nivel") not in ("erro", "atenção"):
                continue
            m = re.match(r"item ([\d.]+): quantidade 0(\.0)?$", a["texto"])
            if m:
                zeradas.setdefault(a["aba"].strip(), set()).add(m[1])
                continue
            onde = f"{a['aba'].strip()} {a.get('celula') or ''}".strip()
            txt = f"{onde}: {a['texto']}" if onde else a["texto"]
            quant = re.search(r"quantidade|memória|percentual", a["texto"]) and "unitário" not in a["texto"]
            por("📐" if quant else "💰", txt, 0 if a["nivel"] == "erro" else 2)
    for aba, itens in zeradas.items():
        itens = sorted(itens, key=lambda x: [int(p) for p in x.split(".") if p.isdigit()])
        por("📐", f"{aba}: {N.plural(len(itens), 'item', 'itens')} com quantidade zerada ({', '.join(itens[:8])}"
                  f"{' …' if len(itens) > 8 else ''}). Lance o quantitativo do projeto ou retire o item", 1)
    saida.sort(key=lambda x: (x[2], -_valor_rs(x[1])))
    return saida


def texto_alertas_completo(numero, r):
    """Lista completa dos alertas (arquivo .txt), agrupada como no cartão."""
    al = _alertas_orcamento(r)
    linhas = [f"Orçamento R{r.get('rev')} · {numero} · {N.plural(len(al), 'alerta')}"]
    for emo, nome in GRUPOS_ALERTA:
        do_grupo = [t for g, t, _ in al if g == emo]
        if do_grupo:
            linhas += ["", f"{emo} {nome} ({len(do_grupo)})"] + [f"• {t}" for t in do_grupo]
    return "\n".join(linhas) + "\n"


def texto_orcamento(numero, r, sug=None):
    if r.get("modalidade") in MODALIDADES_TABULARES:
        return _texto_orcamento_civil(numero, r)
    l = ([N.esc(r["escopo_texto"])] if r.get("escopo_texto") else []) + [
         f"📐 <b>Orçamento R{r['rev']}</b>\n", N.identificacao_processo(numero)]
    if rotulo := AN.rotulo_ia_avulsa(sug or {}):
        l.append(f"🤖 Sugestões de {N.esc(rotulo)}")
    medicao = r.get("medicao") or {}
    if medicao.get("trechos_executados"):
        metros = f"{medicao['metros_executados']:.2f}".replace(".", ",")
        l.append(f"📏 Execução anterior identificada em {medicao['trechos_executados']} trechos de rede ({metros} m).")
    if medicao.get("herdadas_a_confirmar"):
        l.append(f"⚠️ {medicao['herdadas_a_confirmar']} quantidades vieram do modelo. Confira em ORIGEM e DECISÕES.")
    if medicao.get("erros_leitura"):
        l.append(f"⚠️ {medicao['erros_leitura']} arquivo(s) com erro de leitura. Confira os anexos.")
    if _montagem().impedimentos_juntada(r):
        l.append("⚠️ Prévia para conferência. Os valores ainda dependem de revisão.")
    l += (["", f"📐 <b>{N.esc(r['obra'])}</b>"] if r.get("obra") else []) + [
         "", f"💰 Onerado: <b>{_brl(r.get('total_onerado'))}</b>", f"💰 Desonerado: <b>{_brl(r.get('total_desonerado'))}</b>",
         "", f"🔎 {N.plural(r.get('divergencias', 0), 'divergência')} com o projetista (aba DIVERGÊNCIAS)",
         f"📐 {N.plural(r.get('sem_medida', 0), 'parte')} sem medida própria"]
    conf = r.get("conferencia") or {}
    erros = sum((conf.get(p) or {}).get("erros", 0) for p in conf)
    l.append(f"{'⚠️' if erros else '✅'} Conferência: {N.plural(erros, 'erro')}" +
             ("" if r.get("coerentes", True) else " · onerado, desonerado e memória com entradas diferentes"))
    if r.get("divergencias_normativas"):
        l.append(f"⚠️ {N.plural(len(r['divergencias_normativas']), 'item fora da ordem legal', 'itens fora da ordem legal')} "
                 "(art. 23, § 2º) em Decisões.")
    if r.get("cotacoes_abertas"):
        l.append(f"⏳ {N.plural(r['cotacoes_abertas'], 'cotação aberta', 'cotações abertas')} no Mapa.")
    for papel in ("onerado", "desonerado"):         # cobertura: valor sem preço de referência para conferir
        cob = next((a["texto"] for a in (conf.get(papel) or {}).get("achados") or [] if a.get("aba") == "cobertura"),
                   None)
        if cob:
            l.append(f"ℹ️ {papel.capitalize()}: {N.esc(cob[:300])}")
    comp = r.get("comparativo")
    if comp:
        l.append(f"🔄 Revisão: {len(comp['entram'])} entram, {len(comp['saem'])} saem, {len(comp['mudam'])} mudam "
                 "(aba COMPARATIVO; células trocadas em amarelo)")
    dec = r.get("decididos") or []
    if dec:
        a_decidir = sum(1 for d in dec if d.get("decisao") == "a decidir")
        l.append(f"👤 Decisões do orçamentista: {N.plural(len(dec), 'item calculado', 'itens calculados')} sem todos os "
                 f"dados no projeto, {a_decidir} a decidir. Toque no botão "
                 "abaixo para manter, retirar ou alterar cada um.")
        try:
            antes = {d.get("id") for d in _montagem().estado_obra(re.sub(r"\D", "", numero)).get("decisoes") or []}
        except Exception:
            antes = set()
        voltaram = sum(1 for d in dec if d.get("decisao") == "a decidir" and d.get("id") in antes)
        if voltaram:
            l.append(f"⚠️ {N.plural(voltaram, 'item voltou', 'itens voltaram')} a decidir: o valor que calculei mudou "
                     "mais de 2 % desde a decisão.")
    al = _alertas_orcamento(r)
    if al:
        l.append(f"\n<b>{N.plural(len(al), 'alerta')}</b>, os mais importantes primeiro "
                 "(lista completa na aba AVISOS da planilha)")
        mostrar = al[:LIMITE_ALERTAS]
        for emo, nome in GRUPOS_ALERTA:
            do_grupo = [t for g, t, _ in mostrar if g == emo]
            if do_grupo:
                l.append(f"{emo} <b>{nome}</b>")
                l += [f"• {N.esc(t[:500] if emo == '⚠️' else t[:200])}" for t in do_grupo]
        if len(al) > LIMITE_ALERTAS:
            l.append(f"… e mais {len(al) - LIMITE_ALERTAS}: a lista completa está na aba AVISOS da planilha e no "
                     "arquivo abaixo.")
    itens = (sug or {}).get("itens_sugeridos") or []
    if itens:
        l.append("\nℹ️ <b>Itens sugeridos</b> (ficam fora do orçamento até você aceitar)")
        l += [f"• {N.esc(i.get('descricao', ''))} — {N.esc(str(i.get('quant', '')))} {N.esc(i.get('un', ''))} · "
              f"{N.esc(i.get('cod') or 'sem código')} ({N.esc(i.get('situacao', ''))})"
              + (f" · onerado {_brl(i['preco_onerado'])} · desonerado "
                 + (_brl(i["preco_desonerado"]) if i.get("preco_desonerado") is not None else "sem referência")
                 if i.get("preco_onerado") is not None else "")
              + (f" · {N.esc(i['aviso_normativo'])}" if i.get("aviso_normativo") else "") for i in itens[:8]]
    edicoes = r.get("edicoes") or {}
    db_txt = ", ".join(f"{f} {(d.get('data_base') if isinstance(d, dict) else d)}"
                       for f, d in sorted(edicoes.items())
                       if (d.get("data_base") if isinstance(d, dict) else d)) or r.get("mes_planilha") or "a confirmar"
    transportes = "transportes" in (r.get("classificacao_grupos") or {}).values() or "SICRO" in edicoes
    l.append(f"\n📅 Preveja no edital o índice de reajuste vinculado à data-base do orçamento ({N.esc(db_txt)}) conforme a Lei 14.133/2021, art. 25, § 7º."
             + (" Na atualização de referências de transportes, a IN 004/2026-SEMAD recomenda os índices do DNIT (art. 18, § 1º)."
                if transportes else ""))
    l.append("\nConfira as planilhas abaixo. Se editar, mande de volta aqui com o número do processo na legenda "
             "para virar a versão aprovada.")
    return "\n".join(l)


def _texto_orcamento_civil(numero, r):
    infra = r.get("modalidade") == MODALIDADE_QUADRO_INFRA
    tipo = "infraestrutura" if infra else "edificação"
    linhas = [f"📐 <b>Orçamento de {tipo} R{r['rev']}</b>", N.identificacao_processo(numero)]
    if r.get("escopo_civil"):
        linhas.append(N.esc(_resumo_civil(r["escopo_civil"])))
    if r.get("obra"):
        linhas.append(N.esc(r["obra"]))
    if not r.get("comparaveis"):
        linhas.append("⚠️ Prévia incompleta. Os valores calculados são parciais.")
        if r.get("itens"):
            for regime in ("onerado", "desonerado"):
                com_preco = sum((i.get("custos") or {}).get(regime) is not None for i in r["itens"])
                linhas.append(f"{regime.capitalize()} · {com_preco} de {len(r['itens'])} itens com custo.")
    for regime in ("onerado", "desonerado"):
        total = r[f"total_{regime}"]
        if not r.get("comparaveis") and not total:
            linhas.append(f"{regime.capitalize()} · total pendente")
        else:
            linhas.append(f"💰 {regime.capitalize()} · <b>{_brl(total)}</b>")
    if infra:
        faltam = [reg for reg in ("onerado", "desonerado") if not (r.get("bdi") or {}).get(reg)]
        if faltam:
            campos = " e ".join(f"“bdi {reg}”" for reg in faltam)
            linhas.append(f"Em Dados da obra, preencha {campos} com os percentuais normal | reduzido. "
                          "Inclua “data bdi” (AAAA-MM) e “fonte bdi” com a identificação do demonstrativo.")
    elif r.get("escopo_civil") and not r["escopo_civil"].get("modalidade_bdi") and not r.get("bdi"):
        linhas.append("Em Dados da obra, informe “modalidade bdi: P.U.” ou “modalidade bdi: GLOBAL”.")
    abertas = r.get("cotacoes_abertas", 0)
    if abertas:
        linhas.append(f"⏳ {N.plural(abertas, 'cotação aberta', 'cotações abertas')}. O regime vantajoso ainda não pode ser indicado.")
    elif r.get("vantajoso"):
        linhas.append(f"✅ Regime de menor valor: <b>{r['vantajoso']}</b>.")
    elif r.get("comparaveis"):
        linhas.append("Os regimes têm o mesmo total.")
    else:
        linhas.append("⏳ Faltam dados para comparar os regimes.")
    a_decidir = sum(d.get("decisao") == "a decidir" for d in r.get("decididos", []))
    linhas.append(f"👤 {a_decidir} a decidir · {N.plural(r.get('divergencias', 0), 'divergência')} no levantamento.")
    linhas.extend(f"• {N.esc(a)}" for a in r.get("alertas", [])[:LIMITE_ALERTAS])
    mes = N.esc(r.get("mes_planilha") or "a confirmar")
    linhas.append(f"📅 Preveja no edital o índice de reajuste vinculado à data-base do orçamento ({mes}).")
    linhas.append("Documente a pesquisa e os fornecedores no Mapa. Registre correções de quantidade, tipo de BDI "
                  "e justificativa em Orçamento. Devolva o arquivo com o número do processo na legenda e confirme a revisão.")
    return "\n".join(linhas)


def _enviar_orcamento(numero, r, sug, digitos):
    """Cartão do orçamento montado + arquivo com todos os alertas quando passam do limite do cartão."""
    dec = r.get("decididos") or []
    # sem total em R$: itens que mexem nas mesmas linhas (área e espessura) contariam duas vezes
    a_dec = sum(1 for d in dec if d.get("decisao") == "a decidir")
    acoes = ([N.b(f"👤 Decisões ({N.plural(len(dec), 'item', 'itens')} · {a_dec} a decidir)", f"od:lst:{digitos}:1")]
             if dec else [])
    impedimentos = _montagem().impedimentos_juntada(r)
    if impedimentos:
        acoes.append(N.b("📐 Revisar projeto", f"op:ini:{digitos}"))
    else:
        acoes.append(N.b("📎 Juntar ao SEI", f"oj:sei:{digitos}"))
    origem = r.get("origem_recurso") or {}
    aviso = origem.get("aviso")
    oferecer_origem = bool(aviso) and origem.get("tipo") == "nao_confirmado" and AN.acesso_processo_avulso(numero)
    cartao = dict(r, alertas=[a for a in r.get("alertas", []) if not a.endswith(aviso)]) if aviso else r
    texto = texto_orcamento(numero, cartao, sug)
    if impedimentos:
        texto += "\n\n🔒 Antes da juntada, resolva " + N.esc(" e ".join(impedimentos)) + "."
    if aviso and not oferecer_origem:
        texto += "\n\n" + N.esc(aviso)
    N.enviar(texto, html=True,
           botoes=CM._filtrar([[x] for x in acoes] + [[N.b("🗂️ Cartão", f"pc:{digitos}"), N.b("🏠 Início", "aj:inicio")]]))
    if len(_alertas_orcamento(r)) > LIMITE_ALERTAS:
        try:
            arq = Path(r["planilhas"]["onerado"]).parent / "alertas.txt"
            arq.write_text(texto_alertas_completo(numero, r), encoding="utf-8")
            N.enviar_arquivo(arq, f"📎 Alertas do orçamento R{r['rev']} (lista completa)")
        except (OSError, KeyError) as e:
            N.evento("erro", onde="alertas do orçamento", erro=repr(e)[:200])
    if oferecer_origem:
        _pedir_confirmacao_recurso(digitos, origem)


def orcar_projeto(digitos):
    with _TRAVA_ORCANDO:
        if digitos in ORCANDO:
            N.enviar("⏳ Já estou orçando este processo. Aguarde o resultado antes de pedir de novo.")
            return
        ORCANDO.add(digitos)
    try:
        _orcar_projeto(digitos)
    finally:
        with _TRAVA_ORCANDO:
            ORCANDO.discard(digitos)


ESCOPOS = {"tudo": "obra nova (tudo o que o projeto traz)",
           "remanescente": "remanescente (só o que não foi executado)", "parcial": "parcial",
           "a confirmar": "a confirmar"}


def escopo_do_orcamento(digitos, est):
    """(escopo, o_que_entra, frase para o servidor): o do formulário "✏️ Informar dados da obra" vale mais que o
    `demanda` da análise do processo; sem nenhum, None (obra nova), dito como premissa (task 12)."""
    info = (est or {}).get("info") or {}
    if info.get("escopo") in ESCOPOS:
        return info["escopo"], None, f"🎯 Escopo: {ESCOPOS[info['escopo']]} — informado no formulário."
    pasta = AN.pasta_do_processo(numero_do_processo(digitos))
    try:                                                # análise ilegível ou malformada: sem escopo, nunca cai
        dem = json.loads((pasta / "analise.json").read_text(encoding="utf-8")).get("demanda")
    except Exception:
        dem = None
    dem = dem if isinstance(dem, dict) else {}
    bruto = dem.get("escopo") if isinstance(dem.get("escopo"), str) else ""
    esc_ = bruto if bruto in ESCOPOS else None
    if not esc_:
        if bruto == "não se aplica":
            return None, None, ("🎯 Escopo: obra nova (premissa) — A análise do processo marcou que o escopo não "
                                "se aplica a este pedido; considerei obra nova, orçando tudo o que o projeto traz.")
        return None, None, ("🎯 Escopo: obra nova (premissa) — O processo não diz se é obra nova ou "
                            "remanescente: considerei obra nova, orçando tudo o que o projeto traz.")
    o_que = dem.get("o_que_entra") if isinstance(dem.get("o_que_entra"), str) else None
    nome = f"parcial ({o_que})" if esc_ == "parcial" and o_que else ESCOPOS[esc_]
    fonte = dem.get("fonte") if isinstance(dem.get("fonte"), str) and dem.get("fonte") else "sem fonte"
    return esc_, o_que, f"🎯 Escopo: {nome} — da análise do processo: {fonte}."


def _orcar_projeto(digitos):
    M = _montagem()
    numero = numero_do_processo(digitos)
    if not AN.acesso_processo_avulso(numero):
        return N.enviar(AN.US.NEGADO_RESTRITO)
    est = M.estado_obra(digitos)
    try:
        fontes = _fontes_civis(digitos, numero, est)
    except EscopoCivilIncompleto as erro:
        return N.enviar(str(erro), botoes={"inline_keyboard": [[N.b("✏️ Dados obra", f"op:inf:{digitos}")]]})
    if fontes is not None:
        from sei_levantamento_edificacao import _FALTA_LEVANTAMENTO

        escopo_civil = est["_escopo_civil"]
        if not fontes:
            N.enviar(_FALTA_LEVANTAMENTO if escopo_civil["saldo"] else "Envie o projeto ou o quadro de quantitativos da intervenção.")
            return
        modelos = [] if escopo_civil.get("infraestrutura") else _modelos_civis()
        return _orcar_projeto_por_etapas(M, digitos, numero, fontes, modelos, est, None,
                                        "retomada_edificacao", None, _resumo_civil(escopo_civil))
    arqs, mods = arquivos_do_projeto(digitos), modelos_para_orcar(digitos)
    if not arqs or not mods:
        N.enviar("📐 Faltam os arquivos do projeto ou a planilha-modelo. Toque em 📐 Orçar projeto de novo para ver o que falta.")
        return
    escopo, o_que_entra, frase_escopo = escopo_do_orcamento(digitos, est)
    origem_recurso = _origem_do_orcamento(numero, est.get("info"), _recursos_processo)
    est = {**est, "_origem_recurso": origem_recurso}
    ass = _assinatura_orcamento(arqs, est, escopo)
    return _orcar_projeto_por_etapas(M, digitos, numero, arqs, mods, est, ass,
                                    escopo, o_que_entra, frase_escopo)


def _ler_levantamento_orcamento(dir_rev):
    # 2026-12-09 (dono): se alguma seção do levantamento se perdeu, não abra um orçamento sem ela.
    lev = _ler_json_orcamento(dir_rev / "levantamento.json")
    listas = ("arquivos", "descartados", "divergencias", "sem_medida", "erros", "premissas", "avisos")
    secoes = {"gap": ("trechos",), "pav": ("trechos", "areas", "eixos"), "rede": ("trechos", "subredes", "legenda"),
              "ramais": ("itens",), "recuperacao": ()}
    if (not all(isinstance(lev.get(k), list) for k in listas)
            or not all(isinstance(lev.get(k), dict) and all(isinstance(lev[k].get(c), list) for c in campos)
                       for k, campos in secoes.items())
            or not {"restauracao", "pav_rec"} <= lev["recuperacao"].keys()
            or "trafego" not in lev["pav"]
            or not all(isinstance(t, dict) and {"de", "para", "comp"} <= t.keys() for t in lev["gap"]["trechos"])
            or not all(isinstance(t, dict) for t in lev["pav"]["trechos"])):
        return {}
    return lev


def _resultado_montado(M, dir_rev, rev):
    r = _ler_json_orcamento(dir_rev / "resultado.json")
    planilhas = r.get("planilhas")
    if (r.get("rev") == rev and isinstance(planilhas, dict)
            and all(isinstance(planilhas.get(p), str) and Path(planilhas[p]).is_file() for p in M.PAPEIS)
            and (r.get("modalidade") in MODALIDADES_TABULARES or _ler_levantamento_orcamento(dir_rev))):
        return r
    return {}


def _escopo_legado_confere(dir_rev, escopo, o_que_entra):
    from sei_levantamento import _aviso_do_escopo

    # 2026-12-09 (dono): a assinatura antiga guarda a categoria do escopo. O aviso atesta o texto do recorte parcial.
    if escopo == "parcial":
        if not o_que_entra or o_que_entra == "parte do projeto":
            return False
        aviso = _aviso_do_escopo(escopo, o_que_entra, [], {}, {}, [])
        return _ler_levantamento_orcamento(dir_rev).get("avisos", [])[:1] == [aviso]
    return o_que_entra in (None, "")


def _pode_reenviar_revisao(M, resultado, est, origem):
    gravada = resultado.get("origem_recurso")
    if resultado.get("versao_regras") is not None and (
            resultado["versao_regras"] != VERSAO_REGRAS_MONTAGEM
            or resultado.get("infra_aplicado") != M.assinatura_dados_infra(est.get("info"), est.get("decisoes"))
            or not _planilhas_publicadas_conferem(M, est.get("ultima"), resultado)):
        return False
    return not est.get("aprovada") and (not gravada or gravada.get("aviso") == origem.get("aviso"))


def _revisao_orcamento(M, digitos, numero, arqs, mods, est, ass, escopo, o_que_entra, *, validar_previa=None):
    # 2026-12-09 (dono): registra os insumos antes da montagem. resultado.json sai antes de estado.json.
    pasta = M.pasta_obra(digitos)
    rev = int(est.get("rev") or 0)
    efetivo = {"escopo": escopo, "o_que_entra": o_que_entra}
    dir_rev = pasta / f"R{rev}"
    caminho_diario = pasta / f"_montagem_R{rev}.json"
    diario = _ler_json_orcamento(caminho_diario)
    legada = rev and not caminho_diario.exists() and est.get("assinatura") == ass
    if legada and _escopo_legado_confere(dir_rev, escopo, o_que_entra):
        diario = {"assinatura_final": ass, "escopo": efetivo, "legada": True}
    if (rev and not validar_previa and diario.get("escopo") == efetivo and diario.get("assinatura_final") == ass
            and (r := _resultado_montado(M, dir_rev, rev))
            and _pode_reenviar_revisao(M, r, est, est.get("_origem_recurso") or {})):
        if legada:
            N._gravar_json_atomico(caminho_diario, diario)
        if est.get("assinatura") != ass:
            est["assinatura"] = ass
            M.gravar_estado_obra(digitos, est)
        return r, True

    anterior = dir_rev
    dir_rev = pasta / f"R{rev + 1}"
    ass_final = _assinatura_orcamento(arqs, dict(est, aprovada={}), escopo) if est.get("aprovada") else ass
    registro = {"assinatura_inicial": ass, "escopo": efetivo,
                "assinatura_final": ass_final}
    if validar_previa:
        registro["chave_automatica"] = est.pop("_chave_automatica")
    diario = pasta / f"_montagem_R{rev + 1}.json"
    r = _resultado_montado(M, dir_rev, rev + 1) if _ler_json_orcamento(diario) == registro else {}
    if r.get("versao_regras") is not None and (
            r.get("infra_aplicado") != M.assinatura_dados_infra(est.get("info"), est.get("decisoes"))
            or not _planilhas_publicadas_conferem(M, r["planilhas"], r)):
        r = {}
    if r:
        # A montagem terminou, mas caiu antes de apontar para a revisão e consumir a base aprovada.
        est = dict(est, rev=r["rev"], obra=r.get("obra") or numero, numero=numero, ultima=r["planilhas"])
        est.pop("aprovada", None)
    else:
        (dir_rev / "resultado.json").unlink(missing_ok=True)
        N._gravar_json_atomico(diario, registro)
        if not validar_previa:
            N.enviar(f"⏳ Orçando o projeto do processo <b>{N.esc(numero)}</b>: medindo, conferindo e preenchendo a planilha. "
                 "Leva de 5 a 20 min.", html=True)
        obra = (est.get("info") or {}).get("obra") or est.get("obra") or numero
        origem_recurso = est.get("_origem_recurso") or _origem_do_orcamento(numero, est.get("info"), _recursos_processo)
        opcoes = {"publicar_estado": False} if validar_previa else {}
        if not validar_previa and rev and _ler_levantamento_orcamento(anterior):
            r = M.revisar(numero, arqs, obra=obra, escopo=escopo, o_que_entra=o_que_entra,
                          origem_recurso=origem_recurso, **opcoes)
        else:
            # Sem levantamento anterior íntegro, remede sobre os modelos vigentes sem comparar medições.
            r = M.montar_orcamento(numero, arqs, mods, obra, rev + 1, escopo=escopo, o_que_entra=o_que_entra,
                                   origem_recurso=origem_recurso, **opcoes)
        if not _resultado_montado(M, dir_rev, rev + 1):
            raise ValueError("A montagem não gravou um levantamento e planilhas válidos.")
        if not validar_previa:
            est = M.estado_obra(digitos)
    if validar_previa:
        est = dict(est, rev=r["rev"], obra=r.get("obra") or numero, numero=numero, ultima=r["planilhas"],
                   previa_automatica=validar_previa(r))
    est["assinatura"] = registro["assinatura_final"]
    M.gravar_estado_obra(digitos, est)
    return r, False


def _orcar_projeto_por_etapas(M, digitos, numero, arqs, mods, est, ass, escopo, o_que_entra, frase_escopo):
    if escopo == "retomada_edificacao":
        return _orcar_civil_por_etapas(M, digitos, numero, arqs, mods, est, frase_escopo)
    try:
        r, reusada = _revisao_orcamento(M, digitos, numero, arqs, mods, est, ass, escopo, o_que_entra)
    except Exception as e:
        N.evento("erro", onde="orçar projeto", erro=repr(e)[:300])
        N.enviar("⚠️ Não consegui montar o orçamento. Confira os arquivos do projeto e tente de novo; se repetir, avise "
                 f"o administrador.\n<i>{N.esc(str(e)[:300])}</i>", html=True)
        return
    if reusada:
        N.enviar(f"🔄 Reenvio as planilhas da R{r['rev']}.")
    else:
        N.registrar("orçar projeto", f"{numero} R{r['rev']}")
    dir_rev = M.pasta_obra(digitos) / f"R{r['rev']}"
    _entregar_planilhas(numero, r)
    try:
        assinatura = _ler_json_orcamento(dir_rev.parent / f"_montagem_R{r['rev']}.json")
        sug = _sugestoes_por_etapas(M, dir_rev, _ler_json_orcamento(dir_rev / "resultado.json") or r, assinatura)
    except Exception as e:
        sug = {}
        N.evento("erro", onde="sugestões do orçamento", erro=repr(e)[:200])
    _enviar_orcamento(numero, dict(r, escopo_texto=frase_escopo, origem_recurso=est["_origem_recurso"]), sug, digitos)


def _modelos_civis():
    raiz = Path.home() / "GERCON"
    candidatos = list(raiz.glob("*Conclusão PECs/02 ATUALIZAÇÃO*/LOTE */Edit*/*R05*.xlsx"))
    candidatos += list(raiz.glob("*Jardim Petropolis/Orçamento/*R12*.xlsx"))
    return sorted(p for p in candidatos if not p.name.startswith("~$"))


def _modalidade_bdi_civil(modelos, info):
    import openpyxl
    from zipfile import BadZipFile
    from openpyxl.utils.exceptions import InvalidFileException

    M = _montagem()
    for chave in ("modalidade_bdi", "bdi_modalidade", "modalidade"):
        if modo := M._normalizar_modalidade_bdi(info.get(chave)):
            return modo
    # Modelos de outras obras não comprovam a modalidade do processo atual.
    if "escopo_civil" in info:
        return M._normalizar_modalidade_bdi(info["escopo_civil"].get("modalidade_bdi"))
    modos = set()
    for arquivo in modelos or ():
        try:
            wb = openpyxl.load_workbook(arquivo, read_only=True, data_only=True, keep_links=False)
        except (OSError, ValueError, BadZipFile, InvalidFileException):
            continue
        try:
            modos_wb = set()
            for ws in wb.worksheets:
                titulo = M.norm_rotulo(ws.title)
                if "bdi" in titulo and re.search(r"\bglobal\b", titulo):
                    modos_wb.add("GLOBAL")
                elif "bdi" in titulo and re.search(r"\bp\.?\s*u\.?\b", titulo):
                    modos_wb.add("P.U.")
                if any(k in titulo for k in ("bdi", "capa", "resumo", "orcamento")):
                    for row in ws.iter_rows(max_row=40, max_col=12, values_only=True):
                        texto = M.norm_rotulo(" ".join(str(v) for v in row if v is not None))
                        if not texto:
                            continue
                        if re.search(r"\b(?:modalidade|bdi)\b.*\bglobal\b|\bempreitada por preco global\b", texto):
                            modos_wb.add("GLOBAL")
                        if re.search(r"\b(?:modalidade|bdi)\b.*\bp\.?\s*u\.?\b|\bempreitada por preco unitario\b", texto):
                            modos_wb.add("P.U.")
            if len(modos_wb) == 1:
                modos.update(modos_wb)
        finally:
            wb.close()
    return next(iter(modos)) if len(modos) == 1 else None


def _insumos_civis(modelos, info):
    from contextlib import closing
    from jasei.orcamento_automatico import verificar_disponibilidade
    import sqlite3
    import sei_catalogo_edificacao as C
    import sei_composicoes
    import sei_goinfra_comp
    import sei_orcamento as O
    import sei_tabelas
    from sei_planilha_edificacao import assinatura, ler_bdi_civil
    from sei_normas_edificacao import bases_de_servico, ler_encargos_sinapi, selecionar_edicoes

    bruto = info.get("data_base") or ""
    solicitada = {}
    nome_fonte = {"SINAPI": "SINAPI", "GOINFRA": "GOINFRA_CIVIS", "ORSE": "ORSE"}
    for rotulo, fonte in nome_fonte.items():
        m = re.search(rf"\b{rotulo}(?:[ _-]CIVIS?)?\s*[:=]?\s*(20\d{{2}}-(?:0[1-9]|1[0-2]))\b",
                      bruto, re.I)
        if m:
            solicitada[fonte] = m[1]
    for nome, meses in O.declarados_do_texto(bruto).items():
        if nome in nome_fonte and len(meses) == 1:
            solicitada.setdefault(nome_fonte[nome], next(iter(meses)))
    mes_global = bruto if re.fullmatch(r"20\d{2}-(?:0[1-9]|1[0-2])", bruto) else None
    if bruto and not solicitada and not mes_global:
        mes_global = O.mes_declarado(bruto)
        if not mes_global:
            raise ValueError("Data-base civil inválida. Informe AAAA-MM ou a competência por fonte.")
    if mes_global:
        for fonte in C.FONTES:
            solicitada.setdefault(fonte, mes_global)
    ultimas = C._selecionar_edicoes({})
    edicoes, decisoes = selecionar_edicoes(solicitada, ultimas, info.get("decisoes") or [])
    # A Task 5 poderá fixar as competências do gabarito no ensaio sem alterar a regra do orçamento real.
    edicoes_cegas = info.get("edicoes_teste_cego")
    if edicoes_cegas:
        edicoes = C._selecionar_edicoes(edicoes_cegas)
        decisoes = []
    chave = assinatura([edicoes, sorted(map(str, modelos))])[:20]
    verificar_disponibilidade()
    catalogo = C.preparar_catalogo(sei_unidades.estado(f"orcamento_civil/catalogo-{chave}.sqlite"), modelos, edicoes)
    with closing(sqlite3.connect(catalogo)) as banco:
        meta = dict(banco.execute("SELECT chave, valor FROM metadados"))
    db = json.loads(meta["edicoes"])
    analiticos = []
    if "SINAPI" in db:
        verificar_disponibilidade()
        sei_composicoes.garantir("SINAPI", db["SINAPI"])
        analiticos.append(sei_tabelas.ANALITICO / f"SINAPI_{db['SINAPI']}.json")
    # O catálogo mantém os preços para conferência. Abrir as composições em
    # XLS dos dois regimes só é necessário se a obra admite a fonte estadual.
    if "GOINFRA_CIVIS" in db and "GOINFRA_CIVIS" in bases_de_servico("edificacao", info.get("origem_recurso")):
        for regime in C.REGIMES:
            verificar_disponibilidade()
            sei_goinfra_comp.garantir("civil", db["GOINFRA_CIVIS"], regime)
        analiticos.append(sei_goinfra_comp._arq("civil", db["GOINFRA_CIVIS"]))
    if "ORSE" in db:
        analiticos.append(sei_tabelas.ANALITICO / f"ORSE_{db['ORSE']}.json")
    identificacao_catalogo = assinatura([meta["assinatura"],
                                        {str(p): _hash_arquivo(p, n=40) for p in analiticos if p.is_file()}])
    mes = max(db.values(), default=None)
    raiz_bdi = Path.home() / "40_Tabelas Atuais" / "11-BDI CIVIL"
    modalidade_bdi = _modalidade_bdi_civil(modelos, info)
    taxas = {r: ler_bdi_civil(raiz_bdi, mes, r, modalidade_bdi) for r in C.REGIMES} if modalidade_bdi else {}
    pendencias = json.loads(meta["pendencias"])
    if not modalidade_bdi:
        pendencias["BDI"] = "Confirme em Dados da obra com ‘modalidade bdi: P.U.’ ou ‘modalidade bdi: GLOBAL’"
    fontes_bdi = {d["arquivo"]: _hash_arquivo(d["arquivo"], n=40) for d in taxas.values() if d}
    encargos = ler_encargos_sinapi(db["SINAPI"]) if "SINAPI" in db else {}
    return catalogo, db, taxas, {"mes_planilha": mes, "catalogo": identificacao_catalogo, "encargos": encargos,
                                 "fontes_bdi": fontes_bdi, "decisoes_edicao": decisoes,
                                 "pendencias_edicao": pendencias}


def _grupos_civis(numero, pasta, servicos, catalogo, db, assinatura_catalogo, origem_recurso):
    from jasei.orcamento_automatico import verificar_disponibilidade
    from collections import defaultdict
    from sei_composicao_edificacao import resolver_grupo
    from sei_planilha_edificacao import assinatura

    tarefa = "grupos_edificacao"
    comando = AN.instrucao_de("adaptar-composicao-edificacao.md", "pedido.json propostas.json", recorte=True)
    blocos = defaultdict(list)
    for s in servicos:
        blocos[(s.get("bloco"), s.get("grupo"))].append(s)
    recortes = {}
    for grupo in blocos.values():
        grupo = sorted(grupo, key=lambda s: s["id"])
        chave = assinatura([4, db, assinatura_catalogo, comando, grupo, origem_recurso])
        recortes[chave] = grupo
    manifesto = etapas.abrir(numero, tarefa, assinatura={"grupos": sorted(recortes)}, pendentes=recortes)
    saida = []
    try:
        for chave, grupo in recortes.items():
            verificar_disponibilidade()
            parcial = pasta / "_grupos" / f"{chave}.json"
            salvo = _ler_json_orcamento(parcial)
            dados = salvo.get("grupo")
            if (salvo.get("chave") != chave or salvo.get("hash") != assinatura(dados)
                    or not isinstance(dados, dict)
                    or not all(isinstance(dados.get(k), list) and all(isinstance(x, dict) and x.get("id") for x in dados[k])
                               for k in ("itens", "composicoes", "cotacoes", "decididos"))):
                dados = resolver_grupo(numero, grupo, catalogo, pasta, origem_recurso=origem_recurso)
                N._gravar_json_atomico(parcial, json.loads(json.dumps(
                    {"chave": chave, "hash": assinatura(dados), "grupo": dados}, default=str)))
            if chave not in manifesto["concluidos"] or manifesto["concluidos"][chave].get("ref") != str(parcial):
                etapas.confirmar(numero, tarefa, chave, ref=str(parcial))
                etapas.registrar_tentativa(numero, tarefa, avancou=True)
            saida.append(dados)
    except AN.EsperaIA as espera:
        etapas.registrar_tentativa(numero, tarefa, avancou=None, espera_ate=espera.espera_ate, motivo=espera.motivo)
        raise
    except (OSError, ValueError) as erro:
        etapas.registrar_tentativa(numero, tarefa, avancou=False, motivo=str(erro))
        raise
    return saida


def _revisao_civil(M, digitos, numero, fontes, modelos, est, *, validar_previa=None):
    from jasei.orcamento_automatico import MedicoesPendentes, Pendente, verificar_disponibilidade
    from sei_composicao_edificacao import aplicar_metodos_demolicao, incorporar_confirmada
    from sei_levantamento_edificacao import transcrever_remanescentes, _FALTA_LEVANTAMENTO
    from sei_planilha_edificacao import MODALIDADE, VERSAO_PLANILHA, assinatura, montar_edificacao, servicos_de_apoio

    if not AN.acesso_processo_avulso(numero):
        raise ValueError(AN.US.NEGADO_RESTRITO)
    pasta = M.pasta_obra(digitos)
    trabalho = pasta / "_civil"
    trabalho.mkdir(parents=True, exist_ok=True)
    info = {**(est.get("info") or {}), "numero": numero,
            "decisoes": est.get("decisoes") or [], "devolucoes": est.get("devolucoes") or []}
    info["origem_recurso"] = est.get("_origem_recurso") or _origem_do_orcamento(numero, info, _recursos_civis)
    escopo = est.get("_escopo_civil") or {"tipo": "retomada", "saldo": True, "fonte": "levantamento"}
    info["escopo_civil"] = escopo
    modalidade = MODALIDADE_QUADRO_INFRA if escopo.get("infraestrutura") else MODALIDADE
    if est.get("rev") and est.get("modalidade") != modalidade:
        raise Pendente("Esta obra tem uma revisão em outro formato. Confira os arquivos e o escopo antes de refazer.")
    hashes = {str(p): _hash_arquivo(p, n=40) for p in fontes}
    comando_lev = AN.instrucao_de("transcrever-remanescentes.md", "pedido.json transcricao.json", recorte=True)
    info["fontes_civis"] = hashes
    if not info.get("obra"):
        info["obra"] = (f"Infraestrutura · {numero}" if escopo.get("infraestrutura")
                        else f"Edificação · {escopo['tipo']} · {numero}")
    if getattr(N.ATUAL, "orcamento_local", False) and any(
            p.suffix.lower() not in {".csv", ".tsv", ".xls", ".xlsx", ".xlsm"} for p in fontes):
        from sei_levantamento_edificacao import reler_transcricoes_salvas
        levantamento = reler_transcricoes_salvas(numero, fontes, trabalho, escopo=escopo)
    else:
        levantamento = transcrever_remanescentes(numero, fontes, trabalho, escopo=escopo)
    if not levantamento.get("servicos"):
        motivo = "Todos os serviços do levantamento ficaram pendentes. Confira as divergências no levantamento."
        if escopo.get("grupo"):
            motivo = f"Nenhum quantitativo confirmado no grupo solicitado: {escopo['grupo']}. Confira o nome e a medição."
        pendencias = [p for p in levantamento.get("pendencias", []) if isinstance(p, dict)]
        if pendencias:
            relatorio = trabalho / "levantamento.json"
            if not validar_previa and relatorio.is_file():
                with tempfile.TemporaryDirectory() as tmp:
                    if any(p.get("origem") for p in pendencias):
                        from sei_planilha_edificacao import relatorio_medicoes
                        relatorio = relatorio_medicoes(Path(tmp) / "Pendencias_do_levantamento.xlsx", pendencias)
                    if not N.tarefa_interrompida() and AN.acesso_processo_avulso(numero):
                        N.enviar_arquivo(relatorio, f"📎 {numero} · Serviços pendentes e divergências do levantamento")
            raise MedicoesPendentes(motivo, levantamento)
        if escopo.get("grupo"):
            raise Pendente(motivo)
        raise Pendente(_FALTA_LEVANTAMENTO if escopo["saldo"] else "Faltam quantitativos da intervenção solicitada.")
    verificar_disponibilidade()
    apoios, _ = servicos_de_apoio(info)
    servicos = [*levantamento["servicos"], *apoios]
    if escopo.get("infraestrutura"):
        from sei_quantitativos_infra import orcar
        grupos, db, bdi, insumos = orcar(servicos, info)
    else:
        catalogo, db, bdi, insumos = _insumos_civis(modelos, info)
        grupos = _grupos_civis(numero, trabalho, servicos, catalogo, db,
                               insumos.get("catalogo") or _hash_arquivo(catalogo, n=40), info["origem_recurso"])
        aplicar_metodos_demolicao(grupos, info, catalogo)
    info.update({k: insumos.get(k) for k in ("mes_planilha", "decisoes_edicao", "pendencias_edicao", "encargos")})
    if est.get("_escopo_civil"):
        leitura = dict(est)
        if _fontes_civis(digitos, numero, leitura) != fontes or leitura.get("_escopo_civil") != escopo:
            raise ValueError("A demanda ou a lista de documentos mudou durante a montagem. Gere uma nova prévia.")
    if hashes != {str(p): _hash_arquivo(p, n=40) for p in fontes}:
        raise ValueError("As fontes do levantamento mudaram durante o orçamento.")
    ass = assinatura([VERSAO_REGRAS_MONTAGEM, VERSAO_PLANILHA, hashes, comando_lev, info, db, bdi, insumos,
                      levantamento, grupos])
    rev = est.get("rev") or 0
    atual = _resultado_montado(M, pasta / f"R{rev}", rev)
    if N.tarefa_interrompida() or not AN.acesso_processo_avulso(numero):
        raise ValueError("A tarefa terminou sem publicar o orçamento civil.")

    def comprovante(r, pasta_rev):
        arquivos = {**r["planilhas"], "levantamento": pasta_rev / "levantamento.json",
                    "grupos": pasta_rev / "grupos_edificacao.json"}
        if r.get("justificativa_preco_referencial"):
            arquivos["jpr"] = r["justificativa_preco_referencial"]
        return {"assinatura": ass, "resultado": assinatura(r),
                "arquivos": {p: _hash_arquivo(a, n=40) for p, a in arquivos.items() if Path(a).is_file()}}

    if (atual.get("modalidade") == modalidade and est.get("assinatura_civil") == ass
            and _ler_json_orcamento(pasta / f"R{rev}" / "_montagem_civil.json") == comprovante(atual, pasta / f"R{rev}")):
        if validar_previa:
            M.gravar_estado_obra(digitos, dict(est, previa_automatica=validar_previa(atual)))
        return atual, True
    dir_rev = pasta / f"R{rev+1}"
    resultado = _resultado_montado(M, dir_rev, rev+1)
    registro = dir_rev / "_montagem_civil.json"
    if not resultado or _ler_json_orcamento(registro) != comprovante(resultado, dir_rev):
        resultado = montar_edificacao(dir_rev, levantamento, grupos, info, db, bdi)
        N._gravar_json_atomico(dir_rev / "levantamento.json", json.loads(json.dumps(levantamento, default=str)))
        N._gravar_json_atomico(dir_rev / "grupos_edificacao.json", json.loads(json.dumps(grupos, default=str)))
        N._gravar_json_atomico(registro, comprovante(resultado, dir_rev))
    comps = {c["id"]: c for grupo in grupos for c in grupo["composicoes"]}
    for d in resultado["decididos"]:
        if not escopo.get("infraestrutura") and d.get("composicao_id") in comps and d.get("estado") == "confirmada":
            incorporar_confirmada(catalogo, comps[d["composicao_id"]], d)
    if N.tarefa_interrompida() or not AN.acesso_processo_avulso(numero):
        raise ValueError("A tarefa terminou sem publicar o orçamento civil.")
    if validar_previa:
        est = dict(est, previa_automatica=validar_previa(resultado))
    M.gravar_estado_obra(digitos, {**est, "numero": numero, "rev": rev+1, "modalidade": modalidade,
                                  "assinatura_civil": ass, "ultima": resultado["planilhas"],
                                  "civil_aplicado": _assinatura_dados_civis(est),
                                  "aprovada": resultado["aprovada"], "obra": resultado.get("obra")})
    return resultado, False


def _orcar_civil_por_etapas(M, digitos, numero, fontes, modelos, est, frase):
    try:
        if not AN.acesso_processo_avulso(numero):
            raise ValueError(AN.US.NEGADO_RESTRITO)
        detector = _recursos_processo if (est.get("_escopo_civil") or {}).get("infraestrutura") else _recursos_civis
        origem = _origem_do_orcamento(numero, est.get("info"), detector)
        r, reusada = _revisao_civil(M, digitos, numero, fontes, modelos, dict(est, _origem_recurso=origem))
    except AN.EsperaIA as espera:
        N.enviar(f"⏳ Orçamento civil aguardando IA. {espera}")
        return
    except Exception as erro:
        N.evento("erro", onde="orçamento civil", erro=repr(erro)[:300])
        N.enviar(f"⚠️ {N.esc(str(erro)[:400])}", html=True)
        return
    if reusada:
        N.enviar(f"🔄 Reenvio as planilhas da R{r['rev']}.")
    else:
        operacao = "orçar infraestrutura" if r.get("modalidade") == MODALIDADE_QUADRO_INFRA else "orçar edificação"
        N.registrar(operacao, f"{numero} R{r['rev']}")
    _entregar_planilhas(numero, r)
    _enviar_orcamento(numero, dict(r, escopo_texto=frase, origem_recurso=origem), {}, digitos)


def _disciplina_orcamento(item):
    from sei_levantamento import norm_rotulo

    if isinstance(item, dict):
        item = " ".join(str(item.get(k, "")) for k in ("nome", "id", "item", "tipo", "onde", "descricao"))
    texto = norm_rotulo(item)
    if re.search(r"\b(gap|dren\w*|pluvi\w*|ramal|ramais|vala|valas|bocas? de lobo|escoramento|rede)\b", texto):
        return "drenagem"
    if re.search(r"\b(pav\w*|sinaliz\w*|restauracao|recuperacao|recomposicao|eixo|rec|cbuq)\b", texto):
        return "pavimentacao"
    return "geral"


def _grupos_sugestoes(pedido, r, escopo):
    lev = pedido.get("levantamento_dados") or {}
    campos = {"drenagem": ("gap", "rede", "ramais"), "pavimentacao": ("pav", "recuperacao"), "geral": ()}
    compartilhados = {"arquivos", "descartados", "divergencias", "sem_medida", "erros", "premissas", "avisos"}
    resultado = {**{k: r.get(k) or [] for k in ("alertas", "premissas")},
                 **{k: pedido.get(k) or [] for k in ("nao_coube", "decididos_pelo_robo")}}
    # 2026-12-09 (dono): os recipientes vazios e a premissa padrão de ramal existem mesmo sem a disciplina.
    rede, ramais = lev.get("rede") or {}, lev.get("ramais") or {}
    medidas = {
        "drenagem": (any((lev.get("gap") or {}).values())
                     or any(rede.get(k) for k in ("trechos", "subredes", "legenda", "bocas_de_lobo"))
                     or (rede.get("fora_do_orcamento") or {}).get("trechos")
                     or ramais.get("itens") or (ramais.get("largura_recomposicao") or {}).get("valor")),
        "pavimentacao": (any((lev.get("pav") or {}).values()) or any((lev.get("recuperacao") or {}).values())),
    }
    for nome, secoes in campos.items():
        levantamento = {k: lev[k] for k in secoes if k in lev}
        for k in sorted(compartilhados):
            levantamento[k] = [i for i in lev.get(k) or [] if _disciplina_orcamento(i) == nome
                               or (k == "arquivos" and _disciplina_orcamento(i) == "geral")]
        recorte = {k: [i for i in itens if _disciplina_orcamento(i) == nome] for k, itens in resultado.items()}
        tem_arquivo = any(_disciplina_orcamento(a) == nome for a in levantamento["arquivos"])
        tem_indicio = any(levantamento[k] for k in compartilhados - {"arquivos", "premissas"})
        tem_indicio |= any(not isinstance(p, dict) or p.get("id") != "largura_recomposicao_ramal"
                           for p in levantamento["premissas"])
        if nome != "geral" and not (medidas[nome] or tem_arquivo or tem_indicio or any(recorte.values())):
            continue
        yield nome, {
            "pedido": {**pedido, "grupo": nome, "escopo_efetivo": escopo, "levantamento_dados": levantamento,
                       "nao_coube": recorte["nao_coube"], "decididos_pelo_robo": recorte["decididos_pelo_robo"]},
            "resultado": {"alertas": recorte["alertas"], "premissas": recorte["premissas"],
                          "nao_coube": recorte["nao_coube"], "decididos": recorte["decididos_pelo_robo"]},
        }


def _hash_json_orcamento(dados):
    return hashlib.sha256(json.dumps(dados, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _consolidar_sugestoes(grupos):
    sug = {k: [] for k in ("itens_sugeridos", "premissas", "pranchas")}
    vistos = {k: {} for k in sug}
    for grupo in grupos:
        for k in sug:
            for item in grupo.get(k, []):
                chave = _hash_json_orcamento({campo: valor for campo, valor in item.items()
                                             if campo != "aviso_normativo"} if k == "itens_sugeridos" else item)
                if chave not in vistos[k]:
                    vistos[k][chave] = dict(item)
                    sug[k].append(vistos[k][chave])
                elif k == "itens_sugeridos" and item.get("aviso_normativo"):
                    vistos[k][chave].setdefault("aviso_normativo", item["aviso_normativo"])
    sug["resumo"] = "\n".join(g["resumo"] for g in grupos if g.get("resumo"))
    return sug


def _arquivos_fontes_orcamento(origem, relativo):
    yield str(relativo), origem
    if origem.is_dir():
        for filho in sorted(origem.iterdir()):
            if not filho.name.startswith(".") and not filho.is_symlink() and (filho.is_file() or filho.is_dir()):
                yield from _arquivos_fontes_orcamento(filho, relativo / filho.name)


def _estado_fontes_orcamento(arquivos):
    return {nome: arquivo.stat() for nome, arquivo in arquivos.items()}


def _conferir_fontes_orcamento(arquivos, estado):
    # O executor usa links para os arquivos do recorte. Confira se a coleta mudou durante a rodada.
    atual = _estado_fontes_orcamento(arquivos)
    if any((a.st_ino, a.st_size, a.st_mtime_ns) != (estado[nome].st_ino, estado[nome].st_size, estado[nome].st_mtime_ns)
           for nome, a in atual.items()):
        raise ValueError("As fontes do orçamento mudaram durante a conferência. Peça o orçamento novamente.")


def _revalidar_sugestoes_salvas(M, sug, db, *, modalidade=None, origem_recurso=None, grupo=None):
    # 2026-12-09 (dono): recompõe os preços do índice. Preserva a explicação de um código já descartado.
    itens = sug.get("itens_sugeridos") if isinstance(sug, dict) else None
    situacoes = [
        i.get("situacao") if isinstance(i, dict) and i.get("cod") is None else None
        for i in (itens if isinstance(itens, list) else [])
    ]
    sug = _validar_sugestoes_orcamento(M, sug, db, modalidade=modalidade, origem_recurso=origem_recurso, grupo=grupo)
    for item, situacao in zip(sug["itens_sugeridos"], situacoes):
        if isinstance(situacao, str) and situacao.startswith(item["situacao"] + " (sugerido "):
            item["situacao"] = situacao
    return sug


def _revalidar_publicacao_legada(M, legado, db, grupos, *, modalidade, origem_recurso):
    from sei_normas_edificacao import classificar_grupo_infra

    opcoes = {"modalidade": modalidade, "origem_recurso": origem_recurso}
    if modalidade == "retomada_edificacao":
        return _revalidar_sugestoes_salvas(M, legado, db, **opcoes)

    itens = legado.get("itens_sugeridos")
    if not isinstance(itens, list):
        raise ValueError("A publicação legada está sem lista de sugestões.")
    por_grupo = {}
    for pos, item in enumerate(itens):
        if not isinstance(item, dict):
            raise ValueError("A publicação legada contém uma sugestão inválida.")
        grupo = item.get("grupo") or item.get("aba") or ""
        ramo = classificar_grupo_infra(grupo, descricao=item.get("descricao") or "")
        if ramo == "duvida":
            if str(grupo).strip().lower() != "geral" and grupos != {"geral"}:
                raise ValueError("A publicação legada contém uma sugestão sem disciplina comprovada.")
            ramo = "geral"
        por_grupo.setdefault(ramo, []).append((pos, item))
    conferida = _revalidar_sugestoes_salvas(M, {**legado, "itens_sugeridos": []}, db, **opcoes)
    conferida["itens_sugeridos"] = [None] * len(itens)
    for ramo, grupo_itens in por_grupo.items():
        grupo = {"transportes": "pavimentacao", "demais": "drenagem", "geral": "geral"}[ramo]
        validada = _revalidar_sugestoes_salvas(
            M, {"itens_sugeridos": [item for _, item in grupo_itens]}, db, grupo=grupo, **opcoes)
        for (pos, _), item in zip(grupo_itens, validada["itens_sugeridos"]):
            conferida["itens_sugeridos"][pos] = item
    return conferida


def _publicacao_legada_orcamento(dir_rev, r):
    # 2026-12-09 (dono): o pedido precisa vir depois dos insumos e antes da publicação legada.
    pedido = dir_rev / "sugestoes_pedido.json"
    alvo = dir_rev / "sugestoes.json"
    publicada = _ler_json_orcamento(alvo)
    if not publicada or "_assinatura_etapas" in publicada:
        return {}, {}, None
    if (dir_rev / "_sugestoes_pendentes.json").exists():
        return {}, {}, None
    insumos = [dir_rev / "levantamento.json", dir_rev / "resultado.json", *map(Path, r["planilhas"].values())]
    try:
        dados = _ler_json_orcamento(pedido)
        instante = pedido.stat().st_mtime_ns
        if (instante < alvo.stat().st_mtime_ns
                and all(p.stat().st_mtime_ns <= instante for p in insumos)):
            return dados, publicada, instante
    except OSError:
        pass
    return {}, {}, None


def _sugestoes_por_etapas(M, dir_rev, r, montagem):
    # 2026-12-09 (dono): cada chave cobre as fontes efetivamente entregues, inclusive todo documento da coleta comum.
    numero = dir_rev.parent.name
    tarefa = "orcamento"
    if not AN.acesso_processo_avulso(numero):
        raise ValueError(AN.US.NEGADO_RESTRITO)
    levantamento = _ler_levantamento_orcamento(dir_rev)
    if not levantamento:
        raise ValueError("A revisão está sem levantamento válido.")
    db = _data_base_sugestoes(r)
    modalidade = r.get("modalidade")
    origem_recurso = r.get("origem_recurso")
    pasta = AN.pasta_do_processo(numero)
    entradas = AN.entradas_processo_avulso(numero, pasta)
    arquivos = {"processo": pasta} if pasta else {}
    for origem, relativo in entradas:
        AN._validar_origem_recorte(origem)
        arquivos.update(_arquivos_fontes_orcamento(origem, relativo))
    caminho_pedido = dir_rev / "sugestoes_pedido.json"
    pedido_legado, legado, instante_legado = ({}, {}, None)
    if montagem.get("legada"):
        pedido_legado, legado, instante_legado = _publicacao_legada_orcamento(dir_rev, r)
    alvo = M.pedir_sugestoes(dir_rev, db)
    pedido = _ler_json_orcamento(caminho_pedido)
    if pedido.get("levantamento_dados") != levantamento:
        raise ValueError("O levantamento mudou durante a preparação das sugestões.")
    mesmo_pedido = bool(legado) and pedido_legado == pedido
    pedido.pop("levantamento", None)
    pedido.pop("resultado", None)
    pedido["indices"] = sorted(pedido.get("indices", []))
    indices = list(_indices_das_sugestoes(pedido["indices"]))
    for indice, relativo, raiz in indices:
        AN._validar_origem_recorte(indice, raiz)
        arquivos[relativo] = indice
    estado_fontes = _estado_fontes_orcamento(arquivos)
    adotar_legado = mesmo_pedido and all(s.st_mtime_ns <= instante_legado for s in estado_fontes.values())
    fontes = {nome: _hash_arquivo(arquivo, n=40) for nome, arquivo in arquivos.items() if arquivo.is_file()}
    assinatura = {"revisao": montagem["assinatura_final"], "escopo_efetivo": montagem["escopo"], "data_base": db}
    chave_sugestoes = [5] if modalidade != "retomada_edificacao" else [3, modalidade]
    grupos = {
        f"{nome}-{_hash_json_orcamento([*chave_sugestoes, grupo, db, fontes])}": dict(grupo, entradas=entradas + indices, indices=indices)
        for nome, grupo in _grupos_sugestoes(pedido, r, montagem["escopo"])
    }
    _conferir_fontes_orcamento(arquivos, estado_fontes)
    identidade = _hash_json_orcamento([assinatura, list(grupos)])
    # etapas.abrir só revalida as chaves quando muda a assinatura, inclusive se mudou apenas um recorte.
    manifesto = etapas.abrir(numero, tarefa, assinatura=dict(assinatura, grupos=list(grupos)), pendentes=grupos)
    pendente = dir_rev / "_sugestoes_pendentes.json"
    publicada = _ler_json_orcamento(alvo)
    integridade = publicada.pop("_hash_publicacao_etapas", None)
    if publicada.get("_assinatura_etapas") == identidade and integridade == _hash_json_orcamento(publicada):
        pendente.unlink(missing_ok=True)
        return publicada
    if adotar_legado:
        try:
            legado = _revalidar_publicacao_legada(
                M, legado, db, {g["pedido"]["grupo"] for g in grupos.values()},
                modalidade=modalidade, origem_recurso=origem_recurso)
        except (TypeError, ValueError):
            legado = {}
        if legado:
            for chave in grupos:
                etapas.confirmar(numero, tarefa, chave, ref=str(alvo.relative_to(dir_rev.parent)),
                                 conta=legado.get("conta_ia"), modelo=legado.get("modelo_ia"))
            legado["_assinatura_etapas"] = identidade
            legado["_hash_publicacao_etapas"] = _hash_json_orcamento(legado)
            _conferir_fontes_orcamento(arquivos, estado_fontes)
            N._gravar_json_atomico(alvo, legado, indent=1)
            return legado
    if not pendente.exists():
        N._gravar_json_atomico(pendente, {})

    painel = N.Painel("Sugestões para o orçamento", "📐")
    resultados = []
    try:
        for chave, grupo in grupos.items():
            nome_grupo = grupo["pedido"]["grupo"]
            parcial = dir_rev.parent / "_sugestoes_grupos" / f"{chave}.json"
            dados = _ler_json_orcamento(parcial)
            sug = None
            decisao = None
            if dados.get("chave") == chave:
                try:
                    conferida = _revalidar_sugestoes_salvas(M, dados.get("sugestoes"), db, modalidade=modalidade,
                                                            origem_recurso=origem_recurso, grupo=nome_grupo)
                    if dados.get("hash_sugestoes") == _hash_json_orcamento(conferida):
                        sug = conferida
                except (TypeError, ValueError):
                    pass
            if sug is None:
                try:
                    with AN.admitir_ia(tarefa, interativo=True, pasta=pasta, item=numero, etapa=chave) as decisao:
                        sug = _sugestoes_orcamento(dir_rev, painel, decisao=decisao, grupo=grupo)
                        sug = _validar_sugestoes_orcamento(M, sug, db, modalidade=modalidade,
                                                           origem_recurso=origem_recurso, grupo=nome_grupo)
                        _conferir_fontes_orcamento(arquivos, estado_fontes)
                        dados = {"chave": chave, "sugestoes": sug, "hash_sugestoes": _hash_json_orcamento(sug),
                                 "conta": (decisao or {}).get("conta"),
                                 "modelo": (decisao or {}).get("id_cli")}
                        N._gravar_json_atomico(parcial, dados)
                        AN.marcar_ia_ok(decisao)
                except (ValueError, AN.AG.SlotIndisponivel) as erro:
                    if isinstance(erro, AN.EsperaIA):
                        raise
                    if (decisao or {}).get("resultado") == "limite" or isinstance(erro, AN.AG.SlotIndisponivel):
                        raise AN.EsperaIA({"motivo": str(erro), "espera_ate": (decisao or {}).get("bloqueado_ate")},
                                          item=numero, etapa=chave) from erro
                    raise
            ref = str(parcial.relative_to(dir_rev.parent))
            if (chave in manifesto["pendentes"] or manifesto["concluidos"].get(chave, {}).get("ref") != ref
                    or decisao is not None):
                etapas.registrar_tentativa(numero, tarefa, avancou=True)
                etapas.confirmar(numero, tarefa, chave, ref=ref, conta=dados.get("conta"), modelo=dados.get("modelo"))
            resultados.append(sug)
        if N.tarefa_interrompida() or not AN.acesso_processo_avulso(numero):
            raise ValueError("A tarefa terminou sem publicar as sugestões para o orçamento.")
        sug = _consolidar_sugestoes(resultados)
        sug["_assinatura_etapas"] = identidade
        sug["_hash_publicacao_etapas"] = _hash_json_orcamento(sug)
        _conferir_fontes_orcamento(arquivos, estado_fontes)
        N._gravar_json_atomico(alvo, sug, indent=1)
        pendente.unlink(missing_ok=True)
        painel.concluir("Sugestões conferidas.")
        return sug
    except AN.EsperaIA as espera:
        ate = espera.espera_ate or RT.proxima_leitura_uso(datetime.now())
        etapas.registrar_tentativa(numero, tarefa, avancou=None, espera_ate=ate, motivo=espera.motivo)
        N._gravar_json_atomico(pendente, {"motivo": espera.motivo, "espera_ate": str(ate)})
        painel.concluir(f"Planilha montada. Sugestões pendentes. {espera}", "⏳")
    except (OSError, ValueError) as erro:
        etapas.registrar_tentativa(numero, tarefa, avancou=False, motivo=str(erro))
        painel.concluir(str(erro), "⚠️")
    return {}


def _hash_arquivo(a, n=12):
    h = hashlib.sha1()
    with open(a, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()[:n]


def _assinatura_orcamento(arqs, est, escopo=None):
    """Conteúdo dos arquivos do projeto, das informações da obra e das aprovadas: igual = nada mudou. Os modelos
    ficam de fora: depois da R1 o modelo é a própria última revisão do robô e mudaria a cada rodada."""
    aprov = [(est.get("aprovada") or {}).get(p, {}).get("arquivo") for p in sorted(est.get("aprovada") or {})]
    partes = [f"regras:{VERSAO_REGRAS_MONTAGEM}", json.dumps(est.get("info") or {}, sort_keys=True)]          # informações da obra mudaram = refazer
    origem = est.get("_origem_recurso") or {}
    tipo = origem.get("tipo")
    # A origem não identificada já aplicava as regras federais. As evidências entram na assinatura abaixo.
    if tipo and tipo not in {"nao_identificado", "nao_confirmado"}:
        partes.append(f"recurso:{tipo}")
    for chave in ("evidencias", "instrumentos", "matriz_riscos"):
        if origem.get(chave):
            registros = sorted({json.dumps(registro, sort_keys=True, ensure_ascii=False) for registro in origem[chave]})
            partes.append(json.dumps([chave, registros], ensure_ascii=False))
    if escopo:                                                            # escopo da análise mudou = refazer
        partes.append(f"escopo:{escopo}")
    if est.get("decisoes"):                                               # decisão nova do orçamentista = refazer
        partes.append(json.dumps(est["decisoes"], sort_keys=True))
    for a in [*sorted(map(str, arqs)), *filter(None, aprov)]:
        try:
            partes.append(f"{Path(a).name}:{_hash_arquivo(a)}")
        except OSError:
            partes.append(f"{Path(a).name}:?")
    return hashlib.sha1("|".join(partes).encode()).hexdigest()


def _data_base_sugestoes(resultado):
    edicoes = {f: m for f, m in (resultado.get("edicoes_efetivas") or {}).items()
               if f in ("SINAPI", "SICRO", "GOINFRA", "GOINFRA_INFRA")}
    return edicoes or data_base_atual(resultado["planilhas"]["onerado"])


def data_base_atual(planilha=None):
    """Data-base das sugestões: a declarada na planilha (SINAPI, SICRO, GOINFRA); a fonte que ela não declara
    fica com a edição mais recente do índice de tabelas (sei_tabelas)."""
    import sei_tabelas
    db = {}
    if planilha:
        try:
            import sei_orcamento
            dec, _ = sei_orcamento.data_base_da_planilha(planilha)
            db = {f: m for f, m in dec.items() if f in ("SINAPI", "SICRO", "GOINFRA")}
        except Exception as e:
            N.evento("erro", onde="data-base da planilha", erro=repr(e)[:200])
    for f in ("SINAPI", "SICRO", "GOINFRA_INFRA"):
        meses = sei_tabelas.meses_no_indice(f)
        if meses and f.split("_")[0] not in db:
            db[f] = meses[-1]
    return db


def _versao_final(digitos):
    M = _montagem()
    est = M.estado_obra(digitos)
    return {p: Path((est.get("aprovada", {}).get(p) or {}).get("arquivo") or (est.get("ultima") or {}).get(p) or "")
            for p in M.PAPEIS}, est


def _assinatura_dados_civis(est):
    from sei_planilha_edificacao import assinatura
    return assinatura([est.get("info") or {}, est.get("decisoes") or [], est.get("devolucoes") or []])


def _planilhas_publicadas_conferem(M, plan, resultado):
    if not isinstance(plan, dict) or {p: str(a) for p, a in plan.items()} != resultado.get("planilhas"):
        return False
    try:
        return M.hashes_planilhas(plan) == resultado.get("hashes_planilhas")
    except (OSError, KeyError):
        return False


def _revisao_compativel_para_juntada(M, digitos, est, plan):
    from sei_normas_edificacao import confirmar_recurso

    rev = est.get("rev")
    if rev:
        resultado = _ler_json_orcamento(M.pasta_obra(digitos) / f"R{rev}" / "resultado.json")
        origem = resultado.get("origem_recurso")
        if est.get("modalidade") in MODALIDADES_TABULARES:
            dados_conferem = est.get("civil_aplicado") == _assinatura_dados_civis(est)
            if resultado.get("escopo_civil"):
                leitura = dict(est)
                try:
                    fontes = _fontes_civis(digitos, numero_do_processo(digitos), leitura)
                    dados_conferem = (dados_conferem and bool(fontes)
                                      and leitura.get("_escopo_civil") == resultado["escopo_civil"]
                                      and resultado.get("fontes_civis") == {str(p): _hash_arquivo(p, n=40) for p in fontes})
                except (OSError, EscopoCivilIncompleto):
                    dados_conferem = False
        else:
            dados_conferem = resultado.get("infra_aplicado") == M.assinatura_dados_infra(
                est.get("info"), est.get("decisoes"))
        if (resultado.get("rev") == rev and resultado.get("versao_regras") == VERSAO_REGRAS_MONTAGEM
                and isinstance(origem, dict)
                and origem.get("tipo") in ("nao_confirmado", "uniao", "misto", "sem_uniao")
                and origem.get("tipo") == confirmar_recurso(origem, est.get("info"))["tipo"]
                and dados_conferem
                and _planilhas_publicadas_conferem(M, plan, resultado)):
            if (est.get("previa_automatica") or {}).get("rev") == rev:
                from jasei import orcamento_automatico as automatico
                if not automatico.previa_vigente(digitos, rev):
                    N.enviar("⚠️ Os dados da prévia automática mudaram. Confira o projeto e gere uma nova revisão.")
                    return {}
            impedimentos = M.impedimentos_juntada(resultado)
            if impedimentos:
                N.enviar("🔒 Juntada bloqueada. Resolva " + " e ".join(impedimentos) + " e refaça a revisão.",
                         botoes={"inline_keyboard": [[N.b("📐 Orçar projeto", f"op:ini:{digitos}")]]})
                return {}
            return resultado
    N.enviar("⚠️ Gere uma nova revisão em 📐 Orçar projeto para aplicar os dados da obra, as decisões "
             "e as regras vigentes antes de confirmar a juntada.",
             botoes={"inline_keyboard": [[N.b("📐 Orçar projeto", f"op:ini:{digitos}")]]})
    return {}


def _assinatura_juntada(resultado, est):
    return _hash_json_orcamento([resultado, est.get("numero"), est.get("info")])[:32]


def _pedir_nova_confirmacao_juntada(digitos):
    N.enviar("⚠️ Abra uma nova confirmação de juntada para a revisão publicada.",
             botoes={"inline_keyboard": [[N.b("📎 Juntar ao SEI", f"oj:sei:{digitos}")]]})


@FP.pesado("juntada de orçamento", processo=lambda digitos, confirmacao: digitos, botao="oj:")
def juntar_ao_sei(digitos, confirmacao):
    M = _montagem()
    plan, est = _versao_final(digitos)
    resultado = _revisao_compativel_para_juntada(M, digitos, est, plan)
    if not resultado:
        return
    if confirmacao != _assinatura_juntada(resultado, est):
        _pedir_nova_confirmacao_juntada(digitos)
        return
    numero = est.get("numero") or numero_do_processo(digitos)
    with _TRAVA_ORCANDO:
        if digitos in ORCANDO or M.estado_obra(digitos) != est:
            N.enviar("⚠️ O orçamento está sendo atualizado. Confirme a juntada na revisão publicada.")
            return
        ORCANDO.add(digitos)
    try:
        if not N.tarefa.ocupar("juntar orçamento"):
            return
        try:
            # Conferência e exportação leem a mesma cópia, mesmo se o original mudar após o clique.
            dir_rev = M.pasta_obra(digitos) / f"R{est['rev']}"
            with tempfile.TemporaryDirectory(prefix="juntada_", dir=dir_rev) as tmp:
                try:
                    copia = {p: Path(shutil.copyfile(a, Path(tmp) / f"{p}{a.suffix}")) for p, a in plan.items()}
                    if M.hashes_planilhas(copia) != resultado["hashes_planilhas"]:
                        _pedir_nova_confirmacao_juntada(digitos)
                        return
                    N._gravar_json_atomico(Path(tmp) / "resultado.json", resultado)
                except OSError:
                    _pedir_nova_confirmacao_juntada(digitos)
                    return
                _juntar_ao_sei(M, digitos, copia, est, numero)
        finally:
            N.tarefa.liberar()
    finally:
        with _TRAVA_ORCANDO:
            ORCANDO.discard(digitos)


def _juntar_ao_sei(M, digitos, plan, est, numero):
    conf = M.conferir_final(plan)
    if conf["erros"] or not conf["coerentes"]:
        msgs = conf.get("mensagens") or []
        N.enviar(f"🛑 Juntada bloqueada: a conferência da versão final achou {N.plural(conf['erros'], 'erro')}"
               + ("" if conf["coerentes"] else " e as entradas de onerado, desonerado e memória não batem")
               + ". Corrija a planilha e mande de novo."
               + "".join(f"\n• {m}" for m in msgs[:5])
               + (f"\n… e mais {len(msgs) - 5}" if len(msgs) > 5 else ""))
        return
    sessao = SC.sessao_para_tarefa()               # entra sozinho também sem aba logada (código 3)
    if sessao != 0:
        N.enviar(f"⚠️ Não comecei: o SEI não está pronto ({N.DESCR_SESSAO.get(sessao, sessao)}). Toque em 🔑 Entrar no SEI "
               "e peça de novo.",
               botoes={"inline_keyboard": [[N.b("🔑 Entrar no SEI", "go:entrar")]]})
        return
    rev = est.get("rev", 1)
    dir_rev = M.pasta_obra(digitos) / f"R{rev}"
    novo = dir_rev / "sei.json"
    nomes = {"onerado": f"Anexo V Orçamento Onerado R{rev:02d}", "desonerado": f"Anexo V Orçamento Desonerado R{rev:02d}",
             "memoria": f"Anexo VIII Memória de Cálculo R{rev:02d}"}
    try:
        anterior = sei_resumo.ler_json_objeto(novo, opcional=True)
        if anterior.get("pendente_sei"):
            raise ValueError("Inclusão sem comprovante")
        comprovados = anexos.comprovados(anterior)
        if comprovados and (anterior["numero"] != numero or anterior["unidade"] != sei_unidades.ativa()
                            or not comprovados.issubset(M.NOMES_PDF.values())):
            raise ValueError("Comprovantes de outro pedido")
        anteriores = {d["arquivo"]: d for d in anterior.get("classificacao", []) if d["arquivo"] in comprovados}
        pedido = {"id": f"{digitos}-R{rev}", "origem": "orcamento", "unidade": sei_unidades.ativa(),
                  "numero": numero, "classificacao": [], "anexados": [], "anexos_sei": {}}
        hashes = M.hashes_planilhas(plan)
        arquivos = M.pdfs(plan["onerado"].parent, plan)
        for papel, pdf in zip(M.PAPEIS, arquivos, strict=True):
            antigo = anteriores.get(pdf.name)
            destino = dir_rev / "pdf" / pdf.name
            # 2026-12-22 (auditoria): reexportar a mesma planilha pode mudar os metadados e o hash do PDF.
            reutilizar = antigo and antigo.get("sha256_planilha", hashes[papel]) == hashes[papel]
            if reutilizar:
                destino = Path(antigo["caminho"])
            else:
                destino.parent.mkdir(exist_ok=True)
                with caminho_atomico(destino, modo=0o600) as tmp:
                    shutil.copyfile(pdf, tmp)
            doc = {"arquivo": destino.name, "caminho": str(destino), "tipo_sei": "Planilha",
                   "nome_arvore": nomes[papel], "formato": "nato-digital", "nivel": "Público",
                   "sha256": anexos.resumo_arquivo(destino), "sha256_planilha": hashes[papel],
                   "data": datetime.now().strftime("%d/%m/%Y")}
            pedido["classificacao"].append(doc)
            if reutilizar:
                pedido["anexados"].append(pdf.name)
                pedido["anexos_sei"][pdf.name] = anterior["anexos_sei"][pdf.name]
        pedido["versao_confirmada"] = anexos.versao_envio(pedido)
        anexos.conferir_envio(pedido, sei_unidades.ativa())
        N._gravar_json_atomico(novo, pedido)
    except (OSError, KeyError, ValueError, TypeError) as erro:
        N.evento("erro", onde="juntada de orçamento", erro=repr(erro)[:200])
        return N.enviar("⚠️ Não consegui conferir os PDFs ou os comprovantes da juntada. Confira os anexos no SEI antes de repetir.")
    if not US.permitido(US.nivel_de(N.chat_atual()), botao="oj:"):
        return US.avisar_bloqueio("oj:")
    painel = N.Painel("Juntar orçamento ao SEI", "📎")
    painel.atualizar(0.0, etapa="Abrindo o navegador do SEI…", detalhe="nada é assinado nem enviado", forcar=True)
    N.tarefa.painel, N.tarefa.chrome = painel, True
    r = PN.rodar_preparar(["externo", numero, str(novo)], painel, 0.0, 0.95)
    N.registrar("juntar orçamento ao SEI", f"{numero} R{rev}: {r.get('incluidos', 0)} PDF(s)")
    painel.concluir(f"Processo <b>{N.esc(numero)}</b>: "
                    f"{N.plural(r.get('incluidos', 0), 'PDF do orçamento incluído', 'PDFs do orçamento incluídos')} como "
                    "documento externo. <b>Nada foi assinado nem enviado.</b>"
                    + ("" if r.get("ok") else f"\n⚠️ {N.esc(r.get('mensagem', ''))}"), "✅" if r.get("ok") else "⚠️")


def botoes_aprovacao(nome, legenda, pasta_id):
    """Planilha recebida com o número de um processo que já tem orçamento do robô: oferece usá-la como aprovada."""
    M = _montagem()
    m = re.search(r"\d{2}\.\d{2}\.\d{9}-\d", legenda or "")
    if not m:
        return None
    dig = re.sub(r"\D", "", m[0])
    if not M.estado_obra(dig).get("rev"):
        return None
    papel = M.papel_do_nome(nome)
    papeis = [papel] if papel else list(M.PAPEIS)
    rot = {"onerado": "onerado", "desonerado": "desonerado", "memoria": "memória"}
    bts = [N.b(f"✅ {rot[p].capitalize()}", f"op:apr:{dig}:{p}:{pasta_id}") for p in papeis]
    return {"inline_keyboard": [bts[i:i + 2] for i in range(0, len(bts), 2)]}


def projeto_para_orcar(msg):
    """Arquivo de projeto mandado com a legenda "orçar <processo>" (ou "projeto <processo>"): devolve os dígitos."""
    nome = ((msg.get("document") or {}).get("file_name") or "").lower()
    leg = msg.get("caption") or ""
    m = re.search(r"\d{2}\.\d{2}\.\d{9}-\d", leg)
    if not m or not re.search(r"or[çc]a|projeto", leg, re.I) or not nome.endswith(EXT_PROJETO + EXT_CIVIL + (".zip",)):
        return None
    return re.sub(r"\D", "", m[0])


def _arquivos_pendentes(obra):
    return set(_ler_json_orcamento(obra / "_envio_pendente.json").get("arquivos") or [])


def _publicar_projeto(pasta, preparados, recusados):
    """Mantém a fila suspensa durante a troca dos arquivos e depois de um ZIP incompleto."""
    obra = pasta.parent
    aviso = obra / "_envio_pendente.json"
    anteriores = _arquivos_pendentes(obra)
    nomes = {a.name for a in preparados}
    faltantes = {Path(n).name for n in recusados}
    N._gravar_json_atomico(aviso, {"arquivos": sorted(anteriores | nomes | faltantes)})
    for salvo in preparados:
        salvo.replace(pasta / salvo.name)
    pendentes = (anteriores - nomes) | faltantes
    if pendentes:
        N._gravar_json_atomico(aviso, {"arquivos": sorted(pendentes)})
    else:
        aviso.unlink()


def receber_projeto(msg, digitos):
    if not re.fullmatch(r"[0-9]{14}", digitos) or not AN.acesso_processo_avulso(digitos):
        return N.enviar(AN.US.NEGADO_RESTRITO)
    with _TRAVA_ORCANDO:
        if digitos in ORCANDO:
            return N.enviar("⏳ Há uma operação em andamento neste projeto. Reenvie o arquivo quando terminar.")
        ORCANDO.add(digitos)
    try:
        return _receber_projeto(msg, digitos)
    finally:
        with _TRAVA_ORCANDO:
            ORCANDO.discard(digitos)


def _receber_projeto(msg, digitos):
    M = _montagem()
    d = msg["document"]
    nome = re.sub(r"[^\w.\- ]", "_", d.get("file_name") or "projeto")
    if nome.startswith((".", "~$")) or not nome.lower().endswith(EXT_PROJETO + EXT_CIVIL + (".zip",)):
        return N.enviar("⚠️ Confira o nome e a extensão do arquivo do projeto.")
    if d.get("file_size", 0) > PN.LIMITE_TELEGRAM_MB * 1048576:
        N.enviar(f"⚠️ {nome} passa de {PN.LIMITE_TELEGRAM_MB} MB, o limite do Telegram para arquivos. Reduza o arquivo "
               "e mande de novo.")
        return
    pasta = M.pasta_obra(digitos) / "projeto"
    if pasta.resolve() != pasta.absolute():
        return N.enviar("⚠️ Confira a pasta do projeto.")
    pasta.mkdir(parents=True, exist_ok=True)
    try:
        conteudo = PN.baixar_do_telegram(d["file_id"])
    except Exception as e:
        N.evento("erro", onde="baixar projeto", erro=repr(e)[:200])
        N.enviar("⚠️ Não consegui baixar o arquivo do Telegram. Mande de novo.")
        return
    if not conteudo or len(conteudo) > PN.LIMITE_TELEGRAM_MB * 1048576:
        return N.enviar("⚠️ O arquivo está vazio ou excede o limite de tamanho do Telegram.")
    if not AN.acesso_processo_avulso(digitos):
        return N.enviar(AN.US.NEGADO_RESTRITO)
    if Path(nome).suffix.lower() == ".zip":
        import io
        import zipfile
        import zlib

        total, recusados, renomeados = 0, [], []
        try:
            with tempfile.TemporaryDirectory(dir=pasta.parent) as tmp, zipfile.ZipFile(io.BytesIO(conteudo)) as z:
                temporaria = Path(tmp)
                for i in z.infolist():
                    alvo = temporaria / Path(i.filename).name
                    if (i.is_dir() or alvo.name.startswith((".", "~$"))
                            or alvo.suffix.lower() not in EXT_PROJETO + EXT_CIVIL):
                        continue
                    limite = min(MAX_MEMBRO_ZIP, MAX_TOTAL_ZIP - total)
                    if not 0 < i.file_size <= limite:
                        recusados.append(i.filename)
                        continue
                    if alvo.exists():
                        prefixo = re.sub(r"[^\w.\- ]", "_", Path(i.filename).parent.name)
                        base = f"{prefixo}_{alvo.stem}"
                        alvo = alvo.with_stem(base)
                        k = 2
                        while alvo.exists():
                            alvo = alvo.with_stem(f"{base}_{k}")
                            k += 1
                        renomeados.append(alvo.name)
                    n = 0
                    with z.open(i) as origem, alvo.open("wb") as destino:
                        while bloco := origem.read(min(1024 * 1024, limite - n + 1)):
                            n += len(bloco)
                            if n > limite:
                                break
                            destino.write(bloco)
                    if n > limite:
                        alvo.unlink()
                        recusados.append(i.filename)
                    else:
                        total += n
                _publicar_projeto(pasta, list(temporaria.iterdir()), recusados)
        except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError, OSError):
            N.enviar(f"⚠️ Não consegui extrair {N.esc(nome)}. Confira se o ZIP abre sem senha e mande de novo.", html=True)
            return
        if renomeados:
            N.enviar("ℹ️ Havia nomes repetidos em subpastas do zip; renomeei com o nome da pasta: "
                   + N.esc(", ".join(renomeados[:10])), html=True)
        if recusados:
            N.enviar("⚠️ Arquivos vazios ou acima do limite de extração. Reenvie " + N.esc(", ".join(recusados[:10])),
                   html=True)
        elif not total:
            N.enviar("⚠️ O ZIP não contém arquivos de projeto reconhecidos.")
    else:
        with tempfile.TemporaryDirectory(dir=pasta.parent) as tmp:
            preparado = Path(tmp) / nome
            preparado.write_bytes(conteudo)
            _publicar_projeto(pasta, [preparado], [])
    N.registrar("projeto para orçar", f"{digitos}: {nome}")
    if re.search(r"\bor[çc]ar\s+autom[aá]tico\b", msg.get("caption") or "", re.I):
        if _arquivos_pendentes(pasta.parent) or (Path(nome).suffix.lower() == ".zip" and not total):
            return menu_orcar(digitos)
        return _orcar_projeto(digitos)
    menu_orcar(digitos)


MARCA_DECISAO = {"manter": "✅", "retirar": "✖️", "alterar": "✏️"}
POR_PAGINA_DECISOES = 8


def _decididos(digitos):
    """Itens decididos pelo robô na última revisão, maior R$ primeiro: (rev, itens). O botão leva a revisão e a
    posição do item nesta lista (o id é longo e tem acento; o Telegram aceita só 64 bytes no botão)."""
    M = _montagem()
    rev = M.estado_obra(digitos).get("rev")
    try:
        r = json.loads((M.pasta_obra(digitos) / f"R{rev}" / "resultado.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return rev, []
    itens = r.get("decididos") or []
    anteriores = [d for d in itens if d["id"].startswith("levantamento-") and not d.get("base_levantamento")]
    if anteriores:
        # Em uma revisão anterior à inclusão da base, use a cópia publicada com ela.
        from sei_planilha_edificacao import bases_levantamento
        levantamento = _ler_json_orcamento(M.pasta_obra(digitos) / f"R{rev}" / "levantamento.json")
        bases = bases_levantamento(levantamento, r)
        for item in anteriores:
            if item["id"] in bases:
                item["base_levantamento"] = bases[item["id"]]
    if any(d.get("alternativas_sinapi") for d in itens):
        from sei_composicao_edificacao import base_metodo, metodos_demolicao
        for item in itens:
            if metodos_demolicao(item):
                item["base_metodo"] = base_metodo(item, r)
                item["_revisao_lista"] = rev
    return rev, sorted(itens, key=lambda d: (-(d.get("rs") or 0), d["id"]))


def _decisao_atual(it, decisoes):
    """(decisão gravada para o item, True se o valor do robô mudou mais de 2 % desde ela: volta a "a decidir")."""
    M = _montagem()
    d = next((x for x in decisoes if x.get("id") == it["id"]), None)
    if not d and (legada := it.get("id_decisao_legada")):
        d = next((x for x in decisoes if x.get("id") == legada
                  and all(x.get(k) == it.get(k) for k in ("rev", "decisao", "justificativa", "quando"))), None)
    if d and it["id"] == "matriz-riscos" and d.get("documentos_matriz") != it.get("documentos_matriz"):
        return None, False
    if d and it["id"].startswith("levantamento-") and d.get("base_levantamento") != it.get("base_levantamento"):
        return None, False
    if d and (it.get("base_metodo") or d.get("base_metodo") or d.get("codigo_metodo")):
        if d.get("base_metodo") != it.get("base_metodo"):
            return None, False
        if (d.get("codigo_metodo") and d.get("rev") != it.get("_revisao_lista")
                and d["codigo_metodo"] != it.get("metodo_aplicado")):
            return None, False
    ant, v = (d or {}).get("valor_robo"), it.get("valor")
    if d and isinstance(ant, (int, float)) and isinstance(v, (int, float)) and M.diverge(ant, v):
        return None, True
    return d, False


def _num_br(v):
    return f"{v:,.4f}".rstrip("0").rstrip(".").replace(",", "X").replace(".", ",").replace("X", ".") \
        if isinstance(v, (int, float)) else str(v if v is not None else "—")


def _item_da_lista(digitos, rev, i):
    """Item na posição i da revisão rev, ou None se a revisão mudou (lista velha) ou a posição não existe."""
    atual, itens = _decididos(digitos)
    if str(atual) != str(rev) or not (0 <= i < len(itens)):
        N.enviar("⚠️ Esta lista é de uma revisão anterior do orçamento. Abra 👤 Decisões do orçamentista no cartão "
               "mais recente.")
        return None
    return itens[i]


def lista_decisoes(digitos, pagina=1, msg_id=None):
    M = _montagem()
    rev, itens = _decididos(digitos)
    if not itens:
        N.enviar("Não há itens para decidir neste orçamento. Toque em 📐 Orçar projeto para montar uma revisão.")
        return
    decisoes = M.estado_obra(digitos).get("decisoes") or []
    atuais = [_decisao_atual(it, decisoes) for it in itens]
    voltaram = sum(1 for _, m in atuais if m)
    a_decidir = sum(1 for d, _ in atuais if not d)
    fora = sum(1 for it, (d, _) in zip(itens, atuais)            # gravadas depois da revisão: ainda fora da planilha
               if d and [d.get(k) for k in ("decisao", "novo_valor", "justificativa")]
               != [it.get(k) for k in ("decisao", "novo_valor", "justificativa")])
    paginas = (len(itens) - 1) // POR_PAGINA_DECISOES + 1
    pagina = min(max(pagina, 1), paginas)
    l = [f"🧑‍💼 <b>Decisões do orçamentista</b> · R{rev} · processo {N.esc(numero_do_processo(digitos))}",
         "",
         "Abra cada item para conferir a origem e as opções disponíveis. Os maiores valores vêm primeiro.",
         f"⏳ {a_decidir} a decidir · decididos: {len(itens) - a_decidir} de {len(itens)}"]
    if voltaram:
        l.append(f"⚠️ {N.plural(voltaram, 'item voltou', 'itens voltaram')} a decidir: o valor que calculei mudou mais "
                 "de 2 % desde a decisão.")
    if fora:
        l.append(f"ℹ️ {N.plural(fora, 'decisão ainda não entrou', 'decisões ainda não entraram')} na planilha. "
                 "Toque em 🔄 Refazer decisões.")
    l.append(f"Página {pagina} de {paginas}")
    ini = (pagina - 1) * POR_PAGINA_DECISOES
    itens_b = []
    for i in range(ini, min(ini + POR_PAGINA_DECISOES, len(itens))):
        d, mudou = atuais[i]
        marca = "⚠️" if mudou else MARCA_DECISAO.get((d or {}).get("decisao"), "⏳")
        item = itens[i]
        rotulo = _brl(item.get("rs"))
        if item["id"].startswith("levantamento-"):
            rotulo = "Medição " + item["id"].removeprefix("levantamento-")[:23]
        elif item.get("base_metodo"):
            rotulo = f"SINAPI {d['codigo_metodo']}" if d and d.get("codigo_metodo") else "Método"
        itens_b.append(N.b(f"{marca} {rotulo} · {item['descricao'][:45]}", f"od:it:{digitos}:{rev}:{i}"))
    teclado = [[x] for x in itens_b]                     # um por fileira: valor + descrição legíveis
    if paginas > 1:
        teclado.append([N.b("◀️ Primeira", f"od:lst:{digitos}:1"),
                        N.b("◀️", f"od:lst:{digitos}:{max(1, pagina - 1)}"),
                        N.b(f"{pagina}/{paginas}", "noop"),
                        N.b("▶️", f"od:lst:{digitos}:{min(paginas, pagina + 1)}"),
                        N.b("▶️ Última", f"od:lst:{digitos}:{paginas}")])
    teclado.append([N.b("🔄 Refazer decisões", f"od:gen:{digitos}")])
    teclado.append([N.b("🗂️ Cartão", f"pc:{digitos}"), N.b("🏠 Início", "aj:inicio")])
    botoes = CM._filtrar(teclado)
    if msg_id:
        N.editar(msg_id, "\n".join(l), html=True, botoes=botoes)
    else:
        N.enviar("\n".join(l), html=True, botoes=botoes)


def tela_item_decisao(digitos, rev, i, msg_id=None, aviso=""):
    M = _montagem()
    it = _item_da_lista(digitos, rev, i)
    if not it:
        return
    d, mudou = _decisao_atual(it, M.estado_obra(digitos).get("decisoes") or [])
    origem = it.get("origem") or ""
    from sei_composicao_edificacao import metodos_demolicao
    metodos = metodos_demolicao(it)
    levantamento = it["id"].startswith("levantamento-") and not it.get("servico_id")
    if levantamento:
        from sei_planilha_edificacao import origem_levantamento
        origem = origem_levantamento(origem)
    for prefixo, rotulo in (("premissa declarada —", "📌 Premissa (adotei sem dado do projeto):"),
                            ("sugestão do robô —", "ℹ️ Sugestão minha:")):
        if origem.startswith(prefixo):
            origem = f"{rotulo} {origem[len(prefixo):].strip()}"
            break
    else:
        origem = f"De onde veio: {origem}"
    _, itens = _decididos(digitos)
    l = [f"🧑‍💼 <b>{N.esc(it['descricao'][:720])}</b>", f"Item {i + 1} de {len(itens)} · R{rev}", ""]
    if levantamento:
        l.extend([N.esc(str(it.get("motivo") or "Confira a medição no projeto.")[:600]), N.esc(origem[:900]), "",
                  "Para incluir o serviço, corrija o levantamento e refaça o orçamento. "
                  "Se a linha estiver fora do escopo, use Retirar e justifique.", ""])
    else:
        l.extend([f"Valor que calculei: <b>{_num_br(it.get('valor'))} {N.esc(it.get('unidade') or '')}</b>",
                  f"Peso no orçamento onerado: <b>{_brl(it.get('rs'))}</b>", N.esc(origem[:900]), ""])
    if metodos:
        l.append("Escolha somente se o método e a destinação do material estiverem definidos no projeto.")
        for codigo, opcao in metodos.items():
            l.append(f"• <b>SINAPI {codigo}</b> · {N.esc(opcao['descricao'][:170])}")
        l.append("")
    if mudou:
        l.append("⚠️ O valor que calculei mudou mais de 2 % desde a decisão anterior. Decida de novo.")
    if d:
        l.append(f"{MARCA_DECISAO[d['decisao']]} {N.esc(M.frase_decisao(d).rstrip(' —'))} ({N.esc(d.get('servidor') or '')})")
    else:
        l.append("⏳ A decidir.")
    if aviso:
        l.append(aviso)
    a = f"{digitos}:{rev}:{i}"
    acoes = ([N.b("📐 Conferir projeto", f"op:ini:{digitos}")] if levantamento or metodos
             else [N.b("✅ Manter", f"od:m:{a}")])
    if not it["id"].startswith(("norma:", "edicao-")):
        acoes.append(N.b("✖️ Retirar", f"od:r:{a}"))
        if not levantamento and not metodos and it.get("tipo_normativo") != "adequacao_fonte":
            acoes.append(N.b("✏️ Alterar", f"od:a:{a}"))
    teclado = [[N.b(f"📋 Conferir SINAPI {codigo}", f"od:sin:{a}:{codigo}")] for codigo in metodos]
    teclado.append(acoes)
    if d and d["decisao"] == "manter" and not d.get("justificativa"):
        teclado.append([N.b("💬 Motivo", f"od:j:{a}")])
    teclado.append([N.b("◀️ Voltar", f"od:lst:{digitos}:{i // POR_PAGINA_DECISOES + 1}"), N.b("🏠 Início", "aj:inicio")])
    botoes = CM._filtrar(teclado)
    if msg_id:
        N.editar(msg_id, "\n".join(l), html=True, botoes=botoes)
    else:
        N.enviar("\n".join(l), html=True, botoes=botoes)


def _exige_motivo_tecnico(item):
    return (item["id"].startswith(("edicao-", "norma:"))
            or item["id"] in {"art-orcamento", "matriz-riscos", "recurso-misto"}
            or item.get("tipo_normativo") == "adequacao_fonte")


def _pode_decidir():
    # A resposta escrita pode chegar até meia hora depois de o botão ser exibido.
    return _tem("orcamento") and US.permitido(US.nivel_de(N.chat_atual()), botao="od:m:")


def gravar_decisao(digitos, it, rev, decisao, novo_valor=None, justificativa="", *, codigo_metodo=None):
    """Grava (ou troca) a decisão do item em estado_obra. Devolve o texto do problema, ou "" se gravou."""
    if not _pode_decidir():
        return "sem permissão para decidir neste orçamento"
    M = _montagem()
    try:
        rev = int(rev)
    except (TypeError, ValueError):
        return "revisão inválida"
    d = {"id": it["id"], "decisao": decisao, "novo_valor": novo_valor, "justificativa": justificativa.strip(),
         "servidor": US.nome_de(N.chat_atual()), "quando": datetime.now().isoformat(timespec="seconds"),
         "rev": int(rev), "valor_robo": it.get("valor")}
    if it.get("documentos_matriz"):
        d["documentos_matriz"] = it["documentos_matriz"]
    try:
        M.validar_decisoes([d])
    except ValueError as e:
        return str(e).split(": ", 1)[-1]
    with _TRAVA_ORCANDO:                # revisão em andamento grava o estado no fim: a decisão se perderia
        if digitos in ORCANDO:
            return "estou refazendo o orçamento deste processo. Decida de novo quando a revisão nova chegar"
        est = M.estado_obra(digitos)
        if est.get("modalidade") in MODALIDADES_TABULARES:
            atual, itens = _decididos(digitos)
            if atual != rev or not any(item["id"] == it["id"] for item in itens):
                return "use a lista de decisões da revisão atual"
            if decisao == "alterar":
                valor = M.numero(novo_valor)
                if valor is None or not 0 <= valor < float("inf"):
                    return "informe uma quantidade não negativa"
                d["novo_valor"] = valor
            r = _ler_json_orcamento(M.pasta_obra(digitos) / f"R{rev}" / "resultado.json")
            item_atual = next(item for item in itens if item["id"] == it["id"])
            if item_atual.get("base_levantamento"):
                d["base_levantamento"] = item_atual["base_levantamento"]
            if item_atual.get("base_metodo") or codigo_metodo is not None:
                from sei_composicao_edificacao import metodos_demolicao
                metodos = metodos_demolicao(item_atual)
                if not metodos or not AN.acesso_processo_avulso(numero_do_processo(digitos)):
                    return "o método não está disponível nesta revisão"
                d["base_metodo"] = item_atual["base_metodo"]
                if decisao != "retirar" or codigo_metodo is not None:
                    if decisao != "manter" or codigo_metodo not in metodos:
                        return "escolha uma das composições da revisão ou confira o levantamento"
                    if not d["justificativa"]:
                        return "informe a justificativa técnica do método escolhido"
                    d["codigo_metodo"] = codigo_metodo
                    d["justificativa"] = f"SINAPI {codigo_metodo} · {d['justificativa']}"
            if it["id"] in {"art-orcamento", "matriz-riscos", "recurso-misto"}:
                if decisao != "manter" or not d["justificativa"]:
                    return "use Manter e informe o documento ou a providência adotada"
                if it["id"] == "matriz-riscos" and item_atual.get("documentos_matriz"):
                    d["documentos_matriz"] = item_atual["documentos_matriz"]
            elif it["id"].startswith("edicao-") or item_atual.get("tipo_normativo") == "adequacao_fonte":
                if (decisao == "manter" and not d["justificativa"] or decisao not in ("manter", "retirar")
                        or decisao == "retirar" and it["id"].startswith("edicao-")):
                    return "use Manter e registre o motivo técnico"
            elif decisao != "retirar" and (not any(i["id"] == item_atual.get("servico_id") for i in r.get("itens", []))
                    or it["id"].startswith("bdi-") or item_atual.get("tipo_normativo") == "fonte_fora_da_ordem"):
                return "resolva a pendência na fonte, em Dados da obra ou na devolução da planilha"
            if any(all(x.get(k) == d.get(k) for k in (
                    "id", "decisao", "novo_valor", "justificativa", "rev", "documentos_matriz", "base_levantamento",
                    "base_metodo", "codigo_metodo"))
                   for x in est.get("decisoes") or []):
                return ""
        elif _exige_motivo_tecnico(it) and (decisao != "manter" or not d["justificativa"]):
            return "use Manter e registre o motivo técnico"
        est["decisoes"] = [x for x in est.get("decisoes") or [] if x.get("id") != it["id"]] + [d]
        M.gravar_estado_obra(digitos, est)
    N.registrar("decisão do orçamento", f"{digitos} R{rev} {it['id']}: {decisao}")
    return ""


EXEMPLO_ALTERAR = "<code>1,20; largura da vala no projeto revisado</code>"


def pedir_texto_decisao(digitos, rev, i, modo):
    """✖️ Retirar (r), ✏️ Alterar (a) ou o motivo opcional do ✅ Manter (m): espera o texto por 30 min."""
    it = _item_da_lista(digitos, rev, i)
    if not it:
        return
    opcao = None
    if modo.startswith("sin-"):
        from sei_composicao_edificacao import metodos_demolicao
        opcao = metodos_demolicao(it).get(modo[4:])
        if not opcao or not _pode_decidir() or not AN.acesso_processo_avulso(numero_do_processo(digitos)):
            return N.enviar("A composição não está disponível. Confira a revisão atual.")
    N.ESPERAS[N.chat_atual()] = {"acao": "orc_decisao", "extra": f"{digitos}:{rev}:{modo}:{it['id']}",
                             "ate": time.time() + 1800, "unidade": sei_unidades.ativa()}
    titulo = N.esc(it["descricao"][:720])
    if opcao:
        texto = (f"📋 <b>SINAPI {opcao['codigo']} · {N.esc(opcao['mes'])}</b>\n{titulo}\n\n"
                 f"{N.esc(opcao['descricao'])}\n\n"
                 "Para confirmar, informe o documento ou a orientação técnica que define o método e o "
                 "reaproveitamento. Confira também o que está incluído na remoção. "
                 "Se faltar essa definição, escreva cancelar para sair sem mudar a decisão.")
    elif modo == "r" and it["id"].startswith("levantamento-"):
        from sei_planilha_edificacao import origem_levantamento
        local = N.esc(origem_levantamento(it.get("origem"))[:900])
        texto = (f"✖️ <b>Retirar do levantamento</b>\n{titulo}\n{local}\n\n"
                 "A medição ainda está pendente. Informe por que esta linha deve ficar fora do orçamento.")
    elif modo == "r":
        texto = (f"✖️ <b>Retirar do orçamento</b>\n{titulo}\n\nO item fica com zero na planilha; as fórmulas não mudam.\n"
                 "Mande a justificativa: por que o item sai. Sem ela, não gravo.")
    elif modo == "a":
        texto = (f"✏️ <b>Alterar o valor</b>\n{titulo}\n\nValor que calculei: {_num_br(it.get('valor'))} "
                 f"{N.esc(it.get('unidade') or '')}.\nMande o novo valor e a justificativa, separados por ponto e "
                 f"vírgula. Exemplo: {EXEMPLO_ALTERAR}\nSem justificativa, não gravo.")
    else:
        texto = f"📝 <b>Motivo para manter</b>\n{titulo}\n\nMande o motivo em uma frase."
    N.enviar(texto, html=True, botoes=MN.teclado("Digite aqui"))


def responder_decisao(extra, texto):
    if not _pode_decidir():
        return N.enviar("Sem permissão para decidir neste orçamento. A resposta foi descartada.")
    digitos, rev, modo, id_ = extra.split(":", 3)
    _, itens = _decididos(digitos)
    i = next((k for k, it in enumerate(itens) if it["id"] == id_), None)
    it = _item_da_lista(digitos, rev, i if i is not None else -1)
    if not it:
        return
    texto = texto.strip()
    if modo.startswith("sin-") and texto.casefold() in ("cancelar", "/cancelar", "❌ cancelar", "não", "nao"):
        N.enviar("Escolha cancelada. A decisão anterior foi preservada.")
        return
    if modo == "a":
        valor, _, just = texto.partition(";")
        valor, just = valor.strip(), just.strip()
        if _montagem().numero(valor) is None:
            problema = (f"“{N.esc(valor[:40])}” não é um número. Mande o novo valor e a justificativa, separados por "
                        f"ponto e vírgula. Exemplo: {EXEMPLO_ALTERAR}")
        elif not just:
            problema = ("falta a justificativa. Mande o novo valor e o motivo, separados por ponto e vírgula. "
                        f"Exemplo: {EXEMPLO_ALTERAR}")
        else:
            problema = gravar_decisao(digitos, it, rev, "alterar", valor, just)
    elif modo.startswith("sin-"):
        problema = gravar_decisao(digitos, it, rev, "manter", justificativa=texto, codigo_metodo=modo[4:])
    elif modo == "r":
        problema = ("falta a justificativa. Escreva por que o item sai do orçamento e mande de novo." if not texto
                    else gravar_decisao(digitos, it, rev, "retirar", None, texto))
    else:
        problema = gravar_decisao(digitos, it, rev, "manter", None, texto)
    if problema:
        if "refazendo" not in problema:     # mesma espera: a pessoa corrige e manda de novo
            N.ESPERAS[N.chat_atual()] = {"acao": "orc_decisao", "extra": extra, "ate": time.time() + 1800,
                                     "unidade": sei_unidades.ativa()}
        N.enviar(f"⚠️ Não gravei: {problema}", html=True)
        return
    tela_item_decisao(digitos, rev, i, aviso="✔️ Decisão gravada. Ela entra na planilha quando você tocar em "
                                             "🔄 Refazer decisões.")


# Contas em Python (sem Claude): respondem na hora e não gastam o plano. Botões op:rec, op:prc, op:prp, op:cmp.
ESPERAS_ORC_NOVO = ("orc_recape", "orc_preco_busca", "orc_preco_pesq", "orc_comp")
SOLUCOES_RECAPE = {"reconstrucao": "reconstrucao", "fresagem e recape": "fresagem_recape", "micro": "micro",
                   "microrrevestimento": "micro", "lama": "lama", "lama asfaltica": "lama"}
PREMISSAS_FORM = ("fresagem_cm", "cbuq_reconstrucao_cm", "cbuq_recape_cm", "base_cm", "dt_jazida_km", "dt_massa_km",
                  "dt_entulho_km", "dt_ligante_km", "indice_pav")


def _sa(s):
    """Minúsculas, sem acento e sem espaço sobrando."""
    import unicodedata
    sem = "".join(c for c in unicodedata.normalize("NFD", str(s)) if not unicodedata.combining(c))
    return " ".join(sem.lower().split())


def _numero_br(s):
    """'1500', '1.500' (milhar), '1.500,5' ou '12,5' → float; None se não for número positivo. Ponto sozinho com
    outro tamanho de grupo ('1.5') é recusado: decimal é com vírgula."""
    s = s.strip()
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", s) or re.fullmatch(r"\d{1,3}(\.\d{3})*,\d+", s):
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d+,\d+", s):
        s = s.replace(",", ".")
    elif not re.fullmatch(r"\d+", s):
        return None
    v = float(s)
    return v if v > 0 else None


def _mes_aaaa_mm(s):
    m = re.fullmatch(r"(\d{1,2})/(\d{4})", s.strip())
    return f"{m.group(2)}-{int(m.group(1)):02d}" if m and 1 <= int(m.group(1)) <= 12 else None


def form_recape():
    import sei_recape
    linhas = ["área: ", "solução: ", "data-base: ", "regime: "] + [
        f"{sei_recape.PREMISSAS[k][2]} ({sei_recape.PREMISSAS[k][1]}): " if sei_recape.PREMISSAS[k][1] else
        f"{sei_recape.PREMISSAS[k][2]}: " for k in PREMISSAS_FORM]
    return ("💰 <b>Orçar recapeamento</b>\nCopie o modelo, preencha e mande de volta (um campo por linha). "
            "Só <b>área</b> e <b>solução</b> são obrigatórias; o resto em branco usa o padrão.\n"
            "<code>" + "\n".join(linhas) + "</code>\n"
            "Área em m² (milhar com ponto, decimal com vírgula: 1.500 ou 1.500,5). Solução: reconstrução, "
            "fresagem e recape, micro ou lama. Data-base: MM/AAAA (em branco, a "
            "mais nova que o robô tem). Regime: onerado ou desonerado (padrão onerado). As demais linhas trocam as "
            "premissas do orçamento; mande só as que quiser mudar.")


def ler_form_recape(texto):
    """Formulário do recapeamento → ({area_m2, solucao, mes, regime, premissas}, [erros em linguagem simples])."""
    import sei_recape
    rotulos = {_sa(sei_recape.PREMISSAS[k][2]): k for k in PREMISSAS_FORM}
    d, erros = {"area_m2": None, "solucao": None, "mes": None, "regime": "onerado", "premissas": {}}, []
    for linha in texto.splitlines():
        chave, _, valor = linha.partition(":")
        chave, valor = _sa(re.sub(r"\([^)]*\)\s*$", "", chave)), valor.strip()
        if not chave or not valor:
            continue
        if chave in ("area", "area m2"):
            d["area_m2"] = _numero_br(valor)
            if d["area_m2"] is None:
                erros.append(f"área “{valor}”: mande um número maior que zero, em m² (ex.: 1500, 1.500 ou 1.500,5; "
                             "use vírgula para decimais)")
        elif chave == "solucao":
            d["solucao"] = SOLUCOES_RECAPE.get(_sa(valor))
            if not d["solucao"]:
                erros.append(f"solução “{valor}”: use reconstrução, fresagem e recape, micro ou lama")
        elif chave in ("data-base", "data base"):
            d["mes"] = _mes_aaaa_mm(valor)
            if not d["mes"]:
                erros.append(f"data-base “{valor}”: use MM/AAAA (ex.: 08/2026)")
        elif chave == "regime":
            d["regime"] = _sa(valor)
            if d["regime"] not in ("onerado", "desonerado"):
                erros.append(f"regime “{valor}”: use onerado ou desonerado")
        elif chave in rotulos:
            v = _numero_br(valor)
            if v is None:
                erros.append(f"{linha.partition(':')[0].strip()} “{valor}”: mande um número maior que zero "
                             "(use vírgula para decimais)")
            else:
                d["premissas"][rotulos[chave]] = v
        else:
            erros.append(f"“{linha.partition(':')[0].strip()}” não é um campo do modelo")
    if d["area_m2"] is None and not any(e.startswith("área") for e in erros):
        erros.append("falta a área, em m² (ex.: área: 1500)")
    if d["solucao"] is None and not any(e.startswith("solução") for e in erros):
        erros.append("falta a solução: reconstrução, fresagem e recape, micro ou lama")
    return d, erros


def _fonte_projetos(token):
    """FONTE digitada (chave inteira ou começo único, sem hífen) → (chave de sei_projetos_preco.FONTES, erro)."""
    import sei_projetos_preco as P
    t = token.upper().replace("-", "")
    achadas = [k for k in P.FONTES if k == t] or [k for k in P.FONTES if k.startswith(t)]
    if len(achadas) == 1:
        return achadas[0], None
    if achadas:
        return None, f"fonte “{token}” é ambígua; escreva uma destas: {', '.join(achadas)}"
    return None, f"“{token}” não é uma fonte (ex.: SUDECAP, DERMG, GOINFRA ou UNIDADE_R1)"


def ler_linha_pesquisa(linha):
    """'serviço | unidade | quantidade | FONTE código | …' → ({servico, unidade, quantidade, refs}, erro|None)."""
    campos = [c.strip() for c in linha.split("|")]
    if len(campos) < 4 or not all(campos[:3]):
        return None, f"“{linha.strip()[:50]}”: use serviço | unidade | quantidade | FONTE código"
    qtd = _numero_br(campos[2])
    if qtd is None:
        return None, (f"“{campos[0]}”: quantidade “{campos[2]}” não é um número maior que zero "
                      "(use vírgula para decimais)")
    refs = []
    for c in campos[3:]:
        partes = c.split()
        if len(partes) != 2:
            return None, f"“{campos[0]}”: “{c}” não é FONTE código"
        fonte, erro = _fonte_projetos(partes[0])
        if erro:
            return None, f"“{campos[0]}”: {erro}"
        if fonte in dict(refs):
            return None, f"“{campos[0]}”: a fonte {fonte} aparece mais de uma vez; ponha só um código por fonte"
        refs.append((fonte, partes[1]))
    return {"servico": campos[0], "unidade": campos[1], "quantidade": qtd, "refs": refs}, None


def ler_pedido_composicao(texto):
    """'FONTE código [regime] [MM/AAAA] [base]' → ((fonte, código, regime, mês AAAA-MM|None, base|None), erro|None).
    A base (SINAPI ou GOINFRA, padrão SINAPI) só vale para a SEINFRA."""
    t = texto.split()
    if len(t) < 2 or t[0].upper() not in ("SINAPI", "SICRO", "GOINFRA", "SEINFRA"):
        return None, "use FONTE código (SINAPI, SICRO, GOINFRA ou SEINFRA), ex.: SINAPI 92824 desonerado"
    fonte, regime, mes, base = t[0].upper(), "onerado", None, None
    for x in t[2:]:
        if _sa(x) in ("onerado", "desonerado"):
            regime = _sa(x)
        elif _mes_aaaa_mm(x):
            mes = _mes_aaaa_mm(x)
        elif fonte == "SEINFRA" and x.upper() in ("SINAPI", "GOINFRA"):
            base = x.upper()
        else:
            return None, (f"não entendi “{x}”: depois do código, só o regime (onerado ou desonerado), o mês (MM/AAAA)"
                          + (" e a base (SINAPI ou GOINFRA)" if fonte == "SEINFRA" else ""))
    return (fonte, t[1], regime, mes, "SINAPI" if fonte == "SEINFRA" and not base else base), None


def _mes_mais_novo_comp(fonte):
    """Mês (AAAA-MM) mais novo com índice de composições da fonte; None se não há."""
    import sei_composicoes as C
    return max(C.meses(fonte), default=None)


def _mes_txt(mes):
    return f"{mes[5:]}/{mes[:4]}"


def _orc_seguro(rotulo, funcao, *args):
    """Roda a conta; erro vira mensagem simples e linha no log, nunca derruba o robô."""
    try:
        funcao(*args)
    except Exception as e:
        N.evento("erro", onde=rotulo, erro=repr(e)[:300])
        N.enviar(f"❌ Não consegui concluir ({rotulo}). Confira os dados e tente de novo; se continuar, avise o "
               "administrador.")


def _enviar_planilha(gerar, resultado, nome, legenda):
    with tempfile.TemporaryDirectory() as tmp:
        N.enviar_arquivo(gerar(resultado, Path(tmp) / nome), legenda)


def _recapear(d):
    import sei_recape
    import sei_tabelas as T
    mes = d["mes"] or max(T.meses_no_indice("GOINFRA_INFRA"), default=None)
    if not mes:
        N.enviar("⚠️ O robô ainda não tem nenhuma tabela de preços da GOINFRA. Avise o administrador.")
        return
    try:
        res = sei_recape.orcar(d["area_m2"], d["solucao"], mes, d["regime"], **d["premissas"])
    except ValueError as e:
        N.enviar(f"⚠️ Não consegui orçar: {N.esc(str(e))}.", html=True)
        return
    N.registrar("orçamento de recapeamento", f"{d['solucao']} {d['area_m2']} m²")
    N.enviar(sei_recape.texto(res))
    _enviar_planilha(sei_recape.planilha, res, "orcamento_recapeamento.xlsx", "📊 Planilha do recapeamento")


def _buscar_projetos(termo):
    import sei_projetos_preco as P
    achados = P.buscar(termo)
    if not achados:
        N.enviar(f"Não achei preço de projeto com “{termo}”. Tente menos palavras ou outro termo "
               "(se o índice ainda não foi montado, ele é montado na atualização da noite).")
        return
    linhas = [f"💰 <b>Preços de projetos</b> · “{N.esc(termo)}”"]
    for fonte in P.FONTES:
        itens = [i for i in achados if i["fonte"] == fonte]
        if not itens:
            continue
        f = P.FONTES[fonte]
        linhas.append(f"\n<b>{N.esc(f['rotulo'])}</b> (na pesquisa, escreva <code>{fonte}</code>)")
        for i in itens[:8]:
            marca = (f" · preço de {f['regional']}" if f["regional"] else "") + (" · rascunho" if f["rascunho"] else "")
            linhas.append(f"• <code>{N.esc(i['codigo'])}</code> {N.esc(i['descricao'][:70])} · {N.esc(i['unidade'])} · "
                          f"{_brl(i['preco'])} · {N.esc(str(i['data_base']))}{marca}")
        if len(itens) > 8:
            linhas.append(f"… e mais {len(itens) - 8} nesta fonte; use mais palavras para afinar.")
    N.enviar("\n".join(linhas), html=True, botoes={"inline_keyboard": [[N.b("📋 Montar pesq.", "op:prp")]]})


def _montar_pesquisa(itens):
    import sei_projetos_preco as P
    res = P.pesquisa(itens)
    N.registrar("pesquisa de preços de projetos", f"{len(itens)} serviço(s)")
    N.enviar(P.texto(res))
    _enviar_planilha(P.planilha, res, "pesquisa_precos_projetos.xlsx", "📊 Planilha da pesquisa de preços")


def _abrir_composicao(pedido):
    import sei_composicoes as C
    fonte, codigo, regime, mes, base = pedido
    mes = mes or _mes_mais_novo_comp(fonte)
    if not mes:
        N.enviar(f"Ainda não há composições montadas para {fonte}. O índice é montado na atualização da noite.")
        return
    comp = C.abrir(fonte, mes, codigo, regime, base) if base else C.abrir(fonte, mes, codigo, regime)
    if comp is None:
        N.enviar(f"Não achei a composição {codigo} do {fonte} em {_mes_txt(mes)}. Confira o código.")
        return
    cabeca = f"📋 {fonte} {codigo} · {_mes_txt(mes)} · {regime}" + (f" · base {base}" if base else "") + "\n"
    if comp.get("itens") == [] and "total" in comp and comp["total"] is None:   # sem índice ou fonte: só o aviso
        N.enviar(cabeca + "\n".join(f"⚠️ {a}" for a in comp.get("alertas") or ["composição sem itens"]))
        return
    N.enviar(cabeca + C.texto(comp))


def responder_orcamento_novo(acao, texto, digitos=""):
    """Resposta digitada às três entradas novas. Erro no que foi digitado: diz qual e espera de novo."""
    erros, tarefa = [], None
    if acao == "orc_recape":
        d, erros = ler_form_recape(texto)
        tarefa = (_orc_seguro, "orçamento de recapeamento", _recapear, d)
    elif acao == "orc_preco_busca":
        tarefa = (_orc_seguro, "busca de preços de projetos", _buscar_projetos, texto.strip())
    elif acao == "orc_preco_pesq":
        import sei_projetos_preco as P
        indice = P.carregar()
        indexados = {(i["fonte"], i["codigo"]): i for i in (indice or {}).get("itens", [])}
        itens = []
        if indice is None:
            erros.append("o índice de preços de projetos ainda não foi montado (a atualização da noite monta)")
        for linha in (x for x in texto.splitlines() if x.strip()):
            it, erro = ler_linha_pesquisa(linha)
            precos = {}
            for fonte, cod in (it or {}).get("refs", []):
                achado = indexados.get((fonte, cod))
                if achado is None:
                    if indice is not None:
                        erros.append(f"“{it['servico']}”: não achei o código {cod} em {P.FONTES[fonte]['rotulo']}")
                else:
                    precos[fonte] = (cod, achado["preco"])
            if erro:
                erros.append(erro)
            elif it and indice is not None:
                itens.append({"servico": it["servico"], "unidade": it["unidade"], "quantidade": it["quantidade"],
                              "precos": precos})
        if not itens and not erros:
            erros.append("não encontrei nenhuma linha; use serviço | unidade | quantidade | FONTE código")
        tarefa = (_orc_seguro, "pesquisa de preços de projetos", _montar_pesquisa, itens)
    elif acao == "orc_comp":
        pedido, erro = ler_pedido_composicao(texto)
        erros = [erro] if erro else []
        tarefa = (_orc_seguro, "abertura de composição", _abrir_composicao, pedido)
    if erros:
        N.ESPERAS[N.chat_atual()] = {"acao": acao, "extra": digitos, "ate": time.time() + 900, "unidade": sei_unidades.ativa()}
        N.enviar("⚠️ Não entendi:\n" + "\n".join(f"• {N.esc(e)}" for e in erros) + "\nCorrija e mande de novo. O que você "
               f"mandou, para copiar:\n<code>{N.esc(texto)}</code>", html=True,
                 botoes=_cancelar_espera_orcamento(acao, digitos))
    else:
        N.em_thread(*tarefa)
    return True


def _cancelar_espera_orcamento(acao, digitos):
    return {"inline_keyboard": [[N.b("✖️ Cancelar", f"op:cancelar:{digitos}:{acao}")]]}


def pedir_orcamento_novo(sub, digitos=""):
    """Botões op:rec, op:prc, op:prp e op:cmp: guarda a espera e mostra o que mandar."""
    acao, aviso = {
        "rec": ("orc_recape", None),
        "prc": ("orc_preco_busca", "💰 <b>Preços de projetos</b>\nDigite o que procura (ex.: "
                                   "<code>projeto geométrico</code> ou <code>sondagem</code>). Mostro o preço de cada "
                                   "fonte, com código, unidade e data-base."),
        "prp": ("orc_preco_pesq", "📋 <b>Pesquisa de preços</b>\nUma linha por serviço, no formato\n"
                                  "<code>serviço | unidade | quantidade | FONTE código | FONTE código</code>\n"
                                  "Ex.: <code>Projeto geométrico | km | 3 | SUDECAP_CONSULTORIA 62.03.01 | "
                                  "GOINFRA_PROJETOS 45831</code>\nA pesquisa compara o custo sem BDI (Instrução Normativa SEMAD "
                                  "nº 4, de 3 de dezembro de 2026 [IN 004/2026-SEMAD], arts. 20 a 22)."),
        "cmp": ("orc_comp", "💰 <b>Abrir composição</b>\nDigite <code>FONTE código [regime] [MM/AAAA]</code>, ex.: "
                            "<code>SINAPI 92824 desonerado</code>, <code>SICRO 4011463</code>, "
                            "<code>GOINFRA 41811</code>, <code>SEINFRA 20-005 onerado GOINFRA</code> (a base da "
                            "SEINFRA é SINAPI ou "
                            "GOINFRA; sem base, SINAPI). Sem mês, uso o mais novo; sem regime, onerado."),
    }[sub]
    N.ESPERAS[N.chat_atual()] = {"acao": acao, "extra": digitos, "ate": time.time() + 900, "unidade": sei_unidades.ativa()}
    N.enviar(aviso or form_recape(), html=True, botoes=_cancelar_espera_orcamento(acao, digitos))


def tratar_botao_orcar(acao, resto, msg_id, *, processo=""):
    if not _tem("orcamento"):
        N.enviar("🔒 O orçamento a partir de projeto só existe na caixa da GERCON. Para usá-lo, troque de caixa em "
               "📍 Caixas.")
        return
    partes = resto.split(":")
    sub, digitos = partes[0], (partes[1] if len(partes) > 1 else "")
    if digitos and not digitos.isdigit():        # botão forjado: o número vira nome de pasta (pasta_obra)
        return
    if acao == "op" and sub == "ini":
        menu_orcar(digitos, msg_id)
    elif acao == "op" and sub == "modelo" and len(partes) == 3:
        if re.fullmatch(r"[0-9]{14}", digitos) and partes[2] in ("civil", "infra"):
            N.em_thread(_enviar_modelo, digitos, partes[2] == "infra")
    elif acao == "op" and sub == "previa" and len(partes) == 3:
        if re.fullmatch(r"[0-9]{14}", digitos) and re.fullmatch(r"[1-9][0-9]{0,6}", partes[2]):
            N.em_thread(abrir_previa, digitos, int(partes[2]))
    elif acao == "op" and sub == "medicoes" and len(partes) == 3:
        if re.fullmatch(r"[0-9]{14}", digitos) and re.fullmatch(r"[0-9a-f]{20}", partes[2]):
            N.em_thread(_enviar_medicoes, digitos, partes[2])
    elif acao == "op" and sub == "ok":
        N.editar(msg_id, "⏳ Orçando o projeto…")
        N.em_thread(orcar_projeto, digitos)
    elif acao == "op" and sub == "fonte" and len(partes) == 4:
        _confirmar_origem_do_orcamento(digitos, *partes[2:], msg_id)
    elif acao == "op" and sub == "x":
        N.editar(msg_id, "✖️ Orçamento cancelado.")
    elif acao == "op" and sub == "cancelar" and len(partes) == 3:
        # 2026-12-06.3 (dono): sai da espera do orçamento e volta ao cartão quando há processo.
        tipo = partes[2]
        if tipo in (*ESPERAS_ORC_NOVO, "orc_info"):
            # 2026-12-06.6 (dono): avisa ao cancelar uma etapa encerrada.
            if not MN.cancelar_espera(tipo, digitos, sei_unidades.ativa()):
                MN.etapa_encerrada(msg_id)
                return
            if digitos:
                N.editar(msg_id, "✖️ Preenchimento cancelado.")
                CM.enviar_cartao(digitos, buscar_no_sei=False)
            else:
                MN.mostrar_menu("caixa", msg_id)
    elif acao == "op" and sub in ("rec", "prc", "prp", "cmp"):
        pedir_orcamento_novo(sub, processo)
    elif acao == "op" and sub == "inf":
        N.ESPERAS[N.chat_atual()] = {"acao": "orc_info", "extra": digitos, "ate": time.time() + 900,
                                     "unidade": sei_unidades.ativa()}
        est = _montagem().estado_obra(digitos)
        civil = _formulario_civil(digitos, est)
        quadro_infra = (est.get("_escopo_civil") or {}).get("infraestrutura")
        formulario = FORM_INFO_QUADRO if quadro_infra else FORM_INFO_CIVIL if civil else FORM_INFO_OBRA
        N.enviar(formulario, html=True,
                 botoes=_cancelar_espera_orcamento("orc_info", digitos))
    elif acao == "op" and sub == "apr" and len(partes) >= 4:
        M = _montagem()
        papel, pasta_id = partes[2], partes[3]
        pasta = sei_unidades.raiz() / "envios" / "orcamentos" / re.sub(r"[^\w]", "", pasta_id)
        try:                                        # a planilha conferida (não o comparativo_R+1 gerado ao lado)
            arq = pasta / Path(json.loads((pasta / "conferencia.json").read_text(encoding="utf-8"))["arquivo"]).name
        except (OSError, ValueError, KeyError, TypeError):
            arq = None
        if not arq or not arq.exists():
            arq = next((a for a in sorted(pasta.glob("*")) if a.suffix.lower() in (".xls", ".xlsx", ".xlsm")
                        and not a.name.lower().startswith("comparativo_")), None)
        if not arq or papel not in M.PAPEIS:
            N.enviar("⚠️ Não encontrei a planilha recebida. Mande-a de novo com o número do processo na legenda.")
            return
        with _TRAVA_ORCANDO:            # o orçamento em andamento grava o estado no fim: a aprovação se perderia
            if digitos in ORCANDO:
                N.enviar("⏳ Estou refazendo o orçamento deste processo. Aprove de novo quando a revisão chegar.")
                return
            civil = M.estado_obra(digitos).get("modalidade") in MODALIDADES_TABULARES
            try:
                M.marcar_aprovada(digitos, arq, papel, "telegram")
            except (OSError, ValueError) as erro:
                N.enviar(f"⚠️ {N.esc(str(erro))}", html=True)
                return
        if civil:
            N.editar(msg_id, "✅ Devolução confirmada. Recalculando os três arquivos da próxima revisão…")
            N.em_thread(orcar_projeto, digitos)
            return
        N.registrar("orçamento aprovado", f"{digitos} {papel}: {arq.name}")
        N.editar(msg_id, f"✅ {N.esc(arq.name)} é agora a versão aprovada ({papel}). A próxima revisão parte dela.", html=True)
    elif acao == "oj" and sub == "sei":
        M = _montagem()
        plan, est = _versao_final(digitos)
        if est.get("aprovada") and est.get("modalidade") not in MODALIDADES_TABULARES:
            N.editar(msg_id, "⏳ Vou montar uma nova revisão com as devoluções aprovadas. "
                             "Confirme a juntada quando receber as três planilhas.")
            N.em_thread(orcar_projeto, digitos)
            return
        resultado = _revisao_compativel_para_juntada(M, digitos, est, plan)
        if not resultado:
            return
        confirma = f"oj:ok:{digitos}:{_assinatura_juntada(resultado, est)}"
        N.editar(msg_id, f"📎 <b>Juntar ao SEI</b> as três planilhas publicadas na R{est['rev']} do processo "
                       f"{N.esc(est.get('numero') or digitos)}?\nIncluo 3 PDFs como documento externo: Anexo V onerado, "
                       "Anexo V desonerado e Anexo VIII memória de cálculo. Antes, confiro a versão final; se houver "
                       "erro, não incluo nada. <b>Nada é assinado nem enviado.</b>", html=True,
               botoes={"inline_keyboard": [[N.b("✅ Juntar", confirma), N.b("✖️ Cancelar", f"oj:x:{digitos}")]]})
    elif acao == "oj" and sub == "x":           # antes caía no op:x ("Orçamento cancelado"), que assustava (agy r4 U4)
        N.editar(msg_id, "✖️ Não juntei nada ao SEI. As planilhas do orçamento continuam salvas.",
                 botoes={"inline_keyboard": [[N.b("📐 Orçar projeto", f"op:ini:{digitos}"),
                                              N.b("🗂️ Cartão", f"pc:{digitos}")]]})
    elif acao == "oj" and sub == "ok":
        plan, est = _versao_final(digitos)
        resultado = _revisao_compativel_para_juntada(_montagem(), digitos, est, plan)
        if not resultado:
            return
        if len(partes) != 3 or partes[2] != _assinatura_juntada(resultado, est):
            _pedir_nova_confirmacao_juntada(digitos)
            return
        N.editar(msg_id, "📎 Conferindo a versão final e juntando ao SEI…")
        N.em_thread(juntar_ao_sei, digitos, partes[2])
    elif acao == "od" and sub == "sin" and len(partes) == 5:
        if (re.fullmatch(r"[0-9]{14}", digitos) and re.fullmatch(r"[1-9][0-9]{0,6}", partes[2])
                and re.fullmatch(r"[0-9]{1,7}", partes[3]) and re.fullmatch(r"[0-9]{1,12}", partes[4])):
            pedir_texto_decisao(digitos, partes[2], int(partes[3]), "sin-" + partes[4])
    elif acao == "od" and sub == "lst":
        lista_decisoes(digitos, int(partes[2]) if len(partes) > 2 and partes[2].isdigit() else 1, msg_id)
    elif acao == "od" and sub in ("it", "m", "r", "a", "j") and len(partes) >= 4 and partes[3].isdigit():
        rev, i = partes[2], int(partes[3])
        if sub == "it":
            tela_item_decisao(digitos, rev, i, msg_id)
        elif sub == "m":
            it = _item_da_lista(digitos, rev, i)
            if it and _exige_motivo_tecnico(it):
                pedir_texto_decisao(digitos, rev, i, "m")
                return
            problema = gravar_decisao(digitos, it, rev, "manter") if it else None
            if problema:
                N.enviar(f"⚠️ Não gravei: {problema}")
            elif it:
                tela_item_decisao(digitos, rev, i, msg_id, aviso="✔️ Decisão gravada. Ela entra na planilha quando "
                                                                 "você tocar em 🔄 Refazer decisões.")
        else:
            pedir_texto_decisao(digitos, rev, i, {"j": "m"}.get(sub, sub))
    elif acao == "od" and sub == "gen":
        N.editar(msg_id, "⏳ Refazendo o orçamento com as decisões…")
        N.em_thread(orcar_projeto, digitos)


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.processo_novo as PN  # noqa: E402
import jasei.redacao as RD  # noqa: E402
import jasei.sei_chrome as SC  # noqa: E402
import jasei.cota_claude as Q  # noqa: E402
import jasei.usuarios as US  # noqa: E402
import jasei.analise as AN  # noqa: E402
import jasei.rotinas as RT  # noqa: E402
import jasei.menu as MN  # noqa: E402
import jasei.comandos as CM  # noqa: E402
