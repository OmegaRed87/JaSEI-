"""🎬 Vídeos (institucional e tutorial das funções) e figurinha do Já SEI! (botão na Ajuda e envio único com a mensagem do dia)."""
import json

from sei_arquivo import gravar_atomico

from jasei import nucleo as N

PACOTE_MARCAS = "jasei_marcas_by_jasei_bot"
FIGURINHA_INDICE = 2                       # bandeira de Goiânia → marca da Prefeitura → logo do Já SEI!
# qual: (arquivo em midia/, legenda, chave do file_id no cache)
# 2026-12-07.1 (dono): cada vídeo vai com um texto sobre ele
VIDEOS = {"institucional": ("video_institucional.mp4",
                            "🎬 <b>Conheça o Já SEI!</b>\n\nO assistente das caixas do SEI da SEINFRA: todos os dias ele lê "
                            "os processos da sua unidade e organiza tudo em cartões aqui no Telegram, para você decidir "
                            "com segurança.", "video"),
          "funcoes": ("video_funcoes.mp4",
                      "🎬 <b>As funções do Já SEI!</b>\n\nUm tour de 3 minutos pelos botões: Caixa, cartão do processo, "
                      "Produzir documento, Novidades, Pendências, Situação, Diário, Buscar, Pergunte, Estatísticas e "
                      "Ajuda. No fim, um desafio rápido.\n\nPara rever: ℹ️ Ajuda → ℹ️ Vídeo das funções", "video_funcoes")}


def arquivo_video(qual="institucional"):
    return N.BASE / "midia" / VIDEOS[qual][0]     # fora do git (lista branca)


def _cache():
    return N.BASE / "estado" / "_midia.json"


def _ler_cache():
    try:
        return json.loads(_cache().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def enviar_video(chat, qual="institucional"):
    """Manda o vídeo; o 1º envio sobe o arquivo e guarda o file_id, os demais reaproveitam."""
    _arq, legenda, chave = VIDEOS[qual]
    cache = _ler_cache()
    dados = {"chat_id": chat, "caption": legenda, "parse_mode": "HTML", "supports_streaming": "true"}
    try:
        if cache.get(chave):
            r = N.api("sendVideo", {**dados, "video": cache[chave]})
        else:
            if not arquivo_video(qual).exists():
                return False
            r = N.api("sendVideo", dados, arquivo=arquivo_video(qual), timeout=600, campo="video")
            fid = ((r.get("result") or {}).get("video") or {}).get("file_id")
            if fid:
                gravar_atomico(_cache(), json.dumps({**_ler_cache(), chave: fid}))
        return r.get("ok") is True
    except Exception as e:
        N.evento("erro", onde="enviar_video", erro=repr(e)[:200])
        return False


def enviar_figurinha(chat):
    try:
        s = N.api("getStickerSet", {"name": PACOTE_MARCAS}).get("result") or {}
        fid = s["stickers"][FIGURINHA_INDICE]["file_id"]
        return N.api("sendSticker", {"chat_id": chat, "sticker": fid}).get("ok") is True
    except Exception as e:
        N.evento("erro", onde="enviar_figurinha", erro=repr(e)[:200])
        return False


def boas_vindas(chat):
    """Fim do cadastro de quem entrou: vídeo e figurinha depois das perguntas (pedido do dono, 30/11/2026).
    2026-12-06.11 (dono): depois do institucional vai o tutorial 🎬 As funções do Já SEI!."""
    enviar_video(chat)
    enviar_video(chat, "funcoes")
    enviar_figurinha(chat)


def botao_video(qual="institucional"):
    """Botões 🎬 da Ajuda: manda o vídeo para quem pediu."""
    if not enviar_video(N.chat_atual(), qual):
        N.enviar("⚠️ Não consegui enviar o vídeo agora. Tente de novo em alguns minutos.")
