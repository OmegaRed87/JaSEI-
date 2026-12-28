"""Busca automática no índice do servidor de arquivos (18/12/2026, dono; revisão do Astra no mesmo dia).

Na coleta, tira do processo os números SEI, os contratos, os bairros e as ruas e procura no índice
(normas/servidor_arquivos/<UNIDADE>/pastas.tsv e arquivos.tsv, feito pelo script do dono). Devolve a seção
"ARQUIVOS NO SERVIDOR" do para_analise.txt. O índice só tem nomes e datas: o conteúdo nunca foi lido.

A busca usa _busca.tsv (normalizado) e grep. O _busca.tsv NÃO é refeito na coleta: quando o índice muda, rode
`python sei_servidor.py --montar`. Sem cache válido (assinatura das fontes diferente), a seção fica de fora.
"""
import fcntl
import hashlib
import os
import re
import subprocess
import unicodedata
from pathlib import Path

BASE = Path(__file__).resolve().parent / "normas" / "servidor_arquivos"
MAX_LINHAS = 15
MAX_POR_DOC = 20_000
MAX_TEXTO = 200_000
MAX_LUGARES = 25
MAX_SAIDA = 20_000          # linhas do grep de lugares lidas no máximo (bairro enorme não estoura a memória do Pi)
PRAZO_GREP = 60
FORMATO = "3"               # muda quando o formato do _busca.tsv muda

_ABREV = (("jd", "jardim"), ("res", "residencial"), ("st", "setor"), ("vl", "vila"), ("pq", "parque"),
          ("av", "avenida"), ("cond", "condominio"), ("chac", "chacara"), ("chacaras", "chacara"))
_LOGRADOUROS = ("rua", "avenida", "alameda", "travessa", "rodovia")
_ANCORAS = ("jardim", "residencial", "setor", "vila", "parque", "conjunto", "chacara", "condominio",
            "praca", "corrego", "ribeirao", "loteamento", "bairro") + _LOGRADOUROS
_SO_NOME = ("loteamento", "bairro")       # nas pastas aparece só o nome ("Petrópolis"), sem a palavra
_LIGA = {"de", "do", "da", "dos", "das", "e", "n", "no", "na", "nos", "nas", "com", "a", "o"}
_PONTOS_CARDEAIS = {"sul", "norte", "leste", "oeste", "central", "centro"}
_GENERICOS = {"municipal", "publica", "publico", "area", "lote", "lotes", "quadra", "nesta", "capital", "goiania",
              "sem", "nome", "acima", "abaixo", "citado", "citada", "referido", "referida", "mesmo", "mesma",
              "principal", "trecho", "sentido", "entre", "esquina", "proximo", "local", "regiao", "para", "periodo",
              "que", "por", "pelo", "pela", "sobre", "conforme", "este", "esta", "esse", "essa", "todo", "toda",
              "todos", "obra", "obras", "projeto", "rede", "via", "vias", "altura", "frente", "fundos", "lado",
              "numero", "s", "sn", "dwg", "dxf", "pdf", "doc", "docx", "xls", "xlsx", "jpg", "proj", "rev",
              "prancha", "folha", "memorial", "planta", "processo", "processos", "anexo", "anexos",
              "documento", "documentos"} | _PONTOS_CARDEAIS
# Endereços do rodapé dos documentos da Prefeitura (SEINFRA e Paço): ignorados nos documentos, não na especificação.
_RODAPE = {"vila santa helena", "park lozandes", "parque lozandes", "rua 21 n 410", "avenida do cerrado"}
RE_SEI = re.compile(r"\b\d{2}\.\d{1,2}\.\d{9}-\d\b")
# Processo físico (8 dígitos, com ou sem pontos), só quando o texto o chama de processo; data AAAAMMDD não conta.
RE_FISICO = re.compile(r"\b(?:processos?|proc\.?|autos)\s*(?:administrativos?|f[íi]sicos?|antigos?|n[º°o.]*|:|\s)*"
                       r"(?!20[012]\d[01]\d[0-3]\d)([2-9]\.?\d{3}\.?\d{3}-?\d)(?![\d/]|[.\-]\d)", re.I)
RE_CONTRATO = re.compile(r"contrato\s*(?:n[ºo°.]*\s*)?(\d{1,4})\s*/\s*(\d{4})", re.I)
RE_EH_CONTRATO = re.compile(r"\b(?:contrato|contratos|ct|cto|contr)\b")
RE_NUMERO_CONTRATO = re.compile(r"\b(?:contrato|contratos|ct|cto|contr) (?:n[o]? )?\d{1,4} \d{4}\b")
CAB_PASTAS = ["unidade", "caminho", "caminho_relativo", "nivel", "nome", "arquivos_diretos", "arquivos_total",
              "subpastas", "tamanho_total", "extensoes", "modificado_mais_recente", "modificado_mais_antigo",
              "processos_sei", "contratos", "anos", "marcas", "restrito", "erro"]
CAB_ARQUIVOS = ["unidade", "pasta", "nome", "extensao", "tamanho", "modificado", "processos_sei", "contratos", "revisao"]


def normalizar(texto):
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", " ", t)
    for curto, longo in _ABREV:
        t = re.sub(rf"\b{curto}\b", longo, t)
    return " ".join(t.split())


def _fontes():
    return sorted(BASE.glob("*/pastas.tsv")) + sorted(BASE.glob("*/arquivos.tsv"))


def assinatura():
    h = hashlib.sha256(FORMATO.encode())
    for f in _fontes():
        st = f.stat()
        h.update(f"{f.relative_to(BASE)}|{st.st_size}|{st.st_mtime_ns}|{st.st_ino}\n".encode())
    return h.hexdigest()


def _chave(caminho):
    return caminho.rstrip("\\").casefold() + "\\"


def _pastas_no_log(pasta):
    """Nº de pastas que o log.txt do indexador diz ter gravado (só quando o log tem 'Fim:'); senão None."""
    try:
        texto = (pasta / "log.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = re.search(r"^Pastas:\s*(\d+)\s*$", texto, re.M)
    return int(m.group(1)) if m and re.search(r"^Fim:", texto, re.M) else None


def montar():
    """Refaz _busca.tsv (um escritor por vez). Devolve o caminho. Rode depois de cada reindexação do servidor."""
    busca, trava = BASE / "_busca.tsv", BASE / "_busca.lock"
    with open(trava, "w") as t:
        fcntl.flock(t, fcntl.LOCK_EX)
        sig = assinatura()
        tmp = busca.with_name(f"_busca.{os.getpid()}.tmp")
        try:
            # 1ª volta: raízes restritas. Unidade só entra com pastas.tsv no esquema esperado, não vazio e sem linha
            # ruim: sem ele não se sabe o que é restrito, e os arquivos dela também ficam de fora.
            restritas, validas = [], set()
            for f in sorted(BASE.glob("*/pastas.tsv")):
                with open(f, encoding="utf-8", errors="replace") as entrada:
                    if entrada.readline().rstrip("\n").split("\t") != CAB_PASTAS:
                        continue
                    ok, linhas = True, 0
                    for linha in entrada:
                        c = linha.rstrip("\n").split("\t")
                        linhas += 1
                        if len(c) != len(CAB_PASTAS):
                            ok = False
                            break
                        if c[16].strip():
                            restritas.append(_chave(c[1]))
                if ok and linhas and linhas == _pastas_no_log(f.parent):
                    validas.add(f.parent.name)      # o log confirma que o pastas.tsv não foi cortado
            restritas = tuple(restritas)
            with open(tmp, "w", encoding="utf-8") as saida:
                saida.write(f"#assinatura\t{sig}\n")
                for f in _fontes():
                    if f.parent.name not in validas:
                        continue
                    eh_pasta = f.name == "pastas.tsv"
                    cab = CAB_PASTAS if eh_pasta else CAB_ARQUIVOS
                    with open(f, encoding="utf-8", errors="replace") as entrada:
                        if entrada.readline().rstrip("\n").split("\t") != cab:
                            continue
                        for linha in entrada:
                            c = linha.rstrip("\n").split("\t")
                            if len(c) != len(cab):
                                continue
                            if eh_pasta:
                                caminho, rel, modificado, qtd = c[1], c[2], c[10], c[6]
                            else:
                                if not (c[6] or c[7]):
                                    continue      # arquivo solto só entra quando o nome traz processo ou contrato
                                caminho = c[1] + "\\" + c[2]
                                rel, modificado, qtd = caminho.split("\\", 4)[-1], c[5], ""
                            if _chave(caminho).startswith(restritas):
                                continue          # pasta restrita e tudo o que está dentro dela
                            norm = " | ".join(normalizar(x) for x in rel.split("\\"))   # " | " separa as pastas
                            saida.write(f" {norm} \t{c[0]}\t{caminho}\t{modificado}\t{qtd}\n")
            tmp.replace(busca)
        finally:
            tmp.unlink(missing_ok=True)
    return busca


def arquivo_busca():
    """_busca.tsv se ele corresponde às fontes atuais; senão None (a coleta segue sem a seção).
    shortcut: a assinatura é de metadados (tamanho, data, inode), não do conteúdo, e o índice pode mudar durante uma
    consulta; basta porque o índice só muda quando o dono reindexa e roda --montar. Se ele passar a se atualizar
    sozinho, usar uma geração publicada pelo indexador."""
    busca = BASE / "_busca.tsv"
    try:
        with open(busca, encoding="utf-8") as f:
            primeira = f.readline().rstrip("\n").split("\t")
        if _fontes() and primeira == ["#assinatura", assinatura()]:
            return busca
    except OSError:
        pass
    return None


def _lugares(texto, ignorar=(), uma_palavra=False):
    achados = []
    # o ponto de abreviação ("Av. T-63", "Jd. Petrópolis") não corta a frase
    texto = re.sub(r"\b(av|jd|res|st|vl|pq|cond|chac|dr|prof|r|n|q|qd|lt)\.\s*", r"\1 ", texto, flags=re.I)
    for trecho in re.split(r"[.,;:\n!?()]+", texto):      # rua e bairro podem estar separados por vírgula
        norm = normalizar(trecho)
        for m in re.finditer(rf"(?=\b({'|'.join(_ANCORAS)}) ((?:[a-z0-9]+ ){{0,3}}[a-z0-9]+))", norm):
            palavras, ancora = m.group(2).split(), m.group(1)
            # Não unir "Rua Central" e "Jardim América" num único nome de logradouro.
            if ancora in _LOGRADOUROS:
                corte = next((i for i, p in enumerate(palavras) if i and p in _ANCORAS), len(palavras))
                palavras = palavras[:corte]
            candidatos = [" ".join(palavras[:k] if ancora in _SO_NOME else [ancora] + palavras[:k])
                          for k in range(1, len(palavras) + 1)]
            if any(c in ignorar for c in candidatos):
                continue
            for k in range(len(palavras), 0, -1):
                nome = palavras[:k]
                if nome[-1] in _LIGA:
                    continue
                if ancora in _LOGRADOUROS and k == 2 and re.fullmatch(r"[a-z]{1,3} \d{1,4}", " ".join(nome)):
                    pass                                   # "avenida t 63", "rua c 120": letra + número vale
                elif ancora == "setor" and k == 1 and nome[0] in _PONTOS_CARDEAIS:
                    pass                                   # "setor sul", "setor central"
                elif (nome[-1] in _GENERICOS or nome[0] in _GENERICOS
                      or not any(len(p) >= 3 and not p.isdigit() and p not in _GENERICOS and p not in _LIGA
                                 and p not in _ANCORAS for p in nome)):
                    continue
                if ancora in _SO_NOME and k == 1 and not uma_palavra:
                    continue                               # "bairro X" de uma palavra só vale na especificação
                achados.append(" ".join(nome if ancora in _SO_NOME else [ancora] + nome))
    return achados


def termos(reg, texto):
    """Rótulo → padrões normalizados (com espaços nas pontas, para casar palavra inteira)."""
    especificacao = str(reg.get("especificacao") or "")
    bruto = especificacao + "\n" + str(texto or "")[:MAX_TEXTO]
    achados = {}
    numeros = [reg.get("numero") or ""] + RE_SEI.findall(bruto)
    for numero in dict.fromkeys(n for n in numeros if n):
        base = numero.rsplit("-", 1)[0]
        achados[f"processo {numero}"] = (f" {normalizar(base)} ", f" {re.sub(r'[^0-9]', '', base)} ",
                                         f" {re.sub(r'[^0-9]', '', numero)} ")
        if len(achados) >= 15:
            break
    for numero in list(dict.fromkeys(re.sub(r"\D", "", n) for n in RE_FISICO.findall(bruto)))[:5]:
        achados[f"processo físico {numero}"] = (f" {numero} ", f" {numero[:7]} {numero[7]} ",
                                                f" {numero[0]} {numero[1:4]} {numero[4:7]} {numero[7]} ")
    for num, ano in list(dict.fromkeys(RE_CONTRATO.findall(bruto)))[:5]:
        n = num.lstrip("0") or "0"
        achados[f"contrato {num}/{ano}"] = tuple(dict.fromkeys(f" {x} {ano} " for x in (n, n.zfill(2), n.zfill(3))))
    lugares = _lugares(especificacao, uma_palavra=True) + _lugares(str(texto or "")[:MAX_TEXTO], ignorar=_RODAPE)
    for lugar in list(dict.fromkeys(lugares))[:MAX_LUGARES]:
        achados.setdefault(lugar, (f" {lugar} ",))
    return achados


def _grep(busca, padroes, limite=None):
    """Linhas que casam (até `limite`). Falha do grep (código fora de 0 e 1, sinal ou prazo) vira exceção:
    não é o mesmo que 'nada achado'."""
    import threading
    if not padroes:
        return []
    with subprocess.Popen(["grep", "-F", "-f", "-", str(busca)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, encoding="utf-8", errors="replace") as proc:
        estourou = threading.Event()

        def matar():
            estourou.set()
            proc.kill()
        relogio = threading.Timer(PRAZO_GREP, matar)
        relogio.start()
        try:
            proc.stdin.write("\n".join(padroes) + "\n")
            proc.stdin.close()
            linhas, cortou = [], False
            for linha in proc.stdout:
                if not linha.startswith("#"):
                    linhas.append(linha.rstrip("\n"))
                if limite and len(linhas) >= limite:
                    cortou = True
                    proc.kill()
                    break
            erro = proc.stderr.read()
            codigo = proc.wait()
        finally:
            relogio.cancel()
    if estourou.is_set():
        raise TimeoutError(f"grep passou de {PRAZO_GREP} s")
    if codigo not in (0, 1) and not cortou:
        raise RuntimeError(f"grep {codigo}: {erro[:200]}")
    return linhas


def _casa(rotulo, padroes, norm):
    if not any(p in norm for p in padroes):
        return False
    if not rotulo.startswith("contrato"):
        return True
    # contrato: o número e a marca de contrato ("contrato", "CT") no mesmo nome de pasta ou arquivo
    return any(p in f" {parte} " and RE_EH_CONTRATO.search(parte) for parte in norm.split("|") for p in padroes)


def _independentes(termos_casados):
    """Conte uma vez o mesmo lugar descrito por termos encaixados, sempre por palavras inteiras."""
    exatos, lugares = set(), []
    for termo in sorted(set(termos_casados), key=lambda t: (-len(t), t)):
        if termo.startswith(("processo ", "contrato ")):
            exatos.add(termo)
        elif not any(f" {termo} " in f" {outro} " for outro in lugares):
            lugares.append(termo)
    return frozenset(exatos.union(lugares))


def relevante(termos_casados):
    """Pista que vai para o cartão (18/12/2026, dono: "apenas se a informação for relevante ao processo"): a pasta traz
    o número deste processo ou de um processo citado, o contrato, ou combina dois lugares (bairro + rua)."""
    return (any(t.startswith(("processo ", "contrato ")) for t in termos_casados)
            or len(_independentes(termos_casados)) >= 2)


def gravar_relevantes(pasta, topo):
    """servidor_arquivos.json na pasta do processo, com as pistas relevantes (lido pelo cartão); sem elas, apaga."""
    import json
    arq = Path(pasta) / "servidor_arquivos.json"
    itens = [{"unidade": u, "caminho": c, "modificado": m, "arquivos": q, "termos": sorted(t)}
             for c, u, m, q, t in topo if relevante(t)][:MAX_LINHAS]
    if not itens:
        arq.unlink(missing_ok=True)
        return
    tmp = arq.with_name(f".servidor_arquivos.{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"itens": itens}, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(arq)


def secao(reg, texto, busca=None, pasta=None):
    """Seção do para_analise.txt. Com `pasta`, grava também servidor_arquivos.json (ou o apaga se não há pista)."""
    busca = busca or arquivo_busca()
    if not busca:
        if pasta:
            (Path(pasta) / "servidor_arquivos.json").unlink(missing_ok=True)
        return ""
    procurar = termos(reg, texto)
    linhas = []
    exatos = [p for r, ps in procurar.items() if r.startswith(("processo", "contrato")) for p in ps]
    lugares = [p for r, ps in procurar.items() if not r.startswith(("processo", "contrato")) for p in ps]
    # processo e contrato numa passada própria: o teto dos lugares nunca esconde o número exato
    proprio = f"processo {reg.get('numero')}" if reg.get("numero") else ""
    brutas = []
    # o número do próprio processo vem antes e sem teto (casa poucas linhas); os outros exatos e os lugares têm teto.
    # Falha numa passada não apaga o que a anterior achou.
    for padroes, limite in ((procurar.get(proprio, ()), None),
                            ([p for p in exatos if p not in procurar.get(proprio, ())], MAX_SAIDA),
                            (lugares, MAX_SAIDA)):
        try:
            brutas += _grep(busca, list(dict.fromkeys(padroes)), limite)
        except (OSError, RuntimeError, subprocess.SubprocessError) as erro:
            print(f"      índice do servidor: {type(erro).__name__}: {erro}"[:200], flush=True)
    for linha in dict.fromkeys(brutas):
        c = linha.split("\t")
        if len(c) >= 5:
            linhas.append((c[0], c[1], c[2], c[3], c[4]))
    presentes = {r for r, ps in procurar.items() if any(_casa(r, ps, l[0]) for l in linhas)}
    # Lugar: fica só o mais longo que existe no índice (descarta "jardim" quando há "jardim petropolis").
    usados = {r: ps for r, ps in procurar.items() if r in presentes
              and (r.startswith(("processo", "contrato")) or not any(o != r and o.startswith(r + " ") for o in presentes))}
    if not usados:
        if pasta:
            gravar_relevantes(pasta, [])
        return ""
    itens = []
    tem_contrato = any(r.startswith("contrato ") for r in procurar)
    for norm, unidade, caminho, modificado, qtd in linhas:
        casou = _independentes(r for r, ps in usados.items() if _casa(r, ps, norm))
        if (tem_contrato and RE_NUMERO_CONTRATO.search(norm)
                and not any(r.startswith(("processo ", "contrato ")) for r in casou)):
            continue  # mesmo endereço, mas a pasta identifica expressamente outro contrato
        if casou:
            itens.append((caminho, unidade, modificado, qtd, casou))
    itens.sort(key=lambda x: x[0])
    aceitos, topo, contagem = {}, [], {r: 0 for r in usados}
    for item in itens:      # fica a pasta mais alta de cada achado: subpastas com os mesmos termos não repetem
        partes = item[0].split("\\")
        if any(aceitos.get("\\".join(partes[:k]), frozenset()) >= item[4] for k in range(3, len(partes))):
            continue
        aceitos[item[0]] = item[4]
        topo.append(item)
        for r in item[4]:
            contagem[r] += 1
    topo.sort(key=lambda x: (proprio in x[4], any(r.startswith(("processo", "contrato")) for r in x[4]),
                             len(x[4]), x[2]),
              reverse=True)
    if pasta:
        gravar_relevantes(pasta, topo)
    if not topo:
        return ""
    mais = " ou mais" if len(linhas) >= MAX_SAIDA else ""
    saida = ["##### ARQUIVOS NO SERVIDOR (índice do servidor de arquivos, só nomes e datas: o conteúdo não foi lido)",
             "Pistas automáticas pelo nome das pastas. Confira antes de usar e siga .claude/regras/servidor_arquivos.md.",
             "Termos achados: " + "; ".join(f"{r} ({n} pasta{'s' if n != 1 else ''}{mais})"
                                             for r, n in sorted(contagem.items(), key=lambda x: -x[1]) if n)]
    for caminho, unidade, modificado, qtd, casou in topo[:MAX_LINHAS]:
        extra = f"; {qtd} arquivos" if qtd else ""
        saida.append(f"- [{unidade}] {caminho} (modificado em {modificado}{extra}) — {', '.join(sorted(casou))}")
    if len(topo) > MAX_LINHAS:
        saida.append(f"(mais {len(topo) - MAX_LINHAS} pastas; para estreitar, grep em normas/servidor_arquivos)")
    return "\n".join(saida)


def texto_dos_arquivos(caminhos):
    """Texto dos documentos para a busca: arquivos menores (despacho, ofício: o pedido) primeiro, até MAX_POR_DOC de
    cada um e MAX_TEXTO no total, lendo de cada arquivo só o que cabe (não carrega os autos inteiros)."""
    existentes = []
    for c in caminhos:
        try:
            existentes.append((Path(c).stat().st_size, Path(c)))
        except OSError:
            pass
    partes, resta = [], MAX_TEXTO
    for _, arq in sorted(existentes, key=lambda x: x[0]):
        if resta <= 0:
            break
        try:
            with open(arq, encoding="utf-8", errors="ignore") as f:
                pedaco = f.read(min(MAX_POR_DOC, resta))
        except OSError:
            continue
        partes.append(pedaco)
        resta -= len(pedaco) + 1
    return "\n".join(partes)


if __name__ == "__main__":
    import json
    import sys
    if sys.argv[1:] == ["--montar"]:
        print(montar())
        sys.exit()
    pasta = Path(sys.argv[1])
    reg = json.loads((pasta / "dados.json").read_text(encoding="utf-8"))
    texto = texto_dos_arquivos((pasta / "documentos").glob("*.txt"))
    print(secao(reg, texto) or "(nada no índice)")
