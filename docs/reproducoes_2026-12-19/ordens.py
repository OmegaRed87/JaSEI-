"""Mudanças de número SEI na mesma posição em coletas de 19/11 a 18/12.

Compara datas seguidas disponíveis para o mesmo processo na mesma unidade.
Verifica os dois cartões das posições divergentes em cópias de dados locais.
Não usa o SEI nem pesquisa as ações de uma pessoa. Imprime somente totais.
"""
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from unittest.mock import patch


def comparar_unidade(raiz, resumo, numero_sei):
    contagem = Counter()
    anteriores = {}
    comuns, mudaram, aptos = set(), set(), set()

    def cartao(pasta, dados, posicao):
        # O estado atual de saída não pode substituir o estado daquela data.
        with patch.object(resumo, "carregar", return_value=(pasta, dados, {}, "")):
            return resumo.documento_cartao(dados["numero"], posicao) or {}

    for dia in sorted((raiz / "caixa").glob("????-??-??")):
        if not "2026-11-19" <= dia.name <= "2026-12-18" or dia.is_symlink():
            continue
        data = date.fromisoformat(dia.name)
        for arquivo in dia.glob("*/dados.json"):
            if arquivo.is_symlink() or arquivo.parent.is_symlink() or not arquivo.is_file():
                continue
            try:
                atual = json.loads(arquivo.read_bytes())
            except (OSError, ValueError):
                contagem["ilegivel"] += 1
                continue
            if not isinstance(atual, dict) or not atual.get("numero") or not isinstance(atual.get("documentos"), list):
                continue
            numero = resumo.so_digitos(atual["numero"])
            posicoes = {}
            for doc in atual["documentos"]:
                if not isinstance(doc, dict) or not doc.get("ordem"):
                    continue
                numero_doc = numero_sei(doc.get("nome", ""))
                if numero_doc:
                    posicoes[str(doc["ordem"])] = numero_doc
            if not posicoes:
                continue
            contagem["leituras_com_numero"] += 1
            previa = anteriores.get(numero)
            anteriores[numero] = (posicoes, data, arquivo)
            if not previa:
                continue
            antes, data_antes, arq_antes = previa
            intersecao = posicoes.keys() & antes.keys()
            if not intersecao or data <= data_antes:
                continue
            comuns.add(numero)
            contagem["comparacoes"] += 1
            contagem["posicoes_comparadas"] += len(intersecao)
            trocas = [i for i in intersecao if antes[i] != posicoes[i]]
            if not trocas:
                continue
            mudaram.add(numero)
            contagem["comparacoes_com_troca"] += 1
            contagem["posicoes_diferentes"] += len(trocas)
            anterior = json.loads(arq_antes.read_bytes())
            ids_atuais = set(posicoes.values())
            for i in trocas:
                a = cartao(arq_antes.parent, anterior, i)
                b = cartao(arquivo.parent, atual, i)
                if numero_sei(a.get("nome")) != antes[i] or numero_sei(b.get("nome")) != posicoes[i]:
                    raise RuntimeError("A numeração do cartão diverge da coleta. Revise o leitor.")
                if a.get("assinavel") and b.get("assinavel"):
                    aptos.add(numero)
                    contagem["trocas_com_dois_cartoes_assinaveis"] += 1
                    if (data - data_antes).days == 1:
                        contagem["trocas_assinaveis_em_dias_seguidos"] += 1
                    if antes[i] in ids_atuais:
                        contagem["trocas_assinaveis_com_primeiro_movido"] += 1
    contagem.update(pares_comparados=len(comuns), pares_com_troca=len(mudaram), pares_com_troca_assinavel=len(aptos))
    return contagem


def main():
    base = Path(__file__).resolve().parents[2]
    if base != (Path.home() / "sei_coleta").resolve():
        raise SystemExit("Execute na instalação do Já SEI! que contém os dados locais.")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from caixas import UNIDADES, somente_leitura
    sys.addaudithook(somente_leitura)
    sys.path.insert(0, str(base))
    import sei_docs
    import sei_resumo
    import sei_unidades

    total = Counter()
    for sigla in UNIDADES:
        raiz = base if sigla == sei_unidades.PADRAO else base / "unidades" / sigla
        with sei_unidades.usar(sigla):
            c = comparar_unidade(raiz, sei_resumo, sei_docs.numero_sei)
            total.update(c)
            print(sigla, dict(sorted(c.items())), flush=True)
    print("Total", dict(sorted(total.items())))


if __name__ == "__main__":
    main()
