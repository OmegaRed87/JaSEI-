"""jasei/usuarios.py - parte do robô do Já SEI! separada do sei_bot.py.
O que ainda mora no sei_bot.py é chamado por B.nome; o de outros módulos, pelo alias deles."""
import fcntl
import functools
import hashlib
import sei_unidades
import sei_visibilidade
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


ARQ_USUARIOS = N.arquivo_privado("usuarios.json")
# 2026-10-30.1: níveis pedidos pelo Gustavo. Administrador: tudo. Diretor: relatórios da unidade e das gerências que
# chefia, ler processos, pedir análises (aprovadas pelo administrador), criar e assinar documentos com a própria
# matrícula e senha. Gerente: o mesmo, com o relatório da sua gerência. Servidor: ler, pedir análises, criar e assinar.
# Observador: só observa.
NIVEIS = {"diretor": "Diretor", "gerente": "Gerente", "servidor": "Servidor", "observador": "Observador"}
GENEROS = {"f": "Feminino", "m": "Masculino", "-": "Não informado"}


def rotulo_nivel(nivel, cadastro):
    if nivel in ("servidor", "diretor"):
        base = NIVEIS[nivel]
        genero = cadastro.get("genero")
        sufixo = "a" if genero == "f" else "" if genero == "m" else "(a)"
        return base + sufixo
    return NIVEIS.get(nivel, nivel)


NIVEIS_ANTIGOS = {"consulta": "observador", "completo": "servidor", "colaborador": "servidor"}
DESCR_NIVEL = {"diretor": "relatórios da unidade e das gerências que chefia; lê processos, pede análises (a detalhada, com "
                          "aprovação do administrador), cria documentos e assina com a sua matrícula e senha",
               "gerente": "relatórios da sua gerência; lê processos, pede análises (a detalhada, com aprovação do administrador), "
                          "cria documentos e assina com a sua matrícula e senha",
               "servidor": "lê processos, pede análises (a detalhada, com aprovação do administrador), cria documentos e assina com "
                           "a sua matrícula e senha",
               "observador": "só observa: consulta a caixa, os processos, a busca e as novidades"}
TRABALHAM = ("diretor", "gerente", "servidor")   # pedem análise, criam e assinam documentos


def sigla_curta(texto):
    return (texto or "").strip().upper().rsplit("/", 1)[-1].strip()


def recebe_relatorios(u, *, caixa=None):
    """Relatório de gestão da caixa que a pessoa chefia."""
    return (u.get("nivel") in ("gerente", "diretor", "superintendente") and not u.get("suspenso")
            and (caixa or u.get("lotacao")) in caixas_da_lotacao(u))


def pode_ver_demandas(chat, sigla):
    """14/12/2026 (dono): a planilha de demandas por servidor é só da gerência e da diretoria da caixa."""
    if chat == N.CHAT_ID:
        return True
    cadastro = ler_usuarios()
    return not cadastro.get("_ilegivel") and recebe_relatorios(cadastro["usuarios"].get(str(chat), {}), caixa=sigla)


def pode_juntar(chat, sigla):
    """17/12/2026 (dono, revisão Astra): ✅ da juntada por relacionamento — administrador ou chefia da caixa."""
    return pode_ver_demandas(chat, sigla)


def pode_distribuir(chat, sigla):
    equipe, _ = sei_unidades.equipe(sigla)
    if not equipe or not sei_unidades.marcadores(sigla):
        return False
    if chat == N.CHAT_ID:
        return True
    cadastro = ler_usuarios()
    return not cadastro.get("_ilegivel") and recebe_relatorios(cadastro["usuarios"].get(str(chat), {}), caixa=sigla)
ARQ_PEDIDOS = N.arquivo_privado("pedidos.json")            # pedidos de acesso em aberto (sobrevivem a reinícios do robô)


class Pedidos(dict):
    """Dicionário de pedidos que se grava sozinho a cada mudança."""
    trava = threading.RLock()

    def gravar(self):
        with self.trava:
            self._gravar()

    def _gravar(self):
        try:
            N._gravar_json_atomico(ARQ_PEDIDOS, {str(k): v for k, v in self.items()}, modo=0o600)
        except Exception:
            pass

    def __setitem__(self, k, v):
        with self.trava:
            super().__setitem__(k, v)
            self._gravar()

    def pop(self, k, *padrao):
        with self.trava:
            r = super().pop(k, *padrao)
            self._gravar()
            return r

    def atualizar(self, chat, anterior, **campos):
        with self.trava:
            if self.get(chat) is not anterior:
                return False
            anterior.update(campos)
            self._gravar()
            return True

    def copia(self):
        with self.trava:
            return {k: v.copy() for k, v in self.items()}


PEDIDOS = Pedidos()
try:
    for _k, _v in json.loads(ARQ_PEDIDOS.read_text(encoding="utf-8")).items():
        dict.__setitem__(PEDIDOS, int(_k), _v)
except Exception:
    pass
# Observador: só observa. Diretor, gerente e servidor: pedem análise (com aprovação), criam e assinam documentos.
# Administrador (você): tudo, inclusive desempenho, usuários e o registro de atividades.
SO_COMPLETO = {"/analisar", "/minutas"}         # nome antigo: o que o observador não faz
SO_ADMIN = {"/fila", "/varrer", "/tokens", "/domteste", "/agy", "/usuarios", "/convidar", "/painel", "/desempenho", "/atividade", "/chrome", "/revisoes", "/rotina", "/log",
            "/acompanhar", "/desacompanhar", "/marcar", "/acompanhamento", "/cota", "/arvore", "/minuciosa", "/profunda", "/plano",
            "/novo", "/relatorio", "/afastamento", "/auditoria", "/finalizar", "/liberar", "/melhorias",
            "/ia", "/nova_conta"}
BOTOES_COMPLETO = ("anl:", "var:", "nv:", "ok:", "cf:", "da:", "ca:", "am:", "ao:", "aq:", "aqm:", "aqe:", "ask:analisar", "rv:", "pq:", "sg:", "sk:",
                   "rd:", "rt:", "ro:", "mg:", "mj:", "ma:", "mu:", "mx:", "mxs:", "mt:", "mf:", "mm:", "mc:", "mcx:", "mcf:", "px:", "go:minutas", "pz:", "gs:", "ge:", "gr:", "gu:", "gob:", "pt:", "pp:", "pn:", "pnx:", "pa:", "ps:", "ar:", "cc:", "mdc:", "dmr:",
                   "ms:", "mk:", "mv:", "mds:", "pnm:", "rs:",   # 23/12/2026 (dono): criar o rascunho no SEI é de quem trabalha
                   "lp:", "lm:", "lq:", "lx:", "op:", "pj:", "pjs:", "pjn:", "pjo:", "pjd:",
                   "od:m:", "od:r:", "od:a:", "od:j:", "od:sin:", "od:gen:")   # 🧑‍💼 decidir: quem orça; a lista (od:lst, od:it) é aberta
# Preparar envio, juntar arquivo e abrir o Chrome: só você. Criar rascunho é livre: o cuidado fica na assinatura e no envio.
# comparação entre servidores: só o administrador. 📊 Estatísticas (aj:estatisticas, md:, du:, go:meudes) é de todos com caixa (30/11)
BOTOES_DESEMPENHO = ("ds:", "dp:", "dr:", "dq:", "go:desempenho", "aj:desempenho")
# 2026-12-04.11 (dono): go:parar cobre os painéis com id e ks: cobre a confirmação global.
BOTOES_ADMIN = ("rg:", "ha:", "mf2:", "er:", "erx:", "gia:", "go:parar", "go:fundo_retomar", "ask:varrer", "aj:acoes", "apv:", "ptl:", "uh:", "ua:", "ut:", "uv:", "ug:", "ur:", "um:", "uy:", "un:", "ux:", "uxs:", "uc:", "at:", "uq:", "ud:", "rl:", "ds:", "dp:", "go:usuarios", "go:desempenho",
                "pe:", "pd:", "pk:", "ask:destino", "go:chrome", "go:entrar", "uz:", "uw:", "ue:",
                "ub:", "up:", "ask:msg_usuario", "ask:aviso_todos", "rv:", "rr:", "rsa:", "go:revisoes", "go:revsaidas", "go:log", "go:rotina", "aj:admin", "aj:sistema", "ufi:",
                "go:plano", "go:fundo_dia", "go:claude_login", "go:cota", "go:claude_deck", "go:claude_pronto",
                "cf:minuciosa", "go:parar_minuc", "pjv:",
                "ac:", "ask:acompanhar", "ask:desacompanhar", "ask:marcar", "rn:", "np:", "rz:", "rq:", "ks:",
                # "dmp:" saiu daqui em 2026-11-11: as palavras-chave do Diário Oficial são de cada usuário
                # (dom_palavras_gravar grava no cadastro de quem pede), não do administrador
                "oj:",                          # 📎 juntar o orçamento ao SEI (navegador do robô)
                "pg:",                          # painel do gestor: convites e acessos
                "cx:continuar", "cx:encerrar") + BOTOES_DESEMPENHO  # decisão depois da queda de conexão (a pergunta só vai ao admin)
# Perguntas que um botão (callback "ask:<tipo>") pode abrir. As outras (edit_usuario, correcao, texto_minuta,
# claude_email...) só são abertas pelo código, depois do botão próprio, que já passou pela permissão.
ASK_POR_BOTAO = frozenset({"processo", "buscar", "varrer", "analisar", "doc", "destino", "pergunta", "acompanhar",
                           "desacompanhar", "marcar", "msg_usuario", "aviso_todos"})
# Contato do administrador mostrado a quem pede acesso (pode ser trocado no telegram.json:
# "admin_nome", "admin_telegram" (@usuario) e "admin_whatsapp"). O @ do Telegram é preenchido sozinho.
ADMIN_CONTATO = {"nome": "Gustavo Nunes", "telegram": "", "whatsapp": "62 99802-0123"}


class _TravaUsuarios:
    def __init__(self):
        self.trava = threading.RLock()
        self.nivel = 0

    def __enter__(self):
        self.trava.acquire()
        try:
            if not self.nivel:
                # 2026-12-22 (auditoria): o cadastro é substituído a cada gravação, a trava precisa de arquivo próprio.
                self.arquivo = ARQ_USUARIOS.with_suffix(".lock").open("a")
                fcntl.flock(self.arquivo, fcntl.LOCK_EX)
            self.nivel += 1
        except BaseException:
            self.trava.release()
            raise

    def __exit__(self, *exc):
        try:
            self.nivel -= 1
            if not self.nivel:
                self.arquivo.close()
        finally:
            self.trava.release()


USUARIOS_TRAVA = _TravaUsuarios()


def ler_usuarios():
    from sei_resumo import ler_json_objeto
    try:
        d = ler_json_objeto(ARQ_USUARIOS, opcional=True)
        if (not isinstance(d.get("recusados", []), list)
                or any(not isinstance(d.get(k, {}), dict) or not all(isinstance(v, dict) for v in d.get(k, {}).values())
                       for k in ("usuarios", "convites"))):
            raise ValueError("Cadastro inválido")
    except (OSError, ValueError) as e:
        # arquivo ilegível (queda de energia, cartão): NÃO é cadastro vazio. Guarda uma cópia e marca, para ninguém
        # gravar o vazio por cima (gravar_usuarios recusa) e ninguém cair no fluxo de pedido de acesso (nivel_de).
        d = {"_ilegivel": True}
        try:
            copia = ARQ_USUARIOS.with_name(ARQ_USUARIOS.name + ".corrompido")
            if not copia.exists():
                shutil.copy2(ARQ_USUARIOS, copia)
                N.evento("erro", onde="ler_usuarios", erro=repr(e)[:200])
        except Exception:
            pass
    d.setdefault("usuarios", {})
    d.setdefault("recusados", [])
    d.setdefault("convites", {})
    for u in d["usuarios"].values():           # níveis da versão anterior
        u["nivel"] = NIVEIS_ANTIGOS.get(u.get("nivel"), u.get("nivel"))
    for c in d["convites"].values():
        c["nivel"] = NIVEIS_ANTIGOS.get(c.get("nivel"), c.get("nivel"))
    return d


def gravar_usuarios(d):
    if d.get("_ilegivel"):                      # o cadastro não abriu: gravar agora apagaria todos os usuários
        print("(usuários) cadastro ilegível: gravação recusada; restaure o arquivo", flush=True)
        N.evento("erro", onde="gravar_usuarios", erro="Cadastro ilegível")
        return False
    N._gravar_json_atomico(ARQ_USUARIOS, d, indent=1)
    return True


def nivel_de(chat):
    if chat == N.CHAT_ID:
        return "admin"
    d = ler_usuarios()
    u = d["usuarios"].get(str(chat)) or {}
    if u.get("suspenso") or d.get("_ilegivel"):   # cadastro ilegível: fechado até o administrador restaurar
        return "suspenso"
    return u.get("nivel")


def unidades_do_chat(chat):
    """Caixas que a pessoa vê (o administrador vê todas)."""
    if chat == N.CHAT_ID:
        return list(sei_unidades.perfis())
    cadastro = ler_usuarios()
    u = cadastro["usuarios"].get(str(chat)) or {}
    return [] if cadastro.get("_ilegivel") or u.get("suspenso") else sei_unidades.unidades_de(u)


NEGADO_RESTRITO = "🔒 Processo restrito. Você não tem acesso a ele por aqui.\nConfira no SEI se sua unidade tem acesso."


def unidades_sei_do_chat(chat):
    perfis = sei_unidades.perfis()
    return {perfis[s]["sei"] for s in unidades_do_chat(chat)}


def inspecionar_coletas(chat, numero=None, atuais=None, caixa_alvo=None):
    admin = chat == N.CHAT_ID
    return sei_visibilidade.inspecionar_coletas(
        set() if admin else unidades_sei_do_chat(chat), numero, atuais, caixa_alvo, admin=admin)


def filtro_exportacao(chat):
    return None if chat == N.CHAT_ID else sei_visibilidade.filtro_caixas(unidades_do_chat(chat))


def filtro_processos(chat):
    """Carrega a inspeção uma vez para uma listagem, sem reler as análises de cada resultado."""
    from sei_texto import so_digitos

    if chat == N.CHAT_ID:
        return None
    try:
        ocultos, _ = inspecionar_coletas(chat)
    except (OSError, ValueError):
        return lambda numero: False
    return lambda numero: so_digitos(numero) not in ocultos


def pode_ver_processo(chat, numero):
    """Uma cópia pública, parcial ou ausente não apaga uma restrição histórica."""
    from sei_texto import so_digitos

    if chat == N.CHAT_ID:
        return True
    try:
        ocultos, _ = inspecionar_coletas(chat)
        return so_digitos(numero) not in ocultos
    except (OSError, ValueError):
        return False


def multiunidade(chat):
    return len(unidades_do_chat(chat)) > 1


_TRAVA_UNIDADE_ATIVA = threading.Lock()


def _ler_unidades_ativas():
    try:
        return json.loads(sei_unidades.estado("_unidade_ativa.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def unidade_ativa_de(chat):
    minhas = unidades_do_chat(chat)
    escolhida = _ler_unidades_ativas().get(str(chat))
    return escolhida if escolhida in minhas else (minhas[0] if minhas else sei_unidades.PADRAO)


def definir_unidade_ativa(chat, sigla):
    if sigla not in unidades_do_chat(chat):
        raise ValueError(f"{sigla} não é uma caixa desta pessoa")
    with _TRAVA_UNIDADE_ATIVA:          # duas escolhas ao mesmo tempo: ler+gravar juntos, nenhuma se perde
        d = _ler_unidades_ativas()
        d[str(chat)] = sigla
        N._gravar_json_atomico(sei_unidades.estado("_unidade_ativa.json"), d)


def nome_de(chat):
    if chat == N.CHAT_ID:
        return "Administrador"
    u = ler_usuarios()["usuarios"].get(str(chat)) or {}
    return u.get("nome") or str(chat)


NIVEIS_PAINEL = ("diretor", "gerente", "servidor", "observador", "completo", "consulta")   # com o admin: quem entra no painel


def pode_ver_desempenho(nivel):
    return nivel == "admin"


MSG_SEM_CAIXA = ("Sua lotação ainda não foi confirmada pelo administrador. "
                 "Até lá, você só consulta processos públicos pelo número.")
SEM_CAIXA_BOTOES = ("aj:", "docs:", "full:", "pv:", "ask:processo", "dm:cad:", "dmp:")   # m13: Diário
SEM_CAIXA_COMANDOS = ("/start", "/ajuda", "/processo")   # /buscar: só com o número do processo (permitido)


def caixas_da_lotacao(u):
    """Caixas que vêm da lotação (e, para diretor, as gerências da diretoria): o botão uy: não as desmarca."""
    if not u.get("lotacao"):
        return []
    subordinadas = sei_unidades.gerencias_da_diretoria(u["lotacao"]) if u.get("nivel") in ("diretor", "superintendente") else []
    return [u["lotacao"], *subordinadas]


def lotacoes_editaveis(u):
    perfis = sei_unidades.perfis()
    superiores = {sigla_curta(p.get("diretoria")) for p in perfis.values()} - perfis.keys() - {""}
    return [*perfis, *(sorted(superiores) if u.get("nivel") in ("diretor", "superintendente") else [])]


def sem_caixa(chat):
    """Não-admin sem lotação confirmada (nenhuma caixa): só consulta processo público."""
    return str(chat) != str(N.CHAT_ID) and not unidades_do_chat(chat)


FERRAMENTA_DO_BOTAO = {"cc:": "projeto", "ctr:": "projeto", "op:": "orcamento", "lp:": "licitacao", "lq:": "licitacao", "mdc:": "medicao", "mds:": "medicao"}


def tem_ferramenta(nome, sigla=None):
    """A caixa (padrão: a ativa) declara a ferramenta no perfil (unidades/<SIGLA>.json, "ferramentas")."""
    return nome in (sei_unidades.perfis().get(sigla or sei_unidades.ativa()) or {}).get("ferramentas", [])


def ferramenta_bloqueada(botao):
    return any(botao.startswith(p) and not tem_ferramenta(n) for p, n in FERRAMENTA_DO_BOTAO.items())


def permitido(nivel, comando="", texto="", botao=""):
    if comando == "/resolver_caixa" or botao.startswith("rc:"):
        if botao.startswith("rc:") and botao != "rc:abrir" and not botao.startswith("rc:gerar:"):
            return N.chat_atual() == N.CHAT_ID
        return pode_ver_demandas(N.chat_atual(), sei_unidades.ativa())
    if botao.startswith("dsv:"):
        return pode_ver_demandas(N.chat_atual(), sei_unidades.ativa())
    if botao.startswith("jtd:"):                # 🔗 juntada (17/12/2026)
        return pode_juntar(N.chat_atual(), sei_unidades.ativa())
    if comando == "/distribuir" or botao.startswith("dca:"):
        return pode_distribuir(N.chat_atual(), sei_unidades.ativa())
    if ferramenta_bloqueada(botao):             # vale também para o admin: a função não existe nesta caixa
        return False
    if nivel == "admin":
        return True
    if sem_caixa(N.chat_atual()):
        if botao == "aj:estatisticas":           # as estatísticas são da caixa: sem caixa, não há o que mostrar
            return False
        livre = not botao and not comando.startswith("/") and bool(texto or comando)
        e_numero = lambda t: bool(N.NUMERO.search(t)) and not N.NUMERO.sub("", t).strip()
        so_numero = livre and e_numero(texto)
        busca_numero = comando == "/buscar" and e_numero(texto.split(None, 1)[1] if " " in texto.strip() else "")
        espera = N.ESPERAS.get(N.chat_atual()) or {}
        return not botao.startswith(BOTOES_ADMIN) and (     # aj:admin/aj:acoes ficam com o admin
            comando in SEM_CAIXA_COMANDOS or botao.startswith(SEM_CAIXA_BOTOES) or so_numero or busca_numero
            or (livre and time.time() <= espera.get("ate", 0)))   # número puro ou resposta a pergunta do robô (no prazo)
    if botao == "pg:meu":                       # 📊 Painel: link direto para quem já tem acesso ao painel
        return nivel in NIVEIS_PAINEL
    if (comando == "/varrer" and nivel in TRABALHAM and len(N.numeros_do_texto(texto)) == 1
            and not re.search(r"complet|tud[oa]|sem\s*limite|aceitar", texto, re.I)):
        return True                             # 🔄 Atualizar do SEI de UM processo (botão var: do cartão; agy A26)
    if comando in SO_ADMIN or botao.startswith(BOTOES_ADMIN):
        return False
    if comando == "/palavras" and re.search(r"^\S+\s+[+-]", texto):
        return False                            # a lista é global (todas as caixas): só o admin muda; listar fica aberto
    if nivel in TRABALHAM:
        return True
    if comando in SO_COMPLETO or botao.startswith(BOTOES_COMPLETO):
        return False
    return True


def avisar_bloqueio(botao=""):
    nivel = nivel_de(N.chat_atual())
    if botao.startswith("dca:"):
        texto = "🔒 A distribuição está disponível para a chefia das unidades com equipe e marcadores cadastrados."
    elif botao.startswith("jtd:"):
        texto = "🔒 A juntada é confirmada pelo administrador ou pela chefia da caixa."
    elif ferramenta_bloqueada(botao):
        texto = "🔒 Esta função é de outra caixa."
    elif sem_caixa(N.chat_atual()):
        texto = MSG_SEM_CAIXA
    else:
        cadastro = ler_usuarios()["usuarios"].get(str(N.chat_atual()), {})
        texto = (f"🔒 Esta função é do administrador.\nO seu nível de acesso é <b>{rotulo_nivel(nivel, cadastro)}</b>: "
                 f"{DESCR_NIVEL.get(nivel, '')}. Se precisar dela, peça ao administrador."
                 if nivel in NIVEIS else "🔒 Esta função é do administrador.")
    linha = [N.b("🏠 Início", "aj:inicio")] if sem_caixa(N.chat_atual()) else [N.b("📥 Caixa", "go:caixa"), N.b("🏠 Início", "aj:inicio")]
    N.enviar(texto, html=True, botoes={"inline_keyboard": [linha]})     # m1: sem caixa, o 📥 só repetia o aviso


ULTIMO_USO = {}                                # chat → hora da última ação (alerta de uso ao administrador)


def alertar_uso(chat, acao, detalhe):
    """Outro usuário começou a usar o robô (após ALERTA_USO_MIN sem atividade): avisa o administrador em uma
    linha. O detalhe fica no 📜 Atividade."""
    if not (N.ALERTA_USO_MIN and N.CHAT_ID) or str(chat) == str(N.CHAT_ID):
        return
    agora = time.time()
    anterior = ULTIMO_USO.get(chat, 0)
    ULTIMO_USO[chat] = agora
    if agora - anterior < N.ALERTA_USO_MIN * 60:
        return
    o_que = (str(detalhe)[:60] if acao == "botão" else acao if acao.startswith("/") else
             "mensagem de texto" if acao == "texto" else acao)
    try:
        N.enviar(f"👤 <b>{N.sem_tags_h(nome_de(chat))}</b> está utilizando o Já SEI! ({N.sem_tags_h(o_que)}, às "
               f"{datetime.now():%H:%M}).", html=True, chat=N.CHAT_ID,
               botoes={"inline_keyboard": [[N.b("📋 Atividade", f"at:{chat}:1")]]})
    except Exception:
        pass


ICONE_ATIVIDADE = {"/caixa": "📥", "/processo": "🗂️", "/buscar": "🔎", "/docs": "📎", "/doc": "📎", "/novidades": "📋",
                   "/varrer": "🔄", "/analisar": "🧠", "/planilha": "📊", "/status": "⏳", "botão": "•", "texto": "💬",
                   "documento": "📎", "acesso": "🔑"}


def _proc(d):
    try:
        return N.modulo_resumo().formatar_numero(d)
    except Exception:
        return d


def _doc(d, ordem):
    try:
        reg = json.loads((AN.pasta_do_processo(d) / "dados.json").read_text(encoding="utf-8"))
        nome = next((x["nome"] for x in reg.get("documentos", []) if str(x.get("ordem")) == str(ordem)), "")
        return f"documento {ordem}" + (f" ({nome})" if nome else "")
    except Exception:
        return f"documento {ordem}"


def _descrever_ia_aprofundar(acao, resto, digitos):
    pedido = AN.pedido_aprofundar(acao, resto)
    processo = _proc(digitos)
    if pedido is None:
        return f"selecionou IA para a análise detalhada do processo {processo}"
    slot = pedido["slot"]
    modelo = AN.nome_ia_aprofundar(slot, pedido["modelo"])
    if acao == "aqm" and AN.permite_esforco(pedido["conta"]):
        return f"selecionou {modelo} para a análise detalhada do processo {processo}"
    esforco = dict(AN.ESFORCOS_APROFUNDAR)[pedido["esforco"]]
    detalhe = f" · esforço {esforco.lower()}" if AN.permite_esforco(pedido["conta"]) else ""
    return f"pediu a análise detalhada do processo {processo} com {modelo} ({AN.CC.nome(slot)}{detalhe})"


def descrever_acao(dado):
    """Toque num botão, em português: o que foi feito, em qual processo e documento."""
    acao, _, resto = dado.partition(":")
    partes = resto.split(":")
    d = partes[0] if partes else ""
    o = partes[1] if len(partes) > 1 else ""
    try:
        f = {
            "mf2": lambda: (f"pulou o processo {_proc(partes[2])} da {o}" if d == "pular" else
                            {"resp": "consultou os respondidos", "voltar": "trouxe os pulados de volta"}.get(d, "abriu Minha fila")),
            "hc": lambda: f"abriu a história do processo {_proc(d)}",
            "ha": lambda: f"pediu para mandar arquivo do servidor no processo {_proc(d)}",
            "pc": lambda: f"abriu o cartão do processo {_proc(d)}",
            "full": lambda: f"abriu o Completo do processo {_proc(d)}",
            "docs": lambda: f"listou os documentos do processo {_proc(d)}",
            "dc": lambda: f"listou os {'desenhos' if len(partes) > 2 and partes[2] == 'd' else 'documentos'} do processo {_proc(d)}",
            "dk": lambda: f"abriu o {_doc(d, o)} do processo {_proc(d)}",
            "dl": lambda: f"baixou o {_doc(d, o)} do processo {_proc(d)}",
            "da": lambda: f"pediu a análise do {_doc(d, o)} do processo {_proc(d)}",
            "sg": lambda: f"pediu a prévia da assinatura do documento {o} do processo {_proc(d)}",
            "sk": lambda: f"usou a confirmação de assinatura do processo {_proc(d)}",
            "anl": lambda: f"pediu a análise do processo {_proc(d)}",
            "mdc": lambda: f"pediu a conferência da medição do processo {_proc(d)}",
            "am": lambda: f"pediu a análise detalhada do processo {_proc(d)}",
            "ao": lambda: f"pediu Opus para a análise detalhada do processo {_proc(d)}",
            "aq": lambda: f"abriu a escolha de IA para a análise detalhada do processo {_proc(d)}",
            "aqm": lambda: _descrever_ia_aprofundar(acao, resto, d),
            "aqe": lambda: _descrever_ia_aprofundar(acao, resto, d),
            "rv": lambda: f"pediu a revisão processual do processo {_proc(d)}",
            "rr": lambda: f"viu a revisão processual do processo {_proc(d)}",
            "var": lambda: f"pediu a atualização do processo {_proc(d)}",
            "rg": lambda: f"pediu a minuta de resposta do processo {_proc(d)}",
            "li": lambda: "tirou uma lição das conferências",
            "er": lambda: f"apontou erro na análise do processo {_proc(resto.partition(':')[0])}",
            "erx": lambda: "escolheu o alcance da correção",
            "ca": lambda: f"abriu a correção da análise do processo {_proc(d)}",
            "pj": lambda: f"abriu o Pensar junto sobre o processo {_proc(d)}",
            "pjs": lambda: f"saiu da conversa sobre o processo {_proc(d)}",
            "pjn": lambda: f"recomeçou a conversa sobre o processo {_proc(d)}",
            "rd": lambda: f"começou a redigir um documento no processo {_proc(d)}",
            "rs": lambda: f"pediu a resposta automática do processo {_proc(d)}",
            "pe": lambda: f"abriu o preparo de envio do processo {_proc(d)}",
            "pk": lambda: f"confirmou o preparo de envio do processo {_proc(d)} para {o}",
            "mk": lambda: f"confirmou criar no SEI a minuta {resto}",
            "mc": lambda: f"abriu a conferência da minuta {resto}", "mv": lambda: f"escolheu o nível de acesso {resto}",

            "ma": lambda: f"aprovou a minuta {resto}", "mx": lambda: f"abriu o descarte da minuta {resto}", "mxs": lambda: f"descartou a minuta {resto}",
            "mj": lambda: f"pediu ajuste na minuta {resto}", "mt": lambda: f"baixou a minuta {resto}",
            "mf": lambda: f"baixou as justificativas da minuta {resto}",
            "cx": lambda: "navegou na caixa" + (f" (filtro {':'.join(partes[1:])})" if len(partes) > 1 and partes[1] else ""),
            "go": lambda: f"abriu {resto}", "aj": lambda: f"menu {resto}",
            "cf": lambda: f"abriu a confirmação de {resto}", "ok": lambda: f"confirmou {resto}",
            "ask": lambda: f"abriu a pergunta {resto}",
            "ua": lambda: f"liberou o acesso de {nome_de(int(d)) if d.isdigit() else d} como {o}",
            "ur": lambda: f"recusou o pedido de {d}", "un": lambda: f"mudou o nível de {nome_de(int(d))} para {o}",
            "ux": lambda: f"abriu a remoção do acesso de {nome_de(int(d))}", "uxs": lambda: f"removeu o acesso de {nome_de(int(d))}",
            "uz": lambda: (f"confirmou a suspensão de {nome_de(int(d))}" if resto.endswith(":ok")
                           else f"abriu a suspensão ou pediu a reativação de {nome_de(int(d))}"),
            "ue": lambda: f"editou {o} de {nome_de(int(d))}", "uw": lambda: f"mandou mensagem a {nome_de(int(d))}",
            "gia": lambda: f"gerenciou IAs ({resto})",
        }.get(acao)
        if f:
            return f()
    except Exception:
        pass
    return descrever_botao(dado)


def descrever_botao(dado):
    acao, _, resto = dado.partition(":")
    nomes = {"dk": "abriu documento", "dl": "baixou documento", "dc": "documentos", "cx": "caixa", "pc": "cartão",
             "full": "completo", "docs": "documentos", "var": "varrer", "anl": "analisar", "da": "analisar documento",
             "bs": "buscar", "aj": "menu", "go": "ação", "ask": "pergunta", "ok": "confirmou", "cf": "confirmar"}
    return f"{nomes.get(acao, acao)} {resto}".strip()


def cmd_atividade(msg_id=None, chat_alvo=None, pagina=1):
    """Monitoramento: resumo dos últimos 7 dias e as ações mais recentes (de todos ou de uma pessoa)."""
    try:
        linhas_arq = N.ARQ_ATIVIDADE.read_text(encoding="utf-8").splitlines() if N.ARQ_ATIVIDADE.exists() else []
    except Exception:
        linhas_arq = []
    eventos = []
    for l in linhas_arq:
        try:
            e = json.loads(l)
        except Exception:
            continue
        if chat_alvo is None or str(e.get("chat")) == str(chat_alvo):
            eventos.append(e)
    eventos.reverse()
    semana = [e for e in eventos if e["t"] >= (datetime.now() - __import__("datetime").timedelta(days=7)).isoformat()]
    quem = nome_de(int(chat_alvo)) if chat_alvo else "todos os usuários"
    contagem = {}
    for e in semana:
        chave = e["acao"] if e["acao"] in ICONE_ATIVIDADE else "botão"
        contagem[chave] = contagem.get(chave, 0) + 1
    por_pessoa = {}
    for e in semana:
        por_pessoa[e["nome"]] = por_pessoa.get(e["nome"], 0) + 1
    import html as _html
    texto = [f"📋 <b>Atividade · {_html.escape(quem)}</b>",
             f"<i>Últimos 7 dias: {N.plural(len(semana), 'ação', 'ações')}</i> · " + "  ".join(
                 f"{ICONE_ATIVIDADE.get(k, '•')} {n}" for k, n in sorted(contagem.items(), key=lambda x: -x[1]))]
    if not chat_alvo and por_pessoa:
        texto.append("👤 " + " · ".join(f"{_html.escape(k)} {n}" for k, n in sorted(por_pessoa.items(), key=lambda x: -x[1])))
    por_pag = 15
    paginas = max(1, -(-len(eventos) // por_pag))
    pagina = min(max(1, pagina), paginas)
    texto.append("")
    for e in eventos[(pagina - 1) * por_pag: pagina * por_pag]:
        t = e["t"][8:10] + "/" + e["t"][5:7] + " " + e["t"][11:16]
        det = e["detalhe"] if e["acao"] != "botão" or " " in e["detalhe"] else descrever_botao(e["detalhe"])
        texto.append(f"{ICONE_ATIVIDADE.get(e['acao'], '•')} {t}" + ("" if chat_alvo else f" · <b>{_html.escape(e['nome'])}</b>")
                     + f" · {_html.escape(det[:90])}")
    if not eventos:
        texto.append("<i>Nenhuma atividade registrada.</i>")
    alvo = chat_alvo or "all"
    botoes = []
    if paginas > 1:
        botoes.append([N.b("◀️ Primeira", f"at:{alvo}:1"), N.b("◀️", f"at:{alvo}:{max(1, pagina - 1)}"),
                       N.b(f"{pagina}/{paginas}", "noop"), N.b("▶️", f"at:{alvo}:{min(paginas, pagina + 1)}"),
                       N.b("▶️ Última", f"at:{alvo}:{paginas}")])
    botoes.append([N.b("◀️ Usuários", "go:usuarios"), N.b("🏠 Início", "aj:inicio")])
    if msg_id:
        N.editar(msg_id, "\n".join(texto), botoes={"inline_keyboard": botoes})
    else:
        N.enviar("\n".join(texto), html=True, botoes={"inline_keyboard": botoes})


def avisar_admin(texto):
    if N.chat_atual() != N.CHAT_ID:
        N.enviar(texto, html=True, chat=N.CHAT_ID)


def descrever_pessoa(de):
    nome = " ".join(x for x in (de.get("first_name", ""), de.get("last_name", "")) if x) or "Sem nome"
    return nome, (f"@{de['username']}" if de.get("username") else "")


def _apagar_conversas(chat, unidades):
    for unidade in unidades:
        with sei_unidades.usar(unidade):
            PJ.apagar_do_chat(chat)


def conceder(chat, nivel, nome, usuario="", por="convite", gerencia="", matricula="", orgao="", lotacao=""):
    with USUARIOS_TRAVA:
        d = ler_usuarios()
        caixas_antes = set(sei_unidades.unidades_de(d["usuarios"].get(str(chat))))
        nivel = NIVEIS_ANTIGOS.get(nivel, nivel)
        d["usuarios"][str(chat)] = {"nome": nome, "usuario": usuario, "nivel": nivel, "gerencia": gerencia,
                                    "matricula": matricula, "orgao": orgao,
                                    **({"lotacao": lotacao} if lotacao in sei_unidades.perfis() else {}),
                                    "desde": datetime.now().strftime("%d/%m/%Y %H:%M"), "por": por}
        u = d["usuarios"][str(chat)]
        u["relatorio"] = u["relatorio_diario"] = recebe_relatorios(u)
        u["dom_pendente"] = True                 # pergunta do Diário Oficial no fim do cadastro (17/11/2026)
        if por == "convite":                     # pelo convite o nome é o do Telegram: pede o completo
            u["nome_pendente"] = True
        if chat in d["recusados"]:
            d["recusados"].remove(chat)
        if not gravar_usuarios(d):
            return False
        _apagar_conversas(chat, caixas_antes.difference(sei_unidades.unidades_de(u)))
    PEDIDOS.pop(chat, None)
    # 2026-12-05.9 (dono): escapa o primeiro nome nas mensagens HTML.
    primeiro = N.h_(nome.split()[0]) if nome else ""
    caixa = (f"Sua caixa é a <b>{sei_unidades.rotulo(lotacao)}</b>." if lotacao in sei_unidades.perfis()
             else "Sua lotação ainda não foi confirmada pelo administrador; até lá você só consulta processos públicos pelo número.")
    N.enviar(f"✅ <b>Acesso liberado{', ' + primeiro if primeiro else ''}</b> (nível {rotulo_nivel(nivel, u)})\n{caixa}\n"
           f"O Já SEI! é o assistente das caixas do SEI da SEINFRA. Com este nível você: {DESCR_NIVEL[nivel]}.\n"
           "Use os botões do teclado, logo abaixo, ou toque em 🏠 Início.", html=True, botoes=teclado_de(chat), chat=chat)
    MN.continuar_cadastro(chat)
    return True


def teclado_de(chat):
    """Teclado fixo com as permissões da pessoa (quem aprova é o administrador: chat_atual é o dele)."""
    anterior = getattr(N.ATUAL, "chat", None)
    N.ATUAL.chat = chat
    try:
        return MN.teclado_fixo(chat)
    finally:
        N.ATUAL.chat = anterior


def tratar_desconhecido(msg, texto):
    """Pessoa ainda sem acesso: cadastro pelo /start (4 perguntas, a caixa escolhida pela pessoa) e o administrador aceita."""
    chat = msg["chat"]["id"]
    nome, usuario = descrever_pessoa(msg.get("from") or {})
    if chat in ler_usuarios()["recusados"]:
        return
    pedido = PEDIDOS.get(chat)
    # 2026-12-05.9 (dono): escapa o primeiro nome nas mensagens HTML.
    primeiro = N.h_(nome.split()[0]) if nome else ""
    resposta = (texto or "").strip()
    livre = resposta and not resposta.startswith("/")
    # Pedido em 3 passos: nome completo → local de trabalho → matrícula. Depois vai para o administrador.
    if pedido and pedido.get("etapa") == "nome" and livre:
        if not PEDIDOS.atualizar(chat, pedido, nome_completo=resposta[:80], etapa="gerencia", quando=time.time()):
            return
        N.enviar(f"Obrigado, {N.h_(resposta.split()[0])}.\n" + PERGUNTA_LOCAL, html=True, chat=chat, botoes=teclado_caixas())
        return
    if pedido and pedido.get("etapa") == "gerencia" and livre:
        lotacao = caixa_do_local(resposta)
        gerencia = resposta[:60] if "/" in resposta or not lotacao else f"SEINFRA/{lotacao}"
        if not PEDIDOS.atualizar(chat, pedido, gerencia=gerencia, lotacao=lotacao, etapa="orgao", quando=time.time()):
            return
        N.enviar("📍 Pergunta 3 de 4: qual é o seu <b>órgão no SEI</b>, o mesmo que você escolhe na tela de login? "
               "(ex.: SEINFRA, SME, SMS)", html=True, chat=chat, botoes={"remove_keyboard": True})
        return
    if pedido and pedido.get("etapa") == "orgao" and livre:
        org = orgao_valido(resposta)
        if not org:
            N.enviar(f"Não reconheci “{N.sem_tags(resposta[:20])}”. Mande a sigla como aparece no login do SEI:\n"
                   f"{lista_orgaos()}", chat=chat)
            return
        if not PEDIDOS.atualizar(chat, pedido, orgao=org, etapa="matricula", quando=time.time()):
            return
        N.enviar("👤 Pergunta 4 de 4: qual é a sua <b>matrícula no SEI</b>? (ex.: m1526723; pode ter mais ou menos "
               "números) Com ela mostro os processos atribuídos a você. Se preferir, mande \"pular\".",
               html=True, chat=chat)
        return
    if pedido and pedido.get("etapa") == "matricula" and livre:
        mat = "" if resposta.lower() == "pular" else matricula_valida(resposta)
        if resposta.lower() != "pular" and not mat:
            N.enviar("Não reconheci a matrícula. Mande algo como m1526723 (ou \"pular\").", chat=chat)
            return
        if not PEDIDOS.atualizar(chat, pedido, matricula=mat, etapa="enviado", quando=time.time()):
            return
        nome_p = pedido.get("nome_completo") or nome
        # 2026-12-05.10 (dono): só acrescenta a vírgula se houver nome.
        saudacao = f", {N.h_(nome_p.split()[0])}" if nome_p else ""
        N.enviar(f"✅ <b>Pedido enviado ao administrador</b>{saudacao}.\n"
               "Você recebe uma mensagem aqui quando ele responder.\n\n" + contato_admin(), html=True, chat=chat)
        N.enviar(f"👤 <b>Pedido de acesso ao Já SEI!</b>\n\n<b>{N.sem_tags_h(nome_p)}</b>"
               + (f" ({N.sem_tags_h(nome)} no Telegram)" if nome and nome != nome_p else "") + (f" {usuario}" if usuario else "")
               + f"\n📍 {N.sem_tags_h(pedido.get('gerencia', ''))}"
               + (f" · órgão no SEI: <b>{pedido['orgao']}</b>" if pedido.get("orgao") else "")
               + f"\n📥 {texto_caixa_pedido(pedido)}"
               + (f"\n👤 Matrícula {pedido['matricula']} <i>(confira se é dela)</i>" if pedido.get("matricula") else "\n👤 Sem matrícula")
               + f"\n<i>chat {chat} · {datetime.now():%d/%m %H:%M}</i>\n\n"
               + "\n".join(f"{NIVEIS[n]}: {DESCR_NIVEL[n]}." for n in NIVEIS)
               + "\n\n<i>Liberar como:</i>",
               html=True, chat=N.CHAT_ID, botoes=_botoes_pedido(chat, pedido))
        return
    if pedido and time.time() - pedido["quando"] < 24 * 3600:
        perguntas = {"nome": "👤 Qual é o seu <b>nome completo</b>?",
                     "orgao": "📍 Qual é o seu <b>órgão no SEI</b>? (ex.: SEINFRA, SME, SMS)",
                     "gerencia": PERGUNTA_LOCAL,
                     "matricula": "👤 Qual é a sua <b>matrícula no SEI</b>? (ou \"pular\")"}
        if pedido.get("etapa") in perguntas:
            N.enviar(perguntas[pedido["etapa"]], html=True, chat=chat,
                     botoes=teclado_caixas() if pedido["etapa"] == "gerencia" else None)
        else:
            N.enviar(f"⏳ {primeiro + ', o' if primeiro else 'O'} seu pedido já está com o administrador. Você recebe "
                   "uma mensagem aqui quando ele responder.\n\n"
                   + contato_admin(), html=True, chat=chat)
        return
    if len([x for x in PEDIDOS.copia().values() if time.time() - x["quando"] < 3600]) >= 5:
        return                                   # proteção contra excesso de pedidos
    PEDIDOS[chat] = {"nome": nome, "usuario": usuario, "quando": time.time(), "etapa": "nome"}
    N.enviar(f"Olá{', ' + primeiro if primeiro else ''}! O <b>Já SEI!</b> é o assistente das caixas do SEI da SEINFRA.\n\n"
           "🔒 O administrador precisa autorizar seu acesso.\nResponda a 4 perguntas para que eu envie o pedido.\n\n"
           + contato_admin() + "\n\n👤 Para começar: qual é o seu <b>nome completo</b>?",
           html=True, chat=chat)


PERGUNTA_LOCAL = ("📍 Pergunta 2 de 4: em qual <b>caixa</b> você trabalha? Toque num dos botões abaixo. "
                  "Se for outro lugar, escreva a secretaria e a gerência (ex.: SEINFRA/GERSOV).")


def teclado_caixas():
    """Teclado com as caixas do robô (a resposta chega como texto, igual a quem digita)."""
    bts = [{"text": sei_unidades.rotulo(s)} for s in sei_unidades.perfis()]
    return {"keyboard": [bts[i:i + 2] for i in range(0, len(bts), 2)], "resize_keyboard": True, "one_time_keyboard": True}


def caixa_do_local(texto):
    """Sigla da caixa na resposta (botão '📐 GEREST' ou 'SEINFRA/GEREST'), ou '' se não for uma das caixas.
    Duas caixas citadas ("saí da GEREST, estou na GERSOV/GERCON") é ambíguo: fica sem caixa e o administrador ajusta."""
    t = (texto or "").strip()
    exata = next((s for s in sei_unidades.perfis() if t == sei_unidades.rotulo(s)), "")
    if exata:
        return exata
    citadas = {s for s in sei_unidades.perfis() if s in re.findall(r"[A-Z0-9]+", t.upper())}
    return citadas.pop() if len(citadas) == 1 else ""


def caixa_do_pedido(pedido):
    """Pedidos feitos antes de 30/11 não têm "lotacao": a caixa sai do local de trabalho informado."""
    s = pedido["lotacao"] if "lotacao" in pedido else caixa_do_local(pedido.get("gerencia", ""))
    return s if s in sei_unidades.perfis() else ""


def texto_caixa_pedido(pedido):
    s = caixa_do_pedido(pedido)
    return (f"Caixa: <b>{sei_unidades.rotulo(s)}</b>" if s in sei_unidades.perfis()
            else "Sem caixa no Já SEI! (o local não é uma das caixas): só consulta processos públicos pelo número")


def contato_admin():
    """Como falar direto com o administrador (configurável no telegram.json)."""
    try:
        cfg = json.loads(N.CONFIG.read_text(encoding="utf-8"))
    except Exception:
        cfg = {}
    nome = cfg.get("admin_nome") or ADMIN_CONTATO["nome"]
    tg = cfg.get("admin_telegram") or ADMIN_CONTATO["telegram"]
    zap = cfg.get("admin_whatsapp") or ADMIN_CONTATO["whatsapp"]
    linhas = [f"💬 Se preferir, fale direto com o administrador, <b>{N.sem_tags_h(nome)}</b>:"]
    if tg:
        tg_link = tg if tg.startswith("http") else f"https://t.me/{tg.lstrip('@')}"
        linhas.append(f"• Telegram: {tg_link}")
    if zap:
        d = re.sub(r"\D", "", zap)
        linhas.append(f"• WhatsApp: https://wa.me/{'55' + d if not d.startswith('55') else d} ({N.sem_tags_h(zap)})")
    return "\n".join(linhas)


def orgao_valido(texto):
    try:
        from sei_credencial import orgao_valido as _ov
        return _ov(texto)
    except Exception:
        t = (texto or "").strip().upper()
        return t if re.fullmatch(r"[A-Z]{2,12}", t) else ""


def lista_orgaos():
    try:
        from sei_credencial import ORGAOS
        return ", ".join(ORGAOS)
    except Exception:
        return "SEINFRA, SME, SMS…"


def matricula_valida(texto):
    """'m1526723', 'M1526723' ou '1526723' -> 'm1526723' (de 3 a 10 dígitos); senão ''.
    1/12: o servidor escreve também com o vínculo ('1042009-01', 'm1042009/2'): o login do SEI é só a parte antes."""
    from sei_credencial import normalizar_matricula
    return normalizar_matricula(texto)


def matricula_de(chat):
    """Matrícula no SEI de quem está falando: a da credencial (administrador) ou a informada."""
    if chat == N.CHAT_ID:
        try:
            from sei_credencial import ler
            c = ler()
            if c and c.get("usuario"):
                return c["usuario"]
        except Exception:
            pass
        try:
            return json.loads(N.CONFIG.read_text(encoding="utf-8")).get("matricula", "")
        except Exception:
            return ""
    return (ler_usuarios()["usuarios"].get(str(chat)) or {}).get("matricula", "")


def pode_assinar(chat):
    """2026-10-30.1: diretor, gerente e servidor assinam com a própria matrícula e senha (o nível dá o direito)."""
    if chat == N.CHAT_ID:
        return True
    u = ler_usuarios()["usuarios"].get(str(chat)) or {}
    return bool(u.get("nivel") in TRABALHAM and not u.get("suspenso") and u.get("matricula"))


def quem_sou(chat):
    """Matrícula e nome de quem pergunta, para o filtro 🙋 Atribuídos a mim da caixa (sei_resumo.atribuido_a_mim)."""
    nome = ADMIN_CONTATO.get("nome", "") if chat == N.CHAT_ID else \
        (ler_usuarios()["usuarios"].get(str(chat)) or {}).get("nome", "")
    return {"matricula": matricula_de(chat), "nome": nome}


def ultima_atividade():
    """chat -> (data da última ação, ações nos últimos 7 dias)."""
    res = {}
    try:
        linhas = N.ARQ_ATIVIDADE.read_text(encoding="utf-8").splitlines()[-20000:] if N.ARQ_ATIVIDADE.exists() else []
    except Exception:
        linhas = []
    limite = (datetime.now() - __import__("datetime").timedelta(days=7)).isoformat()
    for l in linhas:
        try:
            e = json.loads(l)
        except Exception:
            continue
        c = str(e.get("chat"))
        ult, n = res.get(c, ("", 0))
        res[c] = (max(ult, e["t"]), n + (1 if e["t"] >= limite else 0))
    return res


def cmd_usuarios(msg_id=None, detalhe=None, grupo="", aviso=""):
    d = ler_usuarios()["usuarios"]
    ativ = ultima_atividade()
    if detalhe:
        u = d.get(str(detalhe))
        if not u:
            return cmd_usuarios(msg_id)
        ult, n7 = ativ.get(str(detalhe), ("", 0))
        if pode_assinar(int(detalhe)):
            assinatura = "sim"
        elif u.get("suspenso"):
            assinatura = "não (suspenso)"
        elif u.get("nivel") not in TRABALHAM:
            assinatura = "não (nível)"
        else:
            assinatura = "falta a matrícula"
        texto = (f"👤 <b>{N.sem_tags_h(u['nome'])}</b> {N.sem_tags_h(u.get('usuario') or '')}"
                 + ("  🔒 <b>acesso suspenso</b>" if u.get("suspenso") else "") + "\n"
                 f"📍 Local: <b>{N.sem_tags_h(u.get('gerencia') or 'não informado')}</b>\n"
                 f"🏛️ Órgão no SEI: <b>{N.sem_tags_h(u.get('orgao') or 'não informado')}</b>\n"
                 f"👤 Matrícula: <b>{N.sem_tags_h(u.get('matricula') or 'não informada')}</b>\n"
                 f"Nível: <b>{rotulo_nivel(u['nivel'], u)}</b> — {DESCR_NIVEL.get(u['nivel'], '')}\n"
                 f"📍 Lotação: <b>{N.sem_tags_h(u.get('lotacao') or 'não confirmada')}</b>\n"
                 + (f"👤 Chefia: <b>{N.sem_tags_h(', '.join(u.get('chefia') or []) or u.get('gerencia') or '—')}</b>\n"
                    if u.get("nivel") == "diretor" else "")
                 + f"✍️ Assina pelo Já SEI!: <b>{assinatura}</b>\n"
                 + (f"📊 Relatório semanal das unidades que chefia: <b>{'recebe' if u.get('relatorio') else 'não recebe'}</b>\n"
                    f"📅 Relatório diário das unidades que chefia: <b>{'recebe' if u.get('relatorio_diario') else 'não recebe'}</b>\n"
                    if recebe_relatorios(u) else "📊 Relatórios: <b>não recebe</b> (gerentes e diretores recebem os relatórios das unidades que chefiam)\n")
                 + f"📰 Leitura do Diário: <b>{'recebe' if u.get('dom_auto') else 'não recebe'}</b>\n"
                 f"📅 Desde {N.sem_tags_h(u.get('desde') or '')} · {N.sem_tags_h(u.get('por') or '')}\n"
                 f"⏳ Última atividade: {ult[8:10] + '/' + ult[5:7] + ' ' + ult[11:16] if ult else 'nenhuma'}"
                 f" · {N.plural(n7, 'ação', 'ações')} em 7 dias")
        # 2026-12-06.1 (dono): a ficha reúne atalhos e cada grupo edita os mesmos dados de antes.
        if grupo == "acesso":
            texto = "👤 <b>Acesso e caixas</b>\n\n" + texto
            niveis = [N.b(("✅ " if u["nivel"] == n else "") + r, f"un:{detalhe}:{n}") for n, r in NIVEIS.items()]
            botoes = [niveis[:2], niveis[2:]]
            rel_bts = []
            if recebe_relatorios(u):
                rel_bts += [N.b(("✅ " if u.get("relatorio") else "📊 ") + "Semanal", f"uq:{detalhe}"),
                            N.b(("✅ " if u.get("relatorio_diario") else "📅 ") + "Diário", f"ud:{detalhe}")]
            if u.get("nivel") == "diretor":
                rel_bts.append(N.b("👤 Chefias", f"ue:{detalhe}:chefia"))
            if rel_bts:
                botoes.append(rel_bts)
            lot_bts = [N.b(("✅ " if s == u.get("lotacao") else "📍 ") + f"Lotação: {s}", f"ut:{detalhe}:{s}")
                       for s in lotacoes_editaveis(u)]
            ext_bts = [N.b(("📍 " if s in caixas_da_lotacao(u) else "✅ " if s in sei_unidades.unidades_de(u) else "")
                           + f"Extra: {s}", f"uy:{detalhe}:{s}") for s in sei_unidades.perfis()]
            botoes += [*[lot_bts[i:i + 2] for i in range(0, len(lot_bts), 2)],
                       *[ext_bts[i:i + 2] for i in range(0, len(ext_bts), 2)]]
        elif grupo == "dados":
            texto = "✏️ <b>Editar dados</b>\n\n" + texto
            genero = u.get("genero")
            genero = genero if genero in ("f", "m") else "-"
            botoes = [[N.b(("✅ " if genero == g else "") + rotulo, f"ug:{detalhe}:{g}")
                       for g, rotulo in GENEROS.items()],
                      [N.b("✏️ Nome", f"ue:{detalhe}:nome"), N.b("📍 Local", f"ue:{detalhe}:gerencia")],
                      [N.b("👤 Matrícula", f"ue:{detalhe}:matricula"), N.b("🏛️ Órgão", f"ue:{detalhe}:orgao")]]
        else:
            botoes = [[N.b("👤 Acesso e caixas", f"ufi:{detalhe}:acesso"),
                       N.b("✏️ Editar dados", f"ufi:{detalhe}:dados")],
                      [N.b("📋 Atividade", f"at:{detalhe}:1"), N.b("💬 Conversa", f"uv:{detalhe}:1")],
                      [N.b("💬 Mensagem", f"uw:{detalhe}"),
                       N.b("🔑 Reativar" if u.get("suspenso") else "🔒 Suspender", f"uz:{detalhe}")],
                      [N.b("✖️ Remover", f"ux:{detalhe}")]]
        voltar = N.b("◀️ Voltar à ficha", f"um:{detalhe}") if grupo else N.b("◀️ Usuários", "go:usuarios")
        botoes.append([voltar, N.b("🏠 Início", "aj:inicio")])
        # 2026-12-06.3 (dono): mostra o resultado acima da ficha ou do submenu.
        if aviso:
            texto = f"{N.esc(aviso)}\n\n{texto}"
    else:
        ativos = [u for u in d.values() if not u.get("suspenso")]
        pend = [p for p in PEDIDOS.copia().values() if p.get("etapa") == "enviado"]
        linhas = ["👤 <b>Usuários do Já SEI!</b>",
                  f"{N.plural(len(ativos), 'ativo')} · {N.plural(len(d) - len(ativos), 'suspenso')}"
                  + (f" · {N.plural(len(pend), 'pedido')} esperando você" if pend else ""), "", "Você (administrador)"]
        for c, u in sorted(d.items(), key=lambda x: x[1].get("nome", "")):
            ult, n7 = ativ.get(c, ("", 0))
            acoes7 = N.plural(n7, "ação", "ações")
            linhas.append(f"{'🔒' if u.get('suspenso') else '👤'} <b>{N.sem_tags_h(u['nome'])}</b>"
                          + f" · {rotulo_nivel(u['nivel'], u)}"
                          + (" ✍️" if pode_assinar(int(c)) else "")
                          + (f" · {N.sem_tags_h(u['gerencia'])}" if u.get("gerencia") else "")
                          + f" · <i>{(ult[8:10] + '/' + ult[5:7]) if ult else 'sem uso'}{f', {acoes7} em 7 dias' if n7 else ''}</i>")
        if not d:
            linhas.append("<i>Ninguém mais tem acesso.</i>")
        linhas += ["", "<i>Toque numa pessoa para trocar o nível, suspender, editar, mandar mensagem ou ver a atividade.</i>"]
        texto = "\n".join(linhas)
        itens_u = [N.b(f"{'🔒' if u.get('suspenso') else '👤'} {u['nome'][:13]}", f"um:{c}")
                   for c, u in sorted(d.items(), key=lambda x: x[1].get("nome", ""))]
        # 2026-12-06.5 (dono): conserva a lista e agrupa os quatro atalhos de gestão.
        botoes = MN.montar_teclado(itens_u)
        if pend:
            botoes[:0] = MN.montar_teclado([N.b(f"📋 Pedidos ({len(pend)})", "up:0")])
        botoes += MN.montar_teclado(
            [N.b("🔑 Link de cadastro", "uc:"), N.b("💬 Aviso a todos", "ub:0"),
             N.b("📋 Atividade", "at:all:1"), N.b("💬 Conversas", "uv:all:1")],
            rodape=[N.b("◀️ Admin", "aj:admin"), N.b("🏠 Início", "aj:inicio")])
    if msg_id:
        N.editar(msg_id, texto, botoes={"inline_keyboard": botoes})
    else:
        N.enviar(texto, html=True, botoes={"inline_keyboard": botoes})


def _versao_pedido(pedido):
    return hashlib.sha256(json.dumps(pedido, sort_keys=True).encode()).hexdigest()[:16]


def _botoes_pedido(chat, pedido):
    versao = _versao_pedido(pedido)
    return {"inline_keyboard": [
        [N.b("Diretor", f"ua:{chat}:diretor:{versao}"), N.b("Gerente", f"ua:{chat}:gerente:{versao}")],
        [N.b("Servidor", f"ua:{chat}:servidor:{versao}"), N.b("Observador", f"ua:{chat}:observador:{versao}")],
        [N.b("✖️ Recusar", f"ur:{chat}:{versao}")]]}


def cmd_pedidos_pendentes(msg_id=None):
    pend = {c: p for c, p in PEDIDOS.copia().items() if p.get("etapa") == "enviado"}
    if not pend:
        return cmd_usuarios(msg_id)
    for c, p in pend.items():
        N.enviar(f"⏳ <b>{N.sem_tags_h(p.get('nome_completo') or p.get('nome', ''))}</b> {p.get('usuario', '')}\n"
               f"📍 {N.sem_tags_h(p.get('gerencia', ''))} · matrícula {p.get('matricula') or 'não informada'}\n📥 {texto_caixa_pedido(p)}",
               html=True, botoes=_botoes_pedido(c, p))


def cmd_convidar():
    """Link do robô para mandar a quem vai usar: a pessoa toca em Começar, responde 4 perguntas e você aceita (30/11)."""
    link = f"https://t.me/{N.BOT_NOME}" if N.BOT_NOME else "o @ do robô no Telegram"
    N.enviar(f"🔗 <b>Link de cadastro</b>\n\n{link}\n\nMande esse link para a pessoa. Ao tocar em <b>Começar</b>, ela "
             "responde 4 perguntas (nome, caixa, órgão e matrícula) e o pedido chega aqui para você aceitar e escolher o nível.",
             html=True, botoes={"inline_keyboard": [[N.b("◀️ Usuários", "go:usuarios"), N.b("🏠 Início", "aj:inicio")]]})


def ler_conversas(alvo=None):
    """Linhas de N.ARQ_CONVERSAS (da mais nova para a mais antiga); alvo = chat (texto) ou None para todos."""
    try:
        linhas = N.ARQ_CONVERSAS.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    saida, marca = [], f'"chat": {int(alvo)},' if alvo is not None else ""
    for l in reversed(linhas):
        if marca not in l:                       # filtra antes de decodificar (arquivo de vários MB no Pi)
            continue
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if alvo is None or str(r.get("chat")) == str(alvo):
            saida.append(r)
    return saida


def _linha_conversa(r, nomes=None):
    """nomes: {chat: nome} quando a lista mistura pessoas (lido uma vez só: o arquivo completo tem milhares de linhas)."""
    quando = r["t"][8:10] + "/" + r["t"][5:7] + " " + r["t"][11:16]
    quem = "👤" if r.get("quem") == "pessoa" else "🧠"
    nome = f" {nomes.get(str(r['chat'])) or (PEDIDOS.get(r['chat']) or {}).get('nome') or r['chat']}" if nomes is not None else ""
    return f"{quem}{nome} · {quando}\n{r.get('texto', '')}"


def cmd_conversa(msg_id, alvo=None, pag="1"):
    """30/11: consulta do administrador ao que as pessoas digitam e ao que o robô respondeu (N.conversa)."""
    regs = ler_conversas(alvo)
    nomes = None if alvo else {c: u.get("nome", "") for c, u in ler_usuarios()["usuarios"].items()}
    titulo = f"💬 Conversa com {nome_de(int(alvo))}" if alvo else "💬 Conversas de todos"
    voltar = [N.b("◀️ Usuário", f"um:{alvo}") if alvo else N.b("◀️ Usuários", "go:usuarios"), N.b("🏠 Início", "aj:inicio")]
    if pag == "txt":                             # arquivo completo, em ordem do mais antigo para o mais novo
        with tempfile.TemporaryDirectory(prefix="jasei-conversa-") as pasta:
            arq = Path(pasta) / f"conversa_{alvo or 'todos'}_{datetime.now():%Y%m%d_%H%M}.txt"
            arq.write_text(titulo[2:] + "\n\n" + "\n\n".join(_linha_conversa(r, nomes) for r in reversed(regs)),
                           encoding="utf-8")
            N.enviar_arquivo(arq, titulo)
        return
    pagina, por_pagina = max(1, int(pag)), 6     # 6 × 600 caracteres cabem na mensagem sem cortar nenhuma
    trecho = regs[(pagina - 1) * por_pagina:pagina * por_pagina]
    corpo = [f"<b>{N.h_(titulo)}</b> · {len(regs)} mensagens, da mais nova para a mais antiga"]
    for r in trecho:                             # soma já escapado: nunca corta no meio de um &amp;
        item = N.h_(_linha_conversa(r, nomes)[:550])
        if len("\n\n".join(corpo)) + len(item) > 3800:
            break
        corpo.append(item)
    if not trecho:
        corpo.append("Nenhuma mensagem registrada.")
    texto = "\n\n".join(corpo)
    nav = ([N.b("◀️ Mais novas", f"uv:{alvo or 'all'}:{pagina - 1}")] if pagina > 1 else []) + \
          ([N.b("Mais antigas ▶️", f"uv:{alvo or 'all'}:{pagina + 1}")] if len(regs) > pagina * por_pagina else [])
    botoes = [nav] if nav else []
    botoes += [[N.b("📎 Arquivo completo", f"uv:{alvo or 'all'}:txt")], voltar]
    N.editar(msg_id, texto, botoes={"inline_keyboard": botoes}, enriquecer=False)


def tratar_botao_admin(acao, resto, msg_id):
    if acao == "ufi":
        detalhe, _, grupo = resto.partition(":")
        if re.fullmatch(r"-?[0-9]{1,20}", detalhe) and grupo in ("acesso", "dados"):
            cmd_usuarios(msg_id, detalhe, grupo)
        return
    if acao in ("uxs", "us") and not re.fullmatch(r"-?[0-9]{1,20}", resto):
        return
    if acao in ("ua", "ur"):
        chat_s, _, versao = resto.partition(":")
        if acao == "ua":
            nivel, _, versao = versao.partition(":")
            if nivel not in NIVEIS:
                return
        if not re.fullmatch(r"-?[0-9]{1,20}", chat_s):
            return
        chat = int(chat_s)
        with PEDIDOS.trava:
            pedido = PEDIDOS.get(chat)
            if not pedido or pedido.get("etapa") != "enviado" or versao != _versao_pedido(pedido):
                N.editar(msg_id, "Esse cartão mudou ou o pedido já foi respondido. Abra de novo a lista de pedidos.",
                         botoes={"inline_keyboard": [[N.b("◀️ Usuários", "go:usuarios")]]})
                return
            if acao == "ua":
                sigla = caixa_do_pedido(pedido)
                salvo = conceder(chat, nivel, pedido.get("nome_completo") or pedido["nome"], pedido.get("usuario", ""),
                                 por="aprovado por você", gerencia=pedido.get("gerencia", ""),
                                 matricula=pedido.get("matricula", ""), orgao=pedido.get("orgao", ""), lotacao=sigla)
            else:
                with USUARIOS_TRAVA:
                    d = ler_usuarios()
                    if chat not in d["recusados"]:
                        d["recusados"].append(chat)
                    salvo = gravar_usuarios(d)
                if salvo:
                    PEDIDOS.pop(chat)
            if not salvo:
                N.editar(msg_id, "Não consegui salvar o cadastro. Restaure o arquivo e abra de novo o pedido pendente.")
                return
        if acao == "ur":
            N.editar(msg_id, f"🔒 Pedido de <b>{N.sem_tags_h(pedido['nome'])}</b> recusado. Novos pedidos dessa pessoa serão ignorados.")
            N.enviar("🔒 Seu pedido de acesso ao Já SEI! não foi aprovado.", chat=chat)
            return
        N.editar(msg_id, f"✅ Acesso liberado para <b>{N.sem_tags_h(pedido['nome'])}</b> ({rotulo_nivel(nivel, {})}, "
               f"{sigla if sigla in sei_unidades.perfis() else 'sem caixa: troque em Usuários se precisar'}).",
               botoes={"inline_keyboard": [[N.b("👤 Ver cadastro", f"um:{chat}")],
                                           [N.b("◀️ Usuários", "go:usuarios"), N.b("🏠 Início", "aj:inicio")]]})
    elif acao == "um":
        cmd_usuarios(msg_id, detalhe=resto)
    # 2026-12-06.3 (dono): mantém o submenu de cada edição e informa o resultado.
    elif acao == "ug":
        chat_s, _, genero = resto.partition(":")
        if genero not in GENEROS or not re.fullmatch(r"-?[0-9]{1,20}", chat_s):
            return
        aviso = ""
        with USUARIOS_TRAVA:
            d = ler_usuarios()
            u = d["usuarios"].get(chat_s)
            if u is not None:
                if genero == "-":
                    u.pop("genero", None)
                else:
                    u["genero"] = genero
                gravar_usuarios(d)
                aviso = f"✅ Gênero: {GENEROS[genero].lower()}"
        cmd_usuarios(msg_id, detalhe=chat_s, grupo="dados", aviso=aviso)
    elif acao == "ut":                           # trocar a lotação (caixa principal)
        chat_s, _, sigla = resto.partition(":")
        aviso = ""
        with USUARIOS_TRAVA:
            d = ler_usuarios()
            u = d["usuarios"].get(chat_s)
            if u is not None and sigla in lotacoes_editaveis(u) and sigla != u.get("lotacao"):
                caixas_antes = set(sei_unidades.unidades_de(u))
                u["lotacao"] = sigla
                u["extras"] = [x for x in u.get("extras") or [] if x != sigla]
                u.pop("unidades", None)          # o campo antigo deixa de valer
                u["relatorio"] = u["relatorio_diario"] = recebe_relatorios(u)   # relatórios seguem a caixa
                gravar_usuarios(d)
                aviso = f"✅ Lotação: {sigla}"
                _apagar_conversas(int(chat_s), caixas_antes.difference(sei_unidades.unidades_de(u)))
                rotulo = sei_unidades.rotulo(sigla) if sigla in sei_unidades.perfis() else sigla
                N.enviar(f"📍 Sua lotação no Já SEI! mudou para <b>{rotulo}</b>.", html=True, chat=int(chat_s))
        cmd_usuarios(msg_id, detalhe=chat_s, grupo="acesso", aviso=aviso)
    elif acao == "uy":                           # caixas extras: com lotação mexe nos extras (pode zerar); sem lotação (cadastro antigo) mexe nas `unidades` e nunca zera
        chat_s, _, sigla = resto.partition(":")
        aviso = ""
        with USUARIOS_TRAVA:
            d = ler_usuarios()
            u = d["usuarios"].get(chat_s)
            propria = caixas_da_lotacao(u) if u else []
            if u is not None and sigla in sei_unidades.perfis() and sigla not in propria:
                campo = "extras" if u.get("lotacao") else "unidades"     # a lotação não se desmarca por aqui
                atuais = u.get(campo) or []
                novas = [x for x in atuais if x != sigla] if sigla in atuais else atuais + [sigla]
                if novas or campo == "extras":
                    u[campo] = [x for x in sei_unidades.perfis() if x in novas]
                    gravar_usuarios(d)
                    aviso = f"✅ Caixa {sigla} " + ("retirada" if sigla in atuais else "adicionada")
                    if sigla in atuais:
                        _apagar_conversas(int(chat_s), [sigla])
        cmd_usuarios(msg_id, detalhe=chat_s, grupo="acesso", aviso=aviso)
    elif acao == "un":                           # trocar nível
        chat_s, _, nivel = resto.partition(":")
        aviso = ""
        with USUARIOS_TRAVA:
            d = ler_usuarios()
            if chat_s in d["usuarios"] and nivel in NIVEIS:
                u = d["usuarios"][chat_s]
                caixas_antes = set(sei_unidades.unidades_de(u))
                u["nivel"] = nivel
                u["relatorio"] = u["relatorio_diario"] = recebe_relatorios(u)   # só diretor/gerente da unidade
                gravar_usuarios(d)
                aviso = f"✅ Nível: {rotulo_nivel(nivel, u)}"
                _apagar_conversas(int(chat_s), caixas_antes.difference(sei_unidades.unidades_de(u)))
                N.enviar(f"👤 Seu nível de acesso ao Já SEI! mudou para <b>{rotulo_nivel(nivel, u)}</b>: {DESCR_NIVEL[nivel]}.", html=True,
                       chat=int(chat_s))
        cmd_usuarios(msg_id, detalhe=chat_s, grupo="acesso", aviso=aviso)
    elif acao == "ux":                           # remover: confirma antes (botão fica ao lado de 📋 Atividade; agy U3)
        u = ler_usuarios()["usuarios"].get(resto) or {}
        N.editar(msg_id, f"⚠️ <b>Remover o acesso de {N.sem_tags_h(u.get('nome') or resto)}?</b>\n\n"
                         "A pessoa deixa de usar o Já SEI! na hora. Para voltar, precisa de um novo convite.",
                 botoes={"inline_keyboard": [[N.b("✖️ Sim, remover", f"uxs:{resto}"), N.b("◀️ Voltar", f"um:{resto}")]]})
    elif acao == "uxs":
        with USUARIOS_TRAVA:
            d = ler_usuarios()
            u = d["usuarios"].pop(resto, None)
            gravar_usuarios(d)
            if u:
                _apagar_conversas(int(resto), sei_unidades.perfis())
        if u:
            N.enviar("🔒 O administrador encerrou o seu acesso ao Já SEI!", chat=int(resto),
                   botoes={"remove_keyboard": True})
        cmd_usuarios(msg_id)
    elif acao == "uc":
        cmd_convidar()
    elif acao == "uz":
        # 2026-12-06.3 (dono): só o segundo toque suspende e apaga as conversas.
        alvo, _, passo = resto.partition(":")
        if not re.fullmatch(r"-?[0-9]{1,20}(?::ok)?", resto):
            return
        aviso = ""
        with USUARIOS_TRAVA:
            d = ler_usuarios()
            u = d["usuarios"].get(alvo)
            if u:
                nome = u.get("nome") or alvo
                if not passo and not u.get("suspenso"):
                    N.editar(msg_id, f"⚠️ <b>Suspender o acesso de {N.esc(nome)}?</b>\n\n"
                             "A pessoa perde o acesso e as conversas do Pensar junto são apagadas.",
                             botoes={"inline_keyboard": [[N.b("✅ Sim, suspender", f"uz:{alvo}:ok"),
                                                          N.b("◀️ Voltar", f"um:{alvo}")]]})
                    return
                if passo and u.get("suspenso"):
                    return
                u["suspenso"] = bool(passo)
                gravar_usuarios(d)
                if passo:
                    _apagar_conversas(int(alvo), sei_unidades.perfis())
                    aviso = f"🔒 Acesso de {nome} suspenso."
                else:
                    # 2026-12-06.6 (dono): confirma a reativação no topo da ficha.
                    aviso = f"🔑 Acesso de {nome} reativado."
                N.enviar("🔒 O administrador suspendeu o seu acesso ao Já SEI!" if passo
                         else "🔑 O seu acesso ao Já SEI! foi reativado. Mande \"menu\" para começar.", chat=int(alvo))
        cmd_usuarios(msg_id, detalhe=alvo, aviso=aviso)
    elif acao == "uw":                           # mensagem para uma pessoa
        MN.perguntar("msg_usuario", resto)
    elif acao == "ue":                           # editar nome, local ou matrícula
        chat_u, _, campo = resto.partition(":")
        rotulo = {"nome": "o nome completo", "gerencia": "o local de trabalho", "matricula": "a matrícula (ex.: m1526723)",
                  "chefia": "as siglas das unidades que a pessoa chefia, separadas por vírgula (ex.: DIRPPO, GEREST)",
                  "orgao": "o órgão no SEI (ex.: SEINFRA, SME, SMS)"}
        # 2026-12-06.3 (dono): cancela apenas a edição indicada e reabre a ficha.
        cancelar = campo.endswith(":x")
        campo = campo[:-2] if cancelar else campo
        if campo not in rotulo or not re.fullmatch(r"-?[0-9]{1,20}", chat_u):
            return
        extra = f"{chat_u}:{campo}"
        if cancelar:
            if MN.cancelar_espera("edit_usuario", extra):
                cmd_usuarios(msg_id, detalhe=chat_u, grupo="acesso" if campo == "chefia" else "dados")
            else:
                # 2026-12-06.6 (dono): avisa ao cancelar uma etapa encerrada.
                MN.etapa_encerrada(msg_id)
            return
        N.ESPERAS[N.chat_atual()] = {"acao": "edit_usuario", "extra": extra, "ate": time.time() + 600}
        N.enviar(f"📝 Mande {rotulo[campo]}.",
                 botoes={"inline_keyboard": [[N.b("✖️ Cancelar", f"ue:{extra}:x")]]})
    elif acao == "ub":
        MN.perguntar("aviso_todos")
    elif acao == "up":
        cmd_pedidos_pendentes(msg_id)
    elif acao == "uv":                           # 💬 conversa: o que a pessoa digitou e o que o robô respondeu
        alvo, _, pag = resto.partition(":")
        if (alvo != "all" and not re.fullmatch(r"-?[0-9]{1,20}", alvo)) or not re.fullmatch(r"[0-9]{1,6}|txt", pag or "1"):
            return
        cmd_conversa(msg_id, None if alvo == "all" else alvo, pag or "1")
    elif acao == "at":
        alvo, _, pag = resto.partition(":")
        if pag and not re.fullmatch(r"[0-9]{1,9}", pag):
            return
        cmd_atividade(msg_id, None if alvo == "all" else alvo, int(pag or 1))
    elif acao in ("uq", "ud"):                   # 📊 / 📅 recebe (ou não) o relatório semanal / diário
        with USUARIOS_TRAVA:
            d = ler_usuarios()
            u = d["usuarios"].get(resto)
            if u:
                chave = "relatorio" if acao == "uq" else "relatorio_diario"
                u[chave] = not u.get(chave)
                gravar_usuarios(d)
        cmd_usuarios(msg_id, detalhe=resto)


# 2026-10-30.1: pedidos de análise de quem não é o administrador chegam a ele para aprovar ou recusar.
# 23/12/2026 (dono): análise, documento, revisão e medição de um processo vão direto. Só a aprofundada (horas de IA) pede.
PEDEM_APROVACAO = ("am", "ao", "aq", "aqm", "aqe")
ARQ_APROVACOES = N.BASE / "estado" / "_aprovacoes.json"
APROVACOES_TRAVA = threading.Lock()


def ler_aprovacoes():
    try:
        return json.loads(ARQ_APROVACOES.read_text(encoding="utf-8"))
    except Exception:
        return {}


def pedir_aprovacao(chat, botao="", texto=""):
    pid = uuid.uuid4().hex[:8]
    o_que = descrever_acao(botao) if botao else texto
    with APROVACOES_TRAVA:
        pend = ler_aprovacoes()
        pend[pid] = {"chat": chat, "botao": botao, "texto": texto, "o_que": o_que, "unidade": sei_unidades.ativa(),
                     "em": datetime.now().isoformat(timespec="minutes")}
        N._gravar_json_atomico(ARQ_APROVACOES, pend)
    N.evento("aprovacao", etapa="pedido", id=pid, chat=chat, o_que=o_que[:150])
    u = ler_usuarios()["usuarios"].get(str(chat)) or {}
    N.enviar(f"👤 <b>Pedido de análise</b>\n{N.h_(nome_de(chat))} · {rotulo_nivel(u.get('nivel', ''), u)}"
           + (f" · {N.h_(u.get('gerencia'))}" if u.get("gerencia") else "") + f"\nPedido: {N.h_(o_que)}\n\n"
           "✅ Autorizar este pedido?\nA análise pode precisar esperar por uma conta disponível.", html=True, chat=N.CHAT_ID,
           botoes={"inline_keyboard": [[N.b("✅ Aprovar", f"apv:s:{pid}"), N.b("❌ Recusar", f"apv:n:{pid}")]]})
    N.enviar("📤 Enviei o pedido ao administrador. Aviso aqui quando ele decidir.",
           chat=chat)


def decidir_aprovacao(resto, msg_id):
    decisao, _, pid = resto.partition(":")
    with APROVACOES_TRAVA:
        pend = ler_aprovacoes()
        p = pend.pop(pid, None)
        N._gravar_json_atomico(ARQ_APROVACOES, pend)
    if not p:
        N.editar(msg_id, "ℹ️ Esse pedido já foi aprovado ou recusado antes.", botoes=None)
        return
    aprovado = decisao == "s"
    N.evento("aprovacao", etapa="aprovado" if aprovado else "recusado", id=pid, chat=p["chat"])
    N.editar(msg_id, f"{'✅ Aprovado' if aprovado else '❌ Recusado'}: {N.h_(nome_de(p['chat']))} · {N.h_(p['o_que'])}",
           botoes=None)
    descricao = p["o_que"]
    acao, _, resto_botao = p.get("botao", "").partition(":")
    nivel = nivel_de(p["chat"])
    if nivel != "admin" and acao in ("aqm", "aqe"):
        descricao = f"análise detalhada do processo {_proc(resto_botao.split(':', 1)[0])}"
    pedido = re.sub(r"^pediu (?:a |o )?", "", descricao)
    if not aprovado:
        N.enviar(f"❌ O administrador não aprovou o seu pedido ({pedido}).",
                 chat=p["chat"])                 # era "não aprovou o pedido: pediu a…" (agy r2 T6)
        return
    unidade = p.get("unidade") or unidade_ativa_de(p["chat"])
    if nivel in (None, "suspenso") or unidade not in unidades_do_chat(p["chat"]):
        N.enviar("🔒 O acesso à caixa deste pedido mudou. Faça um novo pedido com o acesso atual.", chat=p["chat"])
        return
    N.enviar(f"✅ O administrador aprovou o seu pedido ({pedido}).",
             chat=p["chat"])
    N.ATUAL.aprovado = True                        # executa como a pessoa que pediu, sem pedir de novo
    # 2026-12-05.7 (dono): a aprovação não dá ao pedido os poderes do administrador.
    pedido_admin = getattr(N.ATUAL, "pedido_admin", False)
    N.ATUAL.pedido_admin = False
    try:
        with sei_unidades.usar(unidade):   # …e na caixa dela, não na do administrador
            if p.get("botao"):
                RO.tratar_botao({"id": "", "data": p["botao"], "from": {},
                              "message": {"chat": {"id": p["chat"]}, "message_id": None}})
            else:
                RO.tratar({"chat": {"id": p["chat"], "type": "private"}, "text": p["texto"]})
    finally:
        N.ATUAL.pedido_admin = pedido_admin
        N.ATUAL.aprovado = False
        N.ATUAL.chat = N.CHAT_ID


def precisa_aprovacao(nivel, acao="", comando="", texto=""):
    return (nivel != "admin" and not getattr(N.ATUAL, "aprovado", False)
            and (acao in PEDEM_APROVACAO or comando == "/analisar" and len(N.numeros_do_texto(texto)) != 1))


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.analise as AN  # noqa: E402
import jasei.menu as MN  # noqa: E402
import jasei.roteador as RO  # noqa: E402
import jasei.pensar as PJ  # noqa: E402


# ---------- painel do gestor: convites e últimos acessos (administrador) ----------
PAPEL_PAINEL = {"prefeito": "Prefeito", "secretario": "Secretário"}
DIAS_CONVITE = 7


def _link_convite(token):
    import sei_painel_acesso as PA
    return PA.ENDERECO_PUBLICO.rstrip("/") + f"/painel/convite?t={token}" if PA.ENDERECO_PUBLICO else f"/painel/convite?t={token}"


def _ultimos_acessos(n=10):
    """Últimas n linhas do registro de acessos; arquivo ausente ou linha estragada não derrubam a tela."""
    import sei_painel_acesso as PA
    try:
        linhas = PA.ARQ_ACESSOS.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    achados = []
    for linha in linhas[-(n * 3):]:   # folga para as linhas estragadas
        try:
            r = json.loads(linha)
        except ValueError:
            continue
        if isinstance(r, dict):
            achados.append(r)
    return achados[-n:]


def _linha_acesso(r):
    hora = str(r.get("t", ""))
    hora = f"{hora[8:10]}/{hora[5:7]} {hora[11:16]}" if len(hora) >= 16 else "—"
    unidade = f" · {N.esc(r['unidade'])}" if r.get("unidade") else ""
    return f"{hora} · {N.esc(r.get('quem', '—'))} · {N.esc(r.get('acao', '—'))}{unidade}"


def cmd_painel(msg_id=None, aviso=""):
    import sei_painel_acesso as PA
    agora = datetime.now().isoformat()
    ativos = [c for c in PA.convites() if not c["revogado"] and str(c["vence"]) > agora]
    linhas = [f"{N.esc(aviso)}\n"] if aviso else []
    linhas.append("📊 <b>Painel do gestor</b>")
    linhas.append(f"Endereço: <code>{N.esc(PA.ENDERECO_PUBLICO + '/painel/')}</code>" if PA.ENDERECO_PUBLICO
                  else "O painel ainda não foi publicado. Os convites já podem ser criados; o link funciona depois da publicação.")
    linhas.append("\n<b>Convites</b>" if ativos else "\nNenhum convite ativo.")
    botoes = []
    revs = []
    for c in ativos[:8]:
        usado = "já usado" if c["usado_em"] else "ainda não usado"
        linhas.append(f"• {N.esc(c['nome'])} ({PAPEL_PAINEL.get(c['papel'], c['papel'])}) · vale até {str(c['vence'])[8:10]}/{str(c['vence'])[5:7]} · {usado}")
        revs.append(N.b(f"✖️ Revogar: {c['nome'][:20]}", f"pg:rev:{c['id']}"))
    botoes += [[x] for x in revs]                       # revogação: um por fileira, com o verbo
    acessos = _ultimos_acessos()
    if acessos:
        linhas.append("\n<b>Últimos acessos</b>")
        linhas += [_linha_acesso(r) for r in reversed(acessos)]
    botoes += [[N.b("👤 Convidar prefeito", "pg:novo:prefeito"), N.b("👤 Convidar secretário", "pg:novo:secretario")],
               [N.b("📊 Painel web", "pg:meu"), N.b("🔄 Atualizar", "pg:acessos")],
               [N.b("◀️ Admin", "aj:admin"), N.b("🏠 Início", "aj:inicio")]]
    texto = "\n".join(linhas)
    if msg_id:
        N.editar(msg_id, texto, botoes={"inline_keyboard": botoes})
    else:
        N.enviar(texto, html=True, botoes={"inline_keyboard": botoes})


def criar_convite_painel(papel, nome):
    import sei_painel_acesso as PA
    try:
        c = PA.criar_convite(nome, papel, dias=DIAS_CONVITE)
    except ValueError as e:
        N.enviar(f"❔ Não consegui criar o convite: {N.esc(e)}. Toque em ➕ e mande o nome de novo.", html=True)
        return
    import sei_painel_acesso as PA
    aviso = "" if PA.ENDERECO_PUBLICO else "\n\nO painel ainda não foi publicado: o link só funciona depois da publicação."
    N.enviar(f"🏛️ <b>Convite para {N.esc(nome)}</b> ({PAPEL_PAINEL[papel]}) · vale por {DIAS_CONVITE} dias.\n\n"
             f"{N.esc(_link_convite(c['token']))}\n\nMande o link só para essa pessoa: ele fica preso ao primeiro "
             f"navegador que o abrir. Este é o único momento em que o link aparece." + aviso, html=True,
             botoes={"inline_keyboard": [[N.b("◀️ Painel", "pg:acessos"), N.b("🏠 Início", "aj:inicio")]]})


def enviar_link_painel():
    """📊 Painel: link de uso único que abre o painel já autenticado, no chat de quem pediu."""
    import sei_painel_acesso as PA
    if not PA.ENDERECO_PUBLICO:
        N.enviar("O painel ainda não foi publicado.")
        return
    r = PA.criar_link_direto(N.chat_atual())
    if r["situacao"] == "sem_cadastro":
        N.enviar("Sua matrícula não está no cadastro do Já SEI! Peça ao administrador para incluí-la.")
    elif r["situacao"] == "limite":
        N.enviar("Você pediu muitos links nesta hora. Tente de novo mais tarde.")
    else:
        link = PA.ENDERECO_PUBLICO.rstrip("/") + "/painel/entrar?t=" + r["token"]
        N.enviar("📊 <b>Painel do Já SEI!</b>\n\nToque no botão abaixo para entrar (vale por 5 min e só uma vez).\n"
                 "Não encaminhe esta mensagem: quem abrir o link entra como você.", html=True, previa=False,
                 botoes={"inline_keyboard": [[{"text": "🏛️ Abrir painel", "url": link}]]})   # sem token no texto (agy U9)


def tratar_botao_painel(resto, msg_id):
    import sei_painel_acesso as PA
    acao, _, valor = resto.partition(":")
    if acao == "meu":
        enviar_link_painel()
    elif acao == "novo":
        # 2026-12-06.3 (dono): permite sair do convite sem cadastrar um nome.
        papel, _, passo = valor.partition(":")
        if papel not in PAPEL_PAINEL or passo not in ("", "x"):
            return
        if passo == "x":
            if MN.cancelar_espera("painel_nome", papel):
                cmd_painel(msg_id)
            else:
                # 2026-12-06.6 (dono): avisa ao cancelar uma etapa encerrada.
                MN.etapa_encerrada(msg_id)
            return
        N.ESPERAS[N.chat_atual()] = {"acao": "painel_nome", "extra": papel, "ate": time.time() + 600}
        N.enviar(f"🏛️ Mande o <b>nome</b> de quem vai receber o convite ({PAPEL_PAINEL[papel]}).", html=True,
                 botoes={"inline_keyboard": [[N.b("✖️ Cancelar", f"pg:novo:{papel}:x")]]})
    elif acao == "rev":
        # 2026-12-06.3 (dono): botões antigos abrem a confirmação de revogação.
        ident, _, passo = valor.partition(":")
        if passo not in ("", "ok"):
            return
        convite = next((c for c in PA.convites() if c["id"] == ident and not c["revogado"]), None)
        if not convite:
            cmd_painel(msg_id)
            return
        nome = convite["nome"]
        if not passo:
            N.editar(msg_id, f"⚠️ <b>Revogar o convite de {N.esc(nome)}?</b>",
                     botoes={"inline_keyboard": [[N.b("✅ Sim, revogar", f"pg:rev:{ident}:ok"),
                                                  N.b("◀️ Voltar", "pg:acessos")]]})
        elif PA.revogar_convite(ident):
            cmd_painel(msg_id, aviso=f"✖️ Convite de {nome} revogado.")
    elif acao == "acessos":
        cmd_painel(msg_id)
    else:
        avisar_bloqueio()
