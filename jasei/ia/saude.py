"""Regra 1 do carrossel: saúde de cada conta, independente do grupo de cota."""
from contextlib import contextmanager
from datetime import datetime, timedelta
import json
import re
import threading
from uuid import uuid4

import sei_tokens
from jasei import nucleo as N
from jasei.ia import catalogo

ARQ_PROBLEMAS = "ia_contas_problema.json"
ARQ_OBSERVACOES = "ia_contas_saude.json"
PRAZO_LEITURA = timedelta(hours=2)
PRAZO_REVERIFICACAO = timedelta(hours=6)
_TRAVA = threading.RLock()
_EM_SONDA = set()
_SONDADAS_NESTE_PROCESSO = set()
_SESSAO = uuid4().hex
ARQ_AVISOS = "ia_contas_avisos_pendentes.json"


def _ler(nome):
    try:
        dados = json.loads((N.BASE / "estado" / nome).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as erro:
        N.evento("erro", onde="ler_saude_ia", erro=str(erro))
        return {}
    return dados if isinstance(dados, dict) else {}


def problemas():
    return _ler(ARQ_PROBLEMAS)


def motivo_descarte(registro):
    return f"conta com problema: {registro['motivo']}"


def _gravar(nome, dados):
    N._gravar_json_atomico(N.BASE / "estado" / nome, dados, indent=2)


def _avisar(conta, problema):
    texto = (f"⚠️ Conta de IA <b>{N.esc(sei_tokens.nome_conta(conta))}</b> com problema: {N.esc(problema['motivo'])}."
             if problema else f"✅ Conta de IA <b>{N.esc(sei_tokens.nome_conta(conta))}</b> recuperada.")
    botoes = None
    if problema and catalogo.conta_ligada(catalogo.ler_piloto(), conta):
        texto += "\nEnquanto durar, ela não recebe trabalho, mas continuo testando. Se não for voltar, desative."
        botoes = {"inline_keyboard": [[N.b("⏸️ Desativar do carrossel", f"gia:des:{conta}")],
                                      [N.b("🎠 Gestão das IAs", "gia:ver")]]}
    return N.enviar(texto, html=True, chat=N.CHAT_ID, botoes=botoes)


def _enviar_pendentes(avisos, conta):
    while avisos.get(conta):
        try:
            if not _avisar(conta, avisos[conta][0]):
                return
        except Exception as erro:
            N.evento("erro", onde="avisar_saude_ia", conta=conta, erro=str(erro))
            return
        avisos[conta].pop(0)
        if not avisos[conta]:
            del avisos[conta]
        _gravar(ARQ_AVISOS, avisos)


def reenviar_avisos():
    with _TRAVA:
        avisos = _ler(ARQ_AVISOS)
        try:
            for conta in list(avisos):
                _enviar_pendentes(avisos, conta)
        except OSError as erro:
            N.evento("erro", onde="gravar_saude_ia", erro=str(erro))


def _registrar(conta, agora, *, leitura=None, lido_em=None, chamada=None):
    """Uma leitura válida e uma chamada bem-sucedida são evidências de recuperação."""
    with _TRAVA:
        ativos, observacoes = problemas(), _ler(ARQ_OBSERVACOES)
        ativo = ativos.get(conta)
        anterior = observacoes.get(conta, {})
        estado = anterior.copy()
        agora_iso = agora.isoformat()
        if leitura:
            if estado.get("sessao_leitura") != _SESSAO:
                estado["sessao_leitura"] = _SESSAO
                estado["invalida_desde"] = agora_iso
            estado["ultima_invalida"] = agora_iso
            estado["motivo_leitura"] = leitura
        if chamada:
            resultado, motivo = chamada
            if resultado == "auth":
                estado.setdefault("falhas_desde", agora_iso)
                estado["falhas"] = estado.get("falhas", 0) + 1
            else:
                estado.pop("falhas", None)
                estado.pop("falhas_desde", None)
        if lido_em is not None:
            ultima_invalida = catalogo._parse_iso(estado.get("ultima_invalida"))
            if ultima_invalida is None or lido_em >= ultima_invalida.replace(microsecond=0):
                for chave in ("invalida_desde", "ultima_invalida", "motivo_leitura", "sessao_leitura"):
                    estado.pop(chave, None)
        recuperou = ativo and (
            (chamada and chamada[0] == "ok")
            or (lido_em is not None and "invalida_desde" not in estado
                and lido_em >= catalogo._parse_iso(ativo["ultima_verificacao"]).replace(microsecond=0))
        )
        if recuperou:
            estado.clear()
        novo = ativo
        if recuperou:
            novo = None
        elif not ativo:
            desde = catalogo._parse_iso(estado.get("invalida_desde"))
            if chamada and resultado == "auth" and estado["falhas"] >= 3:
                novo = {"motivo": motivo, "desde": estado["falhas_desde"], "ultima_verificacao": agora_iso}
            elif leitura and desde is not None and agora - desde >= PRAZO_LEITURA:
                novo = {"motivo": estado["motivo_leitura"], "desde": desde.isoformat(),
                        "ultima_verificacao": agora_iso}
        try:
            if novo != ativo:
                if novo:
                    ativos[conta] = novo
                    _SONDADAS_NESTE_PROCESSO.add((N.BASE, conta))
                else:
                    ativos.pop(conta, None)
                _gravar(ARQ_PROBLEMAS, ativos)
                avisos = _ler(ARQ_AVISOS)
                fila = avisos.setdefault(conta, [])
                fila.append(novo)
                _gravar(ARQ_AVISOS, avisos)
                if len(fila) == 1:
                    _enviar_pendentes(avisos, conta)
            if estado != anterior:
                if estado:
                    observacoes[conta] = estado
                else:
                    observacoes.pop(conta, None)
                _gravar(ARQ_OBSERVACOES, observacoes)
        except OSError as erro:
            N.evento("erro", onde="gravar_saude_ia", erro=str(erro))


def registrar_leitura_invalida(conta, motivo, agora):
    if motivo == "identidade da conta mudou" or motivo_autenticacao(motivo):
        _registrar(conta, agora, leitura=motivo)


def registrar_leitura_valida(conta, lido_em, agora):
    _registrar(conta, agora, lido_em=lido_em)


def motivo_autenticacao(saida):
    texto = saida or ""
    if re.search(r"\b401\b|unauthenticated|authentication_error|authentication (?:failed|required)|"
                 r"not logged in|please (?:log|sign) in|please run /login|(?:login|token|session)[ _-]+"
                 r"(?:has expired|expired|revoked)|(?:invalid|revoked)[ _-]+(?:access[ _-]+)?token|"
                 r"refresh_token_reused|refresh token was already used|please log out and sign in|"
                 r"(?:login|acesso|token) revogado|login expirado|sem login|erro de autentica[çc][ãa]o", texto, re.I):
        return "falha de acesso/autenticação"
    if re.search(r"\b(?:account[ _-]+(?:is[ _-]+)?(?:blocked|disabled|suspended|deactivated)|"
                 r"conta (?:bloqueada|desativada|suspensa))\b", texto, re.I) and not re.search(
                     r"\b(?:until|at[eé]|retry.after|resets? in|try again (?:at|in))\b", texto, re.I):
        return "conta bloqueada sem prazo"
    return ""


def registrar_chamada(decisao, *, codigo, saida="", classe=None, agora=None):
    if not decisao or not decisao.get("conta") or decisao.get("_simulada"):
        return
    motivo = motivo_autenticacao(saida) if codigo and classe not in ("cota", "modelo") else ""
    if classe == "auth":
        motivo = motivo or "falha de acesso/autenticação"
    resultado = "auth" if motivo else "ok" if not codigo else "erro"
    _registrar(decisao["conta"], agora or datetime.now(), chamada=(resultado, motivo))


@contextmanager
def sondagem(conta, agora, *, manual=False, reverificar=True):
    """Reserva a sondagem automática da conta e marca o início da reverificação."""
    from jasei.antigravity import AcessoRevogado

    with _TRAVA:
        ativos = problemas()
        ativo = ativos.get(conta)
        ultima = catalogo._parse_iso(ativo.get("ultima_verificacao")) if ativo else None
        chave = N.BASE, conta
        permitida = conta not in _EM_SONDA and (manual or not ativo or (reverificar and (
            chave not in _SONDADAS_NESTE_PROCESSO or ultima is None or agora - ultima >= PRAZO_REVERIFICACAO)))
        if permitida and ativo:
            ativo["ultima_verificacao"] = agora.isoformat()
            try:
                _gravar(ARQ_PROBLEMAS, ativos)
            except OSError as erro:
                N.evento("erro", onde="gravar_saude_ia", erro=str(erro))
                permitida = manual
        if permitida:
            _EM_SONDA.add(conta)
            _SONDADAS_NESTE_PROCESSO.add(chave)
    try:
        yield permitida
    except AcessoRevogado as erro:
        if permitida:
            motivo = str(erro) or "acesso revogado"
            _registrar(conta, agora, leitura=motivo, chamada=("auth", motivo))
        raise
    else:
        if permitida:
            _registrar(conta, agora, chamada=("sem_falha_auth", ""))
    finally:
        if permitida:
            with _TRAVA:
                _EM_SONDA.discard(conta)
