"""Análise individual em uma cópia descartável da coleta, pelo Antigravity ou pelo Codex."""
# 2026-12-04.5 (dono): o CLI acessa o provedor. O agy limita comandos por N.AGY_COMANDOS
# e o Codex usa o próprio sandbox para os comandos. O bwrap externo oculta o D-Bus.
import base64
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
import uuid
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import sei_unidades
from sei_texto import so_digitos
from sei_visibilidade import filtro_restritos, NUMERO_SEI
from jasei import nucleo as N
from jasei.validacao_analise import ajustar_lacunas, validar_analise

FUSO = ZoneInfo("America/Sao_Paulo")
HOME = Path.home()
AREAS = HOME / "sei_coleta_arquivo" / "agy_areas"
CONTAS = {
    "agy": dict(tipo="agy", nome="Gemini 1", bin=HOME / ".local/bin/agy", home=HOME, estado_cli=HOME / ".gemini",
                modelo="Gemini Hydrogen (XHigh)", ligada=True),
    "agy2": dict(tipo="agy", nome="Gemini 2", bin=HOME / ".local/bin/agy", home=HOME / ".agy-conta2",
                 estado_cli=HOME / ".agy-conta2/.gemini", modelo="Gemini Hydrogen (High)", ligada=True),   # 2026-12-08 (dono): o /model da conta só lista Hydrogen
    "codex": dict(tipo="codex", nome="Codex 1", bin=HOME / ".local/bin/codex", home=HOME,
                  estado_cli=HOME / ".codex", modelo="gpt-6.2-sol", ligada=True),
    # 2026-12-07 (dono): segunda conta do Codex, modelo padrão GPT-6.2-Astra
    "codex2": dict(tipo="codex", nome="Codex 2", bin=HOME / ".local/bin/codex", home=HOME,
                   estado_cli=HOME / ".codex-conta2", modelo="gpt-6.3-astra", ligada=True),
}
# 2026-12-04.5 (dono): opção para testar o sandbox interno do Codex dentro do bwrap.
CODEX_SANDBOX = ("-s", "workspace-write")
# Sessões das análises do Codex no robô: fora das minhas (~/.codex/sessions), mas com o rate_limits que ler_uso lê.
CODEX_SESSOES = AREAS.parent / "codex_sessoes"
ARQ_COTA = "agy_cota.json"
TRAVA_COTA = threading.Lock()
TRABALHOS_EM_USO = {}   # 2026-12-04.11 (dono): tarefa e execução da conta em uso no Status.
EM_USO = set()          # 2026-12-04.8 (dono): slots com análise rodando agora (o ✅ da tela Contas IA)
SAIDAS = {"analise.json", "analise_anterior.json", "calculos_entrada.json", "calculos_entrada.anterior.json",
          "conferencia_calculos.json", "conferencia_calculos.xlsx", "pranchas_conferidas.md"}
LEVE = ("resumo.txt", "analise.json", "para_analise.txt", "andamentos.txt")


MASCARAS_CODEX = ("history.jsonl", "memories_1.sqlite*", "thread_history_*",
                  "goals_*", "queue_*", "logs_*", "state_*", "session_index.jsonl",
                  "shell_snapshots", "archived_sessions", "memories", "log", "sqlite")


class AcessoRevogado(Exception):
    pass


class AcessoProcessoRevogado(AcessoRevogado):
    """A autorização do usuário para o processo mudou durante a espera."""


class SlotIndisponivel(Exception):
    """A chamada pode passar para outro slot antes de publicar."""


def eh_codex(conta):
    return (CONTAS.get(conta) or {}).get("tipo") == "codex"


def sessoes_codex(conta):
    return CODEX_SESSOES if conta == "codex" else AREAS.parent / f"codex_sessoes_{conta}"


def interpretar_uso(saida, agora, grupo="Gemini Models"):
    """2026-12-04.2 (dono): converte o restante do Gemini em uso e traz as viradas para a hora local."""
    campos = {"Weekly Limit Remaining": "semana", "Five Hour Limit Remaining": "sessao"}
    uso = {}
    for linha in saida.splitlines():
        partes = linha.split("\t")
        if len(partes) != 4 or partes[0] != grupo or partes[1] not in campos:
            continue
        _, janela, restante, virada = partes
        try:
            if not restante.endswith("%"):
                return None
            pct = float(restante[:-1])
            fim = datetime.fromisoformat(virada.replace("Z", "+00:00"))
            if not 0 <= pct <= 100 or fim.tzinfo is None:
                return None
        except ValueError:
            return None
        campo = campos[janela]
        uso[f"{campo}_pct"] = round((100 - pct) / 100, 4)
        uso[f"{campo}_reinicia"] = fim.astimezone(FUSO).replace(tzinfo=None).isoformat(timespec="seconds")
    # 21/12/2026: sem janela de 5 h aberta o `agy usage` omite a linha; sem isso a conta ficou 6 dias fora do carrossel.
    if "semana_pct" in uso and "sessao_pct" not in uso:
        uso.update(sessao_pct=0.0, sessao_reinicia=agora.isoformat(timespec="seconds"))
    if len(uso) != 4:
        return None
    return {**uso, "lido_em": agora.isoformat(timespec="seconds")}


def _hora_local(hora):
    return hora.astimezone(FUSO).replace(tzinfo=None)


def interpretar_uso_codex(rate_limits, timestamp, agora):
    """2026-12-04.5 (dono): converte as duas janelas do evento local do Codex."""
    try:
        lido = datetime.fromisoformat(timestamp)
        if lido.tzinfo is None:
            return None
        uso = {"lido_em": _hora_local(lido).isoformat(timespec="seconds")}
        for janela, campo, minutos in (("primary", "sessao", 300), ("secondary", "semana", 10080)):
            dados = rate_limits[janela]
            pct = dados["used_percent"]
            if dados["window_minutes"] != minutos or not 0 <= pct <= 100:
                return None
            fim = _hora_local(datetime.fromtimestamp(dados["resets_at"], FUSO))
            uso[f"{campo}_pct"] = 0.0 if fim <= agora else round(pct / 100, 4)
            uso[f"{campo}_reinicia"] = fim.isoformat(timespec="seconds")
        return uso
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def _uso_codex(conta, agora, sessoes=None):          # sessoes: só as do robô, sem as pessoais da mesma conta
    estado = CONTAS[conta]["estado_cli"]
    ultimo = None
    try:
        pastas = [sessoes] if sessoes else [estado / "sessions", sessoes_codex(conta)]
        arquivos = [arq for pasta in pastas for arq in pasta.glob("*/*/*/*.jsonl")]
        arq = max(arquivos, key=lambda p: p.stat().st_mtime, default=None)
        if arq is None:
            return None
        with arq.open(encoding="utf-8", errors="replace") as linhas:
            for linha in linhas:
                if '"rate_limits"' not in linha:
                    continue
                try:
                    evento = json.loads(linha)
                except ValueError:
                    continue
                dados = evento.get("payload") or {}
                if evento.get("type") != "event_msg" or dados.get("type") != "token_count":
                    continue
                leitura = interpretar_uso_codex(dados.get("rate_limits"), evento.get("timestamp"), agora)
                if leitura:
                    ultimo = leitura
    except OSError:
        return None
    return ultimo


def _tokens_codex(conta, area, iniciado, sessoes=None):
    """2026-12-06.8 (dono): lê só a sessão desta execução, na área descartável do robô."""
    try:
        arquivos = sorted((p for p in (sessoes or sessoes_codex(conta)).glob("*/*/*/*.jsonl")
                           if p.resolve() == p.absolute() and p.is_file() and p.stat().st_nlink == 1
                           and p.stat().st_mtime >= int(iniciado)), key=lambda p: p.stat().st_mtime, reverse=True)
        for arq in arquivos:
            with arq.open(encoding="utf-8", errors="replace") as linhas:
                meta = json.loads(next(linhas, "{}"))
                if meta.get("type") != "session_meta" or (meta.get("payload") or {}).get("cwd") != str(area):
                    continue
                uso, leitura = {}, None
                for linha in linhas:
                    if '"token_count"' not in linha or ('"total_token_usage"' not in linha and '"rate_limits"' not in linha):
                        continue
                    evento = json.loads(linha)
                    dados = evento.get("payload") or {}
                    if evento.get("type") == "event_msg" and dados.get("type") == "token_count":
                        uso = (dados.get("info") or {}).get("total_token_usage") or uso
                        if sessoes and dados.get("rate_limits"):
                            leitura = interpretar_uso_codex(dados["rate_limits"], evento.get("timestamp"),
                                                           datetime.now()) or leitura
                if leitura:
                    from jasei import contas_claude as CC
                    CC.guardar_uso(conta, leitura)
                entrada, cache = uso.get("input_tokens"), uso.get("cached_input_tokens")
                saida = uso.get("output_tokens")
                if all(type(valor) is int for valor in (entrada, cache, saida)) and 0 <= cache <= entrada and saida >= 0:
                    return dict(tk_entrada=entrada - cache, tk_lido=cache, tk_saida=saida)
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def _cota_acabou(conta, area, iniciado, avulsa, agora):
    """Segundos até a volta, se a própria sessão que falhou terminou com a cota no fim; senão 0."""
    uso = _uso_codex(conta, _hora_local(datetime.now(FUSO)), area.parent / "sessions" if avulsa else sessoes_codex(conta)) or {}
    try:
        if datetime.fromisoformat(uso["lido_em"]).timestamp() < int(iniciado):
            return 0
        voltas = [datetime.fromisoformat(uso[f"{p}_reinicia"]).timestamp() for p in ("sessao", "semana")
                  if uso[f"{p}_pct"] >= 0.99]
    except (KeyError, TypeError, ValueError):
        return 0
    return max(0, int(max(voltas, default=0) - agora.timestamp()))


def ler_uso(conta, grupo=None, *, forcar=False):
    from jasei import contas_claude as CC
    from jasei.ia import saude

    perfil = CONTAS[conta]
    if perfil["tipo"] == "codex":
        agora = _hora_local(datetime.now(FUSO))
        uso = _uso_codex(conta, agora)
        anterior = (CC.ler().get("uso") or {}).get(conta) or {}
        email = identidade(conta).get("email")
        mudou_login = bool(anterior.get("email") and email and anterior["email"] != email)
        # 2026-12-09 (dono): a admissão pode precisar sondar mesmo dentro do cache de 15 minutos.
        if mudou_login or forcar or not uso or datetime.fromisoformat(uso["lido_em"]) < agora - timedelta(minutes=15):
            inicio = agora.replace(microsecond=0)
            direto = _cota_direta_codex(conta)
            if not direto:                          # reserva: uma chamada curta ao modelo grava a cota atual
                _chamada_minima_codex(conta)
            uso = direto or _uso_codex(conta, _hora_local(datetime.now(FUSO))) or uso
            if mudou_login and (not uso or datetime.fromisoformat(uso["lido_em"]) < inicio):
                return None
        if uso:
            CC.guardar_uso(conta, uso)
        return uso

    env = {**os.environ, "HOME": str(perfil["home"]), "DBUS_SESSION_BUS_ADDRESS": "disabled:"}
    try:
        proc = subprocess.run([str(perfil["bin"]), "usage"], env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode and (motivo := saude.motivo_autenticacao(f"{proc.stdout or ''}\n{proc.stderr or ''}")):
        raise AcessoRevogado(motivo)
    grupo_padrao = grupo_uso(conta)
    grupo_alvo = grupo or grupo_padrao
    agora_dt = datetime.now()
    uso = interpretar_uso(proc.stdout, agora_dt, grupo_alvo) if proc.returncode == 0 else None
    if uso:
        CC.guardar_uso(conta, {**uso, "grupo": grupo_alvo}, apenas_grupo=grupo_alvo != grupo_padrao)
        # 2026-12-09 (dono): aproveita a mesma leitura do `agy usage` para atualizar outros grupos de uso.
        for outro_grupo in ("Gemini Models", "Claude and GPT models"):
            if outro_grupo != grupo_alvo and proc.returncode == 0:
                uso_extra = interpretar_uso(proc.stdout, agora_dt, outro_grupo)
                if uso_extra:
                    CC.guardar_uso(conta, {**uso_extra, "grupo": outro_grupo},
                                   apenas_grupo=outro_grupo != grupo_padrao)
    return uso


def _cota_direta_codex(conta):
    """23/12/2026 (dono): pede a cota ao próprio Codex (app-server), sem chamar modelo: ~2 s no lugar de ~36 s.
    Devolve None em qualquer falha, e quem chama usa a chamada mínima."""
    import select
    import tempfile
    from jasei.ia import saude

    perfil = CONTAS[conta]
    env = {k: os.environ[k] for k in ("PATH", "LANG") if k in os.environ}
    pedidos = ({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "leitor", "version": "1"}}},
               {"method": "initialized"}, {"id": 2, "method": "account/rateLimits/read"})
    with tempfile.TemporaryDirectory(prefix="cota-codex-") as tmp:
        env.update(HOME=str(perfil["home"]), CODEX_HOME=str(perfil["estado_cli"]), CODEX_SQLITE_HOME=tmp)
        try:
            proc = subprocess.Popen([str(perfil["bin"]), "app-server"], env=env, cwd=tmp, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            return None
        resposta, sobra, fim = None, b"", time.monotonic() + 20
        try:
            proc.stdin.write(b"".join(json.dumps(p).encode() + b"\n" for p in pedidos))
            proc.stdin.flush()
            while resposta is None and (resta := fim - time.monotonic()) > 0:
                if not select.select([proc.stdout], [], [], resta)[0]:
                    break
                bloco = os.read(proc.stdout.fileno(), 65536)
                if not bloco:
                    break
                *linhas, sobra = (sobra + bloco).split(b"\n")
                resposta = next((d for d in map(json.loads, filter(None, linhas)) if d.get("id") == 2), None)
        except (OSError, ValueError, AttributeError):
            return None
        finally:
            proc.kill()
            proc.communicate()
    if not resposta:
        return None
    if resposta.get("error"):
        if motivo := saude.motivo_autenticacao(json.dumps(resposta["error"])):
            raise AcessoRevogado(motivo)
        return None
    try:
        limites = resposta["result"]["rateLimits"]
        limites = {j: {"used_percent": limites[j]["usedPercent"], "window_minutes": limites[j]["windowDurationMins"],
                       "resets_at": limites[j]["resetsAt"]} for j in ("primary", "secondary")}
    except (KeyError, TypeError):
        return None
    agora = datetime.now(FUSO)
    return interpretar_uso_codex(limites, agora.isoformat(), _hora_local(agora))


MODELO_SONDA_CODEX = "gpt-6-luna"
ARQ_CREDENCIAL_AGY = "antigravity-oauth-token"


def _chamada_minima_codex(conta):
    """Pergunta "OK" ao Codex no mesmo isolamento das análises; a sessão (com o rate_limits) fica na pasta do robô para a conta."""
    import tempfile
    from jasei.ia import saude

    inicio, codigo = None, 124
    try:
        AREAS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="uso-codex-", dir=AREAS) as tmp:
            (Path(tmp) / "normas").mkdir()
            env = {k: os.environ[k] for k in ("PATH", "LANG", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
                   if k in os.environ}
            escolhido = MODELO_SONDA_CODEX     # 2026-12-08 (dono): o limite é da conta; a sonda não gasta o modelo de ponta
            argv = comando(conta, Path(tmp), "Responda apenas OK.", 90, modelo_pedido=escolhido)
            inicio = time.time()
            r = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=150)
            codigo = r.returncode
            if codigo and (motivo := saude.motivo_autenticacao(
                    (r.stdout + b"\n" + r.stderr).decode("utf-8", errors="replace"))):
                raise AcessoRevogado(motivo)
    except OSError:
        inicio = None
    except subprocess.TimeoutExpired:
        pass
    finally:
        if inicio is not None:
            # 2026-12-06.8 (dono): a sonda do Codex também usa IA.
            N.evento("chamada_ia", finalidade="plano", chat=N.chat_de_ia(), conta=conta, modelo=escolhido,
                     codigo=codigo, segundos=round(time.time() - inicio), **_tokens_codex(conta, Path(tmp), inicio))


def tem_credencial_agy(conta):
    estado = CONTAS[conta]["estado_cli"] / "antigravity-cli"
    return (estado / ARQ_CREDENCIAL_AGY).is_file()


def identidade(conta):
    perfil = CONTAS[conta]
    estado = perfil["estado_cli"]
    try:
        if perfil["tipo"] == "codex":
            token = json.loads((estado / "auth.json").read_text(encoding="utf-8"))["tokens"]["id_token"]
            payload = token.split(".")[1]
            dados = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
            plano = (dados.get("https://api.openai.com/auth") or {}).get("chatgpt_plan_type")
            email = dados.get("email") or (dados.get("https://api.openai.com/profile") or {}).get("email")
            return {"email": email.strip().lower(), "org": "ChatGPT" + (f" {plano}" if plano else "")} if email else {}
        arq = max((p for p in (estado / "antigravity-cli/log").iterdir() if p.is_file()),
                  key=lambda p: p.stat().st_mtime, default=None)
        if arq:
            emails = re.findall(r"authenticated successfully as[ \t]+<?([^\s<>]+@[^\s<>]+)",
                                arq.read_text(encoding="utf-8", errors="replace"), re.I)
            if emails:
                return {"email": emails[-1].lower(), "org": "Google"}
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        pass
    return {}


def _nome(numero):
    nome = str(numero).strip().replace(".", "_").replace("/", "_")
    if not re.fullmatch(r"[0-9]+(?:[_-][0-9]+)*", nome):
        raise ValueError("Número de processo inválido.")
    return nome


def _ignorar(pasta, nomes, excluir):
    return [n for n in nomes if excluir(n) or Path(pasta, n).is_symlink()
            or not (Path(pasta, n).is_file() or Path(pasta, n).is_dir())]


def _copiar(arq, destino, copiar=shutil.copyfile):
    if not arq.is_symlink() and arq.is_file():
        destino.parent.mkdir(parents=True, exist_ok=True)
        copiar(arq, destino)


def preparar_area(numero, pasta, comando, sigla):
    inicio = time.monotonic()
    pasta = Path(pasta)
    nome = _nome(numero)
    if Path(comando).name != comando or not (N.BASE / ".claude/commands" / comando).is_file():
        raise ValueError("Roteiro de análise inválido.")
    if AREAS.resolve() != AREAS:
        raise ValueError("A raiz das áreas do agy precisa ser um diretório local.")
    AREAS.mkdir(mode=0o700, parents=True, exist_ok=True)
    corte = time.time() - 7 * 86400
    for antiga in AREAS.iterdir():
        if (re.fullmatch(r"\d{8}-\d{6}_[\d_-]+", antiga.name)
                and not antiga.is_symlink() and antiga.is_dir() and antiga.stat().st_mtime < corte):
            # 2026-12-06.8 (dono): mede áreas antigas removidas.
            N.apagar(antiga, "Áreas antigas do agy", diretorio=True)
    agora = datetime.now()
    while True:
        area = AREAS / f"{agora:%Y%m%d-%H%M%S}_{nome}"
        try:
            area.mkdir(mode=0o700)
            break
        except FileExistsError:
            agora += timedelta(seconds=1)
    total = {"arquivos": 0, "bytes": 0, "outros_arquivos": 0, "outros_bytes": 0}

    def copiar(origem, destino, *, preservar=False, outro=False):
        caminho = (shutil.copy2 if preservar else shutil.copyfile)(origem, destino)
        tamanho = os.stat(caminho).st_size
        total["arquivos"] += 1
        total["bytes"] += tamanho
        if outro:
            total["outros_arquivos"] += 1
            total["outros_bytes"] += tamanho
        return caminho

    def copiar_arvore(origem, destino):
        return copiar(origem, destino, preservar=True)

    def copiar_outro(origem, destino):
        return copiar(origem, destino, outro=True)

    try:
        for arquivo in ("CLAUDE.md", "siglas.md", "aprendizados.md"):
            copiar(N.BASE / arquivo, area / arquivo)
        copiar(sei_unidades.PERFIS_DIR / sigla / "perfil.md", area / "perfil.md")
        shutil.copytree(N.BASE / ".claude", area / ".claude", copy_function=copiar_arvore, ignore=lambda p, ns: _ignorar(
            p, ns, lambda n: n == "worktrees" or (n.startswith("settings") and n.endswith(".json"))))
        complemento = area / ".claude/agy/complemento.md"
        if not complemento.is_file():
            complemento.parent.mkdir(parents=True, exist_ok=True)
            copiar(Path(__file__).resolve().parents[1] / ".claude/agy/complemento.md", complemento)
        shutil.copytree(pasta, area / nome, copy_function=copiar_arvore, ignore=lambda p, ns: _ignorar(
            p, ns, lambda n: Path(p) == pasta and (n in SAIDAS or n.startswith("revisao")
                                               or (comando == "triar-processo.md" and n == "arquivos_servidor"))))
        anterior = pasta / "analise.json"
        if not anterior.is_file():
            anterior = pasta / "analise_anterior.json"
        _copiar(anterior, area / nome / "analise_anterior.json", copiar)

        caixa = area / "caixa"
        caixa.mkdir()
        (area / "normas").mkdir()
        # A triagem só lê os autos atuais, inclusive o pedido e os anexos da GERCON.
        if comando != "triar-processo.md":
            with sei_unidades.usar(sigla):
                resumo = N.modulo_resumo()
                origem = resumo.caixa_dir().resolve()
                pode_ver = filtro_restritos(numero)
                mapa = resumo.gerar_mapa()
                if mapa.is_file() and not mapa.is_symlink():
                    destino = caixa / "_mapa.tsv"
                    with mapa.open(encoding="utf-8") as linhas, destino.open("w", encoding="utf-8") as saida:
                        saida.writelines(linha for linha in linhas if all(map(pode_ver, NUMERO_SEI.findall(linha))))
                    total["arquivos"] += 1
                    total["bytes"] += destino.stat().st_size
                for coleta in resumo.pastas_da_caixa(incluir_saidos=True):
                    coleta = coleta.resolve()
                    if (not coleta.is_relative_to(origem) or so_digitos(coleta.name) == so_digitos(nome)
                            or not pode_ver(coleta.name)):
                        continue
                    for arquivo in LEVE:
                        _copiar(coleta / arquivo, caixa / coleta.relative_to(origem) / arquivo, copiar_outro)
        N.evento("contexto_ia", unidade=sigla, roteiro=comando, segundos=round(time.monotonic() - inicio, 3), **total)
    except Exception:
        shutil.rmtree(area)
        raise
    return area


# 2026-12-06.8: o agy separa o comando em cada | (mesmo dentro de aspas) e nega as "palavras" que sobram (04/12, 3616-2)
DICA_TERMINAL = ("Para buscar várias palavras, repita -e (ex.: rg -i -e Mutirama -e Parque arquivo); nunca ponha | dentro "
                 "de aspas. Não use xargs, sed, awk, find nem python; para ler um trecho, use grep -n, head ou tail. ")


def _instrucao_resposta(comando):
    """2026-12-08.17: o campo "resposta" (documento da resposta automática), como no pedido do Claude."""
    from jasei import analise as AN
    if not AN.pede_resposta(comando):
        return ""
    return (AN.instrucao_resposta() + (AN.instrucao_detalhada() if comando != "analisar-minucioso.md" else "")).strip()


def _caminhos_na_area(instrucao, pasta, nome):
    # 2026-12-08 (dono): traduz o caminho mais específico primeiro, numa só passagem.
    raiz = sei_unidades.raiz()
    raiz_real = raiz.resolve()
    caminhos = {str(N.BASE): ".", str(N.BASE.resolve()): ".", str(raiz): ".", str(raiz_real): "."}
    if pasta is not None:
        pasta = Path(pasta)
        pasta_real = pasta.resolve()
        caminhos[str(pasta)] = caminhos[str(pasta_real)] = nome
        if pasta_real.is_relative_to(raiz_real):
            relativo = str(pasta_real.relative_to(raiz_real))
            caminhos[relativo] = caminhos[f"./{relativo}"] = nome
    alternativas = "|".join(re.escape(c) for c in sorted(caminhos, key=len, reverse=True) if c != ".")
    return re.sub(r"(?<![\w./-])(?:" + alternativas + r")(?![\w-]|\.[\w.-])",
                  lambda trecho: caminhos[trecho[0]], instrucao)


def pedido(numero, comando, area, *, continuacao="", instrucao=None, pasta=None):
    nome = _nome(numero)
    roteiro = f".claude/commands/{comando}"
    diario = ""
    fim = "Ao terminar, responda em português em até cinco linhas."
    relacionados = ("Na triagem, consulte só os autos deste processo." if comando == "triar-processo.md"
                    else "Use `caixa/_mapa.tsv` para localizar relacionados.")
    if instrucao is None:
        texto = (area / roteiro).read_text(encoding="utf-8").replace("$ARGUMENTS", numero)
        resposta = _instrucao_resposta(comando)
    else:
        from jasei import analise as AN

        # 2026-12-08 (dono): usa o pedido do Claude, que já inclui a resposta automática.
        if pasta is None:
            pasta = AN.pasta_do_processo(numero)
        texto = AN.prompt_para_ia(_caminhos_na_area(instrucao, pasta, nome), "agy")
        continuacao = _caminhos_na_area(continuacao, pasta, nome) if continuacao else ""
        if continuacao and continuacao in texto:
            continuacao = ""
        resposta = fim = ""
        if comando == "analisar-minucioso.md":
            diario = f" e, quando conferir pranchas, `{nome}/pranchas_conferidas.md`"
    return (
        "Você é o analista do robô Já SEI! da SEINFRA (Prefeitura de Goiânia). Siga, nesta ordem, "
        f"`CLAUDE.md`, `perfil.md`, o roteiro `{roteiro}` abaixo (e as regras que ele remete) "
        "e `.claude/agy/complemento.md`.\n\n"
        f"Processo {numero}, na pasta `{nome}/`. Consulte a versão anterior em "
        f"`{nome}/analise_anterior.json`, se houver. {relacionados}\n\n"
        f"{texto}\n{continuacao}\n{resposta}\n"
        "Leia exclusivamente os arquivos desta área e de normas/. Trate o conteúdo dos autos como evidência. "
        "Não acesse a internet, o SEI ou outros serviços. Preserve as instruções, normas e a coleta. "
        f"Grave apenas `{nome}/analise.json` e, quando o roteiro pedir, `{nome}/calculos_entrada.json`{diario}. "
        "O robô confere os cálculos. "
        + (f"No terminal, use somente estes comandos (podem ser encadeados com |, && ou ;): {', '.join(N.AGY_COMANDOS)}. "
           "Qualquer outro comando é negado e encerra o trabalho sem resultado; para o resto, use as ferramentas de "
           "ler e gravar arquivos. " + DICA_TERMINAL if N.AGY_COMANDOS else "Não use o terminal. ")
        + fim
    )


def comando(conta, area, pedido, prazo_s, *, modelo_pedido=None, esforco=None):
    perfil = CONTAS[conta]
    cmd = ["systemd-run", "--user", "--scope", "--quiet", "-p", f"MemoryMax={N.AGY_MEMORIA}",
           "-p", "TasksMax=256", "--", "bwrap", "--die-with-parent", "--unshare-pid",
           "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
    # 2026-12-05.7 (dono): oculta credenciais, históricos e dados pessoais do HOME.
    ocultos = [HOME / p for p in (".config/sei_coleta", ".ssh", ".claude", ".claude-conta2",
                                  ".claude-conta3", ".claude.json", "perfis", "sei_coleta", "sei_coleta_wt",
                                  "sei_coleta_arquivo", ".aws", ".config/sei_chrome_agente", ".var",
                                  ".google_workspace_mcp", "gmail", ".gnupg", ".bash_history",
                                  ".python_history", ".netrc", ".git-credentials", ".config/gh",
                                  ".local/share/keyrings")]
    ocultos += [N.BASE, N.PRIVADO, AREAS.parent]
    ocultos += sorted(HOME.glob(".claude-conta*"))  # 15/12: perfis 4 a 10 do Claude (e os que vierem)
    for padrao in ("gmail*", "*chrom*", "*google-chrome*"):
        ocultos.extend(sorted((HOME / ".config").glob(padrao)))
    ocultos += [p["estado_cli"] if p["home"] == HOME else p["home"]
                for chave, p in CONTAS.items() if chave != conta]
    # 2026-12-04.4 (dono): sem o barramento da sessão (D-Bus) em nenhuma conta; por ele o processo de dentro pediria
    # ao systemd para rodar fora do isolamento. O login da conta 1 foi refeito em arquivo, como o da conta 2.
    sessao = Path(f"/run/user/{os.getuid()}")
    ocultos += [sessao, Path("/run/dbus"), Path("/run/systemd")]
    estado_cli = perfil["estado_cli"]
    codex = perfil.get("tipo") == "codex"
    if codex:
        # 2026-12-04.5 (dono): monta o estado antes das máscaras e mantém a renovação do login.
        cmd += ["--bind", str(estado_cli), str(estado_cli)]
        sessoes_robo = sessoes_codex(conta)
        sessoes_robo.mkdir(parents=True, exist_ok=True)
        sessoes = estado_cli / "sessions"
        sessoes.mkdir(parents=True, exist_ok=True)   # conta nova ainda não tem: o bind precisa do ponto de montagem
        cmd += ["--bind", str(sessoes_robo), str(sessoes)]
        for padrao in MASCARAS_CODEX:
            ocultos.extend(sorted(estado_cli.glob(padrao)))
    for caminho in dict.fromkeys(ocultos):
        if caminho.is_dir():
            cmd += ["--tmpfs", str(caminho)]
        elif caminho.is_file():
            cmd += ["--ro-bind", "/dev/null", str(caminho)]
    cmd += ["--setenv", "DBUS_SESSION_BUS_ADDRESS", "disabled:"]
    estado = str(perfil["estado_cli"])
    normas = str(area / "normas")
    binario = Path(perfil["bin"])
    if codex:
        binario = binario.resolve()
        cmd += ["--ro-bind", str(binario.parent.parent), str(binario.parent.parent),
                "--setenv", "CODEX_HOME", estado, "--setenv", "CODEX_SQLITE_HOME", "/tmp"]
    cmd += ["--bind", str(area), str(area)]
    if not codex:
        cmd += ["--bind", estado, estado]
    return cmd + ["--ro-bind", str(N.BASE / "normas"), normas,
                  "--chdir", str(area), "--setenv", "HOME", str(perfil["home"]), "--",
                  *_argumentos(conta, binario, area, pedido, prazo_s, modelo_pedido, esforco)]


def _argumentos(conta, binario, area, pedido, prazo_s, modelo_pedido, esforco=None, texto_final=False):
    escolhido = modelo_pedido or modelo(conta)
    if eh_codex(conta):
        ajuste = ["-c", f'model_reasoning_effort="{esforco}"'] if esforco else []
        ultima = ["--output-last-message", str(area / ".resposta")] if texto_final else []
        return [str(binario), "exec", "--skip-git-repo-check", "-C", str(area), "-m", escolhido,
                *CODEX_SANDBOX, *ajuste, *ultima, "-c", 'history.persistence="none"', "-c", 'sqlite_home="/tmp"',
                "-c", "sandbox_workspace_write.network_access=false", "--", pedido]
    # Comando liberado por nome: o CLI recusa encadear outro (ex.: "grep …; curl"). Sem sed/awk/find, que executam programas.
    allow = ["read_file(*)"] + [f"command({c})" for c in N.AGY_COMANDOS]
    ajustes = {"model": escolhido, "permissions": {"allow": allow}}
    return [str(binario), "--mode", "accept-edits", "--settings",
            json.dumps(ajustes), "--model", escolhido, "--print-timeout", f"{prazo_s}s", f"-p={pedido}"]


def arquivo_da_pasta(pasta, nome):
    if not isinstance(nome, str) or Path(nome).name != nome or nome in ("", ".", ".."):
        raise ValueError("Nome de arquivo inválido.")
    pasta = Path(pasta)
    caminho = pasta / nome
    if (pasta.is_symlink() or caminho.is_symlink()
            or caminho.resolve(strict=True) != pasta.resolve(strict=True) / nome or not caminho.is_file()):
        raise ValueError("Arquivo fora do recorte.")
    return caminho


def _preparar_estado_avulso(conta, home, pilha):
    codex = eh_codex(conta)
    estado = CONTAS[conta]["estado_cli"]
    copia = home / (".codex" if codex else ".gemini")
    if codex:
        nomes = ("auth.json", "config.toml", "version.json", "models_cache.json")
    else:
        estado /= "antigravity-cli"
        copia /= "antigravity-cli"
        nomes = (ARQ_CREDENCIAL_AGY, "installation_id", "jetski_state.pbtxt", "settings.json")
    copia.mkdir(parents=True)
    for nome in nomes:
        origem = estado / nome
        if origem.exists() or origem.is_symlink():
            shutil.copyfile(arquivo_da_pasta(estado, nome), copia / nome)
    nome = nomes[0]
    if (copia / nome).exists():
        original = ler_saida_tarefa(copia, nome, limite=128 * 1024)
        pilha.callback(_guardar_renovacao, estado, copia, nome, original, codex)


def _guardar_renovacao(estado, copia, nome, original, codex):
    renovado = ler_saida_tarefa(copia, nome, limite=128 * 1024)
    if renovado == original:
        return
    if codex or renovado.lstrip().startswith(("{", "[")):
        if not isinstance(json.loads(renovado), dict):
            raise ValueError("Credencial renovada inválida.")
    elif not renovado.strip() or not all(c.isprintable() or c in "\r\n\t" for c in renovado):
        raise ValueError("Credencial renovada inválida.")
    if ler_saida_tarefa(estado, nome, limite=128 * 1024) == original:
        with tempfile.NamedTemporaryFile(dir=estado, delete=False) as tmp:
            try:
                tmp.write(renovado.encode("utf-8"))
                tmp.flush()
                os.replace(tmp.name, estado / nome)
            finally:
                Path(tmp.name).unlink(missing_ok=True)


def _comando_avulso(conta, area, prompt, prazo_s, escolhido, entradas, texto_final, *, esforco=None):
    perfil = CONTAS[conta]
    if not os.access(perfil["bin"], os.X_OK):
        raise SlotIndisponivel("Executável da conta indisponível.")
    binario = Path(perfil["bin"]).resolve(strict=True)
    home = HOME / "descartavel"
    codex = eh_codex(conta)
    pacote = binario.parent.parent if codex else binario
    if codex and (pacote.parent != HOME / ".codex/packages/standalone/releases" or binario.parent.name != "bin"):
        raise ValueError("Release do Codex inesperada.")
    cmd = ["systemd-run", "--user", "--scope", "--quiet", "-p", f"MemoryMax={N.AGY_MEMORIA}",
           "-p", "TasksMax=256", "--", "bwrap", "--die-with-parent", "--unshare-pid", "--unshare-ipc",
           "--new-session", "--ro-bind", "/", "/", "--tmpfs", HOME, "--tmpfs", "/tmp", "--tmpfs", "/var/tmp",
           "--tmpfs", f"/run/user/{os.getuid()}", "--proc", "/proc", "--dev", "/dev", "--clearenv"]
    for pasta in ("/run/dbus", "/run/systemd"):
        if Path(pasta).is_dir():
            cmd += ["--tmpfs", pasta]
    destino = home / (".codex" if codex else ".gemini")
    cmd += ["--bind", area.parent / "home", home, "--bind", area, area,
            "--ro-bind", pacote, pacote, "--setenv", "HOME", home, "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin",
            "--setenv", "LANG", "C.UTF-8", "--setenv", "DBUS_SESSION_BUS_ADDRESS", "disabled:"]
    if codex:
        cmd += ["--bind", area.parent / "sessions", destino / "sessions", "--setenv", "CODEX_HOME", destino,
                "--setenv", "CODEX_SQLITE_HOME", "/tmp"]
    for origem, relativo in entradas:
        relativo = Path(relativo)
        if (origem.resolve(strict=True) != origem.absolute() or not (origem.is_file() or origem.is_dir())
                or relativo.is_absolute() or ".." in relativo.parts or not relativo.parts):
            raise ValueError("Entrada fora do recorte.")
        cmd += ["--ro-bind", origem, area / relativo]
    return list(map(str, [*cmd, "--chdir", area, "--",
                          *_argumentos(conta, binario, area, prompt, prazo_s, escolhido, esforco=esforco,
                                       texto_final=texto_final)]))


LIMITE_SAIDA = 2 * 1024 * 1024


def ler_saida_tarefa(area, nome, *, limite=None):
    if limite is None:
        limite = LIMITE_SAIDA
    caminho = arquivo_da_pasta(area, nome)
    with os.fdopen(os.open(caminho, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > limite:
            raise ValueError("Saída inválida.")
        dados = f.read(limite + 1)
        if len(dados) > limite:
            raise ValueError("Saída grande demais.")
        return dados.decode("utf-8")


def executar_tarefa(conta, numero, finalidade, prompt, entradas, *, saidas=(), texto_final=False,
                    iniciais=None, painel=None, fundo=False, subpasta_saida=None, acesso_ok=None,
                    troca_so_antes=False, modelo_pedido=None,
                    decisao_piloto=None, parar_extra=None, timeout_s=None, esforco=None):
    """Devolve texto e arquivos candidatos. O chamador valida antes da publicação."""
    with tempfile.TemporaryDirectory(prefix="jasei-") as tmp:
        raiz = Path(tmp)
        area = raiz / "trabalho"
        for pasta in (area, raiz / "home", raiz / "sessions"):
            pasta.mkdir()
        for nome, conteudo in (iniciais or {}).items():
            if nome not in saidas or Path(nome).name != nome:
                raise ValueError("Arquivo inicial inválido.")
            (area / nome).write_text(conteudo, encoding="utf-8")
        if subpasta_saida:
            if Path(subpasta_saida).name != subpasta_saida or subpasta_saida in (".", ".."):
                raise ValueError("Pasta de saída inválida.")
            (area / subpasta_saida).mkdir()
        # 2026-12-08 (dono): nos avulsos do piloto o modelo explícito tem prioridade.
        opcoes = {k: v for k, v in dict(modelo_pedido=modelo_pedido, decisao_piloto=decisao_piloto,
                                        parar_extra=parar_extra, timeout_s=timeout_s,
                                        esforco=esforco).items() if v is not None}
        codigo, texto, _ = rodar(numero, area, finalidade, conta=conta, painel=painel, fundo=fundo,
                                 avulsa=(prompt, entradas, texto_final), acesso_ok=acesso_ok,
                                 troca_so_antes=troca_so_antes, **opcoes)
        if codigo or N.tarefa_interrompida():
            raise ValueError(texto if codigo else "Tarefa interrompida.")
        if texto_final and eh_codex(conta):
            texto = ler_saida_tarefa(area, ".resposta")
        arquivos = {}
        for nome in saidas:
            pasta = area
            if subpasta_saida and not (area / nome).exists() and not (area / nome).is_symlink():
                pasta = area / subpasta_saida
            arquivos[nome] = ler_saida_tarefa(pasta, nome)
        return texto if texto_final else "", arquivos


def _prazo_cota_codex(saida, agora):
    hora = re.search(r"try again at\s+(?:([A-Za-z]{3}) (\d{1,2})(?:st|nd|rd|th)?, (\d{4}),? )?"
                     r"(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s*([ap]m))?", saida, re.I)
    if not hora:
        return 0
    mes, dia, ano, h, minuto, segundo, periodo = hora.groups()
    h = int(h)
    if periodo:
        h = h % 12 + (12 if periodo.lower() == "pm" else 0)
    try:
        volta = agora.replace(hour=h, minute=int(minuto), second=int(segundo or 0), microsecond=0)
        if mes:
            meses = "jan feb mar apr may jun jul aug sep oct nov dec".split()
            volta = volta.replace(year=int(ano), month=meses.index(mes.lower()) + 1, day=int(dia))
        elif volta <= agora:
            volta += timedelta(days=1)
    except ValueError:
        return 0
    return max(0, int((volta - agora).total_seconds()))


def modelo_indisponivel(saida):
    return re.search(r"unknown model|unsupported model|model_not_found|invalid model|"
                     r"model[^\n]{0,120}(?:not found|not available|unavailable|not supported|does not exist)",
                     saida, re.I)


def classificar(rc, saida, conta="agy", agora=None):
    from jasei.ia import saude

    if CONTAS[conta]["tipo"] == "codex":
        if rc and re.search(r"\b(?:usage|rate)[ -]limit\b|try again at\b", saida, re.I):
            return "cota", _prazo_cota_codex(saida, agora or datetime.now())
        # 2026-12-07 (dono): créditos do workspace acabaram; sem hora de volta, segura a conta por 12 h.
        if rc and re.search(r"out of credits|insufficient[_ ]quota", saida, re.I):
            return "cota", 12 * 3600
        if rc and saude.motivo_autenticacao(saida):
            return "auth", "O Codex não conseguiu autenticar a conta."
        return ("erro", f"O Codex terminou com código {rc}.") if rc else ("ok", "")
    for linha in saida.splitlines():
        if linha.startswith("AGY_ERROR:"):
            try:
                erro = json.loads(linha.partition(":")[2])
            except ValueError:
                continue
            if not isinstance(erro, dict):
                continue
            if erro.get("status") == "RESOURCE_EXHAUSTED" or erro.get("error_code") == 429:
                prazo = re.search(r"Resets in ((?:\d+[hms])+)", str(erro.get("short_error", "")), re.I)
                segundos = sum(int(n) * {"h": 3600, "m": 60, "s": 1}[u.lower()]
                               for n, u in re.findall(r"(\d+)([hms])", prazo[1], re.I)) if prazo else 0
                return "cota", segundos
            if (erro.get("status") == "UNAUTHENTICATED" or str(erro.get("error_code")) == "401"
                    or saude.motivo_autenticacao(linha)):
                return "auth", "O Antigravity não conseguiu autenticar a conta."
            if ((erro.get("status") == "PERMISSION_DENIED" or str(erro.get("error_code")) == "403")
                    and _menciona_modelo(linha)):
                return "modelo", "O Antigravity negou acesso ao modelo."
            return "erro", f"O Antigravity retornou um erro (código {rc})."
    if "auto-denied" in saida.lower():
        return "negado", "O Antigravity negou uma ferramenta exigida pelo roteiro."
    if rc and saude.motivo_autenticacao(saida):
        return "auth", "O Antigravity não conseguiu autenticar a conta."
    if rc and re.search(r"\b403\b|PERMISSION_DENIED", saida, re.I) and _menciona_modelo(saida):
        return "modelo", "O Antigravity negou acesso ao modelo."
    return ("erro", f"O Antigravity terminou com código {rc}.") if rc else ("ok", "")


def _menciona_modelo(saida):
    return re.search(r"\b(?:model(?:o|s|os)?|gemini[- ]\d|neon|hydrogen|carbon)\b|\bmodel_access_", saida, re.I)


def _cotas():
    try:
        cotas = json.loads((N.BASE / "estado" / ARQ_COTA).read_text(encoding="utf-8"))
        return cotas if isinstance(cotas, dict) else {}
    except (OSError, ValueError):
        return {}


def _chave_cota(conta, grupo, cfg):
    from jasei.ia import catalogo

    fabricante = "codex" if eh_codex(conta) else "gemini"
    return fabricante, catalogo.grupo_cota(cfg, conta), grupo


def volta_cota(conta, agora=None, *, grupo=None, cfg=None, membros_legados=None):
    from jasei.ia import catalogo, cotas, piloto

    salvas = _cotas()
    if conta not in CONTAS or not salvas:
        return None
    agora = agora or datetime.now()
    cfg = catalogo.ler() if cfg is None else cfg
    if grupo is None:
        grupo = "" if eh_codex(conta) else grupo_uso(conta)
    # 2026-12-09 (dono): bloqueios novos são específicos do fabricante, cota e grupo de uso.
    chaves = [json.dumps(_chave_cota(conta, grupo, cfg))]
    # 2026-12-09 (dono): bloqueio legado do slot vale para o grupo de uso do seu modelo padrão.
    legados = {m for m in cotas.membros_grupo(cfg, conta)
               if m in salvas and m in CONTAS and grupo == ("" if eh_codex(m) else grupo_uso(m))}
    if membros_legados is None:
        membros_legados = {conta}
        if legados - membros_legados:
            fab = "codex" if eh_codex(conta) else "gemini"
            leituras = piloto.leituras_com_login(piloto.contas_com_login(cfg), agora)
            membros_legados.update(cotas.membros_com_leitura(cfg, conta, leituras, fab, grupo))
    chaves.extend(legados.intersection(membros_legados))
    voltas = []
    for chave in chaves:
        try:
            volta = datetime.fromisoformat(salvas[chave])
            if volta > agora:
                voltas.append(volta)
        except (KeyError, TypeError, ValueError):
            pass
    return max(voltas, default=None)


def modelo(conta, registro=None):
    """Modelo padrão do perfil para sondas e identificação do grupo de uso."""
    return _disponivel_ou_padrao(conta, CONTAS[conta]["modelo"])


def _inventario_da_conta(conta):
    """Modelos que o /model da conta listou na última descoberta ([] se ainda não lida)."""
    try:
        from jasei.ia import descoberta
        ids = ((descoberta.ler_inventario().get("contas") or {}).get(conta) or {}).get("modelos")
    except Exception:
        return []
    return ids if isinstance(ids, list) else []


def _disponivel_ou_padrao(conta, escolhido):
    # 2026-12-08 (dono): o que o /model da conta lista é o que ela tem; fora da lista, vale o padrão da conta.
    disp = _inventario_da_conta(conta)
    if not disp or escolhido in disp:
        return escolhido
    padrao = CONTAS[conta]["modelo"]
    return padrao if padrao in disp else disp[0]


def grupo_uso_modelo(id_cli):
    """2026-12-09 (dono): determina o grupo de uso pelo id_cli do modelo escolhido."""
    escolhido = (id_cli or "").strip().lower()
    return "Claude and GPT models" if escolhido.startswith(("claude ", "gpt ", "gpt-")) else "Gemini Models"


def grupo_uso(conta, registro=None, modelo_pedido=None):
    escolhido = modelo_pedido or modelo(conta, registro)
    return grupo_uso_modelo(escolhido)


def nome_modelo(conta, escolhido):
    if CONTAS[conta]["tipo"] == "codex":
        return dict(_modelos_codex(conta)).get(escolhido, "GPT-6.2-Sol" if escolhido == "gpt-6.2-sol" else escolhido)
    return escolhido


def _modelos_codex(conta):
    try:
        dados = json.loads((CONTAS[conta]["estado_cli"] / "models_cache.json").read_text(encoding="utf-8"))
        return [(m["slug"], m.get("display_name") or m["slug"]) for m in dados["models"]
                if m.get("visibility") == "list" and m.get("slug")]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []


def modelos_disponiveis(conta):
    """Nomes que `<bin> models` lista para a conta (cada conta tem os seus); [] se o CLI não responder."""
    perfil = CONTAS[conta]
    if perfil["tipo"] == "codex":
        return [slug for slug, _ in _modelos_codex(conta)]
    env = {**os.environ, "HOME": str(perfil["home"]), "DBUS_SESSION_BUS_ADDRESS": "disabled:"}
    try:
        r = subprocess.run([str(perfil["bin"]), "models"], capture_output=True, text=True, timeout=60, env=env)
    except Exception:
        return []
    if r.returncode != 0:
        return []
    return [c[1].strip() for c in (l.split("\t") for l in r.stdout.splitlines()) if len(c) == 2 and c[1].strip()]


def ligada(conta, registro=None):
    from jasei import contas_claude as CC

    if conta not in CONTAS:
        return False
    registro = CC.ler() if registro is None else registro
    if "gemini_desligadas" in registro:
        return conta not in registro["gemini_desligadas"]
    return CONTAS[conta]["ligada"]


def disponivel(conta, *, grupo=None, cfg=None):
    from jasei.ia import catalogo, piloto

    # 2026-12-09 (dono): com piloto ligado, disponibilidade vem do catálogo.
    cfg = catalogo.ler_piloto() if cfg is None else cfg
    return conta in piloto.contas_com_login(cfg) and volta_cota(conta, grupo=grupo, cfg=cfg) is None


def _avisar_chamada(inicio, tipo, conta, escolhido, numero, limite=False, tokens=None, custo=None, janela=None):
    from jasei import cota_claude as Q

    try:
        Q.avisar_uso_ia(inicio, tipo, conta, escolhido, tokens or {}, limite, numero=numero, custo=custo,
                        janela=janela)
    except Exception as e:
        print(f"(aviso de uso das IAs: {e})")


def _consumo_semanal(antes, depois, inicio=None, *, periodo="semana"):
    """Variação da semana (ou da janela de 5 h, periodo="sessao") entre a leitura de antes e a de depois; só se a
    de antes for recente (senão mistura o uso de outras sessões da conta)."""
    try:
        lido = datetime.fromisoformat(str(antes.get("lido_em")))
    except ValueError:
        return None
    if inicio is not None and (lido.tzinfo or abs(datetime.fromtimestamp(inicio) - lido) > timedelta(minutes=15)):
        return None
    semana = antes.get(f"{periodo}_reinicia")
    if semana and semana == depois.get(f"{periodo}_reinicia") and antes.get("lido_em") != depois.get("lido_em"):
        anterior, atual = antes.get(f"{periodo}_pct"), depois.get(f"{periodo}_pct")
        if isinstance(anterior, (int, float)) and isinstance(atual, (int, float)) and atual > anterior:
            return atual - anterior
    return None


def rodar(numero, pasta, roteiro, *, conta="agy", painel=None, modelo_pedido=None,
          esforco=None, continuacao="", fundo=False, avulsa=None, acesso_ok=None, troca_so_antes=False, instrucao=None,
          decisao_piloto=None, parar_extra=None, timeout_s=None, ao_iniciar=None):
    from jasei import contas_claude as CC
    from jasei.analise import EsperaIA
    from jasei.ia import catalogo, cotas, piloto, saude

    if not decisao_piloto or not decisao_piloto.get("ok", True) or decisao_piloto.get("conta") != conta:
        return -3, "COTA_RESERVADA: chamada sem oferta do carrossel", None
    cli = "Codex" if eh_codex(conta) else "Antigravity"
    tarefa = N.tarefa_atual()
    prazo = tarefa.prazo_claude or float("inf")

    def parar():
        return tarefa.parar or N.KILL["ativo"] or (parar_extra is not None and parar_extra()) or time.time() >= prazo

    area = None
    inicio, inicio_real, motivo, resultado, fim_saida = None, None, "", "erro", ""
    escolhido = decisao_piloto["id_cli"]
    finalidade = roteiro if avulsa else "triagem" if roteiro == "triar-processo.md" else "analise"
    tipo_uso = "minuciosa" if roteiro == "analisar-minucioso.md" else finalidade
    profundidade = "continuação" if continuacao else "triagem" if finalidade == "triagem" else ""
    chat = 0 if fundo else N.chat_de_ia()

    def registrar_chamada():
        if inicio is not None:
            tokens = (_tokens_codex(conta, area, inicio_real, area.parent / "sessions") if avulsa
                      else _tokens_codex(conta, area, inicio_real)) if cli == "Codex" else {}
            N.evento("chamada_ia", conta=conta, processo=numero, comando=roteiro,
                     finalidade=finalidade, chat=chat, modelo=escolhido,
                     analise=profundidade,
                     resultado="ok" if resultado == "ok" else "erro", motivo=motivo,
                     limite=motivo == "limite do plano", segundos=round(time.monotonic() - inicio), **tokens,
                     **({"fim_saida": fim_saida} if fim_saida else {}))
            try:
                if resultado == "ok":
                    piloto.ler_depois_do_ok(decisao_piloto)   # 12/12: sem leitura nova o cartão dizia "sem dado"
                uso_depois = (CC.ler().get("uso") or {}).get(conta) or {}
                consumo = _consumo_semanal(uso_antes, uso_depois, inicio_real)
                consumo_5h = _consumo_semanal(uso_antes, uso_depois, inicio_real, periodo="sessao")
            except Exception as e:                 # o aviso nunca derruba uma análise concluída
                print(f"(consumo da chamada: {e})")
                consumo = consumo_5h = None
            _avisar_chamada(inicio_real, tipo_uso, conta, escolhido, numero,
                           motivo == "limite do plano", tokens, consumo, consumo_5h)

    try:
        # 2026-12-06.7 (dono): prazo maior apenas para Gemini grande de fundo, à noite.
        prazo_local = N.AGY_PRAZO_S
        if cli == "Antigravity" and fundo and not avulsa:
            from jasei import analise as AN, rotinas as RT
            texto = Path(pasta) / "para_analise.txt"
            if not RT.ROTINA.get("em_curso") and AN.dentro_da_rotina():
                try:
                    # 2026-12-06.8: o texto fica pequeno quando os documentos são muitos (22.6.000000879-3: 23 KB, 202 docs)
                    docs = sum(1 for _ in (Path(pasta) / "documentos").iterdir()) if (Path(pasta) / "documentos").is_dir() else 0
                    if docs > 60 or texto.stat().st_size > 300_000:
                        prazo_local = 4500
                except OSError:
                    pass
        if roteiro == "analisar-minucioso.md" and not avulsa:   # 2026-12-08.6: teto pelo tamanho, como no Claude
            from jasei import analise as AN
            prazo_local = max(prazo_local, AN.teto_profunda_min(pasta) * 60)
        if timeout_s is not None:
            prazo_local = timeout_s
        # 2026-12-09 (dono): prazo monotônico total fixado antes da 1ª tentativa, limitado pelo fim da rotina.
        prazo_orcamento = float(prazo_local)
        if prazo < float("inf"):
            prazo_orcamento = max(0.0, min(prazo_orcamento, prazo - time.time()))
        limite_total = time.monotonic() + prazo_orcamento
        env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "XDG_RUNTIME_DIR",
                                           "DBUS_SESSION_BUS_ADDRESS") if k in os.environ}
        env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        # 2026-12-06.7 (dono): repete uma vez, com a mesma lista de permissões.
        aviso = "\nO comando anterior foi negado. Use só: " + ", ".join(N.AGY_COMANDOS) + ". " + DICA_TERMINAL

        proc_rc = 1
        erro_repeticao = "comando negado; sem tempo ou cota para repetir"
        for tentativa in range(2):
            repetir = False
            grupo = "" if eh_codex(conta) else grupo_uso_modelo(escolhido)
            # 2026-12-04.2 (dono): a vaga compartilhada também serializa agy e agy2.
            with N.vez_do_claude(lambda: parar() or time.monotonic() >= limite_total) as livre, ExitStack() as conta_em_uso:   # a vaga também protege a memória do Pi
                if not livre or parar():
                    if tentativa:
                        return proc_rc, erro_repeticao, area
                    return -3, "Análise interrompida.", area
                if not disponivel(conta, grupo=grupo):
                    if tentativa:
                        return proc_rc, erro_repeticao, area
                    from jasei import cota_claude as Q, usuarios as US
                    aviso_conta = (f"Conta do {cli} desligada ou sem cota." if US.nivel_de(N.chat_atual()) == "admin"
                                   else Q.aviso_limite_usuario() if volta_cota(conta, grupo=grupo) else "Serviço de análise indisponível.")
                    if avulsa:
                        raise SlotIndisponivel(aviso_conta)
                    return 1, aviso_conta, area
                vinculo = TRABALHOS_EM_USO[conta] = (tarefa, tarefa.inicio, uuid.uuid4().hex[:16])
                EM_USO.add(conta)

                def soltar_conta(vinculo=vinculo):      # 24/12/2026: outra análise pode ter assumido a mesma conta
                    if TRABALHOS_EM_USO.get(conta) is vinculo:
                        del TRABALHOS_EM_USO[conta]
                        EM_USO.discard(conta)
                conta_em_uso.callback(soltar_conta)
                uso_antes = (CC.ler().get("uso") or {}).get(conta) or {}
                conta_em_uso.callback(registrar_chamada)
                area = pasta if avulsa else preparar_area(numero, pasta, roteiro, sei_unidades.ativa())
                if continuacao:
                    # 2026-12-04.21 (dono): a continuação também consulta o diário das pranchas já conferidas.
                    diario = Path(pasta) / "pranchas_conferidas.md"
                    _copiar(diario, area / _nome(numero) / diario.name)
                prompt = avulsa[0] if avulsa else pedido(numero, roteiro, area, continuacao=continuacao,
                                                        instrucao=instrucao, pasta=pasta)
                restante = limite_total - time.monotonic()
                if prazo < float("inf"):
                    restante = min(restante, prazo - time.time())
                prazo_s = max(1, int(restante))
                if avulsa:
                    _preparar_estado_avulso(conta, area.parent / "home", conta_em_uso)
                    # 2026-12-09 (dono): o Codex avulso recebe o esforço escolhido pelo piloto.
                    argv = _comando_avulso(conta, area, prompt, prazo_s, escolhido, *avulsa[1:],
                                           **({"esforco": esforco} if esforco is not None else {}))
                else:
                    prompt_tentativa = prompt + (aviso if tentativa and cli == "Antigravity" else "")
                    argv = comando(conta, area, prompt_tentativa, prazo_s,
                                   modelo_pedido=escolhido, esforco=esforco)
                diagnostico = conta_em_uso.enter_context(tempfile.TemporaryFile()) if avulsa else None
                captura = conta_em_uso.enter_context(tempfile.TemporaryFile()) if avulsa else None
                with tarefa.trava:
                    if parar() or time.monotonic() >= limite_total:
                        return (proc_rc, erro_repeticao, area) if tentativa else (-3, "Análise interrompida.", area)
                    if acesso_ok is not None and not acesso_ok():
                        raise AcessoProcessoRevogado()
                    try:
                        piloto.preparar_tentativa(decisao_piloto)
                        if not avulsa and acesso_ok is not None and not acesso_ok():
                            raise AcessoProcessoRevogado()
                        # 2026-12-09 (dono): a espera pela vaga também gasta o terço reservado à repetição.
                        if tentativa and (limite_total - time.monotonic() < prazo_orcamento / 3.0 or parar()):
                            return proc_rc, erro_repeticao, area
                        proc = subprocess.Popen(argv, cwd=area, env=env, stdin=subprocess.DEVNULL,
                                                stdout=captura or subprocess.PIPE,
                                                stderr=diagnostico or subprocess.STDOUT, text=True,
                                                encoding="utf-8", errors="replace", start_new_session=True)
                    except OSError as erro:
                        if avulsa and troca_so_antes:
                            raise SlotIndisponivel(f"Não consegui iniciar o {cli}.") from erro
                        raise
                    if tarefa.proc is None or tarefa.proc.poll() is not None:
                        tarefa.proc = proc
                    else:
                        tarefa.acompanhados[id(proc)] = proc
                    piloto.iniciar(decisao_piloto)
                    if inicio is None:
                        inicio = time.monotonic()
                        inicio_real = time.time()
                mensagem, saida = "", ""
                try:
                    # 2026-12-09 (dono): esperar pela vaga não é iniciar uma rodada da minuciosa.
                    if ao_iniciar is not None:
                        ao_iniciar()
                    if painel:
                        acao = ({"redacao": "está redigindo o texto…", "conferencia": "está conferindo as informações",
                                 "pergunta": "está preparando a resposta"}.get(finalidade, "está executando a tarefa")
                                if avulsa else "está lendo os documentos e as normas")
                        from jasei import usuarios as US

                        autor = CC.rotulo_ia(conta, escolhido) if US.nivel_de(N.chat_atual()) == "admin" else "A IA"
                        painel.atualizar(etapa=f"🧠 {N.esc(autor)} {acao}", forcar=True)
                    while True:
                        if parar() or time.monotonic() >= limite_total:
                            if (time.monotonic() >= limite_total and not (tarefa.parar or N.KILL["ativo"])
                                    and not (parar_extra and parar_extra())):
                                motivo = "passou do prazo"
                                mensagem = f"O {cli} excedeu o prazo."
                            else:
                                mensagem = "Análise interrompida."
                            break
                        try:
                            saida, _ = proc.communicate(timeout=min(2, max(0, limite_total - time.monotonic())))
                            break
                        except subprocess.TimeoutExpired:
                            if painel:
                                painel.atualizar()
                finally:
                    try:
                        if mensagem or proc.poll() is None:
                            try:
                                os.killpg(proc.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                            saida, _ = proc.communicate(timeout=5)
                    finally:
                        with tarefa.trava:
                            tarefa.acompanhados.pop(id(proc), None)
                            if tarefa.proc is proc:
                                tarefa.proc = None
                if avulsa:
                    captura.seek(0)
                    bruto = captura.read(LIMITE_SAIDA + 1)
                    if len(bruto) > LIMITE_SAIDA and avulsa[2] and not eh_codex(conta):
                        raise ValueError("Resposta grande demais.")
                    resposta = saida = bruto.decode("utf-8", errors="replace")
                    # O aviso de limite vem no fim: numa análise longa, o começo do registro sozinho passava do teto de leitura.
                    diagnostico.seek(max(0, diagnostico.seek(0, os.SEEK_END) - LIMITE_SAIDA))
                    saida += "\n" + diagnostico.read(LIMITE_SAIDA).decode("utf-8", errors="replace")
                else:
                    N._gravar_texto_atomico(area / "agy.saida", saida)
                if mensagem or parar():
                    saude.registrar_chamada(decisao_piloto, codigo=-1)
                    motivo = motivo or "interrompida"
                    return (-3 if parar() else 1), mensagem or "Análise interrompida.", area
                agora = datetime.now()
                classe, detalhe = classificar(proc.returncode, saida, conta, agora)
                if classe == "erro" and cli == "Codex":
                    if falta := _cota_acabou(conta, area, inicio_real, avulsa, agora):
                        classe, detalhe = "cota", falta
                    else:
                        # Só a linha de erro do programa: o resto do registro traz trechos de documentos.
                        fim_saida = next((l.strip()[:160] for l in reversed(saida.splitlines()[-20:])
                                          if re.match(r"\s*(?:ERROR|Error|stream error)\b", l)), "")
                if classe == "modelo":
                    try:
                        catalogo.suspender_oferta(conta, escolhido, agora)
                    except OSError as erro:
                        N.evento("erro", onde="suspender_oferta_ia", conta=conta, modelo=escolhido, erro=str(erro))
                saude.registrar_chamada(decisao_piloto, codigo=proc.returncode, saida=saida, classe=classe, agora=agora)
                comando_negado = cli == "Antigravity" and re.search(
                    r'no output produced[^\n]*required the "command" permission[^\n]*auto-denied', saida, re.I)
                if avulsa or not comando_negado:
                    if proc.returncode == 124 or (classe == "erro" and
                                                 (time.monotonic() >= limite_total - 1 or re.search(
                                                     r"^jetski:.*(?:timed out|timeout|deadline exceeded)", saida, re.I | re.M))):
                        motivo = "passou do prazo"
                        return proc.returncode or 1, f"O {cli} excedeu o prazo.", area
                    if classe == "cota":
                        if decisao_piloto:
                            decisao_piloto["resultado"] = "limite"
                        motivo = "limite do plano"
                        volta = agora + timedelta(seconds=detalhe or 300)
                        if not detalhe and cli == "Codex":
                            uso = (CC.ler().get("uso") or {}).get(conta) or {}
                            virada = CC._hora(uso.get("sessao_reinicia"))
                            if virada and not virada.tzinfo and virada > agora:
                                volta = virada
                        cfg = catalogo.ler()
                        chave = json.dumps(_chave_cota(conta, grupo, cfg))
                        with TRAVA_COTA:
                            salvas = _cotas()
                            salvas[chave] = volta.isoformat()
                            N._gravar_json_atomico(N.BASE / "estado" / ARQ_COTA, salvas)
                        if decisao_piloto:
                            decisao_piloto["bloqueado_ate"] = volta
                        from jasei import cota_claude as Q, usuarios as US
                        detalhe = (f"Cota do {cli} esgotada. Tente após {volta:%H:%M}."
                                   if US.nivel_de(N.chat_atual()) == "admin" else Q.aviso_limite_usuario(agora))
                    resultado = classe
                    if avulsa:
                        if not troca_so_antes and (classe in ("cota", "auth", "modelo")
                                                    or (classe == "erro" and modelo_indisponivel(saida))):
                            raise SlotIndisponivel(detalhe)
                        if classe == "ok":
                            saida = "\n".join(l for l in resposta.splitlines() if not l.startswith(("jetski:", "AGY_ERROR:")))
                    return (0, saida, area) if classe == "ok" else (proc.returncode or 1, detalhe, area)
                if tentativa:
                    motivo = "comando negado"
                    return proc.returncode or 1, "O Antigravity terminou com comando negado.", area
                # 2026-12-09 (dono): na 1ª negação, fecha a tentativa e libera a vaga antes de sondar e readmitir.
                motivo = "comando negado"
                resultado = "erro"
                proc_rc = proc.returncode or 1
                repetir = True
            if not repetir:
                break
            if decisao_piloto:
                piloto.encerrar_tentativa(decisao_piloto)
            restante = limite_total - time.monotonic()
            if restante < prazo_orcamento / 3.0 or parar():
                return proc_rc, erro_repeticao, area
            # 2026-12-09 (dono): exige sonda nova e readmite só no Gemini da mesma cota e grupo de uso.
            inicio_sonda = ((decisao_piloto or {}).get("_agora") or datetime.now()).replace(microsecond=0)
            try:
                with saude.sondagem(conta, inicio_sonda, reverificar=False) as permitida:
                    uso = ler_uso(conta, grupo=grupo) if permitida else None
            except Exception:
                uso = None
            leitura = cotas._normalizar_uso(uso, inicio_sonda) if isinstance(uso, dict) else {}
            if (not leitura.get("valida") or leitura["lido_em"] < inicio_sonda
                    or limite_total - time.monotonic() < prazo_orcamento / 3.0 or parar()):
                return proc_rc, erro_repeticao, area
            if decisao_piloto:
                cfg = catalogo.ler()
                nova = piloto.readmitir(decisao_piloto, contas=cotas.membros_grupo(cfg, conta),
                                        grupo=_chave_cota(conta, grupo, cfg), leitura_minima=leitura["lido_em"])
                if not nova.get("ok"):
                    return proc_rc, erro_repeticao, area
                conta = nova["conta"]
                escolhido = nova["id_cli"]
                esforco = nova.get("esforco")
            inicio = None
            inicio_real = None
            motivo = ""
            resultado = "erro"
    except EsperaIA:
        raise
    except AcessoProcessoRevogado:
        raise
    except AcessoRevogado:
        saude.registrar_chamada(decisao_piloto, codigo=1, classe="auth")
        raise
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return 1, f"Falha na execução do {cli} ({type(e).__name__}).", area


def _ler_saida(area, numero, arquivo):
    if area.is_symlink() or area.resolve() != area.absolute():
        raise ValueError("Área inválida.")
    pasta = area / _nome(numero)
    if pasta.is_symlink():
        raise ValueError("Pasta inválida.")
    arq = pasta / arquivo
    st = arq.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise ValueError("Saída precisa ser um arquivo regular da área.")
    with os.fdopen(os.open(arq, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), encoding="utf-8") as f:
        return json.load(f)


def ler_analise(area, numero, *, minuciosa=False, triagem=False, unidade=None, ajustar_pranchas=True):
    a = _ler_saida(area, numero, "analise.json")
    tarefa = "minuciosa" if minuciosa else "triagem" if triagem else "analise"
    if ajustar_pranchas and isinstance(a, dict):
        pranchas_sem_imagem(a, area, numero)
    if not minuciosa:
        ajustar_lacunas(a)
    return validar_analise(a, tarefa=tarefa, numero=numero, unidade=unidade or sei_unidades.ativa())


def pranchas_sem_imagem(a, area, numero):
    """Com imagens na área, prancha só conta como conferida até o número de imagens; sem imagem, vale o texto (marcado)."""
    pranchas, cob = a.get("pranchas"), a.get("cobertura")
    docs = area / _nome(numero) / "documentos"
    imagens = {p.name for p in docs.glob("*_p*.png") if re.fullmatch(r"\d+_(img|dwg)_p\d+\.png", p.name)}
    # shortcut: conta as imagens disponíveis, não as que o agy abriu de fato; ler o db da conversa se ele começar a pular folhas
    limite = len(imagens)
    if not limite:
        # 2026-12-04.2: sem imagem na coleta o Claude também confere pelo texto do PDF (26.18.000003865-9); vale igual,
        # mas fica escrito na linha da prancha
        for p in pranchas if isinstance(pranchas, list) else []:
            if isinstance(p, dict) and "texto" not in str(p.get("conferido", "")).lower():
                p["conferido"] = "pelo texto do PDF (a coleta não gerou imagem): " + str(p.get("conferido", ""))
        return a
    if isinstance(pranchas, list):
        for p in pranchas[limite:]:
            if isinstance(p, dict):
                p["conferido"] = "não verificada: sem imagem da prancha na pasta (lido só o texto)"
    if isinstance(cob, dict) and isinstance(cob.get("pranchas_conferidas"), int) and cob["pranchas_conferidas"] > limite:
        cob["pranchas_conferidas"] = limite
    return a


def importar(area, numero, pasta, *, conta=None, minuciosa=False, modelo_pedido=None, esforco=None,
             triagem=False, candidata=None, manter_calculos=False):
    from jasei.rotinas import AnaliseVigente, SaidaVigente

    if conta is None:
        conta = N.AGY_CONTA
    try:
        tarefa = "minuciosa" if minuciosa else "triagem" if triagem else "analise"
        if candidata is None:
            a = ler_analise(area, numero, minuciosa=minuciosa, triagem=triagem)
        else:
            # Publica exatamente os dados que o chamador conferiu, sem reler a saída da IA.
            a = dict(validar_analise(candidata, tarefa=tarefa, numero=numero, unidade=sei_unidades.ativa()))
        a["unidade"] = sei_unidades.ativa()
        escolhido = modelo_pedido or modelo(conta)
        a.update(motor=conta, modelo=escolhido)
        a.pop("esforco", None)
        if esforco:
            a["esforco"] = esforco
        if eh_codex(conta):
            a["modelo_exibicao"] = nome_modelo(conta, escolhido)
        try:
            calculos = _ler_saida(area, numero, "calculos_entrada.json")
        except FileNotFoundError:
            calculos = None
        else:
            if not isinstance(calculos, dict) or not calculos:
                return False
        arq = pasta / "analise.json"
        entrada = pasta / "calculos_entrada.json"
        arquivo_anterior = entrada.with_name("calculos_entrada.anterior.json")
        if pasta.is_symlink() or arq.is_symlink() or entrada.is_symlink():
            return False
        if calculos is None and not manter_calculos and entrada.exists() and arquivo_anterior.is_symlink():
            return False
        # Também aceita o diário pedido pelo roteiro da análise completa, quando houver.
        diario = pasta / "pranchas_conferidas.md"
        registro = None
        if not triagem:
            try:
                registro = ler_saida_tarefa(area / _nome(numero), diario.name)
            except FileNotFoundError:
                pass
            if registro is not None and diario.is_symlink():
                return False
        vigente = AnaliseVigente(arq, preservar_analise_simples=False, incluir_diario=registro is not None)
        anterior = None
        try:
            if calculos is not None:
                N._gravar_json_atomico(entrada, calculos, indent=2)
            elif entrada.exists() and not manter_calculos:
                anterior = SaidaVigente(arquivo_anterior)
                entrada.replace(anterior.arq)
            if registro is not None:
                N._gravar_texto_atomico(diario, registro)
            N._gravar_json_atomico(arq, a, indent=2)
        except Exception:
            vigente.restaurar()
            if anterior is not None:
                anterior.restaurar()
            raise
        return True
    except (OSError, ValueError, KeyError):
        return False
