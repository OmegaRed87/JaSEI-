"""🔗 Juntada por relacionamento (17/12/2026, dono; plano e código revisados por Astra e Neon em
~/sei_coleta_arquivo/juntada/).

Quando um ato da chefia manda a unidade juntar documentos a outro processo, a análise grava o campo "juntada".
O robô confere a proposta e a mostra ao administrador ou à chefia da caixa. O ✅ vale só para a proposta mostrada
(token de uso único). Com ele: relaciona o processo da caixa ao destino no SEI (sei_preparar.py relacionar, com o
arquivo de aprovação) e prepara, NA ORIGEM, um despacho didático com os números SEI dos documentos (o sei_preparar
põe os links). Nada é copiado; nada é assinado nem enviado. Registro por etapas (vínculo, minuta): uma queda no
meio retoma só o que falta.
"""
import json
import re
import threading
import uuid
from datetime import datetime, timedelta

import sei_resumo as R
import sei_unidades
from jasei import nucleo as N, processo_novo as PN, rotinas as RT, usuarios as US

NUMERO = re.compile(r"\d{2}\.\d{1,2}\.\d{9}-\d")
VALIDADE = timedelta(minutes=30)
MAX_DOCS = 30
TRAVA = threading.Lock()                         # registro de etapas e criação da minuta: um de cada vez


def _norm(texto):
    return re.sub(r"\s+", " ", str(texto or "")).strip().lower()


def _numsei(nome):
    achado = re.search(r"\((\d{5,})\)\s*$", str(nome or ""))
    return achado.group(1) if achado else ""


def _texto_doc(pasta, doc):
    arq = pasta / "documentos" / str(doc.get("arquivo") or "")
    try:
        return arq.read_text(encoding="utf-8", errors="replace") if doc.get("arquivo") and arq.is_file() else ""
    except OSError:
        return ""


def _ler(pasta):
    try:
        a = json.loads((pasta / "analise.json").read_text(encoding="utf-8"))
        d = json.loads((pasta / "dados.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    return (a if isinstance(a, dict) else None), (d if isinstance(d, dict) else None)


def _pasta_estado():
    pasta = sei_unidades.estado("_juntadas")
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def _registro():
    return R.ler_json_objeto(_pasta_estado() / "registro.json", opcional=True)


def _chave(origem, ordem_sei, destino):
    return f"{R.so_digitos(origem)}|{ordem_sei}|{R.so_digitos(destino)}"


def _gravar_etapa(chave, **campos):
    arq = _pasta_estado() / "registro.json"
    reg = _registro()
    reg[chave] = {**reg.get(chave, {}), **campos}
    N._gravar_json_atomico(arq, reg, modo=0o600)


def _minuta_da_juntada(chave):
    """A minuta desta juntada, achada pela chave gravada nela (queda entre criar e registrar não duplica)."""
    from jasei import redacao as RD
    for arq in sorted(RD.pasta_minutas().glob(f"{chave.split('|')[0]}_*.json")):
        m = R.ler_json(arq)
        if m.get("juntada") == chave:
            return m
    return None


def proposta(numero):
    """(proposta, motivo). proposta = {"origem", "destino", "ordem", "ordem_sei", "trecho", "documentos":
    [{"nome", "sei"}], "escolher": bool, "confianca", "etapa"}; sem proposta, motivo diz por quê."""
    numero = R.formatar_numero(numero)
    pasta = R.achar_pasta(numero)
    if not pasta:
        return None, "processo não encontrado na caixa"
    a, d = _ler(pasta)
    if not a or not d:
        return None, "análise ou coleta ilegível"
    j = a.get("juntada")
    if not isinstance(j, dict):
        return None, "a análise não registrou pedido de juntada"
    if d.get("restrito") or d.get("acesso_restrito"):
        return None, "processo restrito: faça a juntada à mão"
    destino = R.formatar_numero(str(j.get("destino") or ""))
    if not NUMERO.fullmatch(destino) or R.so_digitos(destino) == R.so_digitos(numero):
        return None, f"número de destino inválido ({j.get('destino')})"
    if str(j.get("para_unidade") or "").upper() != f"SEINFRA/{sei_unidades.ativa()}":
        return None, f"a ordem não está dirigida à {sei_unidades.ativa()} ({j.get('para_unidade') or 'sem unidade'})"
    docs = [x for x in d.get("documentos") or [] if isinstance(x, dict)]
    validos = {_numsei(x.get("nome")): x for x in docs
               if _numsei(x.get("nome")) and not re.search(r"cancel|acesso", " ".join(
                   str(x.get(k) or "") for k in ("situacao_arvore", "tipo", "motivo")), re.I)}
    ordem_sei = re.sub(r"\D", "", str(j.get("ordem_sei") or ""))
    ordem = validos.get(ordem_sei)
    if not ordem:
        return None, f"o ato que manda juntar (SEI {ordem_sei or '?'}) não está na lista de documentos"
    if ordem.get("assinado") is not True:
        return None, "não confirmei a assinatura do ato que manda juntar"
    trecho = _norm(j.get("trecho"))
    if len(trecho) < 15 or trecho not in _norm(_texto_doc(pasta, ordem)):
        return None, "o trecho da ordem não confere com o texto do ato"
    texto_ordem = _texto_doc(pasta, ordem)
    citados = [x for sei, x in validos.items() if sei != ordem_sei and re.search(rf"(?<!\d){sei}(?!\d)", texto_ordem)]
    if not any(destino in _texto_doc(pasta, x) for x in [ordem, *citados]):
        return None, f"o número {destino} não aparece no ato nem nos documentos que ele cita"
    chave = _chave(numero, ordem_sei, destino)
    try:
        feito = _registro().get(chave, {})
    except (OSError, ValueError) as erro:
        N.evento("erro", onde="registro da juntada", erro=repr(erro)[:300])
        return None, "não consegui ler o registro da juntada. Avise o administrador"
    minuta = _minuta_da_juntada(chave)
    if feito.get("vinculo") and minuta and minuta.get("texto"):
        return None, "a juntada já foi feita pelo robô"
    lista, escolher = [], False
    for item in j.get("documentos") or []:
        sei = re.sub(r"\D", "", str(item.get("sei") if isinstance(item, dict) else item))
        if sei not in validos or sei == ordem_sei:
            return None, f"o documento SEI {sei} não está na lista (ou foi cancelado)"
        lista.append({"nome": validos[sei].get("nome"), "sei": sei})
    if not lista:                                 # "os documentos anexos": o servidor escolhe (revisão Astra 17/12)
        escolher = True
        for x in docs:
            sei = _numsei(x.get("nome"))
            if sei == ordem_sei:
                break
            if sei in validos:
                lista.append({"nome": x.get("nome"), "sei": sei})
    if not lista:
        return None, "não há documentos para indicar"
    if len(lista) > MAX_DOCS:
        return None, f"{len(lista)} documentos: faça a juntada à mão"
    return {"origem": numero, "destino": destino, "ordem": str(j.get("ordem") or ordem.get("nome")),
            "ordem_sei": ordem_sei, "trecho": str(j.get("trecho")), "documentos": lista, "escolher": escolher,
            "confianca": str(a.get("confianca") or ""), "etapa": "despacho" if feito.get("vinculo") else ""}, ""


def linha_do_cartao(numero, a):
    """Uma linha no cartão: juntada pedida (e como fazer) ou já feita."""
    feita = (a or {}).get("juntada_aplicada") or R.ler_json(R.arquivo_distribuicao(numero)).get("juntada_aplicada")
    if isinstance(feita, dict) and isinstance(feita.get("valor"), dict):
        return (f"🔗 Relacionado a {feita['valor'].get('destino')} em {str(feita.get('em', ''))[:10]} "
                "(juntada por relacionamento)")
    j = (a or {}).get("juntada")
    if not (isinstance(j, dict) and j.get("destino")):
        return ""
    p, motivo = proposta(numero)
    if p:
        return f"🔗 Juntada pedida ao processo {p['destino']}: 📝 Produzir → 🔗 Relacionar e despachar"
    return f"🔗 Juntada pedida ao processo {j.get('destino')}: fazer à mão ({motivo})"


def botao(digitos):
    """Botão do menu 📝 Produzir, só para quem dá o ✅ (administrador ou chefia da caixa)."""
    if not US.pode_juntar(N.chat_atual(), sei_unidades.ativa()):
        return None
    p, _ = proposta(digitos)
    return N.b("🔗 Relacionar e despachar", f"jtd:ver:{digitos}") if p else None


# ---------------------------------------------------------------- proposta mostrada = proposta executada
def _arq_pendente(token):
    return _pasta_estado() / f"pendente_{re.sub(r'[^a-f0-9]', '', token)[:32]}.json"


def _assinatura(p):
    return [p["origem"], p["destino"], p["ordem_sei"], _norm(p["trecho"]), bool(p["escolher"]),
            [x["sei"] for x in p["documentos"]]]


def _texto_proposta(s):
    marcados = set(s["selecionados"])
    docs = "\n".join(f"{'☑️' if x['sei'] in marcados else '⬜'} {N.h_(x['nome'])}" for x in s["documentos"])
    escolher = ("\n⚠️ A ordem não especifica os documentos. Toque nos que devem constar no despacho." if s["escolher"] else "")
    retomar = ("\nℹ️ O relacionamento já foi feito; falta só o despacho." if s["etapa"] == "despacho" else "")
    return (f"🔗 <b>Juntada por relacionamento</b>\n\n{N.identificacao_processo(s['origem'])}\n\n"
            f"<b>Ordem:</b> {N.h_(s['ordem'])}\n<i>“{N.h_(s['trecho'][:300])}”</i>\n\n"
            f"<b>Destino:</b> {s['destino']}\n\n<b>Documentos ({len(marcados)} de {len(s['documentos'])}):</b>\n"
            f"{docs}{escolher}{retomar}\n\n<b>Confiança da análise:</b> {N.h_(s['confianca'][:160])}\n\n"
            "Com o ✅, eu:\n1. relaciono este processo ao destino no SEI (só adiciono; confiro na árvore);\n"
            "2. preparo aqui um despacho explicando que os documentos marcados estão neste processo, com os "
            "números SEI e os links. O despacho fica para você conferir; nada é assinado nem enviado.\n"
            f"<i>Esta proposta vale por {int(VALIDADE.total_seconds() // 60)} minutos.</i>")


def _teclado(token, s):
    linhas = []
    if s["escolher"]:
        linhas += [[N.b(f"{'☑️' if x['sei'] in s['selecionados'] else '⬜'} {x['sei']}", f"jtd:sel:{token}:{i}")]
                   for i, x in enumerate(s["documentos"])]
    if s["selecionados"]:
        linhas.append([N.b("✅ Relacionar e despachar", f"jtd:ok:{token}")])
    linhas.append([N.b("❌ Não fazer", f"jtd:nao:{token}"), N.b("◀️ Voltar", f"pc:{R.so_digitos(s['origem'])}")])
    return {"inline_keyboard": linhas}


def _pode_ver_ambos(chat, s):
    return US.pode_ver_processo(chat, s["origem"]) and US.pode_ver_processo(chat, s["destino"])


def _abrir(digitos, chat):
    p, motivo = proposta(digitos)
    if not p:
        return N.enviar(f"🔗 Sem juntada a fazer: {N.h_(motivo)}.", html=True)
    if not _pode_ver_ambos(chat, p):
        return N.enviar(US.NEGADO_RESTRITO)
    token = uuid.uuid4().hex
    s = {**p, "token": token, "chat": chat, "expira": (datetime.now() + VALIDADE).isoformat(timespec="seconds"),
         "selecionados": [] if p["escolher"] else [x["sei"] for x in p["documentos"]]}
    N._gravar_json_atomico(_arq_pendente(token), s, modo=0o600)
    N.enviar(_texto_proposta(s), html=True, botoes=_teclado(token, s))


def _pendente(token, chat):
    arq = _arq_pendente(token)
    s = R.ler_json(arq)
    if not s or s.get("chat") != chat or s.get("token") != token:
        return None, arq, "Esta proposta não vale mais. Abra de novo pelo 📝 Produzir."
    if datetime.fromisoformat(s["expira"]) < datetime.now():
        arq.unlink(missing_ok=True)
        return None, arq, "Esta proposta expirou. Abra de novo pelo 📝 Produzir."
    return s, arq, ""


def tratar_botao(dado, msg_id=None):
    acao, _, resto = dado.partition(":")
    chat = N.chat_atual()
    if not US.pode_juntar(chat, sei_unidades.ativa()):
        return N.enviar("🔒 A juntada é confirmada pelo administrador ou pela chefia da caixa.")
    if acao == "ver":
        return _abrir(resto, chat)
    token, _, indice = resto.partition(":")
    s, arq, erro = _pendente(token, chat)
    if not s:
        return N.enviar(erro)
    if not _pode_ver_ambos(chat, s):
        return N.enviar(US.NEGADO_RESTRITO)
    if acao == "sel" and s["escolher"] and indice.isdigit() and int(indice) < len(s["documentos"]):
        sei = s["documentos"][int(indice)]["sei"]
        s["selecionados"] = ([x for x in s["selecionados"] if x != sei] if sei in s["selecionados"]
                             else s["selecionados"] + [sei])
        novo = uuid.uuid4().hex                      # cada escolha gera token novo: botão antigo não confirma
        s["token"] = novo
        N._gravar_json_atomico(_arq_pendente(novo), s, modo=0o600)
        arq.unlink(missing_ok=True)
        return N.editar(msg_id, _texto_proposta(s), botoes=_teclado(novo, s)) if msg_id else None
    if acao == "nao":
        arq.unlink(missing_ok=True)
        N.evento("juntada", processo=s["origem"], destino=s["destino"], decisao="recusada", por=US.nome_de(chat))
        return N.enviar("❌ Juntada não feita. A pendência continua na análise.")
    if acao == "ok":
        arq.unlink(missing_ok=True)                  # uso único: o mesmo ✅ não roda duas vezes
        atual, motivo = proposta(s["origem"])
        if not atual or _assinatura(atual) != _assinatura(s) or not set(s["selecionados"]) <= {
                x["sei"] for x in atual["documentos"]}:
            return N.enviar("⚠️ A análise ou o processo mudou desde a proposta"
                            + (f" ({N.h_(motivo)})" if motivo else "") + ". Abra de novo pelo 📝 Produzir.", html=True)
        painel = N.Painel(f"Relacionando {s['origem']} a {s['destino']}", "🔗")
        N.em_thread(executar, s, painel, _entregar_tarefa=True)


def instrucao_despacho(s, tipo_destino=""):
    docs = "; ".join(x["nome"] for x in s["documentos"] if x["sei"] in set(s["selecionados"]))
    return ("Despacho desta unidade, neste processo, que cumpre a juntada pedida em "
            f"{s['ordem']} por relacionamento: informe que este processo foi relacionado ao processo {s['destino']}"
            + (f" ({tipo_destino})" if tipo_destino else "")
            + " no SEI e explique, de forma didática, que os documentos pedidos estão neste processo, listando cada um "
            f"pelo tipo, número e número SEI ({docs}) e citando o número do processo {s['destino']}, para que fiquem "
            "linkados. Diga em uma frase que o relacionamento aparece na árvore dos dois processos. Não diga que "
            "houve cópia dos documentos. Enderece ao destinatário que pediu a juntada e responda só a esse pedido.")


def _relacionar(s, painel, chat):
    """Etapa 1: o vínculo no SEI, com o arquivo de aprovação que o executor consome antes de gravar."""
    from jasei.juntada_chave import assinar
    aprov = _pasta_estado() / f"aprovacao_{s['token']}.json"
    dados = {"origem": s["origem"], "destino": s["destino"], "unidade": sei_unidades.ativa(), "chat": chat,
             "token": s["token"], "expira": (datetime.now() + timedelta(minutes=15)).isoformat(timespec="seconds")}
    N._gravar_json_atomico(aprov, {**dados, "assinatura": assinar(dados)}, modo=0o600)
    try:
        return PN.rodar_preparar(["relacionar", s["origem"], s["destino"], str(aprov)], painel)
    finally:
        aprov.unlink(missing_ok=True)


def executar(s, painel):
    if not TRAVA.acquire(blocking=False):
        return painel.concluir("Já há uma juntada em andamento. Tente de novo em seguida.", "⏳")
    try:
        _executar(s, painel)
    finally:
        TRAVA.release()


def _executar(s, painel):
    chat = N.chat_atual()
    chave = _chave(s["origem"], s["ordem_sei"], s["destino"])
    try:
        if not US.pode_juntar(chat, sei_unidades.ativa()):
            return painel.concluir("A juntada é confirmada pelo administrador ou pela chefia da caixa.", "🔒")
        if not _pode_ver_ambos(chat, s):
            return painel.concluir(US.NEGADO_RESTRITO, "🔒")
        vinculo = _registro().get(chave, {}).get("vinculo")
        retomada = bool(vinculo)
        if not retomada:
            tarefa = N.tarefa_atual()
            if N.KILL["ativo"] or not tarefa.ocupar("juntada por relacionamento", painel, chrome=True):
                return painel.concluir(N.MSG_TRAVADO if N.KILL["ativo"] else N.msg_ocupado(), "⏳")
            try:
                r = _relacionar(s, painel, chat)
            finally:
                tarefa.liberar()
            N.evento("juntada", processo=s["origem"], destino=s["destino"], ok=bool(r.get("ok")),
                     ja_existia=bool(r.get("ja_existia")), incerto=bool(r.get("incerto")), por=US.nome_de(chat))
            if not r.get("ok"):
                return painel.concluir(N.h_(r.get("mensagem") or "O relacionamento não foi feito."), "⚠️")
            vinculo = {"em": datetime.now().isoformat(timespec="minutes"), "por": US.nome_de(chat),
                       "tipo_destino": r.get("tipo_destino", ""), "ja_existia": bool(r.get("ja_existia")),
                       "destino": s["destino"], "ordem_sei": s["ordem_sei"], "documentos": s["selecionados"]}
            _gravar_etapa(chave, vinculo=vinculo)
        tipo = vinculo.get("tipo_destino", "")
        valor = {"destino": s["destino"], "tipo_destino": tipo, "ordem_sei": s["ordem_sei"],
                 "documentos": vinculo.get("documentos", s["selecionados"])}
        aplicada = {"valor": valor, "em": vinculo.get("em", ""), "por": vinculo.get("por", "")}
        arq = R.arquivo_distribuicao(s["origem"])
        with RT.trava_campos_da_analise(s["origem"]):
            dist = R.ler_json_objeto(arq, opcional=True)
            anterior = dist.get("juntada_aplicada") or {}
            valor_anterior = anterior.get("valor") or {}
            if retomada and all(valor_anterior.get(k) == s[k] for k in ("ordem_sei", "destino")):
                aplicada = anterior
            else:
                N._gravar_json_atomico(arq, {**dist, "juntada_aplicada": aplicada}, modo=0o600)
            pasta = R.achar_pasta(s["origem"])
            if pasta and (pasta / "analise.json").is_file():
                arq_a = pasta / "analise.json"
                a = R.ler_json_objeto(arq_a)
                if a.get("juntada_aplicada") != aplicada:
                    N._gravar_json_atomico(arq_a, {**a, "juntada_aplicada": aplicada}, indent=2)
        if not retomada:
            painel.concluir(N.h_(r.get("mensagem", "Relacionado.")) + "\n📝 A seguir, redijo o despacho para você conferir.", "✅")
        else:
            painel.concluir("O relacionamento já estava feito. 📝 Redijo agora só o despacho.", "✅")
        from jasei import redacao as RD
        m = _minuta_da_juntada(chave)
        if m and m.get("texto"):
            return N.enviar("📝 O despacho desta juntada já foi redigido. Veja em /minutas.")
        pedido = {"tipo_sei": "Despacho", "pedido_usuario": instrucao_despacho(s, tipo),
                  "processos_link": [s["destino"]], "juntada": chave}
        if m:                                        # retomada: vale a seleção confirmada agora
            m.update(pedido)
            RD.gravar_minuta(m)
        else:                                        # a chave vai já na criação: a retomada acha esta minuta
            m = RD.nova_minuta(R.so_digitos(s["origem"]), "Despacho", "redigir", extra=pedido)
        _gravar_etapa(chave, minuta=m["id"])
        RD.iniciar_redacao(m["id"])
    except (OSError, ValueError) as erro:
        N.evento("erro", onde="juntada", erro=repr(erro)[:300])
        painel.concluir("A juntada parou. Confira a árvore do processo no SEI antes de repetir.", "⚠️")
