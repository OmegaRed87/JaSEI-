"""🎬 Vídeo institucional e figurinha do Já SEI! (botão na Ajuda e envio único com a mensagem do dia)."""
import json

from sei_arquivo import gravar_atomico

from jasei import nucleo as N

PACOTE_MARCAS = "jasei_marcas_by_jasei_bot"
FIGURINHA_INDICE = 2                       # bandeira de Goiânia → marca da Prefeitura → logo do Já SEI!
LEGENDA = "🎬 Vídeo Já SEI!"


def arquivo_video():
    return N.BASE / "midia" / "video_institucional.mp4"     # fora do git (lista branca)


def _cache():
    return N.BASE / "estado" / "_midia.json"


def _ler_cache():
    try:
        return json.loads(_cache().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def enviar_video(chat):
    """Manda o vídeo; o 1º envio sobe o arquivo e guarda o file_id, os demais reaproveitam."""
    cache = _ler_cache()
    dados = {"chat_id": chat, "caption": LEGENDA, "parse_mode": "HTML", "supports_streaming": "true"}
    try:
        if cache.get("video"):
            r = N.api("sendVideo", {**dados, "video": cache["video"]})
        else:
            if not arquivo_video().exists():
                return False
            r = N.api("sendVideo", dados, arquivo=arquivo_video(), timeout=600, campo="video")
            fid = ((r.get("result") or {}).get("video") or {}).get("file_id")
            if fid:
                gravar_atomico(_cache(), json.dumps({**cache, "video": fid}))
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
    """Fim do cadastro de quem entrou: vídeo e figurinha depois das perguntas (pedido do dono, 30/11/2026)."""
    enviar_video(chat)
    enviar_figurinha(chat)


def botao_video():
    """Botão 🎬 da Ajuda: manda o vídeo para quem pediu."""
    if not enviar_video(N.chat_atual()):
        N.enviar("⚠️ Não consegui enviar o vídeo agora. Tente de novo em alguns minutos.")
