#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_bot.py - Comandos pelo Telegram para as caixas do SEI da SEINFRA.

Roda no Raspberry Pi como serviço sei-bot e só obedece ao administrador e às pessoas que ele liberou
(veja "Acesso", abaixo).
Executa os scripts locais (sei_caixa.py e sei_planilha.py) e responde pelo
Telegram. Não acessa o SEI por conta própria: quem acessa é o
sei_caixa.py, com as mesmas regras de sempre (somente leitura, só cliques).

Comandos:
  /varrer                     atualiza a caixa (lê a lista e o que mudou), manda as novidades e analisa;
                              /varrer completa todos abre todos os processos (a planilha só vai com /planilha)
  /varrer 25.18.000003980-3   coleta só esse processo e responde aqui mesmo
                              (também aceita 25180000039803 e vários números de uma vez)
  /processo 25.18.000003980-3 mostra o resumo da última coleta, sem abrir o SEI
  /docs 25.18.000003980-3     lista os documentos do processo, numerados
  /doc 25.18.000003980-3 despacho 466
                              envia o documento (também: nº SEI, nº da lista ou palavras
                              do nome, como "planta folha 01")
  /planilha                   gera e envia a planilha (arquivo Excel) com o que já foi coletado
  /ajuda (ou /start, /menu)   menu com botões: caixa, processo, busca, varrer, analisar, guia
  /caixa                      caixa numa mensagem só, com páginas ◀️ ▶️ e filtros por botão
  /caixa aditivo              filtra por qualquer palavra das colunas (aditivo, Gabriel, T-7...)
  (texto sem comando)         "oi", "bom dia", "menu", "ajuda"… respondem com o menu; só o número
                              abre o cartão; uma pergunta consulta as caixas autorizadas
  /desempenho [7|30|90]       movimentação dos servidores da caixa selecionada no SEI, com detalhe por pessoa e
                              📅 relatório do mês (administrador, no menu 🔒 Admin)
  /buscar corredor t-7        busca palavras em todos os processos (documentos, análise, nomes);
                              "entre aspas" = expressão exata
  /palavras                   lista de palavras monitoradas (viram etiquetas 🏷️ nos processos);
                              /palavras + Corredor T-7 | T-7 | T7   ·   /palavras - BRT
  /novidades                  envia o resumo do que mudou na última coleta
  /dom                        Diário Oficial do Município: edição do dia, pesquisa, PDF e leitura completa da edição
  /dom 14/10                  edição de outro dia · /dom buscar <termo> · /dom resumo [o que você quer saber]
  /dom + palavra · /dom - 2   palavras monitoradas do Diário de cada um (a leitura do dia traz à parte os atos delas)
  /status                     Chrome, sessão do SEI e tarefa em andamento
  /parar                      interrompe a tarefa em andamento
  /analisar 25.18.000003980-3 pede a análise completa desse processo
  /analisar                   analisa a caixa: novidades e depois TODOS os sem análise, em lotes,
                              até zerar (/parar interrompe depois do lote atual)
  /analisar novidades         só os novos e com andamento novo da última varredura
  /analisar pendentes 20      um lote só, com os 20 mais antigos ainda sem análise
  /usuarios                   (administrador) quem tem acesso, níveis, convites e remoção
  /afastamento                (administrador) férias e licenças achadas nos processos de pessoal;
                              /afastamento 26.18.000003278-2 05/10/2026 a 24/10/2026 corrige o período
                              (vários: "… a … e … a …"; "limpar" volta à leitura automática)
  /convidar [observador|servidor|gerente|diretor]
                              (administrador) link de convite para uma pessoa, válido por 24 h
                              (sem o nível, o convite é de observador)
  /id                         mostra o seu chat_id (único comando aceito de qualquer pessoa)

Acesso: o administrador é o chat_id do telegram.json. Outras pessoas pedem acesso mandando
qualquer mensagem (o pedido chega ao administrador com botões) ou entram por um convite.
Níveis (NIVEIS e DESCR_NIVEL): "observador" (só consulta a caixa, os processos, a busca e as novidades) e
os que trabalham, "servidor", "gerente" e "diretor" (leem processos, pedem análises com aprovação do
administrador, criam documentos e assinam com a própria matrícula e senha; gerente e diretor recebem
também os relatórios da sua unidade). Os nomes antigos "consulta" e "completo" ainda são aceitos e
viram "observador" e "servidor". Fica em ~/.config/sei_coleta/usuarios.json.

Atalhos: toque em /p_25180000039803 (abre o cartão do processo) ou em /d_25180000039803_12
(envia o documento 12). Os botões embaixo do cartão abrem documentos, analisam, atualizam
do SEI ou mostram todas as colunas.

Configuração (uma vez): crie ~/.config/sei_coleta/telegram.json com
  {"token": "TOKEN_DO_BOT", "chat_id": 123456789}
e proteja o arquivo: chmod 600 ~/.config/sei_coleta/telegram.json
(um ~/sei_coleta/.telegram.json antigo é movido para lá sozinho)
"""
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

# O serviço roda "python sei_bot.py" (módulo __main__). Os módulos de jasei/ fazem "import sei_bot": sem esta linha
# eles carregariam uma segunda cópia do robô, com outra tarefa e outro estado.
if __name__ == "__main__":
    sys.modules.setdefault("sei_bot", sys.modules[__name__])

# --- módulos do robô (jasei/): importados aqui, depois das importações comuns ---
from jasei import nucleo as N  # noqa: E402
from jasei import fila_pedidos as FP  # noqa: E402
from jasei import dom as D  # noqa: E402
from jasei.unidades import gercon as G  # noqa: E402
from jasei import relatorios as R  # noqa: E402
from jasei import pergunte as PG  # noqa: E402
from jasei import pensar as PJ  # noqa: E402
from jasei.unidades import gerest as E  # noqa: E402
from jasei import processo_novo as PN  # noqa: E402
from jasei import redacao as RD  # noqa: E402
from jasei import sei_chrome as SC  # noqa: E402
from jasei import cota_claude as Q  # noqa: E402
from jasei import contas_claude as CC  # noqa: E402
from jasei import rotinas as RT  # noqa: E402
from jasei import usuarios as US  # noqa: E402
from jasei import analise as AN  # noqa: E402
from jasei import gestao as GS  # noqa: E402
from jasei import documentos as DC  # noqa: E402
from jasei import menu as MN  # noqa: E402
from jasei import roteador as RO  # noqa: E402
from jasei import comandos as CM  # noqa: E402


# ------------------------------------------------------------------ CONFIGURAÇÃO


# 2026-10-24.5: cada chamada leva só as definições das ferramentas que usa (--tools). No teste de 24/10/2026 o contexto
# fixo de um pedido caiu de 22,5 mil para 17,0 mil tokens (análises) e de 7,6 mil para 3,6 mil (DOM, sem ferramentas);
# como todo pedido relê esse contexto, são ~11 milhões de tokens a menos por semana. Modelo e profundidade iguais.
# ------------------------------------------------------------------------------


# ---------------------------------------------------------------- 📅 prazo de um processo (2026-11-02.3)


# ---------------------------------------------------------------- 🗂️ etapa interna, responsável, gargalos e reunião


# ------------------------------------------------------------ Telegram
                                               # 5 min; a margem evita roteador que derruba conexão parada em silêncio)


# ------------------------------------------------------------ arquivos da coleta


# ------------------------------------------------------------ tarefas em segundo plano


# ------------------------------------------------------------ comandos


                                 # atualização, revisão, profunda) vai com Opus; False volta ao Sonnet fora da profunda


# ------------------------------------------------------------ documentos


# ------------------------------------------------------------ 📡 queda de conexão no meio das análises


# ------------------------------------------------------------ 🛑 finalizar tudo (kill switch do administrador)


# ------------------------------------------------------------ usuários e permissões


# ------------------------------------------------------------ assinatura (sempre com confirmação)


# ------------------------------------------------------------ plano do Claude: janela, manhã e semana


# ------------------------------------------------------------ troca de conta do Claude Code


# ------------------------------------------------------------ diagnóstico da árvore (administrador)


# ------------------------------------------------------------ acompanhamento processual (administrador)


# ------------------------------------------------------------ 📊 relatório semanal (gestão)


# ------------------------------------------------------------ 📅 relatório diário (gestão)


# ------------------------------------------------------------ 🗓️ relatórios mensal e anual (PDF)


# ------------------------------------------------------------ 🏖️ férias, licenças e afastamentos


# ------------------------------------------------------------ Chrome do SEI


# ------------------------------------------------------------ entrar no SEI


# ------------------------------------------------------------ 🔬 análises minuciosas fora da fila de tarefas


# ------------------------------------------------------------ 🕧 conferência leve da caixa (2026-10-24.7)


# ------------------------------------------------------------ 🌙 noite perdida


# ------------------------------------------------------------ 🔄 retomada depois de reiniciar


# ------------------------------------------------------------ 🧭 avaliação semanal dos agentes (2026-10-26.2)


# ------------------------------------------------------------ 💬 Pergunte ao Já SEI!


# ------------------------------------------------------------ redação de documentos


# ------------------------------------------------------------ ✍️ Responder automático (2026-10-24.8)


# ------------------------------------------------------------ conferência dos [CONFERIR] e nível de acesso


# ------------------------------------------------------------ processo novo (administrador)


# ------------------------------------------------------------ 🌐 pedidos do portal do empreendedor


# ------------------------------------------------------------ 📦 fase 3: pacote de instrução e pré-parecer (GERCON)


# ------------------------------------------------------------ 📐 orçamento a partir de projeto (GERCON)


# ------------------------------------------------------------ 🧑‍💼 decisões do orçamentista sobre os itens do robô


# ------------------------------------------------------------ 🛣️ recapeamento, 💲 preços de projetos, 🧩 composição


# ------------------------------------------------------------ produzir análise técnica: revisão das pendências


# ------------------------------------------------------------ ajuda interativa
# ------------------------------------------------------------ Diário Oficial do Município (DOM)


# ↑ rótulos antigos do teclado fixo (celulares que ainda não receberam o novo): "/comando", "ask:pergunta" ou
# callback_data. Nunca apague uma entrada; ao mudar um rótulo do 🏠 Início, acrescente o antigo aqui (docs/LINGUAGEM.md).


# ------------------------------------------------------------ busca no SEI e depois de criar documento


def uma_instancia():
    """Dois robôs com o mesmo token disputam as mensagens e respondem coisas trocadas."""
    import fcntl
    global _TRAVA_BOT
    _TRAVA_BOT = open(N.BASE / ".sei_bot.lock", "a")
    try:
        fcntl.flock(_TRAVA_BOT, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _TRAVA_BOT.truncate(0)
        _TRAVA_BOT.write(str(__import__("os").getpid()))
        _TRAVA_BOT.flush()
    except OSError:
        _TRAVA_BOT.close()
        print("Outro sei_bot.py já está rodando (serviço sei-bot ou terminal). Saindo.")
        sys.exit(0)


def descartar_antigas():
    """(offset, True) depois de pular o que chegou com o robô desligado; (None, False) sem Telegram."""
    try:
        antigas = N.api("getUpdates", {"timeout": 0, "offset": -1})["result"]
        return (antigas[-1]["update_id"] + 1 if antigas else None), True
    except Exception as e:
        print(f"Telegram indisponível no início: {e}")
        return None, False


def main():
    try:                                         # cada linha vai na hora para o journal (horários exatos)
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass
    uma_instancia()
    if not N.CHAT_ID:
        print("chat_id ainda não configurado: mande /id ao robô e coloque o número em ~/.config/sei_coleta/telegram.json.")
    # descarta mensagens antigas, para não executar comandos enviados com o robô desligado
    offset, sincronizado = descartar_antigas()
    CM.carregar_kill()
    FP.avisar_reinicio()
    interrompido, rotina_antes = RT.ler_interrupcao()      # antes de o laço de execução regravar o retrato
    # 2026-12-06.8 (dono): distingue a primeira partida da retomada do serviço.
    interrompidas = sum(bool(interrompido.get(chave)) for chave in ("tarefa", "rotina", "recuperacao", "continua"))
    if interrompido.get("tarefa") and interrompido.get("rotina"):
        interrompidas -= 1  # a rotina também ocupa a tarefa principal
    N.evento("inicio_servico", reinicio=bool(interrompido.get("em")), interrompidas=interrompidas)
    RT.ROTINA["ultima"] = rotina_antes.get("ultima", "")
    RT.gravar_execucao()
    threading.Thread(target=RT.laco_execucao, daemon=True).start()
    AN.proteger_claude()
    threading.Thread(target=RT.relogio_da_rotina, daemon=True).start()
    for i, vaga in enumerate((N.analise_de_fundo, *N.minutas_extras)):
        threading.Thread(target=RD.MG.laco_minutas, args=(vaga, 60 + 45 * i), daemon=True).start()
    threading.Thread(target=RT.laco_fundo, daemon=True).start()
    threading.Thread(target=RT.laco_escaneados, daemon=True).start()   # 24/12/2026: páginas escaneadas, de dia
    for vaga in N.analises_extras:               # 24/12/2026: análises ao mesmo tempo que a principal
        threading.Thread(target=RT.laco_analise_extra, args=(vaga,), daemon=True).start()
    threading.Thread(target=D.relogio_dom, daemon=True).start()
    threading.Thread(target=PG.laco_aquecimento, daemon=True).start()   # 30/11: pergunta pronta para começar logo
    threading.Thread(target=PJ.laco_pendentes, daemon=True).start()
    threading.Thread(target=PJ.laco_fechar, daemon=True).start()
    threading.Thread(target=CM.laco_caixas, daemon=True).start()       # 29/12/2026: caixas prontas antes do toque
    CC.ler(criar=True)                           # registro dos perfis Claude
    try:                                         # 2026-12-08 (dono): aplica perfis dinâmicos de IA cadastrados
        from jasei.ia import perfis as IA_PF
        IA_PF.aplicar()
    except Exception as e:
        print(f"(perfis IA na inicialização: {e})")
    try:                                         # nome oficial do robô no Telegram
        if N.api("getMyName", {}, timeout=15).get("result", {}).get("name") != RT.NOME_ROBO:
            N.api("setMyName", {"name": RT.NOME_ROBO}, timeout=15)
            N.api("setMyShortDescription", {"short_description": "Consulte sua caixa do SEI, acompanhe processos e peça análises ao Já SEI! da SEINFRA."}, timeout=15)
    except Exception as e:
        print(f"(não consegui trocar o nome do robô no Telegram: {e})")
    def buscar_nome_do_robo():           # 2026-11-27.6: depois da queda de energia a rede voltou tarde e o nome ficou vazio
        while not N.BOT_NOME:             # até a reinicialização: número saía /p_… em vez do link (relatório diário, acompanhamento)
            try:
                N.BOT_NOME = N.api("getMe", {}, timeout=15).get("result", {}).get("username", "")
            except Exception:
                pass
            if not N.BOT_NOME:
                time.sleep(30)
    threading.Thread(target=buscar_nome_do_robo, daemon=True).start()
    try:                                # menu "/" do Telegram com os comandos
        N.api("setMyCommands", {"commands": json.dumps([{"command": c, "description": d} for c, d in MN.MENU],
                                                     ensure_ascii=False)}, timeout=15)
    except Exception as e:
        print(f"não consegui registrar o menu de comandos: {e}")
    if N.CHAT_ID:
        N.enviar("✅ Já SEI! ligado. Use os botões do teclado ou toque em 🏠 Início.", botoes=MN.teclado_fixo(N.CHAT_ID))
        MN.garantir_teclado(N.CHAT_ID, so_marcar=True)
        try:
            RT.retomar_depois_de_reiniciar(interrompido, rotina_antes)
        except Exception as e:
            N.evento("erro", onde="retomar_depois_de_reiniciar", erro=repr(e)[:300])
    from jasei import orcamento_automatico
    orcamento_automatico.iniciar()
    threading.Thread(target=SC.laco_sessao, daemon=True).start()
    while True:
        if not sincronizado:                     # 2026-12-22 (auditoria): sem rede na partida, descarta antes de atender
            offset, sincronizado = descartar_antigas()
            if not sincronizado:
                time.sleep(5)
                continue
        try:
            r = N.api("getUpdates", {"timeout": 50, **({"offset": offset} if offset else {})})
        except Exception as e:
            print(f"falha no Telegram: {e}")
            # leitura que expirou (rede lenta) reconecta na hora; os outros erros esperam um pouco
            time.sleep(1 if isinstance(e, TimeoutError) or "timed out" in str(e) else 5)
            continue
        for u in r.get("result", []):
            offset = u["update_id"] + 1
            RO.despachar(u)


# ------------------------------------------------------------ ⚡ respostas sem fila única


# 2026-10-30.1: trabalhos de segundo plano sem barra própria aparecem no 📈 Status enquanto rodam
for _nome, _rotulo in (("ler_plano_auto", "🧠 leitura do limite de uso do Claude"),
                       ("conferencia_leve", "🔄 verificação de movimentações"),
                       ("gerar_e_enviar_relatorio_diario", "📊 relatório diário")):
    for _mod in [sys.modules[__name__]] + [m for n, m in list(sys.modules.items()) if n.startswith("jasei.")]:
        if callable(vars(_mod).get(_nome)):          # a função pode morar num módulo de jasei/: embrulha no dono
            setattr(_mod, _nome, N.com_atividade(_rotulo, vars(_mod)[_nome]))

if __name__ == "__main__":
    main()
