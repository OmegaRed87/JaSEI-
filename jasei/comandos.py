"""jasei/comandos.py - parte do robô do Já SEI! separada do sei_bot.py.
O que ainda mora no sei_bot.py é chamado por B.nome; o de outros módulos, pelo alias deles."""
import functools
import hashlib
import sei_tokens
import sei_unidades
from sei_texto import so_digitos  # noqa: E402
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import jasei.antigravity as AG
import jasei.fila_pedidos as FP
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
import jasei.menu as MN  # noqa: E402,F401
import jasei.roteador as RO  # noqa: E402,F401


FILTROS_LONGOS = {}             # filtros que não cabem nos 64 bytes do botão


def codificar_filtro(filtro):
    if len(filtro.encode()) <= 44:
        return filtro
    chave = "#" + D.hashlib_curto(filtro)
    if chave not in FILTROS_LONGOS and len(FILTROS_LONGOS) >= 128:
        FILTROS_LONGOS.pop(next(iter(FILTROS_LONGOS)), None)
    FILTROS_LONGOS[chave] = filtro
    return chave


# 2026-11-26.10 (dono: botões da caixa bagunçados; proposta revisada com o Neon): a tela principal fica enxuta
# (páginas, filtro ativo, Filtros/Buscar/Atualizar, Painel/Mais/Início); os 13 filtros vão para um submenu na
# mesma mensagem (🎛️ Filtros), agrupados por assunto, 2 ou 3 por fileira, com emojis que não se repetem.
FILTROS_MENU = [   # (fileira de (filtro, rótulo do botão))
    [("@meus", "👤 Meus"), ("@sem_atribuicao", "❔ Sem atribuir")],
    [("@alta", "🔴 Alta"), ("@media", "🟡 Média"), ("@prazo", "📅 Prazo")],
    [("@externo", "⚖️ MP e Justiça"), ("@30dias", "⏳ +30 dias")],
    [("@novos", "🆕 Recém-chegados"), ("@nao_vis", "🆕 Não vistos")],
    [("@assinar", "✍️ A assinar"), ("@andamento", "📝 Andamento")],
    [("@sem_analise", "🧠 Sem análise"), ("@fora", "📤 Fora da área")],
]
ROTULO_FILTRO = {k: r for fileira in FILTROS_MENU for k, r in fileira}


def teclado_caixa(filtro, pagina, paginas, nao_visualizados=(), menu_filtros=False, processos=()):
    f = codificar_filtro(filtro)
    palavras = " ".join(t for t in filtro.split() if not t.startswith("@"))
    ativo = next((t for t in filtro.split() if t.startswith("@")), "")

    if menu_filtros:                             # submenu: escolher um filtro (tocar no ativo desliga)
        def rapido(chave, rotulo):
            novo = (f"{chave} {palavras}".strip() if chave != ativo else palavras)
            return {"text": ("✅ " + rotulo.split(" ", 1)[1]) if chave == ativo else rotulo,
                    "callback_data": f"cx:1:{codificar_filtro(novo)}"}
        linhas = [[rapido(k, r) for k, r in fileira] for fileira in FILTROS_MENU]
        # 2026-12-06.1 (dono): separa a ação de limpar da navegação.
        if filtro:
            linhas.append([N.b("✖️ Limpar filtro", "cx:1:")])
        linhas.append([N.b("◀️ Voltar à lista", f"cx:{pagina}:{f}"), N.b("🏠 Início", "aj:inicio")])
        return {"inline_keyboard": linhas}

    linhas = []
    abrir = [{"text": f"{icone} {nome}", "callback_data": f"pc:{so_digitos(n)}"} for n, icone, nome in processos]
    linhas += [abrir[i:i + 2] for i in range(0, len(abrir), 2)]   # 04/12/2026 (dono): botão com o nome abre o cartão
    vis = [{"text": f"🆕 Analisar {n.split('.')[-1].lstrip('0')}", "callback_data": f"nv:{so_digitos(n)}"} for n in nao_visualizados]
    linhas += [vis[i:i + 2] for i in range(0, len(vis), 2)]   # abre o processo em vermelho (registra o recebimento)
    if paginas > 1:
        linhas.append([{"text": "◀️ Primeira", "callback_data": f"cx:1:{f}"},
                       {"text": "◀️", "callback_data": f"cx:{max(1, pagina - 1)}:{f}"},
                       {"text": f"{pagina}/{paginas}", "callback_data": "noop"},
                       {"text": "▶️", "callback_data": f"cx:{min(paginas, pagina + 1)}:{f}"},
                       {"text": "▶️ Última", "callback_data": f"cx:{paginas}:{f}"}])
    if filtro:
        nome = ROTULO_FILTRO.get(ativo, "").split(" ", 1)[-1] if ativo else ""
        linhas.append([{"text": "✖️ Limpar: " + (nome or palavras or "filtro")[:12], "callback_data": "cx:1:"}])
    linhas.append([{"text": "📋 Filtros", "callback_data": f"cx:f{pagina}:{f}"},
                   {"text": "🔎 Buscar", "callback_data": "ask:buscar"},
                   {"text": "🔄", "callback_data": f"cx:{pagina}:{f}"}])
    linhas.append([{"text": "📋 Pendências", "callback_data": "go:painel"}, {"text": "📋 Mais", "callback_data": "aj:caixa"},
                   {"text": "🏠 Início", "callback_data": "aj:inicio"}])
    return {"inline_keyboard": linhas}


def laco_caixas():
    """Thread do robô (29/12/2026, dono): deixa a lista de cada caixa e o índice de busca prontos antes do toque.
    O índice é refeito noutro processo, com prioridade baixa: relê o texto dos processos e prenderia as respostas."""
    prontas, montada = {}, {}
    time.sleep(20)
    while True:
        for sigla in sei_unidades.perfis():
            if RT.ROTINA.get("em_curso") or N.reinicio_pedido():      # a leitura da noite muda tudo: prepara quando acabar
                break
            try:
                with sei_unidades.usar(sigla):
                    resumo = N.modulo_resumo()
                    ass = resumo._assinatura_caixa()
                    if not ass:
                        continue
                    if prontas.get(sigla) == ass:
                        if time.time() - montada[sigla] > 600:     # análise nova não muda o estado: relê antes de vencer
                            resumo.montar_caixa()
                            montada[sigla] = time.time()
                        continue
                    resumo.processos_na_caixa(rapido=True)
                    subprocess.run(["nice", "-n", "19", N.PY, "sei_busca.py", "--atualizar"], cwd=N.BASE, timeout=1800,
                                   env={**os.environ, "SEI_UNIDADE": sigla}, stdout=subprocess.DEVNULL, check=True)
                    resumo.montar_caixa()
                    prontas[sigla], montada[sigla] = ass, time.time()
            except Exception as e:
                print(f"(preparo da caixa {sigla}: {e})", flush=True)
        time.sleep(300)


def cmd_caixa(texto, msg_id=None, pagina=1, menu_filtros=False):
    """Caixa numa mensagem só: ◀️ ▶️ trocam a página e os filtros editam a mesma mensagem."""
    if US.sem_caixa(N.chat_atual()):
        N.enviar(US.MSG_SEM_CAIXA)
        return
    filtro = texto.split(maxsplit=1)[1] if len(texto.split()) > 1 else ""
    if msg_id and re.fullmatch(r"#[0-9a-f]{10}", filtro):
        return N.editar(msg_id, "Essa pesquisa expirou. Faça a busca de novo em /caixa.")
    filtro = " ".join(t for t in filtro.split() if t.lower() != "tudo")     # "tudo" = todas as páginas
    try:
        r = N.modulo_resumo().caixa_pagina(filtro, pagina, eu=US.quem_sou(N.chat_atual()),
                                               pode_ver=US.filtro_processos(N.chat_atual()))
    except Exception as e:
        N.enviar(f"❌ Não consegui montar a caixa. Tente de novo em instantes; se o erro continuar, avise o administrador. ({e})")
        return
    texto_msg = r["texto"]
    if US.multiunidade(N.chat_atual()):
        texto_msg = f"📍 <b>{sei_unidades.rotulo(sei_unidades.ativa())}</b>\n\n" + texto_msg
    if N.tarefa.ocupada():
        texto_msg = f"<i>{N.h_(N.msg_ocupado())}</i>\n\n" + texto_msg
    pode_nv = US.permitido(US.nivel_de(N.chat_atual()), botao="nv:")
    botoes = teclado_caixa(filtro, r["pagina"], r["paginas"], r.get("nao_visualizados", ()) if pode_nv else (),
                           menu_filtros=menu_filtros, processos=r.get("processos", ()))
    if msg_id:
        N.editar(msg_id, texto_msg, botoes=botoes)
    else:
        N.enviar(texto_msg, html=True, botoes=botoes)


def cmd_painel(msg_id=None):
    """🧭 Pendências da caixa em grupos; cada grupo abre a caixa já filtrada."""
    try:
        texto_msg, grupos = N.modulo_resumo().painel(eu=US.quem_sou(N.chat_atual()),
                                                          pode_ver=US.filtro_processos(N.chat_atual()))
    except Exception as e:
        N.enviar(f"❌ Não consegui montar o painel. Tente de novo em instantes; se o erro continuar, avise o administrador. ({e})")
        return
    bts = [N.b(f"{rot.split(' ', 1)[0]} {rot.split(' ', 1)[1]} ({n})", f"cx:1:{f}") for f, rot, n in grupos]
    teclado = [bts[i:i + 2] for i in range(0, len(bts), 2)] + [[N.b("📊 Gargalos", "go:gargalos"), N.b("📅 Reunião", "go:reuniao")],
                                                               [N.b("📥 Caixa", "go:caixa"), N.b("🏠 Início", "aj:inicio")]]
    teclado = _filtrar(teclado)
    if msg_id:
        N.editar(msg_id, texto_msg, botoes=teclado)
    else:
        N.enviar(texto_msg, html=True, botoes=teclado)


def cmd_auditoria(texto):
    """/auditoria <processo ou nome>: as últimas ações registradas que citam o termo."""
    termo = texto.split(maxsplit=1)[1].strip() if len(texto.split()) > 1 else ""
    if not termo:
        N.enviar("Mande o que procurar. Ex.: /auditoria 25.18.000003980-3 ou /auditoria Bruno")
        return
    digitos = re.sub(r"\D", "", termo)
    alvo = N.normalizar_txt(termo)
    achadas = []
    try:
        for linha in N.ARQ_ATIVIDADE.read_text(encoding="utf-8").splitlines():
            try:
                x = json.loads(linha)
            except ValueError:
                continue
            texto_x = f"{x.get('nome', '')} {x.get('acao', '')} {x.get('detalhe', '')}"
            if alvo in N.normalizar_txt(texto_x) or (len(digitos) >= 13 and digitos in re.sub(r"\D", "", texto_x)):
                achadas.append(x)
    except FileNotFoundError:
        pass
    if not achadas:
        N.enviar(f"Não há registro com “{termo}”. Confira a grafia ou tente outro termo.")
        return
    linhas = [f"📋 <b>Auditoria · {N.h_(termo)}</b> · {N.plural(len(achadas), 'registro')} (mostro os 25 mais recentes)"]
    for x in reversed(achadas[-25:]):
        linhas.append(f"• {x['t'][8:10]}/{x['t'][5:7]} {x['t'][11:16]} · {N.h_(x.get('nome', ''))} · {N.h_(x.get('acao', ''))}: "
                      f"{N.h_(str(x.get('detalhe', ''))[:120])}")
    for parte in N.modulo_resumo().partir("\n".join(linhas), 3800):
        N.enviar(parte, html=True)


def cmd_buscar(texto):
    consulta = texto.split(maxsplit=1)[1] if len(texto.split()) > 1 else ""
    m_doc = re.fullmatch(r"\s*(?:sei\s*(?:n[ºo°.]*)?\s*|doc(?:umento)?\s*)?(\d{6,9})\s*", consulta, re.I)
    if m_doc:                                    # número de documento: base local e, se não houver, o SEI
        SC.abrir_documento_sei(m_doc.group(1))
        return
    if N.numeros_do_texto(consulta) and not re.sub(r"[\d.\-/\s]", "", consulta):
        cmd_processo(f"/processo {consulta}")    # número de processo: cartão ou busca no SEI
        return
    if consulta:
        N.enviar("🔎 Buscando… A primeira busca depois de uma leitura grande do SEI pode levar alguns segundos.")
    try:
        chat = N.chat_atual()
        msgs = N.modulo_resumo().busca_mensagens(consulta, pode_ver=US.filtro_processos(chat))
    except Exception as e:
        msgs = ["⚠️ Não consegui fazer a busca. Tente de novo em alguns minutos. "
                "Se o problema continuar, avise o administrador." + detalhe_erro(str(e)[:500])]
    for m in msgs:
        N.enviar(m, html=True)
        time.sleep(0.4)


def cmd_palavras(texto):
    resto = texto.split(maxsplit=1)[1].strip() if len(texto.split()) > 1 else ""
    try:
        import importlib, sei_busca
        N._recarregar(sei_busca)
        if resto.startswith("+"):
            ok = sei_busca.adicionar_termo(resto[1:])
            N.enviar("✅ Termo acrescentado. Os processos são marcados de novo na próxima busca ou planilha."
                   if ok else "Esse termo já está na lista ou veio vazio.")
        elif resto.startswith("-"):
            ok = sei_busca.remover_termo(resto[1:])
            N.enviar("✖️ Termo retirado da lista." if ok else "Não achei esse termo na lista. Mande /palavras para ver a lista.")
        N.enviar(N.modulo_resumo().palavras_mensagem(), html=True)
    except Exception as e:
        N.enviar(f"❌ Não consegui alterar a lista. Tente de novo; se o erro continuar, avise o administrador. ({e})")


def _filtrar(teclado):
    nivel = US.nivel_de(N.chat_atual())
    linhas = [[x for x in linha if US.permitido(nivel, botao=x["callback_data"])] for linha in teclado]
    return {"inline_keyboard": [l for l in linhas if l]}


def botoes_processo(digitos, tem_analise, desenhos=0, profundidade="", tem_revisao=False, pede_arquivo=False):
    """Botões principais do cartão. A ação de análise depende do que já foi feito:
    sem análise → 🧠 Analisar · análise comum → 🔬 Análise profunda · profunda → 🔬 Refazer profunda.
    (Com movimentação nova, a análise é atualizada sozinha.) O resto fica em ▶️ Mais ações."""
    if not tem_analise:
        analise = N.b("🧠 Analisar o processo", f"anl:{digitos}")
    elif profundidade == "minuciosa":
        analise = N.b("🔬 Refazer análise", f"am:{digitos}")
    else:
        analise = N.b("🔬 Análise detalhada", f"am:{digitos}")
    # 2026-11-14.2 (cartão em 2 colunas, 3–4 linhas): ler · analisar · produzir · mais. 📐 Desenhos fica no filtro da aba
    # 📎 Documentos; 📐 Relatório técnico foi para Mais ações e ✍️ Resposta automática para 📝 Produzir documento;
    # 📥 Caixa sempre no fim (🏠 Início completa a linha quando sobra um botão).
    # 2026-12-06.6 (dono): Prazo no cartão, Completo em Mais ações.
    botoes = [N.b("📎 Documentos", f"docs:{digitos}"), N.b("📅 Prazo", f"pz:{digitos}"), analise]
    botoes += [N.b("🔄 Atualizar do SEI", f"var:{digitos}"), N.b("📝 Produzir documento", f"px:{digitos}"),
               N.b("💬 Pensar junto", f"pj:{digitos}")]
    botoes.append(N.b("🕰️ História do caso", f"hc:{digitos}:{sei_unidades.ativa()}"))
    if pede_arquivo:
        botoes.append(N.b("📎 Mandar o arquivo", f"ha:{digitos}:{sei_unidades.ativa()}"))
    if tem_analise:                                    # 29/12/2026 (dono): só o administrador vê
        if US.nivel_de(N.chat_atual()) == "admin":
            botoes.append(N.b("✍️ Responder", f"rg:{digitos}:{sei_unidades.ativa()}"))
        botoes.append(N.b("❌ Está errado", f"er:{digitos}:{sei_unidades.ativa()}"))
    mid = minuta_com_justificativas(digitos)           # 2026-11-12.6: o material do analista, direto do cartão
    if mid:
        botoes.append(N.b("⚖️ Justificativas", f"mf:{mid}"))
    # 2026-12-06.3 (dono): acompanhamento é indicado no texto do cartão.
    if len(botoes_mais_acoes(digitos, tem_analise, profundidade, tem_revisao)["inline_keyboard"]) > 1:
        botoes.append(N.b("▶️ Mais ações", f"pm:{digitos}"))           # só aparece se houver ação permitida lá dentro
    # 2026-12-06.5 (dono): usa o montador com a navegação em linha própria.
    rodape = [N.b("📥 Caixa", "go:caixa"), N.b("🏠 Início", "aj:inicio")]
    return {"inline_keyboard": MN.montar_teclado(botoes, rodape=rodape)}


def minuta_com_justificativas(digitos):
    """Id da minuta mais nova do processo que tem ⚖️ justificativas (material só do analista), ou "". 2026-11-13: se a
    análise aprofundada é mais nova e tem justificativas, "a<dígitos>" (as justificativas vêm do analise.json)."""
    try:
        minutas = sorted(RD.pasta_minutas().glob(f"{digitos}_*.json"), key=lambda p: int(p.stem.split("_")[1]), reverse=True)
    except Exception:
        minutas = []
    mid = next((p.stem for p in minutas if (RD.ler_minuta(p.stem) or {}).get("justificativas")), "")
    try:
        arq = AN.pasta_do_processo(N.modulo_resumo().formatar_numero(digitos)) / "analise.json"
        if json.loads(arq.read_text(encoding="utf-8")).get("justificativas") and (
                not mid or arq.stat().st_mtime > RD.caminho_minuta(mid).stat().st_mtime):
            return f"a{so_digitos(digitos)}"
    except Exception:
        pass
    return mid


def justificativas_da_analise(digitos):
    """Justificativas gravadas pela análise aprofundada, no formato que arquivo_justificativas lê."""
    numero = N.modulo_resumo().formatar_numero(digitos)
    try:
        a = json.loads((AN.pasta_do_processo(numero) / "analise.json").read_text(encoding="utf-8"))
    except Exception:
        return None
    if not a.get("justificativas"):
        return None
    return {"id": f"analise_{so_digitos(digitos)}", "numero": numero, "tipo": "Análise detalhada",
            "justificativas": a["justificativas"], "alertas": []}


def tem_conferencia(digitos):
    try:
        pasta = AN.pasta_do_processo(N.modulo_resumo().formatar_numero(digitos))
        return isinstance(json.loads((pasta / "analise.json").read_text(encoding="utf-8")).get("conferencia_tecnica"), dict)
    except Exception:
        return False


def avisar_pranchas(numero):
    """2026-11-13: depois da análise aprofundada, avisa o que ficou incompleto: prancha sem linha de conferência,
    dados de cálculo não gravados, contagem da sugestão de resposta diferente da conferência técnica."""
    try:
        conf, pasta = modulo_conferencia(), AN.pasta_do_processo(N.modulo_resumo().formatar_numero(so_digitos(numero)))
        if conf.alinhar_contagem(pasta):             # contagem da sugestão = a da conferência técnica
            print(f"(contagem da sugestão de resposta de {numero} alinhada à conferência técnica)")
        avisos = conf.lacunas(pasta)
        if justificativas_da_analise(numero):        # 2026-11-13: o material do analista sai junto com a análise
            RD.enviar_justificativas(f"a{so_digitos(numero)}")
    except Exception as e:
        print(f"(lacunas de {numero}: {e})")
        return
    if avisos:
        import html as _html
        N.enviar(f"⚠️ <b>Conferir nesta análise detalhada</b>\n\n{N.identificacao_processo(numero)}\n\n"
               + "\n".join(f"• {_html.escape(x, quote=False)}." for x in avisos), html=True)


def modulo_conferencia():
    import importlib, sei_normas, sei_relatorio, sei_relatorio_conferencia
    N._recarregar(sei_normas)
    N._recarregar(sei_relatorio)
    return N._recarregar(sei_relatorio_conferencia)


def enviar_relatorio_conferencia(numero, avisar_sem=True, aviso=None):
    """📐 PDF da conferência técnica (sei_relatorio_conferencia.py): resumo primeiro, depois cada item cruzado com o
    dispositivo da norma (texto tirado de normas/). Vai para quem pediu. avisar_sem=False: calado se não houver
    conferência (análise profunda de processo que não é empreendimento)."""
    numero = N.modulo_resumo().formatar_numero(so_digitos(numero))
    def informar(texto):
        if aviso:
            N.editar(aviso, texto)
        else:
            N.enviar(texto, html=True)

    if not tem_conferencia(numero):
        if avisar_sem:
            informar(f"📐 <b>Conferência técnica</b>\n\n{N.identificacao_processo(numero)}\n\n"
                     "A conferência técnica é feita na análise detalhada de projetos de empreendimento.\n"
                     "Toque em 🔬 Análise detalhada no cartão.")
        return False
    try:
        caminho, erro, r = modulo_conferencia().gerar(numero)
    except Exception as e:
        caminho, erro, r = None, repr(e)[:300], {}
    N.evento("relatorio_conferencia", processo=numero, ok=bool(caminho), erro=(erro or "")[:200])
    pronto = "✅ Conferência técnica pronta. O PDF está abaixo."
    if caminho:
        legenda = (f"📐 <b>Conferência técnica</b>\n\n{N.identificacao_processo(numero)}\n\n"
                   f"✅ {r['ok']} conferem\n❌ {r['nc']} não conferem\n⚠️ {r['at']} pedem atenção\n"
                   f"❔ {r['nv']} sem dados para verificar")
        if R.enviar_pdf(N.chat_atual(), caminho, legenda):
            if aviso:
                N.editar(aviso, pronto)
            return True
    informar(f"⚠️ <b>Relatório técnico indisponível</b>\n\n{N.identificacao_processo(numero)}\n\n"
             "Tente gerar o PDF de novo pelo cartão do processo.\nSe o problema continuar, avise o administrador.")
    return False


def botoes_mais_acoes(digitos, tem_analise, profundidade="", tem_revisao=False):
    """2026-11-14.2: em 2 colunas, agrupado por assunto (análise · prazos e envio · GERCON · acompanhar); ◀️ Voltar
    fecha a última linha."""
    # 2026-12-06.1 (dono): escolha de IA em Mais ações e orçamento agrupado.
    # 2026-12-06.3 (dono): rótulos dos seletores sem reticências.
    bt = [N.b("🔬 Escolher IA", f"aq:{digitos}"), N.b("✨ Detalhada com Opus", f"ao:{digitos}")]
    if tem_analise and profundidade != "minuciosa":
        bt.append(N.b("🧠 Reanálise padrão", f"anl:{digitos}"))
    if tem_analise:
        bt.append(N.b("✏️ Corrigir análise", f"ca:{digitos}"))
        bt.append(N.b("🧮 Conferir cálculos", f"cc:{digitos}"))
        if tem_conferencia(digitos):                   # 📐 empreendimento com conferência técnica (análise profunda)
            bt.append(N.b("📐 Relatório técnico", f"ctr:{digitos}"))
    bt.append(N.b("🔎 Ver a revisão" if tem_revisao else "🔎 Revisão processual",
                f"rr:{digitos}" if tem_revisao else f"rv:{digitos}"))
    # 2026-12-06.6 (dono): Completo substitui Prazo neste menu.
    bt += [N.b("📋 Etapa e responsável", f"gs:{digitos}"), N.b("📋 Completo", f"full:{digitos}"),
           N.b("📤 Preparar envio", f"pe:{digitos}")]
    if US.tem_ferramenta("licitacao"):              # fase 3: instrução de licitação
        bt.append(N.b("⚖️ Pré-parecer", f"lq:{digitos}"))
    bt.append(N.b("📐 Conferir medição", f"mdc:{digitos}"))   # só aparece na caixa com a ferramenta "medicao"
    if botoes_orcamento(digitos):
        bt.append(N.b("💰 Orçamento", f"op:menu:{digitos}"))
    if US.nivel_de(N.chat_atual()) == "admin":
        if R.acompanhado(digitos):
            bt += [N.b("🏷️ Marcador", f"ask:marcar:{digitos}"), N.b("📌 Parar de acompanhar", f"ac:rm:{digitos}")]
        else:
            bt.append(N.b("📌 Acompanhar", f"ac:add:{digitos}"))
    # 2026-12-06.5 (dono): usa o mesmo filtro e arranjo do cartão.
    rodape = [N.b("◀️ Voltar ao cartão", f"pv:{digitos}"), N.b("🏠 Início", "aj:inicio")]
    return {"inline_keyboard": MN.montar_teclado(bt, rodape=rodape)}


def botoes_orcamento(digitos):
    nivel = US.nivel_de(N.chat_atual())
    botoes = [N.b("🏗️ Orçar projeto", f"op:ini:{digitos}"), N.b("🛣️ Orçar recapeamento", "op:rec"),
              N.b("💲 Preços de projetos", "op:prc"), N.b("🧩 Abrir composição", "op:cmp")]
    return [x for x in botoes if US.permitido(nivel, botao=x["callback_data"])]


def teclado_orcamento(digitos):
    botoes = botoes_orcamento(digitos)
    linhas = [botoes[i:i + 2] for i in range(0, len(botoes), 2)]
    linhas.append([N.b("◀️ Mais ações", f"pm:{digitos}"), N.b("🏠 Início", "aj:inicio")])
    return {"inline_keyboard": linhas}


def trocar_botoes(msg_id, botoes):
    """Troca só os botões de uma mensagem (o texto do cartão fica)."""
    try:
        N.api("editMessageReplyMarkup", {"chat_id": N.chat_atual(), "message_id": msg_id,
                                       "reply_markup": json.dumps(botoes)}, timeout=20)
    except Exception as e:
        print(f"(não consegui trocar os botões: {e})")


def menu_do_cartao(digitos, msg_id, mais):
    if not US.pode_ver_processo(N.chat_atual(), digitos):
        N.enviar(US.NEGADO_RESTRITO)
        return
    try:
        c = N.modulo_resumo().cartao_processo(digitos)
    except Exception:
        return
    if mais:
        trocar_botoes(msg_id, botoes_mais_acoes(c["digitos"], c["tem_analise"], c.get("profundidade", ""),
                                                c.get("tem_revisao", False)))
    else:
        trocar_botoes(msg_id, botoes_processo(c["digitos"], c["tem_analise"], c.get("desenhos", 0),
                                              c.get("profundidade", ""), c.get("tem_revisao", False), c.get("pede_arquivo", False)))


def enviar_cartao(numero, aviso="", buscar_no_sei=True, *, cancelar=None):
    """Cartão curto do processo, com botões para as ações mais comuns. Processo fora da base local:
    procura no SEI (Pesquisa Rápida e varredura), se a pessoa puder."""
    def enviar(*args, **kwargs):
        if cancelar is None or not cancelar():
            N.enviar(*args, **kwargs)

    if not US.pode_ver_processo(N.chat_atual(), numero):
        enviar(US.NEGADO_RESTRITO)
        return
    if aviso:
        enviar(aviso)
    try:
        chat = N.chat_atual()
        opcoes = ({} if chat == N.CHAT_ID else
                  {"pode_ver": lambda n: US.pode_ver_processo(chat, n), "mostrar_modelo": False})
        c = N.modulo_resumo().cartao_processo(numero, **opcoes)
        # 2026-12-06.3 (dono): mantém a indicação de acompanhamento ao remontar o cartão.
        acompanhado = c["achou"] and US.nivel_de(chat) == "admin" and R.acompanhado(c["digitos"])
        selo = "\n📌 Acompanhado" if acompanhado else ""
        if c["achou"] and US.nivel_de(chat) == "admin":
            selo += RD.MG.linha_sem_resposta(c["digitos"])
        for _ in range(3):                  # o envio acrescenta o assunto aos números citados: se passar, o cartão
            sobra = len(N.com_assunto(c["texto"] + selo, True)) - 3800          # é remontado menor (numa mensagem só)
            if sobra <= 0:
                break
            c = N.modulo_resumo().cartao_processo(numero, limite=len(c["texto"]) - sobra - 100, **opcoes)
    except Exception as e:
        enviar(f"❌ Não consegui montar o cartão de {numero}. Tente de novo; se o erro continuar, avise o administrador. ({e})")
        return
    if not c["achou"] and US.multiunidade(N.chat_atual()):    # está em outra caixa da pessoa?
        for s in US.unidades_do_chat(N.chat_atual()):
            if s == sei_unidades.ativa():
                continue
            with sei_unidades.usar(s):
                if N.modulo_resumo().achar_pasta(numero):
                    enviar(f"{sei_unidades.rotulo(s)}\n\nEste processo está na caixa <b>{s}</b>.\n"
                           "Troque de caixa para abrir o processo.",
                           html=True, botoes={"inline_keyboard": [[N.b(f"Abrir em {s}", f"tc:{s}:{c['digitos']}"),
                                                                   N.b("🏠 Início", "aj:inicio")]]})
                    return
    if not c["achou"] and buscar_no_sei and US.permitido(US.nivel_de(N.chat_atual()), botao="ps:"):
        num = N.modulo_resumo().formatar_numero(numero)
        enviar(f"🔎 Ainda não li o processo <b>{num}</b>. Vou procurá-lo no SEI.", html=True)
        SC.procurar_no_sei(num)
        return
    if c["achou"]:
        botoes = botoes_processo(c["digitos"], c["tem_analise"], c.get("desenhos", 0), c.get("profundidade", ""),
                                 c.get("tem_revisao", False), c.get("pede_arquivo", False))
        if c.get("nao_visualizado") and US.permitido(US.nivel_de(N.chat_atual()), botao="nv:"):
            botoes["inline_keyboard"].insert(0, [N.b("🆕 Abrir e analisar", f"nv:{c['digitos']}")])
    else:                                     # não coletado ou não é da GEREST: oferecer procurar no SEI
        botoes = {"inline_keyboard": [[x for x in (N.b("🔎 Procurar no SEI", f"ps:{c['digitos']}"),
                                                   N.b("🏠 Início", "aj:inicio"))
                                       if US.permitido(US.nivel_de(N.chat_atual()), botao=x["callback_data"])]]}
    enviar(c["texto"] + selo, html=True, botoes=botoes)


enviar_resumo = enviar_cartao


def enviar_completo(numero):
    if not US.pode_ver_processo(N.chat_atual(), numero):
        N.enviar(US.NEGADO_RESTRITO)
        return
    try:
        msgs = N.modulo_resumo().resumo_mensagens(numero)
    except Exception as e:
        msgs = [f"❌ Não consegui montar o resumo de {numero}. Tente de novo; se o erro continuar, avise o administrador. ({e})"]
    d = so_digitos(numero)
    try:
        n_normas = N.modulo_resumo().quantas_normas(numero)
    except Exception:
        n_normas = 0
    for i, m in enumerate(msgs):
        fim = i == len(msgs) - 1
        teclado = ([[N.b(f"⚖️ Normas citadas ({n_normas})", f"nc:{d}")]] if n_normas else []) + \
                  [[N.b("📎 Documentos", f"dc:{d}:1:")],
                   [N.b("◀️ Cartão", f"pc:{d}"), N.b("📥 Caixa", "go:caixa"), N.b("🏠 Início", "aj:inicio")]]
        N.enviar(m, html=True, botoes={"inline_keyboard": teclado} if fim else None)
        time.sleep(0.4)


def enviar_normas(numero):
    """Botão 📚 do Completo: as normas citadas por extenso, com o texto dos artigos."""
    try:
        msgs = N.modulo_resumo().normas_mensagens(numero)
    except Exception as e:
        msgs = [f"❌ Não consegui montar as normas. Tente de novo; se o erro continuar, avise o administrador. ({e})"]
    if not msgs:
        N.enviar("⚖️ A análise deste processo não cita nenhuma norma que eu reconheça na biblioteca.")
        return
    d = so_digitos(numero)
    for i, m in enumerate(msgs):
        fim = i == len(msgs) - 1
        N.enviar(m, html=True, botoes={"inline_keyboard": [[N.b("🗂️ Cartão", f"pc:{d}"), N.b("🏠 Início", "aj:inicio")]]}
               if fim else None)
        time.sleep(0.4)


def pasta_mais_recente():
    pastas = sorted(p for p in (sei_unidades.raiz() / "caixa").iterdir() if p.is_dir()) if (sei_unidades.raiz() / "caixa").exists() else []
    return pastas[-1] if pastas else None


def gerar_planilha_silenciosa():
    return subprocess.run([N.PY, "sei_planilha.py"], cwd=N.BASE, env=N.env_unidade(),
                          capture_output=True, text=True, timeout=600).returncode


def detalhe_erro(texto, *, chat=None):
    # 2026-12-06.4 (dono): verifica o destinatário quando o diagnóstico vai direto ao administrador.
    destino = N.chat_atual() if chat is None else chat
    return f"\n<code>{N.h_(texto)}</code>" if texto and US.nivel_de(destino) == "admin" else ""


def ultima_leitura_caixa():
    """Quando o robô leu a lista da caixa no SEI pela última vez (varredura, conferência do dia ou rotina)."""
    horas = []
    for nome in ("_ordem_caixa.json", "_ordem_conferida.json"):
        try:
            horas.append(datetime.fromisoformat(json.loads((sei_unidades.raiz() / "estado" / nome).read_text(encoding="utf-8"))["em"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return max(horas, default=None)


def quando_texto(momento, agora=None):
    agora = agora or datetime.now()
    dias = (agora.date() - momento.date()).days
    dia = {0: "hoje", 1: "ontem"}.get(dias, f"{momento:%d/%m}")
    return f"{dia} às {momento:%H:%M}"


def perguntar_planilha():
    """11/12/2026 (dono): antes de gerar, diz de quando são os dados e oferece atualizar a caixa primeiro."""
    sigla, quando = sei_unidades.ativa(), ultima_leitura_caixa()
    leitura = quando_texto(quando) if quando else "sem registro"
    N.enviar(f"📊 <b>Planilha da caixa {sigla}</b>\n\n"
             f"🕒 Última leitura da caixa no SEI: <b>{leitura}</b>.\n"
             "O responsável, o marcador e quem está na caixa são dessa leitura. Pedido, prioridade e prazo vêm da "
             "análise mais recente de cada processo.\n\n"
             "Posso mandar agora com esses dados ou fazer antes uma varredura rápida da caixa no SEI. A varredura "
             "relê só o que mudou e pode levar de alguns minutos a cerca de meia hora, conforme o quanto a caixa "
             "mudou e a fila do robô.",
             html=True, botoes={"inline_keyboard": [[N.b("📊 Mandar com esses dados", "go:planilha_ja")],
                                                   [N.b("🔄 Atualizar a caixa antes", "go:planilha_atualizar")]]})


def gerar_e_enviar_demandas():
    """14/12/2026 (dono): planilha de uma aba com as demandas de cada servidor (gerência e diretoria da caixa)."""
    import sei_planilha

    chat, sigla = N.chat_atual(), sei_unidades.ativa()
    if not US.pode_ver_demandas(chat, sigla):
        US.avisar_bloqueio("dsv:planilha")
        return
    quando = ultima_leitura_caixa()
    with tempfile.TemporaryDirectory(prefix="jasei-demandas-") as pasta:
        diretorio = Path(pasta)
        try:
            filtro = US.filtro_exportacao(chat)
            ok = sei_planilha.main(pode_ver=filtro, diretorio=diretorio, argv=[], demandas=True) == 0
        except Exception as e:
            ok = False
            print(f"planilha de demandas: {e}")
        planilha = next(diretorio.glob("Demandas por servidor *.xlsx"), None)
        if not ok or planilha is None:
            N.enviar("⚠️ Não consegui gerar a planilha de demandas por servidor. Tente de novo em alguns minutos.")
            return
        try:
            autorizado = US.pode_ver_demandas(chat, sigla) and (
                chat == N.CHAT_ID or filtro.visiveis <= US.filtro_exportacao(chat).visiveis)
        except (OSError, ValueError):
            autorizado = False
        if not autorizado:
            return N.enviar("🔒 Seu acesso aos dados da caixa mudou durante a geração. Solicite a planilha novamente.")
        N.enviar_arquivo(planilha, f"👥 Demandas por servidor · caixa {sigla} · atribuições da leitura de "
                                   f"{quando_texto(quando) if quando else 'data desconhecida'}")


def gerar_e_enviar_planilha(legenda_extra=""):
    import sei_planilha

    chat = N.chat_atual()
    if chat != N.CHAT_ID:
        if sei_unidades.ativa() not in US.unidades_do_chat(chat):
            US.avisar_bloqueio()
            return
        with tempfile.TemporaryDirectory(prefix="jasei-planilha-") as pasta:
            diretorio = Path(pasta)
            try:
                filtro = US.filtro_exportacao(chat)
                if sei_planilha.main(pode_ver=filtro, diretorio=diretorio, argv=[]) != 0:
                    N.enviar("⚠️ Não consegui gerar a planilha da caixa. Tente de novo em alguns minutos.")
                    return
                atual = US.filtro_exportacao(chat)
            except OSError:
                N.enviar("⚠️ Não consegui preparar a planilha agora. Tente de novo em instantes.")
                return
            if (sei_unidades.ativa() in US.unidades_do_chat(chat)
                    and filtro.visiveis <= atual.visiveis):
                # 2026-12-05.11 (dono): trata a geração sem arquivo de saída.
                planilha = sei_planilha.localizar_planilha(diretorio, sei_unidades.ativa())
                if planilha is None:
                    N.enviar("⚠️ Não consegui gerar a planilha da caixa. Tente de novo em alguns minutos.")
                    return
                N.enviar_arquivo(planilha, f"📊 Planilha da caixa {sei_unidades.ativa()} · dados do seu acesso")
            else:
                N.enviar("🔒 Seu acesso aos dados da caixa mudou durante a geração. Solicite a planilha novamente.")
        return
    # 2026-12-05.11 (dono): interrompe a geração depois de 10 minutos.
    try:
        r = subprocess.run([N.PY, "sei_planilha.py"], cwd=N.BASE, env=N.env_unidade(),
                           capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        N.enviar("⚠️ A planilha demorou demais e foi interrompida. Tente de novo mais tarde.")
        return
    saida = (r.stdout + r.stderr).strip()
    pasta = pasta_mais_recente()
    planilha = sei_planilha.localizar_planilha(pasta, sei_unidades.ativa())
    if r.returncode != 0 or not planilha:
        N.enviar("⚠️ Não consegui gerar a planilha. Tente de novo em alguns minutos. Se o problema continuar, avise o administrador."
                 + detalhe_erro(saida[-500:]), html=True)
        return
    resumo = " ".join(l.strip() for l in saida.splitlines() if "processo" in l)
    m = re.search(r"(\d+) processo\(s\) na unidade, (\d+) sa\w+, (\d+) ainda sem an\w+(?:, (\d+) não vis)?", resumo)
    if m:
        resumo = (f"📥 {m[1]} na {sei_unidades.ativa()} · {m[2]} saíram" + (f" · {m[3]} sem análise" if m[3] != "0" else "")
                  + (f" · {N.plural(int(m[4]), 'não visualizado')}" if m[4] else ""))
    N.enviar_arquivo(planilha, f"📊 Planilha da caixa {sei_unidades.ativa()} · {datetime.now():%d/%m %H:%M}\n{resumo}\n{legenda_extra}".strip())


ENTRAR_E_REPETIR_MIN = 30          # entrar no SEI sozinho e repetir a varredura: no máximo uma vez nesse intervalo
ENTROU_E_REPETIU = {"em": 0.0}     # time.time() da última vez


MSG_LISTA_INCOMPLETA = ("A lista da caixa veio do SEI bem menor que a da última leitura. Parei sem marcar nenhum "
                        "processo como saída, porque isso costuma ser leitura pela metade.")
_AVISOU_LISTA = {}                               # unidade -> hora do último aviso (um a cada 6 h)


def lista_incompleta(ultimas, sigla=None):
    """O sei_caixa parou com "LISTA INCOMPLETA:" (lista bem menor que a anterior)? Avisa o administrador, com o que
    fazer se a caixa diminuiu de verdade. Devolve True se foi esse o motivo."""
    if not any("LISTA INCOMPLETA:" in (l or "") for l in ultimas or []):
        return False
    sigla = sigla or sei_unidades.ativa()
    if time.time() - _AVISOU_LISTA.get(sigla, 0) > 6 * 3600:
        _AVISOU_LISTA[sigla] = time.time()
        N.evento("erro", onde="lista da caixa incompleta", unidade=sigla)
        motivo = next(l for l in ultimas if "LISTA INCOMPLETA:" in (l or "")).split("LISTA INCOMPLETA:", 1)[1]
        motivo = motivo.split(". Varredura", 1)[0].strip()
        N.enviar(f"⚠️ <b>Lista da caixa {sigla} incompleta</b>\n{MSG_LISTA_INCOMPLETA}\n"
               + (f"Motivo: {N.h_(motivo[:200])}.\n" if motivo else "") + "Tento de novo na próxima "
               "verificação. Se a caixa diminuiu mesmo (muitos processos redistribuídos de uma vez), confira no SEI e "
               "mande <code>/varrer aceitar</code> com essa caixa escolhida.", html=True, chat=N.CHAT_ID)
    return True


@FP.pesado("atualização do SEI", processo=lambda texto: texto, comando="/varrer")
def cmd_varrer(texto):
    numeros = N.numeros_do_texto(texto)
    palavras_extra = [w for w in texto.split()[1:]
                      if not re.fullmatch(r"complet[ao]|tud[oa]|todos|r[aá]pid[ao]|sem|limite|aceitar|visualizar", w, re.I)]
    aceitar_menor = bool(re.search(r"\baceitar\b", texto, re.I))     # redistribuição real: aceita a lista menor
    sem_limite = bool(re.search(r"sem\s*limite", texto, re.I))
    visualizar = bool(re.search(r"\bvisualizar\b", texto, re.I))   # 👁️ da caixa: abre mesmo em vermelho
    if palavras_extra and not numeros:
        N.enviar("Não reconheci o número do processo. Use, por exemplo, /varrer 25.18.000003980-3 "
               "ou /varrer 25180000039803 (14 dígitos).")
        return
    unico = len(numeros) == 1
    completa = bool(re.search(r"\bcomplet", texto, re.I)) and not numeros
    todos = completa and bool(re.search(r"\btodos\b", texto, re.I))   # 2026-11-26.13: só o botão abre todos
    alvo = f"do processo {numeros[0]}" if unico else (f"de {len(numeros)} processos" if numeros else
                                                      ("completa da caixa" if completa else "da caixa"))
    painel = N.Painel(f"Atualização do processo {numeros[0]}" if unico else f"Atualização de {len(numeros)} processos" if numeros
                    else "Varredura completa da caixa" if completa else "Atualização da caixa", "🔄")
    painel.atualizar(0.0, etapa="Abrindo o navegador do SEI…", forcar=True)
    estado_var = {"saidas": 0, "saidas_feitas": 0}

    def ao_ler(linha):
        if unico and N.chat_atual() != N.CHAT_ID:
            return  # detalhes da coleta só depois da checagem pós-leitura
        m = re.match(r"\[(\d+)/(\d+)\]\s+(\S+)", linha)
        if linha.startswith("Unidade:"):
            painel.atualizar(0.0, etapa="📋 Lendo a lista da caixa…")
        elif re.match(r"\d+ processo\(s\) para coletar", linha):
            painel.atualizar(0.0, etapa=f"📥 {N.plural(int(linha.split()[0]), 'processo')} para conferir", forcar=True)
        elif m:
            i, n = int(m.group(1)), int(m.group(2))
            peso = 0.95 if not unico else 1.0
            painel.atualizar(peso * (i - 1) / n, etapa=f"📥 Processo {i} de {n}", detalhe=m.group(3))
        elif "saíram da caixa" in linha:
            estado_var["saidas"] = int(re.match(r"\s*(\d+)", linha).group(1))
            painel.atualizar(0.95, etapa=f"📤 Conferindo para onde foram {N.plural(estado_var['saidas'], 'processo')} que saíram", forcar=True)
        elif estado_var["saidas"] and re.match(r"\s{2}(\(nova tentativa\) )?\d{2}\.\d{1,2}\.\d{9}-\d$", linha):
            estado_var["saidas_feitas"] += 1
            f = estado_var["saidas_feitas"] / max(estado_var["saidas"], 1)
            painel.atualizar(0.95 + 0.05 * f, detalhe=linha.strip())
        elif linha.startswith("Varredura rápida"):
            painel.atualizar(detalhe="atualização: processos sem andamento conferidos há pouco não são reabertos")
        elif linha.startswith("Coleta concluída"):
            painel.atualizar(1.0, etapa="Gravando o que foi lido…", detalhe="", forcar=True)
        elif linha.startswith("      erro:") or linha.startswith("      lendo o documento da saída"):
            painel.atualizar(detalhe=linha.strip()[:90])

    def seguir_com_a_analise():
        """Rotina da noite: a varredura falhou e não vai ser repetida; a análise segue com o que foi coletado e, ao
        terminar, chama o rotina_continuar. Só nos pontos do `fim` em que nenhuma outra continuação foi disparada:
        duas ao mesmo tempo usam a mesma `tarefa` e uma zera o processo da outra (11/11/2026: a rotina acabou sem
        as análises aprofundadas, com "'NoneType' object has no attribute 'communicate'")."""
        if (RT.ROTINA["em_curso"] and not RT.ROTINA.get("analisando_caixas")) and not unico:
            N.em_thread(RT.depois_da_tarefa, AN.analisar_caixa_em_lotes)

    def pode_entrar_e_repetir():
        """Entrar no SEI e repetir a varredura: uma vez a cada ENTRAR_E_REPETIR_MIN. Cada repetição é um /varrer novo,
        então a marca fica fora dele; sem ela, um SEI que aceita o login e derruba a varredura repetiria sem fim."""
        return (N.ENTRAR_SOZINHO and SC.tem_credencial() and time.time() - ENTROU_E_REPETIU["em"] > ENTRAR_E_REPETIR_MIN * 60)

    def fim(codigo, ultimas):
        if codigo != 0 and lista_incompleta(ultimas):      # repetir daria no mesmo: avisa e segue com o que há
            painel.concluir(MSG_LISTA_INCOMPLETA + ("" if N.chat_atual() == N.CHAT_ID else " O administrador foi avisado."),
                            "⚠️")
            seguir_com_a_analise()
            return
        if ((RT.ROTINA["em_curso"] and not RT.ROTINA.get("analisando_caixas")) and not unico and codigo not in (0, 6) and not N.tarefa.parar
                and not RT.ROTINA.get("varredura_repetida") and AN.dentro_da_rotina(margem_min=120)):
            RT.ROTINA["varredura_repetida"] = True       # caiu no meio (rede, navegador): mais uma vez, reaproveitando
            N.evento("rotina", etapa="varredura_de_novo", codigo=codigo)
            painel.concluir(f"A varredura parou no meio (código {codigo}). Tento de novo em 5 min e aproveito o que já "
                            "foi conferido.", "🔄")

            def de_novo():
                time.sleep(300)
                RT.depois_da_tarefa(cmd_varrer, "/varrer sem limite")
            N.em_thread(de_novo)
            return
        if (RT.ROTINA["em_curso"] and not RT.ROTINA.get("analisando_caixas")) and codigo == 6 and not unico:
            painel.concluir(N.MSG_NAVEGADOR_OCUPADO + " A rotina da noite espera e continua depois.", "⏳")
            N.em_thread(RT.depois_da_tarefa, RT.varrer_na_rotina)
            return
        if codigo == 6:
            painel.concluir(N.MSG_NAVEGADOR_OCUPADO + " Peça de novo em alguns minutos.", "⏳")
            return
        if codigo == 8:
            painel.concluir(SC.explicar_coleta(codigo, ultimas)[0], "⚠️")
            return
        if codigo in (3, 4):
            texto_erro, _ = SC.explicar_coleta(codigo, ultimas)
            if codigo == 3 and pode_entrar_e_repetir():
                painel.concluir(texto_erro + " Vou entrar no SEI e começar de novo.", "🔑")
                with N.tarefa.trava:
                    N.tarefa.proc = None
                if SC.entrar_no_sei(avisar=False, vaga_reservada=True):
                    ENTROU_E_REPETIU["em"] = time.time()
                    N.em_thread(RT.depois_da_tarefa, cmd_varrer, texto)
                    return
            painel.concluir(texto_erro + ("" if N.chat_atual() == N.CHAT_ID else " O administrador foi avisado."), "⚠️")
            SC.avisar_erro_admin(codigo, ultimas)
            seguir_com_a_analise()
            return
        if unico:
            if not US.pode_ver_processo(N.chat_atual(), numeros[0]):
                painel.concluir(US.NEGADO_RESTRITO, "🔒")
                return
            pasta = AN.pasta_do_processo(numeros[0])
            dados = {}
            try:
                dados = json.loads((pasta / "dados.json").read_text(encoding="utf-8")) if pasta else {}
            except Exception:
                pass
            if not dados.get("andamentos"):
                painel.concluir("Não consegui abrir esse processo no SEI. O número pode estar errado, ou o processo é "
                                "<b>sigiloso ou restrito</b> e a unidade não tem acesso. Confira o número.", "❌")
                return
            fora = dados.get("passou_pela_unidade") is False
            if fora:
                painel.atualizar(etapa=f"⚠️ Não passou pela {sei_unidades.ativa()}; analiso mesmo assim", forcar=True)
            aviso = "" if codigo == 0 else (f"⚠️ {AN.FALHA_LEITURA_SEI} Abaixo, os dados da última leitura."
                                           + detalhe_erro(f"Código {codigo}\n" + "\n".join(ultimas[-4:])[-500:]))
            if codigo == 0 and N.ANALISE_ATIVA and N.ANALISAR_APOS_VARRER and AN.precisa_analisar(numeros[0]):
                painel.atualizar(None, etapa="🧠 A IA está analisando o processo lido",
                                 detalhe="leva alguns minutos; não há como saber quanto falta", forcar=True)
                N.tarefa.chrome = False
                opcoes = ({'interativo': True})
                ok, erro = AN.analisar_processo_agora(numeros[0], painel, **opcoes)
                aviso = "" if ok else f"⚠️ A análise não terminou: {erro}\nAbaixo, os dados lidos no SEI. Peça a análise de novo pelo cartão."
                painel.concluir(("Processo lido no SEI e analisado." if ok else "Processo lido no SEI; a análise não terminou.")
                                + (f" Este processo <b>não passou pela {sei_unidades.ativa()}</b>." if fora else ""),
                                "✅" if ok else "⚠️")
            else:
                painel.concluir("Processo lido no SEI." if codigo == 0 else "A leitura terminou com problema; veja o aviso abaixo.",
                                "✅" if codigo == 0 else "⚠️")
            enviar_resumo(numeros[0], aviso)
            return
        if codigo == 0:
            analisar = (N.ANALISE_ATIVA and N.ANALISAR_APOS_VARREDURA)
            painel.concluir("Caixa lida no SEI. " + ("As novidades vêm a seguir; depois começo a análise." if analisar else
                                                    "As novidades vêm a seguir."))
            enviar_novidades()
            R.avisar_relacionados_novos()
            if analisar:
                N.tarefa.nome, N.tarefa.parar = "análise da caixa", False
                N.tarefa.chrome = False              # a análise não usa o Chrome: a sessão pode ser conferida
                AN.analisar_caixa_em_lotes(manter_tarefa=True)  # na mesma tarefa; uma barra nova só para a análise
            else:
                gerar_planilha_silenciosa()        # 2026-10-23.2: a planilha só vai quando pedida (/planilha)
                if (RT.ROTINA["em_curso"] and not RT.ROTINA.get("analisando_caixas")):
                    N.em_thread(RT.depois_da_tarefa, RT.rotina_continuar)
        elif any(x.startswith("PARADO:") for x in ultimas) and pode_entrar_e_repetir():
            painel.concluir("O login no SEI caiu no meio. Vou entrar de novo e continuar de onde parei.", "🔑")
            with N.tarefa.trava:
                N.tarefa.proc = None
            if SC.entrar_no_sei(avisar=False, vaga_reservada=True):
                ENTROU_E_REPETIU["em"] = time.time()
                N.em_thread(RT.depois_da_tarefa, cmd_varrer, texto)
            else:
                N.enviar("❌ Não consegui entrar de novo no SEI. Entre pelo navegador do SEI e peça a varredura de novo.")
                seguir_com_a_analise()
        else:
            painel.concluir("A leitura da caixa terminou com problema. Guardei o que consegui ler. "
                            "Tente de novo em alguns minutos."
                            + detalhe_erro(f"Código {codigo}\n" + "\n".join(ultimas[-6:])[-500:]), "⚠️")
            gerar_planilha_silenciosa()
            seguir_com_a_analise()   # antes disparava também o rotina_continuar, que a análise já chama ao terminar

    N.rodar_em_segundo_plano(f"varredura {alvo}", [N.PY, "sei_caixa.py", *numeros, *(["--completa"] if completa else []),
                                                 *(["--todos"] if todos else []),
                                                 *(["--sem-limite"] if sem_limite else []),
                                                 *(["--abrir-nao-visualizado"] if visualizar and unico else [])],
                           fim, ao_ler=ao_ler, painel=painel,
                           env={**os.environ, "SEI_ACEITAR_LISTA_MENOR": "1"} if aceitar_menor else None)


def prefixo_aviso(chat, sigla=None):
    """Aviso para quem tem várias caixas leva a unidade na frente ("💰 GERCON · "); quem tem uma só, nada."""
    return f"{sei_unidades.rotulo(sigla or sei_unidades.ativa())} · " if US.multiunidade(chat) else ""


def destinatarios_da_unidade(sigla):
    """Quem vê a caixa da unidade: o administrador e os usuários ativos ligados a ela."""
    chats = [N.CHAT_ID] if N.CHAT_ID else []
    for c, u in US.ler_usuarios()["usuarios"].items():
        if not u.get("suspenso") and str(c).lstrip("-").isdigit() and int(c) != N.CHAT_ID \
                and sigla in sei_unidades.unidades_de(u):
            chats.append(int(c))
    return chats


def unidades_coletadas():
    """Caixas que a rotina coleta: as que têm pelo menos uma pessoa ligada (o administrador conta)."""
    return [s for s in sei_unidades.perfis() if destinatarios_da_unidade(s)]


# 16/12/2026 (dono): a DIRPPO está sendo distribuída e esvaziada; a lista muda durante a leitura
# (2 erros "lista da caixa incompleta" no dia e 442 min na completa da noite). Fica por último na rotina.
ROTINA_POR_ULTIMO = ("DIRPPO",)


def unidades_da_rotina():
    """unidades_coletadas() na ordem da rotina da noite: as de ROTINA_POR_ULTIMO no fim."""
    return sorted(unidades_coletadas(), key=lambda s: s in ROTINA_POR_ULTIMO)


CODIGOS_REPETIR = (2, 3, 4, 5, 6, 8)


def coletar_unidade(sigla, leve=False, *, completa=False, noite=None, vaga_reservada=False, recuperacao_diurna=False,
                    painel=None):
    """Coleta uma caixa e devolve o código e os dados da linha LEVE, se houver."""
    try:
        modo = ["--completa", "--sem-limite"] if completa else ["--leve"] if leve else []
        env = N.env_unidade(sigla)
        if completa and noite is not None:
            env["SEI_DATA_DA_NOITE"] = noite.isoformat()
        cmd = [N.PY, "sei_caixa.py", "--unidade", sigla, *modo]
        if recuperacao_diurna:
            env["SEI_RECUPERACAO_DIURNA"] = "1"
        if completa:
            resultado = []
            painel = painel or N.Painel(f"Varredura completa da caixa · {sigla}", "🔄")

            def acompanhar(linha):
                if m := re.match(r"\[(\d+)/(\d+)\]\s+(\S+)", linha):
                    painel.atualizar(int(m[1]) / max(int(m[2]), 1), etapa=f"Lendo no SEI · {m[1]}/{m[2]}", detalhe=m[3])

            incompleta = False

            def fim(codigo, ultimas):
                nonlocal incompleta
                incompleta = lista_incompleta(ultimas, sigla)
                resultado.append((codigo, ultimas))
                if incompleta:
                    painel.concluir(MSG_LISTA_INCOMPLETA, "⚠️")
                elif codigo in CODIGOS_REPETIR and vaga_reservada:
                    return  # 12/12 (dono): a rotina fecha o painel depois da última tentativa.
                elif codigo == 7 and painel.msg:
                    painel.concluir("Unidade ausente da lista do SEI.", "🔒")
                elif codigo != 7:
                    painel.concluir("Caixa lida no SEI." if codigo == 0 else f"A leitura parou (código {codigo}).",
                                    "✅" if codigo == 0 else "⚠️")

            N.rodar_em_segundo_plano("varredura completa da caixa", cmd, fim, env=env, painel=painel,
                                    ao_ler=acompanhar, sincrono=True, vaga_reservada=vaga_reservada)
            codigo, linhas = resultado[0] if resultado else (1, [])
        else:
            r = subprocess.run(cmd, cwd=N.BASE, env=env, capture_output=True, text=True, timeout=3600)
            codigo, linhas = r.returncode, (r.stdout or "").splitlines()
        d = None
        if completa:
            return codigo, {"lista_incompleta": incompleta, "ultimas": linhas, "painel": painel}
        for linha in linhas:
            if linha.startswith("LEVE: "):
                try:
                    d = json.loads(linha[6:])
                except Exception:
                    pass
        return codigo, d
    except Exception as e:
        print(f"(coleta da {sigla}: {e})", flush=True)
        return 1, None


def analisar_novos_da_unidade(sigla, *, notificar=False, recuperacao_diurna=False, dia_notificacao=None, noite=None,
                              na_rotina=False, so_fila=False):
    """Analisa uma caixa usando o controle de parada e painel do consumidor da fila."""
    with sei_unidades.usar(sigla):
        resultado = None
        if N.tarefa_interrompida():
            return
        if notificar:
            novas_enviadas = noite is not None and RT.novidades_da_completa_enviadas(noite)
            if not novas_enviadas and enviar_novidades(dia=dia_notificacao):
                novas_enviadas = True
                if noite is not None:
                    RT.marcar_completa(noite, novidades_enviadas=True, dia_dados=dia_notificacao)
            if novas_enviadas and not N.tarefa_interrompida():
                if R.avisar_relacionados_novos(dia=dia_notificacao) and noite is not None:
                    RT.marcar_completa(noite, notificada=True, dia_dados=dia_notificacao)
        progresso = set()
        acompanhar = ({'progresso': progresso})
        if (not N.tarefa_interrompida() and N.ANALISE_ATIVA):
            pendentes = None
            espera = RT.ROTINA.get("espera_ia") or {}
            etapa = (espera.get("etapa") if (RT.ROTINA.get('retomando_ia') and espera.get('unidade') == sigla) else "")
            so_fila = so_fila or etapa == "fila"
            if not so_fila and N.ANALISAR_APOS_VARREDURA:
                pendentes = AN.novidades_pendentes(dia=dia_notificacao) if dia_notificacao else AN.novidades_pendentes()
            if not so_fila and N.ANALISAR_APOS_VARREDURA and (notificar or pendentes or AN.contar_sem_analise()):
                opcoes = dict(manter_tarefa=True)
                if dia_notificacao is not None:
                    opcoes["dia_novidades"] = dia_notificacao
                if na_rotina:
                    opcoes["na_rotina"] = True
                if etapa == "triagem":
                    opcoes["pular_novidades"] = True
                resultado = AN._analisar_caixa_em_lotes(**opcoes, **acompanhar)
            if not N.tarefa_interrompida():
                fila = AN.analisar_fila_da_noite(tarefa_ocupada=True, recuperacao_diurna=recuperacao_diurna,
                                               **acompanhar)
                esperas = [r for r in (resultado, fila) if isinstance(r, AN.EsperaIA)]
                if esperas:
                    resultado = None if progresso else AN.primeira_espera(esperas)
        if not N.tarefa_interrompida():
            if (na_rotina and N.ANALISE_ATIVA and AN.dentro_da_rotina(margem_min=5)):
                from ferramentas.pedido_curto import preencher_marcadores, preencher_pedidos_curtos

                try:
                    preencher_pedidos_curtos(sigla, parar=lambda: not AN.dentro_da_rotina(margem_min=5))
                    preencher_marcadores(sigla, parar=lambda: not AN.dentro_da_rotina(margem_min=5))
                except Exception as erro:
                    N.evento("erro", onde="pedido_curto", unidade=sigla, erro=repr(erro)[:300])
            if not N.tarefa_interrompida():
                gerar_planilha_silenciosa()
        return resultado


def completar_pedidos_curtos(sigla, parar):
    """11/12/2026 (dono): na rotina, a análise que saiu sem o pedido curto ganha o campo (a planilha não fica vazia)."""
    try:
        from ferramentas.pedido_curto import preencher_pedidos_curtos
        if feitos := preencher_pedidos_curtos(sigla, parar=parar):
            N.evento("pedido_curto", unidade=sigla, resultado="rotina", preenchidos=feitos)
    except Exception as e:
        N.evento("erro", onde="pedido curto na rotina", unidade=sigla, erro=repr(e)[:300])


def rotina_outras_unidades(*, completa=False, noite=None, recuperacao_diurna=False, preparar=None,
                           seguir_sem_sei=False, prazo_espera=None, cancelada=None):
    """Reserva a vaga do robô para a rodada, com um controle independente para o Claude."""
    import queue
    if recuperacao_diurna and prazo_espera is None:
        prazo_espera = time.monotonic() + 60
    while not N.KILL["ativo"] and not (cancelada and cancelada.is_set()):
        if seguir_sem_sei and not RT.ROTINA.get("em_curso"):
            return False
        if prazo_espera is not None and time.monotonic() >= prazo_espera:
            N.evento("rotina", etapa="vaga_nao_liberou", tarefa=N.tarefa.nome, queria="recuperação")
            return False
        if RT.ROTINA.get("retomando_ia") and N.tarefa.dono is threading.current_thread():
            N.tarefa.chrome = completa
            break
        if N.tarefa.ocupar("varredura das caixas" if completa else "análise das caixas", chrome=completa):
            break
        if not recuperacao_diurna and not AN.dentro_da_rotina(margem_min=5):
            return False
        time.sleep(2)
    else:
        return False

    fila = queue.Queue()
    chat = N.chat_atual()
    analise = N.analise_da_fila
    grupo = "recuperacao" if recuperacao_diurna else "rotina" if seguir_sem_sei else None
    N.tarefa.grupo = grupo
    noite = noite or AN.data_da_noite()
    sucesso = True
    analista = None
    esperas = []
    acompanhar_caixas = seguir_sem_sei
    coleta_parada = threading.Event()
    coletor = threading.current_thread()

    def parar_analise():
        return (N.KILL["ativo"] or analise.parar or coleta_parada.is_set()
                or (cancelada is not None and cancelada.is_set())
                or (seguir_sem_sei and not RT.ROTINA.get("em_curso"))
                or (N.tarefa.dono is coletor and N.tarefa.parar and not N.tarefa.parada_local))

    def analisar_em_ordem():
        N.ATUAL.chat = chat
        with N.usar_tarefa(analise):
            for sigla, notificar, so_fila in iter(fila.get, None):
                if acompanhar_caixas and sigla in (RT.ROTINA.get("caixas_feitas") or []):
                    continue
                with sei_unidades.usar(sigla):
                    if not FP.aguardar_vaga(analise, f"análise da caixa {sigla}", parar_analise):
                        return
                    analise.grupo = grupo
                    try:
                        dia_dados = RT.data_dados_da_completa(noite) if RT.completa_registrada(noite) == 0 else None
                        resultado = analisar_novos_da_unidade(
                            sigla, notificar=notificar, recuperacao_diurna=recuperacao_diurna,
                            dia_notificacao=dia_dados, noite=noite, na_rotina=seguir_sem_sei, so_fila=so_fila)
                        if isinstance(resultado, AN.EsperaIA):
                            if seguir_sem_sei:
                                RT.seguir_sem_ia(resultado)
                            else:
                                esperas.append(resultado)
                                coleta_parada.set()
                                return
                        elif acompanhar_caixas and resultado is not False and not parar_analise():
                            RT.gravar_rotina(caixas_feitas=[*(RT.ROTINA.get("caixas_feitas") or []), sigla])
                            completar_pedidos_curtos(sigla, parar_analise)
                    except Exception as e:
                        N.evento("erro", onde="análise da unidade em paralelo", unidade=sigla, erro=repr(e)[:300])
                    finally:
                        analise.consumir_parada_local()
                        if analise.parar:
                            coleta_parada.set()
                            if N.tarefa.dono is coletor:
                                N.tarefa.interromper()
                        analise.liberar()
                    if parar_analise():
                        return

    try:
        with analise.trava:
            analise.parar = False
        if (cancelada and cancelada.is_set()) or (seguir_sem_sei and not RT.ROTINA.get("em_curso")):
            return False
        if completa and preparar is not None and not preparar():
            completa = False
            sucesso = False
        analista = threading.Thread(target=analisar_em_ordem, name="analise-caixas", daemon=True)
        analista.start()
        if completa:
            opcoes = {"parar": coleta_parada.is_set} if acompanhar_caixas else {}
            sucesso = _ler_outras_unidades(fila, noite=noite, recuperacao_diurna=recuperacao_diurna,
                                          seguir_sem_sei=seguir_sem_sei, **opcoes)
        elif not N.tarefa.parar and not N.KILL["ativo"]:
            for sigla in unidades_da_rotina():
                with sei_unidades.usar(sigla):
                    registro = RT.completa_registrada(noite)
                    if registro != 7:
                        fila.put((sigla, registro == 0 and not RT.completa_notificada(noite), False))
    finally:
        try:
            if analista is not None:
                fila.put(None)
                while analista.is_alive():
                    if (N.tarefa.parar and not N.tarefa.parada_local) or N.KILL["ativo"]:
                        coleta_parada.set()
                    if not coleta_parada.is_set():
                        FP.ceder(N.tarefa, coleta_parada.is_set)
                    analista.join(timeout=0.2)
        finally:
            if N.tarefa.parar and not N.tarefa.parada_local:
                coleta_parada.set()
            N.tarefa.liberar()
    if esperas:
        return esperas[0]
    return (sucesso or seguir_sem_sei) and not parar_analise()


def esperar_chrome_disponivel(recuperacao_diurna):
    """Dá até um minuto para outra leitura terminar, inclusive uma varredura órfã."""
    for _ in range(30):
        if N.KILL["ativo"] or N.tarefa.parar or (not recuperacao_diurna and not AN.dentro_da_rotina(margem_min=5)):
            return False
        time.sleep(2)
        if not SC.chrome_em_uso():
            return not N.KILL["ativo"] and not N.tarefa.parar
    return False


def _ler_outras_unidades(fila, *, noite, recuperacao_diurna, seguir_sem_sei=False, parar=lambda: False):
    hoje = date.today()
    sem_acesso = []
    sucesso = True
    for sigla in unidades_da_rotina():
        if not FP.ceder(N.tarefa, lambda: parar() or N.KILL["ativo"] or (
                seguir_sem_sei and not RT.ROTINA.get("em_curso"))):
            break
        with sei_unidades.usar(sigla):
            registro = RT.completa_registrada(noite)
            if registro is not None:
                if registro == 0:
                    fila.put((sigla, not RT.completa_notificada(noite), False))
                continue
            if not sucesso:
                fila.put((sigla, False, False))
                continue
            opcoes = dict(completa=True, noite=noite, vaga_reservada=True, recuperacao_diurna=recuperacao_diurna)
            codigo, info = coletar_unidade(sigla, **opcoes)
            if N.tarefa.consumir_parada_local():
                continue
            N.evento("rotina", etapa="unidade", unidade=sigla, codigo=codigo)
            if N.KILL["ativo"] or N.tarefa.parar:
                break
            if (info or {}).get("lista_incompleta"):
                continue
            painel = (info or {}).get("painel")
            if codigo in CODIGOS_REPETIR and (recuperacao_diurna or AN.dentro_da_rotina(margem_min=5)):
                N.evento("rotina", etapa="varredura_de_novo", unidade=sigla, codigo=codigo)
                if painel:
                    painel.icone = "⏳"
                    painel.atualizar(None, etapa="Preparando nova tentativa de leitura…", detalhe="", forcar=True)
                    opcoes["painel"] = painel
                if codigo == 6:
                    pronto = esperar_chrome_disponivel(recuperacao_diurna)
                else:
                    pronto = codigo == 8 or RT.sei_pronto_para_rotina(codigo, vaga_reservada=True) == 0
                if pronto and not (N.tarefa.parar or N.KILL["ativo"]):
                    codigo, info = coletar_unidade(sigla, **opcoes)
                    N.evento("rotina", etapa="unidade", unidade=sigla, codigo=codigo)
            if N.KILL["ativo"] or N.tarefa.parar:
                break
            if (info or {}).get("lista_incompleta"):
                continue
            if codigo in CODIGOS_REPETIR and painel:
                painel.concluir(SC.explicar_coleta(codigo, [])[0] if codigo == 8 else
                                f"A leitura parou (código {codigo}).", "⚠️")
            if codigo == 8:
                continue  # troca inconclusiva: deixa a caixa pendente
            if codigo in (0, 7):
                RT.marcar_completa(noite, codigo=codigo, dia_dados=hoje.isoformat() if recuperacao_diurna else None)
            if codigo == 0:
                fila.put((sigla, True, False))
            elif codigo == 7:
                arq = sei_unidades.estado("_sem_acesso.json")
                try:
                    avisado = json.loads(arq.read_text(encoding="utf-8")).get("avisado")
                except Exception:
                    avisado = ""
                if avisado != hoje.isoformat():
                    N._gravar_json_atomico(arq, {"avisado": hoje.isoformat()})
                    sem_acesso.append(sigla)
            elif codigo not in (2, 3, 4, 5, 6):         # 1, sinal (-15) ou outro: falhou só esta caixa
                if not N.tarefa_interrompida():
                    N.enviar(f"⚠️ A leitura da caixa {sigla} falhou. Continuo com as próximas caixas.", chat=N.CHAT_ID)
                    fila.put((sigla, False, True))
            else:
                SC.avisar_erro_admin(codigo, (info or {}).get("ultimas", []))
                sucesso = False
                if not seguir_sem_sei:
                    break
    if sem_acesso and not (N.KILL["ativo"] or N.tarefa.parar):
        um = len(sem_acesso) == 1
        N.enviar(f"🔒 Sem acesso no SEI {'à caixa' if um else 'às caixas'} {', '.join(sem_acesso)}: o seu login ainda não "
                 f"tem {'essa unidade' if um else 'essas unidades'}; pulei. Peça o acesso no SEI.", chat=N.CHAT_ID)
    return sucesso


def enviar_novidades(cabecalho="", *, dia=None):
    if N.tarefa_interrompida():
        return False
    try:
        resumo = N.modulo_resumo()
        opcoes = {"dia": dia} if dia is not None else {}
        if (pode_ver := US.filtro_processos(N.chat_atual())) is not None:
            opcoes["pode_ver"] = pode_ver
        msgs = resumo.novidades_mensagens(cabecalho, **opcoes)
    except Exception as e:
        if not N.tarefa_interrompida():
            N.enviar(f"❌ Não consegui montar as novidades. Tente de novo; se o erro continuar, avise o administrador. ({N.h_(e)})",
                     html=True)
        return False
    prefixo = prefixo_aviso(N.chat_atual())
    for m in msgs:
        if N.tarefa_interrompida() or not N.enviar(prefixo + m, html=True):
            return False
        time.sleep(0.4)
    return True


def cmd_processo(texto):
    numeros = N.numeros_do_texto(texto)
    if not numeros:
        N.enviar("Mande o número junto: /processo 25.18.000003980-3 ou /processo 25180000039803.")
        return
    for n in numeros[:5]:
        enviar_cartao(n)
        time.sleep(0.4)
    if len(numeros) > 5:
        N.enviar(f"Mostrei os 5 primeiros de {len(numeros)}. Para ver todos: /caixa")


def cmd_desempenho(texto, msg_id=None, usuario=None):
    if N.chat_atual() != N.CHAT_ID:
        US.avisar_bloqueio()
        return
    m = re.search(r"\b(\d{1,3})\b", texto or "")
    dias = int(m.group(1)) if m else 30
    try:
        corpo, servidores = N.modulo_resumo().desempenho_mensagem(dias, usuario)
    except Exception as e:
        N.enviar(f"❌ Não consegui montar o desempenho. Tente de novo; se o erro continuar, avise o administrador. ({e})")
        return
    linhas = [[N.b(("✅ " if dias == d else "") + f"{d} dias", f"ds:{d}") for d in (7, 30, 90)]]
    if usuario:
        hoje = date.today()
        ant = (hoje.replace(day=1) - timedelta(days=1))
        linhas.append([N.b(f"📅 Relatório de {m:%m/%Y}", f"dr:{m:%Y-%m}:{usuario}") for m in (hoje, ant)])
        linhas.append([N.b(f"📎 PDF de {m:%m/%Y}", f"dq:{m:%Y-%m}:{usuario}") for m in (hoje, ant)])
        linhas.append([N.b("◀️ Todos os servidores", f"ds:{dias}")])
    else:
        for i in range(0, len(servidores), 2):
            linhas.append([N.b(f"👤 {nome}", f"dp:{dias}:{u}") for u, nome in servidores[i:i + 2]])
    linhas.append([N.b("◀️ Admin", "aj:admin")])
    if msg_id:
        N.editar(msg_id, corpo, botoes={"inline_keyboard": linhas})
    else:
        N.enviar(corpo, html=True, botoes={"inline_keyboard": linhas})


def cmd_desempenho_mes(usuario, mes):
    """Relatório mensal de um servidor (sei_relatorio_periodo.servidor_mes): produção no SEI, saídas, correção das
    respostas, carga, afastamentos e a referência da equipe. Leva ~30 s no Pi: avisa antes."""
    if N.chat_atual() != N.CHAT_ID:
        US.avisar_bloqueio()
        return
    ano, m = (int(x) for x in mes.split("-"))
    N.enviar(f"⏳ Montando o relatório de {m:02d}/{ano}…")
    try:
        import sei_relatorio_periodo as P
        corpo = P.servidor_mes(usuario, ano, m)
    except Exception as e:
        N.enviar("⚠️ Não consegui montar o relatório do servidor. Tente de novo em alguns minutos. "
                 "Se o problema continuar, avise o administrador." + detalhe_erro(str(e)[:500]), html=True)
        return
    blocos = [N.com_assunto(bloco) for bloco in corpo.split("\n\n")]
    pedacos = N.modulo_resumo().juntar(blocos, 3500)
    for i, t in enumerate(pedacos):
        N.enviar(t, html=True, botoes={"inline_keyboard": [[N.b("📎 Baixar em PDF", f"dq:{mes}:{usuario}")],
                                                         [N.b("◀️ Desempenho", f"dp:30:{usuario}"),
                                                          N.b("🏠 Início", "aj:inicio")]]} if i == len(pedacos) - 1 else None)


def cmd_desempenho_pdf(usuario, mes):
    """2026-11-05.7: PDF do servidor no mês (sei_relatorio_periodo.servidor_pdf): indicadores pela função (triagem ou
    processamento), produção por semana, comparação com a unidade, evolução de 6 meses e as listas completas."""
    if N.chat_atual() != N.CHAT_ID:
        US.avisar_bloqueio()
        return
    ano, m = (int(x) for x in mes.split("-"))
    N.enviar(f"⏳ Montando o PDF de {m:02d}/{ano} (cerca de 1 min)…")
    try:
        import sei_relatorio_periodo as P
        caminho, erro = P.servidor_pdf(usuario, ano, m)
    except Exception as e:
        caminho, erro = None, str(e)
    if not caminho:
        N.enviar(f"❌ Não consegui gerar o PDF. Tente de novo; se o erro continuar, avise o administrador. ({str(erro)[-300:]})")
        return
    N.enviar_arquivo(caminho, f"📊 Desempenho de {usuario} · {m:02d}/{ano}")


DESCR_SESSAO_STATUS = {0: "ativo", 2: "caiu (é preciso entrar de novo)", 3: "sem página do SEI com login",
                       4: "indisponível: navegador do SEI fechado", 5: "sem resposta", 6: "em uso por outra tarefa"}


NOMES_SCRIPT = {"sei_caixa.py": "🔄 leitura do SEI", "sei_plano.py": "📊 leitura do limite de uso do Claude",
                "sei_docs.py": "📎 baixando documentos do SEI", "sei_preparar.py": "✍️ preparo ou assinatura no SEI",
                "sei_planilha.py": "📊 montando a planilha", "sei_relatorio.py": "📊 relatório",
                "sei_relatorio_diario.py": "📊 relatório diário", "sei_relatorio_periodo.py": "📊 relatório do período",
                "sei_relatorio_conferencia.py": "📊 relatório de conferência", "sei_manutencao.py": "🔄 manutenção",
                "sei_dom.py": "📰 Diário Oficial", "sei_dwg.py": "📐 lendo desenho DWG", "sei_calculos.py": "🧮 conferência de cálculos"}
NOMES_INSTRUCAO = {"minuciosa": "🔬 análise detalhada", "melhoria": "📊 avaliação dos agentes"}


def processos_do_robo():
    """[(pid, rótulo, segundos)] de todos os processos que o robô abriu (netos inclusive), menos navegadores,
    o driver do Playwright e embrulhos de shell. É a rede de segurança do Status: nada roda sem aparecer."""
    filhos = {}
    try:
        tck = os.sysconf("SC_CLK_TCK")
        boot = next(float(l.split()[1]) for l in open("/proc/stat") if l.startswith("btime"))
    except Exception:
        tck, boot = 100, None
    inicio = {}
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            campos = (d / "stat").read_text().rsplit(")", 1)[1].split()
            filhos.setdefault(int(campos[1]), []).append(int(d.name))
            inicio[int(d.name)] = int(campos[19]) / tck
        except Exception:
            continue
    fila, achados = list(filhos.get(os.getpid(), [])), []
    while fila:
        pid = fila.pop()
        fila += filhos.get(pid, [])
        try:
            argv = [a for a in (Path("/proc") / str(pid) / "cmdline").read_bytes().decode(errors="ignore").split("\0") if a]
        except Exception:
            continue
        if not argv:
            continue
        exe = os.path.basename(argv[0])
        juntos = " ".join(argv)
        if re.search(r"chrom|crashpad|playwright|headless_shell", juntos, re.I):
            continue
        rotulo = None
        script = next((os.path.basename(a) for a in argv[1:] if a.endswith(".py")), None)
        if script:
            rotulo = NOMES_SCRIPT.get(script, f"🔄 {script}")
            extra = [a for a in argv[argv.index(next(a for a in argv if a.endswith(script))) + 1:] if not a.startswith("-")]
            if extra:
                rotulo += f" ({' '.join(extra)[:40]})"
        elif exe == "claude" or exe.startswith("claude"):
            instr = argv[argv.index("-p") + 1] if "-p" in argv and argv.index("-p") + 1 < len(argv) else ""
            try:
                tipo = AN.tipo_da_instrucao(instr)
            except Exception:
                tipo = ""
            m = re.search(r"Argumento:\s*(\S+)", instr)
            rotulo = f"🧠 Claude · {NOMES_INSTRUCAO.get(tipo, tipo or 'chamada')}" + (f" {m[1]}" if m else "")
        elif exe in ("bash", "sh", "timeout", "nice", "ionice", "setsid"):
            continue
        else:
            rotulo = f"🔄 {exe}"
        seg = (time.time() - (boot + inicio[pid])) if boot and pid in inicio else 0
        achados.append((pid, rotulo, seg))
    return achados


NOMES_EVENTO = {"minuciosa_fundo": ("análise detalhada automática", "análises detalhadas automáticas"),
                "minuciosa_virada": ("análise detalhada de fim do limite de 5 h", "análises detalhadas de fim do limite de 5 h"),
                "minuciosa_continua": ("passo das análises detalhadas em sequência", "passos das análises detalhadas em sequência"),
                "claude": ("chamada ao Claude", "chamadas ao Claude"), "pergunta": ("pergunta", "perguntas"),
                "dom": ("evento do Diário Oficial", "eventos do Diário Oficial"), "rotina": ("etapa da rotina", "etapas da rotina"),
                "tarefa": ("tarefa", "tarefas"), "melhoria": ("avaliação dos agentes", "avaliações dos agentes"),
                "relatorio_diario": ("relatório diário", "relatórios diários"),
                "conferencia_leve": ("verificação de movimentações", "verificações de movimentações"),
                "cad": ("leitura de DWG", "leituras de DWG"), "preparar": ("preparo no SEI", "preparos no SEI"),
                "manutencao": ("manutenção", "manutenções"), "chrome": ("evento do navegador do SEI", "eventos do navegador do SEI"),
                "claude_reservado": ("chamada adiada pelo limite de uso", "chamadas adiadas pelo limite de uso"),
                "erro": ("erro", "erros"), "parar": ("parada", "paradas")}


def atividade_recente(minutos=60):
    """Resumo dos eventos dos últimos minutos (menos a conferência da sessão e as leituras do plano)."""
    arq = N.BASE / "logs" / "eventos.jsonl"
    try:
        with open(arq, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 400_000))
            linhas = f.read().decode(errors="ignore").splitlines()[1:]
    except Exception:
        return [], ""
    corte = (datetime.now() - timedelta(minutes=minutos)).isoformat(timespec="seconds")
    cont, ultimo = {}, ""
    for l in linhas:
        try:
            d = json.loads(l)
        except Exception:
            continue
        t, tipo = d.get("t", ""), d.get("tipo", "")
        if tipo == "sessao" or (tipo == "cota" and d.get("etapa") == "leitura_auto"):
            continue
        ultimo = f"{NOMES_EVENTO.get(tipo, (tipo,))[0]} às {t[11:16]}" + (f" ({d['processo']})" if d.get("processo") else "")
        if t >= corte:
            cont[tipo] = cont.get(tipo, 0) + 1
    return [N.plural(n, *NOMES_EVENTO.get(t, (t, t))) for t, n in sorted(cont.items(), key=lambda x: -x[1])], ultimo


def linhas_atividades(agora):
    """Tudo o que está acontecendo ou armado agora, além da tarefa da fila e da profunda em curso."""
    linhas = []
    if RT.ROTINA.get("em_curso"):
        linhas.append(f"🌙 Rotina da noite em andamento · etapa: {RT.ROTINA.get('etapa') or '—'}"
                      + (f" · desde {RT.ROTINA['inicio'][11:16]}" if len(RT.ROTINA.get("inicio") or "") >= 16 else ""))
    if D.DOM.get("ativo"):
        linhas.append("📰 Leitura do Diário Oficial" + (f": {D.DOM['atual']}" if D.DOM.get("atual") else ""))
    with N.ATIVIDADES_TRAVA:
        registradas = list(N.ATIVIDADES.values())
    for rotulo, ini in registradas:
        linhas.append(f"{rotulo} · há {N.duracao(time.time() - ini)}")
    vagas = (N.tarefa, N.analise_da_fila, *N.vagas_automaticas(), *N.pedidos_extras)
    conhecidos = {getattr(p, "pid", None) for p in (
        *(v.proc for v in vagas), RT.FUNDO.get("proc"), RT.MINUC.get("proc"), D.DOM.get("proc")) if p}
    for pid, rotulo, seg in processos_do_robo():
        if pid not in conhecidos:
            linhas.append(f"{rotulo} · há {N.duracao(seg)}")
    if AN.rotina_estendida(agora):
        linhas.append("🌙 Rotina da noite estendida além das " + N.ROTINA_FIM + " (pedido do administrador)")
    return linhas


TIT_ATIVIDADES = "🔄 <b>Atividades agora</b>\n"


# 2026-12-04.11 (dono): o Status e os painéis usam o mesmo pedido de parada local.
def trabalhos_ativos():
    trabalhos = {}
    contas = {id(item.get("vaga")): AN.CC.nome(item["conta"]) for item in list(AN.piloto._POR_IDENT.values())}
    for chave, rotulo, tarefa in (("t", "Tarefa", N.tarefa), ("f", "Anál. fila", N.analise_da_fila),
                                  ("a", "Anál. fundo", N.analise_de_fundo),
                                  *((f"x{i}", f"Análise {i}", v) for i, v in enumerate(N.analises_extras, 1)),
                                  *((f"m{i}", f"Minuta {i}", v) for i, v in enumerate(N.minutas_extras, 1)),
                                  *((f"p{i}", f"Pedido {i}", v) for i, v in enumerate(N.pedidos_extras, 1))):
        if tarefa is not N.tarefa:
            rotulo = contas.get(id(tarefa), rotulo)   # 24/12/2026 (dono): a conta que trabalha dá nome à análise
        with tarefa.trava:
            if not tarefa.ocupada() or tarefa.parar:
                continue
            if tarefa is N.analise_de_fundo and not tarefa.painel and RT.FUNDO.get("atual"):
                continue  # a vaga pertence à profunda listada abaixo
            painel, inicio = tarefa.painel, tarefa.inicio
            if painel and N.PAINEIS.get(painel.id) is not painel:
                painel = None
            identificador = painel.id if painel else f"{chave}{inicio!r}"
            detalhe = tarefa.pedido.rotulo if tarefa in N.pedidos_extras and tarefa.pedido else tarefa.nome
            trabalhos[identificador] = (rotulo, detalhe,
                                        functools.partial(tarefa.interromper, local=True, painel=painel, inicio=inicio))
    with RT.FUNDO_ESTADO:
        if (numero := RT.FUNDO.get("atual")) and not RT.FUNDO.get("parado"):
            inicio = RT.FUNDO.get("inicio")
            trabalhos[f"fundo{inicio!r}"] = (contas.get(id(N.analise_de_fundo), "Prof. fundo"), f"a análise detalhada de fundo de {numero}",
                                             functools.partial(RT.interromper_fundo, inicio, local=True))
        if RT.MINUC["ativa"] and not RT.MINUC["parar"]:
            painel = RT.MINUC.get("painel")
            detalhe = "as análises detalhadas em sequência"
            if numero := RT.MINUC["atual"]:
                detalhe += f" · {numero}"
            trabalhos[painel.id if painel else "minuc"] = (
                "Sequência", detalhe, functools.partial(RT.interromper_minuciosa, painel))
    if RT.ROTINA.get("em_curso"):
        etapa = RT.ETAPAS_ROTINA.get(RT.ROTINA.get("etapa"))
        inicio = RT.ROTINA.get("inicio", "")
        trabalhos[f"rotina:{inicio}"] = ("Rotina", "rotina da noite" + (f" · {etapa}" if etapa else ""),
                                          functools.partial(RT.parar_rotina, inicio=inicio))
    if (parada := RT.RECUPERACAO.get("parada")) is not None and not parada.is_set():
        trabalhos[f"rec:{id(parada):x}"] = ("Recuperação", "a recuperação da noite",
                                             functools.partial(RT.parar_recuperacao, esperada=parada))
    return trabalhos


def parar_trabalho(identificador=""):
    trabalhos = trabalhos_ativos()
    if not identificador:
        if len(trabalhos) != 1:
            return cmd_status()
        identificador = next(iter(trabalhos))
    elif identificador == "minuc":  # botão da sequência em mensagens de versões anteriores
        identificador = next((chave for chave, (rotulo, _, _) in trabalhos.items() if rotulo == "Sequência"), "")
    trabalho = trabalhos.get(identificador)
    if identificador.startswith("ia:"):
        _, _, alvo = identificador.partition(":")
        conta, _, token = alvo.partition(":")
        if conta in AG.EM_USO and (vinculo := AG.TRABALHOS_EM_USO.get(conta)):
            tarefa, inicio, execucao = vinculo
            if token == execucao:
                trabalho = ("IA", f"a análise com {AG.CONTAS[conta]['nome']}",
                            functools.partial(tarefa.interromper, local=True, inicio=inicio))
    if trabalho and trabalho[2]():
        texto = f"🛑 Parei {trabalho[1].split(' · ', 1)[0] or trabalho[0]}. O resto continua."
    else:
        texto = "Esse trabalho já terminou."
    N.enviar(texto, botoes={"inline_keyboard": [[N.b("⏳ Situação", "go:status")]]})


def linhas_contas():
    """24/12/2026 (dono): cada conta de IA trabalhando agora, com o processo e há quanto tempo."""
    linhas, reiniciar = [], N.reinicio_pedido()
    for item in sorted(list(AN.piloto._POR_IDENT.values()), key=lambda i: sei_tokens.ordem_conta(i["conta"])):
        if not (vaga := item.get("vaga")) or (reiniciar and vaga not in N.CHAMADAS_IA):
            continue
        fundo = RT.FUNDO["chave"] if vaga is N.analise_de_fundo else None
        if chave := fundo or vaga.chave_analise:
            o_que = N.modulo_resumo().formatar_numero(chave[1])
        elif vaga.painel and vaga.painel.item:
            o_que = vaga.painel.item[2]
        else:
            o_que = re.sub(r"^\[[^\]]+\] ", "", vaga.nome) or "pedido"
        segundos = time.time() - item["desde"]
        feito = N.andamento_ia(segundos)
        linhas.append(f"🧠 <b>{N.h_(AN.CC.nome(item['conta']))}</b> · Analisando {N.h_(o_que)}\n"
                      f"{N.barra(feito, 10)} {int(feito * 100)} % · {N.h_(item['unidade'])} · há {N.duracao(segundos)}")
    if len(linhas) > 1:
        linhas.insert(0, f"🤖 <b>{len(linhas)} análises ao mesmo tempo</b>")
    if reiniciar:
        linhas[:0] = ["⏸️ <b>Vou reiniciar</b>: termino as análises em andamento e não começo outra."]
    return linhas


CONFERINDO_SESSAO = threading.Lock()


def conferir_sessao():
    if not CONFERINDO_SESSAO.acquire(blocking=False):      # já há uma conferência em curso
        return
    try:
        codigo = N.verificar_sessao()
        SC.SESSAO["ultima"], SC.SESSAO["codigo"], SC.SESSAO["ts"] = datetime.now().strftime("%d/%m %H:%M"), codigo, time.time()
    finally:
        CONFERINDO_SESSAO.release()


def cmd_status(_="", msg_id=None):
    nivel = US.nivel_de(N.chat_atual())
    admin = nivel == "admin"
    completo = US.permitido(nivel, comando="/varrer")
    agora = datetime.now()
    trabalhos = trabalhos_ativos()
    nomes = {"Tarefa": "Tarefa da fila", "Anál. fila": "Análise da fila", "Anál. fundo": "Análise automática",
             "Prof. fundo": "Análise detalhada automática", "Sequência": "Análises detalhadas em sequência",
             "Rotina": "Rotina da noite", **{f"Análise {i}": "Preparando" for i in range(1, N.ANALISES_EXTRAS + 1)}}
    com_barra = {AN.CC.nome(item["conta"]) for item in list(AN.piloto._POR_IDENT.values()) if item.get("vaga")}
    em_andamento = [f"• {nomes.get(rotulo, rotulo)}" + (f" · {N.h_(detalhe)}" if admin and detalhe else "")
                    for rotulo, detalhe, _ in trabalhos.values() if not (admin and rotulo in com_barra)]
    contas = [c for c in sorted(AG.EM_USO.copy(), key=sei_tokens.ordem_conta)
              if AN.CC.nome(c) not in {rotulo for rotulo, _, _ in trabalhos.values()}]
    if admin:
        trabalhando = linhas_contas()
        em_andamento += ([""] if trabalhando and em_andamento else []) + (
            trabalhando or [f"• {N.h_(AN.CC.nome(conta))} trabalhando" for conta in contas])
    elif contas:
        em_andamento.append("• Uma análise de IA em andamento")
    linhas = ["⏳ <b>Situação do Já SEI!</b>", "", "📋 <b>O que estou fazendo agora</b>",
              *(em_andamento or ["Nenhuma tarefa em andamento."]), "",
              *([f"🔒 <b>Tudo interrompido</b> desde {N.KILL['desde'][8:10]}/{N.KILL['desde'][5:7]} às "
                 f"{N.KILL['desde'][11:16]} (🛑 Parar TUDO): as tarefas com IA e o acesso ao SEI ficam parados até a liberação.", ""]
                if N.KILL["ativo"] else []),
              TIT_ATIVIDADES, (N.tarefa.resumo().replace("Nenhuma tarefa em andamento", "Nenhuma") if admin else
                                "Há uma tarefa em andamento." if N.tarefa.ocupada() else "Nenhuma"), ""]
    if admin:
        if N.analise_da_fila.ocupada():
            linhas.insert(-1, N.analise_da_fila.resumo())
        if RT.FUNDO.get("atual"):                       # profunda automática fora da fila (não ocupa o robô)
            de_onde = {"virada": "do fim do limite de 5 h", "continua": "das análises detalhadas em sequência"}.get(
                RT.FUNDO.get("origem"), "da rotina da noite" if Q.periodo_atual(agora) == "noturna" else "com limite disponível")
            prof = (f"🔬 Análise detalhada automática {de_onde}: <b>{RT.FUNDO['atual']}</b> · há "
                    f"{N.duracao(time.time() - RT.FUNDO.get('inicio', time.time()))}\n<i>roda em segundo plano; continuo "
                    "livre para os seus pedidos</i>")
            if not N.tarefa.ocupada():
                linhas[-2] = prof
            else:
                linhas.insert(-1, prof)
        if RT.MINUC["ativa"]:
            linhas += [RT._status_minuc(), ""]
        if fundo_pausado_ate() > time.time():
            linhas += [f"⏳ Análises detalhadas automáticas pausadas pelo 🛑 Parar TUDO até "
                       f"{datetime.fromtimestamp(fundo_pausado_ate()):%d/%m %H:%M}", ""]
        try:
            extra = linhas_atividades(agora)
        except Exception as e:
            extra = [f"(não consegui listar as atividades de segundo plano: {e})"]
        i = linhas.index(TIT_ATIVIDADES) + 1
        if linhas[i] == "Nenhuma":
            linhas[i:i + 1] = extra or ["Nenhuma atividade agora"]
        else:
            linhas[i + 1:i + 1] = extra
        try:
            hora, ultimo = atividade_recente(60)
            linhas.insert(linhas.index("", i), "📋 Última hora: " + (", ".join(hora) if hora else "nada")
                          + ("" if hora or not ultimo else f" · última atividade: {ultimo}"))
        except Exception:
            pass
    chrome_fechado = not SC.chrome_na_porta()
    linhas.append("🔑 <b>SEI</b>\n")
    linhas.append("• Navegador do SEI: " + ("fechado" if chrome_fechado else
                                            f"aberto ({'em segundo plano' if SC.modo_chrome() == 'oculto' else 'em janela'})"))
    if N.KILL["ativo"]:
        linhas.append("• Login no SEI: verificação suspensa até a liberação")
    elif N.tarefa.ocupada():
        linhas.append("• Login no SEI: em uso pela tarefa em andamento")
    elif completo:
        # 29/12/2026 (dono): conferir o login abre o navegador e leva até 2 min. A tela mostra a última conferência; vencida,
        # confere outra vez em segundo plano.
        codigo_s = SC.SESSAO.get("codigo")
        if codigo_s is None or time.time() - SC.SESSAO.get("ts", 0) > (2 * N.MANTER_SESSAO_MIN * 60 if codigo_s == 0 else 300):
            N.em_thread(conferir_sessao)
            linhas.append("• Login no SEI: conferindo agora; toque em 🔄 Atualizar em instantes"
                          + (f" · em {SC.SESSAO['ultima']}: {DESCR_SESSAO_STATUS.get(codigo_s, 'situação desconhecida')}"
                             if codigo_s is not None and SC.SESSAO["ultima"] else ""))
        else:
            linhas.append(f"• Login no SEI: {DESCR_SESSAO_STATUS.get(codigo_s, 'situação desconhecida')}"
                          + (f" · conferido em {SC.SESSAO['ultima']}" if SC.SESSAO["ultima"] else ""))
    from jasei.varreduras import resumo as resumo_varredura
    linhas.append(f"• {N.h_(sei_unidades.ativa())} · {resumo_varredura(sei_unidades.raiz() / 'estado')}")
    if admin and sei_unidades.ativa() == "GERCON" and US.tem_ferramenta("orcamento"):
        from jasei.orcamento_automatico import resumo_servico
        linhas.append(f"• {N.h_(resumo_servico(agora))}")
    linhas += [""] + FP.linhas(N.chat_atual(), admin)
    try:
        resumo = N.modulo_resumo()
        caixa = resumo.linhas_visiveis(resumo.processos_na_caixa(rapido=True), US.filtro_processos(N.chat_atual()))
        leituras = [v.get("_leitura") for v in caixa if not v.get("_nao_vis")]
        sem = sum(not leitura for leitura in leituras)
        parciais = leituras.count("parcial")
        triagens = leituras.count("análise geral pendente")
        anteriores = sum(bool(v.get("_anterior")) for v in caixa if not v.get("_nao_vis"))
        nao_vis = sum(1 for v in caixa if v.get("_nao_vis"))
        linhas += ["", f"📥 <b>Caixa {sei_unidades.ativa()}</b>\n", f"• {N.plural(len(caixa), 'processo')}",
                   f"• {sem + triagens} aguardando a análise geral\n• {parciais} com leitura parcial"]
        if anteriores:
            linhas.append(f"• {anteriores} com análise anterior, aguardando atualização")
        if nao_vis:
            linhas.append(f"• {N.plural(nao_vis, 'não visualizado')}")
    except Exception:
        pass
    linhas += ["", "📰 <b>Diário Oficial</b>\n"] + D.linha_dom_status()
    linhas += ["", "🧠 <b>Análises</b>"]
    if not N.ANALISE_ATIVA:
        linhas.append("• Análises desligadas pelo administrador.")
    elif not admin:
        linhas.append("• Confiro se a análise pode começar quando você fizer o pedido.")
    if admin:
        linhas += ["", "🎠 <b>Uso das contas de IA</b>", "<i>🟢 0 a 49% · 🟡 50 a 89% · 🔴 90% ou mais</i>",
                   "<i>🕒 hora em que as 5 horas viram / quando a semana vira</i>", "", *Q.linhas_uso_por_conta(agora)]
    # 2026-12-06.1 (dono): versão e horário fecham a tela de situação.
    versao = f"Versão {N.h_(N.VERSAO)} · " if N.VERSAO else ""
    linhas.append(f"\n<i>{versao}Atualizado em {agora:%d/%m/%Y às %H:%M}</i>")
    # 2026-12-06.5 (dono): pareia ações comuns e deixa cada parada em linha própria.
    acoes = [N.b("🔄 Atualizar", "go:status_editar")]
    if fundo_pausado_ate() > time.time() and completo:
        acoes.insert(0, N.b("▶️ Retomar análises", "go:fundo_retomar"))
    if admin:
        acoes.insert(1, N.b("📊 Tetos de IA", "go:cota"))
    if chrome_fechado and admin:
        acoes.insert(0, N.b("🔑 Abrir o navegador", "go:chrome"))
    elif admin and any(DESCR_SESSAO_STATUS[2] in l or DESCR_SESSAO_STATUS[3] in l for l in linhas):
        acoes.insert(0, N.b("🔑 Entrar no SEI", "go:entrar"))
    isolados = []
    if completo:
        isolados.extend(N.b(f"🛑 Parar {rotulo}", f"go:parar:{chave}")
                        for chave, (rotulo, _, _) in trabalhos.items())
        for conta in contas if admin else ():
            if alvo := AG.TRABALHOS_EM_USO.get(conta):
                tarefa, inicio, execucao = alvo
                if tarefa.ocupada() and tarefa.inicio == inicio and not tarefa.parar:
                    isolados.append(N.b(f"🛑 Parar {AG.CONTAS[conta]['nome'][:14]}", f"go:parar:ia:{conta}:{execucao}"))
    if admin:
        isolados.append(N.b("🛑 Parar TUDO", "ks:pedir"))
    rodape = [N.b("📥 Caixa", "go:caixa"), N.b("🏠 Início", "aj:inicio")]
    botoes = MN.montar_teclado(acoes, isolados=isolados, rodape=rodape)
    if msg_id:
        N.editar(msg_id, "\n".join(linhas), botoes={"inline_keyboard": botoes})
    else:
        N.enviar("\n".join(linhas), html=True, botoes={"inline_keyboard": botoes})


ARQ_FUNDO_PAUSA = N.BASE / "estado" / "_fundo_pausa.json"   # ⏹️ Parar: profundas de fundo pausadas até a rotina


def fundo_pausado_ate():
    try:
        return float(json.loads(ARQ_FUNDO_PAUSA.read_text(encoding="utf-8")).get("ate", 0))
    except Exception:
        return 0.0


def pausar_fundo(ate):
    N._gravar_json_atomico(ARQ_FUNDO_PAUSA, {"ate": ate, "pausado_em": datetime.now().isoformat(timespec="seconds")})


def proxima_rotina(agora=None):
    agora = agora or datetime.now()
    h = N._hm(N.ROTINA_HORA)
    alvo = agora.replace(hour=h.hour, minute=h.minute, second=0, microsecond=0)
    return alvo if alvo > agora else alvo + timedelta(days=1)


def cmd_parar(_):
    """⏹️ Para tudo o que está rodando com o Claude: a tarefa da fila, a profunda contínua e a profunda de fundo,
    e pausa as profundas de fundo até a rotina da noite. Antes só parava a tarefa da fila, e a profunda de fundo
    (que roda fora dela) seguia sem botão para parar (20/10/2026)."""
    parados = ["a recuperação da noite"] if RT.parar_recuperacao() else []
    if RT.parar_rotina():
        parados.append("a rotina da noite")
    for tarefa in (N.tarefa, N.analise_da_fila, *N.vagas_automaticas(), *N.pedidos_extras):
        if nome := tarefa.interromper():
            parados.append(f"a tarefa “{nome}”")
    if RT.MINUC["ativa"]:
        RT.MINUC["parar"] = True
        parados.append("as análises detalhadas em sequência")
    elif RT.FUNDO["atual"]:
        parados.append(f"a análise detalhada de {RT.FUNDO['atual']}")
    ate = proxima_rotina()
    pausar_fundo(ate.timestamp())
    RT.interromper_fundo()
    N.evento("parar", parados=parados, fundo_ate=ate.isoformat(timespec="minutes"))
    texto = (("🛑 Parei " + " e ".join(parados) + ". O que já foi lido ou analisado ficou salvo.\n")
             if parados else "Não havia nada rodando agora.\n")
    texto += (f"🔬 As análises detalhadas automáticas ficam pausadas até as {ate:%H:%M}"
              + (" de amanhã" if ate.date() > datetime.now().date() else "") + ", quando começa a rotina da noite.")
    N.enviar(texto, botoes={"inline_keyboard": [[N.b("▶️ Retomar análises", "go:fundo_retomar")],
                                              [N.b("⏳ Situação", "go:status"), N.b("🏠 Início", "aj:inicio")]]})
    RT.resolver_queda("parar")                   # análise esperando a conexão voltar: não continua


ARQ_KILL = N.BASE / "estado" / "_kill.json"
TRAVADO = "TRAVADO: 🛑 O administrador interrompeu o Já SEI! As tarefas com IA e o acesso ao SEI ficam parados até a liberação."


def _ler_kill():
    from sei_resumo import ler_json_objeto

    try:
        dados = ler_json_objeto(ARQ_KILL)
    except FileNotFoundError:
        return {}
    if not isinstance(dados.get("ativo"), bool) or not isinstance(dados.get("desde", ""), str):
        raise ValueError("_kill.json inválido")
    return dados


def carregar_kill():
    try:
        N.KILL.update(_ler_kill())
    except (OSError, ValueError) as erro:
        N.KILL.update(ativo=True, desde=datetime.now().isoformat(timespec="minutes"), quem="")
        N.evento("erro", etapa="carregar_kill", erro=str(erro))


def gravar_kill(dados=None):
    try:                                         # ordem expressa do administrador: grava mesmo sobre arquivo ilegível
        ARQ_KILL.parent.mkdir(parents=True, exist_ok=True)
        N._gravar_json_atomico(ARQ_KILL, N.KILL if dados is None else dados)
    except (OSError, ValueError) as erro:
        N.evento("erro", etapa="gravar_kill", erro=str(erro))
        N.enviar("⚠️ Não consegui salvar o bloqueio do Já SEI! Confira o arquivo _kill.json antes de reiniciar.",
                 chat=N.CHAT_ID)
        return False
    return True


def processos_filhos():
    """PIDs de todos os descendentes do robô (Claude, sei_caixa, sei_preparar, driver do Playwright), lidos do /proc.
    O Chrome do SEI roda num escopo próprio do systemd e não entra aqui."""
    import os
    pais = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/stat") as f:
                    pais[int(d)] = int(f.read().rsplit(")", 1)[1].split()[1])
            except Exception:
                pass
    filhos, fila = [], [os.getpid()]
    while fila:
        p = fila.pop()
        novos = [c for c, pai in pais.items() if pai == p]
        filhos += novos
        fila += novos
    return filhos


def varredura_rodando():
    """Algum sei_caixa.py (do robô, órfão ou do terminal) está coletando agora? O --ping, as
    imagens e a leitura de escaneados (só arquivos locais, sem Chrome) não contam."""
    import os
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/cmdline", "rb") as f:
                    args = f.read().decode(errors="replace").split("\0")
            except Exception:
                continue
            if any(a.endswith("sei_caixa.py") for a in args) and not {"--ping", "--mais-imagens", "--ocr-local", "--ocr-local-lista"} & set(args):
                return True
    return False


def matar_filhos():
    """SIGINT primeiro (o sei_caixa encerra salvando o que já coletou); depois de 10 s, SIGKILL no que sobrou."""
    import os
    alvos = processos_filhos()
    for p in alvos:
        try:
            os.kill(p, signal.SIGINT)
        except Exception:
            pass
    for _ in range(10):
        time.sleep(1)
        alvos = [p for p in alvos if os.path.exists(f"/proc/{p}")]
        if not alvos:
            break
    for p in alvos:
        try:
            os.kill(p, signal.SIGKILL)
        except Exception:
            pass
    return len(processos_filhos()) == 0


def finalizar_tudo():
    """🛑 Kill switch: para a tarefa, a rotina desta noite, as profundas (contínua e de fundo), a leitura do Diário,
    as perguntas pendentes de retomada e queda de conexão, e mata todo processo filho do robô (inclusive
    varredura órfã). Fica travado até o administrador liberar: nada de Claude nem de SEI, nem automático nem
    pedido. Consultar a caixa, os cartões e os documentos já baixados continua funcionando."""
    N.KILL.update(ativo=True, desde=datetime.now().isoformat(timespec="minutes"), quem=str(N.chat_atual()))
    RT.parar_recuperacao()
    gravar_kill()
    N.ATUAL.chat = N.CHAT_ID
    etapa = RT.ROTINA.get("etapa", "") if RT.ROTINA.get("em_curso") else ""
    if RT.ROTINA.get("em_curso"):
        RT.gravar_rotina(em_curso=False, etapa="fim", parou_em=etapa)
    RT.RETOMADA["escolhido"] = RT.RECUPERACAO["escolhido"] = True
    for menu in (RT.RETOMADA, RT.RECUPERACAO):
        if menu.get("msg"):
            trocar_botoes(menu["msg"], {"inline_keyboard": []})
    for vaga in (N.tarefa, N.analise_da_fila, *N.vagas_automaticas(), *N.pedidos_extras):
        vaga.interromper(signal.SIGKILL)
    RT.MINUC["parar"] = True
    D.DOM["parar"] = True
    RT.FUNDO["parado"] = True
    nome = N.tarefa.nome
    RT.resolver_queda("parar")
    limpo = matar_filhos()
    FP.esvaziar()
    N.evento("kill", etapa="finalizar", rotina=etapa, tarefa=nome, limpo=limpo)
    N.enviar("🛑 <b>Interrompi tudo</b>\n\n"
           + (f"• Tarefa: {N.h_(nome)}\n" if nome else "")
           + (f"• Rotina desta noite encerrada (estava em {RT.ETAPAS_ROTINA.get(etapa, etapa)})\n" if etapa else "")
           + "• Análises detalhadas, leitura do Diário Oficial e programas do Claude e do SEI encerrados"
           + ("" if limpo else " (algum processo não respondeu; confira no /status)") + "\n\n"
           "🔒 As tarefas com IA e o acesso ao SEI ficam parados até você liberar. "
           "A consulta da caixa e dos cartões continua.", html=True, chat=N.CHAT_ID,
           botoes={"inline_keyboard": [[N.b("🔑 Liberar o Já SEI!", "ks:liberar")], [N.b("⏳ Situação", "go:status")]]})


def liberar_kill():
    if not N.KILL["ativo"]:
        N.enviar("O Já SEI! não está travado; não há nada a liberar.", chat=N.CHAT_ID)
        return
    liberado = dict(N.KILL, ativo=False, desde="", quem="")
    if gravar_kill(liberado) is False:
        return
    N.KILL.update(liberado)
    N.tarefa.parar, RT.MINUC["parar"], D.DOM["parar"] = False, False, False
    RT.FUNDO.pop("parado", None)
    N.evento("kill", etapa="liberar")
    N.enviar("🔑 <b>Já SEI! liberado.</b> As tarefas automáticas voltam no horário de sempre. A rotina desta noite não "
           "recomeça sozinha; se quiser, toque em 🌙 Rotina da noite e mande rodar agora.", html=True, chat=N.CHAT_ID,
           botoes={"inline_keyboard": [[N.b("🌙 Rotina da noite", "go:rotina"), N.b("🏠 Início", "aj:inicio")]]})


# 2026-12-04.11 (dono): cada confirmação só vale uma vez e só para o chat que a abriu.
CONFIRMACOES_PARAR = {}
CONFIRMACOES_PARAR_TRAVA = threading.Lock()


def botao_kill(resto, msg_id=None):
    chat = N.chat_atual()
    if US.nivel_de(chat) != "admin":
        return
    acao, _, token = resto.partition(":")
    if acao in ("pedir", "sim"):  # confirmações antigas ganham as duas opções atuais
        if N.KILL["ativo"]:
            N.enviar(f"🔒 Já estou travado desde as {N.KILL['desde'][11:16]}.",
                     botoes={"inline_keyboard": [[N.b("🔑 Liberar o Já SEI!", "ks:liberar")]]})
            return
        token = uuid.uuid4().hex[:16]
        with CONFIRMACOES_PARAR_TRAVA:
            CONFIRMACOES_PARAR[chat] = token
        N.enviar("🛑 <b>Parar TUDO?</b>\n\n"
                 "🛑 <b>Sim, parar tudo</b> interrompe as tarefas, a rotina da noite, a recuperação e as análises. "
                 "As detalhadas automáticas ficam pausadas até a rotina da noite.\n\n"
                 "🔒 <b>Parar e travar</b> também encerra a leitura do Diário Oficial e impede o uso do SEI "
                 "e das IAs até você liberar. O que já foi gravado fica salvo.",
                 html=True, botoes={"inline_keyboard": [[N.b("🛑 Sim, parar tudo", f"ks:parar:{token}")],
                                                        [N.b("🔒 Parar e travar", f"ks:travar:{token}")],
                                                        [N.b("✖️ Cancelar", f"ks:cancelar:{token}")]]})
    elif acao in ("parar", "travar", "cancelar"):
        with CONFIRMACOES_PARAR_TRAVA:
            vigente = bool(token) and CONFIRMACOES_PARAR.get(chat) == token
            if vigente:
                CONFIRMACOES_PARAR.pop(chat, None)
        if not vigente:
            N.enviar("Essa confirmação já terminou.", botoes={"inline_keyboard": [[N.b("⏳ Situação", "go:status")]]})
            return
        if acao == "cancelar":
            cmd_status(msg_id=msg_id)
            return
        if msg_id:
            N.editar(msg_id, "🛑 Interrompendo tudo…", botoes=None)
        if acao == "parar":
            cmd_parar("")
        else:
            N.em_thread(finalizar_tudo)
    elif acao == "liberar":
        liberar_kill()


def cmd_meus_processos(msg_id=None):
    """Caixa com o filtro 🙋 Atribuídos a mim. Antes era a busca pela matrícula em todas as colunas, que trazia
    também os processos em que a pessoa só tinha removido a atribuição ("Sem atribuição: removida por …")."""
    eu = US.quem_sou(N.chat_atual())
    if not eu["matricula"] and not eu["nome"]:
        MN.perguntar("matricula")
        return
    cmd_caixa("/caixa @meus", msg_id=msg_id)


def da_propria_caixa():
    """📊 Estatísticas: quem não é o administrador só vê a caixa em que trabalha (a ativa precisa ser dela)."""
    chat = N.chat_atual()
    if chat == N.CHAT_ID or sei_unidades.ativa() in US.unidades_do_chat(chat):
        return True
    US.avisar_bloqueio()
    return False


def cmd_estatisticas_unidade(dias=30, msg_id=None):
    """Números da caixa somados, sem comparar servidores (30/11, pedido do dono)."""
    if not da_propria_caixa():
        return
    try:
        corpo = N.modulo_resumo().desempenho_unidade(dias)
    except Exception as e:
        corpo = "❌ Não consegui montar as estatísticas da caixa. Tente de novo; se o erro continuar, avise o administrador." + detalhe_erro(str(e))
    botoes = {"inline_keyboard": [[N.b(("✅ " if dias == d else "") + f"{d} dias", f"du:{d}") for d in (7, 30, 90)],
                                  [N.b("◀️ Estatísticas", "aj:estatisticas"), N.b("🏠 Início", "aj:inicio")]]}
    if msg_id:
        N.editar(msg_id, corpo, botoes=botoes)
    else:
        N.enviar(corpo, html=True, botoes=botoes)


def cmd_meu_desempenho(dias=30, msg_id=None):
    if not da_propria_caixa():
        return
    mat = US.matricula_de(N.chat_atual())
    if not mat:                                  # não pergunta aqui: digitar a matrícula de um colega mostraria as ações dele
        N.enviar("👤 A sua matrícula do SEI ainda não está no cadastro. Peça ao administrador para incluí-la; "
                 "depois as suas estatísticas aparecem aqui.", html=True,
                 botoes={"inline_keyboard": [[N.b("🏠 Início", "aj:inicio")]]})
        return
    try:
        corpo, _ = N.modulo_resumo().desempenho_mensagem(dias, mat)
    except Exception as e:
        corpo = "❌ Não consegui montar o seu desempenho. Tente de novo; se o erro continuar, avise o administrador." + detalhe_erro(str(e))
    botoes = {"inline_keyboard": [[N.b(("✅ " if dias == d else "") + f"{d} dias", f"md:{d}") for d in (7, 30, 90)],
                                  [N.b("◀️ Estatísticas", "aj:estatisticas"), N.b("🏠 Início", "aj:inicio")]]}
    if msg_id:
        N.editar(msg_id, corpo, botoes=botoes)
    else:
        N.enviar(corpo, html=True, botoes=botoes)


ROTULO_SIT = {"normal": "normal", "cancelado": "❌ cancelado", "sigiloso": "🔒 sigiloso",
              "sem_assinatura": "✍️ sem assinatura", "sem_acesso_assinado": "🔒 assinado, sem acesso"}


@FP.pesado("diagnóstico da árvore", processo=lambda texto: texto, comando="/arvore")
def cmd_arvore(texto):
    nums = N.numeros_do_texto(texto)
    if not nums:
        N.enviar("ℹ️ Mande o número do processo: /arvore <número>. Mostro o que a árvore do SEI informa de cada documento "
               "(cancelado, sem assinatura, sem acesso), sem abrir nenhum.")
        return
    painel = N.Painel(f"Árvore de {nums[0]}", "📋")
    painel.atualizar(None, etapa="Abrindo o processo no SEI (sem abrir documentos)…", forcar=True)

    def fim(codigo, ultimas):
        arq = next((l.split("ARQUIVO:", 1)[1].strip() for l in ultimas if l.startswith("ARQUIVO:")), "")
        if any(l.startswith("NAO_VISUALIZADO") for l in ultimas):
            painel.concluir("Não abri: o processo ainda não foi visualizado na caixa (em vermelho), e abrir "
                            "registraria o recebimento no SEI. Abra-o no SEI primeiro e peça de novo.", "🔴")
            return
        if codigo != 0 or not arq or not Path(arq).exists():
            painel.concluir("Não consegui ler a árvore do processo. Tente de novo em alguns minutos."
                            + detalhe_erro(f"Código {codigo}\n" + "\n".join(ultimas[-4:])[-500:]), "⚠️")
            return
        docs = json.loads(Path(arq).read_text(encoding="utf-8"))
        from collections import Counter
        cont = Counter(d.get("situacao", "?") for d in docs)
        topo = (f"📋 <b>Árvore do processo</b>\n\n{N.identificacao_processo(nums[0])}\n\n"
                f"📎 {N.plural(len(docs), 'documento')}\n"
                + "\n".join(f"{ROTULO_SIT.get(k, k)}: <b>{v}</b>" for k, v in cont.most_common()))
        itens = [f"{ROTULO_SIT.get(d.get('situacao'), d.get('situacao'))}\n{N.sem_tags_h(d.get('texto', ''))}"
                 + (f"\n📍 {N.h_(d['sigla'])}" if d.get("sigla") else "")
                 for d in docs if d.get("situacao") != "normal"]
        linhas = [N.modulo_resumo().limitar_itens(topo + "\n\n<b>Fora do normal</b>", itens, 3800, separador="\n\n")
                  if itens else topo]
        painel.concluir(f"Árvore lida: {N.plural(len(docs), 'documento')}. O resumo está na mensagem abaixo.")
        N.enviar("\n".join(linhas), html=True)
        N.enviar_arquivo(arq, "📎 Detalhes de cada documento (ícones, caneta, cor). Se algo estiver errado, "
                            "mande este arquivo para o Claude ajustar a leitura.")

    N.rodar_em_segundo_plano("diagnóstico da árvore", [N.PY, "sei_caixa.py", "--arvore", nums[0]], fim, painel=painel)


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
