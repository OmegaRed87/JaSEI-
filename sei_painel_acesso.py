#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_painel_acesso.py - Painel do gestor: quem pode ver o quê. Regras puras de camada/unidade (permissoes),
busca de uma pessoa pela matrícula no cadastro do robô (pessoa_da_matricula) e o registro de acessos
(registrar_acesso), mais a entrada por código/link de autorização e as sessões. Não importa jasei nem sei_bot.
"""
import re
import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path

import sei_credencial
import sei_unidades

BASE = Path(__file__).resolve().parent
PASTA = Path.home() / ".config" / "sei_coleta" / "painel"
ARQ_USUARIOS = Path.home() / ".config" / "sei_coleta" / "usuarios.json"
ARQ_TELEGRAM = Path.home() / ".config" / "sei_coleta" / "telegram.json"
ARQ_ACESSOS = BASE / "logs" / "painel_acessos.jsonl"

NIVEIS_ANTIGOS = {"consulta": "observador", "completo": "servidor", "colaborador": "servidor"}  # como jasei/usuarios.py


def permissoes(pessoa):
    """Camadas (1 painel geral, 2 linhas/gerências, 3 unidades) e unidades que a pessoa vê."""
    todas = list(sei_unidades.perfis())
    nenhuma = {"camadas": [], "unidades": [], "pessoas": [], "restritos": [], "linhas": [], "admin": False}
    if not isinstance(pessoa, dict):
        return nenhuma
    convidado = pessoa.get("convidado")
    if convidado == "prefeito":
        return {**nenhuma, "camadas": [1]}
    if convidado == "secretario":
        return {**nenhuma, "camadas": [1, 2, 3], "unidades": todas, "linhas": list(todas)}
    if convidado:
        return nenhuma
    nivel = pessoa.get("nivel")
    if not isinstance(nivel, str):
        return nenhuma
    nivel = NIVEIS_ANTIGOS.get(nivel, nivel)
    minhas = sei_unidades.unidades_de(pessoa)
    if nivel == "admin":
        return {"camadas": [1, 2, 3], "unidades": todas, "pessoas": list(todas), "restritos": list(todas), "linhas": list(todas), "admin": True}
    if nivel in ("diretor", "gerente"):
        return {**nenhuma, "camadas": [1, 2, 3], "unidades": minhas, "restritos": list(minhas), "linhas": list(minhas)}
    if nivel in ("servidor", "observador"):
        return {**nenhuma, "camadas": [1, 3], "unidades": minhas, "restritos": list(minhas)}
    return nenhuma


def _norm(m):
    """Como jasei.usuarios.matricula_valida: '1042009-01', '1042009' e 'M1042009' viram 'm1042009' (o vínculo não entra no SEI)."""
    t = "".join(str(m or "").split()).lower()
    r = re.fullmatch(r"m?(\d{3,10})(?:[-/.]\d{1,2})?", t)
    return f"m{r.group(1)}" if r else t


def _ler_json(arq):
    try:
        return json.loads(arq.read_text(encoding="utf-8"))
    except Exception:
        return None


def pessoa_da_matricula(matricula):
    """{chat, nome, nivel, matricula, unidades} ou None (desconhecida, suspensa ou cadastro ilegível)."""
    alvo = _norm(matricula)
    if not alvo:
        return None
    tel = _ler_json(ARQ_TELEGRAM)
    chat_admin = None
    if isinstance(tel, dict):
        try:
            chat_admin = int(tel["chat_id"])
        except (KeyError, TypeError, ValueError):   # chat_id ausente ou malformado: sem administrador
            pass
    if chat_admin is not None:
        mat_admin = tel.get("matricula") or (sei_credencial.ler() or {}).get("usuario")  # só o usuário, nunca a senha
        if _norm(mat_admin) == alvo:
            return {"chat": chat_admin, "nome": "Administrador", "nivel": "admin",
                    "matricula": str(mat_admin), "unidades": list(sei_unidades.perfis())}
    d = _ler_json(ARQ_USUARIOS)   # ilegível: o administrador (fora do cadastro) ainda entra, como no nivel_de do robô; os demais ficam fechados
    if not isinstance(d, dict):
        return None
    usuarios = d["usuarios"] if isinstance(d.get("usuarios"), dict) else d   # arquivo antigo: dict puro
    for chat, u in usuarios.items():
        if not isinstance(u, dict) or _norm(u.get("matricula")) != alvo:
            continue
        if u.get("suspenso"):
            return None
        try:
            chat = int(chat)
        except ValueError:   # chave que não é id de chat: entrada ignorada
            continue
        return {"chat": chat, "nome": u.get("nome", ""), "nivel": NIVEIS_ANTIGOS.get(u.get("nivel"), u.get("nivel")),
                "matricula": u["matricula"], "unidades": sei_unidades.unidades_de(u)}
    return None


def registrar_acesso(quem, acao, **campos):
    """Acrescenta uma linha JSON ao registro de acessos; nunca levanta erro para quem chama."""
    try:
        ARQ_ACESSOS.parent.mkdir(parents=True, exist_ok=True)
        linha = json.dumps({"t": datetime.now().isoformat(timespec="seconds"), "quem": quem, "acao": acao,
                            **{k: v for k, v in campos.items() if k != "t"}},
                           ensure_ascii=False, default=str)
        with open(ARQ_ACESSOS, "a", encoding="utf-8",
                  opener=lambda nome, flags: os.open(nome, flags, 0o600)) as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            os.fchmod(f.fileno(), 0o600)
            f.write(linha + "\n")
    except Exception:
        pass


# ---------- entrada por código / link e sessão ----------
VALIDADE_PEDIDO = timedelta(minutes=5)
VALIDADE_SESSAO = timedelta(hours=8)
PAPEIS_CONVITE = ("prefeito", "secretario")
JANELA_LIMITE = timedelta(hours=1)
MAX_PEDIDOS_MATRICULA = 3
MAX_PEDIDOS_ENDERECO = 10
ENDERECO_PUBLICO = "https://raspberrypi.tail15eb19.ts.net"   # só esquema e servidor, sem /painel; vazio = ainda não publicado
MAX_TENTATIVAS = 5
MAX_LINKS_CHAT = 5   # links diretos por chat por hora
TEXTO_PEDIDO = ("🔐 Pedido de acesso ao Painel do Já SEI!, às {hora}. Código: {codigo} (vale 5 minutos). "
                "Ou toque no link para autorizar: {link}. Se não foi você, ignore esta mensagem.")
_TRAVA = threading.Lock()


def _h(valor):
    return hashlib.sha256(str(valor).encode("utf-8")).hexdigest()


@contextlib.contextmanager
def _estado(com_convites=False):
    """Trava do processo + flock (o robô também chama este módulo); devolve (pedidos, sessoes) — mais convites, se
    pedido — e grava ao sair o que mudou."""
    with _TRAVA:
        PASTA.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(PASTA, 0o700)
        with open(PASTA / ".trava", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            ped, ses = _normalizar(_ler_json(PASTA / "pedidos.json"), _ler_json(PASTA / "sessoes.json"))
            conv = _normalizar_convites(_ler_json(PASTA / "convites.json"))
            arquivos = [("pedidos.json", ped), ("sessoes.json", ses), ("convites.json", conv)]
            antes = [json.dumps(d, sort_keys=True) for _, d in arquivos]
            yield (ped, ses, conv) if com_convites else (ped, ses)
            for (nome, dados), ant in zip(arquivos, antes):
                if json.dumps(dados, sort_keys=True) == ant:   # só grava o que mudou
                    continue
                fd, tmp = tempfile.mkstemp(dir=PASTA, prefix=nome + ".")
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(dados, f)
                    f.flush()
                    os.fsync(f.fileno())   # o Pi reinicia sem aviso
                os.replace(tmp, PASTA / nome)


_CAMPOS_PEDIDO = {"chat", "sal", "codigo", "link", "ip", "navegador", "quando", "tentativas", "espera_ate",
                  "autorizado", "vence"}


def _normalizar(ped, ses):
    """Formato errado vira vazio e item malformado é descartado; nunca levanta."""
    ped = ped if isinstance(ped, dict) else {}
    pedidos = ped.get("pedidos") if isinstance(ped.get("pedidos"), dict) else {}
    hist = ped.get("hist") if isinstance(ped.get("hist"), list) else []
    ses = ses if isinstance(ses, dict) else {}
    links = ped.get("links") if isinstance(ped.get("links"), dict) else {}
    return ({"pedidos": {k: v for k, v in pedidos.items() if isinstance(v, dict) and _CAMPOS_PEDIDO <= set(v)},
             "hist": [x for x in hist if isinstance(x, dict) and {"ip", "mat", "pedido", "vence"} <= set(x)],
             "links": {k: v for k, v in links.items() if isinstance(v, dict) and {"chat", "vence", "usado"} <= set(v)}},
            {k: v for k, v in ses.items() if isinstance(v, dict) and isinstance(v.get("dono"), dict)})


_CAMPOS_CONVITE = {"nome", "papel", "vence", "hash", "usado_em", "sessao", "revogado"}


def _normalizar_convites(conv):
    """Formato errado vira vazio e convite malformado é descartado; nunca levanta."""
    if not isinstance(conv, dict):
        return {}
    return {k: v for k, v in conv.items() if isinstance(v, dict) and _CAMPOS_CONVITE <= set(v)
            and v["papel"] in PAPEIS_CONVITE and isinstance(v["nome"], str)}


def _vencido(iso, agora):
    try:
        return datetime.fromisoformat(iso) <= agora
    except (TypeError, ValueError):
        return True


def _limpar(ped, ses, agora):
    """Apaga o que venceu (a cada gravação)."""
    ped["pedidos"] = {k: v for k, v in ped["pedidos"].items() if not _vencido(v.get("vence"), agora)}
    ped["hist"] = [x for x in ped["hist"] if not _vencido(x.get("vence"), agora)]
    ped["links"] = {k: v for k, v in ped["links"].items() if not _vencido(v.get("vence"), agora)}
    for k in [k for k, v in ses.items() if _vencido(v.get("vence"), agora)]:
        del ses[k]


def _matricula_do_chat(chat):
    tel = _ler_json(ARQ_TELEGRAM)
    if isinstance(tel, dict) and str(tel.get("chat_id")) == str(chat):
        return tel.get("matricula") or (sei_credencial.ler() or {}).get("usuario")
    d = _ler_json(ARQ_USUARIOS)
    if isinstance(d, dict):
        u = (d["usuarios"] if isinstance(d.get("usuarios"), dict) else d).get(str(chat))
        if isinstance(u, dict):
            return u.get("matricula")
    return None


def _pessoa_do_chat(chat):
    """A pessoa que pessoa_da_matricula aceitaria para este chat, ou None (sem cadastro, sem matrícula ou suspensa)."""
    mat = _matricula_do_chat(chat)
    pessoa = pessoa_da_matricula(mat) if mat else None
    return pessoa if pessoa and str(pessoa["chat"]) == str(chat) else None


def _nova_sessao(ses, dono, agora):
    token = secrets.token_urlsafe(32)
    ses[_h(token)] = {"dono": dono, "vence": (agora + VALIDADE_SESSAO).isoformat()}
    return token


def _abrir_sessao(dono, agora=None):
    """Cria a sessão de `dono` ({"chat"} ou {"convidado","nome","convite"}); devolve o token (só o SHA-256 fica gravado)."""
    agora = agora or datetime.now()
    with _estado() as (ped, ses):
        _limpar(ped, ses, agora)
        return _nova_sessao(ses, dono, agora)


def pedir_codigo(matricula, ip, navegador, enviar, agora=None):
    """Gera código + link e manda ao chat da pessoa. Matrícula desconhecida: mesma resposta, nada enviado, nunca autoriza."""
    agora = agora or datetime.now()
    pessoa = pessoa_da_matricula(matricula)
    mat = _h(_norm(matricula))   # também para matrícula inexistente: o limite não revela quem é cadastrado
    quem = _norm(matricula)[:40]
    pedido, codigo, link, sal = (secrets.token_urlsafe(16), "%06d" % secrets.randbelow(10 ** 6),
                                 secrets.token_urlsafe(24), secrets.token_hex(8))
    chave = _h(pedido)
    with _estado() as (ped, ses):
        _limpar(ped, ses, agora)
        do_ip = [x for x in ped["hist"] if x["ip"] == ip]
        limite = (len(do_ip) >= MAX_PEDIDOS_ENDERECO
                  or sum(x["mat"] == mat for x in do_ip) >= MAX_PEDIDOS_MATRICULA)
        if not limite:
            ped["pedidos"][chave] = {
                "chat": pessoa["chat"] if pessoa else None, "sal": sal, "codigo": _h(sal + codigo), "link": _h(link),
                "ip": ip, "navegador": navegador, "quando": agora.isoformat(), "tentativas": 0, "espera_ate": None,
                "autorizado": False, "vence": (agora + VALIDADE_PEDIDO).isoformat()}
            ped["hist"].append({"mat": mat, "ip": ip, "pedido": chave, "vence": (agora + JANELA_LIMITE).isoformat()})
    resposta = {"pedido": pedido, "situacao": "enviado"}
    if limite:
        registrar_acesso(quem, "pedido_limite", ip=ip)
        return resposta
    if pessoa:
        texto = TEXTO_PEDIDO.format(hora=agora.strftime("%H:%M"), codigo=codigo, link="{link}")
        try:
            ok = bool(enviar(pessoa["chat"], texto, link))
        except Exception:
            ok = False
        if not ok:
            # Mantém a espera e a cota iguais às de uma matrícula desconhecida.
            with _estado() as (ped, ses):
                p = ped["pedidos"].get(chave)
                if p:
                    p.update(chat=None, autorizado=False)
            registrar_acesso(quem, "pedido_falha_envio", ip=ip)
            return resposta
    registrar_acesso(quem, "pedido", ip=ip, navegador=navegador)
    return resposta


def conferir_codigo(pedido, codigo, agora=None):
    """Token de sessão se o código confere; None caso contrário. Errar 5 vezes invalida o pedido."""
    agora = agora or datetime.now()
    chave = _h(pedido)
    with _estado() as (ped, ses):
        _limpar(ped, ses, agora)
        p = ped["pedidos"].get(chave)
        if not p:                          # pedido de matrícula inexistente segue o mesmo caminho: errar 5 vezes o
            return None                    # apaga igual, senão a diferença revela quem é cadastrado (agy r5 A3)
        if p["espera_ate"] and agora < datetime.fromisoformat(p["espera_ate"]):
            return None   # cedo demais: recusado sem contar como tentativa
        if not hmac.compare_digest(p["codigo"], _h(p["sal"] + str(codigo).strip())):
            p["tentativas"] += 1
            if p["tentativas"] >= MAX_TENTATIVAS:
                del ped["pedidos"][chave]
            else:
                p["espera_ate"] = (agora + timedelta(seconds=2 ** p["tentativas"])).isoformat()
            registrar_acesso((_matricula_do_chat(p["chat"]) if p["chat"] is not None else None) or "?", "codigo_errado",
                             ip=p["ip"], tentativa=p["tentativas"])
            return None
        del ped["pedidos"][chave]
        if p["chat"] is None:              # matrícula desconhecida: nunca abre sessão
            return None
        chat, ip = p["chat"], p["ip"]
    token = _abrir_sessao({"chat": chat}, agora)
    registrar_acesso(_matricula_do_chat(chat) or "?", "entrou_codigo", ip=ip)
    return token


def _achar_link(ped, token):
    alvo = _h(token)
    for chave, p in ped["pedidos"].items():
        if p["chat"] is not None and hmac.compare_digest(p["link"], alvo):
            return chave, p
    return None, None


def pedido_do_link(token, agora=None):
    """Dados do pedido para a página de confirmação (não autoriza)."""
    agora = agora or datetime.now()
    with _estado() as (ped, ses):
        _limpar(ped, ses, agora)
        _, p = _achar_link(ped, token)
        if not p or p["autorizado"]:
            return None
        return {"quando": p["quando"], "ip": p["ip"], "navegador": p["navegador"]}


def autorizar_link(token, agora=None):
    agora = agora or datetime.now()
    with _estado() as (ped, ses):
        _limpar(ped, ses, agora)
        _, p = _achar_link(ped, token)
        if not p or p["autorizado"]:
            return False
        p["autorizado"] = True
        return True


def situacao_do_pedido(pedido, agora=None):
    """aguardando | autorizado (entrega a sessão uma única vez) | vencido."""
    agora = agora or datetime.now()
    chave = _h(pedido)
    with _estado() as (ped, ses):
        _limpar(ped, ses, agora)
        p = ped["pedidos"].get(chave)
        if not p:
            return {"situacao": "vencido", "sessao": None}
        if not p["autorizado"]:
            return {"situacao": "aguardando", "sessao": None}
        del ped["pedidos"][chave]
        chat, ip = p["chat"], p["ip"]
    token = _abrir_sessao({"chat": chat}, agora)
    registrar_acesso(_matricula_do_chat(chat) or "?", "entrou_link", ip=ip)
    return {"situacao": "autorizado", "sessao": token}


def sessao(token, agora=None):
    """{quem, nome, permissoes} ou None. Relê o cadastro a cada chamada (suspensão/remoção valem na hora)."""
    agora = agora or datetime.now()
    with _estado(True) as (ped, ses, conv):
        _limpar(ped, ses, agora)
        dono = (ses.get(_h(token)) or {}).get("dono")
        c = conv.get(dono.get("convite")) if isinstance(dono, dict) else None
        convite_ok = bool(c) and not c["revogado"] and not _vencido(c["vence"], agora)
    if not isinstance(dono, dict):
        return None
    if "convidado" in dono:
        if not convite_ok:   # convite revogado, vencido ou apagado derruba a sessão do convidado
            return None
        return {"quem": "convidado:" + str(dono.get("nome", "")), "nome": dono.get("nome", ""),
                "papel": dono["convidado"], "permissoes": permissoes({"convidado": dono["convidado"]})}
    pessoa = _pessoa_do_chat(dono.get("chat"))
    if not pessoa:
        return None
    return {"quem": pessoa["matricula"], "nome": pessoa["nome"], "permissoes": permissoes(pessoa)}


def criar_link_direto(chat, agora=None):
    """Link de uso único (5 min) para quem já está no robô. {"situacao": "ok", "token"} | "sem_cadastro" | "limite"."""
    agora = agora or datetime.now()
    pessoa = _pessoa_do_chat(chat)
    if not pessoa:
        return {"situacao": "sem_cadastro", "token": None}
    quem, token = _h("link:" + str(pessoa["chat"])), secrets.token_urlsafe(24)
    with _estado() as (ped, ses):
        _limpar(ped, ses, agora)
        if sum(1 for x in ped["hist"] if x["ip"] == "link" and x["mat"] == quem) >= MAX_LINKS_CHAT:   # "link" só o robô grava
            registrar_acesso(pessoa["matricula"], "link_limite")
            return {"situacao": "limite", "token": None}
        ped["links"][_h(token)] = {"chat": pessoa["chat"], "vence": (agora + VALIDADE_PEDIDO).isoformat(), "usado": False}
        ped["hist"].append({"mat": quem, "ip": "link", "pedido": _h(token), "vence": (agora + JANELA_LIMITE).isoformat()})
    registrar_acesso(pessoa["matricula"], "link_criado")
    return {"situacao": "ok", "token": token}


def entrar_por_link_direto(token, ip, navegador, agora=None):
    """Token de sessão ou None (desconhecido, vencido, já usado ou pessoa suspensa/removida depois do pedido)."""
    agora = agora or datetime.now()
    with _estado() as (ped, ses):
        _limpar(ped, ses, agora)
        link = ped["links"].get(_h(token)) if token else None
        if not link or link["usado"]:
            return None
        link["usado"] = True
        chat = link["chat"]
    pessoa = _pessoa_do_chat(chat)
    if not pessoa:
        return None
    registrar_acesso(pessoa["matricula"], "entrada_link_direto", ip=ip, navegador=navegador)
    return _abrir_sessao({"chat": pessoa["chat"]}, agora)


def encerrar(token):
    with _estado() as (ped, ses):
        dono = (ses.pop(_h(token), None) or {}).get("dono") or {}
    if dono:
        quem = "convidado:" + str(dono.get("nome", "")) if "convidado" in dono else (_matricula_do_chat(dono.get("chat")) or "?")
        registrar_acesso(quem, "saiu")


# ---------- convidados (links pessoais para quem não usa o robô) ----------
TEXTO_PRIMEIRO_USO = "🔑 {nome} ({papel}) entrou no Painel pelo convite {id}, às {hora}, pelo endereço {ip}."
TEXTO_OUTRO_NAVEGADOR = ("⚠️ O convite {id} de {nome} foi usado em outro navegador, às {hora}, pelo endereço {ip}. "
                         "A entrada foi recusada.")


def criar_convite(nome, papel, dias=7, agora=None):
    """Cria o link pessoal; devolve {"id", "token"}. O token só existe aqui: no arquivo fica o SHA-256."""
    agora = agora or datetime.now()
    nome = str(nome or "").strip()
    if not nome or len(nome) > 80:
        raise ValueError("nome deve ter de 1 a 80 caracteres")
    if papel not in PAPEIS_CONVITE:
        raise ValueError("papel deve ser prefeito ou secretario")
    if isinstance(dias, bool) or not isinstance(dias, int) or not 1 <= dias <= 30:
        raise ValueError("dias deve ficar entre 1 e 30")
    token, ident = secrets.token_urlsafe(24), secrets.token_hex(4)
    with _estado(True) as (ped, ses, conv):
        conv[ident] = {"criado": agora.isoformat(), "nome": nome, "papel": papel, "vence": (agora + timedelta(days=dias)).isoformat(),
                       "hash": _h(token), "usado_em": None, "sessao": None, "revogado": False}
    registrar_acesso("admin", "convite_criado", convite=ident, nome=nome, papel=papel, dias=dias)
    return {"id": ident, "token": token}


def _avisar(avisar, texto):
    try:
        avisar(texto)
    except Exception:   # falha no aviso não pode abrir nem fechar a porta
        pass


def entrar_por_convite(token, ip, navegador, avisar, agora=None, sessao_atual=None):
    """Token de sessão ou None. O convite fica preso ao primeiro navegador (a sessão que ele abriu)."""
    agora = agora or datetime.now()
    alvo = _h(token) if token else None
    hora = agora.strftime("%H:%M")
    with _estado(True) as (ped, ses, conv):
        _limpar(ped, ses, agora)
        ident = next((i for i, c in conv.items() if alvo and hmac.compare_digest(c["hash"], alvo)), None)
        c = conv.get(ident)
        if not c or c["revogado"] or _vencido(c["vence"], agora):
            resultado, aviso = None, None   # desconhecido, revogado ou vencido: só o registro
        elif c["usado_em"] is None:
            resultado = _nova_sessao(ses, {"convidado": c["papel"], "nome": c["nome"], "convite": ident}, agora)
            c["usado_em"], c["sessao"] = agora.isoformat(), _h(resultado)
            aviso = TEXTO_PRIMEIRO_USO.format(nome=c["nome"], papel=c["papel"], id=ident, hora=hora, ip=ip)
        elif sessao_atual and c["sessao"] and hmac.compare_digest(c["sessao"], _h(sessao_atual)) and c["sessao"] in ses:
            resultado, aviso = sessao_atual, None   # mesmo navegador, sessão ainda válida
        else:   # outro navegador, ou a sessão presa venceu/foi encerrada: só um convite novo resolve
            resultado = None
            aviso = TEXTO_OUTRO_NAVEGADOR.format(nome=c["nome"], id=ident, hora=hora, ip=ip)
    quem = "convidado:" + c["nome"] if c else "?"
    if resultado:
        if aviso:
            registrar_acesso(quem, "entrou_convite", ip=ip, navegador=navegador, convite=ident)
    else:
        registrar_acesso(quem, "convite_recusado", ip=ip, navegador=navegador, convite=ident)
    if aviso:
        _avisar(avisar, aviso)
    return resultado


def convites(agora=None):
    """Lista para o administrador, do mais novo ao mais antigo; nunca traz o token nem o resumo dele."""
    with _estado(True) as (ped, ses, conv):
        return [{"id": i, "nome": c["nome"], "papel": c["papel"], "vence": c["vence"], "usado_em": c["usado_em"],
                 "revogado": bool(c["revogado"])}
                for i, c in sorted(reversed(list(conv.items())), key=lambda x: str(x[1].get("criado", "")), reverse=True)]


def revogar_convite(ident):
    """Revoga o convite e derruba a sessão que ele abriu; False se não existe."""
    with _estado(True) as (ped, ses, conv):
        c = conv.get(ident)
        if not c:
            return False
        c["revogado"] = True
        ses.pop(c["sessao"], None)
        nome = c["nome"]
    registrar_acesso("admin", "convite_revogado", convite=ident, nome=nome)
    return True
