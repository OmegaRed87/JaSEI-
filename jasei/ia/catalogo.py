"""Configuração e ofertas de conta e modelo para cada tarefa."""
import json
from copy import deepcopy

from jasei import nucleo as N


PADRAO = {
    "versao": 1,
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
        "carbon": {"fabricante": "gemini", "id_cli": "Gemini 4 Carbon (Medium)", "grupo": "Gemini Models", "ligado": True},
        "neon": {"fabricante": "gemini", "id_cli": "Gemini 4 Neon (High)", "grupo": "Gemini Models", "ligado": True},
        "hydrogen": {"fabricante": "gemini", "id_cli": "Gemini 4 Hydrogen (High)", "grupo": "Gemini Models", "ligado": True},
        "astra": {"fabricante": "codex", "id_cli": "gpt-6.2-astra", "ligado": True},
        "sol": {"fabricante": "codex", "id_cli": "gpt-6.2-sol", "ligado": True},
        "terra": {"fabricante": "codex", "id_cli": "gpt-6.1-terra", "ligado": True},
        "luna": {"fabricante": "codex", "id_cli": "gpt-6-luna", "ligado": True},
    },
    "camadas": {
        "complexa": ["opus", "sol", "neon"],
        "dia": ["neon", "hydrogen", "sonnet"],
        "planejamento": ["astra", "carbon"],
        "economica": ["haiku", "terra", "luna"],
    },
    "tarefas": {
        "minuciosa": "complexa", "analise_empreendimento": "complexa", "orcamento": "complexa",
        "conferencia": "complexa", "medicao": "complexa", "revisao": "complexa", "dom": "complexa",
        "analise": "dia", "redacao": "dia", "pergunta": "dia", "pensar": "dia",
        "triagem": "dia", "contexto": "dia",
        "analise_economica": "economica",  # 2026-12-08 (dono): análise de dia após a triagem
        "plano": "planejamento", "melhoria": "planejamento",
    },
    "economica_liberada": [],
    "tetos": {"lote_dia": 0.55},
    "novos": [],
}
ultimo_erro = None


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
    liberadas = cfg.get("economica_liberada")
    if not isinstance(liberadas, list) or any(not isinstance(tarefa, str) for tarefa in liberadas):
        erros.append("economica_liberada deve ser uma lista de tarefas")
    if not _fracao(cfg["tetos"].get("lote_dia"), 1):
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
    for camada in ("dia", "economica"):
        if camada not in cfg["camadas"]:
            erros.append(f"camada {camada} ausente")
    return erros


def _validar_ou_falhar(cfg):
    erros = validar(cfg)
    if erros:
        raise ValueError("\n".join(erros))


def ler():
    global ultimo_erro
    ultimo_erro = None
    try:
        caminho = N.BASE / "estado" / "gestao_ia.json"
        cfg = _mesclar(PADRAO, json.loads(caminho.read_text(encoding="utf-8")))
        _validar_ou_falhar(cfg)
        return cfg
    except FileNotFoundError:
        return deepcopy(PADRAO)
    except (OSError, ValueError) as erro:
        ultimo_erro = str(erro)
        return deepcopy(PADRAO)


def gravar(cfg):
    _validar_ou_falhar(cfg)
    N._gravar_json_atomico(N.BASE / "estado" / "gestao_ia.json", cfg, indent=2)


def ler_inventario():
    """Sem inventário legível, a disponibilidade dos modelos é desconhecida."""
    try:
        caminho = N.BASE / "estado" / "gestao_ia_inventario.json"
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _ofertas_da_camada(cfg, camada, inventario):
    contas_inventariadas = (inventario or {}).get("contas") or {}
    for modelo in cfg["camadas"][camada]:
        dados_modelo = cfg["modelos"][modelo]
        if not dados_modelo["ligado"]:
            continue
        for conta, dados_conta in cfg["contas"].items():
            if not dados_conta["ligada"] or dados_conta["fabricante"] != dados_modelo["fabricante"]:
                continue
            registro = contas_inventariadas.get(conta) if isinstance(contas_inventariadas, dict) else None
            ids = registro.get("modelos") if isinstance(registro, dict) else None
            if not isinstance(ids, list) or dados_modelo["id_cli"] in ids:
                yield conta, modelo


def camada_da_tarefa(cfg, tarefa):
    return cfg["tarefas"].get(tarefa, "dia")


def camadas_da_tarefa(cfg, tarefa):
    camada = camada_da_tarefa(cfg, tarefa)
    yield camada
    if camada != "economica" and tarefa in cfg["economica_liberada"]:
        yield "economica"


def ofertas(cfg, tarefa, inventario):
    """Lista as ofertas da camada própria e, se liberada, as da econômica."""
    return [(conta, modelo)
            for camada in camadas_da_tarefa(cfg, tarefa)
            for conta, modelo in _ofertas_da_camada(cfg, camada, inventario)]
