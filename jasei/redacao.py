"""jasei/redacao.py - parte do robô do Já SEI! separada do sei_bot.py.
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

import jasei.arquivos_servidor as ARQ
import jasei.assinaturas as AS
import jasei.licoes as LI
import jasei.minutas as MI
from jasei.validacao_analise import validar_analise
import jasei.fila_pedidos as FP
import jasei.nucleo as N  # noqa: E402,F401
import jasei.dom as D  # noqa: E402,F401
import jasei.unidades.gercon as G  # noqa: E402,F401
import jasei.relatorios as R  # noqa: E402,F401
import jasei.pergunte as PG  # noqa: E402,F401
import jasei.unidades.gerest as E  # noqa: E402,F401
import jasei.processo_novo as PN  # noqa: E402,F401


def _avisar_impedimento_assinatura(chat):
    # 2026-12-05.10 (dono): informa qual requisito da assinatura falta.
    # 2026-12-05.11 (dono): indica o cadastro próprio do administrador.
    if chat == N.CHAT_ID:
        N.enviar("🔒 Sua matrícula não está cadastrada. Preencha o campo <code>matricula</code> em <code>telegram.json</code>.",
                 html=True)
    elif US.nivel_de(chat) in (*US.TRABALHAM, "admin"):
        N.enviar("🔒 Informe a matrícula no cadastro. Peça ao administrador.")
    else:
        N.enviar("🔒 Seu nível de acesso não assina documentos.")


def usa_credencial_guardada(chat):
    return chat == N.CHAT_ID and SC.tem_credencial()


def avisar_navegador_ocupado_para_assinar():
    # 2026-12-05.10 (dono): evita pedir a senha com o navegador em uso.
    if (N.tarefa.ocupada() and N.tarefa.chrome) or SC.chrome_em_uso():
        N.enviar(f"⏳ {N.MSG_NAVEGADOR_OCUPADO}\nTente assinar em alguns minutos.")
        return True
    return False


AVISO_PREVIA = ("⚠️ A confirmação não está mais disponível ou o documento mudou. "
                "Abra o documento de novo e confira o texto antes de assinar.")


def _documento_assinavel(digitos, numsei):
    """A ordem só serve para abrir o cartão local. Mesmo nele conferimos o número novamente."""
    if not re.fullmatch(r"[0-9]{6,}", str(numsei)):
        return None
    resumo = N.modulo_resumo()
    pasta, reg, _, _ = resumo.carregar(digitos)
    if not pasta or so_digitos(reg.get("numero", "")) != digitos:
        return None
    docs = [d for d in reg.get("documentos", []) if AS.numero_documento(d.get("nome")) == numsei]
    if len(docs) != 1 or not docs[0].get("id"):
        return None
    c = resumo.documento_cartao(digitos, docs[0]["ordem"])
    if not c or not c.get("assinavel") or AS.numero_documento(c.get("nome")) != numsei:
        return None
    return dict(c, id_documento=str(docs[0]["id"]), numero=reg["numero"])


def _dados_assinante(chat):
    guardada = usa_credencial_guardada(chat)
    if guardada:
        from sei_credencial import ler
        cadastro = ler() or {}
    else:
        cadastro = US.ler_usuarios()["usuarios"].get(str(chat)) or {}
    return {"usuario": US.matricula_de(chat), "cargo": cadastro.get("cargo") or "",
            "orgao": cadastro.get("orgao") or "SEINFRA", "guardada": guardada}


def _rodar_assinatura(acao, numero, numsei, fim, **opcoes):
    # Um resultado exclusivo por execução. A prévia nunca vai ao _preparar.json compartilhado.
    pasta = tempfile.TemporaryDirectory(prefix="jasei-assinatura-")
    resultado = Path(pasta.name) / "retorno.json"

    def terminou(codigo, ultimas):
        try:
            r = json.loads(resultado.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            r = None
        finally:
            pasta.cleanup()
        if codigo == 6:
            r = {"ok": False, "mensagem": N.MSG_NAVEGADOR_OCUPADO}
        elif (not isinstance(r, dict) or r.get("acao") != acao or
              (r.get("ok") and (codigo != 0 or r.get("numsei") != numsei))):
            r = {"ok": False, "mensagem": "Não consegui confirmar o resultado. Confira o documento no SEI."}
        fim(r)

    cmd = [N.PY, "sei_preparar.py", acao, numero, numsei, str(resultado)]
    if not N.rodar_em_segundo_plano("assinatura" if acao == "assinar" else "prévia da assinatura",
                                     cmd, terminou, **opcoes):
        pasta.cleanup()


@FP.pesado("prévia da assinatura", processo=lambda digitos, numsei, msg_id: digitos)
def confirmar_assinatura(digitos, numsei, msg_id):
    chat = N.chat_atual()
    if not US.pode_ver_processo(chat, digitos):
        N.enviar(US.NEGADO_RESTRITO)
        return
    if not US.pode_assinar(chat) or not US.matricula_de(chat):
        _avisar_impedimento_assinatura(chat)
        return
    c = _documento_assinavel(digitos, numsei)
    if not c:
        N.enviar(AVISO_PREVIA)
        return
    unidade = sei_unidades.ativa()
    dados = _dados_assinante(chat)
    N.editar(msg_id, f"🔎 Conferindo o texto do documento {numsei} no SEI…")

    def fim(r):
        if not US.pode_ver_processo(chat, digitos) or not US.pode_assinar(chat):
            N.enviar(US.NEGADO_RESTRITO)
            return
        if (not r.get("ok") or r.get("id_documento") != c["id_documento"] or not r.get("texto")
                or r.get("processo") != digitos or r.get("unidade") != unidade
                or (r.get("coassinatura") and not c.get("da_unidade"))):
            N.editar(msg_id, (r.get("mensagem") if not r.get("ok") else "") or AVISO_PREVIA, html=False)
            return
        p = AS.Previa(chat=chat, unidade=unidade, processo=digitos, numsei=numsei, nome=r["documento"],
                      id_documento=c["id_documento"], texto=r["texto"], coassinatura=bool(r.get("coassinatura")),
                      vence=int(time.time()) + AS.VALIDADE, **dados)
        pagina_assinatura(digitos, AS.guardar(p), msg_id, "1")

    _rodar_assinatura("previa-assinatura", c["numero"], numsei, fim)


def pagina_assinatura(digitos, token, msg_id, pagina):
    chat = N.chat_atual()
    if not US.pode_ver_processo(chat, digitos) or not US.pode_assinar(chat):
        N.enviar(US.NEGADO_RESTRITO)
        return
    p = AS.obter(token, chat, sei_unidades.ativa(), digitos, acao="cancelar" if pagina == "x" else "ler")
    if not p:
        N.enviar(AVISO_PREVIA)
        return
    if pagina == "x":
        N.editar(msg_id, "Assinatura cancelada.", botoes={"inline_keyboard": [[N.b("🗂️ Cartão", f"pc:{digitos}")]]})
        return
    partes = list(AS.paginas(p.texto))
    if not re.fullmatch(r"[1-9][0-9]{0,5}", pagina) or int(pagina) > len(partes):
        N.enviar(AVISO_PREVIA)
        return
    i = int(pagina)
    titulo = "Coassinar" if p.coassinatura else "Assinar"
    opcoes = f"sk:{digitos}:{token}"
    linhas, navegar = [], []
    if i > 1:
        navegar.append(N.b("◀️ Anterior", f"{opcoes}:{i-1}"))
    if i < len(partes):
        navegar.append(N.b("Próxima ▶️", f"{opcoes}:{i+1}"))
    if navegar:
        linhas.append(navegar)
    if i == len(partes):
        linhas.append([N.b(f"✍️ {titulo} {p.numsei}", opcoes)])
    linhas.append([N.b("✖️ Cancelar", f"{opcoes}:x")])
    texto = (f"✍️ {titulo} {p.nome[:160]}? · {p.unidade} · {digitos}\n"
             f"Assinante {p.usuario} · {p.orgao} {p.cargo}\n"
             f"Texto do SEI · {i}/{len(partes)} · confira antes de confirmar.\n\n{partes[i-1]}\n\n"
             f"⚠️ A assinatura tem validade jurídica. Confirmação válida até {datetime.fromtimestamp(p.vence):%H:%M:%S}.")
    N.editar(msg_id, texto, html=False, enriquecer=False, so_editar=True, reenviar_se_apagada=False,
             botoes={"inline_keyboard": linhas})


def registrar_assinatura_local(digitos, ordem, numsei, assinante, quando, assinantes=None):
    """Depois de uma assinatura feita pelo robô, atualiza o cartão sem nova análise: o documento em dados.json
    (assinado, por quem, quando), a produção da unidade e, se a análise apontava esse documento como
    "em construção", a situação na caixa ativa. Anota o número no estado/ para a próxima varredura não tratar essa
    assinatura como andamento novo (e não gastar o plano reanalisando)."""
    pasta = AN.pasta_do_processo(digitos)
    if not pasta:
        return
    try:
        arq = pasta / "dados.json"
        reg = json.loads(arq.read_text(encoding="utf-8"))
        nomes = []
        docs = [d for d in reg.get("documentos", []) if numsei and AS.numero_documento(d.get("nome")) == str(numsei)]
        for d in docs if len(docs) == 1 else ():
            atuais = [x.strip() for x in (d.get("assinado_por") or "").split(";") if x.strip()]
            for n_ in (assinantes or []) + [assinante]:
                if n_ and n_ not in atuais:
                    atuais.append(n_)
            d.update(assinado=True, assinado_arvore=True, assinado_em=quando, assinado_por="; ".join(atuais))
            nomes = atuais
        prod = reg.get("producao_unidade") if isinstance(reg.get("producao_unidade"), dict) else {}
        for item in prod.get("atual", []) + prod.get("anteriores", []):
            if len(docs) == 1 and str(item.get("ordem")) == str(docs[0]["ordem"]):
                item.update(assinado=True, situacao=f"assinado em {quando} por {'; '.join(nomes) or assinante}")
        N._gravar_json_atomico(arq, reg, indent=1)
    except Exception as e:
        N.evento("erro", onde="registrar_assinatura_local", erro=repr(e)[:200])
    try:
        an = pasta / "analise.json"
        if an.exists() and numsei:
            a = json.loads(an.read_text(encoding="utf-8"))
            dg = a.get("documento_gerest") or {}
            if re.search(rf"(?<!\d){re.escape(str(numsei))}(?!\d)", str(dg.get("documento", ""))) and "constru" in str(dg.get("situacao", "")).lower():
                dg["situacao"] = "pronto e assinado"
                a["documento_gerest"] = dg
                a.setdefault("historico", []).append({"em": datetime.now().strftime("%Y-%m-%d"),
                                                      "mudou": f"documento {numsei} assinado pelo robô ({assinante})"})
                N._gravar_json_atomico(an, a, indent=1)
    except Exception as e:
        N.evento("erro", onde="registrar_assinatura_local", erro=repr(e)[:200])
    try:
        alvo = re.sub(r"\D", "", digitos)
        for arq_e in (sei_unidades.raiz() / "estado").glob("*.json"):
            if arq_e.name.startswith("_") or re.sub(r"\D", "", arq_e.stem) != alvo:
                continue
            e = json.loads(arq_e.read_text(encoding="utf-8"))
            if numsei and str(numsei) not in e.get("assinados_robo", []):
                e["assinados_robo"] = (e.get("assinados_robo", []) + [str(numsei)])[-50:]
                N._gravar_json_atomico(arq_e, e)
            break
    except Exception as e:
        N.evento("erro", onde="registrar_assinatura_local", erro=repr(e)[:200])


@FP.pesado("assinatura", processo=lambda digitos, token, senha=None: digitos)
def assinar(digitos, token, senha=None):
    """Após a fila e após a senha, valida o mesmo autor, unidade, documento e versão."""
    chat = N.chat_atual()
    if not US.pode_ver_processo(chat, digitos):
        N.enviar(US.NEGADO_RESTRITO)
        return
    if not US.pode_assinar(chat) or not US.matricula_de(chat):
        _avisar_impedimento_assinatura(chat)
        return
    dados = _dados_assinante(chat)
    acao = "com_senha" if senha is not None else "assinar" if dados["guardada"] else "pedir_senha"
    p = AS.obter(token, chat, sei_unidades.ativa(), digitos, acao=acao)
    if not p or any(getattr(p, campo) != valor for campo, valor in dados.items()):
        N.enviar(AVISO_PREVIA)
        return
    d = _documento_assinavel(digitos, p.numsei)
    if not d or d["id_documento"] != p.id_documento:
        N.enviar(AVISO_PREVIA)
        return
    if acao == "pedir_senha":
        if not avisar_navegador_ocupado_para_assinar():
            MN.perguntar("senha_assinatura", f"{digitos}:{token}")
        return
    numero = d["numero"]
    entrada = json.dumps({**dados, "senha": senha, "confirmacao": p.confirmacao(), "chat": chat})
    painel = N.Painel(f"Assinando {d['nome'][:40]}", "✍️")
    painel.atualizar(0.0, etapa="Abrindo o navegador do SEI…", detalhe=f"processo {numero}", forcar=True)
    feitos = {"n": 0}

    def ao_ler(linha):
        if linha.startswith("ETAPA:"):
            feitos["n"] += 1
            painel.atualizar(min(feitos["n"] / 7, 0.95), etapa=linha[6:].strip())

    def fim(res):
        if not res.get("ok") and not res.get("mensagem"):
            res["mensagem"] = "Não consegui concluir a assinatura. Abra o documento no SEI e confira se ele foi assinado."
        N.registrar("assinatura", f"{numero} · {d['nome']} · {'ok' if res.get('ok') else 'falhou'}")
        if res.get("ok"):
            quem_assinou = res.get("novo_assinante") or (US.nome_de(chat) if chat != N.CHAT_ID else "") or US.matricula_de(chat)
            registrar_assinatura_local(digitos, d["ordem"], p.numsei, quem_assinou,
                                       res.get("assinado_em") or datetime.now().strftime("%d/%m/%Y %H:%M"),
                                       res.get("assinantes"))
            painel.concluir(res.get("mensagem", "Documento assinado.") + " O cartão já mostra a assinatura.")
            if chat != N.CHAT_ID:
                N.enviar(f"✍️ <b>{N.sem_tags_h(US.nome_de(chat))}</b> assinou pelo Já SEI!: {N.sem_tags_h(d['nome'])} ({numero}).",
                       html=True, chat=N.CHAT_ID)
        else:
            painel.concluir(res.get("mensagem", "Não consegui assinar. Abra o documento no SEI e confira."), "⚠️")
            N.enviar("Confira no SEI se a assinatura ficou registrada antes de pedir uma nova prévia.",
                     botoes={"inline_keyboard": [[N.b("🗂️ Cartão", f"pc:{digitos}")]]})

    _rodar_assinatura("assinar", numero, p.numsei, fim, ao_ler=ao_ler, painel=painel, entrada=entrada)
    del entrada, senha


def pasta_minutas():
    return sei_unidades.raiz() / "minutas"
TIPOS_DOC = ["Despacho", "Ofício", "Memorando", "Nota Técnica", "Informação", "Parecer"]   # sem modelo: a IA redige
STATUS_MINUTA = {"rascunho": "📝 Rascunho", "aprovada": "✅ Aprovada", "no_sei": "📤 Criada no SEI (sem assinatura)"}


def caminho_minuta(mid):
    return pasta_minutas() / f"{re.sub(r'[^0-9a-f_]', '', mid)}.json"


def ler_minuta(mid):
    chat = N.chat_atual()
    if chat != N.CHAT_ID and sei_unidades.ativa() not in US.unidades_do_chat(chat):
        return None
    try:
        arq = caminho_minuta(mid)
        m = json.loads(arq.read_text(encoding="utf-8"))
        if not isinstance(m, dict) or m.get("id", mid) != mid or arq.stem != mid or arq.is_symlink():
            return None
        m.setdefault("id", mid)  # As primeiras minutas identificavam a peça apenas no nome do arquivo.
        if not US.pode_ver_processo(chat, m.get("numero") or mid.split("_", 1)[0]):
            return None
        MI.coerencia(m)
        return MI.recuperar(arq, m)
    except Exception:
        return None


def gravar_minuta(m, *, vigente=None):
    pasta_minutas().mkdir(parents=True, exist_ok=True)
    arq = caminho_minuta(m["id"])
    with MI.trava(arq):
        if vigente and (vigente.descartada or vigente.mudou()):
            raise ValueError("A minuta mudou durante a redação. Abra a versão atual.")
        _gravar_minuta_travada(arq, m)


def _gravar_minuta_travada(arq, m):
    if arq.is_file():
        antiga = json.loads(arq.read_text(encoding="utf-8"))
        for k in ("numero_sei", "documento_sei"):
            if antiga.get(k):
                m[k] = antiga[k]
        if antiga.get("status") == "no_sei":
            m["status"] = "no_sei"
    MI.recuperar(arq, m)
    if m.get("criacao_incerta"):
        raise ValueError(MI.INCERTA)
    MI.coerencia(m)
    N._gravar_json_atomico(arq, m, indent=1)


def nova_minuta(digitos, tipo, modo, texto_usuario="", extra=None):
    m = _base_minuta(digitos, tipo, modo, texto_usuario, extra)
    gravar_minuta(m)
    return m


def _base_minuta(digitos, tipo, modo, texto_usuario="", extra=None):
    n = 1 + max([int(p.stem.split("_")[1]) for p in pasta_minutas().glob(f"{digitos}_*.json")] or [0])
    m = {"id": f"{digitos}_{n}_{uuid.uuid4().hex[:8]}", "numero": N.modulo_resumo().formatar_numero(digitos), "tipo": tipo, "tipo_sei": tipo,
         "modo": modo, "status": "rascunho", "texto_usuario": texto_usuario, "texto": "", "ajuste": "",
         "pedido_usuario": "", "versoes": [], "criado_em": datetime.now().isoformat(timespec="minutes"),
         "por": US.nome_de(N.chat_atual()), **(extra or {})}   # extra já na 1ª gravação (juntada, 17/12)
    return m


_REDACOES_ATIVAS = {}
_REDACOES_AGENDADAS = set()


# 2026-12-06.6 (dono): mesmo descarte ao cancelar numeração, orientação ou confirmar o descarte.
def descartar_minuta(mid):
    arq = caminho_minuta(mid)
    vigente = _REDACOES_ATIVAS.get(arq)
    if vigente is not None:
        vigente.descartada = True
    with MI.trava(arq) as recibo:
        if recibo.exists():
            N.enviar("Esta minuta tem um registro de criação no SEI e será preservada.")
            return False
        arq.unlink(missing_ok=True)
    return True


def redacao_em_andamento(mid):
    return caminho_minuta(mid) in _REDACOES_AGENDADAS


@FP.pesado("redação de minuta", identidade=lambda mid, *args, **kwargs: mid,
           processo=lambda mid, *args, **kwargs: (ler_minuta(mid) or {}).get("numero", ""), botao="px:", paralelo=True)
def processar_minuta(mid, titulo, depois=None):
    """Usa a IA disponível para redigir, revisar ou ajustar a minuta. depois(mid): o que fazer com o texto
    pronto (padrão: mostrar a minuta)."""
    arq_minuta = caminho_minuta(mid)
    if arq_minuta.is_symlink():
        N.enviar("⚠️ Não posso abrir esta minuta. Veja as disponíveis em /minutas.")
        return
    m = ler_minuta(mid)
    if not m:
        N.enviar("❌ Não encontrei a minuta. Veja as minutas recentes em /minutas.")
        return
    painel = N.Painel(titulo, "📝")
    painel.atualizar(None, etapa="🧠 A IA está redigindo o texto…",
                     detalhe="costuma levar de 1 a 4 min", forcar=True)

    class _SaidaMinuta(RT.SaidaVigente):
        descartada = False

        def __enter__(self):
            _REDACOES_ATIVAS[self.arq] = self
            return self

        def __exit__(self, *_):
            _REDACOES_ATIVAS.pop(self.arq, None)
            if self.descartada:
                # Cobre o descarte que coincidir com a publicação pelo robô.
                self.arq.unlink(missing_ok=True)

    def alvo():
        vaga = N.tarefa_atual()
        try:
            with RT.trava_processo(m["numero"]), _SaidaMinuta(arq_minuta) as vigente:
                anterior = ler_minuta(mid)
                if not anterior:
                    painel.concluir("A minuta não foi encontrada.", "⚠️")
                    return
                antes = anterior.get("texto", "")
                try:
                    novo = _redigir_avulsa(anterior, painel)
                    if vigente.descartada:
                        painel.concluir("Minuta descartada.")
                        return
                    if vigente.mudou():
                        painel.concluir("A minuta mudou durante a redação. Abra a versão atual.", "⚠️")
                        return
                    texto = novo["texto"]
                    if not texto.strip() and not antes and anterior.get("escolher_tipo"):
                        alertas = novo.get("alertas")
                        if isinstance(alertas, list):
                            motivo = "; ".join(x.strip() for x in alertas[:2] if isinstance(x, str) and x.strip())
                            if motivo:
                                novo["status"] = "rascunho"
                                gravar_minuta(novo, vigente=vigente)
                                painel.concluir(f"A IA concluiu que não há resposta a redigir agora: {motivo}", "ℹ️")
                                return
                    if not texto.strip() or texto == antes or not isinstance(novo.get("versoes", []), list):
                        painel.concluir("Não consegui salvar a nova versão da minuta. Tente de novo.", "⚠️")
                        return
                    if antes:
                        novo.setdefault("versoes", []).append({"texto": antes, "em": datetime.now().isoformat(timespec="minutes")})
                    novo["status"] = "rascunho"
                    gravar_minuta(novo, vigente=vigente)
                except AN.EsperaIA as espera:
                    painel.concluir(str(espera), "⏳")
                    return
                except (OSError, ValueError) as erro:
                    painel.concluir("Minuta descartada." if vigente.descartada else str(erro), "⚠️")
                    return
            if vigente.descartada:
                painel.concluir("Minuta descartada.")
                return
            painel.concluir("Texto pronto. Confira abaixo.")
            (depois or mostrar_minuta)(mid)
            if novo.get("justificativas"):          # 2026-10-26.1: o material do analista já vai junto
                enviar_justificativas(mid)
        finally:
            _REDACOES_AGENDADAS.discard(arq_minuta)
            vaga.liberar()

    if not N.tarefa_atual().ocupar(titulo.lower(), painel):
        # 2026-12-05.11 (dono): fecha a barra que já foi enviada.
        if painel.msg:
            painel.concluir(N.msg_ocupado(), "⏳")
        return
    _REDACOES_AGENDADAS.add(arq_minuta)
    try:
        N.em_thread(alvo, _entregar_tarefa=True)
    except BaseException:
        _REDACOES_AGENDADAS.discard(arq_minuta)
        raise


ARQ_TIPOS_DOCUMENTO = N.BASE / "estado" / "_tipos_documento.json"   # lista oficial do SEI (sei_preparar.py tipos-doc)


@FP.pesado("redação de resposta", processo=lambda digitos, msg_id=None: digitos, admin=True)
def responder_automatico(digitos, msg_id=None):
    """✍️ Responder (só o administrador): a IA escolhe o documento que responde ao processo (um modelo da caixa ativa
    ou um tipo da lista oficial do SEI) e redige; sem nada a conferir, o robô já cria o rascunho no SEI e oferece
    assinar. Nada é assinado nem enviado sem você."""
    numero = N.modulo_resumo().formatar_numero(digitos)
    pasta = AN.pasta_do_processo(numero)
    if not pasta or not (pasta / "analise.json").exists():
        N.enviar("Este processo ainda não tem análise. Toque em 🧠 Analisar e, depois, em Responder.")
        return
    try:                                             # 2026-12-08.17 (dono): a triagem define o tipo de resposta
        resposta = json.loads((pasta / "analise.json").read_text(encoding="utf-8")).get("resposta")
    except (OSError, ValueError, AttributeError):
        resposta = None
    resposta = resposta if isinstance(resposta, dict) else {}
    definida = any(resposta.get(k) for k in ("modelo_id", "tipo_sei", "motivo"))
    if sei_unidades.ativa() == "GERAAM" and (resposta.get("modelo_id") == AN.MODELO_MEDICAO
                                             or (not definida and AN.e_medicao(pasta))):   # 2026-12-09 (dono): despacho de medição
        AN.responder_medicao(digitos, msg_id)
        return
    if resposta and responder_pela_analise(digitos, resposta, msg_id):
        return
    m = _escolher_resposta(digitos)
    _vincular_revisao(m, digitos)
    gravar_minuta(m)
    aviso = ("📝 <b>Responder</b>\nA IA escolhe o tipo de documento e redige. Se não houver nada a conferir, crio o "
             "rascunho no SEI e mostro para você revisar e assinar.")
    N.editar(msg_id, aviso) if msg_id else N.enviar(aviso, html=True)
    pedir_orientacao(m)                              # 2026-11-01.1: a instrução vem antes da redação


def _escolher_resposta(digitos):
    m = _base_minuta(digitos, "Resposta (a IA escolhe o tipo)", "redigir")
    m.update({"escolher_tipo": True, "automatica": True, "tipos_sei": str(ARQ_TIPOS_DOCUMENTO.resolve()),
              "modelos": [{"id": x.get("id"), "nome": x.get("nome"), "tipo_sei": x.get("tipo_sei"),
                           "arquivo": f"modelos/{x.get('arquivo')}"} for x in PN.ler_modelos()]})
    return m


def _resposta_definida(digitos, resposta):
    mod = next((x for x in PN.ler_modelos() if x.get("id") and x.get("id") == resposta.get("modelo_id")), None)
    tipo_sei = str(resposta.get("tipo_sei") or "").strip()
    if tipo_sei and not mod:                         # só tipo da lista oficial do SEI; fora dela, a IA escolhe
        try:
            lista = json.loads(ARQ_TIPOS_DOCUMENTO.read_text(encoding="utf-8")).get("tipos", [])
        except Exception:
            lista = []
        tipo_sei = next((t for t in lista if t.lower() == TIPO_SEI_CORRIGIDO.get(tipo_sei, tipo_sei).lower()), "")
        if not tipo_sei:
            return None
    if not mod and not tipo_sei:
        return None
    m = _base_minuta(digitos, mod["nome"] if mod else tipo_sei, "redigir")
    m.update({"automatica": True, "resposta_da_analise": {k: str(resposta.get(k) or "") for k in
                                                          ("modelo_id", "tipo_sei", "destinatario", "motivo")}})
    if resposta.get("destinatario"):
        m["destinatario"] = str(resposta["destinatario"])
    if mod:
        tipo = mod.get("tipo_sei") or "Despacho"
        m.update({"tipo_sei": TIPO_SEI_CORRIGIDO.get(tipo, tipo), "modelo": str(PN.PASTA_MODELOS / mod["arquivo"]),
                  "modelo_id": mod["id"], "numerada": modelo_numerado(mod)})
        if m["numerada"] or mod.get("nome_arvore"):
            m["nome_arvore"] = mod.get("nome_arvore") or "Técnica {numero}"
    else:
        m["tipo_sei"] = tipo_sei
    return m


def responder_pela_analise(digitos, resposta, msg_id=None):
    """2026-12-08.17 (dono): o documento vem do campo "resposta" da análise (modelo da unidade ou tipo do SEI); a IA
    só redige. Devolve False quando a análise não define nada utilizável (aí a IA escolhe, como antes)."""
    m = _resposta_definida(digitos, resposta)
    motivo = str(resposta.get("motivo") or "").strip()
    if not m:
        if resposta.get("modelo_id") or resposta.get("tipo_sei") or not motivo:
            return False                             # modelo fora da lista: a IA escolhe
        aviso = (f"📝 <b>Responder</b>\nA análise indica que a {sei_unidades.ativa()} não precisa produzir documento "
                 f"agora: {N.esc(motivo)}\nSe quiser mesmo assim, use 📝 Produzir documento no cartão.")
        N.editar(msg_id, aviso) if msg_id else N.enviar(aviso, html=True)
        return True
    _vincular_revisao(m, digitos)
    gravar_minuta(m)
    aviso = (f"📝 <b>Responder</b>\nA análise definiu: <b>{N.esc(m['tipo'])}</b>"
             + (f" para {N.esc(resposta['destinatario'])}" if resposta.get("destinatario") else "")
             + (f"\n{N.esc(motivo)}" if motivo else "")
             + "\nA IA redige; se não houver nada a conferir, crio o rascunho no SEI para você revisar e assinar.")
    N.editar(msg_id, aviso) if msg_id else N.enviar(aviso, html=True)
    pedir_orientacao(m)
    return True


def ajustar_minuta_automatica(m):
    """Depois do ✍️ Responder: aplica o modelo da caixa ativa que a IA escolheu (como gerar_peca) e confere se o tipo
    existe na lista oficial do SEI (m["tipo_ok"])."""
    mod = next((x for x in PN.ler_modelos() if x.get("id") == m.get("modelo_id")), None) if m.get("modelo_id") else None
    if mod:
        tipo_sei = mod.get("tipo_sei") or "Despacho"
        m.update({"tipo": mod.get("nome") or m.get("tipo"), "tipo_sei": TIPO_SEI_CORRIGIDO.get(tipo_sei, tipo_sei),
                  "modelo": str(PN.PASTA_MODELOS / mod["arquivo"]), "numerada": modelo_numerado(mod)})
        if m["numerada"] or mod.get("nome_arvore"):
            m["nome_arvore"] = mod.get("nome_arvore") or "Técnica {numero}"
    tipo = m.get("tipo_sei") or m.get("tipo") or ""
    tipo = TIPO_SEI_CORRIGIDO.get(tipo, tipo)
    try:
        lista = json.loads(ARQ_TIPOS_DOCUMENTO.read_text(encoding="utf-8")).get("tipos", [])
    except Exception:
        lista = []
    m["tipo_ok"] = False
    if isinstance(lista, list) and all(isinstance(t, str) for t in lista):
        exato = next((t for t in lista if t == tipo), None) or next((t for t in lista if t.lower() == tipo.lower()), None)
        m["tipo_ok"] = bool(exato)
        tipo = exato or tipo
    m["tipo_sei"] = tipo
    if not m.get("tipo") or m["tipo"].startswith("Resposta (o Claude"):
        m["tipo"] = tipo


def _nivel_automatico(m):
    """Só sugere público com indicação explícita da coleta deste processo."""
    try:
        pasta = AN.pasta_do_processo(m["numero"])
        reg = _evidencias_documentos(pasta) if pasta else {}
        if (not isinstance(reg.get("numero"), str) or so_digitos(reg["numero"]) != so_digitos(m["numero"])
                or reg.get("nao_visualizado") or reg.get("sigiloso") or reg.get("em_caixa") is False):
            return None
        if reg.get("acesso_restrito") or reg.get("restrito") is True:
            return "Restrito"
        if reg.get("restrito") is False:
            return "Público"
    except (OSError, TypeError, ValueError):
        pass
    return None


def _requer_revisao_tecnica(m):
    if m.get("modelo_id") not in ("at_aprovacao", "termo"):
        return False
    digitos = so_digitos(m["numero"])
    pasta = AN.pasta_do_processo(m["numero"])
    if not pasta:
        return True
    try:
        _, pend, _ = pendencias_da_analise(pasta, digitos)
    except (OSError, TypeError, ValueError):
        return True
    if not pend:
        return False
    r = ler_revisao(digitos)
    return (not _revisao_valida(pasta, digitos, r, concluida=True)
            or any(it["status"] == "mantida" for it in r["itens"]))


def responder_depois_de_redigir(mid):
    """Texto pronto: mostra para você e, sem pendência (itens a conferir, numeração própria, tipo fora da lista do SEI),
    cria o rascunho no SEI. Depois de criado, o robô oferece assinar (depois_de_criar)."""
    m = ler_minuta(mid)
    if not m:
        return
    if MI.vinculada(m) or m.get("criacao_incerta"):
        ja_criada_no_sei(m)
        return
    ajustar_minuta_automatica(m)
    nivel = _nivel_automatico(m)
    falta = []
    if not nivel or m.get("nivel_acesso") not in (None, "", nivel):
        falta.append("a escolha do nível de acesso após conferir a coleta")
    else:
        m["nivel_acesso"] = nivel
    if _requer_revisao_tecnica(m):
        falta.append("a revisão das pendências em uma análise atual")
    gravar_minuta(m)
    mostrar_minuta(mid)
    if marcas_conferir(m.get("texto")):
        falta.append("os itens marcados para conferir (🔎 Conferir)")
    if m.get("numerada") and not m.get("numero_peca"):
        falta.append(f"o número do documento na {sei_unidades.ativa()} (📝 Informar o número)")
    if not m.get("tipo_ok"):
        falta.append(f"o tipo \"{m.get('tipo_sei')}\", que não está na lista do SEI (em 📝 Revisar o texto, peça outro tipo)")
    ressalvas = ""
    if m.get("automatica") and m.get("modelo_id") == MODELOS_DESPACHO_SAIDA["at_correcoes"] and MI.so_ressalvas(m):
        # 2026-12-29.7 (dono): no despacho da reprovação a ressalva avisa, não segura; o texto é o modelo fixo.
        ressalvas = "\n\n⚠️ <b>Há ressalvas no cartão acima. Confira antes de assinar.</b>"
    elif not MI.conforme(m):
        falta.append("a avaliação da normativa da SEINFRA para esta versão (📝 Revisar o texto)")
    peca = m.get("numero_sei_peca")
    if peca and not re.search(rf"(?<!\d){re.escape(peca)}(?!\d)", str(m.get("texto"))):
        falta.append(f"o número SEI da peça encaminhada ({peca}), que não está no texto")
    if falta:
        N.enviar("ℹ️ Não criei sozinho porque vale conferir: " + "; ".join(falta) + ". Se preferir revisar no SEI, toque em 📤 Criar no SEI.")
        return
    MI.aprovar(m)
    token = MI.preparar_confirmacao(m, N.chat_atual())
    gravar_minuta(m)
    N.enviar(f"📤 Criando o rascunho de <b>{m.get('tipo_sei')}</b> no SEI (nível de acesso: {m['nivel_acesso']}). Ele fica "
           "pronto para você revisar e assinar: nada é assinado nem enviado sem a sua confirmação." + ressalvas, html=True)
    N.em_thread(RT.depois_da_tarefa, preparar_no_sei, "criar", mid.split("_")[0], mid, token)


CAMPOS_JUSTIFICATIVA = (("exigencia", "O que se pede"), ("onde", "Onde ver no processo"),
                         ("constatado", "O que o projeto apresenta"), ("norma", "Fundamento"),
                         ("calculo", "Cálculo"), ("argumento", "Como sustentar com o projetista"),
                         ("atende_se", "Para dar o item como atendido"))


def arquivo_justificativas(m):
    """2026-10-26.1: 📚 Justificativas da peça técnica, só para o analista (nunca vai ao SEI): por item, o que se
    pede, onde está no processo, a norma, o cálculo e como argumentar. PDF pelo Chromium; sem ele, o .html."""
    import html as _html
    esc = lambda t: _html.escape(str(t or ""), quote=False)
    itens = [j for j in m.get("justificativas") or [] if isinstance(j, dict)]
    if not itens:
        return None
    cartoes = []
    entrada = m.get("entrada")                       # 2026-11-13: desenho de apoio feito pelo robô a partir dos dados de cálculo
    if entrada is None:
        try:
            entrada = json.loads((AN.pasta_do_processo(m.get("numero")) / "calculos_entrada.json").read_text(encoding="utf-8"))
        except Exception:
            entrada = None
    for j in itens:
        if not isinstance(j.get("desenho"), dict) and entrada:
            try:
                import sei_desenho
                auto = sei_desenho.desenho_automatico(" ".join(str(j.get(k) or "") for k in
                                                               ("item", "titulo", "exigencia", "onde", "constatado", "calculo")), entrada)
                if auto:
                    j = {**j, "desenho": auto}
            except Exception as e:
                print(f"(desenho automático da justificativa {j.get('item')}: {e})")
        linhas = "".join(f"<dt>{rot}</dt><dd>{'<pre>' + esc(j[k]) + '</pre>' if k == 'calculo' else esc(j[k])}</dd>"
                         for k, rot in CAMPOS_JUSTIFICATIVA if str(j.get(k) or "").strip())
        desenho = ""                                 # 2026-11-12.11: perfil dos trechos, quando o item é de cotas
        if isinstance(j.get("desenho"), dict):
            try:
                import sei_desenho
                desenho = sei_desenho.figura(j["desenho"])
            except Exception as e:
                print(f"(desenho da justificativa {j.get('item')}: {e})")
        cartoes.append(f"<section><h2><span>{esc(j.get('item'))}</span> {esc(j.get('titulo'))}</h2><dl>{linhas}</dl>"
                       f"{desenho}</section>")
    fora = [str(x) for x in m.get("alertas") or [] if str(x).strip()]
    fora_html = ("<section class='alertas'><h2>Atenção / pontos deixados fora do documento</h2><ul>"
                 + "".join(f"<li>{esc(x)}</li>" for x in fora) + "</ul></section>") if fora else ""
    titulo = f"{m.get('tipo', '')}" + (f" nº {m['numero_peca']}" if m.get("numero_peca") else "")
    html = f"""<!doctype html><html lang="pt-br"><head><meta charset="utf-8"><title>Justificativas</title><style>
@page {{ size: A4; margin: 16mm 14mm; }}
body {{ font-family: "DejaVu Sans", sans-serif; font-size: 10.5pt; color: #1d2328; line-height: 1.45; }}
header {{ border-bottom: 2px solid #1f5f8b; margin-bottom: 14px; padding-bottom: 6px; }}
header h1 {{ font-size: 15pt; margin: 0; color: #1f5f8b; }} header p {{ margin: 2px 0; color: #555; font-size: 9.5pt; }}
section {{ border: 1px solid #cdd6dd; border-radius: 6px; padding: 8px 12px; margin: 0 0 10px; break-inside: avoid; }}
h2 {{ font-size: 11.5pt; margin: 0 0 6px; }} h2 span {{ background: #1f5f8b; color: #fff; border-radius: 4px; padding: 1px 6px; margin-right: 4px; }}
dl {{ margin: 0; display: grid; grid-template-columns: 48mm 1fr; gap: 3px 10px; }}
dt {{ font-weight: bold; color: #1f5f8b; }} dd {{ margin: 0; }}
pre {{ font-family: "DejaVu Sans Mono", monospace; font-size: 9pt; white-space: pre-wrap; margin: 0; background: #f3f6f8; padding: 4px 6px; border-radius: 4px; }}
.alertas {{ border-color: #d9a441; background: #fffaf0; }} .alertas h2 {{ color: #8a5a00; }}
figure.desenho {{ margin: 8px 0 0; break-inside: avoid; }} figure.desenho svg {{ display: block; width: 100%; height: auto; }}
figure.desenho figcaption {{ font-size: 8.5pt; color: #555; margin-top: 2px; }}
</style></head><body><header><h1>Justificativas para o analista</h1>
<p>{esc(titulo)} · processo {esc(m.get('numero'))}</p>
<p>Material de apoio interno: não vai ao SEI. Cada item mostra onde o problema está e como sustentá-lo diante do projetista.</p></header>
{''.join(cartoes)}{fora_html}</body></html>"""
    pasta = N.BASE / "envios"
    pasta.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=pasta, prefix=f"justificativas_{m['id']}_",
                                     suffix=".html", delete=False) as saida:
        saida.write(html)
        arq_html = Path(saida.name)
    return html_para_pdf(arq_html)


def html_para_pdf(arq_html):
    """PDF de uma página HTML pelo Chromium sem janela; sem ele (ou se falhar), devolve o próprio .html."""
    arq_pdf = arq_html.with_suffix(".pdf")
    navegador = shutil.which("chromium") or shutil.which("chromium-browser")
    if navegador:
        try:
            arq_pdf.unlink(missing_ok=True)
            with tempfile.TemporaryDirectory(prefix="sei-chromium-pdf-") as perfil:
                subprocess.run([navegador, "--headless", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer",
                                f"--user-data-dir={perfil}", f"--print-to-pdf={arq_pdf.resolve()}",
                                arq_html.resolve().as_uri()], capture_output=True, timeout=120)
            if arq_pdf.exists() and arq_pdf.stat().st_size > 0:
                return arq_pdf
        except Exception as e:
            print(f"(PDF de {arq_html.name}: {e})")
    return arq_html


def enviar_justificativas(mid):
    m = CM.justificativas_da_analise(mid[1:]) if re.fullmatch(r"a\d{10,}", mid) else ler_minuta(mid)
    arq = arquivo_justificativas(m) if m else None
    if arq:
        try:
            N.enviar_arquivo(arq, f"⚖️ Justificativas · {m.get('tipo', '')} · {m['numero']} (só para o analista)")
        finally:
            arq.with_suffix(".html").unlink(missing_ok=True)
            arq.with_suffix(".pdf").unlink(missing_ok=True)
    else:
        N.enviar("ℹ️ Esta minuta não tem justificativas: elas acompanham só as análises técnicas mais recentes. "
               "Para tê-las nesta, toque em 📝 Revisar o texto e peça para refazer.")


SITUACAO_CONFORMIDADE = {"conforme": "✅", "com ressalvas": "⚠️", "não conforme": "❌", "nao conforme": "❌"}


def linhas_conformidade(m):
    """🏛️ Conformidade com a normativa da SEINFRA (gravada pelo Claude em "conformidade_seinfra" a cada redação ou
    revisão): situação geral e os itens que não estão conformes."""
    import html as _html
    esc_ = lambda t: _html.escape(str(t or ""), quote=False)
    c = MI.parecer(m)
    if not m.get("texto"):
        return []
    if not isinstance(c, dict) or not c.get("situacao"):
        return ["", "❔ <b>Normativa da SEINFRA</b>: não conferida nesta versão. Para conferir, toque em 📝 Revisar o texto."]
    sit = str(c["situacao"]).strip().lower()
    if sit == "conforme" and not MI.conforme(m):
        sit = "avaliação incompleta"
    linhas = ["", f"{SITUACAO_CONFORMIDADE.get(sit, '❔')} <b>Normativa da SEINFRA</b>: <b>{esc_(sit)}</b>"
              + (f"\n<i>{esc_(str(c.get('resumo'))[:300])}</i>" if c.get("resumo") else "")]
    itens = [i for i in c["itens"] if isinstance(i, dict)] if isinstance(c.get("itens"), list) else []
    ruins = [i for i in itens if not str(i.get("criterio") or "").strip()
             or str(i.get("situacao", "")).strip().lower() not in ("conforme", "ok")]
    ok = len(itens) - len(ruins)
    if ok:
        linhas.append(f"✅ {N.plural(ok, 'critério')} {'conforme' if ok == 1 else 'conformes'}")
    for i in ruins[:6]:
        linhas.append(f"{SITUACAO_CONFORMIDADE.get(str(i.get('situacao')).lower(), '⚠️')} {esc_(i.get('criterio'))}"
                      + (f": {esc_(str(i.get('observacao'))[:180])}" if i.get("observacao") else ""))
    return linhas


CABECALHO_REVISAO = "Pendências revisadas pelo servidor (não exigir de novo):\n"


def _evidencias_documentos(pasta):
    arq = pasta / "dados.json"
    if not arq.is_file():
        return {}
    dados = json.loads(arq.read_text(encoding="utf-8"))
    if not isinstance(dados, dict):
        raise ValueError("Os dados da coleta são inválidos.")
    return dados


def _versao_evidencias(pasta):
    if not pasta:
        return ""
    reg = _evidencias_documentos(pasta)
    arquivos = {}
    for nome, arq in ARQ.arquivos(pasta).items():
        with arq.open("rb") as fonte:
            arquivos["arquivos_servidor/" + nome] = hashlib.file_digest(fonte, "sha256").hexdigest()
    for nome in ("analise.json", "analise_anterior.json", "correcao.json", "revisao_pendencias.json"):
        arq = pasta / nome
        if arq.is_symlink():
            raise ValueError("Arquivo de revisão fora do recorte do processo.")
        if arq.is_file():
            arquivos[nome] = hashlib.sha256(arq.read_bytes()).hexdigest()
    acesso = {k: reg.get(k) for k in ("restrito", "acesso_restrito", "sigiloso", "nao_visualizado")}
    return MI.resumo([sei_unidades.ativa(), reg.get("numero"), reg.get("documentos"), acesso, arquivos])


def _conferir_evidencias(m):
    if m.get("versao_evidencias") and _versao_evidencias(AN.pasta_do_processo(m["numero"])) != m["versao_evidencias"]:
        raise ValueError("Os documentos, a análise ou as correções mudaram. Revise a minuta antes de criar.")


def _entradas_redacao(numero, pasta, entradas, insumo):
    """Só entrega à IA a revisão concluída para esta evidência. Mantém correções avulsas."""
    entradas = [e for e in entradas if str(e[1]) not in ("processo/revisao_pendencias.json", "processo/correcao.json")]
    versao = _versao_evidencias(pasta)
    if not pasta:
        return entradas, versao, {}
    digitos = so_digitos(numero)
    revisao = ler_revisao(digitos)
    atuais = {}
    if revisao and _revisao_valida(pasta, digitos, revisao, concluida=True):
        insumo["revisao_pendencias"] = "processo/revisao_pendencias.json"
        atuais[insumo["revisao_pendencias"]] = revisao
    arq = pasta / "correcao.json"
    if arq.is_file():
        correcoes = json.loads(arq.read_text(encoding="utf-8"))
        if not isinstance(correcoes, list) or not all(isinstance(x, dict) for x in correcoes):
            raise ValueError("Não consegui conferir as correções do servidor.")
        diretas = [x for x in correcoes if not str(x.get("texto") or "").startswith(CABECALHO_REVISAO)]
        if diretas:
            atuais["processo/correcao.json"] = diretas
    return entradas, versao, atuais


def _redigir_avulsa(anterior, painel, *, interativo=True, caso=None):
    numero = anterior["numero"]
    pasta = AN.pasta_do_processo(numero)
    entradas = AN.entradas_processo_avulso(numero, pasta)
    modelos = PN.PASTA_MODELOS
    unidade = sei_unidades.ativa().lower()
    entradas += [(p, Path("modelos") / p.name, modelos) for p in modelos.glob("*")
                 if not p.is_symlink() and (p.is_file() or p.name in ("exemplos", unidade))]
    insumo = dict(anterior)
    for campo in ("confirmacao_criar", "versao_aprovada", "versao_conformidade", "conformidade_seinfra",
                  "html", "revisao_pendencias", "versao_evidencias", "conferencia_guardada"):
        insumo.pop(campo, None)

    def _modelo_relativo(valor):
        caminho = Path(valor)
        if caminho.is_absolute():
            raiz_modelos = modelos if caminho.is_relative_to(modelos) else modelos.resolve()
            caminho = caminho.relative_to(raiz_modelos)
        elif caminho.parts and caminho.parts[0] == "modelos":
            caminho = caminho.relative_to("modelos")
        if ".." in caminho.parts or (len(caminho.parts) > 1 and caminho.parts[0] not in (unidade, "exemplos")):
            raise ValueError("Modelo fora do recorte da unidade.")
        return str(Path("modelos") / caminho)

    modelo = anterior.get("modelo")
    if modelo and re.fullmatch(r"(?:claude-)?(?:opus|sonnet|haiku|fable)[\w.-]*", modelo):
        # Minutas antigas reutilizavam "modelo" para o nome da IA depois da primeira redação.
        cadastro = next((m for m in PN.ler_modelos() if m["id"] == anterior.get("modelo_id")), None)
        modelo = cadastro["arquivo"] if cadastro else None
        insumo.pop("modelo", None)
    if modelo:
        insumo["modelo"] = _modelo_relativo(modelo)
    if isinstance(insumo.get("modelos"), list):
        insumo["modelos"] = [
            ({**m, "arquivo": _modelo_relativo(m["arquivo"])} if isinstance(m, dict) and m.get("arquivo") else m)
            for m in insumo["modelos"]
        ]
    entradas, versao_evidencias, revisoes = _entradas_redacao(numero, pasta, entradas, insumo)
    if anterior.get("tipos_sei"):
        entradas.append((ARQ_TIPOS_DOCUMENTO, "tipos_sei.json"))
        insumo["tipos_sei"] = "tipos_sei.json"
    if anterior.get("novo"):
        arq_novo = Path(anterior["novo"])
        if arq_novo != PN.caminho_novo(arq_novo.parent.name):
            raise ValueError("Pedido de inclusão fora do recorte.")
        novo = PN.ler_novo(arq_novo.parent.name)
        if (not novo or novo.get("unidade", sei_unidades.ativa()) != sei_unidades.ativa()
                or so_digitos(novo.get("numero") or "") != so_digitos(numero)):
            raise ValueError("Pedido de inclusão de outro processo ou unidade.")
        insumo["novo"] = "novo.json"
        insumo_novo = {k: novo[k] for k in ("resumo", "classificacao", "anexos_sei") if k in novo}
    else:
        insumo_novo = None
    insumos = {"minuta.json": insumo, **revisoes}
    if insumo_novo is not None:
        insumos["novo.json"] = insumo_novo

    orientacao = "Em resultado.json devolva somente o texto e os campos de redação do item 4."
    if any(str(e[1]) == "processo/arquivos_servidor" for e in entradas):
        orientacao += (" Consulte processo/arquivos_servidor/ como subsídio interno fora dos autos. "
                       "Não cite caminhos internos em minuta para fora da SEINFRA.")
    if revisoes:
        orientacao += " Leia as correções do servidor e a revisão vigente fornecidas em " + ", ".join(revisoes) + "."
    if anterior.get("escolher_tipo"):
        orientacao += " Inclua também tipo, tipo_sei e modelo_id, conforme a escolha do item 1."
    orientacao += LI.para_redigir()
    if caso is not None:
        insumos["caso.json"] = {k: v for k, v in caso.items() if k != "analise"}
        orientacao += (" Leia a história e eventuais apontamentos em caso.json. Confira nos documentos do processo o que citar. "
                       "Escreva de forma simples e sucinta, em até 200 palavras, salvo se os itens perguntados exigirem mais. "
                       "Responda todos os itens e só o que foi perguntado.")
    with AN.admitir_ia("redacao", interativo=interativo, pasta=pasta, item=numero) as d:
        instr = AN.instrucao_de("redigir-documento.md", f"{numero} minuta.json", pasta, recorte=True, decisao_piloto=d)
        arquivos = AN.executar_arquivos_avulsos(numero, instr, "redacao", entradas, ("resultado.json",),
                                               painel=painel, insumos_json=insumos, orientacao_saida=orientacao,
                                               **AN.opcoes_ia_avulsa(d))
        dados = json.loads(arquivos["resultado.json"])
        campos = {"texto": str, "html": str, "assunto": str, "destinatario": str, "fundamentacao": (str, list),
                  "sugestoes": list, "alertas": list, "conferir": list, "atendimento_anteriores": list,
                  "conformidade_seinfra": dict, "justificativas": list}
        if anterior.get("escolher_tipo"):
            campos.update(tipo=str, tipo_sei=str, modelo_id=str)
        if not isinstance(dados, dict) or not isinstance(dados.get("texto"), str):
            raise ValueError("A tarefa terminou sem gravar uma minuta válida.")
        dados = {k: v for k, v in dados.items() if k == "texto" or k not in campos or v is not None}
        if (any(not isinstance(dados[k], tipo) for k, tipo in campos.items() if k in dados)
                or any(not all(isinstance(i, str) for i in dados.get(k, []))
                       for k in ("sugestoes", "alertas", "conferir"))
                or any(not all(isinstance(i, dict) for i in dados.get(k, []))
                       for k in ("atendimento_anteriores", "justificativas"))):
            raise ValueError("A tarefa terminou sem gravar uma minuta válida.")
        escolhido = None
        if anterior.get("escolher_tipo") and dados.get("modelo_id"):
            escolhido = next((m for m in insumo.get("modelos", []) if m.get("id") == dados["modelo_id"]), None)
            if not escolhido:
                raise ValueError("A tarefa escolheu um modelo fora da lista da unidade.")
        meta = AN.metadados_ia_avulsa()
        if _versao_evidencias(pasta) != versao_evidencias:
            raise ValueError("Os documentos ou a revisão mudaram durante a redação. Confira a versão atual.")
        resultado = {k: v for k, v in anterior.items() if k not in (
            "html", "conferencia_guardada", "conformidade_seinfra", "versao_conformidade", "versao_aprovada",
            "confirmacao_criar", "revisao_pendencias", "alertas", "conferir", "sugestoes", "justificativas")}
        resultado.update({k: dados[k] for k in campos if k in dados}, **meta)
        if "revisao_pendencias" in insumo:
            resultado["revisao_pendencias"] = str(pasta / "revisao_pendencias.json")
        resultado["versao_evidencias"] = versao_evidencias
        if not MI.html_compativel(resultado["texto"], resultado.get("html")):
            resultado.pop("html", None)
            if resultado["texto"].strip():       # sem texto, o alerta diria à fila que a IA deu um motivo para não responder
                resultado.setdefault("alertas", []).append("A formatação divergiu do texto. Confira a versão em texto.")
            resultado.pop("conformidade_seinfra", None)
        if anterior.get("automatica"):
            ajustar_minuta_automatica(resultado)
        MI.avaliar(resultado)
        if anterior.get("escolher_tipo") and dados["texto"].strip():
            resultado.pop("escolher_tipo", None)
            if escolhido and escolhido.get("arquivo"):
                resultado["modelo"] = escolhido["arquivo"]
        if dados["texto"].strip():
            AN.marcar_ia_ok(d)
    return resultado



def mostrar_minuta(mid, msg_id=None):
    import html as _html
    m = ler_minuta(mid)
    if not m:
        N.enviar("❌ Não encontrei esta minuta: ela pode ter sido descartada. Veja as minutas recentes em /minutas.")
        return
    esc = lambda t: _html.escape(str(t or ""), quote=False)
    linhas = [f"📝 <b>{esc(m['tipo'])}</b>" + (f" nº {esc(m['numero_peca'])}" if m.get("numero_peca") else
                                             " nº XX/202X" if m.get("numerada") else "")
              + f"\n\n{N.identificacao_processo(m['numero'])}\n",
              f"{STATUS_MINUTA.get(m['status'], m['status'])}"
              + (f"\n📨 Para <b>{esc(m['destinatario'])}</b>" if m.get("destinatario") else ""),
              f"💬 Assunto: <i>{esc(m['assunto'])}</i>" if m.get("assunto") else ""]
    if rotulo := AN.rotulo_ia_avulsa(m):
        linhas.append(f"🤖 {esc(rotulo)}")
    if "conferencia_guardada" in m:
        linhas.append(MG.linha_conferencia(m))
    cabecalho = "\n".join(x for x in linhas if x)
    texto = m.get("texto") or ""
    limite = 2600                                   # o texto inteiro vai no ⬇️ Baixar .txt
    if m.get("pedido_usuario"):
        linhas.append(f"Sua instrução: <i>{esc(str(m['pedido_usuario'])[:200])}</i>")
    linhas += linhas_conformidade(m)                # 2026-11-01.1: antes do texto, a conferência com a normativa
    linhas += ["", "📎 <b>Texto</b> <i>(toque para abrir)</i>",
               f"<blockquote expandable>{re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', esc(texto[:limite]))}{'… (continua no arquivo .txt)' if len(texto) > limite else ''}</blockquote>"]
    marcas = marcas_conferir(texto)
    m["conferir"] = marcas                          # a lista acompanha as marcas que ainda estão no texto
    for rot, chave, icone in (("Sugestões da revisão", "sugestoes", "ℹ️"), ("Atenção antes de assinar", "alertas", "⚠️"),
                              ("Conferir com você antes de ir ao SEI", "conferir", "🔎")):
        itens = [str(x) for x in (m.get(chave) or []) if str(x).strip()]
        if itens:
            linhas.append(f"{icone} <b>{rot}</b>\n" + "\n".join(f"• {esc(x[:200])}" for x in itens[:8]))
    try:                                            # 🔁 o que a análise anterior pediu e foi atendido
        ant = N.modulo_resumo().linhas_atendimento(m, maximo=6)
        if ant:
            linhas.append(ant)
    except Exception as e:
        print(f"(pedidos anteriores na minuta: {e})")
    if m.get("fundamentacao"):
        linhas.append(f"⚖️ <i>{esc(str(m['fundamentacao'])[:300])}</i>")
    t = "\n".join(x for x in linhas if x)
    if len(t) > (3500 if m.get("criacao_incerta") else 3800):
        t = cabecalho
        if len(t) > 3200:
            t = f"📝 {N.identificacao_processo(m['numero'])}"
            if "conferencia_guardada" in m:
                t += "\n" + MG.linha_conferencia(m)
        trecho = texto[:1200]
        while trecho and len(t) + len(esc(trecho)) > 3400:
            trecho = trecho[:len(trecho) // 2]
        t += f"\n<blockquote expandable>{esc(trecho)}…</blockquote>\n<i>Texto completo em 📎 Baixar.</i>"
    teclado = []
    ref = f"{mid}:{MI.referencia(m)}"
    if m.get("criacao_incerta"):
        t = "⚠️ " + MI.INCERTA + "\n\n" + t
    elif m["modo"] == "revisar" and m.get("texto_usuario") and m["status"] == "rascunho":
        teclado.append([N.b("✅ Usar revisado", f"ma:{ref}"), N.b("✅ Manter o meu", f"mu:{ref}")])
    elif m["status"] != "no_sei":                   # 23/12/2026 (dono): sem etapa de aprovar; criar é um passo só
        teclado.append([N.b("📤 Criar no SEI", f"ms:{ref}"), N.b("✏️ Revisar", f"mj:{mid}")])
        if marcas:
            teclado.append([N.b(f"🔎 Conferir ({len(marcas)})", f"mc:{mid}")])
    if m.get("numerada"):
        linha_num = [N.b(f"🔢 Nº {m['numero_peca']}" if m.get("numero_peca") else "🔢 Informar nº", f"pnx:{mid}")]
        if m["status"] == "no_sei" and not m.get("nome_gravado"):
            linha_num.append(N.b("🏷️ Nome árvore", f"pnm:{mid}:{MI.referencia(m)}"))
        teclado.append(linha_num)
    if m["status"] == "no_sei" and not marcas and m.get("justificativas"):
        teclado.append([N.b("✏️ Revisar", f"mj:{mid}"), N.b("⚖️ Justificativas", f"mf:{mid}")])
    if m["status"] == "no_sei" and not marcas and not m.get("justificativas"):
        teclado.append([N.b("✏️ Revisar", f"mj:{mid}"), N.b("📎 Baixar", f"mt:{mid}")])
    else:
        linha_acoes = [N.b("📎 Baixar", f"mt:{mid}")]
        if m.get("justificativas") and not (m["status"] == "no_sei" and not marcas):
            linha_acoes.append(N.b("⚖️ Justificativas", f"mf:{mid}"))
        teclado.append(linha_acoes)
    if m.get("criacao_incerta"):
        teclado = [[N.b("📎 Baixar", f"mt:{mid}")]]
    elif not MI.vinculada(m):
        teclado.append([N.b("✖️ Descartar", f"mx:{mid}")])
    else:
        teclado = [[b for b in linha if not b["callback_data"].startswith(("ma:", "ms:", "mu:"))]
                   for linha in teclado]
    teclado.append([N.b("🗂️ Cartão", f"pc:{mid.split('_')[0]}"), N.b("🏠 Início", "aj:inicio")])
    nivel = US.nivel_de(N.chat_atual())
    teclado = [[x for x in l if US.permitido(nivel, botao=x["callback_data"])] for l in teclado]
    botoes = {"inline_keyboard": [l for l in teclado if l]}
    if msg_id:
        N.editar(msg_id, t, botoes=botoes)
    else:
        N.enviar(t, html=True, botoes=botoes)


def destinos_sugeridos(digitos):
    """Unidades citadas na sugestão de resposta e por onde o processo passou."""
    pasta = AN.pasta_do_processo(digitos)
    if not pasta:
        return []
    try:
        a = json.loads((pasta / "analise.json").read_text(encoding="utf-8")) if (pasta / "analise.json").exists() else {}
        reg = json.loads((pasta / "dados.json").read_text(encoding="utf-8"))
    except Exception:
        return []
    texto = " ".join(str(a.get(k, "")) for k in ("provavel_resposta", "competencia"))
    citadas = re.findall(r"\b(?:SEINFRA/)?(GER[A-Z]{2,5}|DIR[A-Z]{2,6}|SUP[A-Z]{2,6}|SECGER|GAB)\b", texto)
    passou = [x.get("unidade", "").split("/")[-1] for x in reg.get("andamentos", [])]
    vistos, saida = set(), []
    for u in citadas + [reg.get("remetente_unidade", "").split("/")[-1]] + passou:
        if u and u != sei_unidades.ativa() and u not in vistos:   # era "GEREST" fixo (agy r3 A15)
            vistos.add(u)
            saida.append(u)
    return saida[:6]


def ja_criada_no_sei(m):
    """A minuta já virou documento no SEI? Avisa e devolve True: criar de novo deixaria dois rascunhos no processo."""
    if m and m.get("criacao_incerta"):
        N.enviar("⚠️ " + MI.INCERTA)
        return True
    if not m or not MI.vinculada(m):
        return False
    N.enviar("📤 Este documento já foi criado no SEI"
           + (f" ({N.esc(m.get('documento_sei'))})" if m.get("documento_sei") else "")
           + ". Para mudar o texto, toque em 📝 Revisar o texto. Para outro documento, redija uma minuta nova.", html=True)
    return True


def resultado_do_preparar(codigo, ultimas, acao):
    """Lê o envios/_preparar.json desta execução. Com o navegador ocupado (código 6) o sei_preparar sai antes de
    apagar o arquivo: o que está lá é de outra execução e não pode ser mostrado como resultado deste pedido."""
    if codigo == 6:
        return {"ok": False, "mensagem": N.MSG_NAVEGADOR_OCUPADO + " Peça de novo em alguns minutos."}
    try:
        r = json.loads((sei_unidades.raiz() / "envios" / "_preparar.json").read_text(encoding="utf-8"))
    except Exception:
        return {"ok": False, "mensagem": "\n".join(ultimas[-4:])}
    if not isinstance(r, dict) or r.get("acao") != acao or (codigo != 0 and r.get("ok")):
        return {"ok": False, "mensagem": "\n".join(ultimas[-4:]) or "A tarefa no SEI não terminou."}
    return r


@FP.pesado("preparação no SEI", processo=lambda acao, digitos, alvo, token=None: digitos, admin=True)
def preparar_no_sei(acao, digitos, alvo, token=None):
    """Roda o sei_preparar.py (cria rascunho ou prepara envio) com barra. Só o administrador."""
    if acao == "enviar" and SC.modo_chrome() == "oculto":
        # a tela de envio fica para você clicar em Enviar: o Chrome precisa estar visível
        N.enviar("ℹ️ Para você conferir e clicar em Enviar, vou deixar o navegador do SEI visível antes de preparar.")

        def mostrar_e_preparar():
            SC.trocar_modo_chrome("visivel")
            if SC.modo_chrome() == "visivel":
                preparar_no_sei(acao, digitos, alvo)
        N.em_thread(mostrar_e_preparar)
        return
    numero = N.modulo_resumo().formatar_numero(digitos)
    if acao in ("criar", "nome"):
        m = ler_minuta(alvo)
        if not m:
            return N.enviar("⚠️ Essa minuta não está mais disponível.")
    if acao == "criar":
        if ja_criada_no_sei(m):                  # qualquer caminho (ms, mk, mv): um documento só por minuta
            return
        try:
            MI.conferir(m, numero, token, N.chat_atual())
            _conferir_evidencias(m)
        except (OSError, ValueError) as erro:
            return N.enviar("⚠️ " + str(erro))
        temporaria = tempfile.TemporaryDirectory(prefix="jasei-criacao-")
        retorno = Path(temporaria.name) / "resultado.json"
        titulo = f"Criando {m['tipo']} no SEI"
        args, passos = ["criar", numero, str(caminho_minuta(alvo)), str(retorno)], 8
        if nome_arvore_da_minuta(m):
            passos += 6
    elif acao == "nome":
        if (token != MI.referencia(m) or not nome_arvore_da_minuta(m)
                or not US.permitido(US.nivel_de(N.chat_atual()), botao="pnm:")):
            return N.enviar(MI.EXPIRADA)
        ref = str(m.get("numero_sei") or "")
        if not re.fullmatch(r"[0-9]{6,}", ref):
            return N.enviar("⚠️ Não consegui identificar o documento pelo número SEI. Confira a árvore.")
        nome = nome_arvore_da_minuta(m)
        titulo, args, passos = f"Nome na árvore: {nome}", ["nome", numero, ref, nome], 6
    else:
        titulo, args, passos = f"Preparando envio para {alvo}", ["enviar", numero, alvo], 4
    painel = N.Painel(titulo, "📤")
    feitos = {"n": 0}

    def ao_ler(linha):
        if linha.startswith("ETAPA:"):
            feitos["n"] += 1
            painel.atualizar(min(feitos["n"] / passos, 0.95), etapa=linha[6:].strip())

    def fim(codigo, ultimas):
        if acao == "criar":
            try:
                r = json.loads(retorno.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                r = {}
            finally:
                temporaria.cleanup()
            atual = ler_minuta(alvo) or {}
            if atual.get("criacao_incerta"):
                return painel.concluir(MI.INCERTA, "⚠️")
            if (codigo or not isinstance(r, dict) or r.get("acao") != "criar" or not r.get("ok")
                    or not atual.get("numero_sei") or r.get("numero_sei") != atual["numero_sei"]):
                aviso = (N.MSG_NAVEGADOR_OCUPADO if codigo == 6 else r.get("mensagem")
                         if isinstance(r, dict) and not r.get("ok") else "")
                return painel.concluir(aviso or "Não confirmei o resultado da criação. Confira a árvore no SEI.", "⚠️")
        else:
            r = resultado_do_preparar(codigo, ultimas, acao)
        if r.get("ok"):
            if acao in ("criar", "nome"):
                m = ler_minuta(alvo)
                if not m:
                    painel.concluir("A operação no SEI terminou, mas a minuta foi descartada.", "⚠️")
                    return
            if acao == "criar":
                m["status"], m["documento_sei"] = "no_sei", r.get("documento", "")
                m["numero_sei"], m["nome_gravado"] = r.get("numero_sei", ""), bool(r.get("nome_gravado"))
                gravar_minuta(m)
                N.em_thread(RT.depois_da_tarefa, SC.depois_de_criar, digitos, alvo)
            elif acao == "nome":
                if token != MI.referencia(m):
                    return painel.concluir("O nome foi gravado, mas a minuta mudou. Confira a árvore no SEI.", "⚠️")
                m["nome_gravado"] = True
                gravar_minuta(m)
            painel.concluir(r.get("mensagem", "Concluído.") + ("\n🔄 A seguir, atualizo o processo e ofereço baixar, assinar e "
                                                           "analisar o documento. <b>O envio continua com você.</b>" if acao == "criar"
                                                           else "\n✍️ <b>Assinar e enviar continuam com você, no SEI.</b>")
                            + ("\nℹ️ O navegador do SEI está oculto, mas o rascunho já está salvo no SEI. Abra-o no seu "
                               "navegador ou assine por aqui (✍️ no cartão do documento)."
                               if SC.modo_chrome() == "oculto" and acao == "criar" else ""))
        else:
            painel.concluir((r.get("mensagem") or "A tarefa não terminou.") + (
                CM.detalhe_erro("Imagem de diagnóstico salva em diagnostico/") if r.get("diagnostico") else ""), "⚠️")
            SC.avisar_erro_admin(codigo, [r.get("mensagem", "")] + ultimas)

    def iniciar():
        painel.atualizar(0.0, etapa="Abrindo o navegador do SEI…",
                         detalhe="nada é assinado nem enviado sem a sua confirmação", forcar=True)
        extra = {"entrada": json.dumps({"token": token, "chat": N.chat_atual()})} if acao == "criar" else {}
        if not N.rodar_em_segundo_plano(titulo.lower(), [N.PY, "sei_preparar.py", *args], fim,
                                        ao_ler=ao_ler, painel=painel, **extra) and acao == "criar":
            temporaria.cleanup()

    if acao == "criar" and m.get("modo") == "medicao":
        # 2026-12-09 (dono): o "Sim, criar" pode ser antigo; valide até a tarefa assumir a vaga.
        with RT.trava_processo(numero):
            if AN._medicao_para_minuta(numero, digitos, alvo) is None:
                return N.enviar("⚠️ Abra a conferência mais recente para criar a minuta.")
            iniciar()
        return
    iniciar()


RE_CONFERIR = re.compile(r"\[\s*CONFERIR[^\]]*\]", re.I)

def marcas_conferir(texto):
    return [x.group(0) for x in RE_CONFERIR.finditer(texto or "")]


def paragrafo_da_marca(texto):
    """O parágrafo onde está a primeira marca [CONFERIR] (para o servidor ver o contexto)."""
    achou = RE_CONFERIR.search(texto or "")
    if not achou:
        return ""
    ini = texto.rfind("\n", 0, achou.start()) + 1
    fim = texto.find("\n", achou.end())
    return texto[ini:fim if fim >= 0 else len(texto)].strip()


def resolver_marca(texto, como, valor=""):
    """Resolve a PRIMEIRA marca: 'trocar' por um texto, 'marca' (tira só a marca) ou 'frase' (tira a frase)."""
    achou = RE_CONFERIR.search(texto)
    if not achou:
        return texto
    if como == "trocar":
        return texto[:achou.start()] + valor.strip() + texto[achou.end():]
    ini = texto.rfind("\n", 0, achou.start()) + 1
    fim = texto.find("\n", achou.end())
    fim = len(texto) if fim < 0 else fim
    par = texto[ini:fim]
    pos = achou.start() - ini
    if como == "frase":
        frases = re.split(r"(?<=[.;!?])\s+", par)
        acc, novas = 0, []
        for f in frases:
            if not (acc <= pos < acc + len(f) + 1):
                novas.append(f)
            acc += len(f) + 1
        novo = " ".join(novas).strip()
    else:
        novo = (par[:pos] + par[pos + len(achou.group(0)):])
        novo = re.sub(r"\s+([,.;:)])", r"\1", re.sub(r"[ \t]{2,}", " ", novo)).strip()
        novo = re.sub(r"^[,;:]\s*", "", novo)
    if not novo or re.fullmatch(r"[\W_]*", novo):
        return (texto[:ini] + texto[fim + 1:]) if fim < len(texto) else texto[:max(ini - 1, 0)]
    return texto[:ini] + novo + texto[fim:]


def mostrar_conferencia(mid, msg_id=None):
    """Mostra a próxima marca [CONFERIR] do texto: o servidor escreve o que fica no lugar ou tira."""
    import html as _html
    m = ler_minuta(mid)
    if not m:
        N.enviar("❌ Não encontrei esta minuta: ela pode ter sido descartada. Veja as minutas recentes em /minutas.")
        return
    marcas = marcas_conferir(m.get("texto"))
    if not marcas:
        N.ESPERAS.pop(N.chat_atual(), None)
        m["conferir"], m["conferido_em"] = [], datetime.now().isoformat(timespec="minutes")
        gravar_minuta(m)
        if msg_id:
            N.editar(msg_id, "✅ <b>Tudo conferido.</b> O texto não tem mais nenhum [CONFERIR].")
        mostrar_minuta(mid)
        return
    esc = lambda t: _html.escape(str(t or ""), quote=False)
    par = paragrafo_da_marca(m["texto"])
    marca = marcas[0]
    trecho = esc(par[:900]).replace(esc(marca), f"<b><u>{esc(marca)}</u></b>", 1)
    n = len(marcas)
    falta = "falta 1 item" if n == 1 else f"faltam {n} itens"
    t = (f"🔎 <b>Conferir: {falta}</b>\n📝 {esc(m['tipo'])}\n\n{N.identificacao_processo(m['numero'])}\n\n"
         f"<blockquote>{trecho}</blockquote>\n"
         "📝 <b>Escreva o texto que fica no lugar da marca</b> (ex.: o número da licença) "
         "ou escolha uma opção abaixo. O documento só vai ao SEI depois de conferidas todas as marcas.")
    ref = f"{mid}:{MI.referencia(m)}"
    botoes = {"inline_keyboard": [[N.b("✖️ Tirar a marca", f"mcx:{ref}"), N.b("✏️ Pedir ajuste", f"mj:{mid}")],
                                  [N.b("✖️ Tirar a frase", f"mcf:{ref}")],
                                  [N.b("◀️ Voltar", f"mm:{mid}"), N.b("🏠 Início", "aj:inicio")]]}
    N.ESPERAS[N.chat_atual()] = {"acao": "conf_minuta", "extra": ref, "ate": time.time() + 1800, "unidade": sei_unidades.ativa()}
    if msg_id:
        N.editar(msg_id, t, botoes=botoes)
    else:
        N.enviar(t, html=True, botoes=botoes)


def aplicar_conferencia(mid, versao, como, valor="", msg_id=None):
    if not US.permitido(US.nivel_de(N.chat_atual()), botao="mc:"):
        return US.avisar_bloqueio("mc:")
    arq = caminho_minuta(mid)
    with MI.trava(arq):
        m = ler_minuta(mid)
        if not m or versao != MI.referencia(m) or not (marcas := marcas_conferir(m.get("texto"))):
            return N.enviar(MI.EXPIRADA)
        m.setdefault("versoes", []).append({"texto": m["texto"], "em": datetime.now().isoformat(timespec="minutes")})
        m["texto"] = resolver_marca(m["texto"], como, valor)
        if m.get("html"):
            # 2026-12-06.9 (dono): evita colar uma versão anterior à conferida.
            from html import escape

            original = escape(marcas[0])
            if como == "frase" or original not in m["html"]:
                m.pop("html")
            else:
                m["html"] = m["html"].replace(original, escape(valor.strip()) if como == "trocar" else "", 1)
        MI.invalidar(m, html=not MI.html_compativel(m["texto"], m.get("html")))
        m["conferir"] = marcas_conferir(m["texto"])
        _gravar_minuta_travada(arq, m)
    mostrar_conferencia(mid, msg_id)


def perguntar_nivel_acesso(mid, msg_id):
    """23/12/2026 (dono): uma tela só. O nível escolhido já cria o rascunho; o cuidado fica na assinatura e no envio."""
    m = ler_minuta(mid)
    if not m:
        return
    if ja_criada_no_sei(m):
        return
    nome = nome_arvore_da_minuta(m)
    ref = f"{mid}:{MI.referencia(m)}"
    avisos = []
    if n := len(marcas_conferir(m.get("texto"))):
        avisos.append(f"🔎 {N.plural(n, 'trecho marcado', 'trechos marcados')} com [CONFERIR]: resolva no SEI antes de assinar.")
    if m.get("numerada") and not m.get("numero_peca"):
        avisos.append("🔢 O número da peça não foi informado.")
    texto = (f"📤 <b>Criar no SEI: {m['tipo']}</b>" + (f" (na árvore: {m.get('tipo_sei') or m['tipo']} {nome})" if nome else "")
             + "".join("\n" + a for a in avisos)
             + "\n\n🔒 <b>Escolha o nível de acesso e eu crio o rascunho.</b> Não assino e não envio.")
    botoes = {"inline_keyboard": [[N.b("✅ Público", f"mv:{ref}:P"), N.b("🔒 Restrito", f"mv:{ref}:R"),
                                   N.b("🔒 Sigiloso", f"mv:{ref}:S")],
                                  [N.b("✖️ Cancelar", f"mm:{mid}")]]}
    if msg_id:
        N.editar(msg_id, texto, botoes=botoes)
    else:
        N.enviar(texto, html=True, botoes=botoes)


def criar_no_nivel(mid, qual, msg_id):
    m = ler_minuta(mid)
    try:
        MI.aprovar(m)
        m["nivel_acesso"] = MI.NIVEIS[qual]
        m.pop("hipotese_legal", None)
        gravar_minuta(m)
        token = MI.preparar_confirmacao(m, N.chat_atual())
        gravar_minuta(m)
    except ValueError as erro:
        return N.enviar(str(erro))
    N.editar(msg_id, f"✅ Pedido recebido (nível de acesso: {m['nivel_acesso']}). O andamento aparece na próxima mensagem.")
    preparar_no_sei("criar", mid.split("_")[0], mid, token)


def tratar_botao_conferir(acao, resto, msg_id):
    if acao == "mc":
        mostrar_conferencia(resto, msg_id)
    elif acao in ("mcx", "mcf"):
        mid, _, versao = resto.rpartition(":")
        aplicar_conferencia(mid, versao, "marca" if acao == "mcx" else "frase", msg_id=msg_id)
    elif acao == "mv":                               # nível de acesso (o SEI de Goiânia não pede hipótese legal)
        ref, _, qual = resto.rpartition(":")
        mid, _, versao = ref.rpartition(":")
        m = ler_minuta(mid)
        if not m or versao != MI.referencia(m) or qual not in MI.NIVEIS:
            return N.enviar(MI.EXPIRADA)
        if ja_criada_no_sei(m):
            return
        criar_no_nivel(mid, qual, msg_id)


def tratar_botao_minuta(acao, resto, msg_id):
    if acao in ("ma", "mu", "ms"):
        mid, separador, versao = resto.partition(":")
        m = ler_minuta(mid)
        if m and ja_criada_no_sei(m):
            return
        if not m or (not (acao == "ms" and not separador and m.get("modo") == "medicao")
                     and versao != MI.referencia(m)):
            return N.enviar(MI.EXPIRADA)
        resto = mid
    if acao == "rs":                                 # ✍️ Responder automático (só o administrador)
        responder_automatico(resto, msg_id)
        return
    if acao == "rd":                                 # escolher o tipo (documentos sem modelo da caixa ativa)
        bts = [N.b(f"📎 {t}", f"rt:{resto}:{i}") for i, t in enumerate(TIPOS_DOC)] + [N.b("✏️ Outro tipo", f"rt:{resto}:x")]
        linhas = [bts[j:j + 2] for j in range(0, len(bts), 2)]
        N.editar(msg_id, f"📝 <b>Outro documento</b>\nQual é o tipo? Estes não têm modelo da {sei_unidades.ativa()}: a IA redige a "
                       "partir da leitura do processo, com as mesmas regras dos modelos (conferência aqui no Telegram, "
                       "nível de acesso, formatação e links do SEI).",
               botoes={"inline_keyboard": linhas + [[N.b("◀️ Voltar", f"px:{resto}"), N.b("🏠 Início", "aj:inicio")]]})
    elif acao == "rt":                               # escolher quem escreve
        digitos, _, i = resto.partition(":")
        if i == "x":
            MN.perguntar("tipo_minuta", digitos)
            return
        if not re.fullmatch(r"[0-9]{1,3}", i) or int(i) >= len(TIPOS_DOC):
            return
        tipo = TIPOS_DOC[int(i)]
        N.editar(msg_id, f"📝 <b>{tipo}</b>\nComo você quer fazer?\n\n🧠 <b>A IA escreve</b> a partir da leitura do "
                       "processo e da análise; depois, você confere e pede ajustes.\n📝 <b>Eu escrevo</b>: você manda o "
                       "texto, e a IA revisa e sugere melhorias.",
               botoes={"inline_keyboard": [[N.b("🧠 A IA escreve", f"ro:{digitos}:{i}:c"),
                                            N.b("✏️ Eu escrevo", f"ro:{digitos}:{i}:u")],
                                           [N.b("◀️ Voltar", f"rd:{digitos}"), N.b("🏠 Início", "aj:inicio")]]})
    elif acao == "ro":
        m_ro = re.fullmatch(r"([0-9]{13,14}):([0-9]{1,3}):([cu])", resto)
        if not m_ro or int(m_ro[2]) >= len(TIPOS_DOC):
            return
        digitos, i, quem = m_ro.groups()
        tipo = TIPOS_DOC[int(i)]
        if quem == "c":
            m = nova_minuta(digitos, tipo, "redigir")
            pedir_orientacao(m, msg_id)
        else:
            m = nova_minuta(digitos, tipo, "revisar")
            MN.perguntar("texto_minuta", m["id"])
    elif acao == "mg":
        if resto.startswith("pj:"):
            chat, mid = N.chat_atual(), resto[3:]
            espera = N.ESPERAS.get(chat) or {}
            if (espera.get("acao") != "orientacao_minuta" or espera.get("extra") != mid
                    or espera.get("unidade") != sei_unidades.ativa()
                    or time.time() > espera["ate"] or not espera.get("resumo_conversa")):
                N.enviar("⚠️ Esta orientação venceu. Abra a redação de novo para usar a conversa.")
                return
            N.ESPERAS.pop(chat)
            orientar_minuta(mid, resumo=espera["resumo_conversa"])
            return
        if not MN.cancelar_espera("orientacao_minuta", resto, sei_unidades.ativa()):
            return N.enviar("Essa orientação venceu. Abra a redação de novo.")
        iniciar_redacao(resto)
    elif acao == "mj":
        MN.perguntar("ajuste_minuta", resto)
    elif acao == "ma":
        if m and marcas_conferir(m.get("texto")):
            mostrar_conferencia(resto, msg_id)
        elif m:
            try:
                MI.aprovar(m)
                gravar_minuta(m)
            except ValueError as erro:
                return N.enviar(str(erro))
            mostrar_minuta(resto, msg_id)
            sit = str(MI.parecer(m).get("situacao", "")).lower()
            if not MI.conforme(m):
                if sit == "conforme":
                    sit = "com avaliação incompleta"
                N.enviar("⚠️ O texto foi aprovado, mas "
                       + (f"está <b>{N.esc(sit)}</b> em relação à normativa da SEINFRA" if sit
                          else "<b>não foi conferido</b> com a normativa da SEINFRA")
                       + ". Veja os itens no cartão acima ou toque em 📝 Revisar o texto antes de criar no SEI.", html=True)
    elif acao == "mu":                               # manter o texto do servidor
        if m and m.get("texto_usuario"):
            m.setdefault("versoes", []).append({"texto": m["texto"], "em": datetime.now().isoformat(timespec="minutes")})
            m["texto"] = m["texto_usuario"]
            m["modo"] = "redigir"
            MI.invalidar(m)
            gravar_minuta(m)
            mostrar_minuta(resto, msg_id)
    elif acao == "mx":                               # confirma antes: o botão fica ao lado de 📎 Baixar (agy r3 U1)
        N.editar(msg_id, "⚠️ <b>Descartar esta minuta?</b>\nO texto e as versões anteriores serão apagados. "
                         "Nada foi criado no SEI.",
                 botoes={"inline_keyboard": [[N.b("✖️ Sim, descartar", f"mxs:{resto}"), N.b("◀️ Voltar", f"mm:{resto}")]]})
    elif acao == "mxs":
        # 2026-12-06.6 (dono): só descarta se a orientação ainda estiver em espera.
        cancelar = resto.startswith("ori:")
        if cancelar:
            resto = resto[4:]
            if not MN.cancelar_espera("orientacao_minuta", resto, sei_unidades.ativa()):
                MN.etapa_encerrada(msg_id)
                return
        if descartar_minuta(resto) is False:
            return
        N.editar(msg_id, "✖️ Minuta cancelada." if cancelar else "✖️ Minuta descartada.")
    elif acao == "mf":
        enviar_justificativas(resto)
    elif acao == "mt":
        m = ler_minuta(resto)
        if m:
            arq = N.BASE / "envios" / f"minuta_{re.sub(r'[^0-9a-f_]', '', resto)}.txt"   # sem ../ do botão (agy r3 A4)
            arq.parent.mkdir(parents=True, exist_ok=True)
            extras = "".join(f"\n\n{rot}:\n" + "\n".join(f"- {x}" for x in m.get(k) or [])
                             for rot, k in (("Sugestões", "sugestoes"), ("Alertas", "alertas"), ("Conferir", "conferir"))
                             if m.get(k))
            arq.write_text(f"{m['tipo']} — processo {m['numero']}\nAssunto: {m.get('assunto', '')}\n\n{m.get('texto', '')}\n"
                           f"{extras}\n", encoding="utf-8")
            N.enviar_arquivo(arq, f"{m['tipo']} · {m['numero']}")
    elif acao == "ms":
        if m.pop("confirmacao_criar", None):
            gravar_minuta(m)
        perguntar_nivel_acesso(resto, msg_id)
    elif acao == "mm":
        if (N.ESPERAS.get(N.chat_atual()) or {}).get("acao") == "conf_minuta":
            N.ESPERAS.pop(N.chat_atual(), None)
        mid, _, token = resto.partition(":")
        if token:
            m = ler_minuta(mid)
            if m and (m.get("confirmacao_criar") or {}).get("token") == token:
                m.pop("confirmacao_criar")
                gravar_minuta(m)
        mostrar_minuta(mid, msg_id)
    elif acao == "mk":
        mid, _, token = resto.partition(":")
        m = ler_minuta(mid)
        if not m:
            N.editar(msg_id, "✖️ Esta minuta foi descartada. Produza o documento de novo pelo cartão do processo.")
            return
        if ja_criada_no_sei(m):
            return
        try:
            MI.conferir(m, mid.split("_")[0], token, N.chat_atual())
        except ValueError as erro:
            return N.enviar(str(erro))
        N.editar(msg_id, "✅ Pedido recebido. O andamento aparece na próxima mensagem.")
        preparar_no_sei("criar", mid.split("_")[0], mid, token)
    elif acao == "pe":                               # preparar envio: escolher destino
        sug = destinos_sugeridos(resto)
        linhas = [[N.b(f"📤 {u}", f"pd:{resto}:{u}") for u in sug[i:i + 3]] for i in range(0, len(sug), 3)]
        linhas += [[N.b("✏️ Outra unidade", f"ask:destino:{resto}")],
                   [N.b("◀️ Voltar", f"pc:{resto}"), N.b("🏠 Início", "aj:inicio")]]
        N.editar(msg_id, "📤 <b>Preparar envio</b>\nPara qual unidade? As opções vêm da análise e das unidades por onde o "
                       "processo passou.",
               botoes={"inline_keyboard": linhas})
    elif acao == "pd":
        digitos, _, sigla = resto.partition(":")
        N.editar(msg_id, f"📤 <b>Preparar o envio para {sigla}?</b>\nAbro a tela “Enviar Processo” no navegador do SEI "
                       f"e escolho {sigla}. <b>Não clico em Enviar</b>: você confere e envia.",
               botoes={"inline_keyboard": [[N.b("✅ Sim, preparar", f"pk:{digitos}:{sigla}"), N.b("✖️ Cancelar", f"pc:{digitos}")]]})
    elif acao == "pk":
        digitos, _, sigla = resto.partition(":")
        N.editar(msg_id, "✅ Pedido recebido. O andamento aparece na próxima mensagem.")
        preparar_no_sei("enviar", digitos, sigla)


def cmd_minutas():
    pasta_minutas().mkdir(parents=True, exist_ok=True)
    arqs = sorted(pasta_minutas().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    botoes, itens = [], []
    pode_ver = US.filtro_processos(N.chat_atual())
    for p in arqs:
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if m.get("guardada") or not m.get("numero") or (pode_ver is not None and not pode_ver(m["numero"])):
            continue
        i = len(itens) + 1
        situacao = STATUS_MINUTA.get(m["status"], m["status"])
        icone = (situacao.split(maxsplit=1) or ["📝"])[0]
        espec = N.especificacao_processo(m["numero"])
        itens.append(f"{i}. {N.identificacao_processo(m['numero'])}\n{N.h_(situacao)}\n📝 {N.h_(m['tipo'])}")
        botoes.append(N.b(f"{icone} {i}. {m['tipo']}" + (f" · {espec[:20]}" if espec else ""), f"mm:{m['id']}"))
        if len(itens) == 10:
            break
    # 2026-12-05.11 (dono): trata a lista vazia depois do filtro de acesso.
    texto = (N.modulo_resumo().limitar_itens("📝 <b>Minutas recentes</b>", itens, separador=N.modulo_resumo().ENTRE_ITENS)
             if itens else "📝 Nenhuma minuta recente sua ou da sua caixa.")
    mostrados = sum(linha.partition(". ")[0].isdigit() for linha in texto.splitlines())
    vis = botoes[:mostrados]
    teclado = [[x] for x in vis] + [[N.b("📥 Caixa", "go:caixa"), N.b("🏠 Início", "aj:inicio")]]   # 1 por fileira: tipo + assunto
    N.enviar(texto, html=True, botoes={"inline_keyboard": teclado})


def oferecer_peca(digitos, nid="", recomendado=None, conclusao_id=""):
    modelos = PN.ler_modelos()
    if not modelos:
        N.enviar("❌ Não encontrei os modelos de peça técnica desta unidade. Avise o administrador.")
        return
    sufixo = f":{nid}:{conclusao_id}" if conclusao_id else (f":{nid}" if nid else "")
    ordem = ([recomendado] if recomendado is not None else []) + [i for i in range(len(modelos)) if i != recomendado]
    linhas = [[N.b(("✅ " if i == recomendado else "") + (modelos[i].get("botao") or modelos[i]["nome"]),
                 f"pt:{digitos}:{i}{sufixo}")] for i in ordem]
    linhas.append([N.b("▶️ Agora não", f"pc:{digitos}"), N.b("🏠 Início", "aj:inicio")])
    N.enviar("📝 <b>Redigir a peça técnica?</b>\nEscolha o modelo" + (" (✅ = recomendado)" if recomendado is not None else "")
           + ". A IA mantém os títulos e os textos fixos do modelo e preenche os dados do processo e da análise; o que "
           "não achar fica marcado [CONFERIR]. Você confere, pede ajustes e, se quiser, cria no SEI como rascunho.",
           html=True, botoes=CM._filtrar(linhas))


TIPO_SEI_CORRIGIDO = {"Análise Técnica": "Análise"}   # o SEI de Goiânia não tem "Análise Técnica"


def nome_arvore_da_minuta(m):
    """Nome na árvore da peça (ex.: "Técnica 87/2026"; sem número: "Técnica XX/202X")."""
    modelo = m.get("nome_arvore") or ("Técnica {numero}" if m.get("numerada") else "")
    if not modelo:
        return ""
    # Termo: "de Aprovação de Projeto" ou "...Projetos", como o título do texto (Termos 119 e 120 da GEREST)
    plural = re.search(r"TERMO DE APROVA\w+O DE PROJETOS", m.get("texto") or "")   # só o título, em maiúsculas
    return modelo.replace("{numero}", m.get("numero_peca") or "XX/202X").replace(
        "{projetos}", "Projetos" if plural else "Projeto")


def modelo_numerado(mod):
    """Análises técnicas: numeração própria da GEREST no título (ex.: ANÁLISE TÉCNICA nº 87/2026)."""
    return bool(mod.get("numerada", str(mod.get("id", "")).startswith("at_")))


def gerar_peca(digitos, i, nid="", conclusao_id=None):
    if conclusao_id is None:
        return _gerar_peca(digitos, i, nid)
    with trava_revisao(digitos):
        r = ler_revisao(digitos) or {}
        if not conclusao_id or conclusao_id != r.get("conclusao_id") or not r.get("concluida_em"):
            N.enviar("⚠️ Esta revisão venceu. Veja a revisão vigente abaixo.")
            _produzir_analise(digitos, r.get("nid", ""))
            return
        if conferir_cartao_pend(digitos, chave_revisao(r)):
            _gerar_peca(digitos, i, nid)


def _gerar_peca(digitos, i, nid):
    modelos = PN.ler_modelos()
    if not (0 <= i < len(modelos)):
        N.enviar("❌ Não encontrei este modelo. Toque de novo em 📝 Produzir documento.")
        return
    mod = modelos[i]
    m = nova_minuta(digitos, mod["nome"], "redigir")
    tipo_sei = mod.get("tipo_sei") or "Despacho"
    m.update({"tipo_sei": TIPO_SEI_CORRIGIDO.get(tipo_sei, tipo_sei), "modelo": str(PN.PASTA_MODELOS / mod["arquivo"]),
              "modelo_id": mod.get("id", ""), "numerada": modelo_numerado(mod)})
    if m["numerada"] or mod.get("nome_arvore"):
        m["nome_arvore"] = mod.get("nome_arvore") or "Técnica {numero}"
    if nid and PN.caminho_novo(nid).exists():
        m["novo"] = str(PN.caminho_novo(nid))
    _vincular_revisao(m, digitos)
    gravar_minuta(m)
    if m["numerada"]:
        pedir_numero_peca(m)
    else:
        pedir_orientacao(m)


MODELOS_DESPACHO_SAIDA = {"at_correcoes": "desp_corr", "termo": "desp_aprovacao"}


def abrir_despacho_de_saida(digitos, mid_origem):
    # 2026-12-08.6 (dono): relê sob a trava para criar um despacho por peça.
    with RT.trava_processo(digitos):
        origem = ler_minuta(mid_origem)
        if not origem or origem.get("despacho_saida"):
            return
        modelo_id = MODELOS_DESPACHO_SAIDA.get(origem.get("modelo_id"))
        mod = next((x for x in PN.ler_modelos() if x.get("id") == modelo_id), None) if modelo_id else None
        if not mod:
            return

        numsei = origem.get("numero_sei")
        numero_peca = origem.get("numero_peca")
        documento = origem.get("documento_sei")
        if modelo_id == "desp_corr":
            peca = f"Análise Técnica {numero_peca or 'de correções'}"
            pedido = "Use a Análise Técnica de correções recém-criada: "
        else:
            peca = "Termo" + (f" {numero_peca}" if numero_peca else "") + " de Aprovação de Projeto"
            pedido = "Na lista de documentos do processo (processo/dados.json), localize o Termo recém-criado: "
        pedido += peca + (f" (SEI {numsei})" if numsei else "")
        if documento:
            pedido += f", registrado como «{documento}»"
        pedido += ". "
        if modelo_id == "desp_aprovacao":
            pedido += ("Localize também na lista o documento dos projetos assinados (nome como "
                       "«Projeto ... - Assinado») e a Análise Técnica mais recente. ")
        pedido += ("Preencha somente os campos variáveis do modelo. Substitua XX no Termo pelo seu número próprio, "
                   "e todo o campo XX/202X ou XXX/202X na Análise Técnica pelo seu número com ano. "
                   "Substitua XXXXXXXX pelo número SEI correspondente, entre os parênteses do modelo. "
                   "Se faltar algum desses dados, use [CONFERIR: dado faltante] indicando qual. "
                   "Troque INSERIR E-MAIL AQUI pelo e-mail do interessado ou empreendedor, buscado no requerimento, "
                   "nos ofícios ou nos e-mails do processo. Se o requerimento não trouxer e-mail, use os e-mails da "
                   "empresa interessada achados no processo (procuração, plantas, ofícios), todos eles, separados por "
                   "\"e\" (dono, 08/12/2026, AT 120/2026). Só sem nenhum e-mail da empresa use "
                   "[CONFERIR: e-mail do interessado]. Preserve o restante do texto e não acrescente parágrafos.")

        m = nova_minuta(digitos, mod["nome"], "redigir")
        m.update(tipo_sei=mod["tipo_sei"], modelo=str(PN.PASTA_MODELOS / mod["arquivo"]),
                 modelo_id=modelo_id, pedido_usuario=pedido, automatica=True,
                 numero_sei_peca=numsei or "")
        try:
            gravar_minuta(m)
            gravar_minuta({**origem, "despacho_saida": m["id"]})
        except OSError:
            descartar_minuta(m["id"])
            raise
    N.enviar("📤 Preparo agora o despacho de saída à SUPOSI.")
    processar_minuta(m["id"], "Despacho de saída", depois=responder_depois_de_redigir)


def pedir_numero_peca(m, depois="orientacao"):
    # 2026-12-06.6 (dono): número e instrução são uma só etapa para a peça nova.
    pendente = PJ.PARA_DOCUMENTO.get((N.chat_atual(), sei_unidades.ativa()))
    if depois == "orientacao" and not (pendente and pendente[0] == so_digitos(m["numero"])):
        depois = "redigir"           # com resumo do 💬 Pensar junto, segue a tela de orientação (✅ Usar a conversa)
    if depois == "redigir":
        texto = (f"📝 <b>{N.esc(m['tipo'])}</b>\n\n"
                 "Mande o número da peça (ex.: 123/2026) e, se quiser, uma instrução na mesma mensagem.\n"
                 "Para deixar o número como XX/202X, toque em ▶️ Redigir agora.")
        rotulo = "▶️ Redigir agora"
    else:
        texto = (f"📝 <b>{N.esc(m['tipo'])}</b> · qual é o <b>número do documento na {sei_unidades.ativa()}</b>? (ex.: 87, que "
                 f"vira 87/{datetime.now().year})\nEle vai no título da análise e no nome do documento na árvore do SEI. Se "
                 "ainda não tiver, fica XX/202X e você informa depois.")
        rotulo = "▶️ Sem número"
    extra = f"{m['id']}:{depois}"
    N.ESPERAS[N.chat_atual()] = {"acao": "novo_pecanum", "extra": extra, "ate": time.time() + 1800,
                                 "unidade": sei_unidades.ativa()}
    N.enviar(texto, html=True, botoes={"inline_keyboard": [[N.b(rotulo, f"pn:{extra}"),
                                                           N.b("✖️ Cancelar", f"pnx:x:{extra}")]]})


def pedir_orientacao(m, msg_id=None):
    """2026-11-01.1: antes de redigir QUALQUER documento, pergunta a instrução (foco, destaque ou informação que não está no
    processo). A resposta vai em "pedido_usuario" e o Claude a segue com prioridade."""
    chat, unidade = N.chat_atual(), sei_unidades.ativa()
    espera = {"acao": "orientacao_minuta", "extra": m["id"], "ate": time.time() + 1800, "unidade": unidade}
    N.ESPERAS[chat] = espera
    # 2026-12-06.6 (dono): dois exemplos e o mesmo rótulo do botão.
    texto = (f"📝 <b>{N.esc(m['tipo'])}</b>"
             + (f" nº {N.esc(m['numero_peca'])}" if m.get("numero_peca") else "") + f"\n\n{N.identificacao_processo(m['numero'])}\n\n"
             "<b>Alguma instrução para este documento?</b>\n\nAntes de redigir, diga se quer <b>focar</b> em algum ponto ou "
             "<b>informar</b> algo que não está no processo. Exemplos:\n"
             "• \"foque na falta da ART de pavimentação\"\n"
             "• \"o interessado informou por telefone que vai reapresentar o memorial\"\n\n"
             "Mande agora ou toque em <b>▶️ Sem instrução</b> para seguir só a análise do processo.")
    # 2026-12-05.11 (dono): permite desistir antes de iniciar a redação.
    linhas = [[N.b("▶️ Sem instrução", f"mg:{m['id']}"), N.b("✖️ Cancelar", f"mxs:ori:{m['id']}")]]
    digitos = so_digitos(m["numero"])
    resumo = ""
    chave = chat, unidade
    pendente = PJ.PARA_DOCUMENTO.get(chave)
    if pendente and pendente[0] == digitos:
        _, resumo = PJ.PARA_DOCUMENTO.pop(chave)
    if resumo and _pode_usar_conversa(chat, digitos, resumo):
        espera["resumo_conversa"] = resumo
        texto += (f"\n\nDa conversa 🤔: {N.esc(resumo)}"
                  "\nToque em <b>✅ Usar a conversa</b> ou digite uma instrução para acrescentar ao resumo.")
        linhas.insert(0, [N.b("✅ Usar a conversa", f"mg:pj:{m['id']}")])
    botoes = {"inline_keyboard": linhas}
    N.editar(msg_id, texto, botoes=botoes) if msg_id else N.enviar(texto, html=True, botoes=botoes)


def _pode_usar_conversa(chat, digitos, resumo):
    return (US.permitido(US.nivel_de(chat), botao=f"px:{digitos}")
            and PJ._tem_acesso(chat, digitos, sei_unidades.ativa())
            and not PG._cita_oculto(resumo, PG.restritos_ocultos(chat, None)))


def orientar_minuta(mid, texto="", *, resumo=""):
    m = ler_minuta(mid)
    if not m:
        return
    if resumo and not _pode_usar_conversa(N.chat_atual(), so_digitos(m["numero"]), resumo):
        N.enviar("🔒 O resumo da conversa deixou de estar disponível. Abra a redação de novo.")
        return
    m["pedido_usuario"] = "\n\n".join(trecho for trecho in (resumo, texto) if trecho)
    gravar_minuta(m)
    iniciar_redacao(mid)


def iniciar_redacao(mid):
    """Depois da instrução (ou do Sem instrução): manda redigir. O ✍️ Responder automático segue para o rascunho no SEI."""
    m = ler_minuta(mid)
    if not m:
        N.enviar("❌ Não encontrei esta minuta: ela pode ter sido descartada. Veja as minutas recentes em /minutas.")
        return
    if m.get("automatica"):
        processar_minuta(mid, f"Resposta automática de {m['numero']}", depois=responder_depois_de_redigir)
    else:
        processar_minuta(mid, "Redigindo o documento")


NUM_PECA = re.compile(r"\b(\d{1,4})\s*/\s*(\d{4})\b")
_PREFIXO_NUM_PECA = r"(?:n[º°o.]*[ \t]*)?(\d{1,4})(?:[ \t]*[/\-.][ \t]*(\d{4}|\d{2}))?"
NUM_PECA_LIVRE = re.compile(r"^\s*(?:n[º°o.]*\s*)?(\d{1,4})(?:\s*[/\-.]\s*(\d{2}|\d{4}))?\s*$", re.I)
NUM_PECA_COM_INSTRUCAO = re.compile(rf"^{_PREFIXO_NUM_PECA}(?=\s|$)", re.I)


def interpretar_numero_peca(texto):
    """"103" vira 103/<ano atual>; "103/26" ou "103-2026" viram 103/2026. Sem número reconhecível: ""."""
    texto = (texto or "").strip()
    achado = NUM_PECA.search(texto)
    if achado:
        return f"{int(achado.group(1))}/{achado.group(2)}"
    achado = NUM_PECA_LIVRE.match(texto)
    if not achado:
        return ""
    ano = achado.group(2)
    if not ano:
        ano = str(datetime.now().year)
    elif len(ano) == 2:
        ano = "20" + ano
    return f"{int(achado.group(1))}/{ano}"


def interpretar_peca_com_instrucao(texto):
    # 2026-12-06.6 (dono): o número abre a mensagem e o restante é a instrução.
    texto = (texto or "").strip()
    achado = NUM_PECA_COM_INSTRUCAO.match(texto)
    if not achado:
        return "", ""
    return interpretar_numero_peca(achado[0]), texto[achado.end():].strip()


def gravar_numero_peca(mid, texto, depois):
    """Número informado (ou não) para a análise técnica: guarda, troca no título do texto e segue."""
    m = ler_minuta(mid)
    if not m:
        N.enviar("❌ Não encontrei esta minuta: ela pode ter sido descartada. Veja as minutas recentes em /minutas.")
        return
    numero, instrucao = "", ""
    if texto is not None:
        if depois == "redigir":
            numero, instrucao = interpretar_peca_com_instrucao(texto)
        else:
            numero = interpretar_numero_peca(texto)
        if not numero:
            pedir_numero_peca(m, depois)
            if depois == "redigir":
                N.enviar("❔ Não reconheci o número. Comece a mensagem com o número da peça (ex.: 123/2026).")
            else:
                N.enviar("❔ Não reconheci o número. Mande só o número (ex.: 87, que vira 87/" + str(datetime.now().year)
                         + ") ou no formato 87/2026.")
            return
    if numero != m.get("numero_peca"):
        MI.invalidar(m)
    m["numero_peca"] = numero
    if numero and m.get("texto"):                    # texto já pronto: troca o número do título
        linhas = m["texto"].split("\n")
        for k, linha in enumerate(linhas):
            if linha.strip():
                if re.match(r"^\s*AN[AÁ]LISE T[EÉ]CNICA", linha, re.I):
                    linhas[k] = re.sub(r"(n[º°o.]*\s*)(X+/20\d?X+|\d{1,4}/\d{4})", rf"\g<1>{numero}", linha, flags=re.I)
                break
        m["texto"] = "\n".join(linhas)
    if depois == "redigir":
        m["pedido_usuario"] = instrucao
    gravar_minuta(m)
    if depois == "redigir":
        iniciar_redacao(mid)
    elif depois == "orientacao":
        pedir_orientacao(m)
    elif numero and m.get("status") == "no_sei" and US.nivel_de(N.chat_atual()) == "admin":
        N.enviar(f"✅ Número anotado: <b>{numero}</b>. O documento já está no SEI. Gravo o nome na árvore "
               f"(<b>{N.esc(nome_arvore_da_minuta(m))}</b>)?\n<i>O título dentro do texto já criado precisa ser ajustado "
               "por você no editor do SEI.</i>", html=True,
               botoes={"inline_keyboard": [[N.b("🏷️ Gravar no SEI", f"pnm:{mid}:{MI.referencia(m)}")],
                                         [N.b("◀️ Voltar", f"mm:{mid}"), N.b("🏠 Início", "aj:inicio")]]})
    else:
        mostrar_minuta(mid)


ROTULO_PEND = {"pendente": "a revisar", "mantida": "mantida", "justificada": "justificada", "descartada": "descartada"}


def arq_revisao(digitos):
    pasta = AN.pasta_do_processo(digitos)
    return pasta / "revisao_pendencias.json" if pasta else None


def _historico_revisao(pasta, digitos):
    # O histórico acompanha a unidade no disco. Cópias avulsas e testes mantêm seus próprios registros.
    raiz = sei_unidades.raiz()
    base = raiz / "estado" if pasta.is_relative_to(raiz / "caixa") else pasta
    return base / "_revisoes_pendencias" / sei_unidades.ativa() / so_digitos(digitos)


def ler_revisao(digitos):
    arq = arq_revisao(digitos)
    if not arq or arq.is_symlink():
        return None
    try:
        if not arq.exists():
            _, _, marca = pendencias_da_analise(arq.parent, digitos)
            arq = _historico_revisao(arq.parent, digitos) / (marca + ".json")
        r = json.loads(arq.read_text(encoding="utf-8"))
        return r if isinstance(r, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def _vincular_revisao(m, digitos):
    arq = arq_revisao(digitos)
    if arq and _revisao_valida(arq.parent, digitos, ler_revisao(digitos), concluida=True):
        m["revisao_pendencias"] = str(arq)


def gravar_revisao(digitos, r):
    arq = arq_revisao(digitos)
    if arq:
        N._gravar_json_atomico(arq, r, indent=1)
        marca = str(r.get("pendencias_hash") or "")
        if re.fullmatch(r"[0-9a-f]{64}", marca):
            historico = _historico_revisao(arq.parent, digitos)
            N._gravar_json_atomico(historico / (marca + ".json"), r, indent=1)
            if r.get("concluida_em") and re.fullmatch(r"[0-9a-f]{12}", str(r.get("conclusao_id") or "")):
                N._gravar_json_atomico(historico / f"{marca}_{r['conclusao_id']}.json", r, indent=1)


def menu_produzir(digitos, msg_id=None):
    """📝 Produzir documento: análise técnica (com revisão das pendências), as outras peças pelos modelos
    da caixa ativa, ou um documento livre (Despacho, Ofício, Memorando…)."""
    numero = N.modulo_resumo().formatar_numero(digitos)
    bt = [N.b("📐 Análise técnica", f"pa:{digitos}")]
    for i, mod in enumerate(PN.ler_modelos()):
        if not modelo_numerado(mod):                 # termo e despachos pelos modelos, direto
            bt.append(N.b(mod.get("botao") or mod["nome"], f"pt:{digitos}:{i}"))   # rótulos curtos no modelos.json
    pasta = AN.pasta_do_processo(digitos)
    if pasta and (pasta / "analise.json").exists():  # 2026-11-14.3: veio do cartão; só o administrador vê (BOTOES_ADMIN)
        bt.append(N.b("🧠 Resposta automática", f"rs:{digitos}"))
        from jasei import juntada as JT              # 17/12/2026: só aparece com juntada pedida e para quem dá o ✅
        jt = JT.botao(digitos)
        if jt:
            bt.append(jt)
    # 2026-12-06.5 (dono): mantém peça e pacote juntos mesmo quando a quantidade de modelos varia.
    peca = [N.b("📝 Só a peça técnica", f"pp:{digitos}")]
    outro = N.b("📝 Outro documento", f"rd:{digitos}")
    rodape = [N.b("◀️ Voltar", f"pc:{digitos}"), N.b("🏠 Início", "aj:inicio")]
    if US.tem_ferramenta("licitacao"):
        linhas = MN.montar_teclado(bt)
        linhas += MN.montar_teclado([*peca, N.b("📝 Pacote de instrução", f"lp:{digitos}"), outro], rodape=rodape)
    else:
        linhas = MN.montar_teclado([*bt, *peca, outro], rodape=rodape)
    teclado = {"inline_keyboard": linhas}
    texto = (f"📝 <b>Produzir documento</b>\n\n{N.identificacao_processo(numero)}\n\n<b>Qual documento?</b>\n\n"
             "📐 <b>Análise técnica</b>: você revisa cada pendência e decide se quer manter, justificar ou descartar.\n"
             "Depois, escolha o modelo de correções ou de aprovação.\n"
             "📝 <b>Outro documento</b>: escolha um tipo, como Despacho ou Ofício, ou informe outro.\n"
             "A IA redige a partir da leitura do processo ou revisa o seu texto.\n"
             "🧠 <b>Resposta automática</b>: a IA escolhe o tipo de documento e redige a resposta.\n"
             f"Os demais botões são os modelos da {sei_unidades.ativa()}.\n"
             "<i>Você pode criar e revisar o rascunho no SEI.\nAntes de assinar, confira os trechos com [CONFERIR].</i>")
    if msg_id:
        N.editar(msg_id, texto, botoes=teclado)
    else:
        N.enviar(texto, html=True, botoes=teclado)


def ressalva_da_leitura(a):
    """23/12/2026 (dono): leitura incompleta não impede a peça, que nasce rascunho: a ressalva vai à vista de quem revisa.
    "" = sem ressalva; None = só há triagem, que não traz pendências para a peça."""
    from sei_resumo import leitura_de
    leitura = leitura_de(a)
    if leitura == "completa":
        return ""
    if leitura != "parcial":
        return None
    c = a.get("cobertura") if isinstance(a.get("cobertura"), dict) else {}
    faltam = [x for x in c.get("nao_lidos") or [] if isinstance(x, dict)]
    nomes = "; ".join(str(x.get("documento") or "")[:60] for x in faltam[:3])
    return " ".join(x for x in (
        "Há documento ou andamento mais novo que esta análise." if a.get("_anterior") else "",
        "A análise detalhada ainda não terminou." if "parcial" in str(a.get("profundidade") or "") else "",
        f"{N.plural(len(faltam), 'item sem leitura', 'itens sem leitura')}: {nomes}" + ("…" if len(faltam) > 3 else ".") if faltam else "",
        str(a.get("confianca") or "")[:400]) if x) or "A leitura ficou parcial."


def pendencias_da_analise(pasta, numero=None):
    from sei_resumo import tem_analise
    a = json.loads((pasta / "analise.json").read_text(encoding="utf-8"))
    dados = _evidencias_documentos(pasta)
    if numero and dados.get("numero") and so_digitos(dados["numero"]) != so_digitos(numero):
        raise ValueError("Coleta de outro processo.")
    parcial = a.get("profundidade") == "minuciosa parcial"
    validar_analise({**a, "profundidade": "minuciosa"} if parcial else a, numero=numero, unidade=sei_unidades.ativa(),
                    legado=True, dados=dados)
    if not tem_analise(pasta) or ressalva_da_leitura(a) is None:
        raise ValueError("A análise está parcial ou desatualizada.")
    pend = [x.strip() for x in a["pendencias"]]
    base = [sei_unidades.ativa(), so_digitos(numero or dados.get("numero", "")), a, dados.get("documentos")]
    return a, pend, MI.resumo(base)


def _revisao_valida(pasta, digitos, r, *, concluida=False):
    try:
        _, pend, marca = pendencias_da_analise(pasta, digitos)
    except (ValueError, OSError, TypeError):
        return False
    if (not r or r.get("pendencias_hash") != marca or not r.get("cartao_id")
            or r.get("unidade") != sei_unidades.ativa() or so_digitos(r.get("numero", "")) != so_digitos(digitos)
            or not isinstance(r.get("itens"), list) or not all(isinstance(x, dict) for x in r["itens"])
            or [x.get("texto") for x in r["itens"]] != pend):
        return False
    situacoes = ("mantida", "justificada", "descartada")
    if concluida and not (r.get("conclusao_id") and r.get("concluida_em")):
        return False
    return all(it.get("status") in situacoes or (not concluida and it.get("status") == "pendente")
               for it in r["itens"])


def _pedir_reanalise(digitos):
    N.enviar("⚠️ Preciso de uma análise atual, com a lista de pendências, antes de sugerir um modelo. "
             "Refaça a análise e depois abra a revisão.",
             botoes={"inline_keyboard": [[N.b("🧠 Analisar", f"anl:{digitos}"),
                                          N.b("🔬 Detalhar", f"am:{digitos}")]]})


def chave_revisao(r):
    return r["pendencias_hash"][:16] + r["cartao_id"]


_TRAVAS_REVISAO = {}
_TRAVAS_REVISAO_GUARDA = threading.Lock()


def trava_revisao(digitos):
    chave = (sei_unidades.ativa(), so_digitos(digitos))
    with _TRAVAS_REVISAO_GUARDA:
        if chave not in _TRAVAS_REVISAO:
            _TRAVAS_REVISAO[chave] = threading.Lock()
        return _TRAVAS_REVISAO[chave]


def conferir_cartao_pend(digitos, chave):
    r = ler_revisao(digitos)
    pasta = AN.pasta_do_processo(digitos)
    if pasta and _revisao_valida(pasta, digitos, r) and chave == chave_revisao(r):
        return r
    N.enviar("⚠️ Esta revisão venceu. Veja a revisão vigente abaixo.")
    _produzir_analise(digitos, (r or {}).get("nid", ""))
    return None


def produzir_analise(digitos, nid=""):
    """📝 Produzir análise técnica: (analisa, se preciso) → revisão das pendências uma a uma → peça pelo modelo."""
    with trava_revisao(digitos):
        _produzir_analise(digitos, nid)


def _produzir_analise(digitos, nid):
    numero = N.modulo_resumo().formatar_numero(digitos)
    pasta = AN.pasta_do_processo(digitos)
    if pasta and sei_unidades.ativa() == "GERAAM" and AN.e_medicao(pasta):   # 23/12/2026 (dono): medição sai no despacho aprovado
        return AN.responder_medicao(digitos)
    if not pasta:
        if US.nivel_de(N.chat_atual()) == "admin":
            PN.processo_montado(numero)
        else:
            N.enviar(AN.aviso_processo_nao_lido(numero), html=True)
        return
    if not (pasta / "analise.json").exists():
        if US.nivel_de(N.chat_atual()) != "admin":
            N.enviar(f"O processo {numero} ainda não tem análise. Toque em 🧠 Analisar no cartão e, depois, em "
                   "📝 Produzir documento de novo.")
            return
        if not nid:
            nid = datetime.now().strftime("%Y%m%d_%H%M%S")
            PN.gravar_novo({"id": nid, "numero": numero, "origem": "existente", "etapa": "montado", "arquivos": [],
                         "anexados": [], "criado_em": datetime.now().isoformat(timespec="minutes"), "por": US.nome_de(N.chat_atual())})
        PN.perguntar_analise_novo(nid)
        return
    try:
        a, pend, pendencias_hash = pendencias_da_analise(pasta, digitos)
    except (OSError, ValueError, TypeError):
        return _pedir_reanalise(digitos)
    analise_em = datetime.fromtimestamp((pasta / "analise.json").stat().st_mtime).isoformat(timespec="minutes")
    r = ler_revisao(digitos)
    if not _revisao_valida(pasta, digitos, r):
        r = {"numero": numero, "unidade": sei_unidades.ativa(), "analise_em": analise_em,
             "pendencias_hash": pendencias_hash,
             "profundidade": a.get("profundidade", ""),
             "itens": [{"texto": t, "status": "pendente"} for t in pend], "nid": nid}
    if not r.get("cartao_id"):
        r.update(pendencias_hash=pendencias_hash, cartao_id=uuid.uuid4().hex[:12])
        gravar_revisao(digitos, r)
    tipo = " detalhada" if r.get("profundidade") == "minuciosa" else ""
    if ressalva := ressalva_da_leitura(a):
        N.enviar(f"⚠️ <b>Confira antes de usar</b>\n\nA leitura tem uma ressalva: {N.h_(ressalva)}", html=True)
    n = len(r["itens"])
    if not n:
        N.enviar(f"📝 <b>Produzir análise técnica</b>\n\n{N.identificacao_processo(numero)}\n\nA análise{tipo} não apontou pendências.", html=True)
        fechar_revisao(digitos)
        return
    feitos = sum(1 for x in r["itens"] if x["status"] != "pendente")
    if feitos == n:                                  # revisão já feita: resumo e modelos (ou revisar de novo)
        N.enviar(f"📝 <b>Produzir análise técnica</b>\n\n{N.identificacao_processo(numero)}\n\n"
               + ("A pendência" if n == 1 else f"As {n} pendências") + f" da análise{tipo} já "
               + ("foi revisada." if n == 1 else "foram revisadas."),
               html=True, botoes={"inline_keyboard": [[N.b("🔄 Rever itens", f"pa:rs:{digitos}:{chave_revisao(r)}"),
                                                      N.b("🔬 Detalhar", f"am:{digitos}")]]})
        fechar_revisao(digitos)
        return
    N.enviar(f"📝 <b>Produzir análise técnica</b>\n\n{N.identificacao_processo(numero)}\n\nA análise{tipo} de {analise_em[8:10]}/{analise_em[5:7]} "
           f"apontou <b>{N.plural(n, 'pendência')}</b>"
           + (f" ({N.plural(feitos, 'já revisada', 'já revisadas')})" if feitos else "") + ". Mostro uma por vez:\n"
           "✅ <b>Manter</b>: incluo a pendência na análise técnica como correção ou documento a apresentar.\n"
           "💬 <b>Justificar</b>: explique por que a exigência não se aplica. Retiro a pendência da lista e posso guardar a justificativa no histórico.\n"
           "✖️ <b>Descartar</b>: retiro a pendência que não procede.\n\nSe você mantiver alguma pendência, sugiro o modelo de correções. Caso contrário, sugiro o de aprovação.",
           html=True, botoes={"inline_keyboard": [[N.b("🔬 Detalhar", f"am:{digitos}")]]})
    proxima = next((i for i, x in enumerate(r["itens"]) if x["status"] == "pendente"), None)
    if proxima is None:
        fechar_revisao(digitos)
    else:
        mostrar_pendencia(digitos, proxima)


def mostrar_pendencia(digitos, i, msg_id=None):
    r = ler_revisao(digitos)
    if not r or not (0 <= i < len(r["itens"])):
        return
    it = r["itens"][i]
    chave = chave_revisao(r)
    t = (f"⚠️ <b>Pendência {i + 1} de {len(r['itens'])}</b> · {ROTULO_PEND[it['status']]}\n\n{N.esc(it['texto'][:3300])}"
         + (f"\n\n💬 <i>{N.esc(it.get('justificativa', ''))[:400]}</i>" if it.get("justificativa") else ""))
    teclado = [[N.b("✅ Manter", f"pa:k:{digitos}:{chave}:{i}"), N.b("💬 Justificar", f"pa:j:{digitos}:{chave}:{i}"),
                N.b("✖️ Descartar", f"pa:d:{digitos}:{chave}:{i}")]]
    nav = ([N.b("◀️ Anterior", f"pa:v:{digitos}:{chave}:{i - 1}")] if i > 0 else []) + [
        N.b("▶️ Manter as restantes", f"pa:ka:{digitos}:{chave}")]
    teclado.append(nav)
    if msg_id:
        N.editar(msg_id, t, botoes={"inline_keyboard": teclado})
    else:
        N.enviar(t, html=True, botoes={"inline_keyboard": teclado})


def marcar_pendencia(digitos, i, status, msg_id=None, justificativa=""):
    r = ler_revisao(digitos)
    if not r or not (0 <= i < len(r["itens"])):
        return
    it = r["itens"][i]
    decisao_anterior = it["status"], it.get("justificativa")
    it["status"] = status
    if justificativa:
        it["justificativa"] = justificativa.strip()[:1500]
    elif status != "justificada":
        it.pop("justificativa", None)
    if decisao_anterior != (it["status"], it.get("justificativa")):
        r.pop("conclusao_id", None)
    it["por"], it["em"] = US.nome_de(N.chat_atual()), datetime.now().isoformat(timespec="minutes")
    gravar_revisao(digitos, r)
    proxima = next((k for k in list(range(i + 1, len(r["itens"]))) + list(range(0, i))
                    if r["itens"][k]["status"] == "pendente"), None)
    if justificativa:                                  # resposta digitada: o cartão antigo fica, segue em mensagem nova
        chave = chave_revisao(r)
        N.enviar(f"💬 Justificativa anotada na pendência {i + 1}. Se ela vale também para outros processos, toque em "
               "⚖️ Salvar regra.", botoes={"inline_keyboard": [[N.b("⚖️ Salvar regra", f"pa:r:{digitos}:{chave}:{i}")]]})
        msg_id = None
    if proxima is None:
        if msg_id:
            N.editar(msg_id, f"✅ Pendência {i + 1}: {ROTULO_PEND[status]}.")
        fechar_revisao(digitos)
    else:
        mostrar_pendencia(digitos, proxima, msg_id)


def fechar_revisao(digitos):
    """Resumo da revisão, registro das justificativas no processo e escolha do modelo."""
    r = ler_revisao(digitos)
    pasta = AN.pasta_do_processo(digitos)
    if (not pasta or not _revisao_valida(pasta, digitos, r)
            or any(x["status"] == "pendente" for x in r["itens"])):
        return _pedir_reanalise(digitos)
    grupos = {s: [x for x in r["itens"] if x["status"] == s] for s in ("mantida", "justificada", "descartada")}
    if not r.get("conclusao_id"):
        r["conclusao_id"] = uuid.uuid4().hex[:12]
    r["concluida_em"] = datetime.now().isoformat(timespec="minutes")
    arq = pasta / "correcao.json"
    try:
        with AN.TRAVA_CORRECOES:
            try:
                lista = json.loads(arq.read_text(encoding="utf-8"))
            except FileNotFoundError:
                lista = []
            if not isinstance(lista, list) or not all(isinstance(c, dict) for c in lista):
                raise ValueError("correcao.json inválido")
            cabecalho = CABECALHO_REVISAO
            correcoes = [c for c in lista if not str(c.get("texto", "")).startswith(cabecalho)]
            if grupos["justificada"] or grupos["descartada"]:
                texto = cabecalho + "\n".join(
                    [f"- JUSTIFICADA: {x['texto'][:300]} → {x.get('justificativa', '')}" for x in grupos["justificada"]]
                    + [f"- NÃO PROCEDE: {x['texto'][:300]}" for x in grupos["descartada"]])
                correcoes.append({"texto": texto[:6000], "por": US.nome_de(N.chat_atual()), "em": r["concluida_em"],
                                  **AN.confianca_antes_da_correcao(pasta)})   # 04/12/2026
            if correcoes != lista:
                N._gravar_json_atomico(arq, correcoes, indent=1)
    except (OSError, ValueError) as erro:
        N.evento("erro", etapa="fechar_revisao", erro=str(erro))
        return N.enviar("⚠️ Não consegui atualizar as correções do processo. A revisão continua aberta.")
    gravar_revisao(digitos, r)
    linhas = [f"📝 <b>Revisão das pendências concluída</b> · {N.esc(r.get('numero', ''))}",
              f"✅ {N.plural(len(grupos['mantida']), 'mantida')} · {N.plural(len(grupos['justificada']), 'justificada')} · "
              f"{N.plural(len(grupos['descartada']), 'descartada')}"]
    for rot, s in (("Entram na análise técnica", "mantida"), ("Justificadas", "justificada")):
        if grupos[s]:
            itens = "\n".join(f"• {N.esc(x['texto'][:110])}" for x in grupos[s][:12])
            linhas.append(f"<blockquote expandable><b>{rot}</b>\n{itens}</blockquote>")
    N.enviar("\n".join(linhas), html=True)
    modelos = PN.ler_modelos()
    alvo = "at_correcoes" if grupos["mantida"] else "at_aprovacao"
    recomendado = next((i for i, m in enumerate(modelos) if m.get("id") == alvo), None)
    oferecer_peca(digitos, r.get("nid", ""), recomendado, conclusao_id=r["conclusao_id"])


def tratar_botao_pend(resto, msg_id):
    sub, _, arg = resto.partition(":")
    if sub not in ("k", "d", "j", "v", "r", "rs", "ka"):
        produzir_analise(resto)
        return
    digitos, _, dados = arg.partition(":")
    chave, _, indice = dados.partition(":")
    with trava_revisao(digitos):
        rv = conferir_cartao_pend(digitos, chave)
        if not rv:
            return
        if sub in ("k", "d", "j", "v", "r"):
            if not indice.isdecimal() or not 0 <= (i := int(indice)) < len(rv["itens"]):
                return
            if sub == "k":
                marcar_pendencia(digitos, i, "mantida", msg_id)
            elif sub == "d":
                marcar_pendencia(digitos, i, "descartada", msg_id)
            elif sub == "v":
                mostrar_pendencia(digitos, i, msg_id)
            elif sub == "j":
                N.ESPERAS[N.chat_atual()] = {"acao": "novo_justif", "extra": f"{digitos}:{chave}:{i}", "ate": time.time() + 1800, "unidade": sei_unidades.ativa()}
                N.enviar(f"💬 Escreva a <b>justificativa</b> da pendência {i + 1} (ex.: \"a LI só é emitida pela SEFIC depois "
                       "do projeto aprovado, porque o impacto depende do projeto a executar\").", html=True,
                       botoes=MN.teclado("Justificativa"))
            elif sub == "r":                             # vale como regra: entra nos aprendizados
                if rv["itens"][i].get("justificativa"):
                    it = rv["itens"][i]
                    linha = (f"- {datetime.now():%d/%m/%Y} · {rv.get('numero', '')} · REGRA DO SERVIDOR (pendência que não se "
                             f"exige): {it['texto'][:250]} → {it['justificativa'][:400]}\n")
                    AN.acrescentar_aprendizado(linha)
                    if msg_id:
                        N.editar(msg_id, "⚖️ Guardado como regra: as próximas análises levam esta justificativa em conta.")
        elif sub == "rs":                                # revisar de novo
            for it in rv["itens"]:
                it["status"] = "pendente"
            rv.pop("concluida_em", None)
            rv.pop("conclusao_id", None)
            rv["cartao_id"] = uuid.uuid4().hex[:12]
            gravar_revisao(digitos, rv)
            _produzir_analise(digitos, rv.get("nid", ""))
        elif sub == "ka":                                # manter as restantes
            for it in rv["itens"]:
                if it["status"] == "pendente":
                    it["status"] = "mantida"
                    rv.pop("conclusao_id", None)
            gravar_revisao(digitos, rv)
            if msg_id:
                N.editar(msg_id, "✅ As pendências restantes foram mantidas.")
            fechar_revisao(digitos)


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.sei_chrome as SC  # noqa: E402
import jasei.cota_claude as Q  # noqa: E402
import jasei.rotinas as RT  # noqa: E402
import jasei.usuarios as US  # noqa: E402
import jasei.analise as AN  # noqa: E402
import jasei.documentos as DC  # noqa: E402
import jasei.menu as MN  # noqa: E402
import jasei.comandos as CM  # noqa: E402
import jasei.pensar as PJ  # noqa: E402
import jasei.minutas_guardadas as MG  # noqa: E402
