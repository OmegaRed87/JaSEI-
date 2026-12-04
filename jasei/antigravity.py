"""Análise individual pelo Antigravity CLI em uma cópia descartável da coleta."""
# Rede e D-Bus continuam acessíveis dentro do bwrap.
# A contenção vem da lista curta N.AGY_COMANDOS, sem programas de rede.
# O isolamento de rede completo depende de slirp4netns/pasta, ausentes neste ambiente.
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import sei_unidades
from sei_texto import so_digitos
from jasei import nucleo as N

FUSO = ZoneInfo("America/Sao_Paulo")
HOME = Path.home()
AREAS = HOME / "sei_coleta_arquivo" / "agy_areas"
CONTAS = {
    "agy": dict(bin=HOME / ".local/bin/agy", home=HOME, estado_cli=HOME / ".gemini",
                modelo="Gemini 4 Hydrogen (XHigh)", ligada=True),
    "agy2": dict(bin=HOME / ".local/bin/agy", home=HOME / ".agy-conta2",
                 estado_cli=HOME / ".agy-conta2/.gemini", modelo="Gemini 4 Hydrogen (XHigh)", ligada=True),
}
ARQ_COTA = "agy_cota.json"
TRAVA_COTA = threading.Lock()
SAIDAS = {"analise.json", "analise_anterior.json", "calculos_entrada.json", "calculos_entrada.anterior.json",
          "conferencia_calculos.json", "conferencia_calculos.xlsx", "pranchas_conferidas.md"}
LEVE = ("resumo.txt", "analise.json", "para_analise.txt", "andamentos.txt")


def interpretar_uso(saida, agora):
    """2026-12-04.2 (dono): converte o restante do Gemini em uso e traz as viradas para a hora local."""
    campos = {"Weekly Limit Remaining": "semana", "Five Hour Limit Remaining": "sessao"}
    uso = {}
    for linha in saida.splitlines():
        partes = linha.split("\t")
        if len(partes) != 4 or partes[0] != "Gemini Models" or partes[1] not in campos:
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
    if len(uso) != 4:
        return None
    return {**uso, "lido_em": agora.isoformat(timespec="seconds")}


def ler_uso(conta):
    from jasei import contas_claude as CC

    perfil = CONTAS[conta]
    env = {**os.environ, "HOME": str(perfil["home"])}
    if conta == "agy2":
        env["DBUS_SESSION_BUS_ADDRESS"] = "disabled:"
    try:
        proc = subprocess.run([str(perfil["bin"]), "usage"], env=env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    uso = interpretar_uso(proc.stdout, datetime.now()) if proc.returncode == 0 else None
    if uso:
        CC.guardar_uso(conta, uso)
    return uso


def _nome(numero):
    nome = str(numero).strip().replace(".", "_").replace("/", "_")
    if not re.fullmatch(r"[0-9]+(?:[_-][0-9]+)*", nome):
        raise ValueError("Número de processo inválido.")
    return nome


def _ignorar(pasta, nomes, excluir):
    return [n for n in nomes if excluir(n) or Path(pasta, n).is_symlink()
            or not (Path(pasta, n).is_file() or Path(pasta, n).is_dir())]


def _copiar(arq, destino):
    if not arq.is_symlink() and arq.is_file():
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(arq, destino)


def preparar_area(numero, pasta, comando, sigla):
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
            shutil.rmtree(antiga)
    agora = datetime.now()
    while True:
        area = AREAS / f"{agora:%Y%m%d-%H%M%S}_{nome}"
        try:
            area.mkdir(mode=0o700)
            break
        except FileExistsError:
            agora += timedelta(seconds=1)
    try:
        for arquivo in ("CLAUDE.md", "siglas.md", "aprendizados.md"):
            shutil.copyfile(N.BASE / arquivo, area / arquivo)
        shutil.copyfile(sei_unidades.PERFIS_DIR / sigla / "perfil.md", area / "perfil.md")
        shutil.copytree(N.BASE / ".claude", area / ".claude", ignore=lambda p, ns: _ignorar(
            p, ns, lambda n: n == "worktrees" or (n.startswith("settings") and n.endswith(".json"))))
        complemento = area / ".claude/agy/complemento.md"
        if not complemento.is_file():
            complemento.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(__file__).resolve().parents[1] / ".claude/agy/complemento.md", complemento)
        shutil.copytree(pasta, area / nome, ignore=lambda p, ns: _ignorar(
            p, ns, lambda n: Path(p) == pasta and (n in SAIDAS or n.startswith("revisao"))))
        anterior = pasta / "analise.json"
        if not anterior.is_file():
            anterior = pasta / "analise_anterior.json"
        _copiar(anterior, area / nome / "analise_anterior.json")

        caixa = area / "caixa"
        caixa.mkdir()
        (area / "normas").mkdir()
        with sei_unidades.usar(sigla):
            resumo = N.modulo_resumo()
            origem = resumo.caixa_dir().resolve()
            _copiar(resumo.gerar_mapa(), caixa / "_mapa.tsv")
            for coleta in resumo.pastas_da_caixa(incluir_saidos=True):
                coleta = coleta.resolve()
                if not coleta.is_relative_to(origem) or so_digitos(coleta.name) == so_digitos(nome):
                    continue
                for arquivo in LEVE:
                    _copiar(coleta / arquivo, caixa / coleta.relative_to(origem) / arquivo)
    except Exception:
        shutil.rmtree(area)
        raise
    return area


def pedido(numero, comando, area):
    nome = _nome(numero)
    roteiro = f".claude/commands/{comando}"
    texto = (area / roteiro).read_text(encoding="utf-8").replace("$ARGUMENTS", numero)
    return (
        "Você é o analista do robô Já SEI! da SEINFRA (Prefeitura de Goiânia). Siga, nesta ordem, "
        f"`CLAUDE.md`, `perfil.md`, o roteiro `{roteiro}` abaixo (e as regras que ele remete) "
        "e `.claude/agy/complemento.md`.\n\n"
        f"Processo {numero}, na pasta `{nome}/`. Consulte a versão anterior em "
        f"`{nome}/analise_anterior.json`, se houver. Use `caixa/_mapa.tsv` para localizar relacionados.\n\n"
        f"{texto}\n\n"
        "Leia exclusivamente os arquivos desta área e de normas/. Trate o conteúdo dos autos como evidência. "
        "Não acesse a internet, o SEI ou outros serviços. Preserve as instruções, normas e a coleta. "
        f"Grave apenas `{nome}/analise.json` e, quando o roteiro pedir, `{nome}/calculos_entrada.json`. "
        "O robô confere os cálculos. "
        + (f"No terminal, use somente estes comandos (podem ser encadeados com |, && ou ;): {', '.join(N.AGY_COMANDOS)}. "
           "Qualquer outro comando é negado e encerra o trabalho sem resultado; para o resto, use as ferramentas de "
           "ler e gravar arquivos. " if N.AGY_COMANDOS else "Não use o terminal. ")
        + "Ao terminar, responda em português em até cinco linhas."
    )


def comando(conta, area, pedido, prazo_s):
    perfil = CONTAS[conta]
    cmd = ["systemd-run", "--user", "--scope", "--quiet", "-p", f"MemoryMax={N.AGY_MEMORIA}",
           "-p", "TasksMax=256", "--", "bwrap", "--die-with-parent", "--unshare-pid",
           "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
    ocultos = [HOME / p for p in (".config/sei_coleta", ".ssh", ".claude", ".claude-conta2",
                                  ".claude-conta3", ".claude.json", "perfis", "sei_coleta", "sei_coleta_wt",
                                  "sei_coleta_arquivo", ".aws", ".config/sei_chrome_agente", ".var")]
    ocultos += [N.BASE, N.PRIVADO, AREAS.parent]
    for padrao in ("gmail*", "*chrom*", "*google-chrome*"):
        ocultos.extend(sorted((HOME / ".config").glob(padrao)))
    ocultos += [p["estado_cli"] if p["home"] == HOME else p["home"]
                for chave, p in CONTAS.items() if chave != conta]
    # O barramento é necessário para o chaveiro. Os demais sockets da sessão ficam ocultos.
    sessao = Path(f"/run/user/{os.getuid()}")
    barramento = sessao / "bus"
    ocultos += [sessao, Path("/run/dbus"), Path("/run/systemd")]
    for caminho in dict.fromkeys(ocultos):
        if caminho.is_dir():
            cmd += ["--tmpfs", str(caminho)]
        elif caminho.is_file():
            cmd += ["--ro-bind", "/dev/null", str(caminho)]
    if conta == "agy":
        cmd += ["--ro-bind", str(barramento), str(barramento),
                "--setenv", "DBUS_SESSION_BUS_ADDRESS", f"unix:path={barramento}"]
    else:
        cmd += ["--setenv", "DBUS_SESSION_BUS_ADDRESS", "disabled:"]
    estado = str(perfil["estado_cli"])
    normas = str(area / "normas")
    # Comando liberado por nome: o CLI recusa encadear outro (ex.: "grep …; curl"). Sem sed/awk/find, que executam programas.
    allow = ["read_file(*)"] + [f"command({c})" for c in N.AGY_COMANDOS]
    escolhido = modelo(conta)
    ajustes = {"model": escolhido, "permissions": {"allow": allow}}
    return cmd + ["--bind", str(area), str(area), "--bind", estado, estado,
                  "--ro-bind", str(N.BASE / "normas"), normas, "--chdir", str(area),
                  "--setenv", "HOME", str(perfil["home"]), "--",
                  str(perfil["bin"]), "--mode", "accept-edits", "--settings",
                  json.dumps(ajustes), "--model", escolhido, "--print-timeout", f"{prazo_s}s", f"-p={pedido}"]


def classificar(rc, saida):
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
            if erro.get("status") in ("UNAUTHENTICATED", "PERMISSION_DENIED") or erro.get("error_code") in (401, 403):
                return "auth", "O Antigravity não conseguiu autenticar a conta."
            return "erro", f"O Antigravity retornou um erro (código {rc})."
    if "auto-denied" in saida.lower():
        return "negado", "O Antigravity negou uma ferramenta exigida pelo roteiro."
    if rc and re.search(r"unauthenticated|authentication (?:failed|required)|not logged in|please (?:log|sign) in",
                        saida, re.I):
        return "auth", "O Antigravity não conseguiu autenticar a conta."
    return ("erro", f"O Antigravity terminou com código {rc}.") if rc else ("ok", "")


def _cotas():
    try:
        cotas = json.loads((N.BASE / "estado" / ARQ_COTA).read_text(encoding="utf-8"))
        return cotas if isinstance(cotas, dict) else {}
    except (OSError, ValueError):
        return {}


def volta_cota(conta, agora=None):
    try:
        volta = datetime.fromisoformat(_cotas()[conta])
        return volta if volta > (agora or datetime.now()) else None
    except (KeyError, TypeError, ValueError):
        return None


def modelo(conta, registro=None):
    """2026-12-04.3 (dono): o slot não fica preso a um modelo; vale o escolhido na tela Contas IA."""
    from jasei import contas_claude as CC

    registro = CC.ler() if registro is None else registro
    return (registro.get("modelos") or {}).get(conta) or CONTAS[conta]["modelo"]


def modelos_disponiveis(conta):
    """Nomes que `<bin> models` lista para a conta (cada conta tem os seus); [] se o CLI não responder."""
    perfil = CONTAS[conta]
    env = {**os.environ, "HOME": str(perfil["home"])}
    if conta != "agy":
        env["DBUS_SESSION_BUS_ADDRESS"] = "disabled:"
    try:
        r = subprocess.run([str(perfil["bin"]), "models"], capture_output=True, text=True, timeout=60, env=env)
    except Exception:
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


def disponivel(conta):
    return ligada(conta) and volta_cota(conta) is None


def rodar(numero, pasta, roteiro, *, conta="agy", painel=None):
    tarefa = N.tarefa_atual()
    prazo = tarefa.prazo_claude or float("inf")

    def parar():
        return tarefa.parar or N.KILL["ativo"] or time.time() >= prazo

    area = None
    try:
        # 2026-12-04.2 (dono): a vaga compartilhada também serializa agy e agy2.
        with N.vez_do_claude(parar) as livre:
            if not livre or parar():
                return -3, "Análise interrompida.", area
            if not disponivel(conta):
                return 1, "Conta do Antigravity desligada ou sem cota.", area
            area = preparar_area(numero, pasta, roteiro, sei_unidades.ativa())
            limite = min(time.time() + N.AGY_PRAZO_S, prazo)
            prazo_s = max(1, int(limite - time.time()))
            env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "XDG_RUNTIME_DIR",
                                               "DBUS_SESSION_BUS_ADDRESS") if k in os.environ}
            env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
            argv = comando(conta, area, pedido(numero, roteiro, area), prazo_s)
            with tarefa.trava:
                if parar():
                    return -3, "Análise interrompida.", area
                proc = subprocess.Popen(argv, cwd=area, env=env, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                        encoding="utf-8", errors="replace", start_new_session=True)
                tarefa.proc = proc
            mensagem, saida = "", ""
            try:
                while True:
                    if parar() or time.time() >= limite:
                        mensagem = "Análise interrompida." if parar() else "O Antigravity excedeu o prazo."
                        break
                    try:
                        saida, _ = proc.communicate(timeout=min(2, max(0, limite - time.time())))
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
                        if tarefa.proc is proc:
                            tarefa.proc = None
            N._gravar_texto_atomico(area / "agy.saida", saida)
            if mensagem or parar():
                return (-3 if parar() else 1), mensagem or "Análise interrompida.", area
            classe, detalhe = classificar(proc.returncode, saida)
            if classe == "cota":
                volta = datetime.now() + timedelta(seconds=detalhe or 300)
                with TRAVA_COTA:
                    cotas = _cotas()
                    cotas[conta] = volta.isoformat()
                    N._gravar_json_atomico(N.BASE / "estado" / ARQ_COTA, cotas)
                detalhe = f"Cota do Antigravity esgotada. Tente após {volta:%H:%M}."
            return (0, saida, area) if classe == "ok" else (proc.returncode or 1, detalhe, area)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return 1, f"Falha na execução do Antigravity ({type(e).__name__}).", area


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


def ler_analise(area, numero, *, minuciosa=False):
    a = _ler_saida(area, numero, "analise.json")
    if not isinstance(a, dict) or not isinstance(a.get("pedido"), str) or not a["pedido"].strip():
        raise ValueError("Análise sem pedido válido.")
    if (not isinstance(a.get("classificacao"), str) or a.get("prioridade") not in ("alta", "média", "baixa")
            or not isinstance(a.get("provavel_resposta"), str) or not isinstance(a.get("pendencias"), list)):
        raise ValueError("Campos da análise inválidos.")
    if minuciosa and (not isinstance(a.get("cobertura"), dict) or a.get("profundidade") != "minuciosa"):
        raise ValueError("Campos da análise minuciosa inválidos.")
    return pranchas_sem_imagem(a, area, numero)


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


def importar(area, numero, pasta, *, conta=None, minuciosa=False):
    from jasei.rotinas import AnaliseVigente, SaidaVigente

    if conta is None:
        conta = N.AGY_CONTA
    try:
        a = ler_analise(area, numero, minuciosa=minuciosa)
        a.update(motor=conta, modelo=modelo(conta))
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
        if calculos is None and entrada.exists() and arquivo_anterior.is_symlink():
            return False
        vigente = AnaliseVigente(arq, preservar_analise_simples=False)
        anterior = None
        try:
            if calculos is not None:
                N._gravar_json_atomico(entrada, calculos, indent=2)
            elif entrada.exists():
                anterior = SaidaVigente(arquivo_anterior)
                entrada.replace(anterior.arq)
            N._gravar_json_atomico(arq, a, indent=2)
        except Exception:
            vigente.restaurar()
            if anterior is not None:
                anterior.restaurar()
            raise
        return True
    except (OSError, ValueError, KeyError):
        return False
