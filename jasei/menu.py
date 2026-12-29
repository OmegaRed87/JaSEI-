"""jasei/menu.py - parte do robô do Já SEI! separada do sei_bot.py.
O que ainda mora no sei_bot.py é chamado por B.nome; o de outros módulos, pelo alias deles."""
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
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import jasei.nucleo as N  # noqa: E402,F401
import jasei.dom as D  # noqa: E402,F401
import jasei.unidades.gercon as G  # noqa: E402,F401
import jasei.relatorios as R  # noqa: E402,F401
import jasei.pergunte as PG  # noqa: E402,F401
import jasei.unidades.gerest as E  # noqa: E402,F401
import jasei.processo_novo as PN  # noqa: E402,F401
import jasei.redacao as RD  # noqa: E402,F401
import jasei.sei_chrome as SC  # noqa: E402,F401
import jasei.cota_claude as Q  # noqa: E402,F401
import jasei.rotinas as RT  # noqa: E402,F401
import jasei.usuarios as US  # noqa: E402,F401
import jasei.analise as AN  # noqa: E402,F401
import jasei.gestao as GS  # noqa: E402,F401
import jasei.documentos as DC  # noqa: E402,F401


TECLADO_VERSAO = "2026-12-06.5"
BOTAO_FILA = {"text": "▶️ Minha fila", "callback_data": "mf2:"}
LINHA_ADMIN_INICIO = [{"text": "🆕 Novo", "callback_data": "np:inicio"},
                      {"text": "🔒 Admin", "callback_data": "aj:admin"}]
BOTAO_CAIXAS = {"text": "📍 Caixas", "callback_data": "sx:?"}     # só para quem tem mais de uma caixa


# 2026-12-06.5 (dono): filtra antes de formar pares e reserva linhas para ações isoladas e navegação.
def montar_teclado(acoes, *, isolados=(), rodape=()):
    nivel = US.nivel_de(N.chat_atual())

    def permitidos(botoes):
        return [dict(botao) for botao in botoes if US.permitido(nivel, botao=botao["callback_data"])]

    acoes, isolados, rodape = map(permitidos, (acoes, isolados, rodape))
    linhas = [acoes[i:i + 2] for i in range(0, len(acoes), 2)]
    if len(acoes) % 2 and not isolados and rodape == [N.b("🏠 Início", "aj:inicio")]:
        linhas[-1].extend(rodape)
        return linhas
    linhas.extend([botao] for botao in isolados)
    if rodape:
        linhas.append(rodape)
    return linhas


def botoes_inicio(nivel, caixas=False):
    """Botões do 🏠 Início que esse nível pode usar, na ordem do teclado fixo (📍 Caixas só se caixas=True)."""
    linhas = MENUS["inicio"][1]
    if nivel == "admin":
        # 📊 Estatísticas fica de fora: o administrador vê a comparação em 🔒 Admin → 📊 Desempenho.
        # 2026-12-06.1: com 📍 Caixas no lugar, a ℹ️ Ajuda do administrador fica em 🔒 Admin → 🔒 Sistema
        return [*linhas[:2], [BOTAO_CAIXAS if caixas else linhas[-1][1], *LINHA_ADMIN_INICIO], [BOTAO_FILA]]
    return [linha for l in linhas if (linha := [x for x in l if US.permitido(nivel or "", botao=x["callback_data"])])]


def teclado_fixo(chat=None, dica=""):
    """Teclado fixo do Telegram: os botões do 🏠 Início em linhas de 3; tocar num deles faz o mesmo que o menu."""
    chat = chat or N.chat_atual() or N.CHAT_ID
    rotulos = [{"text": x["text"]} for l in botoes_inicio(US.nivel_de(chat), US.multiunidade(chat)) for x in l]
    linhas = [rotulos[i:i + 3] for i in range(0, len(rotulos), 3)]
    return {"keyboard": linhas,
            "resize_keyboard": True, "is_persistent": True,
            "input_field_placeholder": (dica or "Faça uma pergunta ou mande o número do processo")[:64]}


def botao_do_rotulo(texto):
    """callback_data do botão do Início com esse rótulo (teclado fixo), ou None."""
    t = texto.strip().lower()
    botoes = [*(x for l in MENUS["inicio"][1] for x in l), BOTAO_CAIXAS, BOTAO_FILA, *LINHA_ADMIN_INICIO]
    return next((x["callback_data"] for x in botoes if x["text"].lower() == t), None)
# 2026-12-04.11 (dono): aceita também o texto dos teclados já entregues.
ROTULOS_FIXOS = {"⏳ status": "go:status", "⏳ situação": "go:status",
                 "📥 caixa": "/caixa", "📥 ver a caixa": "/caixa", "📋 novidades": "/novidades", "🔎 buscar": "ask:buscar",
                 "🔎 buscar processo": "ask:buscar", "💬 pergunte ao já sei!": "ask:pergunta",
                 "🗂️ processo": "ask:processo", "📄 processo": "ask:processo", "📈 status": "/status", "🏠 início": "/ajuda", "📰 diário oficial": "/dom",
                 "❓ menu": "/ajuda", "📖 ajuda": "aj:ajuda", "📈 status": "/status",
                 "📊 desempenho": "aj:estatisticas", "📊 desempenho e planilha": "aj:estatisticas", "⚙️ varrer e analisar": "aj:acoes",
                 "🛡️ administração": "aj:admin", "🔁 trocar caixa": "sx:?",
                 "🔄 atualizar e analisar": "aj:acoes", "🆕 novo processo": "np:inicio", "🔒 administração": "aj:admin",
                 "📍 trocar caixa": "sx:?", "📋 pendências": "go:painel",
                 "👤 meus": "go:meus", "🗂️ pendências": "go:painel", "🔔 novidades": "/novidades"}   # teclados antigos (29/11)   # 2026-11-26.11: virou 🗂️ Pendências


MSG_TECLADO = ("Os botões do Início ficam sempre no teclado, logo abaixo. Qualquer outra mensagem que você "
               "escrever vai como pergunta ao Já SEI!")


def teclado(dica=""):
    """Teclado fixo (🏠 Início e 📥 Ver a caixa), com a dica do que digitar na caixa de texto.
    Substitui o force_reply, que deixava "Resposta a Já SEI!" preso no campo de texto e escondia o teclado."""
    return teclado_fixo(dica=dica)


TECLADO_TRAVA = threading.Lock()


def garantir_teclado(chat, so_marcar=False):
    """Quem ainda não recebeu o teclado fixo desta versão recebe uma vez (sem precisar mandar /start)."""
    versao = "2026-12-29.1" if US.nivel_de(chat) == "admin" else TECLADO_VERSAO
    try:
        with TECLADO_TRAVA:
            arq = N.BASE / "estado" / "_teclado.json"
            d = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else {}
            if d.get(str(chat)) == versao:
                return
            d[str(chat)] = versao
            arq.parent.mkdir(parents=True, exist_ok=True)
            N._gravar_json_atomico(arq, d)
    except Exception as e:
        print(f"(teclado fixo: {e})")
        return
    if so_marcar:
        return
    N.enviar(MSG_TECLADO, chat=chat, botoes=teclado_fixo(chat))


# 2026-12-06.1 (dono): dicionário de botões estáticos. Ícones de orçamento ficam no submenu.
EMOJIS_PERMITIDOS = frozenset({
    "✅", "⚠️", "❌", "❔", "⏳", "🛑", "🔒", "🔑", "🏠", "◀️", "▶️", "✖️",
    "📥", "🗂️", "📎", "📋", "🆕", "👤", "📍", "🔎", "🔄", "🧠", "🔬", "📝",
    "✏️", "✍️", "📤", "💬", "📊", "📰", "📅", "🌙", "📐", "🧮", "💰", "⚖️",
    "ℹ️", "🔴", "🟡", "🟢", "📌", "🏷️", "🎠",
})


# 2026-12-06.5 (dono): a ordem dos botões define os pares depois do filtro.
MENUS = {
    "inicio": ("{SAUDACAO}\n"
               "Sou o <b>Já SEI!</b>, assistente das caixas do SEI da SEINFRA.\n"
               "Use os botões do teclado abaixo.\n\n"
               "Você também pode mandar o <b>número de um processo</b>,\ndigitar <b>buscar</b> seguido das palavras\nou fazer uma "
               "<b>pergunta sobre a SEINFRA</b>.",
               # 29/11 (dono): Novidades, Meus processos e Pendências ficam juntos dentro da 📥 Caixa
               [[N.b("📥 Caixa", "aj:caixa"), N.b("🔄 Atualizar", "aj:acoes"), N.b("⏳ Situação", "go:status")],
                [N.b("📰 Diário", "dm:tela"), N.b("🔎 Buscar", "ask:buscar"), N.b("💬 Pergunte ao Já SEI!", "ask:pergunta")],
                [N.b("📊 Estatísticas", "aj:estatisticas"), N.b("ℹ️ Ajuda", "aj:ajuda")]]),
    # 2026-12-06.1 (dono): mesmos nomes nas duas telas de desempenho.
    "estatisticas": ("📊 <b>Estatísticas</b> · caixa {CAIXA}\n\nConsulte a movimentação no SEI.",
                     [[N.b("📊 Meu desempenho", "go:meudes"), N.b("📍 Da caixa (equipe)", "du:30")],
                      [N.b("📊 Planilha da caixa", "go:planilha_ja")],
                      [N.b("🏠 Início", "aj:inicio")]]),
    # 2026-12-06.6 (dono): distingue Recém-chegados de Novidades e reúne Meus processos na Caixa.
    "caixa": ("📥 <b>Caixa</b>\n\n"
              "📥 <b>Ver a caixa</b> · todos os processos, com páginas e filtros\n"
              "👤 <b>Meus processos</b> · os atribuídos a você\n"
              "📋 <b>Novidades</b> · o que entrou, mudou ou saiu na última atualização\n"
              "📋 <b>Pendências</b> · prazos, assinaturas, processos sem análise e parados\n"
              "🆕 <b>Recém-chegados</b> · só os que acabaram de chegar\n"
              "📌 <b>Acompanhamento</b> · processos acompanhados e palavras monitoradas",
              [[N.b("📥 Ver a caixa", "go:caixa"), N.b("👤 Meus processos", "go:meus")],
               [N.b("📋 Novidades", "go:novidades"), N.b("📋 Pendências", "go:painel")],
               [N.b("🆕 Recém-chegados", "cx:1:@novos"), N.b("📝 Minutas", "go:minutas")],
               [N.b("📌 Acompanhamento", "aj:acompanhar")],
               [N.b("🏠 Início", "aj:inicio")]]),
    "acompanhar": ("📌 <b>Acompanhamento</b>\n\n"
                   "🏷️ <b>Palavras monitoradas</b> · termos que viram etiquetas nos processos e sinônimos na busca",
                   [[N.b("🏷️ Palavras", "go:palavras")],
                    [N.b("◀️ Voltar", "aj:caixa"), N.b("🏠 Início", "aj:inicio")]]),
    "desempenho": ("📊 <b>Desempenho</b>\n\nConsulte a movimentação no SEI e os relatórios da caixa {CAIXA}.",
                   [[N.b("📊 Meu desempenho", "go:meudes"), N.b("📍 Da caixa (equipe)", "go:desempenho")],
                    [N.b("📊 Planilha da caixa", "go:planilha_ja")],
                    [N.b("◀️ Admin", "aj:admin"), N.b("🏠 Início", "aj:inicio")]]),
    # 2026-12-06.1 (dono): manutenção no Sistema e parada geral em linha isolada.
    "admin": ("🔒 <b>Administração</b>\n\nGerencie o acesso e acompanhe o trabalho.",
              [[N.b("👤 Usuários", "go:usuarios"), N.b("📊 Relatórios", "rl:tela")],
               [N.b("📊 Desempenho", "aj:desempenho"), N.b("🔎 Revisões", "go:revisoes")],
               [N.b("🎠 Gestão das IAs", "gia:ver"), N.b("🌙 Rotina da noite", "go:rotina")],
               [N.b("🔒 Sistema", "aj:sistema")],
               [N.b("🛑 Parar TUDO", "ks:pedir")],
               [N.b("🏠 Início", "aj:inicio")]]),
    "sistema": ("🔒 <b>Sistema</b>\n\nGerencie o navegador, os acessos e as regras de uso.",
                [[N.b("🔑 Entrar no SEI", "go:entrar"), N.b("🔑 Login no claude.ai", "go:claude_login")],
                 [N.b("🔑 Mostrar navegador", "go:chrome_visivel"), N.b("📋 Registro", "go:log")],
                 [N.b("⚖️ Regras de uso", "go:cota"), N.b("📊 Painel web", "pg:acessos")],
                 [N.b("ℹ️ Ajuda", "aj:sistema:ajuda")],
                 [N.b("◀️ Admin", "aj:admin"), N.b("🏠 Início", "aj:inicio")]]),
    "ajuda": ("ℹ️ <b>Ajuda</b>\n\nO <b>Já SEI!</b> é o assistente das caixas do SEI da SEINFRA (Prefeitura de Goiânia).\n"
              "Autoria: <b>Gustavo de Lemos Nunes</b>, SEINFRA/GEREST.",
              [[N.b("ℹ️ Como funciona", "aj:guia1"), N.b("📋 Comandos", "aj:comandos")],
               [N.b("ℹ️ Vídeo do Já SEI!", "aj:video"), N.b("ℹ️ Vídeo das funções", "aj:video_funcoes")],
               [N.b("📊 Painel web", "pg:meu")],
               [N.b("🏠 Início", "aj:inicio")]]),
    # 2026-12-06.1 (dono): a tela Atualizar reúne somente operações.
    # 2026-12-06.6 (dono): explicita quais ações pedem um único processo.
    "acoes": ("🔄 <b>Atualizar</b>\n\nEscolha uma tarefa para a caixa ou para um processo.",
              [[N.b("🔄 Atualizar caixa", "cf:varrer"), N.b("🔄 Varredura completa", "cf:varrer_completa")],
               [N.b("🧠 Analisar a caixa", "cf:analisar"), N.b("🧠 Analisar novidades", "cf:analisar_nov")],
               [N.b("🔄 Atualizar 1 processo", "ask:varrer"), N.b("🔬 Detalhar todas", "cf:minuciosa")],
               [N.b("🧠 Analisar 1 processo", "ask:analisar")],
               [N.b("🏠 Início", "aj:inicio")]]),
    # 2026-12-06.6 (dono): Prazo no cartão e Completo em Mais ações.
    "guia1": ("ℹ️ <b>Como funciona</b> · 1 de 3 · <i>o cartão do processo</i>\n\n"
              "Cada processo tem um <b>cartão</b> curto: prioridade, situação, quem enviou, a quem está atribuído, "
              "o que {ORIGEM_CARTAO} já produziu nesta passagem (minuta, documento assinado ou nada) e o pedido com a sugestão de "
              "resposta.\n\n"
              "Botões do cartão:\n"
              "📎 <b>Documentos</b> · consultar a análise e baixar cada documento\n"
              "📅 <b>Prazo</b> · registrar o prazo do processo\n"
              "🧠 <b>Analisar</b> · análise geral: lê o processo inteiro e sugere uma resposta\n"
              "🔬 <b>Análise detalhada</b> · confere também pranchas, cálculos e cada ponto nas normas\n"
              "🔄 <b>Atualizar do SEI</b> · lê o processo de novo no SEI\n"
              "📝 <b>Produzir documento</b> · análise técnica, termo, despacho e outros\n"
              "<b>💬 Pensar junto</b> · converse comigo sobre o processo\n"
              "<b>▶️ Mais ações</b> · acesso a 📋 Completo, correção da análise, revisão processual, envio e acompanhamento\n\n"
              "As ações disponíveis dependem da sua caixa e do seu nível de acesso. "
              "\nQuando possível, faço a análise geral dos processos novos assim que chegam. Os que faltarem ficam na fila da noite.\n"
              "A análise detalhada roda sozinha nos processos técnicos. Nos demais, peça pelo botão 🔬.\n\n"
              "Nas listas, toque no <b>número do processo</b> para abrir o cartão e em <b>/d_…</b> para receber um documento.",
              [[N.b("▶️ Próximo", "aj:guia2")],
               [N.b("◀️ Ajuda", "aj:ajuda"), N.b("🏠 Início", "aj:inicio")]]),
    "guia2": ("ℹ️ <b>Como funciona</b> · 2 de 3 · <i>caixa, busca e etiquetas</i>\n\n"
              "📥 <b>Caixa</b> · uma mensagem só, com páginas e filtros: atribuídos a você (pela matrícula ou "
              "nome), MP, Justiça e órgãos de controle, prioridade alta, sem análise, sem atribuição, recém-chegados e "
              "parados há mais de 30 dias. Toque de novo no filtro para desligar.\n\n"
              "📍 <b>Várias caixas</b> · quem trabalha em mais de uma unidade escolhe a caixa ao abrir o Início. "
              "O 📍 no topo mostra em qual você está, e o botão 📍 Caixas, no teclado, muda. Os avisos chegam com o nome da "
              "unidade na frente.\n\n"
              "💬 <b>Pergunte ao Já SEI!</b> · responde sobre a SEINFRA e consulta todas as caixas a que você tem acesso.\n\n"
              "🔎 <b>Buscar</b> · procura em todos os processos, inclusive no texto dos documentos. "
              "Use \"aspas\" para expressão exata.\n\n"
              "📌 <b>Palavras monitoradas</b> · termos que você quer acompanhar (ex.: Corredor T-7). "
              "Viram etiquetas nos processos e sinônimos na busca.",
              [[N.b("◀️ Anterior", "aj:guia1"), N.b("▶️ Próximo", "aj:guia3"), N.b("🏠 Início", "aj:inicio")]]),
    "guia3": ("ℹ️ <b>Como funciona</b> · 3 de 3 · <i>segurança</i>\n\n"
              "🔒 Crio minutas no SEI para você conferir. Para tramitar um processo, confira o destino "
              "e conclua o envio no SEI. A assinatura exige sua confirmação.\n"
              "🔒 A assinatura usa sua matrícula e senha do SEI. Se você digitar a senha aqui, "
              "tento apagar a mensagem assim que a recebo.\n"
              "🔒 Confira a análise antes de usar o conteúdo em um ato oficial.\n"
              "🔒 O administrador libera o acesso ao Já SEI! O nível de acesso define o que cada pessoa "
              "pode fazer.\n\n"
              "As conversas com robôs do Telegram não têm criptografia de ponta a ponta: documentos e "
              "planilhas enviados passam pelos servidores do Telegram.",
              [[N.b("◀️ Anterior", "aj:guia2"), N.b("🏠 Início", "aj:inicio")]]),
    "comandos": ("📋 <b>Todos os comandos</b> (também podem ser digitados)\n\n"
                 "/caixa · caixa com páginas e filtros\n/novidades · o que mudou na última atualização\n"
                 "/buscar <i>palavras</i> · busca nos processos\n/palavras · palavras monitoradas (+ termo · - termo)\n"
                 "/processo <i>nº</i> · cartão do processo\n/docs <i>nº</i> · documentos\n"
                 "/doc <i>nº</i> <i>nome</i> · um documento\n"
                 "/varrer · atualiza a caixa · /varrer completa todos · abre todos · /varrer <i>nº</i> · um processo\n"
                 "/analisar · tudo · /analisar novidades · /analisar <i>nº</i> · /analisar pendentes <i>N</i>\n"
                 "/planilha · planilha Excel · /status · trabalhos em andamento · /parar · confirmação para o administrador\n"

                 "/usuarios · quem tem acesso · /convidar · link de cadastro (administrador)\n"
                 "/acompanhar <i>nº</i> <i>marcador</i> · acompanhar andamentos · /marcar <i>nº</i> <i>marcador</i> · /desacompanhar <i>nº</i> (administrador)\n"
                 "/dom · Diário Oficial: pesquisa, PDF e leitura · /dom 14/10 · /dom resumo <i>pedido</i>\n"
                 "/dom + <i>palavra</i> · /dom - <i>nº</i> · suas palavras monitoradas do Diário\n"
                 "/novo · criar processo no SEI com os seus arquivos (administrador)\n"
                 "/cota · tetos por conta de IA · /arvore <i>nº</i> · situação dos documentos (administrador)\n"
                 "/ia · ver limites, modelos e cadastrar conta (administrador)\n"
                 "/relatorio · relatório semanal em PDF · /relatorio enviar · manda a todos que recebem (administrador)\n"
                 "/relatorio dia · relatório diário (chegadas, saídas, o que foi feito) · /relatorio dia AAAA-MM-DD\n"
                 "/relatorio mes [AAAA-MM] · relatório mensal em PDF · /relatorio ano [AAAA] · anual\n\n"
                 "<i>Números de processo com ou sem pontuação.</i>",
                 [[N.b("◀️ Voltar", "aj:ajuda"), N.b("🏠 Início", "aj:inicio")]]),
}
AVISO_COTA_ANALISE = "\nAs análises usam o limite das contas de IA."

CONFIRMAR_MINUCIOSA_COM_IA = (
    "🔬 <b>Fazer as análises detalhadas em sequência?</b>\n"
    "Antes de cada análise, confiro o uso das contas.\n"
    "Se a próxima análise precisar esperar, guardo o lugar na fila.\n"
    "Você pode parar pelo painel."
)

CONFIRMAR = {
    "varrer": ("🔄 <b>Atualizar a caixa?</b>\n\nAbro no SEI os processos novos e os que tiveram andamento.\n"
               "Se um processo está parado há mais de 30 dias e já o conferi nos últimos 3 dias, mantenho a leitura anterior.\n"
               "Uma vez por semana, faço a varredura completa automaticamente.", "/varrer"),
    "minuciosa": ("🔬 <b>Fazer agora as análises detalhadas?</b>\nElas já rodam sozinhas, aos poucos, à noite. "
                  "Vou fazê-las em sequência e conferir a cota a cada análise. "
                  "A sequência termina quando você tocar em 🛑 Parar no painel dela ou quando não houver mais o que analisar.", "/minuciosa"),
    "varrer_completa": ("🔄 <b>Varredura completa?</b>\nAbro no SEI <b>todos</b> os processos da caixa, inclusive os "
                        "parados.\nTempo estimado para 410 processos: 4 h.\nNa madrugada, abro só os processos com mudanças.", "/varrer completa todos"),
    "analisar": ("🧠 <b>Analisar a caixa?</b>\n\nComeço pelas novidades.\nDepois, analiso os processos que ainda não têm análise, "
                 f"{N.LOTE_ANALISE} por vez.",
                 "/analisar"),
    "analisar_nov": ("🧠 <b>Analisar só as novidades?</b>\nProcessos novos e com andamento novo desde a última "
                     "atualização.", "/analisar novidades"),
}
PERGUNTAS = {
    "ajuste_ponto": "✏️ Escreva a decisão ajustada para enviar a quem levantou o ponto.",
    "motivo_ponto": "❌ Escreva o motivo da rejeição para enviar a quem levantou o ponto.",
    "processo": "🗂️ Mande o <b>número do processo</b> (com ou sem pontuação).",
    "buscar": "🔎 Mande as <b>palavras</b> que quer procurar.\nPara buscar uma expressão exata, use aspas.",
    "varrer": "🔄 Mande o <b>número do processo</b> que quer atualizar do SEI.",
    "analisar": "🧠 Mande o <b>número do processo</b> que quer analisar.",
    "doc": "📎 Mande o <b>nome ou número SEI</b> do documento (ex.: despacho 466).",
    "texto_minuta": "📝 Mande o <b>seu texto</b> (pode colar inteiro). A IA revisa e sugere melhorias.",
    "tipo_minuta": "📝 Qual é o <b>tipo do documento</b>, como aparece na lista do SEI? (ex.: Relatório, Comunicação "
                   "Interna, Notificação) Não há modelo: a IA redige a partir da leitura do processo.",
    "ajuste_minuta": "📝 <b>Revisar o documento</b>\nO texto atual fica como base: a IA muda <b>só</b> o que você "
                     "pedir e confere de novo a normativa da SEINFRA. O que você quer ajustar? (ex.: \"cite o art. 23, "
                     "VIII\", \"mais curto\", \"tire o item 2.1.3\", \"acrescente que a vistoria foi em 28/10\")",
    "destino": "📤 Mande a <b>sigla da unidade</b> de destino (ex.: GERAAM ou SEINFRA/GERAAM).",
    "pergunta": "💬 <b>Pergunte ao Já SEI!</b>\n\nMande sua pergunta sobre a SEINFRA.\nConsulto as normas e as caixas a que você tem acesso.\n\n"
                "• Quais processos sobre o Corredor T-7 estão nas minhas caixas?\n"
                "• Quem deve fiscalizar as calçadas?",
    "matricula": "👤 Mande a sua <b>matrícula no SEI</b> (ex.: m1526723).",
    "orgao": "📍 Qual é o seu <b>órgão no SEI</b>, o mesmo da tela de login? (ex.: SEINFRA, SME, SMS)",
    "msg_usuario": "💬 Mande a mensagem para essa pessoa.",
    "aviso_todos": "💬 Mande o aviso para <b>todos</b> os usuários ativos.",
    "erro": "❌ O que está errado? Escreva em uma ou duas frases, como explicaria a um colega "
            "(ex.: \"isso não cabe à GERAAM\" ou \"já respondemos no Despacho 200/2026\").",
    "correcao": "📝 O que está errado na análise? Escreva a correção como explicaria a um colega "
                "(ex.: \"a competência é da GERSOV, art. 32\" ou \"o pedido é a revisão do quantitativo de BGS\").",
    "acompanhar": "📌 Mande o <b>número do processo</b> a acompanhar (pode ser mais de um e, depois, uma nota curta).",
    "marcar": ("🏷️ Mande o <b>marcador</b>: uma palavra ou frase curta que lembre do que se trata (ex.: Corredor T-7). "
               "Pelo painel, comece pelo número do processo. Para apagar, mande <code>-</code>."),
    "desacompanhar": "✖️ Mande o <b>número do processo</b> que não quer mais acompanhar.",
    "dom_buscar": "🔎 <b>Pesquisar no Diário Oficial</b>\nQual palavra, nome ou número? (\"aspas\" = expressão exata; "
                  "ex.: SEINFRA, progressão, o seu nome)",
    "dom_data": "📅 De que dia é a edição? (ex.: 14/10, 14/10/2026, ontem)",
    "dom_resumo": "📰 <b>Resumo sob medida</b>\nO que você quer saber desta edição? Leio a edição inteira, ato por ato, com esse "
                  "foco. (ex.: \"licitações e contratos de obras\", \"nomeações na SEINFRA\", \"tudo sobre o IMAS\")",
    "dom_palavra": ("📌 Qual é a nova <b>palavra monitorada</b> do Diário? (ex.: GEREST, o seu nome, Corredor T-7)\n"
                    "Nome com mais de uma palavra é procurado inteiro, na ordem em que você escrever: não precisa de aspas."),
    "senha_assinatura": "🔑 Digite a sua <b>senha do SEI</b> para assinar.\nTento apagar a mensagem assim que a recebo.",
}


SUGESTOES = {}


ESCOLHEU_CAIXA = set()          # quem já escolheu a caixa desde que o robô ligou (quem tem várias vê o seletor antes)
_CONTAGEM_CAIXA = {}            # sigla → (quando, quantos)


def contar_caixa(sigla):
    """Quantos processos há na caixa da unidade (guardado por 5 min)."""
    quando, n = _CONTAGEM_CAIXA.get(sigla, (0, 0))
    if time.time() - quando > 300:
        try:
            with sei_unidades.usar(sigla):
                n = len(N.modulo_resumo().pastas_da_caixa())
        except Exception:
            n = 0
        _CONTAGEM_CAIXA[sigla] = (time.time(), n)
    return n


def teclado_seletor(chat):
    p = sei_unidades.perfis()
    return {"inline_keyboard": [[N.b(f"{p[s]['icone']} {s} · {p[s]['curto']}  {contar_caixa(s)}", f"sx:{s}")]
                                for s in US.unidades_do_chat(chat)]}


def mostrar_seletor(msg_id=None):
    texto = "📍 <b>Em qual caixa você vai trabalhar?</b>\nO número indica quantos processos há em cada caixa."
    botoes = teclado_seletor(N.chat_atual())
    N.editar(msg_id, texto, botoes=botoes) if msg_id else N.enviar(texto, html=True, botoes=botoes)


def ativar_caixa(sigla):
    chat = N.chat_atual()
    US.definir_unidade_ativa(chat, sigla)
    ESCOLHEU_CAIXA.add(chat)


def escolher_caixa(sigla, msg_id=None):
    ativar_caixa(sigla)
    with sei_unidades.usar(sigla):
        mostrar_menu("inicio", msg_id)


def trabalhar_como(sigla, digitos):
    """Abre o cartão como outra unidade da pessoa, sem trocar a caixa em que ela está."""
    if sigla not in US.unidades_do_chat(N.chat_atual()):
        US.avisar_bloqueio()
        return
    ativar_caixa(sigla)
    with sei_unidades.usar(sigla):
        N.enviar(f"📍 Agora você está na caixa <b>{sei_unidades.rotulo(sigla)}</b>.", html=True)
        CM.enviar_cartao(digitos)


def mostrar_menu(nome="inicio", msg_id=None):
    chat = N.chat_atual()
    if nome == "inicio" and chat not in ESCOLHEU_CAIXA and US.multiunidade(chat):
        mostrar_seletor(msg_id)
        return
    # 2026-12-06.3 (dono): a Ajuda do Sistema volta ao Sistema.
    if nome == "sistema:ajuda":
        if not US.permitido(US.nivel_de(chat), botao="aj:sistema:ajuda"):
            return
        texto, linhas = MENUS["ajuda"]
        linhas = [[N.b(b["text"], b["callback_data"] + ":sistema") for b in linhas[0]],
                  *linhas[1:-1], [N.b("◀️ Sistema", "aj:sistema"), *linhas[-1]]]
    elif nome in ("guia1:sistema", "guia2:sistema", "guia3:sistema", "comandos:sistema"):
        # 2026-12-06.6 (dono): mantém a origem ao folhear o guia ou voltar à Ajuda.
        if not US.permitido(US.nivel_de(chat), botao="aj:sistema:ajuda"):
            return
        nome = nome.split(":")[0]
        texto, linhas = MENUS[nome]
        destinos = {f"aj:guia{i}": f"aj:guia{i}:sistema" for i in (1, 2, 3)}
        destinos["aj:ajuda"] = "aj:sistema:ajuda"
        linhas = [[N.b(b["text"], destinos.get(b["callback_data"], b["callback_data"]))
                   for b in linha] for linha in linhas]
    else:
        texto, linhas = MENUS.get(nome, MENUS["inicio"])
    if "{CAIXA}" in texto or "{ORIGEM_CARTAO}" in texto:
        sigla = sei_unidades.ativa()
        tem_caixa = sigla in US.unidades_do_chat(chat)
        texto = texto.replace("{CAIXA}", sigla if tem_caixa else "selecionada")
        texto = texto.replace("{ORIGEM_CARTAO}", f"a {sigla}" if tem_caixa else "a unidade do processo")
    primeiro = N.NOMES.get(N.chat_atual(), "")
    if nome == "inicio":                         # nome que a pessoa usa no Telegram
        texto = texto.replace("{SAUDACAO}", f"Olá, <b>{N.sem_tags_h(primeiro)}</b>!" if primeiro else "Olá!")
    nivel = US.nivel_de(chat)
    if nome == "sistema" and not US.permitido(nivel, botao="aj:sistema"):
        return
    if nome == "inicio":
        linhas = []
    elif linhas is MENUS["inicio"][1] or nome in ("guia1", "guia2", "guia3"):
        linhas = [[dict(x) for x in linha if US.permitido(nivel, botao=x["callback_data"])] for linha in linhas]
        linhas = [linha for linha in linhas if linha]
    else:
        # 2026-12-06.5 (dono): inclui ações dinâmicas antes de filtrar e parear.
        rodape = linhas[-1]
        acoes = [botao for linha in linhas[:-1] for botao in linha if botao["callback_data"] != "ks:pedir"]
        isolados = [botao for linha in linhas[:-1] for botao in linha if botao["callback_data"] == "ks:pedir"]
        if nome == "sistema" and SC.modo_chrome() == "visivel":
            acoes = [N.b("🔑 Ocultar navegador", "go:chrome_oculto") if botao["callback_data"] == "go:chrome_visivel"
                     else botao for botao in acoes]
        if nome == "caixa" and US.multiunidade(chat):
            acoes.append(BOTAO_CAIXAS)
        if nome in ("estatisticas", "desempenho") and US.pode_ver_demandas(chat, sei_unidades.ativa()):
            acoes.append(N.b("👥 Demandas por servidor", "dsv:planilha"))   # 14/12 (dono): só gerência e diretoria
        if nome == "caixa" and US.pode_ver_demandas(chat, sei_unidades.ativa()):
            acoes.insert(0, N.b("📋 Resolução de caixa", "rc:abrir"))
        if nome == "caixa" and US.pode_distribuir(chat, sei_unidades.ativa()):
            acoes.insert(0, N.b("🗂️ Distribuir processos", "dca:abrir"))
        if nivel == "admin" and nome == "acompanhar":
            nov = R.acomp_novos()
            acoes.insert(0, N.b("📌 Acompanhados" + (f" ({nov})" if nov else ""), "ac:painel"))
        linhas = montar_teclado(acoes, isolados=isolados, rodape=rodape)
    if nivel == "admin" and nome in ("inicio", "caixa"):
        nov = R.acomp_novos()
        if nov:                                  # novidade nos processos acompanhados aparece já no Início
            for linha in linhas:
                for x in linha:
                    if x["callback_data"] in ("aj:acompanhar", "aj:caixa", "go:caixa"):
                        x["text"] += f" ({nov})"
            if nome == "inicio":                 # sem botões no Início, o aviso vai no texto
                texto += (f"\n\n📌 {N.plural(nov, 'processo acompanhado', 'processos acompanhados')} com novidade: toque em 📥 Caixa, depois "
                          "em 📋 Mais e em 📌 Acompanhamento.")
    if nivel == "admin" and nome == "inicio":
        texto += R.linhas_afastamentos_inicio()
    if nivel in ("admin", "gerente", "diretor") and nome == "inicio":
        texto += R.linhas_pessoal_inicio(N.chat_atual(), nivel)
    if US.multiunidade(chat):                       # quem tem várias caixas vê sempre em qual está
        texto = f"📍 <b>{sei_unidades.rotulo(sei_unidades.ativa())}</b>\n\n" + texto
    if msg_id:
        N.editar(msg_id, texto, botoes={"inline_keyboard": linhas})
    else:                                        # Início novo leva o teclado fixo (quem ainda não o tem recebe)
        N.enviar(texto, html=True, botoes=teclado_fixo(chat) if nome == "inicio" else {"inline_keyboard": linhas})


def perguntar(acao, extra=""):
    if acao not in PERGUNTAS:                    # tipo desconhecido não deixa espera gravada
        return
    chat = N.chat_atual()
    espera = {"acao": acao, "extra": extra, "ate": time.time() + 600}
    if acao in ("buscar", "varrer", "analisar", "doc", "acompanhar", "desacompanhar", "marcar",
                "correcao", "erro", "ajuste_minuta", "tipo_minuta", "texto_minuta", "senha_assinatura", "destino",
                "ajuste_ponto", "motivo_ponto"):
        espera["unidade"] = sei_unidades.ativa()
    N.ESPERAS[chat] = espera
    if acao == "senha_assinatura":
        RO.SENHA_PEDIDA[chat] = time.time()
    numero = acao in ("processo", "varrer", "analisar", "acompanhar", "desacompanhar")
    N.enviar(PERGUNTAS[acao], html=True, botoes=teclado("Ex.: 25180000039803" if numero else "Digite aqui"))


def continuar_cadastro(chat):
    """Próxima pergunta do cadastro de quem acabou de entrar. True se perguntou algo."""
    u = US.ler_usuarios()["usuarios"].get(str(chat)) or {}
    if u.get("nome_pendente"):
        N.ESPERAS[chat] = {"acao": "cad_nome", "extra": "", "ate": time.time() + 7 * 24 * 3600}
        N.enviar("👤 Qual é o seu <b>nome completo</b>?", html=True, chat=chat, botoes=teclado("Digite aqui"))
    elif not u.get("gerencia"):
        N.ESPERAS[chat] = {"acao": "gerencia", "extra": "", "ate": time.time() + 7 * 24 * 3600}
        N.enviar("📍 Para organizar os acessos: qual é a sua <b>gerência ou unidade</b>? (ex.: SEINFRA/GERSOV)",
               html=True, chat=chat, botoes=teclado("Ex.: SEINFRA/GERSOV"))
    elif u.get("dom_pendente"):
        N.enviar("📰 Quer receber aqui a <b>leitura do Diário Oficial do Município de Goiânia</b> a cada edição?\nDestaco o que "
               "afeta a SEINFRA e os servidores.\nTambém separo os atos que citam suas palavras monitoradas "
               "(o seu nome completo já entra na lista).", html=True, chat=chat,
               botoes={"inline_keyboard": [[N.b("✅ Sim, quero", "dm:cad:s"), N.b("✖️ Não", "dm:cad:n")]]})
    else:
        return False
    return True


def responder_pergunta(texto):
    """Resposta a um 'Mande o número…'. Devolve True se tratou. Roda na caixa em que a pergunta foi feita
    (quem troca de caixa no meio não grava o prazo na outra)."""
    chat = N.chat_atual()
    espera = N.ESPERAS.get(chat) or {}
    unidade = espera.get("unidade")
    # O cadastro e o Diário são acessíveis mesmo antes da atribuição de uma caixa.
    acao = espera.get("acao", "")
    if acao.startswith(("dom_", "gia_")) or acao in {
        "cad_nome", "gerencia", "orgao", "matricula", "pergunta", "processo",
    }:
        unidade = None
    if espera and time.time() <= espera["ate"]:
        if unidade and unidade not in US.unidades_do_chat(chat):
            N.ESPERAS.pop(chat, None)
            N.enviar("🔒 O acesso à caixa desta ação mudou. Abra a ação de novo com o acesso atual.")
            return True
        extra = str(espera["extra"])
        numeros = N.numeros_do_texto(extra) + re.findall(r"(?<!\d)\d{13,17}(?!\d)", extra)
        if any(not US.pode_ver_processo(chat, n) for n in set(numeros)):
            N.ESPERAS.pop(chat, None)
            N.enviar(US.NEGADO_RESTRITO)
            return True
    with sei_unidades.usar(unidade or sei_unidades.ativa()):
        return _responder_pergunta(texto)


def cancelar_espera(acao, extra, unidade=None):
    # 2026-12-06.3 (dono): o botão só limpa a espera correspondente no chat atual.
    chat = N.chat_atual()
    espera = N.ESPERAS.get(chat) or {}
    # 2026-12-06.6 (dono): uma etapa vencida também já foi encerrada.
    if (espera.get("acao") != acao or espera.get("extra") != extra or time.time() > espera["ate"]
            or (unidade is not None and espera.get("unidade") != unidade)):
        return False
    N.ESPERAS.pop(chat, None)
    return True


def etapa_encerrada(msg_id):
    N.editar(msg_id, "ℹ️ Essa etapa já foi encerrada.", botoes={"inline_keyboard": []})


ESPERA_VENCIDA_AVISO_S = 1800


def _responder_pergunta(texto):
    espera = N.ESPERAS.pop(N.chat_atual(), None)
    if not espera:
        return False
    # 2026-12-05.11 (dono): consome a resposta tardia sem encaminhar o texto.
    if time.time() > espera["ate"]:
        if time.time() - espera["ate"] > ESPERA_VENCIDA_AVISO_S:   # vencida há muito: a mensagem é outra conversa
            return False
        N.enviar("⏳ O tempo para responder expirou. Toque de novo no botão para recomeçar.")
        return True
    acao, extra = espera["acao"], espera["extra"]
    if acao in ("ajuste_ponto", "motivo_ponto"):
        PZ.validar("a" if acao == "ajuste_ponto" else "n", extra, espera["mensagem_relatorio"], texto)
        return True
    if acao == "ha":
        N.ESPERAS[N.chat_atual()] = espera
        N.enviar("📎 Anexe o arquivo aqui ou volte ao cartão para cancelar.",
                 botoes={"inline_keyboard": [[N.b("↩️ Voltar ao cartão", f"pc:{extra}")]]})
        return True
    if acao == "decisao_ponto":
        N.ESPERAS[N.chat_atual()] = espera
        N.enviar("Toque em Sim ou Não na pergunta sobre a mudança na análise.")
        return True
    if acao.startswith("dom_"):
        D.dom_responder(acao, extra, texto)
        return True
    if acao.startswith("novo_"):
        PN.responder_novo(acao, extra, texto)
        return True
    if acao.startswith("gia_"):
        from jasei.ia import onboarding as IA_ONB
        return IA_ONB.responder_texto(acao, extra, texto)
    if acao == "painel_nome":
        US.criar_convite_painel(extra, re.sub(r"\s+", " ", texto).strip()[:80])
        return True
    if acao == "pergunta":
        PG.responder_ja_sei(texto)
        return True
    if acao == "prazo":
        if not US.permitido(US.nivel_de(N.chat_atual()), botao=f"pz:{extra}"):
            US.avisar_bloqueio(f"pz:{extra}")
            return True
        GS.gravar_prazo(extra, texto)
        return True
    if acao in G.ESPERAS_ORC_NOVO:
        return G.responder_orcamento_novo(acao, texto, extra)
    if acao == "orc_info":
        G.gravar_info_obra(extra, texto)
        return True
    if acao == "orc_decisao":
        G.responder_decisao(extra, texto)
        return True
    if acao == "resp_gestao":
        nome = re.sub(r"\s+", " ", texto).strip()[:60]
        if nome:
            GS.alterar_gestao(extra, "responsavel", nome)
            GS.menu_gestao(extra, None, f"✅ Responsável: {nome}")
        return True
    if acao == "obs_gestao":
        GS.anotar_obs_gestao(extra, texto)
        return True
    if acao == "texto_minuta":
        m = RD.ler_minuta(extra)
        if m:
            m["texto_usuario"] = texto
            RD.gravar_minuta(m)
            RD.processar_minuta(extra, "Revisando o seu texto")
        return True
    if acao == "tipo_minuta":                       # tipo digitado: sem modelo, a IA redige
        tipo = re.sub(r"\s+", " ", texto).strip(" .:;\"'")[:60]
        if not tipo:
            perguntar("tipo_minuta", extra)
            return True
        tipo = RD.TIPO_SEI_CORRIGIDO.get(tipo, tipo)
        m = RD.nova_minuta(extra, tipo, "redigir")
        RD.pedir_orientacao(m)
        return True
    if acao == "pacote_orientacao":
        digitos, _, modalidade = extra.partition(":")
        G.iniciar_pacote(digitos, modalidade, texto)
        return True
    if acao == "orientacao_minuta":
        RD.orientar_minuta(extra, texto, resumo=espera.get("resumo_conversa", ""))
        return True
    if acao == "conf_minuta":
        mid, _, n = extra.rpartition(":")
        RD.aplicar_conferencia(mid, n, "trocar", texto)
        return True
    if acao == "ajuste_minuta":
        m = RD.ler_minuta(extra)
        if m and re.fullmatch(r"(?:aprov\w*|ok(?:ay)?|sim|pode (?:criar|aprovar|mandar)|cri(?:ar|e|a)|est[aá] (?:bom|ótimo|certo)|"
                              r"sem ajustes?)(?: no sei)?[\s.!]*", texto.strip(), re.I):
            RD.perguntar_nivel_acesso(extra, None)       # 23/12/2026: "Aprovar" virava pedido de reescrita à IA
            return True
        if m:
            m["modo"], m["ajuste"] = "ajustar", texto
            RD.gravar_minuta(m)
            RD.processar_minuta(extra, "Revisando o texto (mantendo a base)")
        return True
    if acao == "claude_email":
        email = texto.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            N.enviar("❔ Isto não parece um e-mail. Toque em 🔑 Entrar no Claude e mande de novo.")
            return True
        N._gravar_json_atomico(Q.ARQ_CLAUDE, {"email": email})
        N.enviar("🔑 Anotado. Abrindo o login do claude.ai…")
        N.em_thread(Q.entrar_no_claude)
        return True
    if acao == "claude_codigo":
        codigo = re.sub(r"\D", "", texto)
        if len(codigo) < 4:
            N.ESPERAS[N.chat_atual()] = espera
            N.enviar("Mande só o código numérico que chegou no e-mail.")
            return True
        N.enviar("🔑 Digitando o código…")
        N.em_thread(Q.digitar_codigo_claude, codigo)
        return True
    if acao == "destino":
        sigla = texto.strip().upper().split("/")[-1][:12]
        RO.tratar_botao({"id": "0", "data": f"pd:{extra}:{sigla}", "message": {"chat": {"id": N.chat_atual()}, "message_id": None}})
        return True
    if acao == "gerencia":
        with US.USUARIOS_TRAVA:
            d = US.ler_usuarios()
            u = d["usuarios"].get(str(N.chat_atual()))
            if u:
                u["gerencia"] = texto.strip()[:60]
                US.gravar_usuarios(d)
                US.avisar_admin(f"👤 <b>{N.sem_tags_h(u['nome'])}</b> informou a gerência: <b>{N.sem_tags_h(u['gerencia'])}</b>")
                if not u.get("orgao"):
                    perguntar("orgao")
                elif not u.get("matricula"):
                    perguntar("matricula")
                elif not continuar_cadastro(N.chat_atual()):
                    N.enviar(f"✅ Anotado: {N.sem_tags(u['gerencia'])}. Mande \"menu\" quando quiser começar.")
    elif acao == "orgao":
        org = US.orgao_valido(texto)
        with US.USUARIOS_TRAVA:
            d = US.ler_usuarios()
            u = d["usuarios"].get(str(N.chat_atual()))
            if not org:
                N.enviar(f"❔ Não reconheci o órgão. Mande a sigla como aparece no login do SEI:\n{US.lista_orgaos()}")
                perguntar("orgao")
            elif u:
                u["orgao"] = org
                US.gravar_usuarios(d)
                US.avisar_admin(f"👤 <b>{N.sem_tags_h(u['nome'])}</b> informou o órgão no SEI: <b>{org}</b>")
                if not u.get("matricula"):
                    perguntar("matricula")
                elif not continuar_cadastro(N.chat_atual()):
                    N.enviar(f"✅ Anotado: {org}.")
    elif acao == "matricula":
        mat = US.matricula_valida(texto)
        if not mat and texto.strip().lower() in ("pular", "cancelar"):   # 2/12: saída da espera (o administrador preenche depois)
            N.enviar("👍 Sem matrícula por enquanto; o administrador pode incluir depois.")
            return True
        if not mat:                              # 1/12: continua esperando (antes a próxima mensagem virava pergunta ao Claude)
            N.ESPERAS[N.chat_atual()] = espera
            N.enviar("❔ Não reconheci a matrícula. Mande no formato m1526723 (ou só os números), ou \"pular\".")
            return True
        elif N.chat_atual() == N.CHAT_ID:
            cfg = json.loads(N.CONFIG.read_text(encoding="utf-8"))
            cfg["matricula"] = mat
            N._gravar_json_atomico(N.CONFIG, cfg)
            N.enviar(f"✅ Anotado: {mat}.", botoes={"inline_keyboard": [[N.b("👤 Meus processos", "go:meus")]]})
        else:
            with US.USUARIOS_TRAVA:
                d = US.ler_usuarios()
                u = d["usuarios"].get(str(N.chat_atual()))
                if u:
                    u["matricula"] = mat
                    US.gravar_usuarios(d)
                    US.avisar_admin(f"👤 <b>{N.sem_tags_h(u['nome'])}</b> informou a matrícula <b>{mat}</b> (confira se é dela).")
            if not continuar_cadastro(N.chat_atual()):
                N.enviar(f"✅ Anotado: {mat}. Mande \"menu\" quando quiser começar.",
                       botoes={"inline_keyboard": [[N.b("👤 Meus processos", "go:meus"), N.b("🏠 Início", "aj:inicio")]]})
    elif acao == "cad_nome":
        nome = " ".join(texto.split())[:80]
        if len(nome.split()) < 2:
            N.ESPERAS[N.chat_atual()] = espera
            N.enviar("❔ Mande o nome completo, com sobrenome.")
            return True
        with US.USUARIOS_TRAVA:
            d = US.ler_usuarios()
            u = d["usuarios"].get(str(N.chat_atual()))
            if u:
                antes, u["nome"] = u["nome"], nome
                u.pop("nome_pendente", None)
                US.gravar_usuarios(d)
                US.avisar_admin(f"👤 <b>{N.sem_tags_h(antes)}</b> informou o nome completo: <b>{N.sem_tags_h(nome)}</b>")
        if not continuar_cadastro(N.chat_atual()):
            N.enviar(f"✅ Anotado: {N.sem_tags(nome)}.")
    elif acao == "msg_usuario":
        try:
            N.enviar(f"💬 <b>Mensagem do administrador</b>\n{N.sem_tags_h(texto)}", html=True, chat=int(extra))
            N.enviar("✅ Mensagem enviada.")
        except Exception as e:
            N.enviar(f"⚠️ Não consegui enviar a mensagem: {e}")
    elif acao == "aviso_todos":
        d = US.ler_usuarios()["usuarios"]
        enviados = 0
        for c, u in d.items():
            if not u.get("suspenso"):
                N.enviar(f"💬 <b>Aviso do administrador</b>\n{N.sem_tags_h(texto)}", html=True, chat=int(c))
                enviados += 1
                time.sleep(0.3)
        N.enviar(f"✅ Aviso enviado a {N.plural(enviados, 'pessoa')}.")
    elif acao == "edit_usuario":
        chat_u, _, campo = extra.partition(":")
        with US.USUARIOS_TRAVA:
            d = US.ler_usuarios()
            u = d["usuarios"].get(chat_u)
            valor = (US.matricula_valida(texto) if campo == "matricula" else US.orgao_valido(texto) if campo == "orgao"
                     else [US.sigla_curta(x) for x in re.split(r"[,;\s]+", texto) if x.strip()][:10] if campo == "chefia"
                     else texto.strip()[:80])
            if u and valor:
                u[campo] = valor
                if campo in ("chefia", "gerencia"):
                    u["relatorio"] = u["relatorio_diario"] = US.recebe_relatorios(u)
                US.gravar_usuarios(d)
                N.enviar(f"✅ Campo {campo} atualizado.")
                US.cmd_usuarios(None, detalhe=chat_u)
            else:
                N.enviar("❔ Valor não reconhecido; nada mudou. Toque no campo de novo e mande outro valor.")
    elif acao == "correcao":
        AN.salvar_correcao(extra, texto)
    elif acao == "erro":
        digitos, _, caixa = extra.partition(":")
        with sei_unidades.usar(caixa):
            AN.perguntar_alcance(digitos, texto)
    elif acao == "senha_assinatura":
        msg_senha = getattr(N.ATUAL, "msg_id", None)
        if msg_senha:                            # apaga a mensagem com a senha na hora
            try:
                resposta = N.api("deleteMessage", {"chat_id": N.chat_atual(), "message_id": msg_senha}, timeout=15)
                apagada = resposta.get("ok") is True
            except Exception:
                apagada = False
            if not apagada:
                N.enviar("⚠️ Não consegui apagar a mensagem com a senha. Apague-a na conversa.")
        digitos, _, token = extra.partition(":")
        RD.assinar(digitos, token, senha=texto)
    elif acao == "marcar":                           # do cartão o número vem no extra; do painel, no texto
        R.acomp_marcar(f"{extra} {texto}")
    elif acao == "buscar":
        CM.cmd_buscar(f"/buscar {texto}")
    elif acao == "doc":
        DC.cmd_doc(f"/doc {extra} {texto}")
    elif not N.numeros_do_texto(texto):
        N.enviar("❔ Não reconheci o número do processo. Toque no botão de novo e mande, por exemplo, 25180000039803.")
    elif acao == "processo":
        CM.cmd_processo(f"/processo {texto}")
    else:
        RO.tratar({"chat": {"id": N.chat_atual()}, "text": f"/{acao} {texto}"})
    return True


SAUDACAO = re.compile(r"^(oi+|ola+|opa+|ei+|eae|eai|e ai|hey|hello|salve|fala|bom dia|boa tarde|boa noite|"
                      r"bom diaa+|boa tardee+|boa noitee+|buenas|tudo bem|tudo bom|como vai)\b")
MENU_PALAVRAS = {"menu", "ajuda", "help", "socorro", "comandos", "opcoes", "inicio", "start", "comecar", "botoes"}
AGRADECIMENTO = re.compile(r"^(obrigad[oa]|obg|brigad[oa]|valeu|vlw|thanks|grat[oa]|agradec)")
DESPEDIDA = re.compile(r"^(tchau|ate mais|ate logo|ate amanha|falou|flw|fui)\b")


def periodo_do_dia():
    hora = datetime.now().hour
    return "Bom dia" if 5 <= hora < 12 else ("Boa tarde" if 12 <= hora < 18 else "Boa noite")


def resumo_rapido():
    """Uma linha com a situação da caixa, para as saudações."""
    try:
        resumo = N.modulo_resumo()
        caixa = resumo.linhas_visiveis(resumo.processos_na_caixa(rapido=True), US.filtro_processos(N.chat_atual()))
        novos = sum(1 for v in caixa if v["Situação"].startswith(("Novo", "Recém")))
        sem = sum(1 for v in caixa if not v["Classificação"] and not v.get("_nao_vis"))
        alta = sum(1 for v in caixa if v["_prio"] == "alta")
        txt = (f"📥 {N.plural(len(caixa), 'processo')} na caixa · {N.plural(novos, 'novo')} · {alta} de prioridade alta"
               + (f" · {sem} sem análise" if sem else ""))
    except Exception:
        txt = ""
    if N.tarefa.ocupada():
        txt += "\n" + N.h_(N.msg_ocupado())
    return txt


def conversa(texto, nome=""):
    """Saudações, pedido de menu, agradecimento e despedida, sem barra. Devolve True se tratou."""
    palavras = N.normalizar_txt(texto)
    frase = " ".join(palavras)
    if not palavras or len(palavras) > 8:
        return False
    primeiro = f", {nome}" if nome else ""
    m = SAUDACAO.match(frase)
    if m and (len(frase[m.end():].split()) > 2 or "?" in texto):
        return False                             # "bom dia, qual o prazo de…?" é pergunta, não cumprimento
    if (AGRADECIMENTO.match(frase) or DESPEDIDA.match(frase)) and (len(palavras) > 4 or "?" in texto):
        return False
    if m or frase in MENU_PALAVRAS or (palavras[0] in MENU_PALAVRAS and len(palavras) <= 3):
        if m and m.group(1).startswith(("bom dia", "boa tarde", "boa noite")):
            cumprimento = {"bom": "Bom dia", "boa tarde": "Boa tarde", "boa noite": "Boa noite"}
            ola = next(v for k, v in cumprimento.items() if m.group(1).startswith(k)) + primeiro + "!"
        elif m:
            ola = f"Olá{primeiro}! {periodo_do_dia()}!"
        else:
            ola = f"Aqui está o menu{primeiro}."
        rapido = resumo_rapido()
        texto_menu = MENUS["inicio"][0]
        corpo = texto_menu.split("\n\n", 1)[1] if "\n\n" in texto_menu else texto_menu
        N.enviar(f"{ola}\n\n" + (rapido + "\n\n" if rapido else "") + corpo,
               html=True, botoes=teclado_fixo(N.chat_atual()))
        return True
    if AGRADECIMENTO.match(frase):
        N.enviar(f"De nada{primeiro}. Estou à disposição.", html=True,
               botoes={"inline_keyboard": [[N.b("📥 Caixa", "go:caixa"), N.b("🏠 Início", "aj:inicio")]]})
        return True
    if DESPEDIDA.match(frase):
        N.enviar(f"Até mais{primeiro}. Continuo acompanhando as caixas e aviso o que mudar.")
        return True
    return False


def cancelar_senha_assinatura(chat):
    if (N.ESPERAS.get(chat) or {}).get("acao") == "senha_assinatura":
        N.ESPERAS.pop(chat, None)


def texto_livre(texto, nome=""):
    """Mensagem sem comando: botão do teclado fixo, resposta a pergunta, conversa, número, Diário ou, no resto,
    pergunta ao Já SEI!"""
    dado = botao_do_rotulo(texto)
    rotulo = ROTULOS_FIXOS.get(texto.strip().lower())
    if dado or rotulo:
        cancelar_senha_assinatura(N.chat_atual())
        PJ.sair(N.chat_atual())
    if dado:                                           # botão do teclado fixo = o mesmo botão do Início
        RO.tratar_botao({"id": "", "data": dado, "message": {"chat": {"id": N.chat_atual()}}, "from": {}})
        return
    if rotulo:
        if rotulo.startswith("/"):
            RO.tratar({"chat": {"id": N.chat_atual()}, "text": rotulo})
        else:                                          # botão do Início que mudou de rótulo; ask: também passa pela permissão (agy A22)
            RO.tratar_botao({"id": "", "data": rotulo, "message": {"chat": {"id": N.chat_atual()}}, "from": {}})
        return
    chat = N.chat_atual()
    espera = N.ESPERAS.get(chat) or {}
    if espera.get("acao") in RO.ETAPAS_SECRETAS:
        if not responder_pergunta(texto):
            N.enviar("O prazo para responder terminou. Abra a ação novamente.")
        return
    digitos = PJ.em_conversa(chat)
    if espera.get("acao") == "pensar" and digitos is None:
        numero = N.modulo_resumo().formatar_numero(espera["extra"])
        PJ.sair(chat, f"A conversa sobre {numero} tinha encerrado; isto foi para o Pergunte.")
    m_doc = re.fullmatch(r"\s*(?:sei\s*(?:n[ºo°.]*)?\s*|doc(?:umento)?\s*)?(\d{6,9})\s*", texto, re.I)
    m_busca = re.match(r"\s*(?:/?busca[r]?|procur[ae]r?|pesquis[ae]r?)\s+(.+)", texto, re.I | re.S)
    if digitos:
        if m_doc:
            SC.abrir_documento_sei(m_doc.group(1))
        elif m_busca and len(texto) < 200:
            CM.cmd_buscar(f"/buscar {m_busca.group(1).strip()}")
        else:
            outro = next((n for n in N.numeros_do_texto(texto) if so_digitos(n) != digitos), None)
            if outro and len(texto) < 80:
                numero = N.modulo_resumo().formatar_numero(digitos)
                PJ.sair(chat, f"💬 Conversa sobre {numero} encerrada.")
                CM.cmd_processo(f"/processo {outro}")
            else:
                PJ.receber(texto)
        return
    if responder_pergunta(texto):
        return
    if m_doc:                                          # número SEI de documento: abre o documento
        SC.abrir_documento_sei(m_doc.group(1))
        return
    if N.numeros_do_texto(texto) and len(texto) < 80:   # "bom dia, 25180000039803" abre o processo
        CM.cmd_processo(f"/processo {texto}")
        return
    if D.texto_do_diario(texto):
        return
    if m_busca and len(texto) < 200:                   # "buscar Corredor T-7": busca nos processos
        CM.cmd_buscar(f"/buscar {m_busca.group(1).strip()}")
        return
    if conversa(texto, nome):
        return
    PG.responder_ja_sei(texto)             # qualquer outra mensagem é uma pergunta ao Já SEI!


MENU = [("caixa", "Painel e lista da caixa"), ("pendencias", "Pendências: prazos, assinaturas e processos sem análise"),
        ("gargalos", "Etapas, tempo parado e carga por responsável"), ("reuniao", "Pauta para a reunião da unidade"), ("buscar", "Buscar palavras nos processos: /buscar <palavras>"),
        ("processo", "Cartão de um processo: /processo <número>"),
        ("dom", "Diário Oficial: pesquisa e leitura completa da edição"),
        ("conferencia", "Relatório técnico (PDF) da conferência de um projeto: /conferencia <número>"),
        ("docs", "Documentos de um processo: /docs <número>"), ("doc", "Enviar um documento: /doc <número> <nome>"),
        ("varrer", "Atualizar a caixa no SEI (ou um processo)"), ("analisar", "Ler um processo e sugerir uma resposta"),
        ("planilha", "Planilha da caixa (Excel)"), ("novidades", "O que mudou na última atualização"),
        ("palavras", "Palavras monitoradas (etiquetas)"),
        ("relatorio", "Relatórios da gestão: semanal, diário (dia), mensal (mes) e anual (ano)"),
        ("status", "Trabalhos em andamento, navegador e login no SEI"), ("parar", "Abrir a confirmação de Parar TUDO (administrador)"),
        ("ajuda", "Menu com botões"), ("novo", "Criar processo no SEI com os seus arquivos (administrador)"), ("pergunta", "Pergunte ao Já SEI! (normas, competências, processos)"), ("minutas", "Minutas de documentos"), ("chrome", "Abrir o navegador do SEI"),
        ("revisoes", "Revisão processual e saídas (administrador)"), ("rotina", "Rotina da noite (administrador)"),
        ("log", "Registro do funcionamento (administrador)"),
        ("acompanhar", "Acompanhamento processual (administrador)"), ("cota", "Tetos por conta de IA (administrador)"),
        ("arvore", "Situação dos documentos na árvore do SEI (administrador)"),
        ("usuarios", "Usuários e convites (administrador)"),
        ("ia", "Limites, modelos e cadastro de contas (administrador)")]


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.roteador as RO  # noqa: E402
import jasei.comandos as CM  # noqa: E402
import jasei.pensar as PJ  # noqa: E402
import jasei.pensar_ponto as PZ  # noqa: E402
