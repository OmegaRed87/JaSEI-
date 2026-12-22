"""Configuração e ofertas de conta e modelo para cada tarefa."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
import threading

_TRAVA_MIGRACAO = threading.Lock()
_FALHAS_MIGRACAO = set()


PADRAO = {
    "versao": 3,
    "modo": "sombra",
    "contas": {
        "conta1": {"fabricante": "claude", "capacidade": 1.0, "ligada": True},
        "conta2": {"fabricante": "claude", "capacidade": 1.0, "ligada": True},
        "conta3": {"fabricante": "claude", "capacidade": 0.5, "ligada": True},
        "agy": {"fabricante": "gemini", "capacidade": 1.0, "ligada": True},
        "agy2": {"fabricante": "gemini", "capacidade": 1.0, "ligada": True},
        "codex": {"fabricante": "codex", "capacidade": 0.5, "ligada": True},
        "codex2": {"fabricante": "codex", "capacidade": 1.0, "ligada": True},
    },
    "modelos": {
        "opus": {"fabricante": "claude", "id_cli": "opus", "ligado": True},
        "sonnet": {"fabricante": "claude", "id_cli": "sonnet", "ligado": True},
        "haiku": {"fabricante": "claude", "id_cli": "haiku", "ligado": True},
        "carbon": {"fabricante": "gemini", "id_cli": "Gemini Carbon (Medium)", "grupo": "Gemini Models", "ligado": True},
        "neon": {"fabricante": "gemini", "id_cli": "Gemini Neon (High)", "grupo": "Gemini Models", "ligado": True},
        # 13/12/2026 (dono): Neon Medium na camada padrão; o High fica para a ponta
        "neon_medium": {"fabricante": "gemini", "id_cli": "Gemini Neon (Medium)", "grupo": "Gemini Models", "ligado": True},
        "hydrogen": {"fabricante": "gemini", "id_cli": "Gemini Hydrogen (High)", "grupo": "Gemini Models", "ligado": True},
        # 18/12/2026 (dono): Helium fica entre o Hydrogen e o Neon; entra na camada padrão antes do Hydrogen
        "helium": {"fabricante": "gemini", "id_cli": "Gemini Helium (High)", "grupo": "Gemini Models", "ligado": True},
        "astra63": {"fabricante": "codex", "id_cli": "gpt-6.3-astra", "ligado": True},
        "astra": {"fabricante": "codex", "id_cli": "gpt-6.2-astra", "ligado": True},
        "sol": {"fabricante": "codex", "id_cli": "gpt-6.2-sol", "ligado": True},
        "terra": {"fabricante": "codex", "id_cli": "gpt-6.1-terra", "ligado": True},
        "luna": {"fabricante": "codex", "id_cli": "gpt-6-luna", "ligado": True},
    },
    # 13/12/2026 (dono): duas camadas para as tarefas do robô.
    "camadas": {
        "padrao": ["terra", "neon_medium", "sonnet", "helium", "hydrogen"],
        "ponta": ["astra63", "opus", "neon"],
    },
    "tarefas": {
        "triagem": "padrao", "analise": "padrao", "redacao": "padrao", "pergunta": "padrao",
        "pensar": "padrao", "contexto": "padrao", "pedido_curto": "padrao",
        "minuciosa": "ponta", "orcamento": "ponta", "conferencia": "ponta", "medicao": "ponta",
        "revisao": "padrao", "dom": "ponta", "melhoria": "ponta",
    },
    "ofertas_desligadas": [],
    "tetos": {},   # 13/12/2026 (dono): lote_dia saiu (cota em jasei/ia/cotas.py); chave mantida por compatibilidade
    "novos": [],
}
ultimo_erro = None

# 13/12/2026 (dono): nomes que ainda podem aparecer em registros de uso.
_ALIASES_TAREFAS = {"diario": "dom", "analise_economica": "analise",
                   "analise_empreendimento": "analise", "plano": "melhoria"}


def _parse_iso(valor):
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        dt = datetime.fromisoformat(valor.strip())
    except ValueError:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone().replace(tzinfo=None)
    return dt


def em_teste(dados_conta, agora=None):
    """2026-12-08 (dono): indica se a conta está em período de teste até a liberação pelo administrador."""
    # 2026-12-22 (auditoria): vencimento dispara só o relatório; teste_ate só sai na liberação.
    return _parse_iso((dados_conta or {}).get("teste_ate")) is not None


def _mesclar(padrao, dados):
    if not isinstance(padrao, dict) or not isinstance(dados, dict):
        return dados
    cfg = deepcopy(padrao)
    for chave, valor in dados.items():
        cfg[chave] = _mesclar(padrao.get(chave), valor)
    return cfg


def _fracao(valor, maximo):
    return type(valor) in (int, float) and 0 < valor <= maximo


def validar(cfg):
    """Devolve os erros da configuração completa; lista vazia indica que ela vale."""
    if not isinstance(cfg, dict):
        return ["a configuração deve ser um objeto"]
    secoes = ("contas", "modelos", "camadas", "tarefas", "tetos")
    erros = [f"{secao} deve ser um objeto" for secao in secoes if not isinstance(cfg.get(secao), dict)]
    if erros:
        return erros

    if type(cfg.get("versao")) is not int or cfg["versao"] != PADRAO["versao"]:
        erros.append("versão de configuração desconhecida")
    if not isinstance(cfg.get("modo"), str) or not cfg["modo"].strip():
        erros.append("modo deve ser um texto não vazio")
    if not isinstance(cfg.get("novos"), list):
        erros.append("novos deve ser uma lista")
    # 2026-12-08 (dono): campos opcionais de ofertas desligadas e modelos novos ignorados.
    if "ofertas_desligadas" in cfg and cfg["ofertas_desligadas"] is not None:
        desligadas = cfg["ofertas_desligadas"]
        if not isinstance(desligadas, list):
            erros.append("ofertas_desligadas deve ser uma lista")
        else:
            for oferta in desligadas:
                conta_o, sep, modelo_o = oferta.partition("/") if isinstance(oferta, str) else ("", "", "")
                if not isinstance(oferta, str) or not sep or not conta_o.strip() or not modelo_o.strip() or "/" in modelo_o:
                    erros.append(f"oferta desligada inválida: {oferta!r}")
    if "novos_ignorados" in cfg and cfg["novos_ignorados"] is not None:
        ignorados = cfg["novos_ignorados"]
        if not isinstance(ignorados, list) or any(not isinstance(item, str) for item in ignorados):
            erros.append("novos_ignorados deve ser uma lista de textos")
    # 2026-12-09 (dono): marcador de migração única de gemini_desligadas para o catálogo.
    if "gemini_desligadas_migradas" in cfg and not isinstance(cfg["gemini_desligadas_migradas"], bool):
        erros.append("gemini_desligadas_migradas deve ser booleano")
    if "lote_dia" in cfg["tetos"] and not _fracao(cfg["tetos"]["lote_dia"], 1):
        erros.append("teto lote_dia deve ficar em (0, 1]")

    fabricantes = ("claude", "gemini", "codex")
    for conta, dados in cfg["contas"].items():
        if not isinstance(dados, dict):
            erros.append(f"conta {conta} deve ser um objeto")
            continue
        fabricante = dados.get("fabricante")
        esperado = PADRAO["contas"].get(conta, {}).get("fabricante")
        if fabricante not in fabricantes or (esperado and fabricante != esperado):
            erros.append(f"fabricante inválido para a conta {conta}")
        if not _fracao(dados.get("capacidade"), 2):
            erros.append(f"capacidade da conta {conta} deve ficar em (0, 2]")
        if not isinstance(dados.get("ligada"), bool):
            erros.append(f"ligada deve ser booleano na conta {conta}")
        # 2026-12-08 (dono): prazo do período de teste e lista opcional de modelos por conta.
        if "teste_ate" in dados and dados["teste_ate"] is not None:
            if _parse_iso(dados["teste_ate"]) is None:
                erros.append(f"teste_ate inválido na conta {conta}")
        # 2026-12-09 (dono): grupo de cota opcional por conta para contas que compartilham a mesma assinatura.
        if "grupo_cota" in dados and dados["grupo_cota"] is not None:
            if not isinstance(dados["grupo_cota"], str) or not dados["grupo_cota"].strip():
                erros.append(f"grupo_cota inválido na conta {conta}")
        if "modelos" in dados and dados["modelos"] is not None:
            modelos_c = dados["modelos"]
            if not isinstance(modelos_c, list):
                erros.append(f"modelos da conta {conta} deve ser uma lista")
            else:
                for m_chave in modelos_c:
                    if not isinstance(m_chave, str) or m_chave not in cfg["modelos"]:
                        erros.append(f"conta {conta} cita modelo inexistente: {m_chave}")
        if "camadas_modelos" in dados and dados["camadas_modelos"] is not None:
            cm = dados["camadas_modelos"]
            if not isinstance(cm, dict):
                erros.append(f"camadas_modelos da conta {conta} deve ser um objeto")
            else:
                for m_chave, cams in cm.items():
                    if not isinstance(m_chave, str) or m_chave not in cfg["modelos"]:
                        erros.append(f"conta {conta} cita modelo inexistente em camadas_modelos: {m_chave}")
                    if not isinstance(cams, list) or any(not isinstance(c, str) or c not in cfg["camadas"] for c in cams):
                        erros.append(f"camadas inválidas na conta {conta} para {m_chave}")

    for modelo, dados in cfg["modelos"].items():
        if not isinstance(dados, dict):
            erros.append(f"modelo {modelo} deve ser um objeto")
            continue
        if dados.get("fabricante") not in fabricantes:
            erros.append(f"fabricante inválido para o modelo {modelo}")
        if not isinstance(dados.get("id_cli"), str) or not dados["id_cli"].strip():
            erros.append(f"id_cli ausente no modelo {modelo}")
        if not isinstance(dados.get("ligado"), bool):
            erros.append(f"ligado deve ser booleano no modelo {modelo}")
        # 2026-12-09 (dono): esforço opcional (Claude e Codex).
        if "esforco" in dados and dados["esforco"] is not None:
            if not isinstance(dados["esforco"], str) or not dados["esforco"].strip():
                erros.append(f"esforco inválido no modelo {modelo}")

    for camada, modelos in cfg["camadas"].items():
        if not isinstance(modelos, list):
            erros.append(f"camada {camada} deve ser uma lista de modelos")
            continue
        for modelo in modelos:
            if not isinstance(modelo, str) or modelo not in cfg["modelos"]:
                erros.append(f"camada {camada} cita modelo inexistente: {modelo}")
    for tarefa, camada in cfg["tarefas"].items():
        if not isinstance(camada, str) or camada not in cfg["camadas"]:
            erros.append(f"tarefa {tarefa} cita camada inexistente: {camada}")
    for camada in PADRAO["camadas"]:
        if camada not in cfg["camadas"]:
            erros.append(f"camada {camada} ausente")
    for camada in cfg["camadas"].keys() - PADRAO["camadas"].keys():
        erros.append(f"camada desconhecida: {camada}")
    return erros


def _validar_ou_falhar(cfg):
    erros = validar(cfg)
    if erros:
        raise ValueError("\n".join(erros))


def grupo_cota(cfg, conta):
    """2026-12-09 (dono): grupo de cota da conta (padrão: a própria conta)."""
    cfg = cfg or {}
    if "_grupos_cota" in cfg:
        return cfg["_grupos_cota"].get(conta, conta)
    dados = (cfg.get("contas") or {}).get(conta) or {}
    grupo = dados.get("grupo_cota")
    if isinstance(grupo, str) and grupo.strip():
        return grupo.strip()
    return conta


def _identidade_conta(conta, fabricante):
    try:
        if fabricante == "claude":
            from jasei import contas_claude as CC
            return (CC.identidade(conta) or {}) if CC.pasta(conta) else {}
        if fabricante in ("gemini", "codex"):
            from jasei import antigravity as AG, contas_claude as CC
            if conta in AG.CONTAS:
                if fabricante == "gemini":
                    # 2026-12-09 (dono): recupera a última identidade confirmada se o log rodou.
                    return CC._identidade_slot(conta, CC.ler()) or {}
                return AG.identidade(conta) or {}
    except Exception:
        pass
    return {}


def _aplicar_grupos_cota(cfg):
    """2026-12-09 (dono): contas do mesmo fabricante com e-mail e organização iguais dividem o grupo_cota."""
    por_identidade = {}
    contas = cfg.get("contas") or {}
    for conta, dados in contas.items():
        if not isinstance(dados, dict):
            continue
        fab = dados.get("fabricante")
        ident = _identidade_conta(conta, fab)
        email = (ident.get("email") or "").strip().lower()
        if not email:
            continue
        org = (ident.get("org") or "").strip().lower()
        por_identidade.setdefault((fab, email, org), []).append(conta)

    # 2026-12-09 (dono): resolve o grupo em memória e só vincula identidades confirmadas iguais.
    grupos = {}
    for (fab, _, _), membros in por_identidade.items():
        if len(membros) < 2:
            continue
        nomes_ocupados = {nome for c, dados in contas.items() if c not in membros
                          and isinstance(dados, dict) and dados.get("fabricante") == fab
                          for nome in (c, (dados.get("grupo_cota") or "").strip())}
        lider = next((nome.strip() for c in membros
                      if isinstance(nome := contas[c].get("grupo_cota"), str)
                      and nome.strip() and nome.strip() not in nomes_ocupados), membros[0])
        grupos.update(dict.fromkeys(membros, lider))
    if grupos or any(isinstance(d, dict) and d.get("grupo_cota") for d in contas.values()):
        cfg["_grupos_cota"] = grupos
    else:
        cfg.pop("_grupos_cota", None)
    return cfg


def _corrigir_grupos_gemini(cfg):
    # 2026-12-22 (auditoria): corrige modelos Claude/GPT no agy gravados como "Gemini Models".
    modelos = cfg.get("modelos")
    if not isinstance(modelos, dict):
        return
    if not any(isinstance(d, dict) and d.get("fabricante") == "gemini"
               and isinstance(d.get("id_cli"), str) and d.get("grupo") for d in modelos.values()):
        return
    from jasei import antigravity as AG
    for dados in modelos.values():
        if not isinstance(dados, dict) or dados.get("fabricante") != "gemini":
            continue
        id_cli = dados.get("id_cli")
        if isinstance(id_cli, str) and id_cli.strip() and dados.get("grupo"):
            esperado = AG.grupo_uso_modelo(id_cli)
            if dados["grupo"] != esperado:
                dados["grupo"] = esperado


def _mesclar_declarado(dados):
    cfg = _mesclar(PADRAO, dados)
    modelos = dados.get("modelos", {})
    if isinstance(modelos, dict) and isinstance(cfg["camadas"], dict):
        ids = {m.get("id_cli") for m in modelos.values()
               if isinstance(m, dict) and isinstance(m.get("id_cli"), str)}
        usados = {chave for camada in cfg["camadas"].values() if isinstance(camada, list)
                  for chave in camada if isinstance(chave, str)}
        for chave, modelo in PADRAO["modelos"].items():
            if chave not in modelos and modelo["id_cli"] in ids:
                if chave in usados:
                    cfg["modelos"][chave]["ligado"] = False
                else:
                    cfg["modelos"].pop(chave)
    _corrigir_grupos_gemini(cfg)
    return cfg


def _migrar_v1(dados):
    antigas = dados.get("camadas", {})
    modelos = dados.get("modelos", {})
    if not isinstance(antigas, dict) or not isinstance(modelos, dict):
        raise ValueError("camadas e modelos devem ser objetos")
    completos = _mesclar(PADRAO["modelos"], modelos)
    por_id, aliases = {}, {}
    for chave in sorted(modelos, key=lambda chave: chave in PADRAO["modelos"]):
        modelo = completos[chave]
        if not isinstance(modelo, dict) or not isinstance(id_cli := modelo.get("id_cli"), str):
            continue
        canonico = por_id.setdefault(id_cli, chave)
        if canonico != chave:
            aliases[chave] = canonico
            if modelo.get("ligado") is False:
                modelos[canonico]["ligado"] = False
            del modelos[chave]
    aliases.update({chave: por_id[modelo["id_cli"]] for chave, modelo in PADRAO["modelos"].items()
                    if chave not in modelos and modelo["id_cli"] in por_id})
    camadas = {
        camada: list(dict.fromkeys(aliases.get(chave, chave) for chave in chaves))
        for camada, chaves in PADRAO["camadas"].items()
    }
    incluidos = set(camadas["ponta"] + camadas["padrao"])
    for destino, origens in (("ponta", ("complexa", "planejamento")), ("padrao", ("dia", "economica"))):
        for origem in origens:
            lista = antigas.get(origem, [])
            if not isinstance(lista, list) or any(not isinstance(chave, str) for chave in lista):
                raise ValueError(f"camada {origem} deve ser uma lista de modelos")
            for chave in lista:
                chave = aliases.get(chave, chave)
                # 13/12/2026 (dono): modelo conhecido fora das camadas novas saiu de propósito; só o acrescentado pelo dono segue
                if chave not in incluidos and chave not in PADRAO["modelos"]:
                    camadas[destino].append(chave)
                    incluidos.add(chave)
    dados.update(versao=3, camadas=camadas, tarefas=deepcopy(PADRAO["tarefas"]))
    dados.pop("economica_liberada", None)
    if aliases:
        contas = dados.get("contas")
        for conta in contas.values() if isinstance(contas, dict) else ():
            if isinstance(conta, dict) and isinstance(conta.get("modelos"), list):
                conta["modelos"] = [aliases.get(m, m) if isinstance(m, str) else m for m in conta["modelos"]]
        if isinstance(dados.get("ofertas_desligadas"), list):
            for i, oferta in enumerate(dados["ofertas_desligadas"]):
                if isinstance(oferta, str):
                    conta, sep, modelo = oferta.partition("/")
                    dados["ofertas_desligadas"][i] = conta + sep + aliases.get(modelo, modelo)


def _migrar_v2(dados):
    camadas, tarefas = dados.get("camadas", {}), dados.get("tarefas", {})
    if not isinstance(camadas, dict) or not isinstance(tarefas, dict):
        raise ValueError("camadas e tarefas devem ser objetos")
    antigas, camadas = camadas, {}
    for camada, modelos in PADRAO["camadas"].items():
        anteriores = antigas.get(camada, [])
        if not isinstance(anteriores, list) or any(not isinstance(m, str) for m in anteriores):
            raise ValueError(f"camada {camada} deve ser uma lista de modelos")
        extras = dict.fromkeys(m for m in anteriores if m not in PADRAO["modelos"])
        camadas[camada] = [*modelos, *extras]
    for tarefa in dict.fromkeys((*tarefas, *PADRAO["tarefas"])):
        camada = tarefas.get(tarefa)
        if tarefa == "revisao" or not isinstance(camada, str) or camada not in camadas:
            tarefas[tarefa] = PADRAO["tarefas"].get(tarefa, "padrao")
    dados.update(versao=3, camadas=camadas, tarefas=tarefas)
    _incluir_neon_medium(dados.get("contas"), ler_inventario())


def incluir_neon_medium(conta, ids):
    modelos = conta.get("modelos")
    if (conta.get("fabricante") == "gemini" and isinstance(modelos, list) and "neon" in modelos
            and "neon_medium" not in modelos and isinstance(ids, list)
            and PADRAO["modelos"]["neon_medium"]["id_cli"] in ids):
        modelos.append("neon_medium")


def _incluir_neon_medium(contas, inventario):
    inventariadas = inventario.get("contas")
    if not isinstance(contas, dict) or not isinstance(inventariadas, dict):
        return
    for conta, dados in contas.items():
        registro = inventariadas.get(conta)
        if isinstance(dados, dict) and isinstance(registro, dict):
            incluir_neon_medium({**PADRAO["contas"].get(conta, {}), **dados}, registro.get("modelos"))


def _ler_declarado():
    global ultimo_erro
    caminho = N.BASE / "estado" / "gestao_ia.json"
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    if not isinstance(dados, dict):
        raise ValueError("a configuração deve ser um objeto")
    versao = dados.get("versao", 1)
    if versao == 1:
        _migrar_v1(dados)
    if isinstance(dados.get("tarefas"), dict):
        tarefas = dados["tarefas"]
        for antiga, nova in _ALIASES_TAREFAS.items():
            if antiga in tarefas:
                tarefas.setdefault(nova, tarefas.pop(antiga))
    if versao == 2:
        _migrar_v2(dados)
    if versao in (1, 2):
        _validar_ou_falhar(_mesclar_declarado(dados))
        try:
            N._gravar_json_atomico(caminho, dados, indent=2)
        except OSError as erro:
            ultimo_erro = str(erro)
            if caminho not in _FALHAS_MIGRACAO:
                _FALHAS_MIGRACAO.add(caminho)
                N.evento("erro", onde="migracao_catalogo_ia", erro=ultimo_erro)
        else:
            _FALHAS_MIGRACAO.discard(caminho)
    return dados


def ler():
    global ultimo_erro
    try:
        with _TRAVA_MIGRACAO:
            ultimo_erro = None
            cfg = _mesclar_declarado(_ler_declarado())
            _validar_ou_falhar(cfg)
        return _aplicar_grupos_cota(cfg)
    except FileNotFoundError:
        return _aplicar_grupos_cota(deepcopy(PADRAO))
    except (OSError, ValueError) as erro:
        ultimo_erro = str(erro)
        return _aplicar_grupos_cota(deepcopy(PADRAO))


def gravar(cfg):
    _validar_ou_falhar(cfg)
    # 2026-12-09 (dono): a configuração guarda apenas o grupo declarado pelo admin.
    persistente = {chave: valor for chave, valor in cfg.items() if chave != "_grupos_cota"}
    N._gravar_json_atomico(N.BASE / "estado" / "gestao_ia.json", persistente, indent=2)


def migrar_desligamentos(registro=None) -> bool:
    """2026-12-09 (dono): migra gemini_desligadas uma única vez para ligada=False no catálogo."""
    with _TRAVA_MIGRACAO:
        try:
            declarado = _ler_declarado()
            cfg = _mesclar_declarado(declarado)
            _validar_ou_falhar(cfg)
        except FileNotFoundError:
            declarado, cfg = {}, deepcopy(PADRAO)
        except (OSError, ValueError):
            return False
        if cfg.get("gemini_desligadas_migradas") is True:
            return False
        if registro is None:
            from jasei import contas_claude as CC
            try:
                registro = CC._ler_registro(CC.arq())
            except (OSError, ValueError):
                return False
            if registro is None:
                return False
        if not isinstance(registro, dict):
            return False
        desligadas = registro.get("gemini_desligadas")
        if "gemini_desligadas" in registro and (not isinstance(desligadas, list)
                                                 or any(not isinstance(c, str) for c in desligadas)):
            return False
        from jasei import antigravity as AG

        # 2026-12-09 (dono): a escolha gravada pelo admin tem precedência sobre o legado e o padrão.
        declaradas = declarado.get("contas") or {}
        for conta, dados_c in cfg["contas"].items():
            if "ligada" not in declaradas.get(conta, {}):
                if conta in (desligadas or ()) or (desligadas is None and conta in AG.CONTAS
                                                    and not AG.ligada(conta, registro)):
                    dados_c["ligada"] = False
        cfg["gemini_desligadas_migradas"] = True
        try:
            gravar(cfg)
        except OSError:
            return False
        return True


def ler_piloto():
    cfg = ler()
    if not cfg.get("gemini_desligadas_migradas") and migrar_desligamentos():
        return ler()
    return cfg


def conta_ligada(cfg, conta):
    from jasei import antigravity as AG, contas_claude as CC

    dados = cfg["contas"].get(conta)
    if dados is not None and not dados["ligada"]:
        return False
    if dados is not None and cfg.get("gemini_desligadas_migradas"):
        return True
    # 2026-12-09 (dono): até concluir a migração, conserva a exclusão legada.
    try:
        registro = CC._ler_registro(CC.arq()) or {}
        desligadas = registro.get("gemini_desligadas", [])
        if not isinstance(desligadas, list) or any(not isinstance(c, str) for c in desligadas):
            return False
        return AG.ligada(conta, registro) if conta in AG.CONTAS else CC.ligado(conta, registro)
    except (OSError, ValueError):
        return False


def ler_inventario():
    """Sem inventário legível, a disponibilidade dos modelos é desconhecida."""
    try:
        caminho = N.BASE / "estado" / "gestao_ia_inventario.json"
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


_TRAVA_OFERTAS = threading.Lock()


def _arq_ofertas_temporarias():
    return N.BASE / "estado" / "ia_ofertas_indisponiveis.json"


def _ofertas_temporarias(agora):
    if agora.tzinfo is not None:
        agora = agora.astimezone().replace(tzinfo=None)
    try:
        dados = json.loads(_arq_ofertas_temporarias().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {oferta: prazo for oferta, prazo in dados.items()
            if (ate := _parse_iso(prazo)) is not None and ate > agora} if isinstance(dados, dict) else {}


def suspender_oferta(conta, id_cli, agora):
    with _TRAVA_OFERTAS:
        dados = _ofertas_temporarias(agora)
        dados[f"{conta}/{id_cli}"] = (agora + timedelta(hours=12)).isoformat()
        N._gravar_json_atomico(_arq_ofertas_temporarias(), dados)


# 17/12/2026 (dono): o Haiku rodou 4 revisões no fim da noite de 16/12 e nenhuma gravou o revisao.json.
MODELOS_FORA_DA_TAREFA = {"revisao": frozenset({"haiku"})}


def _ofertas_da_camada(cfg, camada, inventario, agora=None, tarefa=None):
    contas_inventariadas = (inventario or {}).get("contas") or {}
    desligadas = set(cfg.get("ofertas_desligadas") or ())
    suspensas = _ofertas_temporarias(agora or datetime.now())
    fora = MODELOS_FORA_DA_TAREFA.get(normalizar_tarefa(tarefa), ())
    modelos_camada = list(cfg["camadas"][camada])
    # 2026-12-22 (auditoria): inclui modelos liberados nessa camada apenas para contas específicas.
    for dados_conta in cfg["contas"].values():
        if not isinstance(dados_conta, dict):
            continue
        for m_chave, cams in (dados_conta.get("camadas_modelos") or {}).items():
            if isinstance(cams, list) and camada in cams and m_chave in cfg["modelos"] and m_chave not in modelos_camada:
                modelos_camada.append(m_chave)
    for modelo in modelos_camada:
        if modelo in fora:
            continue
        dados_modelo = cfg["modelos"][modelo]
        if not dados_modelo["ligado"]:
            continue
        for conta, dados_conta in cfg["contas"].items():
            if not dados_conta["ligada"] or dados_conta["fabricante"] != dados_modelo["fabricante"]:
                continue
            # 2026-12-08 (dono): respeita ofertas desligadas, modelos da conta e período de teste.
            if f"{conta}/{modelo}" in desligadas or f"{conta}/{dados_modelo['id_cli']}" in suspensas:
                continue
            modelos_conta = dados_conta.get("modelos")
            if modelos_conta is not None and modelo not in modelos_conta:
                continue
            camadas_conta = (dados_conta.get("camadas_modelos") or {}).get(modelo)
            if camadas_conta is not None:
                if camada not in camadas_conta:
                    continue
            elif modelo not in cfg["camadas"][camada]:
                continue
            if camada == "ponta" and em_teste(dados_conta, agora):
                continue
            registro = contas_inventariadas.get(conta) if isinstance(contas_inventariadas, dict) else None
            ids = registro.get("modelos") if isinstance(registro, dict) else None
            if not isinstance(ids, list):
                # 2026-12-08 (dono): com inventário lido, conta sem lista não oferta (o /model é a verdade)
                if contas_inventariadas:
                    continue
                yield conta, modelo
            elif dados_modelo["id_cli"] in ids:
                yield conta, modelo


def normalizar_tarefa(tarefa):
    return _ALIASES_TAREFAS.get(tarefa, tarefa) if isinstance(tarefa, str) else tarefa


def camada_da_tarefa(cfg, tarefa):
    return cfg["tarefas"].get(normalizar_tarefa(tarefa), "padrao")


def camadas_da_tarefa(cfg, tarefa):
    # O seletor compartilha esta interface com o piloto.
    yield camada_da_tarefa(cfg, tarefa)


def ofertas(cfg, tarefa, inventario, agora=None):
    """Lista as ofertas da camada da tarefa."""
    from jasei.ia import saude

    problemas = saude.problemas()
    return [(conta, modelo) for conta, modelo in _ofertas_da_camada(
        cfg, camada_da_tarefa(cfg, tarefa), inventario, agora=agora, tarefa=tarefa) if conta not in problemas]


# nucleo carrega o robô, que consulta o catálogo ao importar o piloto.
from jasei import nucleo as N  # noqa: E402
