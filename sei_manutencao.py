#!/usr/bin/env python3
"""🩺 Autodiagnóstico e 🧹 limpeza do robô, no fim da rotina noturna (sei_bot.rotina_continuar).

Diagnóstico: disco, Raspberry (temperatura, energia, memória), Chrome e sessão do SEI, Claude Code e conta,
falhas da noite (eventos.jsonl), arquivos do estado/ ilegíveis e a última varredura.
Limpeza (só o que o robô recria ou não usa mais; nada da caixa, das análises nem do estado):
  • cache_pdf/   PDF do processo que saiu da unidade há mais de LIMPEZA_PDF_DIAS (se voltar, é baixado de novo);
  • caixa/*/<processo>/documentos/ do processo que saiu há mais de LIMPEZA_DOCUMENTOS_DIAS, em todos os dias
                (análise, andamentos, dados.json, resumo e analises_docs ficam; se voltar, a coleta refaz a pasta);
  • caixa/<dia>/<processo>/ com mais de LIMPEZA_COPIAS_DIAS: documentos/, processo_completo.txt e para_analise.txt
                da cópia que um dia mais novo já tem (as cópias mais novas, os JSON, análises e correções ficam);
  • caixa/<dia>/<processo>/documentos/*.png da cópia que já tem coleta mais nova, a partir de IMAGENS_DIAS: a imagem
                igual à da cópia mais nova vira uma ligação para ela; a diferente vai para caixa_antiga/ (atalho para o
                cartão SD) e sai de lá em LIMPEZA_COPIAS_DIAS. Sem o cartão, ela fica onde está;
  • cache_anexos/ anexo guardado há mais de LIMPEZA_ANEXOS_DIAS sem ser renovado;
  • diagnostico/ arquivos de depuração com mais de LIMPEZA_DIAGNOSTICO_DIAS;
  • backup/      mantém os BACKUPS_MANTER mais novos e todos dos últimos BACKUPS_DIAS;
  • sobras soltas na pasta (*.antes, *.bak, *.orig, _erro_*.png) com mais de LIMPEZA_SOBRAS_DIAS.

Terminal: python sei_manutencao.py            (diagnóstico + o que a limpeza apagaria, sem apagar)
          python sei_manutencao.py --limpar   (apaga de verdade)
"""
from sei_arquivo import gravar_atomico, registrar_limpeza as registrar_evento_limpeza
import filecmp
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
import sei_unidades

BASE = Path.home() / "sei_coleta"
ARQ_ESTADO = BASE / "estado" / "_manutencao.json"   # medida da noite anterior (crescimento) e a última limpeza
EVENTOS = BASE / "logs" / "eventos.jsonl"

LIMPEZA_PDF_DIAS = 30
LIMPEZA_DOCUMENTOS_DIAS = 30
LIMPEZA_ANEXOS_DIAS = 60
LIMPEZA_COPIAS_DIAS = 30      # 2026-12-08 (dono): prazo das cópias pesadas repetidas nas fotos diárias
IMAGENS_DIAS = 2              # 25/12/2026 (dono): imagem de coleta superada deixa o disco principal depois disto
IMAGENS_LIMITE_S = 600        # 25/12/2026: no fim da rotina, comparar tudo levou horas e atrasou a noite seguinte; o resto fica para depois
CARTAO_LIVRE_MIN = 10e9
COPIAS_PESADAS = ("documentos", "processo_completo.txt", "para_analise.txt")
LIMPEZA_DIAGNOSTICO_DIAS = 14
LIMPEZA_SOBRAS_DIAS = 14
BACKUPS_MANTER = 20
BACKUPS_DIAS = 30
SOBRAS = ("*.antes", "*.bak", "*.orig", "_erro_*.png")

DISCO_LIVRE_MIN_GB = 10        # abaixo disto: ⚠️
TEMPERATURA_MAX = 75           # °C
MEMORIA_LIVRE_MIN = 0.10       # fração da RAM disponível


def h(t):
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def tam(n):
    for u in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u in ("B", "KB") else f"{n:.1f} {u}".replace(".", ",")
        n /= 1024


def ler_json(arq, padrao=None):
    try:
        return json.loads(Path(arq).read_text(encoding="utf-8"))
    except Exception:
        return padrao


def tamanho(caminho, vistos=None):
    """Bytes de um arquivo ou pasta (hardlinks contados uma vez, como o du). Com vistos (dict inode->links vistos),
    o arquivo só conta quando o último link dele (entre dias e unidades) está sendo apagado."""
    p = Path(caminho)
    if vistos is not None and (p.is_dir() or p.is_file()):
        total = 0
        for arq in (p.rglob("*") if p.is_dir() else [p]):
            try:
                st = arq.lstat()
            except OSError:
                continue
            if not arq.is_file():
                continue
            ch = (st.st_dev, st.st_ino)
            vistos[ch] = vistos.get(ch, 0) + 1
            if vistos[ch] == st.st_nlink:       # só libera bytes quando o último link do inode sai (unidades dividem hardlinks)
                total += st.st_size
        return total
    if p.is_file():
        return p.stat().st_size
    try:
        r = subprocess.run(["du", "-sb", str(p)], capture_output=True, text=True, timeout=300)
        return int(r.stdout.split()[0])
    except Exception:
        return 0


def idade_dias(p, agora):
    return (agora - datetime.fromtimestamp(p.stat().st_mtime)).days


# ------------------------------------------------------------ 🧹 limpeza
def _ler_data(v):
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(v or "")[:len(datetime.now().strftime(fmt))], fmt)
        except ValueError:
            continue
    return None


def _data_saida(estado, arq):
    """Data da saída atual. Processo que saiu e voltou (voltou_em): a contagem recomeça na nova saída, e
    nunca conta de antes da volta, mesmo que a consulta da nova saída tenha falhado (sem data)."""
    sd = estado.get("saida") or {}
    ult = estado.get("ultima_saida") if isinstance(estado.get("ultima_saida"), dict) else {}
    voltou = _ler_data(estado.get("voltou_em"))
    data = _ler_data(sd.get("data")) or _ler_data(sd.get("detectada_em")) or voltou or _ler_data(ult.get("data"))
    data = data or datetime.fromtimestamp(arq.stat().st_mtime)
    return max(data, voltou) if voltou else data


def _raizes():
    """Todas as unidades com pasta criada (GEREST = BASE), não só a ativa."""
    return [BASE] + sorted(p for p in (BASE / "unidades").glob("*") if p.is_dir() and (p / "estado").is_dir())


def _coletas_vigentes(raiz):
    """2026-12-22 (auditoria): (pastas apontadas pelo estado, processos cujo estado não deu para ler)."""
    vigentes, protegidos = set(), set()
    for est_arq in (raiz / "estado").glob("*.json"):
        if est_arq.name.startswith("_"):
            continue
        est = ler_json(est_arq, None)
        if not isinstance(est, dict):
            protegidos.add(re.sub(r"\D", "", est_arq.stem) or est_arq.stem)
            continue
        if est.get("pasta"):
            try:
                vigentes.add(Path(est["pasta"]).resolve())
            except OSError:
                protegidos.add(re.sub(r"\D", "", est_arq.stem) or est_arq.stem)
    return vigentes, protegidos


def candidatos_limpeza(agora=None):
    """[(categoria, caminho)] do que pode ser apagado agora."""
    agora = agora or datetime.now()
    saida = []
    raizes = _raizes()

    # PDFs de processos que saíram da unidade há mais de LIMPEZA_PDF_DIAS
    # cache_pdf/ é um só para todas as unidades: só sai se nenhuma unidade ainda precisa do processo
    for pdf in (BASE / "cache_pdf").glob("*.pdf"):
        ests = []
        for r in raizes:
            arq = r / "estado" / f"{pdf.stem}.json"
            try:
                estado = json.loads(arq.read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                estado = None
            if not isinstance(estado, dict):
                print(f"Limpeza de PDF adiada: estado ilegível em {r.name if r != BASE else 'GEREST'}.")
                break
            ests.append((arq, estado))
        else:
            if not ests:
                velho = idade_dias(pdf, agora) > LIMPEZA_PDF_DIAS
            else:
                velho = all(e.get("em_caixa") is False and (agora - _data_saida(e, a)).days > LIMPEZA_PDF_DIAS
                            for a, e in ests)
            if velho:
                saida.append(("PDFs de processos que saíram da unidade", pdf))
                man = pdf.with_suffix(".json")
                if man.exists():
                    saida.append(("PDFs de processos que saíram da unidade", man))

    # documentos/ de processos que saíram da unidade há mais de LIMPEZA_DOCUMENTOS_DIAS (todos os dias da caixa);
    # a análise e o histórico do processo ficam
    for r, est_arq in ((r, a) for r in raizes for a in (r / "estado").glob("*.json")):
        if est_arq.name.startswith("_"):
            continue
        est = ler_json(est_arq, None)
        if not isinstance(est, dict) or est.get("em_caixa") is not False:
            continue
        if (agora - _data_saida(est, est_arq)).days <= LIMPEZA_DOCUMENTOS_DIAS:
            continue
        for docs in (r / "caixa").glob(f"????-??-??/{est_arq.stem}/documentos"):
            if docs.is_dir():
                saida.append(("documentos de processos que saíram da unidade", docs))

    # 2026-12-08 (dono): fotos diárias com mais de LIMPEZA_COPIAS_DIAS perdem só as cópias pesadas que um dia mais
    # novo do mesmo processo também tem; a última cópia de cada processo (a do estado) fica inteira
    corte = (agora - timedelta(days=LIMPEZA_COPIAS_DIAS)).strftime("%Y-%m-%d")
    for r in raizes:
        # 2026-12-22 (auditoria): preserva a pasta do estado e só aceita coleta publicada e completa como substituta.
        vigentes, protegidos = _coletas_vigentes(r)
        tem_mais_novo = set()                    # (processo, item) já visto num dia mais novo publicado
        mais_novo_docs = {}                      # processo -> arquivos em documentos/ de coleta publicada
        for dia in sorted((r / "caixa").glob("????-??-??"), reverse=True):
            if not dia.is_dir() or dia.is_symlink():
                continue
            for proc in dia.iterdir():
                if not proc.is_dir() or proc.is_symlink() or not proc.name[:1].isdigit():
                    continue
                publicada = (proc / "dados.json").is_file()   # gravado por último: sem ele, a coleta foi interrompida
                chave_proc = re.sub(r"\D", "", proc.name) or proc.name
                try:
                    eh_vigente = chave_proc in protegidos or proc.resolve() in vigentes
                except OSError:
                    eh_vigente = True
                for item in COPIAS_PESADAS:
                    alvo = proc / item
                    if not alvo.exists() or alvo.is_symlink():
                        continue
                    if item == "documentos":
                        if not alvo.is_dir():
                            continue
                        try:
                            entradas = list(alvo.iterdir())
                        except OSError:
                            continue
                        tem_sub = any(e.is_dir() or e.is_symlink() for e in entradas)
                        arqs = {e.name for e in entradas if e.is_file() and not e.is_symlink()}
                        if (dia.name < corte and not eh_vigente and not tem_sub
                                and proc.name in mais_novo_docs and arqs <= mais_novo_docs[proc.name]):
                            saida.append(("cópias antigas repetidas nas fotos diárias da caixa", alvo))
                        if publicada and not tem_sub:
                            mais_novo_docs.setdefault(proc.name, set()).update(arqs)
                    else:
                        if dia.name < corte and not eh_vigente and (proc.name, item) in tem_mais_novo:
                            saida.append(("cópias antigas repetidas nas fotos diárias da caixa", alvo))
                        if publicada:
                            tem_mais_novo.add((proc.name, item))

    # 2026-11-15 (revisão 2): anexo de documento de processo ainda na caixa de alguma unidade não sai pela idade
    # (o processo parado não reabre o documento e a data não se renovava). Mesma regra do cache_pdf: só "em_caixa"
    # False libera; "ids" do estado são os documentos da árvore; o nome do anexo é o id (<id>.pdf, <id>_previa.pdf).
    na_caixa = set()
    for a in (a for r in raizes for a in (r / "estado").glob("*.json") if not a.name.startswith("_")):
        e = ler_json(a, None)
        if isinstance(e, dict) and not {"em_caixa", "ids", "numero"} & e.keys():
            continue                     # não é estado de processo (ex.: agy_cota.json travava a limpeza toda noite)
        if not isinstance(e, dict) or (e.get("em_caixa") is not False and not isinstance(e.get("ids"), list)):
            # 2026-11-22.5: sem verificar o vínculo, conserva o cache compartilhado.
            print(f"Limpeza de anexos adiada: estado sem a lista de documentos em {a.parent.parent.name}/{a.name}.")
            break
        if e.get("em_caixa") is not False:
            na_caixa.update(str(i) for i in e["ids"])
    else:
        for arq in (BASE / "cache_anexos").glob("*"):
            if arq.is_file() and idade_dias(arq, agora) > LIMPEZA_ANEXOS_DIAS \
                    and arq.name.split(".")[0].split("_")[0] not in na_caixa:
                saida.append(("anexos antigos guardados", arq))

    for arq in (BASE / "diagnostico").glob("*"):
        if idade_dias(arq, agora) > LIMPEZA_DIAGNOSTICO_DIAS:
            saida.append(("arquivos de depuração", arq))

    backups = sorted(p for p in (BASE / "backup").glob("*") if p.is_dir())
    for p in backups[:-BACKUPS_MANTER] if len(backups) > BACKUPS_MANTER else []:
        if idade_dias(p, agora) > BACKUPS_DIAS:
            saida.append(("backups antigos", p))

    for padrao in SOBRAS:
        for arq in BASE.glob(padrao):
            if arq.is_file() and idade_dias(arq, agora) > LIMPEZA_SOBRAS_DIAS:
                saida.append(("sobras de versões antigas", arq))
    return saida


def _igual(arq, outros):
    tam_arq = arq.stat().st_size
    return next((o for o in outros if o.stat().st_size == tam_arq and filecmp.cmp(o, arq, shallow=False)), None)


def _sincronizar(pasta):
    fd = os.open(pasta, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _publicar(origem, destino, copiar, conferir):
    """Põe em destino uma ligação (ou cópia) de origem, conferida com o conteúdo de conferir antes de valer. Nunca há
    momento em que destino falte."""
    tmp = destino.with_name(f".{destino.name}.tmp")
    tmp.unlink(missing_ok=True)                  # sobra de uma interrupção pode ser ligação: nunca escrever nela
    try:
        copiar(origem, tmp)
        if copiar is shutil.copy2:               # ligação não tem conteúdo novo a gravar
            with tmp.open("rb") as f:
                os.fsync(f.fileno())
        filecmp.clear_cache()
        if not filecmp.cmp(tmp, conferir, shallow=False):
            raise OSError("a cópia saiu diferente; a imagem ficou onde estava")
        os.replace(tmp, destino)
    finally:
        tmp.unlink(missing_ok=True)


def _pasta_do_cartao():
    """caixa_antiga/ (atalho para o cartão), ou None: sem cartão, ou apontando para dentro do próprio robô."""
    try:
        real = (BASE / "caixa_antiga").resolve(strict=True)
    except OSError:
        return None
    return real if real.name == "caixa_antiga" and real.is_dir() and not real.is_relative_to(BASE.resolve()) else None


def guardar_imagens(simular=False, agora=None):
    """25/12/2026 (dono): tira do disco principal as imagens das coletas já superadas (ver o topo do arquivo). A coleta
    apontada pelo estado e as dos últimos IMAGENS_DIAS nunca são tocadas. Devolve o mesmo que limpar()."""
    agora = agora or datetime.now()
    limite = (agora - timedelta(days=IMAGENS_DIAS)).strftime("%Y-%m-%d")
    corte = (agora - timedelta(days=LIMPEZA_COPIAS_DIAS)).strftime("%Y-%m-%d")
    fim = time.monotonic() + IMAGENS_LIMITE_S
    cartao = _pasta_do_cartao()
    res = {"categorias": {}, "bytes": 0, "erros": []}

    def somar(cat, n):
        c = res["categorias"].setdefault(cat, [0, 0])
        c[0] += 1
        c[1] += n
        res["bytes"] += n

    for r in _raizes() if cartao else ():
        for dia in (cartao / (r.name if r != BASE else "GEREST")).glob("????-??-??"):
            if dia.name < corte:
                try:
                    n = tamanho(dia)
                    if not simular:
                        shutil.rmtree(dia)
                    somar("imagens antigas do cartão", n)
                except OSError as e:
                    res["erros"].append(f"{dia.name}: {e}")
    for r in _raizes():
        vigentes, protegidos = _coletas_vigentes(r)
        mantidas, guardadas = {}, {}             # (processo, imagem) -> cópias diferentes entre si, no disco e no cartão
        publicados = set()                       # processos com coleta mais nova publicada
        for dia in sorted((r / "caixa").glob("????-??-??"), reverse=True):
            if not dia.is_dir() or dia.is_symlink():
                continue
            for proc in dia.iterdir():
                docs = proc / "documentos"
                if proc.is_symlink() or not proc.name[:1].isdigit() or docs.is_symlink() or not docs.is_dir():
                    continue
                publicada = (proc / "dados.json").is_file()
                superada = (dia.name < limite and proc.name in publicados and proc.resolve() not in vigentes
                            and (re.sub(r"\D", "", proc.name) or proc.name) not in protegidos)
                for img in docs.glob("*.png"):
                    try:
                        if time.monotonic() >= fim:
                            return res
                        st = img.lstat()
                        if img.is_symlink():
                            continue
                        iguais = mantidas.setdefault((proc.name, img.name), [])
                        if any(o.stat().st_ino == st.st_ino for o in iguais):
                            continue
                        livre = st.st_size if st.st_nlink == 1 else 0
                        if superada and (igual := _igual(img, iguais)):
                            if not simular:
                                _publicar(igual, img, os.link, img)
                            somar("imagens repetidas de coletas antigas", livre)
                            continue
                        if superada and cartao and shutil.disk_usage(cartao).free > CARTAO_LIVRE_MIN:
                            if not simular:
                                destino = cartao / (r.name if r != BASE else "GEREST") / img.relative_to(r / "caixa")
                                destino.parent.mkdir(parents=True, exist_ok=True)
                                if destino.exists() and not _igual(img, [destino]):
                                    raise OSError("já há outra versão no cartão; as duas ficam")
                                no_cartao = guardadas.setdefault((proc.name, img.name), [])
                                if igual := _igual(img, no_cartao):
                                    _publicar(igual, destino, os.link, img)
                                else:
                                    _publicar(img, destino, shutil.copy2, img)
                                    no_cartao.append(destino)
                                for p in (destino.parent, *destino.parent.parents):    # pastas recém-criadas também
                                    _sincronizar(p)
                                    if p == cartao:
                                        break
                                img.unlink()
                            somar("imagens de coletas antigas passadas para o cartão", livre)
                            continue
                        if publicada:
                            iguais.append(img)
                    except OSError as e:
                        res["erros"].append(f"{img.name}: {e}")
                if publicada:
                    publicados.add(proc.name)
    return res


def limpar(simular=False):
    """Apaga (ou só conta, com simular). Devolve {"categorias": {cat: [qtd, bytes]}, "bytes": total, "erros": [...]}."""
    res = {"categorias": {}, "bytes": 0, "erros": []}
    vistos = {}
    for cat, p in candidatos_limpeza():
        try:
            n = tamanho(p, vistos if p.name in COPIAS_PESADAS else None)
            if not simular:
                shutil.rmtree(p) if p.is_dir() else p.unlink()
            c = res["categorias"].setdefault(cat, [0, 0])
            c[0] += 1
            c[1] += n
            res["bytes"] += n
        except Exception as e:
            res["erros"].append(f"{p.name}: {e}")
    imagens = guardar_imagens(simular)
    res["categorias"].update(imagens["categorias"])
    res["bytes"] += imagens["bytes"]
    res["erros"] += imagens["erros"]
    if not simular:      # 2026-12-06.8 (dono): um evento por categoria, com a medição que esta manutenção já faz
        for cat, (qtd, n) in res["categorias"].items():
            registrar_evento_limpeza(cat.capitalize(), n, qtd, logs=BASE / "logs")
    return res


# ------------------------------------------------------------ 🩺 diagnóstico
def eventos_desde(desde):
    ini = desde.isoformat(timespec="seconds")
    try:
        with open(EVENTOS, encoding="utf-8") as f:
            for linha in f:
                if linha[7:26] < ini:                 # {"t": "AAAA-MM-DDTHH:MM:SS", …
                    continue
                try:
                    yield json.loads(linha)
                except ValueError:
                    continue
    except FileNotFoundError:
        return


def falhas_da_noite(desde):
    """Falhas reais (limite do plano, parada pedida e reserva da manhã não contam)."""
    claude, etapas, erros = 0, [], 0
    benigno = re.compile(r"limite|cota|não chamado|parad|reserv|fim do horário", re.I)
    for ev in eventos_desde(desde):
        tipo = ev.get("tipo")
        if tipo == "claude" and ev.get("codigo") not in (0, None) and not ev.get("limite"):
            claude += 1
        elif tipo == "rotina" and ev.get("ok") is False and not benigno.search(str(ev.get("erro", ""))):
            etapas.append(f"{ev.get('etapa', '?')} {ev.get('processo', '')}".strip())
        elif tipo == "erro":
            erros += 1
    return claude, etapas, erros


def estado_ilegivel():
    ruins = []
    for arq in [a for e in [BASE / "estado", *(BASE / "unidades").glob("*/estado")]
                                      for a in e.glob("*.json")]:
        # 2026-12-22 (auditoria): arquivo JSON de estado com zero bytes também é ilegível.
        if ler_json(arq, None) is None:
            ruins.append(arq.name)
    return ruins


def sem_leitura():
    """27/12/2026: processos da caixa cuja última leitura no SEI falhou; sem este aviso, passavam noites sem ninguém notar."""
    falhos = []
    for unidade, pasta in [(sei_unidades.PADRAO, BASE / "estado"),
                           *((p.parent.name, p) for p in sorted((BASE / "unidades").glob("*/estado")))]:
        for arq in sorted(pasta.glob("[0-9]*.json")):
            e = ler_json(arq, None)
            if isinstance(e, dict) and e.get("em_caixa") and e.get("sem_coleta") == "erro na coleta":
                falhos.append(f"{e.get('numero') or arq.stem} ({unidade})")
    return falhos


def raspberry():
    """(temperatura °C ou None, texto da limitação ou "", memória disponível em fração, total em bytes)."""
    temp, limite = None, ""
    try:
        t = subprocess.run(["vcgencmd", "measure_temp"], capture_output=True, text=True, timeout=10).stdout
        temp = float(re.search(r"([\d.]+)", t)[1])
        th = int(subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True,
                                timeout=10).stdout.split("=")[1], 16)
        agora = [n for bit, n in ((0, "subtensão"), (1, "frequência limitada"), (2, "limitação"), (3, "temperatura"))
                 if th & (1 << bit)]
        antes = [n for bit, n in ((16, "subtensão"), (18, "limitação"), (19, "temperatura")) if th & (1 << bit)]
        if agora:
            limite = "agora: " + ", ".join(agora)
        elif antes:
            limite = "desde o último boot: " + ", ".join(antes)
    except Exception:
        pass
    mem = {}
    try:
        for l in Path("/proc/meminfo").read_text().splitlines():
            k, v = l.split(":", 1)
            mem[k] = int(v.split()[0]) * 1024
    except Exception:
        pass
    total = mem.get("MemTotal", 0)
    return temp, limite, (mem.get("MemAvailable", 0) / total if total else 1.0), total


def diagnosticar(sessao_codigo=None, sessao_texto="", desde=None, claude_ok=None):
    """[(ok, texto)]: ok True ✅, False ⚠️. sessao_codigo/claude_ok vêm do robô (ele sabe conferir)."""
    agora = datetime.now()
    desde = desde or agora - timedelta(hours=12)
    itens = []
    ant = ler_json(ARQ_ESTADO, {}) or {}

    # Disco e crescimento da pasta
    du = shutil.disk_usage(str(BASE))
    pasta = tamanho(BASE)
    cresc = ""
    if ant.get("tamanho") and ant.get("em"):
        delta = pasta - ant["tamanho"]
        dias = max((agora - datetime.fromisoformat(ant["em"])).total_seconds() / 86400, 0.1)
        cresc = f" ({'+' if delta >= 0 else '−'}{tam(abs(delta))} desde a última noite)"
        if delta > 0:
            dura = du.free / (delta / dias) / 365
            if dura < 1:
                cresc += f"; nesse ritmo o disco enche em {dura * 12:.0f} meses"
    livre_ok = du.free / 1024 ** 3 >= DISCO_LIVRE_MIN_GB
    itens.append((livre_ok, f"Disco: {tam(du.free)} livres ({du.used / du.total:.0%} usado) · o Já SEI! ocupa {tam(pasta)}{cresc}"))

    temp, limite, mem_livre, mem_total = raspberry()
    partes = []
    if temp is not None:
        partes.append(f"{temp:.0f} °C")
    partes.append(f"memória {mem_livre:.0%} livre de {tam(mem_total)}")
    if limite:
        partes.append(f"limitação de energia/temperatura ({limite})")
    itens.append(((temp is None or temp < TEMPERATURA_MAX) and not limite.startswith("agora") and mem_livre >= MEMORIA_LIVRE_MIN,
                  "Raspberry: " + " · ".join(partes)))

    if sessao_codigo is not None:
        itens.append((sessao_codigo == 0, "Navegador e login no SEI: " + (sessao_texto or ("ativos" if sessao_codigo == 0 else f"código {sessao_codigo}"))))

    conta = ler_json(BASE / "estado" / "_conta_claude.json", {}) or {}
    if claude_ok is not None:
        itens.append((claude_ok, "Claude Code: " + ("encontrado" if claude_ok else "NÃO encontrado")
                      + (f" · conta {conta.get('email')} ({conta.get('plano', '?')})" if conta.get("email") else "")))

    claude, etapas, erros = falhas_da_noite(desde)
    if claude or etapas or erros:
        partes = []
        if claude:
            partes.append(f"{claude} {'chamada' if claude == 1 else 'chamadas'} do Claude com erro")
        if etapas:
            partes.append(f"{len(etapas)} {'etapa' if len(etapas) == 1 else 'etapas'} com falha ({h(', '.join(etapas[:3]))}{'…' if len(etapas) > 3 else ''})")
        if erros:
            partes.append(f"{erros} {'erro registrado' if erros == 1 else 'erros registrados'}")
        itens.append((False, "Falhas na noite: " + "; ".join(partes) + ". Detalhes no registro para estudo: /log"))
    else:
        itens.append((True, "Nenhuma falha na noite (limite de uso do Claude não conta como falha)"))

    ruins = estado_ilegivel()
    itens.append((not ruins, "Arquivos de estado: " + ("todos legíveis" if not ruins else
                                                        f"{len(ruins)} {'ilegível' if len(ruins) == 1 else 'ilegíveis'}: {h(', '.join(ruins[:4]))}")))

    if falhos := sem_leitura():
        itens.append((False, f"{len(falhos)} {'processo' if len(falhos) == 1 else 'processos'} da caixa sem leitura dos andamentos, "
                             f"por erro ao abrir no SEI: {h(', '.join(falhos[:10]))}{'…' if len(falhos) > 10 else ''}"))

    try:
        v = json.loads((BASE / "logs" / "varreduras.jsonl").read_text(encoding="utf-8").strip().splitlines()[-1])
        fim = datetime.fromisoformat(v["fim"])
        vistos = v.get("aberto", 0) + v.get("reaproveitado", 0) + v.get("nao_visualizado", 0)
        recente = (agora - fim) < timedelta(hours=36)
        itens.append((recente, f"Última varredura: {fim:%d/%m %H:%M}, {vistos} processos em {v.get('total_min', 0):.0f} min"
                      + ("" if recente else " — há mais de 36 h")))
    except Exception:
        itens.append((False, "Última varredura: sem registro em logs/varreduras.jsonl"))

    try:
        _atualizar_estado(em=agora.isoformat(timespec="minutes"), tamanho=pasta, livre=du.free)
    except Exception:
        pass
    return itens


def texto(itens, limpeza):
    """Bloco HTML para o resumo da rotina: só os ⚠️ por extenso quando há problema; tudo bem, uma linha a mais."""
    alertas = [t for ok, t in itens if not ok]
    linhas = ["🔎 <b>Autodiagnóstico</b>", ""]
    if alertas:
        linhas += [f"⚠️ {t}" for t in alertas]
        linhas += [f"✅ {t}" for ok, t in itens if ok]
    else:
        linhas += ["✅ Tudo em ordem", ""]
        linhas += [f"• {t}" for _, t in itens]
    if limpeza is not None:
        linhas += ["", "✖️ <b>Limpeza</b>", ""]
        if limpeza["bytes"] or limpeza["categorias"]:
            linhas.append(f"🧹 {tam(limpeza['bytes'])} liberados")
            for c, (n, _) in limpeza["categorias"].items():
                linhas.append(f"• {h(c)}: {n}")
        else:
            linhas.append("✅ Nada a apagar hoje")
        if limpeza["erros"]:
            linhas.append(f"⚠️ {len(limpeza['erros'])} {'item não apagado' if len(limpeza['erros']) == 1 else 'itens não apagados'}:")
            for err in limpeza["erros"][:2]:
                linhas.append(f"• {h(err)}")
            if len(limpeza["erros"]) > 2:
                linhas.append(f"… e mais {len(limpeza['erros']) - 2}")
    return "\n".join(linhas)


def _atualizar_estado(**campos):
    with ARQ_ESTADO.with_suffix(".lock").open("a") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        d = ler_json(ARQ_ESTADO, {}) or {}
        d.update(campos)
        gravar_atomico(ARQ_ESTADO, json.dumps(d, ensure_ascii=False))


def registrar_limpeza(limpeza):
    try:
        _atualizar_estado(limpeza={"em": datetime.now().isoformat(timespec="minutes"), "bytes": limpeza["bytes"],
                                   "categorias": limpeza["categorias"], "erros": limpeza["erros"][:10]})
    except Exception:
        pass


def main():
    apagar = "--limpar" in sys.argv
    limpeza = limpar(simular=not apagar)
    if apagar:
        registrar_limpeza(limpeza)
    claude = bool(shutil.which("claude") or (Path.home() / ".local/bin/claude").exists())
    print(re.sub(r"<[^>]+>", "", texto(diagnosticar(claude_ok=claude), limpeza)))
    if not apagar:
        print("\n(simulação: nada foi apagado; use --limpar para apagar)")
        for cat, p in candidatos_limpeza():
            print(f"  {cat}: {p.relative_to(BASE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
