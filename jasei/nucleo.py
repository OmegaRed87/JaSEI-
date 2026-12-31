"""jasei/nucleo.py - parte do robô do Já SEI! separada do sei_bot.py.
O que ainda mora no sei_bot.py é chamado por B.nome; o de outros módulos, pelo alias deles."""
from collections import deque
from contextlib import contextmanager
import functools
import fcntl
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
import weakref
from datetime import date, datetime, timedelta
from pathlib import Path



# IPv4 primeiro (22/10/2026): nesta rede o IPv6 até o Telegram não responde (SYN sem resposta), e cada conexão
# esperava o tempo limite inteiro antes de tentar o IPv4. O robô levava minutos para ligar e os botões demoravam.
_getaddrinfo_original = socket.getaddrinfo


def _ipv4_primeiro(*args, **kwargs):
    return sorted(_getaddrinfo_original(*args, **kwargs), key=lambda r: r[0] != socket.AF_INET)


socket.getaddrinfo = _ipv4_primeiro
BASE = Path.home() / "sei_coleta"
PY = str(Path.home() / "sei-venv" / "bin" / "python")

# Arquivos sensíveis ficam FORA da pasta do projeto, em ~/.config/sei_coleta/ (permissão só sua): o Claude
# Code trabalha dentro de ~/sei_coleta e não deve enxergá-los. Na primeira vez, são movidos sozinhos.
PRIVADO = Path.home() / ".config" / "sei_coleta"


def arquivo_privado(nome, nome_antigo=None):
    import os
    import shutil
    novo, antigo = PRIVADO / nome, BASE / (nome_antigo or nome)
    try:
        PRIVADO.mkdir(parents=True, exist_ok=True)
        os.chmod(PRIVADO, 0o700)
        if antigo.exists() and not novo.exists():
            shutil.move(str(antigo), str(novo))
            print(f"(segurança) {antigo.name} movido para {novo}")
        if novo.exists():
            os.chmod(novo, 0o600)
    except Exception as e:
        print(f"(não consegui proteger {nome}: {e})")
        return antigo if antigo.exists() else novo
    return novo


def _gravar_json_atomico(caminho, dados, modo=0o600, indent=None):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    _gravar_texto_atomico(caminho, json.dumps(dados, ensure_ascii=False, indent=indent), modo)


@contextmanager
def acompanhar_subprocesso(proc):
    atual = tarefa_atual()
    with atual.trava:
        atual.acompanhados[id(proc)] = proc
        if atual.proc is None:
            atual.proc = proc
        interrompida = (atual.ocupada() and atual.parar) or KILL["ativo"]
    try:
        if interrompida:
            raise InterruptedError("O pedido foi interrompido.")
        yield proc
    finally:
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            proc.stdout.close()
        finally:
            with atual.trava:
                atual.acompanhados.pop(id(proc), None)
                if atual.proc is proc:
                    atual.proc = next(iter(atual.acompanhados.values()), None)


def _gravar_texto_atomico(caminho, texto, modo=0o600):
    temporario = caminho.with_name(f".{caminho.name}-{uuid.uuid4().hex}.tmp")
    try:
        temporario.write_text(texto, encoding="utf-8")
        temporario.chmod(modo)
        os.replace(temporario, caminho)
    finally:
        temporario.unlink(missing_ok=True)


CONFIG = arquivo_privado("telegram.json", ".telegram.json")
try:
    VERSAO = (BASE / "VERSAO.txt").read_text(encoding="utf-8").strip()
except Exception:
    VERSAO = ""
MANTER_SESSAO_MIN = 20          # a cada N minutos sem tarefa, confere a sessão do SEI (0 = desliga)
ENTRAR_SOZINHO = True           # sessão caiu e há credencial guardada (sei_credencial.py): o robô entra de novo

# Análise pelo Claude Code (usa o limite do seu plano; não usa a API da Anthropic).
ANALISE_ATIVA = True            # False = desliga /analisar e a análise automática
LEITURA_USO_MIN = 30            # 2026-12-08 (dono): intervalo da leitura de uso das contas (0 desliga)
IA_RELER_DEBITO = 0.02          # 2026-12-09 (dono): débito acumulado (ou folga mínima) para reler uso sob demanda
AGY_CONTA = "agy"
AGY_MEMORIA = "2G"
AGY_PRAZO_S = 2700
# Terminal só para ler (o Hydrogen aborta sem grep; comando fora da lista derruba a análise). Fora de propósito:
# sed, awk, find, xargs, python, bash/sh, env, curl, wget, nc — executam outros programas ou abrem rede.
AGY_COMANDOS = ("grep", "rg", "ls", "head", "tail", "wc", "cat", "echo", "printf", "sort", "uniq", "cut", "tr",
                "pwd", "stat", "file", "du", "test", "true")
ANALISAR_APOS_VARRER = True     # /varrer <um processo> sem análise (ou com andamento novo) já analisa
ANALISAR_APOS_VARREDURA = True  # /varrer (caixa inteira): ao terminar, já analisa novidades e pendentes
CONFERENCIA_LEVE_HORARIOS = ["09:00", "11:00", "13:00", "15:00", "17:00", "19:00"]   # 2026-11-09.5: de 2 em 2 horas, dias úteis: lê só a

                                        # lista da caixa (GEREST e depois as outras unidades) e coleta o que mudou (conferencia_leve);
                                        # é a única varredura rápida agendada (a completa da madrugada abre só quem se mexeu)
                                        # [] desliga. Ex.: ["10:00", "12:30", "16:00"]
CONFERENCIA_LEVE_TOLERANCIA_MIN = 60    # robô ocupado no horário: tenta de novo até N min depois
TRIAGEM_NA_LEVE = True          # 2026-11-12.4: a verificação de 2 em 2 h faz a triagem inicial dos processos que chegaram

                                # sem análise nenhuma (do que se trata e o que se pede, sem decidir; usa o plano). A leitura
                                # completa continua na rotina da noite. Só na caixa da GEREST. False = nada de Claude de dia
# Rotina noturna: varredura completa + análise + revisão das saídas (só aparece para o administrador)
ROTINA_ATIVA = True
ROTINA_HORA = "20:00"           # 23/12/2026 (dono): começa às 20h (era 22:00; passa por mais de uma janela de 5 h)…
ROTINA_FIM = "07:00"            # …e trabalha até as 7h (22/12/2026, dono; era 6h. Para de pegar processo novo depois disso)
ROTINA_DIURNA_INICIO = "08:00"  # rotina diurna: fora da noturna, das 8h às 20h. Regras independentes:
ROTINA_DIURNA_FIM = "19:59"     # 2026-10-30.1: de dia, nenhuma análise automática (só pedidos e a conferência leve).
DIAS_PRIORIDADE_MEDIA = 500     # 2026-12-04 (dono): processos normais com >= 500 dias na unidade passam a prioridade média

# Regra geral (sempre, em qualquer horário): limite esgotado bloqueia; limite semanal previsto para o dia vale para
# todo uso automático; reta final libera tudo. Fora das duas rotinas (ex.: 7h–8h) só a regra geral vale.
ROTINA_DIAS = tuple(range(7))   # 11/12/2026 (dono): todas as noites, inclusive fim de semana e feriado. Antes, 2026-11-27.6: domingo a quinta às 22h (as noites antes dos dias úteis). Dia em que a rotina COMEÇA: 0 = segunda … 4 = sexta. Com a rotina à meia-noite,

                                # são as mesmas noites que antecedem os dias úteis — às 20:00 elas começavam na
                                # véspera (domingo a quinta). Mudar ROTINA_HORA de lado da meia-noite move isto junto.
JANELA_CLAUDE_H = 5
# 13/12/2026 (dono): teto da janela para pedidos de servidor e automação do piloto.
TETO_JANELA_HUMANO = 0.99
# 26/12/2026 (dono): 60 % de dia e 90 % à noite em todas as contas, inclusive perto da virada semanal.
TETO_JANELA_AUTO_NOITE = 0.90
TETO_JANELA_AUTO_DIA = 0.60
# 13/12/2026 (dono): rampa semanal da automação e teto da conta compartilhada fora da reta.
RAMPA_INICIO = 0.15
RAMPA_FIM = 0.85
TETO_SEMANA_AUTO_CONTA = {"conta2": 0.65}
CLASSES_GERCON_ORCAMENTO = ("Orçamento: elaboração a partir de projeto", "Orçamento: análise/aprovação",
                            "Orçamento: atualização de data-base / revisão",
                            "TR / ETP / ECO / Projeto Básico / instrução de licitação")   # 2026-11-11: é dinheiro público
# 26/12/2026 (dono): a análise geral decide se pede a detalhada; estas classes valem só para as análises sem essa decisão.
CLASSES_PROFUNDA_AUTO = (
    "Análise/aprovação de projeto", "Vistoria / laudo técnico",
    "Diligência de órgão de controle", "Órgão de controle (TCU, CGM, CGU, TCM-GO, Câmara)", "Aditivo / reprogramação contratual",
    *CLASSES_GERCON_ORCAMENTO, "Elaboração de estudo, projeto ou termo de referência",
)
PEDIDOS_PARALELOS = 2
MINUTAS_PARALELAS = 3
# 24/12/2026 (dono): análises a mais, ao mesmo tempo que a principal, de noite e de dia, cada uma em outra conta.
# Medido em 24/12: 200 a 675 MB por análise e 3,9 GB livres no pior momento da varredura. 0 desliga.
ANALISES_EXTRAS = 4                    # 24/12/2026 (dono): até 5 contas ao mesmo tempo; com a principal, à noite
ANALISES_EXTRAS_DIA = 3                # de dia: com a de fundo são 4, e a quinta conta fica para os pedidos das pessoas
ANALISES_EXTRAS_MEMORIA_MB = 2000   # memória livre exigida para começar cada uma
INTERNET_NA_PROFUNDA = True     # 🔬 WebFetch de domínios oficiais na análise profunda
RETA_FINAL_H = 10
LENTO_SEG = 3
CLAUDE_LOGIN = "email"
PP_JANELA_PADRAO = 0.08  # estimativa para exibir a contabilidade do Claude


ACOMP_ATIVO = True
RELATORIO_ATIVO = True          # 📊 relatório semanal em PDF (Tufte) para a gestão: semana anterior, de segunda a domingo
RELATORIO_DIA = 0               # 0 = segunda-feira
RELATORIO_HORA = "05:00"        # vai para o administrador e para quem estiver marcado em 👥 Usuários › 📊
SERVIDORES_DONO_ATIVO = True
RELATORIO_DIARIO_ATIVO = True   # 📅 relatório diário (mensagem; PDF só a pedido): chegadas, saídas (a resposta estava correta?) e o
RELATORIO_DIARIO_HORA = "06:00" # que a unidade fez entre as duas últimas varreduras; vai para o administrador e para quem

                                # estiver marcado em 👥 Usuários › 📅. Só em dia útil (seg–sex, fora dos feriados): na
                                # segunda vai a sexta. Sem varredura nova num dia útil, avisa uma vez só.
RELATORIO_MENSAL_ATIVO = True   # 🗓️ mensal (PDF): o mês anterior, no 1º dia útil do mês, junto com o diário
RELATORIO_CAIXAS_ADMIN = ("DIRPPO",)  # 2026-12-07.4 (dono): além da padrão, caixas com relatórios mesmo sem chefia cadastrada
RELATORIO_ANUAL_ATIVO = True    # 📆 anual (PDF): o ano anterior, no 1º dia útil a partir de 2 de janeiro
RELATORIO_DIARIO_ESPERA_MIN = 90    # varredura ainda rodando no horário: espera até N min por ela antes de mandar
MENSAGEM_DO_DIA_ATIVA = True        # aprovada pelo dono em 29/11 (com gênero do cadastro)
MENSAGEM_DO_DIA_HORA = "07:00"
MIDIA_JUNTO_NO_DIA = "2026-11-30"   # dono (29/11): só nesse dia, vídeo institucional + figurinha depois da mensagem

# 🧭 Avaliação semanal dos agentes (2026-10-26.2): uma por fim de semana,
# um agente de planejamento lê os logs da semana e sugere melhorias (só sugere; /melhorias roda na hora)
MELHORIA_ATIVA = True
MELHORIA_DIA = 5                # sábado; se não der, no domingo
MELHORIA_HORA = "13:15"
MELHORIA_ATE = "23:30"          # horário limite para começar a avaliação
TIMEOUT_MELHORIA_MIN = 60
ACOMP_HORAS = ("07:15", "13:00", "18:00")   # verificações automáticas (só avisa se houver andamento novo)
ACOMP_DIAS = (0, 1, 2, 3, 4)                # segunda a sexta
ALERTA_USO_MIN = 30             # alerta ao administrador quando outro usuário começa a usar o robô (uma vez a cada

                                # N min de uso contínuo por pessoa). Detalhes em 🛡️ Administração → 📜 Atividade. 0 desliga.
ACOMP_FRESCO_MIN = 120                      # processo conferido no SEI há menos que isto (ex.: pela varredura) não é reaberto
ROTINA_REVISOES_SAIDA = 0       # por noite: saídas novas verificadas (cada uma usa o Claude, modelo padrão); 0 = todas
ROTINA_SEI_TENTATIVAS = 6        # SEI fora do ar no início da rotina: tenta de novo a cada 10 min, até N vezes
RECUPERAR_ATE = "18:00"          # noite perdida (robô fora do ar): de dia, roda a varredura e a análise até este horário
RETOMAR_AUTO_MIN = 15           # reinício no meio da rotina: sem resposta ao menu do administrador, continua sozinho em N min
ROTINA_ESPERA_LIMITE_MIN = 10   # limite do plano do Claude atingido: tenta de novo a cada N minutos, até ROTINA_FIM
TIMEOUT_ANALISE_MIN = 20        # tempo máximo de uma análise (de um processo ou de um lote)
TIMEOUT_PROFUNDA_MIN = 40       # tempo máximo da análise MINUCIOSA (Opus, com conferência técnica e internet): em
MINUCIOSA_LOTE_ITENS = 25       # 13/12/2026 (dono): máximo de documentos e folhas pendentes por rodada.

                                # 22/10/2026 a de 26.18.000003030-5 passou dos 20 min e foi interrompida sem gravar,
                                # perdendo o trabalho. A profunda tem teto próprio; as demais seguem em 20.
LOTE_ANALISE = 20               # /analisar: processos sem análise por chamada ao Claude Code
CLAUDE_BIN = ""                 # vazio = procurar o comando "claude" sozinho (veja achar_claude)

# Diário Oficial do Município de Goiânia (DOM), pelo sei_dom.py (2026-10-16.1)
DOM_ATIVO = True                # a partir de DOM_INICIO procura a edição do dia sem parar, até achar, e avisa o administrador
DOM_INICIO = "08:00"            # achou: só volta a procurar no dia seguinte, a partir deste horário
DOM_FIM = "20:00"               # leitura automática que parou: insiste até este horário e depois avisa
DOM_MINUTOS = 5                 # de quanto em quanto tempo procura a edição do dia, até ela sair
DOM_RETOMAR_MINUTOS = 20        # leitura automática que parou (limite do plano, falha): intervalo entre as tentativas
DOM_LER_SOZINHO = True          # quando a edição sai, o Claude lê o Diário INTEIRO e manda o que importa (usa o plano)
DOM_HORARIOS_FIXOS = ("12:00", "20:00")   # 2026-10-31.1: sábado, domingo e feriado: procura a edição só nestes horários
DOM_FIXOS_TOLERANCIA_MIN = 60   # busca do horário fixo que falhou (rede, site): tenta de novo até N min depois
DOM_TIMEOUT_MIN = 12            # tempo máximo de cada parte da leitura

# O Claude Code roda sem terminal (Bash) nem internet: só lê os arquivos e grava o analise.json.
# Assim ele não tem como chegar ao Chrome nem ao SEI, mesmo por engano.
FERRAMENTAS_CLAUDE = ["Read", "Grep", "Glob", "Write", "Edit"]
FERRAMENTAS_BLOQUEADAS = ["Bash", "WebFetch", "WebSearch"]

# 2026-11-05.8 (barreira contra ordens escondidas nos documentos): as ferramentas de arquivo NÃO vão mais em
# --allowedTools sem caminho. Assim o Claude só lê e grava dentro da pasta em que roda (BASE; a pergunta também lê
# normas/ e caixa/ por --add-dir) e as regras deny do .claude/settings.json valem lá dentro. Fora dela (ex.:
# ~/.claude, ~/.bashrc, os serviços do Pi, o Clotildo) tudo é negado: testado em 05/11/2026 com claude -p.
# A profunda só pode usar WebFetch nos domínios oficiais listados abaixo.
DOMINIOS_WEB = ["*.gov.br", "*.leg.br", "*.jus.br", "*.mp.br", "*.edu.br", "*.def.br", "normas.com.br", "*.normas.com.br",
                "abnt.org.br", "*.abnt.org.br", "confea.org.br", "*.confea.org.br", "crea-go.org.br", "*.crea-go.org.br",
                "cbic.org.br", "*.cbic.org.br"]

# Chamadas enxutas: sem as conexões do claude.ai da conta (Gmail, Agenda, Drive, Docs) e sem a lista de habilidades
# e comandos (as instruções do robô vão em texto, não como /comando). No teste de 20/10/2026 o contexto fixo de
# uma chamada caiu de 20,9 mil para 12,3 mil tokens. Não muda o modelo nem a profundidade das análises.
# 2026-10-23.1: sem o plugin claude-mem (instalado na conta em 23/10). Os ganchos dele não obedecem ao
# --strict-mcp-config: injetariam contexto (+3,7 mil tokens no teste), gravariam os processos do SEI na base dele
# e fariam chamadas extras ao Claude na mesma conta. Nas sessões de terminal do Gustavo ele continua ligado.
# 2026-11-02.1: também sem superpowers, ponytail e obsidian (instalados na conta em 02/11). Os ganchos de início de
# sessão deles injetariam instruções próprias em toda análise (estilo e cota); continuam ligados no terminal.
PLUGINS_FORA_DO_ROBO = ["claude-mem@thedotmack", "superpowers@claude-plugins-official",
                        "ponytail@ponytail", "obsidian@obsidian-skills",
                        "mattpocock-skills@claude-plugins-official"]   # 29/12/2026: atualiza sozinho e pode ganhar ganchos
# 2026-12-01.3: sem o CLAUDE.md pessoal das contas (~/.claude*/CLAUDE.md, regra de "supervisor" das sessões do dono);
# o CLAUDE.md do projeto continua. Testado com claude -p: excluído não entra no contexto, o do projeto entra.
CLAUDE_MD_PESSOAIS = sorted(str(p) for p in Path.home().glob(".claude*/CLAUDE.md")) or [str(Path.home() / ".claude/CLAUDE.md")]
CLAUDE_ENXUTO = ["--strict-mcp-config", "--disable-slash-commands",
                 "--settings", json.dumps({"enabledPlugins": {p: False for p in PLUGINS_FORA_DO_ROBO},
                                           "claudeMdExcludes": CLAUDE_MD_PESSOAIS})]
NUMERO = re.compile(r"(?<!\d)\d[\d.\-/]{11,22}\d(?!\d)")   # com ou sem pontuação


def numeros_do_texto(texto):
    """Números de processo no texto, com ou sem pontuação, no formato do SEI e sem repetição.
    25180000039803 e 25.18.000003980-3 viram 25.18.000003980-3."""
    vistos, saida = set(), []
    for bruto in NUMERO.findall(texto):
        d = so_digitos(bruto)
        if len(d) == 14:
            num = f"{d[:2]}.{d[2:4]}.{d[4:13]}-{d[13]}"
        elif len(d) == 13:                  # segundo grupo com um dígito: 23.6.000004557-1
            num = f"{d[:2]}.{d[2]}.{d[3:12]}-{d[12]}"
        elif re.fullmatch(r"\d{2}\.\d{1,2}\.\d{9}-\d", bruto):
            num = bruto
        else:
            continue
        if d not in vistos:
            vistos.add(d)
            saida.append(num)
    if not saida and re.fullmatch(r"[\d\s.\-/]+", texto.split(maxsplit=1)[-1] if texto.startswith("/") else texto):
        d = so_digitos(texto)                     # número digitado com espaços: "2518 0000 0398 03"
        if len(d) == 14:
            saida.append(f"{d[:2]}.{d[2:4]}.{d[4:13]}-{d[13]}")
        elif len(d) == 13:
            saida.append(f"{d[:2]}.{d[2]}.{d[3:12]}-{d[12]}")
    return saida


_MODULO_LIDO_EM = {}
_MODULO_RELOAD_TRAVA = threading.RLock()


def _recarregar(modulo):
    """Adia atualizações em uso pela rotina e serializa recargas fora dela.
    Módulos com unidade dinâmica só precisam ser recarregados quando o arquivo muda."""
    import importlib
    with _MODULO_RELOAD_TRAVA:
        if RT.ROTINA.get("em_curso") or RT.ROTINA.get("analisando_caixas") or RT.ROTINA.get("recuperacao_em_curso"):
            return modulo
        dinamicos = {"sei_resumo", "sei_relacionados", "sei_relatorio", "sei_relatorio_diario", "sei_relatorio_periodo",
                     "sei_relatorio_conferencia", "sei_calculos", "sei_dwg", "sei_normas", "sei_busca"}
        unidade = None if modulo.__name__ in dinamicos else sei_unidades.ativa()
        try:
            marca = (os.stat(modulo.__file__).st_mtime_ns, unidade)
        except (OSError, AttributeError, TypeError):
            return importlib.reload(modulo)
        if _MODULO_LIDO_EM.get(modulo.__name__) != marca:
            modulo = importlib.reload(modulo)
            _MODULO_LIDO_EM[modulo.__name__] = marca
        return modulo


def modulo_resumo():
    import importlib, sei_resumo
    return _recarregar(sei_resumo)     # pega a versão mais nova sem reiniciar o robô


def carregar_config():
    if not CONFIG.exists():
        print(f"Crie {CONFIG} com {{\"token\": \"...\", \"chat_id\": 0}} (veja o topo deste arquivo).")
        sys.exit(1)
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    return cfg["token"], int(cfg.get("chat_id") or 0)


TOKEN, CHAT_ID = carregar_config()          # CHAT_ID = administrador (você)
ATUAL = threading.local()                     # chat da pessoa que está sendo atendida nesta thread


def dia_com_expediente(d):
    """Dia útil com expediente: sem feriado nem ponto facultativo (inclusive os lidos no Diário Oficial, 26/11)."""
    try:
        import sei_relatorio
        return sei_relatorio.dia_util(d)
    except Exception:
        return d.weekday() < 5


ROTINA_FERIADOS = True          # 11/12/2026 (dono): a rotina roda também na véspera de feriado e de ponto facultativo


def noite_de_expediente(noite):
    """A noite tem rotina pelo calendário: sempre, com ROTINA_FERIADOS; senão só antes de dia com expediente."""
    return ROTINA_FERIADOS or dia_com_expediente(dia_util_da_noite(noite))


def dia_util_da_noite(noite):
    """2026-11-27.6: a rotina que começa antes da meia-noite (22h) trabalha para o dia seguinte: a de domingo serve a
    segunda; a de véspera de feriado não roda. Com a rotina depois da meia-noite, é o próprio dia."""
    return noite + timedelta(days=1) if _hm(ROTINA_HORA) > _hm(ROTINA_FIM) else noite




def chat_atual():
    return getattr(ATUAL, "chat", None) or CHAT_ID


def pedido_do_admin():
    """2026-12-01.5 (dono): trabalho que nasceu de mensagem ou botão do administrador no Telegram (também na thread
    e na fila de pedidos que ele abriu)."""
    return bool(getattr(ATUAL, "pedido_admin", False))


def chat_de_ia():
    # 2026-12-06.8 (dono): o destino dos avisos automáticos não é o autor do pedido.
    chat = chat_atual()
    if (getattr(ATUAL, "rotina", False) or
            getattr(ATUAL, "fila_da_noite", False) and not pedido_do_admin() or
            chat == CHAT_ID and not pedido_do_admin()):
        return 0
    return chat


def env_unidade(sigla=None):
    """Ambiente dos scripts (sei_caixa, sei_planilha, sei_docs…): a pasta da unidade vai em SEI_UNIDADE."""
    return {**os.environ, "SEI_UNIDADE": sigla or sei_unidades.ativa()}


def cwd_claude(sigla=None):
    """Pasta em que o Claude Code roda as análises: a da unidade; GEREST = BASE."""
    return sei_unidades.raiz(sigla) if (sigla or sei_unidades.ativa()) != sei_unidades.PADRAO else BASE


def em_thread(funcao, *args, _entregar_tarefa=False, **kwargs):
    """Thread que continua respondendo para a mesma pessoa que pediu, na mesma caixa (unidade)."""
    chat = chat_atual()
    unidade = sei_unidades.ativa()

    atual = tarefa_atual()
    dona = _entregar_tarefa and atual.dono is threading.current_thread()
    permissao = FP.entrada.get()
    admin = pedido_do_admin()

    def alvo():
        ATUAL.chat = chat
        ATUAL.pedido_admin = admin
        FP.entrada.set(permissao)
        try:
            with sei_unidades.usar(unidade), usar_tarefa(atual if _entregar_tarefa else tarefa):
                funcao(*args, **kwargs)
        except Exception as e:                   # antes, a thread morria só com traceback no stderr
            evento("erro", onde=getattr(funcao, "__name__", "thread"), erro=repr(e)[:300])
            if funcao is RT.rotina_noturna and RT.ROTINA.get("em_curso"):
                RT.gravar_rotina(em_curso=False, etapa="interrompida")
                enviar(f"🌙 A rotina da noite parou com erro e ficou marcada como interrompida. Detalhe: {repr(e)[:160]}", chat=CHAT_ID)

        finally:
            if dona and atual.dono is threading.current_thread():
                atual.liberar()

    thread = threading.Thread(target=alvo, daemon=True)
    if dona:
        with atual.trava:
            atual.dono = thread
    try:
        thread.start()
    except Exception:
        if dona:
            atual.liberar()
        raise


CONEXAO_TG = threading.local()                 # uma conexão HTTPS aberta por thread (keep-alive)
CONEXAO_TG_OCIOSA_S = 240                      # parada há mais que isto: abre outra (teste de 18/10: o Telegram mantém


def _conexao_tg(timeout):
    import http.client
    c = getattr(CONEXAO_TG, "c", None)
    if c is None or time.time() - getattr(CONEXAO_TG, "uso", 0) > CONEXAO_TG_OCIOSA_S:
        if c is not None:
            c.close()
        c = CONEXAO_TG.c = http.client.HTTPSConnection("api.telegram.org", timeout=timeout)
        CONEXAO_TG.nova = True
    else:
        CONEXAO_TG.nova = False
    c.timeout = timeout
    if c.sock is not None:
        c.sock.settimeout(timeout)
    return c


ULTIMA_MSG = {}                                 # chat (str) → message_id da última mensagem vista (enviada ou recebida)


def marcar_ultima_msg(chat, msg_id):
    """2026-12-06.4 (dono): o aviso de IA só é editado se ainda for a última mensagem da conversa."""
    if chat is not None and isinstance(msg_id, int):
        ULTIMA_MSG[str(chat)] = max(msg_id, ULTIMA_MSG.get(str(chat), 0))


def ultima_msg(chat):
    return ULTIMA_MSG.get(str(chat))


# 2026-12-07.3 (dono): toda comunicação com quem não é admin vai depois do bom dia. O que o robô manda por conta
# própria antes dele (avisos, Diário Oficial, Pensar junto, arquivos) fica guardado e sai logo depois, na ordem;
# resposta a quem está usando o robô agora e tudo para o administrador seguem na hora.
ADIADAS_TRAVA = threading.RLock()


def _arq_adiadas():
    return BASE / "estado" / "_adiadas_bom_dia.json"


def arq_chats_sem_envio():
    return BASE / "estado" / "_chats_sem_envio.json"


def _sem_envio(metodo, dados):
    """14/12/2026 (dono): chat que o Telegram não acha mais fica sem receber nada até a pessoa escrever de novo."""
    if not metodo.startswith("send"):
        return False
    try:
        return str((dados or {}).get("chat_id")) in json.loads(arq_chats_sem_envio().read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False


def liberar_envio(chat):
    """A pessoa escreveu ao robô: volta a receber."""
    try:
        chats = json.loads(arq_chats_sem_envio().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if str(chat) in chats:
        _gravar_json_atomico(arq_chats_sem_envio(), [c for c in chats if c != str(chat)])


def _adiar_ate_o_bom_dia(metodo, dados):
    if not metodo.startswith("send") or metodo == "sendChatAction" or getattr(ATUAL, "sem_adiar", False):
        return False
    try:
        chat = int((dados or {}).get("chat_id"))
    except (TypeError, ValueError):
        return False
    if chat == CHAT_ID:
        return False
    if getattr(ATUAL, "proximo_bom_dia", False):   # 12/12 (dono): vai junto com o PRÓXIMO bom dia, mesmo depois do de hoje
        return True
    if chat == chat_atual():
        return False
    import jasei.mensagem_do_dia as MD
    return not MD.concluida_hoje(datetime.now())


def _ler_adiadas():
    try:
        fila = json.loads(_arq_adiadas().read_text(encoding="utf-8"))
        if not isinstance(fila, list) or not all(isinstance(i, dict) and isinstance(i.get("dados"), dict)
                                                 and isinstance(i.get("metodo"), str)
                                                 and isinstance(i.get("tentativas", 0), int)
                                                 and isinstance(i.get("arquivo"), (str, type(None))) for i in fila):
            raise ValueError("Fila de mensagens inválida")
        return fila
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        evento("erro", onde="ler_adiadas", erro=repr(e)[:200])
        raise


def _guardar_adiada(metodo, dados, arquivo, timeout, campo):
    with ADIADAS_TRAVA:
        fila = _ler_adiadas()
        copia = None
        if arquivo:                                  # o original pode ser temporário
            pasta = BASE / "estado" / "_adiadas_bom_dia"
            pasta.mkdir(parents=True, exist_ok=True)
            copia = pasta / f"{uuid.uuid4().hex[:8]}_{Path(arquivo).name}"
            shutil.copy2(arquivo, copia)
        item = {"metodo": metodo, "dados": dados or {}, "arquivo": str(copia) if copia else None,
                "timeout": timeout, "campo": campo}
        if getattr(ATUAL, "aviso_pessoal", None):
            item["pessoal"] = ATUAL.aviso_pessoal
        fila.append(item)
        _arq_adiadas().parent.mkdir(parents=True, exist_ok=True)
        _gravar_json_atomico(_arq_adiadas(), fila)
    return {"ok": True, "result": {"message_id": 0, "adiada": True}}


def _permitida_adiada(item):
    dados = item["dados"]
    chat = dados.get("chat_id")
    nivel = US.nivel_de(chat)
    if nivel == "suspenso":
        return False
    if "pessoal" in item:
        from jasei import relatorios
        aviso = item["pessoal"]
        with sei_unidades.usar(aviso["unidade"]):
            return relatorios.ve_pessoal(chat, nivel, aviso)
    # 2026-12-22 (auditoria): aviso antigo de pessoal sem vínculo verificável só pode ir ao administrador.
    return nivel == "admin" or "👤 <b>Processo de pessoal</b>" not in dados.get("text", "")


def enviar_adiadas():
    """Depois do bom dia, conserva falhas temporárias para a próxima passagem."""
    with ADIADAS_TRAVA:
        try:
            fila = _ler_adiadas()
        except (OSError, ValueError):
            return
        if not fila:
            return
        anterior = getattr(ATUAL, "sem_adiar", False)
        ATUAL.sem_adiar = True
        try:
            pendentes = []
            for pos, item in enumerate(fila):
                repetir = False
                try:
                    if _permitida_adiada(item):
                        resposta = api(item["metodo"], item["dados"], arquivo=item.get("arquivo"),
                                       timeout=item.get("timeout", 70), campo=item.get("campo", "document"))
                        if not resposta or not resposta.get("ok"):
                            raise OSError("Envio sem confirmação")
                except Exception as e:
                    evento("erro", onde="enviar_adiadas", erro=repr(e)[:200])
                    definitivo = isinstance(e, urllib.error.HTTPError) and 400 <= e.code < 500 and e.code not in (408, 429)
                    item["tentativas"] = item.get("tentativas", 0) + 1
                    repetir = not definitivo and item["tentativas"] < 5
                if repetir:
                    pendentes.append(item)
                _gravar_json_atomico(_arq_adiadas(), pendentes + fila[pos + 1:])
                if not repetir and item.get("arquivo"):
                    Path(item["arquivo"]).unlink(missing_ok=True)
            if not pendentes:
                _arq_adiadas().unlink(missing_ok=True)
        except OSError as e:
            evento("erro", onde="enviar_adiadas", erro=repr(e)[:200])
        finally:
            ATUAL.sem_adiar = anterior


def api(metodo, dados=None, arquivo=None, timeout=70, campo="document"):
    """Chamada à API do Telegram reaproveitando a conexão (antes, cada chamada abria TCP+TLS do zero:
    ~0,6 s por chamada do Pi; reaproveitada, ~0,2 s). Erro HTTP sai como urllib.error.HTTPError, como antes."""
    import http.client, io
    if "unittest" in sys.argv[0]:       # 2026-12-06.3: teste nunca fala com o Telegram de verdade (chegava ao dono)
        import traceback
        origem = next((f"{Path(q.filename).name}:{q.lineno}" for q in reversed(traceback.extract_stack())
                       if Path(q.filename).name.startswith("test_")), "?")
        print(f"TELEGRAM_BLOQUEADO_EM_TESTE {metodo} {origem}", file=sys.stderr)
        raise OSError("Telegram bloqueado nos testes")
    if _sem_envio(metodo, dados):
        return {"ok": True, "result": {}}         # descartado: nada fica guardado para depois
    if _adiar_ate_o_bom_dia(metodo, dados):
        return _guardar_adiada(metodo, dados, arquivo, timeout, campo)
    caminho = f"/bot{TOKEN}/{metodo}"
    if arquivo:
        limite = uuid.uuid4().hex
        corpo = b""
        for k, v in (dados or {}).items():
            corpo += f'--{limite}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        corpo += (f'--{limite}\r\nContent-Disposition: form-data; name="{campo}"; '
                  f'filename="{Path(arquivo).name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
        corpo += Path(arquivo).read_bytes() + f"\r\n--{limite}--\r\n".encode()
        tipo = f"multipart/form-data; boundary={limite}"
    else:
        corpo, tipo = urllib.parse.urlencode(dados or {}).encode(), "application/x-www-form-urlencoded"
    for tentativa in (1, 2):
        c = _conexao_tg(timeout)
        try:
            c.request("POST", caminho, body=corpo, headers={"Content-Type": tipo})
            r = c.getresponse()
            bruto = r.read()
        except (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError, http.client.CannotSendRequest):
            c.close()
            CONEXAO_TG.c = None
            if tentativa == 1 and not CONEXAO_TG.nova:   # conexão reaproveitada que o Telegram já tinha fechado
                continue
            raise
        except Exception:
            c.close()
            CONEXAO_TG.c = None
            raise
        CONEXAO_TG.uso = time.time()
        if r.status >= 400:
            raise urllib.error.HTTPError(f"https://api.telegram.org/bot…/{metodo}", r.status, r.reason,
                                         r.headers, io.BytesIO(bruto))
        resposta = json.loads(bruto)
        if metodo.startswith("send"):                # 2026-12-06.4 (dono): última mensagem de cada conversa
            r = resposta.get("result")
            for m in (r if isinstance(r, list) else [r]):   # sendMediaGroup devolve uma lista
                if isinstance(m, dict) and m.get("message_id"):
                    marcar_ultima_msg((m.get("chat") or {}).get("id") or (dados or {}).get("chat_id"), m["message_id"])
        return resposta


def sem_tags(t):
    import html as _html
    return _html.unescape(re.sub(r"</?[a-z][^>]*>", "", t))


def sem_tags_h(t):
    """sem_tags para dentro de mensagem HTML: o unescape devolvia "&lt;a&gt;" como tag de verdade (agy A7)."""
    return esc(sem_tags(t))


RE_NUM_PROC = re.compile(r"(?<![\w./=-])(\d{2}\.\d{1,2}\.\d{9}-\d)(?![\w/])(?:</(?:code|b|i)\s*>)*", re.I)
_ASSUNTO_CACHE = {}


def campos_assunto_processo(numero):
    """Consulta e guarda os campos da última coleta da unidade ativa."""
    chave = (sei_unidades.ativa(), numero)
    if chave in _ASSUNTO_CACHE and time.time() - _ASSUNTO_CACHE[chave][0] < 3600:
        return _ASSUNTO_CACHE[chave][1]
    import sei_relatorio
    campos = sei_relatorio.campos_assunto_processo(numero)
    if campos is not None:
        _ASSUNTO_CACHE[chave] = (time.time(), campos)
    return campos


def assunto_do_processo(numero):
    campos = campos_assunto_processo(numero)
    return " - ".join(filter(None, campos[:2])) if campos else ""


def especificacao_processo(numero):
    campos = campos_assunto_processo(numero)
    return campos[1] if campos else ""


def com_assunto(texto, html=True, chat=None, *, caixas=None):
    """Completa cada citação individual e mantém o destaque no número. Processo restrito que a pessoa não pode ver
    fica só com o número: o assunto também é conteúdo do processo (auditoria agy 2026-11-25, A2)."""
    import html as _html
    import jasei.usuarios as US
    chat = chat or chat_atual()

    texto = texto or ""
    if caixas is not None:
        autorizadas = set(US.unidades_do_chat(chat))
        caixas = {s: numeros for s, numeros in caixas.items() if s in autorizadas}
        if not caixas:
            return texto
    pode_ver = None
    protegidos = []
    if html:
        for codigo in re.finditer(r"<code\b[^>]*>(.*?)</code\s*>", texto, re.I | re.S):
            numero = RE_NUM_PROC.fullmatch(codigo[1])
            # 04/12/2026: <code>número</code> + linha em branco é o bloco do modelo do dono; o assunto vem logo abaixo
            if not numero or numero[0] != numero[1] or texto.startswith("\n\n", codigo.end()):
                protegidos.append(codigo.span())

    def completar(trecho):
        linha = trecho[0]

        def troca(m):
            nonlocal pode_ver
            antes = linha[:m.start()]
            depois = linha[m.end():]
            pos = trecho.start() + m.start()
            if html and (antes.rfind("<") > antes.rfind(">")
                         or any(inicio <= pos < fim for inicio, fim in protegidos)):
                return m.group(0)
            if html and (antes.rfind("<a ") > antes.rfind("</a>") or re.match(r"(?:</b>)? /p_\d", depois)):
                return m.group(0)                # número do bloco (2026-11-26.6): o assunto já vem nas linhas de baixo
            if depois.startswith(" - "):
                proximo = RE_NUM_PROC.search(depois)
                complemento = depois[:proximo.start()] if proximo else depois
                if " - " in complemento[3:].split(" · ", 1)[0]:
                    return m.group(0)
            numero = m.group(1)
            if chat != CHAT_ID:
                if pode_ver is None:
                    pode_ver = US.filtro_processos(chat)
                if not pode_ver(numero):
                    return m.group(0)
            espec = ""
            if caixas is None:
                desc = assunto_do_processo(numero)
                if desc:
                    espec = especificacao_processo(numero)
            else:
                desc = ""
                for sigla, numeros in caixas.items():
                    if so_digitos(numero) not in numeros:
                        continue
                    with sei_unidades.usar(sigla):
                        campos = campos_assunto_processo(numero)
                    if campos and any(campos[:2]):
                        desc = " - ".join(filter(None, campos[:2]))
                        espec = campos[1]
                        break
            if not desc:
                return m.group(0)
            desc = _html.escape(desc, quote=False) if html else desc
            if depois.startswith(" - " + desc):
                return m.group(0)
            # Relatórios antigos colocam a especificação imediatamente antes do número.
            if espec and not RE_NUM_PROC.search(antes) and sem_tags(antes).rstrip(" ·—:").endswith(espec):
                return m.group(0)
            return m.group(0) + " - " + desc
        return RE_NUM_PROC.sub(troca, linha)

    return re.sub(r"[^\n]+", completar, texto)


def identificacao_processo(numero, html=True):
    import html as _html
    from sei_relatorio import assunto_para_identificacao

    campos = campos_assunto_processo(numero)
    if html:                                     # 2026-11-26.6: bloco de 3 linhas, número clicável (modelo do dono)
        R = modulo_resumo()
        if hasattr(R, "bloco_id"):
            return R.bloco_id(numero, *(campos[:2] if campos else ("", "")), R.pedido_do_processo(numero))
    desc = assunto_para_identificacao(campos)
    if html:                                     # módulo de resumo substituído (testes): uma linha
        return f"<b>{_html.escape(numero)}</b>" + (" - " + _html.escape(desc, quote=False) if desc else "")
    return numero + (" - " + desc if desc else "")


def partes_do_telegram(texto, limite=3900):
    """Divide texto simples, preferindo o fim de uma seção ou linha."""
    while len(texto) > limite:
        corte = texto.rfind("\n\n", limite // 2, limite)
        if corte < 0:
            corte = texto.rfind("\n", limite // 2, limite)
        if corte < 0:
            corte = texto.rfind(" ", limite // 2, limite)
        corte = limite if corte < 0 else corte + 1
        yield texto[:corte]
        texto = texto[corte:]
    yield texto


LINK_DO_ROBO = re.compile(r"\b(?:t|telegram)\.me/[^\s\"'<>]*\?start=", re.I)
ENTRE_ITENS = "\n\n┈┈┈┈┈┈┈┈┈┈┈┈\n\n"           # o mesmo do sei_resumo: divisor entre blocos de processo


def _tags_fechadas(texto):
    return all(len(re.findall(rf"<{t}[\s>]", texto)) == len(re.findall(rf"</{t}>", texto))
               for t in ("b", "i", "u", "s", "a", "code", "pre", "blockquote"))


def partes_html(texto, limite=4000):
    """Lista de blocos de processo grande demais: parte nos divisores, mantendo o HTML (2026-11-26.6). Cada parte
    precisa caber e ter as tags fechadas; senão None (o enviar segue como antes, sem formatação)."""
    if ENTRE_ITENS not in texto:
        return None
    partes, atual = [], ""
    for pedaco in texto.split(ENTRE_ITENS):
        junto = f"{atual}{ENTRE_ITENS}{pedaco}" if atual else pedaco
        if atual and len(junto) > limite:
            partes.append(atual)
            atual = pedaco
        else:
            atual = junto
    partes.append(atual)
    return partes if all(len(x) <= limite and _tags_fechadas(x) for x in partes) else None


def enviar(texto, chat=None, html=False, botoes=None, previa="", *, enriquecer=True):
    """html=True usa a formatação do Telegram (<b>, <i>, <blockquote>...). Se o Telegram
    recusar a formatação, a mensagem vai em texto simples. previa: endereço mostrado como prévia
    no fim da mensagem; previa=False tira a prévia automática do Telegram."""
    if enriquecer:
        texto = com_assunto(texto, html, chat)
    if html and len(texto) > 4000:
        partes = partes_html(texto)
        if partes:                               # lista longa em blocos: várias mensagens, com a formatação
            ultimo = None
            for i, parte in enumerate(partes, 1):
                ultimo = enviar(parte, chat=chat, html=True, botoes=botoes if i == len(partes) else None,
                                previa=previa if i == len(partes) else (False if previa else ""), enriquecer=enriquecer)
            return ultimo
    conversa(chat or chat_atual(), "robô", texto)
    opcoes_previa = json.dumps({"url": previa} if previa else {"is_disabled": True}) if previa or previa is False else None
    if opcoes_previa is None and LINK_DO_ROBO.search(texto):   # número clicável (t.me/<robô>?start=p_…): sem a prévia
        opcoes_previa = json.dumps({"is_disabled": True})        # do robô embaixo de cada mensagem (2026-11-26.7)
    if html and len(texto) <= 4000:
        dados = {"chat_id": chat or chat_atual(), "text": texto, "parse_mode": "HTML"}
        if opcoes_previa:
            dados["link_preview_options"] = opcoes_previa
        if RT.ROTINA.get("em_curso") and no_intervalo(ROTINA_HORA, ROTINA_FIM):
            if str(dados["chat_id"]) == str(CHAT_ID):
                dados["disable_notification"] = True     # rotina noturna: mensagens de status sem som
        if botoes:
            dados["reply_markup"] = json.dumps(botoes, ensure_ascii=False)
        try:
            return api("sendMessage", dados, timeout=30).get("result", {}).get("message_id")
        except Exception as e:
            if not isinstance(e, urllib.error.HTTPError) or e.code != 400:
                evento("erro", onde="enviar", erro=repr(e)[:200])
                return None
            print(f"formatação recusada, enviando sem formatação: {e}")
            texto = sem_tags(texto)
    elif html:
        texto = sem_tags(texto)
    ultimo = None
    partes = list(partes_do_telegram(texto))
    for i, parte in enumerate(partes, 1):
        dados = {"chat_id": chat or chat_atual(), "text": parte}
        if botoes and i == len(partes):
            dados["reply_markup"] = json.dumps(botoes, ensure_ascii=False)
        if opcoes_previa:                          # sem prévia nos pedaços do meio; a do PDF vai no último
            dados["link_preview_options"] = opcoes_previa if i == len(partes) else json.dumps({"is_disabled": True})
        try:
            ultimo = api("sendMessage", dados, timeout=30).get("result", {}).get("message_id")
        except Exception as e:
            print(f"falha ao enviar mensagem: {e}")
    return ultimo


EDICAO = threading.local()                      # EDICAO.ok: a última edição desta thread chegou?


def editar(msg_id, texto, html=True, botoes=None, chat=None, so_editar=False, *,
           enriquecer=True, reenviar_se_apagada=True):
    """Troca o texto de uma mensagem já enviada (barra de progresso, páginas, menus).
    Se não der para editar (mensagem antiga ou apagada), envia uma nova e devolve o id dela."""
    chat = chat or chat_atual()
    if enriquecer:
        texto = com_assunto(texto, html, chat)
    if not msg_id:
        return enviar(texto, html=html, botoes=botoes, chat=chat, enriquecer=enriquecer)
    primeira, restante = texto, ""
    if len(texto) > 4000:
        texto = sem_tags(texto) if html else texto
        html = False
        primeira = next(partes_do_telegram(texto))
        restante = texto[len(primeira):]
    dados = {"chat_id": chat, "message_id": msg_id, "text": primeira}
    if html:
        dados["parse_mode"] = "HTML"
    if LINK_DO_ROBO.search(primeira):           # número clicável: sem a prévia do robô (2026-11-26.7)
        dados["link_preview_options"] = json.dumps({"is_disabled": True})
    dados["reply_markup"] = json.dumps((botoes if not restante else None) or {"inline_keyboard": []},
                                       ensure_ascii=False)
    EDICAO.ok = False
    try:
        api("editMessageText", dados, timeout=30)
        EDICAO.ok = True
        if restante:
            return enviar(restante, botoes=botoes, chat=chat, enriquecer=enriquecer) or msg_id
        return msg_id
    except urllib.error.HTTPError as e:
        corpo = ""
        try:
            corpo = e.read().decode(errors="ignore")
        except Exception:
            pass
        if "not modified" in corpo:
            EDICAO.ok = True
            return msg_id                          # mesmo texto: nada a fazer
        if "can't parse" in corpo.lower() and html:
            return editar(msg_id, sem_tags(texto), html=False, botoes=botoes, chat=chat, so_editar=so_editar,
                          enriquecer=enriquecer, reenviar_se_apagada=reenviar_se_apagada)
        # 2026-12-06.4 (dono): a volta do Claude nunca cria mensagem, mesmo se o aviso foi apagado.
        if e.code == 429 or so_editar and (not reenviar_se_apagada or "not found" not in corpo):
            # Limite de edições do Telegram ou falha passageira: a barra pula esta atualização e
            # continua na MESMA mensagem na próxima (antes, isso criava uma segunda barra).
            print(f"edição adiada ({e.code}: {corpo[:80]})")
            return msg_id
        print(f"não consegui editar a mensagem ({e}: {corpo[:120]}); enviando outra")
    except Exception as e:
        if so_editar:
            print(f"edição adiada ({e})")
            return msg_id
        print(f"não consegui editar a mensagem ({e}); enviando outra")
    return enviar(texto, html=html, botoes=botoes, chat=chat, enriquecer=enriquecer)


def enviar_arquivo(caminho, legenda=""):
    conversa(chat_atual(), "robô", f"📎 {Path(caminho).name}" + (f" · {legenda}" if legenda else ""))
    try:
        tam = Path(caminho).stat().st_size
        resposta = api("sendDocument", {"chat_id": chat_atual(), "caption": legenda[:1000]}, arquivo=caminho,
                       timeout=max(120, int(tam / 50_000)))  # arquivos grandes: até ~15 min de envio
        if resposta.get("ok") is not True:
            raise RuntimeError("Envio do documento sem confirmação")
        return True
    except Exception as e:
        evento("erro", onde="enviar arquivo", erro=type(e).__name__)
        enviar("❌ Não consegui enviar o arquivo pelo Telegram. Peça de novo. "
               "Se o problema continuar, avise o administrador.")
        return False


INTERVALO_EDICAO_S = 8          # de quantos em quantos segundos a barra de progresso é atualizada
# 2026-12-04.11 (dono): cada barra aponta para a execução que a criou.
PAINEIS = weakref.WeakValueDictionary()


def botoes_painel(identificador):
    return {"inline_keyboard": [[b("🛑 Parar", f"go:parar:{identificador}"), b("⏳ Situação", "go:status")]]}


def barra(frac, largura=12):
    frac = min(max(frac, 0.0), 1.0)
    cheios = round(largura * frac)
    return "▰" * cheios + "▱" * (largura - cheios)


def duracao(seg):
    m = int(seg // 60)
    return f"{m // 60} h {m % 60:02d} min" if m >= 60 else (f"{m} min" if m else f"{int(seg)} s")


def plural(n, singular, plural_=None):
    """"1 processo", "3 processos" (docs/LINGUAGEM.md: nada de "processo(s)"). Plural irregular: plural_="ações"."""
    return f"{n} {singular if n == 1 else (plural_ or singular + 's')}"


FIXADAS_TRAVA = threading.Lock()


def arq_fixadas():
    return BASE / "estado" / "_progresso_fixado.json"


def _ler_fixadas():
    try:
        return json.loads(arq_fixadas().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def fixar_progresso(chat):
    """24/12/2026 (dono): fica fixada no topo da conversa só a barra mais recente que ainda está rodando. A que
    terminou sai; se outra continua, ela volta ao topo."""
    def telegram(metodo, msg, **opcoes):
        try:
            api(metodo, {"chat_id": chat, "message_id": msg, **opcoes}, timeout=15)
            return True
        except urllib.error.HTTPError as e:
            return e.code == 400 and metodo.startswith("unpin")     # mensagem apagada: já não está fixada

    try:
        with FIXADAS_TRAVA:
            fixadas = _ler_fixadas()
            rodando = [p for r in PAINEIS.valuerefs() if (p := r()) and p.chat == chat and p.msg]
            nova = max(rodando, key=lambda p: p.inicio).msg if rodando else None
            antes = fixadas.get(str(chat))
            if nova == antes or antes and not telegram("unpinChatMessage", antes):
                return
            fixadas.pop(str(chat), None)
            if nova and telegram("pinChatMessage", nova, disable_notification="true"):
                fixadas[str(chat)] = nova
            _gravar_json_atomico(arq_fixadas(), fixadas)
    except Exception as e:                      # fixar é acessório: a tarefa segue
        print(f"(fixar o progresso: {e!r})"[:200])


def conferir_fixadas():
    """Solta a barra de quem parou sem avisar (erro, queda ou reinício do robô)."""
    for chat in _ler_fixadas():
        fixar_progresso(int(chat))


class Painel:
    """Uma mensagem só por tarefa, editada com a barra de progresso.
    frac None = progresso desconhecido (o Claude Code não informa quanto falta): mostra
    a etapa e o tempo decorrido com uma barra em movimento."""

    def __init__(self, titulo, icone="⏳"):
        self.titulo, self.icone, self.msg, self.chat = titulo, icone, None, chat_atual()
        self.id = uuid.uuid4().hex[:16]
        PAINEIS[self.id] = self
        self.trava = threading.Lock()
        self.inicio, self.ultima_edicao = time.time(), 0.0
        self.frac, self.etapa, self.detalhe, self.texto = 0.0, "", "", ""
        self.item = None                        # no lote: (posição, total, processo, início dele)
        self.faixa = (0.0, 1.0)                 # onde o lote começa na barra e quanto dela ele ocupa

    def montar(self):
        decorrido = time.time() - self.inicio
        linhas = [f"{self.icone} <b>{self.titulo}</b>"]
        if self.etapa:
            linhas.append(self.etapa)
        rotulo, frac = "Tempo", self.frac
        if item := self.item:                   # 23/12/2026 (dono): o tempo do lote parecia o de uma análise só
            linhas.append(f"📍 <b>{item[0]} de {item[1]}</b> · {item[2]} · há {duracao(time.time() - item[3])}")
            rotulo = "Tempo total"
            frac = min(1.0, self.faixa[0] + self.faixa[1] * (item[0] - 1) / item[1])   # antes ficava em 0 % até o fim do lote
        if frac is None:
            passo = int(decorrido / INTERVALO_EDICAO_S) % 10
            linhas.append("▱" * passo + "▰▰▰" + "▱" * (9 - passo) + f"  {rotulo}: {duracao(decorrido)}")
        else:
            pct = int(frac * 100)
            resto = ""
            if 0.02 < frac < 1:
                resto = f" · faltam cerca de {duracao(decorrido / frac * (1 - frac))}"
            linhas.append(f"{barra(frac)} <b>{pct} %</b>")
            linhas.append(f"{rotulo}: {duracao(decorrido)}{resto}")
        if self.detalhe:
            linhas.append(f"<i>{self.detalhe}</i>")
        if self.chat == CHAT_ID and (len(contas := RT.CM.linhas_contas()) > 1 or reinicio_pedido()):   # só o administrador vê os outros processos
            linhas += ["", *contas]
        self.texto = "\n".join(linhas)
        return self.texto

    def atualizar(self, frac="manter", etapa=None, detalhe=None, forcar=False):
        if frac != "manter":
            self.frac = frac
        if etapa is not None:
            self.etapa = etapa
        if detalhe is not None:
            self.detalhe = detalhe
        agora = time.time()
        if not forcar and self.msg and agora - self.ultima_edicao < INTERVALO_EDICAO_S:
            return
        self.ultima_edicao, antes = agora, self.msg
        with self.trava:                        # duas threads atualizando ao mesmo tempo não criam 2 barras
            if PAINEIS.get(self.id) is not self:
                return
            if not self.msg:
                self.msg = enviar(self.montar(), html=True, botoes=botoes_painel(self.id), chat=self.chat)
            else:                                # se a mensagem foi apagada, segue na nova
                self.msg = editar(self.msg, self.montar(), botoes=botoes_painel(self.id), chat=self.chat, so_editar=True) or self.msg
        if self.msg != antes:
            fixar_progresso(self.chat)

    def concluir(self, texto, icone="✅"):
        """Troca a barra pela mensagem final (sem botões)."""
        final = f"{icone} <b>{self.titulo}</b> · {duracao(time.time() - self.inicio)}\n{texto}"
        try:
            with self.trava:
                PAINEIS.pop(self.id, None)
                if not self.msg:
                    self.msg = enviar(final, html=True, chat=self.chat)
                    return
                for _ in range(4):               # a mensagem final precisa chegar (limite de edições do Telegram)
                    self.msg = editar(self.msg, final, botoes=None, chat=self.chat, so_editar=True) or self.msg
                    if getattr(EDICAO, "ok", True):
                        break
                    time.sleep(5)
        finally:
            fixar_progresso(self.chat)


def percorrer_lote(painel, pares):
    """enumerate dos (número, pasta) de um lote, marcando o processo atual na barra e no /status."""
    try:
        for i, par in enumerate(pares):
            if painel:
                painel.item = (i + 1, len(pares), par[0], time.time())
            yield i, par
    finally:
        if painel:
            painel.item = None


class Tarefa:
    def __init__(self):
        self.proc, self.inicio, self.progresso = None, None, ""
        self.acompanhados = {}
        self._nome = ""
        self.chave_analise = self._chave_analise_explicita = None
        self.parar = self.parada_local = False   # interrupção durante um trabalho feito em etapas
        self.painel = None                      # barra de progresso da tarefa (mensagem editada)
        self.chrome = False                     # a tarefa atual usa o Chrome (coleta, preparar, assinar)?
        self.trava = threading.RLock()           # permite interromper sem soltar a vaga
        self.vez_ia = threading.Lock()
        self.prazo_claude = None
        self.dono = self.grupo = self.pedido = None

    @property
    def nome(self):
        return self._nome

    @nome.setter
    def nome(self, valor):
        nome, chave = self._identificar(valor)
        with self.trava:
            self.chave_analise = self._chave_analise_explicita or chave
            self._nome = nome

    @staticmethod
    def _identificar(valor):
        # com mais de uma caixa, o nome diz de qual ("[GERCON] varredura da caixa"); um só ponto para os ~45 usos
        unidade = sei_unidades.ativa()
        prefixo = re.match(r"^\[([^\]]+)\] ", valor)
        nome = valor
        if prefixo:
            unidade, nome = prefixo[1], valor[prefixo.end():]
        elif valor and not valor.startswith("[") and len(sei_unidades.perfis()) > 1:
            valor = f"[{unidade}] {valor}"
        analise = re.fullmatch(r"análise de ([\d./-]+)", nome)
        numero = so_digitos(analise[1]) if analise else ""
        return valor, (unidade, numero) if numero else None

    def ocupada(self):
        return self._nome != ""

    def ocupar(self, nome, painel=None, chrome=False, *, chave_analise=None):
        """"Se livre, ocupa" atômico para quem roda inline ou em thread própria (sem rodar_em_segundo_plano)."""
        with FP.trava, self.trava:
            if self.ocupada() or FP.tem_preferencia(self):
                return False
            nome, chave = self._identificar(nome)
            chave = chave_analise or chave
            if chave and self in vagas_automaticas() and FP.tem_pedido_no_processo(chave):
                return False
            pedido = FP.pedido_da_vaga(self)
            if pedido is not None and KILL["ativo"]:
                return False
            self.dono = threading.current_thread()
            self.pedido = pedido
            self.parada_local = False
            self._chave_analise_explicita = chave_analise
            self.chave_analise = chave
            self._nome, self.inicio, self.painel, self.chrome, self.parar = nome, time.time(), painel, chrome, False
            return True

    def liberar(self):
        """Solta a vaga no fim da tarefa (um só ponto: eram 19 cópias da mesma linha)."""
        with FP.trava, self.trava:
            self.dono = self.grupo = self.pedido = None
            self.chrome = False
            self._chave_analise_explicita = None
            self.proc, self.nome, self.progresso, self.painel = None, "", "", None
            FP.trava.notify_all()

    def interromper(self, sinal=signal.SIGINT, *, local=False, painel=None, inicio=None, grupo=None):
        with self.trava:
            if (not self.ocupada() or (inicio is not None and self.inicio != inicio)
                    or (grupo is not None and self.grupo != grupo)
                    or (painel is not None and (self.painel is not painel or PAINEIS.get(painel.id) is not painel))):
                return ""
            if local and self.parar:
                return ""
            self.parada_local = local
            self.parar = True
            ativos = self.acompanhados.copy()
            if self.proc is not None:
                ativos[id(self.proc)] = self.proc
            for proc in ativos.values():
                try:
                    proc.send_signal(sinal)
                except ProcessLookupError:
                    pass
            return self.nome

    def consumir_parada_local(self):
        """Encerra a parada no limite entre dois trabalhos da mesma rodada."""
        with self.trava:
            if not self.parada_local:
                return False
            self.parar = self.parada_local = False
            return True

    def resumo(self):
        """Texto da tarefa para o /status (o mesmo da barra, sem o título repetido)."""
        if not self.ocupada():
            return "Nenhuma tarefa em andamento"
        if self.painel:
            return self.painel.montar()
        return f"⏳ <b>{self.nome}</b> · {duracao(time.time() - (self.inicio or time.time()))}"


tarefa = Tarefa()
analise_da_fila = Tarefa()
analise_de_fundo = Tarefa()
analises_extras = tuple(Tarefa() for _ in range(ANALISES_EXTRAS))
pedidos_extras = tuple(Tarefa() for _ in range(PEDIDOS_PARALELOS))
minutas_extras = tuple(Tarefa() for _ in range(MINUTAS_PARALELAS - 1))
_TAREFA_LOCAL = threading.local()
TRAVA_CLAUDE = threading.Lock()


def tarefa_interrompida():
    atual = tarefa_atual()
    return (KILL["ativo"] or (atual.ocupada() and atual.parar)
            or (atual is not tarefa and not em_paralelo() and tarefa.ocupada() and tarefa.parar and not tarefa.parada_local
                and (tarefa.grupo is None or tarefa.grupo == atual.grupo)))


def tarefa_atual():
    return getattr(_TAREFA_LOCAL, "tarefa", tarefa)


def vagas_automaticas():
    return (analise_de_fundo, *analises_extras, *minutas_extras)


def em_paralelo():
    return tarefa_atual() in (*vagas_automaticas(), *pedidos_extras)


@contextmanager
def usar_tarefa(tarefa_local):
    anterior = getattr(_TAREFA_LOCAL, "tarefa", None)
    _TAREFA_LOCAL.tarefa = tarefa_local
    try:
        yield
    finally:
        if anterior is None:
            del _TAREFA_LOCAL.tarefa
        else:
            _TAREFA_LOCAL.tarefa = anterior


CHAMADAS_IA = []                         # vaga de cada chamada de IA em andamento
DURACOES_IA = deque([200.0], maxlen=20)  # segundos das últimas análises: a barra estima por elas


def andamento_ia(segundos):
    """Fração estimada pelo tempo médio das últimas análises; a IA não informa quanto falta."""
    return min(0.95, segundos / (sum(DURACOES_IA) / len(DURACOES_IA)))


def _arq_reinicio():
    return BASE / "estado" / "_reinicio.json"


def reinicio_pedido():
    """24/12/2026 (dono): antes de reiniciar, o robô termina o que está fazendo e não começa outra análise automática."""
    try:
        return json.loads(_arq_reinicio().read_text(encoding="utf-8"))["ate"] > time.time()
    except (OSError, ValueError, KeyError, TypeError):
        return False


def consumir_reinicio():
    """Na partida: solta a trava e devolve o que foi combinado (ferramentas/reiniciar.py); None sem combinação."""
    try:
        pedido = json.loads(_arq_reinicio().read_text(encoding="utf-8")) if reinicio_pedido() else None
    except (OSError, ValueError):
        pedido = None
    _arq_reinicio().unlink(missing_ok=True)
    return pedido


@contextmanager
def vez_do_claude(parar, *, aguardar=True):
    atual = tarefa_atual()
    automatica = atual not in pedidos_extras and (
        atual in vagas_automaticas() or atual is analise_da_fila or atual.grupo is not None)
    # Minutas e lições em curso terminam antes do reinício.
    terminando_minuta = atual.ocupada() and (
        atual in minutas_extras or atual is analise_de_fundo and atual.grupo == "fundo")
    trava = atual.vez_ia if em_paralelo() else TRAVA_CLAUDE   # a paralela não disputa a vez da principal
    while not parar() and not KILL["ativo"]:
        if automatica and not terminando_minuta and reinicio_pedido():
            if not aguardar:
                break
            time.sleep(0.5)
            continue
        with FP.trava:
            em_tarefa = tarefa_atual().dono is threading.current_thread()
            livre = (em_tarefa or not FP.tem_preferencia()) and trava.acquire(blocking=False)
            if not livre and aguardar:
                FP.trava.wait(timeout=0.2)
        if livre:
            CHAMADAS_IA.append(atual)
            comecou = time.monotonic()
            try:
                yield not parar() and not KILL["ativo"]
            finally:
                CHAMADAS_IA.remove(atual)
                if automatica and time.monotonic() - comecou >= 30:
                    DURACOES_IA.append(time.monotonic() - comecou)
                with FP.trava:
                    trava.release()
                    FP.trava.notify_all()
            return
        if not aguardar:
            break
    yield False

MSG_NAVEGADOR_OCUPADO = "O navegador do SEI está ocupado com outra tarefa."


def msg_ocupado():
    """Aviso informativo para telas que continuam disponíveis durante uma tarefa."""
    # 2026-12-05.11 (dono): informa a duração sem expor o nome da tarefa.
    inicio = tarefa.inicio
    if chat_atual() == CHAT_ID:
        detalhe = f": {tarefa.nome}"
    else:
        detalhe = f" há {duracao(time.time() - inicio)}" if inicio is not None and tarefa.ocupada() else ""
    return f"⏳ Estou fazendo outra tarefa{detalhe}.\nPeça de novo quando ela terminar."


def _repetir_apos_corte(cmd):
    """A memória baixa não prova que uma ação no SEI deixou de ocorrer."""
    if len(cmd) < 2 or Path(cmd[1]).name != "sei_preparar.py":
        return True
    return len(cmd) >= 3 and (cmd[2] in {"localizar", "ler-estado", "ver-unidades", "tipos", "tipos-doc",
                                          "previa-assinatura", "capturar-telas"}
                              or cmd[2] == "editar" and len(cmd) == 5)


def rodar_em_segundo_plano(nome, cmd, ao_final, env=None, ao_ler=None, painel=None, entrada=None, *, sincrono=False, vaga_reservada=False):
    """Roda um comando como tarefa. ao_ler(linha) atualiza a barra de progresso (painel)."""
    if KILL["ativo"]:
        aviso = "🛑 O administrador interrompeu todas as tarefas.\nPeça de novo quando ele liberar."
        if painel and (painel.msg or not vaga_reservada):
            painel.concluir(aviso, "🛑")
        elif not vaga_reservada:
            enviar(aviso)
        return False

    unidade = sei_unidades.ativa()

    def fechar_painel_parado():
        if painel and painel.msg:
            painel.concluir("Leitura interrompida. Guardei o que já li no SEI.", "🛑")

    def alvo():
        ultimas = []
        try:
            for tentativa in range(AN.TENTATIVAS_MEMORIA + 1):   # 2026-11-14.4: repete se a guarda de memória fechou algo
                inicio_cmd = time.time()
                # proc local: quem roda fora da vaga não troca o processo que esta tarefa lê e espera
                with tarefa.trava:
                    if tarefa.parar or KILL["ativo"]:
                        proc = None
                    else:
                        proc = tarefa.proc = subprocess.Popen(
                            cmd, cwd=BASE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.PIPE if entrada is not None else subprocess.DEVNULL, text=True, bufsize=1,
                            env={**(env or os.environ), "SEI_UNIDADE": unidade, "PYTHONUNBUFFERED": "1"})
                if proc is None:
                    fechar_painel_parado()
                    return
                if entrada is not None:                  # ex.: matrícula e senha da assinatura, só pela entrada padrão
                    proc.stdin.write(entrada)
                    proc.stdin.close()
                for linha in proc.stdout:
                    linha = linha.rstrip()
                    print(linha)
                    ultimas = (ultimas + [linha])[-15:]
                    m = re.match(r"\[(\d+)/(\d+)\]\s+(\S+)", linha)
                    if m:
                        tarefa.progresso = f"{m.group(1)} de {m.group(2)} ({m.group(3)})"
                    if ao_ler and not (tarefa.parar or KILL["ativo"]):
                        try:
                            ao_ler(linha)
                        except Exception as e:
                            print(f"(barra de progresso: {e})")
                    if linha.startswith("PARADO:") and not vaga_reservada and not (tarefa.parar or KILL["ativo"]):
                        enviar(f"⚠️ A leitura do SEI parou: {linha[7:].strip()}\nEntre no SEI pelo navegador do SEI e "
                               "mande /varrer de novo. O que já foi lido é aproveitado.")
                codigo = proc.wait()
                if tarefa.parar or KILL["ativo"]:
                    fechar_painel_parado()
                    return
                corte = AN.corte_de_memoria(inicio_cmd) if codigo != 0 and not tarefa.parar else None
                if corte and _repetir_apos_corte(cmd) and tentativa < AN.TENTATIVAS_MEMORIA and AN.aguardar_memoria(corte, painel, nome):
                    continue
                break
            evento("tarefa", nome=nome, comando=" ".join(str(x) for x in cmd[1:3]), codigo=codigo,
                   minutos=round((time.time() - tarefa.inicio) / 60, 1), ultimas=[l[:160] for l in ultimas[-4:]])
            if tarefa.parar or KILL["ativo"]:
                fechar_painel_parado()
            else:
                ao_final(codigo, ultimas)
        except Exception as e:
            if tarefa.parar or KILL["ativo"]:
                fechar_painel_parado()
                return
            evento("erro", onde=f"tarefa {nome}", erro=repr(e)[:300])
            enviar(f"❌ <b>Erro interno do Já SEI!</b> em {__import__('html').escape(nome)}\n"
                   "Guardei as leituras e análises já feitas.\nVeja o cartão do processo.\nSe o erro se repetir, avise o administrador.\n"
                   f"<code>{__import__('html').escape(str(e)[:200])}</code>", html=True)
        finally:
            if vaga_reservada:
                with tarefa.trava:
                    tarefa.proc, tarefa.progresso, tarefa.painel = None, "", None
            else:
                tarefa.chrome = False
                tarefa.liberar()

    if vaga_reservada:
        with tarefa.trava:
            cancelada = tarefa.parar or KILL["ativo"]
            if not cancelada:
                tarefa.nome, tarefa.inicio, tarefa.painel = nome, time.time(), painel
                tarefa.chrome = True
        if cancelada:
            fechar_painel_parado()
            return False
    elif not tarefa.ocupar(nome, painel, chrome=True):
        aviso = msg_ocupado()
        painel.concluir(aviso, "⏳") if painel else enviar(aviso)
        return False
    if sincrono:
        alvo()
    else:
        em_thread(alvo, _entregar_tarefa=True)
    return True


def verificar_sessao():
    """0 = sessão ok; 2 = caiu; 3 = sem aba do SEI logada; 4 = Chrome fechado. O motivo (última linha do ping)
    fica em SESSAO["motivo"]."""
    try:
        r = subprocess.run([PY, "sei_caixa.py", "--ping"], cwd=BASE, capture_output=True, text=True, timeout=120)
        SC.SESSAO["motivo"] = ((r.stdout or "").strip().splitlines() or [""])[-1][:160]
        if r.returncode == 0 and SC.LOGIN["recusada"]:    # alguém entrou à mão: o login automático volta a valer
            SC.LOGIN.update(falhas=0, avisou=False, recusada=False)
        return r.returncode
    except subprocess.TimeoutExpired:
        SC.SESSAO["motivo"] = "o ping não respondeu em 120 s"
        return 5


DESCR_SESSAO = {0: "ativo", 2: "caiu (entre no SEI de novo)", 3: "sem página do SEI com login",
                4: "navegador do SEI fechado", 5: "não respondeu", 6: "navegador do SEI ocupado com outra tarefa",
                7: "sessão indisponível após reabrir a página inicial do SEI"}

# --- 2026-10-30.1: o 📈 Status mostra QUALQUER atividade (antes só a tarefa da fila e a profunda do instante)
ATIVIDADES = {}                                  # id → (rótulo, início): trabalhos de segundo plano sem barra própria
ATIVIDADES_TRAVA = threading.Lock()


def com_atividade(rotulo, funcao):
    """Envolve funcao para que, enquanto roda, apareça no 📈 Status."""
    @functools.wraps(funcao)
    def envolvida(*args, **kwargs):
        chave = object()
        with ATIVIDADES_TRAVA:
            ATIVIDADES[chave] = (rotulo, time.time())
        try:
            return funcao(*args, **kwargs)
        finally:
            with ATIVIDADES_TRAVA:
                ATIVIDADES.pop(chave, None)
    return envolvida


KILL = {"ativo": False, "desde": "", "quem": ""}
BOT_NOME = ""                                  # @ do robô (preenchido no início, para o link de convite)
NOMES = {}                                     # primeiro nome de cada chat (do Telegram)
ARQ_ATIVIDADE = arquivo_privado("atividade.jsonl")


# 2026-12-06.8 (dono): registra também o que a rotação descarta.
def _anexar_log(arq, linha, limite, conservar, modo):
    descarte = None
    with arq.with_suffix(".lock").open("a") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        if arq.exists() and arq.stat().st_size > limite:
            linhas = arq.read_text(encoding="utf-8").splitlines(keepends=True)
            antigas, linhas = linhas[:-conservar], linhas[-conservar:]
            if antigas:
                descarte = dict(motivo=f"Rotação de {arq.stem}", itens=len(antigas),
                                bytes=sum(len(texto.encode("utf-8")) for texto in antigas))
            _gravar_texto_atomico(arq, "".join(linhas) + linha + "\n", modo)
        else:
            with arq.open("a", encoding="utf-8") as f:
                f.write(linha + "\n")
            arq.chmod(modo)
    if descarte:
        # Anexa após soltar a trava. A mesma rotação pode ser do próprio registro de eventos.
        from sei_arquivo import registrar_limpeza
        registrar_limpeza(descarte["motivo"], descarte["bytes"], descarte["itens"], logs=PASTA_LOGS)


def apagar(caminho, motivo, **opcoes):
    # 2026-12-06.8 (dono): concentra a medição de exclusões do serviço.
    from sei_arquivo import apagar as apagar_medido
    apagar_medido(caminho, motivo, logs=PASTA_LOGS, **opcoes)


def registrar(acao, detalhe=""):
    """Registro das atividades de todos (o administrador aparece como "Administrador"), para o 📜 Atividade
    e para o log do serviço (journalctl)."""
    chat = chat_atual()
    if acao == "botão":
        detalhe = US.descrever_acao(detalhe)
    # 2026-11-22.5: o saneamento do dossiê trata uma linha por ação.
    detalhe_journal = " ".join(str(detalhe)[:160].splitlines())
    print(f"AÇÃO {US.nome_de(chat)}: {acao} · {detalhe_journal}", flush=True)
    if "unittest" in sys.modules and not os.environ.get("SEI_EVENTOS_REAIS"):
        return
    US.alertar_uso(chat, acao, detalhe)
    try:
        linha = json.dumps({"t": datetime.now().isoformat(timespec="seconds"), "chat": chat,
                            "nome": US.nome_de(chat), "acao": acao, "detalhe": str(detalhe)[:200]}, ensure_ascii=False)
        _anexar_log(ARQ_ATIVIDADE, linha, 5_000_000, 20000, 0o600)
    except Exception as e:
        print(f"(registro de atividade: {e})")


ARQ_CONVERSAS = arquivo_privado("conversas.jsonl")


def conversa(chat, quem, texto):
    """30/11 (dono): o que as pessoas digitam e o que o robô responde, para o administrador consultar
    (💬 Conversa no cartão do usuário). As conversas do próprio administrador ficam de fora."""
    if not chat or not texto or str(chat) == str(CHAT_ID):
        return
    if "unittest" in sys.modules and not os.environ.get("SEI_EVENTOS_REAIS"):
        return                                   # os testes não gravam no registro de produção
    try:
        linha = json.dumps({"t": datetime.now().isoformat(timespec="seconds"), "chat": int(chat), "quem": quem,
                            "texto": sem_tags(str(texto)).strip()[:1000]}, ensure_ascii=False)
        # passou de 8 MB, fica com as 4.000 mais novas (~1–2 MB): o corte não se repete a cada mensagem
        _anexar_log(ARQ_CONVERSAS, linha, 8_000_000, 4000, 0o600)
    except Exception as e:
        print(f"(registro de conversa: {e})")


PASTA_LOGS = BASE / "logs"


def evento(tipo, **campos):
    """Uma linha em logs/eventos.jsonl: tarefas, chamadas do Claude, sessão, rotina, erros.
    Nunca grava senha nem texto digitado pelos usuários."""
    try:
        pasta = PASTA_LOGS
        if "unittest" in sys.modules and not os.environ.get("SEI_EVENTOS_REAIS"):
            # M-20261107-7: os testes automáticos não gravam no log de produção (o dossiê contava erros falsos)
            pasta = Path(tempfile.gettempdir()) / "sei_bot_testes_logs"
        pasta.mkdir(parents=True, exist_ok=True)
        arq = pasta / "eventos.jsonl"
        linha = json.dumps({"t": datetime.now().isoformat(timespec="seconds"), "tipo": tipo,
                            "unidade": sei_unidades.ativa(), **campos}, ensure_ascii=False, default=str)
        _anexar_log(arq, linha, 8_000_000, 30000, 0o644)
    except Exception:
        pass


def _hm(txt):
    return datetime.strptime(txt, "%H:%M").time()


def no_intervalo(inicio, fim, agora=None):
    """Agora está entre os horários inicio e fim (atravessando a meia-noite, se for o caso)?"""
    t = (agora or datetime.now()).time()
    a, b_ = _hm(inicio), _hm(fim)
    return (t >= a or t < b_) if a > b_ else (a <= t < b_)


def esc(t):
    import html as _html
    return _html.escape(str(t or ""), quote=False)


def b(texto, dado):
    return {"text": texto, "callback_data": dado}


def h_(texto):
    import html as _html
    return _html.escape(str(texto), quote=False)


MSG_TRAVADO = "🛑 O administrador interrompeu o Já SEI!\nAs tarefas com IA e o acesso ao SEI ficam parados até a liberação."


class _Esperas(dict):
    """chat -> {acao, extra, ate, unidade}: a unidade ativa ao perguntar fica gravada em todo ponto que cria."""
    def __setitem__(self, chat, espera):
        espera.setdefault("unidade", sei_unidades.ativa())
        super().__setitem__(chat, espera)


ESPERAS = _Esperas()            # pergunta em aberto de cada pessoa


def normalizar_txt(t):
    import unicodedata
    t = "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9 ]+", " ", t).split()


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import jasei.fila_pedidos as FP  # noqa: E402
import sei_bot as B  # noqa: E402
import jasei.sei_chrome as SC  # noqa: E402
import jasei.rotinas as RT  # noqa: E402
import jasei.usuarios as US  # noqa: E402
import jasei.analise as AN  # noqa: E402
