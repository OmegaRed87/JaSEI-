#!/usr/bin/env python3
"""Consulta orçamentos, executa uma passagem local ou carrega a fila no serviço do Já SEI!."""
import argparse
import fcntl
from contextlib import contextmanager, nullcontext
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SERVICO = "sei-bot.service"


def _systemctl(*args):
    proc = subprocess.run(["systemctl", "--user", *args, SERVICO], capture_output=True,
                          text=True, timeout=90)
    if proc.returncode:
        erro = proc.stderr.strip().splitlines()
        raise RuntimeError(erro[0][:240] if erro else "O systemd não confirmou a operação.")
    return proc.stdout


def _estado_systemd(raiz):
    saida = _systemctl("show", "--property=ActiveState,MainPID,WorkingDirectory")
    campos = dict(linha.split("=", 1) for linha in saida.splitlines() if "=" in linha)
    pasta = campos.get("WorkingDirectory")
    if not pasta or Path(pasta).resolve() != raiz.resolve():
        raise RuntimeError("O serviço aponta para outra instalação. Confira o diretório de trabalho.")
    pid = int(campos.get("MainPID") or 0)
    return campos.get("ActiveState"), pid


def _confirmar_ocioso(raiz):
    estado = raiz / "estado"
    try:
        dados = json.loads((estado / "_execucao.json").read_text(encoding="utf-8"))
        idade = (datetime.now() - datetime.fromisoformat(dados["em"])).total_seconds()
        fila = estado / "_fila_pedidos.json"
        pedidos = json.loads(fila.read_text(encoding="utf-8")) if fila.exists() else []
        ocupado = any(dados[k] for k in ("rotina", "tarefa", "recuperacao", "continua"))
    except (KeyError, TypeError, OSError, ValueError) as erro:
        raise RuntimeError("Não consegui conferir a atividade do bot. Consulte /status.") from erro
    if not 0 <= idade <= 75 or not isinstance(pedidos, list):
        raise RuntimeError("O registro de atividade do bot está desatualizado ou incompleto. Consulte /status.")
    if ocupado or pedidos:
        raise RuntimeError("O Já SEI! está ocupado. Para preservar a tarefa, tente de novo quando estiver livre.")


@contextmanager
def _manutencao(raiz, pid):
    from sei_resumo import ler_json_objeto

    estado = raiz / "estado"
    senha = uuid.uuid4().hex
    with (estado / "_manutencao.lock").open("a+") as pedido:
        try:
            fcntl.flock(pedido, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as erro:
            raise RuntimeError("Já há uma recarga em andamento.") from erro
        pedido.truncate(0)
        pedido.write(f"{pid} {senha}")
        pedido.flush()
        resposta = estado / "_manutencao.json"
        for _ in range(100):
            time.sleep(0.25)
            dados = ler_json_objeto(resposta, opcional=True)
            if dados.get("senha") == senha:
                if not dados.get("livre"):
                    raise RuntimeError("O Já SEI! está ocupado. Tente de novo quando estiver livre.")
                if _estado_systemd(raiz) != ("active", pid):
                    raise RuntimeError("O serviço mudou durante a reserva. Confira o status.")
                yield
                return
        raise RuntimeError("O bot não confirmou a reserva para reiniciar. Consulte /status.")


def ativar(raiz, fila, *, recarregar=False):
    """Ação avulsa do operador. Só retorna sucesso com registro do próprio processo do serviço."""
    if not fila.habilitado():
        raise RuntimeError("A fila está pausada ou indisponível na GERCON.")
    versao = fila.N.VERSAO if recarregar else None
    if recarregar and not versao:
        raise RuntimeError("A versão instalada não está identificada. Confira VERSAO.txt.")
    estado, anterior = _estado_systemd(raiz)
    registro, recente = fila.atividade_servico()
    if estado == "active" and anterior:
        if recente and registro.get("pid") == anterior and (not recarregar or registro.get("versao") == versao):
            return "A fila de orçamentos já está ativa no Já SEI!."
        if registro.get("pid") == anterior and registro.get("em_curso"):
            raise RuntimeError("O serviço registra um orçamento em andamento. Consulte /status.")
        _confirmar_ocioso(raiz)
        acao = "restart"
    elif estado in ("inactive", "failed") and not anterior:
        acao = "start"
    else:
        raise RuntimeError("O serviço está em transição. Confira o status antes de tentar novamente.")
    with _manutencao(raiz, anterior) if anterior else nullcontext():
        _systemctl(acao)
    fim = time.monotonic() + 120
    while time.monotonic() < fim:
        registro, recente = fila.atividade_servico()
        if recente and registro.get("pid") and registro["pid"] != anterior:
            estado, atual = _estado_systemd(raiz)
            if estado == "active" and atual == registro["pid"]:
                if recarregar and registro.get("versao") != versao:
                    raise RuntimeError("O serviço voltou com outra versão. Confira o diagnóstico da fila.")
                return "O Já SEI! iniciou a fila de orçamentos da GERCON."
        time.sleep(1)
    raise RuntimeError("O systemd aceitou o comando. A fila ainda não confirmou a partida. Use --verificar-servico.")


def diagnostico():
    import sei_conversao_orcamento as conversao
    import sei_dwg
    import sei_montagem as M
    import sei_resumo as R
    import sei_tabelas as T
    import sei_unidades as U
    from jasei import orcamento_automatico as A

    estados = Counter()
    conferencias = Counter()
    pastas = R.pastas_da_caixa()
    for pasta in pastas:
        try:
            caso = A._candidata(pasta)
            if caso:
                dig = A.so_digitos(caso["numero"])
                reg = A.registro(dig)
                situacao = reg.get("estado", "novo") if reg.get("chave") == caso["chave"] else "novo"
                if situacao == "previa":
                    r = A.previa_vigente(dig, reg.get("rev"))
                    if not r:
                        situacao = "reconferir"
                    else:
                        conferencias.update({
                            "com_impedimentos": int(bool(M.impedimentos_juntada(r))),
                            "cotacoes_abertas": r.get("cotacoes_abertas") or 0,
                            "linhas_de_medicao_pendentes": sum(
                                d["id"].startswith("levantamento-") and d.get("decisao") == "a decidir"
                                for d in r.get("decididos") or []),
                        })
                estados[situacao] += 1
        except (OSError, ValueError, TypeError, KeyError):
            estados["erro_leitura"] += 1
    fila = A.pasta_fila()
    servico, recente = A.atividade_servico()
    fontes = ("SINAPI", "SICRO", "GOINFRA_CIVIS", "GOINFRA_INFRA")
    return {
        "habilitado": A.habilitado(), "registro_recente_do_servico": recente, "resumo": A.resumo_servico(),
        "servico": servico, "ultima_passagem_local": A._ler(fila / "_local.json"),
        "versao_instalada": A.N.VERSAO, "versao_do_servico": servico.get("versao") if recente else None,
        "processos_na_caixa": len(pastas), "elegiveis_por_estado": dict(estados),
        "conferencia_das_previas": dict(conferencias),
        "indices_locais": {f: max(T.meses_no_indice(f), default=None) for f in fontes},
        "modelos_infra": sorted(M.modelos_da_obra(U.raiz() / "modelos" / "gercon" / "orcamento")),
        "bdi_civil": any((Path.home() / "40_Tabelas Atuais" / "11-BDI CIVIL").rglob("*.xlsx")),
        "leitor_dwg": sei_dwg.disponivel(), "soffice": bool(shutil.which("soffice")),
        "libreofficekit": bool(conversao._biblioteca()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    operacao = parser.add_mutually_exclusive_group()
    operacao.add_argument("--uma-vez-local", action="store_true",
                          help="Processa a caixa uma vez, sem IA, download de tabela, Telegram ou juntada.")
    operacao.add_argument("--ativar", action="store_true",
                          help="Inicia o serviço ou reinicia o bot ocioso e verifica se a fila subiu. "
                               "O bot envia o aviso habitual de inicialização.")
    operacao.add_argument("--recarregar", action="store_true",
                          help="Carrega a versão instalada se o bot estiver ocioso e ainda usar outra versão. "
                               "O reinício emite o aviso habitual do Já SEI!.")
    parser.add_argument("--verificar-servico", action="store_true",
                        help="Retorna código 3 se a fila estiver pausada ou sem registro recente do bot.")
    args = parser.parse_args()
    import sei_bot  # noqa: F401  inicializa os módulos da instalação sem iniciar o bot
    import sei_unidades as U
    from jasei import comandos, orcamento_automatico as A

    comandos.carregar_kill()
    with U.usar("GERCON"):
        if args.ativar or args.recarregar:
            try:
                print(ativar(U.BASE, A, recarregar=args.recarregar), file=sys.stderr)
            except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as erro:
                print(f"Não foi possível confirmar a ativação. {erro}", file=sys.stderr)
                return 3
        if args.uma_vez_local:
            os.environ["JASEI_ORCAMENTO_LOCAL"] = "1"
            if not A.habilitado():
                print("A fila de orçamento está pausada ou indisponível.", file=sys.stderr)
                return 2
            if A.ciclo(local=True) is None:
                print("A passagem local não foi executada. A fila está ocupada ou pausada.", file=sys.stderr)
                return 2
        info = diagnostico()
    print(json.dumps(info, ensure_ascii=False, indent=2))
    if args.verificar_servico and not (info["habilitado"] and info["registro_recente_do_servico"]):
        return 3
    return int(bool(set(info["elegiveis_por_estado"]) & {"falha", "erro", "erro_leitura"}))


if __name__ == "__main__":
    raise SystemExit(main())
