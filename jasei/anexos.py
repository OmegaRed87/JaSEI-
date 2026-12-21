"""Regras e comprovantes dos documentos externos, comuns ao Telegram, portal e executor."""
import fcntl
import hashlib
import json
import os
import re
import unicodedata
from datetime import datetime
from pathlib import Path

from sei_arquivo import caminho_atomico


NIVEIS = ("Público", "Restrito", "Sigiloso")
CAMPOS_RESTRITOS = {"requerimento", "identificacao", "terreno", "procuracao", "termo", "area"}
PESSOAL = re.compile(r"\b(?:identifica[cç]ao|identidade|rg|cnh|cpf|procuracao|servidao|"
                      r"propriedade|posse do terreno|matricula do imovel|dados pessoais)\b")


def normalizar(texto):
    texto = unicodedata.normalize("NFD", texto if isinstance(texto, str) else "")
    return " ".join("".join(c for c in texto if not unicodedata.combining(c)).lower().split())


def nivel(texto):
    return next((n for n in NIVEIS if normalizar(n) == normalizar(texto)), "")


def definir_nivel(doc, *, campo="", sugestao="", dica="", anterior=None):
    """Uma decisão do servidor vale para este arquivo. A IA só sugere, nunca libera acesso."""
    if anterior and anterior.get("nivel_manual") and nivel(anterior.get("nivel")):
        doc.update(nivel=anterior["nivel"], nivel_manual=True, motivo_nivel="escolha do servidor")
        return
    if campo == "outros":
        doc.update(nivel="", motivo_nivel="categoria sem nível de acesso definido")
        return
    if campo:
        restrito = campo in CAMPOS_RESTRITOS
        doc.update(nivel="Restrito" if restrito else "Público",
                   motivo_nivel="dados pessoais do requerente" if restrito else "categoria do portal")
        return
    texto = " ".join(str(doc.get(k, "")) for k in ("tipo_sei", "arquivo", "nome_arvore", "observacao"))
    pessoal = PESSOAL.search(normalizar(f"{texto} {dica}").replace("_", " "))
    indicado = nivel(sugestao)
    if pessoal and (not sugestao or indicado == "Restrito"):
        doc.update(nivel="Restrito", motivo_nivel="indício de dados pessoais")
    elif pessoal:
        doc.update(nivel="", motivo_nivel="indício de dados pessoais e classificação divergente")
    else:
        doc.update(nivel="", motivo_nivel=f"a IA sugere {indicado}" if indicado else "escolha do servidor necessária")


def resumo_arquivo(caminho):
    arquivo = Path(caminho)
    if arquivo.is_symlink() or not arquivo.is_file():
        raise ValueError(f"Confira o arquivo {arquivo.name}.")
    with arquivo.open("rb") as entrada:
        return hashlib.file_digest(entrada, "sha256").hexdigest()


def conferir_arquivo(doc):
    if not doc.get("caminho") or Path(doc["caminho"]).name != doc["arquivo"]:
        raise ValueError("O arquivo não corresponde ao pedido.")
    if resumo_arquivo(doc["caminho"]) != doc.get("sha256"):
        raise ValueError(f"O conteúdo de {doc['arquivo']} mudou. Refaça a classificação.")


def versao(dados):
    return hashlib.sha256(json.dumps(dados, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def versao_pedido(novo):
    campos = ("id", "origem", "unidade", "numero", "tipo_processo", "especificacao", "assunto",
              "interessado", "arquivos", "classificacao", "resumo", "faltando", "excluidos",
              "anexados", "anexos_sei", "pendente_sei", "so_conferir")
    return versao({k: novo.get(k) for k in campos})


def versao_envio(novo):
    """Campos que não podem mudar entre a confirmação e o executor, inclusive na retomada."""
    campos = ("id", "origem", "unidade", "numero", "tipo_processo", "especificacao", "assunto",
              "interessado", "classificacao", "so_conferir")
    return versao({k: novo.get(k) for k in campos})


def conferir_envio(novo, unidade):
    if novo.get("unidade") != unidade or novo.get("versao_confirmada") != versao_envio(novo):
        raise ValueError("A unidade ou os dados do envio divergem da prévia confirmada.")
    validar_pedido(novo)


def validar_pedido(novo, *, verificar_arquivos=True, permitir_indefinidos=False):
    if novo.get("pendente_sei"):
        raise ValueError("Há uma gravação sem comprovante. Confira o processo no SEI antes de continuar.")
    docs = novo.get("classificacao")
    if not isinstance(docs, list) or not docs:
        raise ValueError("Faltam documentos classificados.")
    nomes = []
    for d in docs:
        if not isinstance(d, dict) or not isinstance(d.get("arquivo"), str) or not d["arquivo"]:
            raise ValueError("Arquivo sem identificação.")
        nome = d["arquivo"]
        if d.get("nivel") not in NIVEIS and not (permitir_indefinidos and d.get("nivel") == ""):
            raise ValueError(f"Escolha o nível de acesso de {nome}.")
        if not isinstance(d.get("tipo_sei"), str) or not d["tipo_sei"].strip():
            raise ValueError(f"Escolha o tipo de {nome}.")
        if verificar_arquivos:
            conferir_arquivo(d)
        nomes.append(nome)
    if len(nomes) != len(set(nomes)):
        raise ValueError("Há arquivos repetidos na lista.")
    if "arquivos" in novo and [(d["arquivo"], d["caminho"]) for d in docs] != [
            (a["arquivo"], a["caminho"]) for a in novo["arquivos"]]:
        raise ValueError("A lista de anexos mudou. Classifique os arquivos novamente.")
    comprovados(novo)


def comprovados(novo):
    """Os nomes antigos, sozinhos, não comprovam o número nem o conteúdo de uma inclusão."""
    recibos = novo.get("anexos_sei") or {}
    nomes = novo.get("anexados") or []
    if (not isinstance(recibos, dict) or not isinstance(nomes, list) or len(nomes) != len(recibos)
            or not all(isinstance(nome, str) for nome in nomes) or set(nomes) != set(recibos)):
        raise ValueError("A lista de anexos diverge dos comprovantes. Confira no SEI.")
    docs = {d["arquivo"]: d for d in novo.get("classificacao") or []}
    numeros = set()
    for nome, r in recibos.items():
        d = docs.get(nome)
        if (not d or not isinstance(r, dict) or r.get("ok") is not True
                or not isinstance(r.get("numero_sei"), str) or not re.fullmatch(r"\d{6,}", r["numero_sei"])
                or not d.get("sha256") or d["sha256"] != r.get("sha256")
                or not novo.get("numero") or novo["numero"] != r.get("processo")
                or d.get("nivel") != r.get("nivel") or normalizar(d.get("tipo_sei")) != normalizar(r.get("tipo"))
                or r["numero_sei"] in numeros):
            raise ValueError(f"Confira o comprovante de {nome} no SEI.")
        numeros.add(r["numero_sei"])
    return set(recibos)


def gravar_duravel(arq, dados):
    """Antes do clique e depois do recibo, sincroniza tanto os dados quanto a troca do nome."""
    arq = Path(arq)
    with caminho_atomico(arq, modo=0o600) as tmp:
        with tmp.open("w", encoding="utf-8") as destino:
            json.dump(dados, destino, indent=1, ensure_ascii=False)
            destino.flush()
            os.fsync(destino.fileno())
    fd = os.open(arq.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atualizar_recibo(arq, novo, *, doc=None, resultado=None):
    """Uma intenção por pedido. Sem recibo, a retomada exige conferência humana."""
    arq = Path(arq)
    with arq.with_suffix(".lock").open("ab") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        atual = json.loads(arq.read_text(encoding="utf-8"))
        if atual != novo:
            raise ValueError("O pedido mudou durante a operação. Confira no SEI.")
        agora = datetime.now().isoformat(timespec="seconds")
        if not resultado:
            if atual.get("pendente_sei") or (not doc and atual.get("numero")):
                raise ValueError("Já há uma gravação para este pedido. Confira no SEI.")
            tentativa = {"acao": "externo" if doc else "iniciar", "em": agora}
            if doc:
                if doc not in atual["classificacao"] or doc["arquivo"] in comprovados(atual):
                    raise ValueError("Anexo já incluído ou fora da classificação.")
                tentativa.update(arquivo=doc["arquivo"], processo=atual["numero"], sha256=doc["sha256"],
                                 tipo=doc["tipo_sei"], nivel=doc["nivel"])
            atual["pendente_sei"] = tentativa
        else:
            tentativa = atual.pop("pendente_sei")
            recibo = {**tentativa, **resultado, "confirmado_em": agora}
            if doc:
                if tentativa.get("arquivo") != doc["arquivo"]:
                    raise ValueError("O recibo não corresponde ao arquivo.")
                atual.setdefault("anexados", []).append(doc["arquivo"])
                atual.setdefault("anexos_sei", {})[doc["arquivo"]] = recibo
                comprovados(atual)
            else:
                if tentativa["acao"] != "iniciar" or not resultado.get("numero"):
                    raise ValueError("A abertura não tem número confirmado.")
                atual.update(numero=resultado["numero"], recibo_abertura=recibo)
                atual["versao_confirmada"] = versao_envio(atual)
        gravar_duravel(arq, atual)
        novo.update(atual)
        if "pendente_sei" not in atual:
            novo.pop("pendente_sei", None)


def linhas_previa(novo, escapar):
    linhas = []
    for i, d in enumerate(novo.get("classificacao") or [], 1):
        item = "✅ " if d["arquivo"] in (novo.get("anexados") or []) else ""
        nivel_atual = d.get("nivel") or "⚠️ Escolher nível"
        linhas.append(f"{i}. {item}<b>{escapar(d['arquivo'])}</b> · {escapar(d['tipo_sei'])}\n"
                      f"   {escapar(d.get('nome_arvore') or 'Sem complemento')} · "
                      f"{escapar(d.get('data') or 'data de hoje')} · {escapar(d.get('formato') or 'nato')}\n"
                      f"   <b>{escapar(nivel_atual)}</b> · {escapar(d.get('motivo_nivel') or 'confira o nível')}")
        if d.get("observacao"):
            linhas.append("   " + escapar(str(d["observacao"])[:300]))
    if novo.get("faltando"):
        linhas.append("⚠️ <b>Pode estar faltando</b>\n" + "\n".join(f"• {escapar(x)}" for x in novo["faltando"]))
    return linhas
