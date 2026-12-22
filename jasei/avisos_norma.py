"""📢 Avisos de mudança normativa (2026-12-07.5, pedido do dono): ato do Diário Oficial que afeta uma caixa em que o
Já SEI! está instalado vira um aviso, com o documento, entregue junto com o bom dia a quem trabalha nessa caixa."""
from sei_resumo import ler_estado_do_robo
import threading
from datetime import date, timedelta
from pathlib import Path

from jasei import nucleo as N

TRAVA = threading.RLock()
VALIDADE_DIAS = 7          # aviso não entregue em uma semana (pessoa sem bom dia) deixa de sair


def _arq():
    return N.BASE / "estado" / "_avisos_norma.json"


def ler():
    try:
        dados = ler_estado_do_robo(_arq())
        if not isinstance(dados.setdefault("avisos", []), list):
            raise ValueError("Lista de avisos inválida")
        return dados
    except (OSError, ValueError) as erro:
        N.evento("erro", onde="avisos_norma", erro=repr(erro)[:300])
        raise


def adicionar(ident, caixas, texto, arquivos=(), legenda=""):
    """Enfileira (uma vez por ident). caixas: siglas afetadas; texto em HTML; arquivos: PDFs para leitura e consulta."""
    with TRAVA:
        d = ler()
        if any(a["id"] == ident for a in d["avisos"]):
            return False
        d["avisos"].append({"id": ident, "caixas": sorted(set(caixas)), "texto": texto, "arquivos": [str(a) for a in arquivos],
                            "legenda": legenda, "criado": date.today().isoformat(), "enviados": []})
        d["avisos"] = d["avisos"][-50:]
        _arq().parent.mkdir(parents=True, exist_ok=True)
        N._gravar_json_atomico(_arq(), d)
        return True


def enviar_para(chat, hoje=None):
    """Depois do bom dia de chat: os avisos das caixas dela ainda não entregues. Devolve quantos foram."""
    hoje = hoje or date.today()
    feitos = 0
    with TRAVA:
        d = ler()
        for a in d["avisos"]:
            caixas = set(a["caixas"])
            if chat in a["enviados"] or not caixas.intersection(US.unidades_do_chat(chat)):
                continue
            if date.fromisoformat(a["criado"]) < hoje - timedelta(days=VALIDADE_DIAS):
                continue
            chave = str(chat)
            progresso = a.setdefault("progresso", {})
            inicio = progresso.get(chave, 0)
            if any(not Path(arq).is_file() for arq in a["arquivos"][inicio:]):
                N.evento("erro", onde="avisos_norma", aviso=a["id"], erro="Anexo indisponível")
                continue
            if chave not in progresso:
                if N.enviar(a["texto"], chat=chat, html=True, previa=False, enriquecer=False) is None:
                    continue
                progresso[chave] = 0
                N._gravar_json_atomico(_arq(), d)
            for indice, arq in enumerate(a["arquivos"][inicio:], inicio + 1):
                if not caixas.intersection(US.unidades_do_chat(chat)):
                    break
                resposta = N.api("sendDocument", {"chat_id": chat, "caption": a.get("legenda", "")[:1000],
                                                  "parse_mode": "HTML"}, arquivo=arq, timeout=180)
                if not resposta or not resposta.get("ok"):
                    break
                progresso[chave] = indice
                N._gravar_json_atomico(_arq(), d)
            else:
                del progresso[chave]
                a["enviados"].append(chat)
                feitos += 1
                N._gravar_json_atomico(_arq(), d)
    return feitos


import jasei.usuarios as US  # noqa: E402
