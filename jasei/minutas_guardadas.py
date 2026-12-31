"""Respostas preparadas no robô e abertas pelo administrador no cartão."""
import json
import re
import threading
import time
from datetime import date, datetime

import sei_unidades
from sei_resumo import ler_json_objeto
from sei_texto import so_digitos
from sei_visibilidade import NUMERO_SEI, filtro_restritos, limpar_dados
from jasei import analise as AN, comandos as CM, cota_claude as Q, fila_pedidos as FP, nucleo as N
from jasei import licoes as LI, redacao as RD, rotinas as RT, usuarios as US
from jasei.ia import catalogo

CAIXAS = ("DIRPPO", "GEREST", "GERCON", "GERAAM")
_ADIADAS = {}
_FILA = {"ate": 0.0, "itens": []}          # montar a fila relê as quatro caixas: uma vez por hora basta
_TRAVA = threading.Lock()
_TRAVA_FILA = threading.Lock()
_EM_CURSO = set()


class SemResposta(ValueError):
    """A IA leu o processo e concluiu que não há resposta a redigir agora (ex.: pedido vetado ou já atendido)."""
    def __init__(self, motivo, versao):
        super().__init__(motivo)
        self.versao = versao                     # evidências lidas: se mudarem antes de gravar, o motivo não vale


def _arquivo(digitos):
    # Fora dos rascunhos, inclusive das contagens recursivas do painel.
    return RD.pasta_minutas() / ".guardadas" / f"{digitos}.json"


def _restritos_citados(m):
    pode_ver = filtro_restritos(m["numero"])
    return sorted({so_digitos(x[0]) for x in NUMERO_SEI.finditer((m.get("texto") or "") + " " + (m.get("sem_resposta") or "")) if not pode_ver(x[0])})


def _guardada(digitos, pasta):
    arq = _arquivo(digitos)
    if not arq.exists():
        return None
    try:
        m = ler_json_objeto(arq)
    except ValueError:
        m = {}
    if (pasta and m.get("guardada") and so_digitos(m.get("numero") or "") == digitos
            and m.get("versao_evidencias") == RD._versao_evidencias(pasta)
            and set(_restritos_citados(m)) <= set(m.get("restritos_citados") or ())):      # um citado virou restrito: refaz
        return m
    arq.unlink(missing_ok=True)


def _tem_minuta(reg):
    r = N.modulo_resumo()
    chegada = r.data_flex(reg.get("data_chegada")) or r.data_iso(reg.get("data_chegada"))
    for arq in RD.pasta_minutas().glob(f"{so_digitos(reg['numero'])}_*.json"):
        m = RD.ler_minuta(arq.stem)
        if not m or m.get("guardada"):
            continue
        if not RD.MI.vinculada(m):
            return True
        recibo = ler_json_objeto(RD.MI._recibo(arq), opcional=True)
        criada = r.data_iso(recibo.get("confirmada_em") or m.get("criado_em"))
        if not chegada or not criada or criada >= chegada:
            return True
    return False


def _medicao(pasta, a):
    resposta = a.get("resposta")
    return sei_unidades.ativa() == "GERAAM" and bool(
        (isinstance(resposta, dict) and resposta.get("modelo_id") == AN.MODELO_MEDICAO) or AN.e_medicao(pasta))


def elegivel(pasta, reg, a):
    r = N.modulo_resumo()
    with _TRAVA:
        if _guardada(so_digitos(reg["numero"]), pasta):
            return False
    resposta = a.get("resposta")
    if (reg.get("em_caixa") is False or reg.get("nao_visualizado") or not r.tem_analise(pasta)
            or r.profundidade_de(a) == "triagem" or not isinstance(resposta, dict)
            or not any(str(resposta.get(k) or "").strip() for k in ("modelo_id", "tipo_sei"))):
        return False
    if _medicao(pasta, a):
        return False
    situacao = str((a.get("documento_gerest") or {}).get("situacao") or "").strip().lower()
    if (situacao == "em construção" or situacao.startswith("pronto")
            or a.get("classificacao") == "Ciência / arquivamento"
            or re.fullmatch(r"(?:(?:só|apenas) )?(?:dar |tomar |para )?ciência[. ]*", a["pedido"].strip(), re.I)):
        return False
    return not _tem_minuta(reg)


def _ordem(reg, a, eu, prazos):
    r = N.modulo_resumo()
    meu = r.atribuido_a_mim({"Atribuído a": reg.get("atribuido_a")}, eu)
    grupo = 0 if meu else 1 + CAIXAS.index(sei_unidades.ativa())
    manual = r.prazo_de(reg["numero"], prazos)
    prazo = min(manual["_data"] if manual else date.max, AN.chave_fila(a, reg)[1])
    prioridade = r._normalizar_prio(a.get("prioridade")) or r.prioridade_de(a, reg)
    # Mesma ordem da Minha fila: a vencer, do mais próximo; depois os vencidos, do mais recente; por fim sem prazo.
    falta = (prazo - date.today()).days if prazo != date.max else None
    prazo = (2, 0) if falta is None else (0, falta) if falta >= 0 else (1, -falta)
    return grupo, prazo, {"alta": 0, "média": 1, "baixa": 2}.get(prioridade, 3)


def _alvo():
    """Próximo da fila: (caixa, número), ou None quando a fila recém-montada está vazia."""
    with _TRAVA_FILA:
        if not _FILA["itens"] or time.time() > _FILA["ate"]:
            _FILA.update(itens=_montar_fila(), ate=time.time() + 3600)
        while _FILA["itens"]:
            alvo = _FILA["itens"].pop(0)
            digitos = so_digitos(alvo[1])
            if digitos not in _EM_CURSO and _ADIADAS.get(alvo, 0) <= time.time():
                _EM_CURSO.add(digitos)
                return alvo


def _montar_fila():
    r = N.modulo_resumo()
    eu = US.quem_sou(N.CHAT_ID)
    fila = []
    for sigla in CAIXAS:
        with sei_unidades.usar(sigla):
            prazos = r.ler_prazos()
            for pasta in r.pastas_da_caixa():
                time.sleep(0.01)                     # cede a vez aos botões
                try:
                    reg = ler_json_objeto(pasta / "dados.json")
                    numero = reg["numero"]
                    pasta = AN.pasta_em_caixa(numero) or pasta        # a mesma que a redação vai ler
                    a = r.ler_analise_publica(pasta / "analise.json")
                    if so_digitos(numero) in _EM_CURSO or _ADIADAS.get((sigla, numero), 0) > time.time():
                        continue
                    if elegivel(pasta, reg, a):
                        fila.append((_ordem(reg, a, eu, prazos), sigla, numero))
                except (KeyError, ValueError, OSError, TypeError, AttributeError):
                    continue
    return [alvo[1:] for alvo in sorted(fila)]


def _historia(numero):
    try:
        from sei_historia import para_ia
    except ImportError:
        return ""
    return para_ia(numero)


_CONFERIR = """Confira a minuta em caso.json à luz dos documentos em processo/, da análise, da história e de Fazemos / não fazemos de perfil.md.
Verifique se a resposta cabe à unidade, se já houve resposta (indique onde), se responde a todos os itens
e somente ao perguntado, com simplicidade, concisão e sem inventar fatos. Confira no documento antes de dizer que falta prova.
Em problemas, ponha só o que tornaria a resposta errada, incompleta ou indevida. Preferência de redação não é problema: lista vazia.
Grave em resultado.json somente {"cabe_a_unidade":true,"motivo":"","ja_respondido":false,"onde":"","problemas":[]}.
Use booleanos, motivo e onde em texto e uma lista de textos em problemas."""


def _conferir(m, caso, pasta, painel):
    numero = m["numero"]
    resultado = {"conferida": False}
    try:
        outras = [c for c in catalogo.ler_piloto()["contas"] if c != m["conta_ia"]]
        if not outras:
            return {**resultado, "sem_capacidade": True}
        with AN.admitir_ia("redacao", interativo=painel is not None, pasta=pasta, item=numero,
                           restricoes={"contas": outras, "camada": "ponta"}) as d:   # 31/12/2026 (dono)
            if d["conta"] not in outras:
                return resultado
            resultado.update(conta_ia=d["conta"], modelo_ia=d["id_cli"])
            dados = {**caso, "minuta": m["texto"], "tipo": m["tipo"], "destinatario": m.get("destinatario", "")}
            arquivos = AN.executar_arquivos_avulsos(numero, _CONFERIR, "redacao",
                                                    AN.entradas_processo_avulso(numero, pasta), ("resultado.json",),
                                                    painel=painel, insumos_json={"caso.json": dados},
                                                    **AN.opcoes_ia_avulsa(d))
            c = json.loads(arquivos["resultado.json"])
            if (isinstance(c, dict) and all(isinstance(c.get(k), bool) for k in ("cabe_a_unidade", "ja_respondido"))
                    and all(isinstance(c.get(k), str) for k in ("motivo", "onde"))
                    and isinstance(c.get("problemas"), list) and all(isinstance(p, str) and p.strip() for p in c["problemas"])):
                AN.marcar_ia_ok(d)
                resultado.update({k: c[k] for k in ("cabe_a_unidade", "motivo", "ja_respondido", "onde", "problemas")})
                resultado["conferida"] = True
    except (AN.EsperaIA, AN.AG.SlotIndisponivel):
        resultado["sem_capacidade"] = True
    except Exception as erro:
        N.evento("minuta_guardada", processo=numero, resultado="não conferida", erro=type(erro).__name__)
    return resultado


def _conferir_com_espera(m, caso, pasta, painel):
    c = _conferir(m, caso, pasta, painel)
    if not c.get("sem_capacidade") or painel is not None or N.tarefa_atual() not in (N.analise_de_fundo, *N.minutas_extras):
        return c
    limite = time.monotonic() + 20 * 60
    while c.get("sem_capacidade") and time.monotonic() < limite:
        proxima = min(time.monotonic() + 30, limite)
        while True:
            if N.tarefa_interrompida():
                raise InterruptedError
            # Pedido de pessoa não encerra a espera: a minuta já está escrita e a vaga é só dela.
            if N.reinicio_pedido() or RT.ROTINA.get("em_curso") or time.time() < CM.fundo_pausado_ate():
                return c
            falta = proxima - time.monotonic()
            if falta <= 0:
                break
            time.sleep(min(falta, 1))
        if time.monotonic() > limite:
            break
        c = _conferir(m, caso, pasta, painel)
    return c


def _problemas(c):
    if not c["conferida"]:
        return []
    pontos = []
    if not c["cabe_a_unidade"]:
        pontos.append(c["motivo"] or "A resposta pode caber a outra unidade.")
    if c["ja_respondido"]:
        pontos.append("Já respondido " + c["onde"])
    return pontos + c["problemas"]


def linha_conferencia(m):
    c = m.get("conferencia_guardada") or {}
    if not c.get("conferida") or c.get("versao") != RD.MI.versao(m):
        return "🔎 Não conferida"
    pasta = AN.pasta_do_processo(m["numero"])
    if m.get("versao_evidencias") and pasta and RD._versao_evidencias(pasta) != m["versao_evidencias"]:
        return "⚠️ O processo mudou depois da conferência: peça outra resposta no cartão"
    if pontos := _problemas(c):
        return "⚠️ Veja este ponto: " + N.esc(" · ".join(pontos)[:300])
    ia = AN.rotulo_ia_avulsa(c) or "outra IA"
    return f"✅ Conferida por {N.esc(ia)}: cabe à unidade e ainda não foi respondido"


def _pausada():
    return (not N.ANALISE_ATIVA or N.KILL["ativo"] or N.reinicio_pedido() or RT.ROTINA.get("em_curso")
            or time.time() < CM.fundo_pausado_ate() or RT.MINUC["ativa"] or N.tarefa.ocupada()
            or N.analise_da_fila.ocupada() or any(v.ocupada() for v in N.analises_extras) or FP.tem_preferencia())


def _redigir(numero, pasta, painel=None):
    digitos = so_digitos(numero)
    versao = RD._versao_evidencias(pasta)
    a = N.modulo_resumo().ler_analise_publica(pasta / "analise.json")
    if not a:
        raise ValueError("Falta a análise.")
    resposta = a.get("resposta")
    base = RD._resposta_definida(digitos, resposta) if isinstance(resposta, dict) else None
    base = base or RD._escolher_resposta(digitos)
    if painel is None:
        base["por"] = "Já SEI!"
    caso = {"analise": limpar_dados(a, filtro_restritos(numero)), "historia": _historia(numero)}

    def etapa(texto):
        # De fundo, a pausa vale antes de começar: parar no meio jogaria fora a redação já paga.
        if N.tarefa_interrompida() or N.KILL["ativo"]:
            raise InterruptedError
        if painel:
            painel.atualizar(None, etapa=texto, forcar=True)

    # 29/12/2026 (dono): uma única correção antes de apresentar os pontos que restarem.
    regras = len(LI.vigentes())
    for tentativa in range(2):
        etapa("✍️ Refazendo a minuta…" if tentativa else "✍️ Redigindo a minuta…")
        m = RD._redigir_avulsa(base, painel, interativo=painel is not None, caso=caso)
        motivo = " ".join(x.strip() for x in m.get("alertas") or [] if x.strip())
        if not m["texto"].strip() and motivo and m["versao_evidencias"] == versao:
            raise SemResposta(motivo[:1500], versao)
        if not m["texto"].strip() or m["versao_evidencias"] != versao:
            raise ValueError("A minuta está vazia ou o processo mudou.")
        m.pop("automatica", None)
        etapa("🔎 Conferindo a resposta…")
        c = _conferir_com_espera(m, caso, pasta, painel)
        m["conferencia_guardada"] = dict(c, versao=RD.MI.versao(m))
        pontos = _problemas(c)
        if not tentativa and c["conferida"]:
            LI.registrar(numero, pontos, regras)
        if not pontos:
            break
        caso = {**caso, "minuta_anterior": m["texto"], "apontamentos_para_corrigir": pontos}
    if N.tarefa_interrompida():
        raise InterruptedError
    RD._conferir_evidencias(m)
    return m


def _guardar_motivo(numero, sem):
    """Vale como a minuta guardada: a fila só volta ao processo quando ele mudar."""
    m = {"numero": numero, "guardada": True, "texto": "", "sem_resposta": str(sem), "versao_evidencias": sem.versao}
    m["restritos_citados"] = _restritos_citados(m)
    with _TRAVA:
        _arquivo(so_digitos(numero)).parent.mkdir(parents=True, exist_ok=True)
        N._gravar_json_atomico(_arquivo(so_digitos(numero)), m, indent=1)
    N.evento("minuta_guardada", processo=numero, resultado="sem resposta a dar")


def linha_sem_resposta(digitos):
    """Para o cartão do administrador."""
    pasta = AN.pasta_do_processo(digitos)
    try:
        with _TRAVA:
            m = _guardada(digitos, pasta) or {}
    except (OSError, ValueError):
        return ""
    motivo = m.get("sem_resposta") or ""
    return f"\n\nℹ️ <b>Sem resposta a redigir agora:</b> {N.esc(motivo[:400])}" if motivo else ""


def _mostrar_motivo(digitos, motivo):
    N.enviar(f"ℹ️ <b>Não há resposta a redigir agora</b>\n\n{N.esc(motivo)}\n\nSe o processo mudar, eu preparo a resposta.",
             html=True, botoes={"inline_keyboard": [[N.b("📝 Produzir documento", f"px:{digitos}"), N.b("🗂️ Cartão", f"pc:{digitos}")]]})


def _uma_minuta(vaga=None):
    if vaga is None:
        vaga = N.analise_de_fundo
    inicio_noite = Q.proxima(N.ROTINA_HORA, datetime.now())
    if _pausada() or vaga.ocupada() or (inicio_noite - datetime.now()).total_seconds() < 1800:
        return 60
    if vaga in N.minutas_extras and RT._memoria_livre_mb() < N.ANALISES_EXTRAS_MEMORIA_MB:
        return 60
    if vaga is N.analise_de_fundo and (espera := LI.aprender(CAIXAS)) is not None:
        return espera
    if not (alvo := _alvo()):
        return 900
    repor, adiar = False, 0
    try:
        sigla, numero = alvo
        digitos = so_digitos(numero)
        with sei_unidades.usar(sigla), N.usar_tarefa(vaga):
            chave = sigla, digitos
            with FP.trava:
                if _pausada() or not vaga.ocupar(f"minuta de {numero}", chave_analise=chave):
                    if FP.tem_pedido_no_processo(chave):
                        adiar = 600
                        return 1
                    repor = True
                    return 60
            vaga.grupo, prazo_anterior, vaga.prazo_claude = "fundo", vaga.prazo_claude, inicio_noite.timestamp()
            trava = RT.trava_processo(numero)
            travou = trava.acquire(blocking=False)
            try:
                if not travou:
                    adiar = 600
                    return 1
                if N.tarefa_interrompida() or N.reinicio_pedido():
                    repor = True
                    return 60
                pasta = AN.pasta_em_caixa(numero)
                if not pasta or not elegivel(pasta, RD._evidencias_documentos(pasta), AN._ler_analise_da_pasta(pasta)):
                    return 1
                m = _redigir(numero, pasta)
                with _TRAVA:
                    if AN.pasta_em_caixa(numero) != pasta or _tem_minuta(RD._evidencias_documentos(pasta)):
                        return 60
                    RD._conferir_evidencias(m)
                    m.update(guardada=True, restritos_citados=_restritos_citados(m))
                    N._gravar_json_atomico(_arquivo(digitos), m, indent=1)
                c = m["conferencia_guardada"]
                N.evento("minuta_guardada", processo=numero, resultado="guardada", conferida=c["conferida"])
                if c.get("sem_capacidade"):
                    return 600
            except SemResposta as sem:
                _guardar_motivo(numero, sem)
            except (AN.EsperaIA, AN.AG.SlotIndisponivel):
                repor = True
                return 600
            except InterruptedError:
                repor = True
                return 60
            except Exception as erro:
                if N.tarefa_interrompida():
                    repor = True
                else:
                    adiar = 12 * 3600
                    N.evento("minuta_guardada", processo=numero, resultado="erro", erro=type(erro).__name__)
            finally:
                if travou:
                    trava.release()
                vaga.prazo_claude = prazo_anterior
                vaga.liberar()
        return 5
    finally:
        with _TRAVA_FILA:
            if repor:
                _FILA["itens"].insert(0, alvo)
            if adiar:
                _ADIADAS[alvo] = time.time() + adiar
            _EM_CURSO.discard(so_digitos(alvo[1]))


def laco_minutas(vaga, espera=60):
    N.ATUAL.chat = N.CHAT_ID
    while True:
        time.sleep(espera)
        try:
            espera = _uma_minuta(vaga)
        except Exception as erro:
            N.evento("erro", onde="laco_minutas", erro=repr(erro)[:300])
            espera = 60


def _abrir(m):
    m.pop("guardada", None)
    m.update(por=US.nome_de(N.chat_atual()), criado_em=datetime.now().isoformat(timespec="minutes"))
    RD.gravar_minuta(m)
    _arquivo(so_digitos(m["numero"])).unlink(missing_ok=True)


def responder(digitos, msg_id=None):
    if not re.fullmatch(r"[0-9]{13,17}", digitos) or US.nivel_de(N.chat_atual()) != "admin":
        return
    numero = N.modulo_resumo().formatar_numero(digitos)
    if not US.pode_ver_processo(N.chat_atual(), numero):
        return
    pasta = AN.pasta_do_processo(numero)
    if not pasta or not N.modulo_resumo().tem_analise(pasta):
        N.enviar("🧠 A análise deste processo está desatualizada ou ainda não foi feita. Analise antes de responder.",
                 botoes={"inline_keyboard": [[N.b("🧠 Analisar", f"anl:{digitos}"), N.b("🗂️ Cartão", f"pc:{digitos}")]]})
        return
    if _medicao(pasta, AN._ler_analise_da_pasta(pasta)):    # tem conferência e modelo próprios
        AN.responder_medicao(digitos, msg_id)
        return
    with _TRAVA:
        existia = _arquivo(digitos).exists()
        m = _guardada(digitos, pasta)
        if m and not m.get("sem_resposta"):
            _abrir(m)
    if m and m.get("sem_resposta"):
        return _mostrar_motivo(digitos, m["sem_resposta"])
    if m:
        return RD.mostrar_minuta(m["id"], msg_id)
    if existia:
        N.enviar("🔄 O processo mudou; estou refazendo.")
    _pedir(digitos)


@FP.pesado("redação e conferência", processo=lambda digitos: digitos, admin=True, paralelo=True)
def _pedir(digitos):
    numero = N.modulo_resumo().formatar_numero(digitos)
    painel = N.Painel("Responder", "✍️")

    def alvo():
        try:
            with RT.trava_processo(numero):
                pasta = AN.pasta_do_processo(numero)
                if not pasta or not (pasta / "analise.json").is_file():
                    painel.concluir("Analise o processo antes de responder.", "⚠️")
                    return
                m = _redigir(numero, pasta, painel)
                with _TRAVA:
                    _abrir(m)
        except SemResposta as sem:
            _guardar_motivo(numero, sem)
            painel.concluir("Não há resposta a redigir agora.", "ℹ️")
            _mostrar_motivo(digitos, str(sem))
            return
        except AN.EsperaIA as espera:
            painel.concluir(str(espera), "⏳")
            return
        except Exception as erro:
            N.evento("minuta_guardada", processo=numero, resultado="erro no pedido", erro=type(erro).__name__)
            painel.concluir("Não consegui preparar a resposta. Tente novamente.", "⚠️")
            return
        finally:
            N.tarefa_atual().liberar()
        painel.concluir("Texto pronto. Confira abaixo.")
        RD.mostrar_minuta(m["id"])

    painel.atualizar(None, etapa="Lendo a análise…", forcar=True)
    if not N.tarefa_atual().ocupar(f"resposta de {numero}", painel):
        painel.concluir(N.msg_ocupado(), "⏳")
        return
    N.em_thread(alvo, _entregar_tarefa=True)
