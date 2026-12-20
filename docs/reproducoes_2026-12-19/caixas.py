"""Fotografia local da lista, cartões e fila de 19/12/2026, só com totais.

Rode com o Python do Já SEI! e as opções -I -B. Lê a instalação e o acervo
do usuário local. Não atualiza o índice de busca. Os números podem mudar
ao longo do dia. O programa é independente do serviço e não usa a rede.
"""
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch


BASE = Path(__file__).resolve().parents[2]
UNIDADES = ("GEREST", "GERCON", "GERAAM", "DIRPPO")


def somente_leitura(evento, args):
    if evento == "open" and args[2] & (os.O_RDWR | os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
        raise PermissionError("A medição não grava arquivos.")
    if evento in ("os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.chmod", "os.link",
                  "os.symlink", "os.truncate", "os.utime", "os.system", "os.posix_spawn",
                  "socket.connect", "socket.getaddrinfo", "subprocess.Popen"):
        raise PermissionError("Operação fora do escopo da medição.")


def localizar_por_indice(resumo):
    """Mesma ordem de busca de achar_pasta na versão 2026-12-18.5.

    Indexa nomes uma vez por unidade para reduzir a leitura de diretórios.
    O chamador também compara uma amostra com a busca original.
    """
    indice = defaultdict(list)
    for dia in sorted(resumo.caixa_dir().glob("????-??-??"), reverse=True):
        for pasta in dia.iterdir():
            chave = resumo.so_digitos(pasta.name)
            if chave and pasta.is_dir():
                indice[chave].append(pasta)

    def localizar(numero):
        for pasta in indice.get(resumo.so_digitos(numero), ()):
            arquivo = pasta / "dados.json"
            if not arquivo.exists():
                continue
            try:
                dados = resumo.ler_json_objeto(arquivo)
            except (OSError, ValueError):
                return pasta
            if "andamentos" not in dados and not dados.get("nao_visualizado"):
                estado = resumo.estado_do_processo(dados.get("numero") or numero)
                completa = Path(estado.get("pasta") or "/nao")
                if (completa / "dados.json").exists():
                    return completa
            return pasta
        return None

    return localizar


def medir_fila(resumo, agora, totais):
    ordem = resumo.ler_json(resumo.estado_dir() / "_ordem_caixa.json")
    presentes = {resumo.so_digitos(r["numero"]) for r in ordem.get("ordem", [])}
    inscricoes = resumo.ler_json(resumo.estado_dir() / "_analisar_a_noite.json").get("processos", {})
    totais["fila_bruta"] = len(inscricoes)
    for numero, data in inscricoes.items():
        pasta = resumo.achar_pasta(numero)
        if not pasta:
            totais["fila_sem_pasta"] += 1
            continue
        try:
            inicio = datetime.fromisoformat(data)
        except (TypeError, ValueError):
            totais["fila_data_invalida"] += 1
            continue
        arquivo = pasta / "analise.json"
        analise = resumo.ler_json(arquivo)
        if not isinstance(analise, dict):
            totais["fila_analise_invalida"] += 1
            continue
        pedido = analise.get("pedido")
        if (isinstance(pedido, str) and pedido.strip() and not analise.get("economica")
                and resumo.profundidade_de(analise) != "triagem" and arquivo.is_file()
                and datetime.fromtimestamp(arquivo.stat().st_mtime) >= inicio):
            totais["fila_atendida"] += 1
            continue
        totais["pendentes"] += 1
        saiu = resumo.estado_do_processo(numero).get("em_caixa") is False
        na_ordem = resumo.so_digitos(numero) in presentes
        if saiu:
            totais["saida_e_fora" if not na_ordem else "saida_ainda_na_ordem"] += 1
        elif not na_ordem:
            totais["fora_sem_saida"] += 1
        else:
            totais["ativas"] += 1
            if agora - inicio > timedelta(hours=48):
                totais["ativas_acima_48h"] += 1
            if resumo.prioridade_de(analise, resumo.ler_json(pasta / "dados.json")) == "alta":
                totais["ativas_altas"] += 1


def medir_unidade(resumo, agora, numeros):
    totais = Counter()
    original = resumo.achar_pasta
    with patch.object(resumo, "achar_pasta", localizar_por_indice(resumo)):
        linhas = resumo._processos_na_caixa()
        totais["linhas"] = len(linhas)
        for i, linha in enumerate(linhas):
            numero = linha["Processo"]
            numeros.add(resumo.so_digitos(numero))
            if linha["_nao_vis"]:
                totais["nao_visualizadas"] += 1
                continue
            pasta, dados, analise, origem = resumo.carregar(numero)
            if i % 103 == 0 and pasta != original(numero):
                raise RuntimeError("A busca mudou. Confira o índice em relação a achar_pasta.")
            if not pasta:
                totais["sem_pasta"] += 1
                continue
            cartao = resumo.valores_das_colunas(dados, analise, origem)
            totais["comparaveis"] += 1
            totais["leitura_" + (resumo.leitura_de(analise) or "ausente")] += 1
            for campo in ("Atribuído a", "Pedido", "Classificação", "Prioridade"):
                if cartao[campo] != linha[campo]:
                    totais["diferença_" + campo] += 1
            mat = re.search(r"\((m\d+)\)", cartao["Atribuído a"])
            if mat:
                eu = {"matricula": mat[1]}
                if resumo.atribuido_a_mim(cartao, eu):
                    totais["cartao_com_matricula"] += 1
                    if not resumo.atribuido_a_mim(linha, eu):
                        totais["ausentes_no_filtro"] += 1
        medir_fila(resumo, agora, totais)
    return totais


def main():
    if BASE != (Path.home() / "sei_coleta").resolve():
        raise SystemExit("Execute na instalação local do Já SEI! com os dados correspondentes.")
    sys.dont_write_bytecode = True
    sys.addaudithook(somente_leitura)
    sys.path.insert(0, str(BASE))
    import sei_busca
    import sei_resumo
    import sei_unidades

    def raiz_sem_criar(sigla=None):
        sigla = sigla or sei_unidades.ativa()
        return BASE if sigla == sei_unidades.PADRAO else BASE / "unidades" / sigla

    agora = datetime.now()
    numeros = set()
    total = Counter()
    print("Início", agora.isoformat(timespec="seconds"))
    with (patch.object(sei_unidades, "raiz", raiz_sem_criar),
          patch.object(sei_busca, "atualizar_indice", return_value={"processos": {}})):
        for sigla in UNIDADES:
            with sei_unidades.usar(sigla):
                if not sei_resumo.estado_dir().is_dir() or not sei_resumo.caixa_dir().is_dir():
                    raise SystemExit(f"Falta a base local de {sigla}.")
                contagem = medir_unidade(sei_resumo, agora, numeros)
                total.update(contagem)
                print(sigla, dict(sorted(contagem.items())), flush=True)
    print("Números distintos", len(numeros))
    print("Total", dict(sorted(total.items())))
    print("Fim", datetime.now().isoformat(timespec="seconds"))


if __name__ == "__main__":
    main()
