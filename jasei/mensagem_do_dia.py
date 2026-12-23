"""Mensagem de início do dia, a partir das coletas locais do Já SEI!."""
import json
import threading
from collections import Counter
from datetime import date, datetime, timedelta

import sei_unidades as U
from sei_arquivo import gravar_atomico
from sei_resumo import ler_estado_do_robo
from sei_texto import so_digitos
from sei_visibilidade import sem_referencias

from jasei import nucleo as N, relatorios as R, usuarios as US


TRAVA = threading.Lock()
METRICAS = {
    "entradas": "📥 Entraram",
    "saidas": "📤 Saíram",
    "documentos": "📝 Documentos produzidos",
    "prazos": "📅 Prazos vencidos ou vencendo",
    "pendencias": "⚠️ Processos com pendências",
    "assinatura": "✍️ Aguardando assinatura",
    "analise": "🧠 Sem análise",
    "economicas": "🪙 Com análise econômica",
    "atribuicao": "⭕ Sem atribuição",
}
MOVIMENTO = ("entradas", "saidas", "documentos")   # 1º grupo; o estado da caixa vem depois de uma linha em branco


def sede_da_diretoria(cadastro):
    return cadastro.get("lotacao") or US.sigla_curta(cadastro.get("gerencia"))


def escopo(chat):
    """O papel vem do cadastro; caixa extra não dá função de chefia."""
    nivel = US.nivel_de(chat)
    if nivel not in (*US.TRABALHAM, "admin"):
        return nivel, ()
    permitidas = US.unidades_do_chat(chat)
    if nivel == "admin":
        subordinadas = {g for s in permitidas for g in U.gerencias_da_diretoria(s)}
        return "diretor", tuple(s for s in permitidas if s in subordinadas)
    cadastro = US.ler_usuarios()["usuarios"].get(str(chat), {})
    lotacao = cadastro.get("lotacao")
    if nivel == "diretor":
        sede = sede_da_diretoria(cadastro)
        diretorias = (sede,) if sede else permitidas
        gerencias = cadastro.get("chefia") or {g for s in diretorias for g in U.gerencias_da_diretoria(s)}
        return nivel, tuple(s for s in permitidas if s in gerencias and s != sede)
    unidade = lotacao or US.unidade_ativa_de(chat)
    return nivel, (unidade,) if unidade in permitidas else ()


def cabecalho(chat, nivel, unidades):
    nome = US.nome_de(chat)
    # nome_de usa o chat_id como fallback e um rótulo para o administrador.
    primeiro = nome.split()[:1] if chat != N.CHAT_ID and nome != str(chat) else []
    saudacao = f"Bom dia, {N.h_(primeiro[0])}!" if primeiro else "Bom dia!"
    cadastro = US.ler_usuarios()["usuarios"].get(str(chat), {})
    funcao = US.rotulo_nivel(nivel, cadastro)
    if nivel == "diretor":
        sede = sede_da_diretoria(cadastro)
        if sede:
            funcao += f" da {sede}"
        funcao += " · " + ", ".join(unidades)
    else:
        funcao += f" da {unidades[0]}"
    return f"☀️ <b>{saudacao}</b>\n{N.h_(funcao)}"


def caixa_visivel(resumo, filtro):
    return resumo.linhas_visiveis(resumo.processos_na_caixa(), filtro)


def atribuidos(chat, resumo, filtro):
    return resumo.filtrar_caixa(caixa_visivel(resumo, filtro), "@meus", US.quem_sou(chat))[0]


def identificacao(resumo, numero, chat, unidade, filtro):
    assunto = N.com_assunto(numero, html=False, chat=chat, caixas={unidade: {so_digitos(numero)}})
    assunto = sem_referencias(assunto.removeprefix(numero + " - "), filtro) if assunto != numero else ""
    resto = N.h_(resumo.curto(resumo.abreviar(assunto), 90))
    return resumo.numero_clicavel(numero) + (f"\n\n{resto}" if resto else "")      # 04/12/2026: número, linha em branco, resto


def mensagem_servidor(chat, unidade, resumo, filtro, hoje, titulo):
    with U.usar(unidade):
        meus = atribuidos(chat, resumo, filtro)
        meus.sort(key=lambda v: (v["_prio"] != "alta", (v.get("_prazo") or {}).get("_data", date.max)))
        if not meus:
            return [titulo + "\n\nNenhum processo da caixa está atribuído a você."]
        titulo += f"\n👤 <b>Atribuídos a você ({len(meus)})</b>"
        blocos = []
        for v in meus:
            campos = [identificacao(resumo, v["Processo"], chat, unidade, filtro)]
            tipo = v.get("_tipo_leitura_inicial")
            if tipo:
                campos.append(tipo)
            if v["_prio"]:
                icone = resumo.ICONE_PRIORIDADE.get(v["_prio"], "📋")
                campos.append(f"{icone} Prioridade {N.h_(v['_prio'])}")
            if v.get("_prazo"):
                campos.append(N.h_(resumo.prazo_txt(v["_prazo"], hoje).split(" · ", 1)[0]))
            situacao = v.get(resumo.CHAVE_SITUACAO_UNIDADE) or v.get("Situação")
            for campo, icone in ((v.get("Pedido"), "📄"), (situacao, "📋")):
                valor = sem_referencias(campo or "", filtro)
                if valor:
                    campos.append(f"{icone} {N.h_(resumo.curto(resumo.abreviar(valor), 95))}")
            blocos.append("\n".join(campos))
        return [titulo + N.ENTRE_ITENS + N.ENTRE_ITENS.join(blocos[i:f])
                for i, f in resumo.paginar_por_tamanho(blocos, limite=3700)]


def secao_unidade(chat, unidade, resumo, filtro, agora):
    with U.usar(unidade):
        diario = R.modulo_relatorio_diario()
        janela = diario.janela(agora=agora)
        caixa = caixa_visivel(resumo, filtro)
        # O recorte geral do diário suprime a produção por pessoa e preserva os totais da unidade.
        dados = diario.dados(*janela, pode_ver=filtro or (lambda _: True), caixa=caixa) if janela else None
        prazos = resumo.prazos_urgentes(caixa, agora.date())
        contagens = Counter(prazos=len(prazos), pendencias=sum(bool(v.get("Pendências")) for v in caixa))
        for chave, filtro_painel in (("assinatura", "@assinar"), ("analise", "@sem_analise"),
                                    ("atribuicao", "@sem_atribuicao")):
            contagens[chave] = len(resumo.filtrar_caixa(caixa, filtro_painel)[0])
        economicas = sum(v.get("_tipo_leitura_inicial") == "🪙 Análise econômica" for v in caixa)
        if economicas:
            contagens["economicas"] = economicas
        if dados:
            contagens.update(entradas=len(dados["chegadas"]), saidas=len(dados["saidas"]),
                             documentos=dados["totais"].get("gerados", 0))
            periodo = (diario.titulo_dos_dias(dados["dias"])
                       or f"{dados['ini']:%d/%m %H:%M} a {dados['fim']:%d/%m %H:%M}")
        else:
            periodo = "Ainda não há duas varreduras para comparar."
        linhas = [f"<b>{N.h_(U.rotulo(unidade))}</b>", f"<i>{N.h_(periodo)}</i>", "", *linhas_metricas(contagens)]
        for chave, itens, numero in (("prazos", prazos, "Processo"),):
            if itens:
                linhas += ["", f"<b>{METRICAS[chave]}</b>"]
                for item in itens[:2]:
                    linhas.append(identificacao(resumo, item[numero], chat, unidade, filtro))
                    if chave == "prazos":
                        linhas.append(N.h_(resumo.prazo_txt(item["_prazo"], agora.date()).split(" · ", 1)[0]))
                if len(itens) > 2:
                    linhas.append(f"<i>+ {len(itens) - 2} na unidade</i>")
        return "\n".join(linhas), contagens


def linhas_metricas(contagens):
    grupos = [[f"{rotulo} · <b>{contagens[chave]}</b>" for chave, rotulo in METRICAS.items()
               if chave in contagens and (chave in MOVIMENTO) == mov] for mov in (True, False)]
    return [*grupos[0], *([""] if all(grupos) else []), *grupos[1]]


def montar(chat, agora=None):
    """Partes HTML da mensagem para o papel e as unidades do destinatário."""
    agora = agora or datetime.now()
    nivel, unidades = escopo(chat)
    if not unidades:
        return []
    resumo = N.modulo_resumo()
    titulo = cabecalho(chat, nivel, unidades)
    if nivel == "servidor":
        return mensagem_servidor(chat, unidades[0], resumo, US.filtro_processos(chat), agora.date(), titulo)
    filtro = US.filtro_exportacao(chat)
    blocos, total, comparadas = [], Counter(), 0
    for unidade in unidades:
        secao, contagens = secao_unidade(chat, unidade, resumo, filtro, agora)
        blocos.append(secao)
        total.update(contagens)
        comparadas += "entradas" in contagens
    if nivel == "diretor":
        cobertura = f"\n<i>Movimentação de {comparadas} de {len(unidades)} unidades</i>" if comparadas < len(unidades) else ""
        blocos.insert(0, "\n".join(["<b>Total</b>" + cobertura, *linhas_metricas(total)]))
    return [titulo + N.ENTRE_ITENS + N.ENTRE_ITENS.join(blocos[i:f])
            for i, f in resumo.paginar_por_tamanho(blocos, limite=3700)]


def enviar_mensagens(agora):
    if not N.MENSAGEM_DO_DIA_ATIVA or not TRAVA.acquire(blocking=False):
        return
    N.ATUAL.sem_adiar = True                         # o próprio bom dia não espera por ele mesmo
    try:
        try:
            PZ.relatorio_da_manha()
        except Exception as e:
            N.evento("erro", onde="relatório de pontos do Pensar junto", erro=repr(e)[:300])
        arquivo = N.BASE / "estado" / "_mensagem_do_dia.json"
        dia = agora.date().isoformat()
        try:
            estado = ler_estado_do_robo(arquivo)
            progresso = estado.get("chats") if estado.get("dia") == dia else {}
            if not isinstance(progresso, dict):
                raise ValueError("Progresso do bom dia inválido")
        except (OSError, ValueError) as erro:
            N.evento("erro", onde="mensagem_do_dia", erro=repr(erro)[:300])
            return
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        cadastro = US.ler_usuarios()
        chats = cadastro["usuarios"]
        completa = not cadastro.get("_ilegivel")
        destinatarios = dict.fromkeys([N.CHAT_ID, *(int(c) for c in chats if c.lstrip("-").isdigit())])
        for chat in destinatarios:
            if not N.MENSAGEM_DO_DIA_ATIVA:
                break
            chave = str(chat)
            enviadas = progresso.get(chave, 0)
            if not chat or enviadas == "enviada":
                continue
            try:
                escopo_inicial = escopo(chat)
                mensagens = montar(chat, agora)
                for indice, texto in enumerate(mensagens[enviadas:], enviadas + 1):
                    if (not N.MENSAGEM_DO_DIA_ATIVA or escopo(chat) != escopo_inicial
                            or N.enviar(texto, chat=chat, html=True, previa=False, enriquecer=False) is None):
                        completa = False
                        break
                    estado.pop("concluida", None)
                    progresso[chave] = "enviada" if indice == len(mensagens) else indice
                    gravar_atomico(arquivo, json.dumps({"dia": dia, "chats": progresso}), modo=0o600)
                    if progresso[chave] == "enviada":       # 2026-12-07.5 (dono): mudança normativa da caixa, junto
                        try:
                            AV.enviar_para(chat, agora.date())
                        except Exception as e:
                            N.evento("erro", onde="avisos de norma", erro=repr(e)[:300])
                    if progresso[chave] == "enviada" and dia == N.MIDIA_JUNTO_NO_DIA:   # pedido do dono: 1 vez só
                        import jasei.midia as MI
                        MI.enviar_video(chat)
                        MI.enviar_figurinha(chat)
            except Exception as e:
                completa = False
                N.evento("erro", onde="mensagem_do_dia", erro=repr(e)[:300])
        # quem bloqueou o robô nunca recebe: depois de 10 min de tentativas, os outros não esperam mais por essa pessoa
        limite = datetime.combine(agora.date(), N._hm(N.MENSAGEM_DO_DIA_HORA)) + timedelta(minutes=10)
        concluida = (completa or agora >= limite) and N.MENSAGEM_DO_DIA_ATIVA
        if concluida != (estado.get("dia") == dia and estado.get("concluida") is True):
            gravar_atomico(arquivo, json.dumps({"dia": dia, "chats": progresso, "concluida": concluida}), modo=0o600)
    finally:
        N.ATUAL.sem_adiar = False
        TRAVA.release()
    if concluida_hoje(agora):
        N.enviar_adiadas()                           # o que ficou guardado esperando o bom dia


def concluida_hoje(agora):
    """02/12 (pedido do dono): o relatório diário vai depois do bom dia. True quando o bom dia de hoje já saiu ou não vai sair
    (desligado, dia sem expediente, robô sem nome) ou a janela dele (até ROTINA_DIURNA_INICIO) passou."""
    # 2026-12-07.9: sem o nome do robô NÃO libera (fica vazio nos primeiros segundos de cada reinício e soltava os
    # relatórios antes do bom dia); se o nome nunca chegar, a janela das 8h libera
    if (not N.MENSAGEM_DO_DIA_ATIVA or not N.dia_com_expediente(agora.date())
            or agora.time() >= N._hm(N.ROTINA_DIURNA_INICIO)):
        return True
    try:
        estado = ler_estado_do_robo(N.BASE / "estado" / "_mensagem_do_dia.json")
    except (OSError, ValueError) as erro:
        N.evento("erro", onde="concluida_hoje", erro=repr(erro)[:300])
        return False
    return estado.get("dia") == agora.date().isoformat() and estado.get("concluida") is True and not TRAVA.locked()


def mensagem_do_dia_relogio(agora):
    if concluida_hoje(agora):                        # bom dia que não vai sair hoje, ou janela passou: libera a fila
        N.enviar_adiadas()
    if (not N.MENSAGEM_DO_DIA_ATIVA or not N.BOT_NOME or TRAVA.locked()
            or not N._hm(N.MENSAGEM_DO_DIA_HORA) <= agora.time() < N._hm(N.ROTINA_DIURNA_INICIO)
            or not N.dia_com_expediente(agora.date())):
        return
    if N.RELATORIO_DIARIO_ATIVO and (
            R.RELATORIO_DIARIO_TRAVA.locked()
            # 23/12/2026 (dono): a rotina vai até as 7h e pode passar disso; o bom dia sai na hora, com o que já foi lido
            or R.varredura_em_curso() and not R.RT.ROTINA.get("em_curso")):
        return
    if not R._espera("mensagem_do_dia"):
        N.em_thread(enviar_mensagens, agora)


# --- importações em ciclo, no fim de propósito ---
import jasei.pensar_ponto as PZ  # noqa: E402
import jasei.avisos_norma as AV  # noqa: E402
