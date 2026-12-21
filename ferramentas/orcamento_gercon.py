#!/usr/bin/env python3
"""Consulta orçamentos, executa uma passagem local ou carrega a fila no serviço do Já SEI!."""
import argparse
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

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


def ativar(raiz, fila):
    """Ação avulsa do operador. Só retorna sucesso com registro do próprio processo do serviço."""
    if not fila.habilitado():
        raise RuntimeError("A fila está pausada ou indisponível na GERCON.")
    estado, anterior = _estado_systemd(raiz)
    registro, recente = fila.atividade_servico()
    if estado == "active" and anterior:
        if recente and registro.get("pid") == anterior:
            return "A fila de orçamentos já está ativa no Já SEI!."
        if registro.get("pid") == anterior and registro.get("em_curso"):
            raise RuntimeError("O serviço registra um orçamento em andamento. Consulte /status.")
        _confirmar_ocioso(raiz)
        acao = "restart"
    elif estado in ("inactive", "failed") and not anterior:
        acao = "start"
    else:
        raise RuntimeError("O serviço está em transição. Confira o status antes de tentar novamente.")
    _systemctl(acao)
    fim = time.monotonic() + 120
    while time.monotonic() < fim:
        registro, recente = fila.atividade_servico()
        if recente and registro.get("pid") and registro["pid"] != anterior:
            estado, atual = _estado_systemd(raiz)
            if estado == "active" and atual == registro["pid"]:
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
    pastas = R.pastas_da_caixa()
    for pasta in pastas:
        try:
            caso = A._candidata(pasta)
            if caso:
                reg = A.registro(A.so_digitos(caso["numero"]))
                situacao = reg.get("estado", "novo") if reg.get("chave") == caso["chave"] else "novo"
                if situacao == "previa" and A._precisa(caso, reg):
                    situacao = "reconferir"
                estados[situacao] += 1
        except (OSError, ValueError, TypeError, KeyError):
            estados["erro_leitura"] += 1
    fila = A.pasta_fila()
    servico, recente = A.atividade_servico()
    fontes = ("SINAPI", "SICRO", "GOINFRA_CIVIS", "GOINFRA_INFRA")
    return {
        "habilitado": A.habilitado(), "registro_recente_do_servico": recente, "resumo": A.resumo_servico(),
        "servico": servico, "ultima_passagem_local": A._ler(fila / "_local.json"),
        "processos_na_caixa": len(pastas), "elegiveis_por_estado": dict(estados),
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
    parser.add_argument("--verificar-servico", action="store_true",
                        help="Retorna código 3 se a fila estiver pausada ou sem registro recente do bot.")
    args = parser.parse_args()
    import sei_bot  # noqa: F401  inicializa os módulos da instalação sem iniciar o bot
    import sei_unidades as U
    from jasei import comandos, orcamento_automatico as A

    comandos.carregar_kill()
    with U.usar("GERCON"):
        if args.ativar:
            try:
                print(ativar(U.BASE, A), file=sys.stderr)
            except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as erro:
                print(f"Não foi possível confirmar a ativação. {erro}", file=sys.stderr)
                return 3
        if args.uma_vez_local:
            os.environ["JASEI_ORCAMENTO_LOCAL"] = "1"
            if not A.habilitado():
                print("A fila de orçamento está pausada ou indisponível.", file=sys.stderr)
                return 2
            A.ciclo(local=True)
        info = diagnostico()
    print(json.dumps(info, ensure_ascii=False, indent=2))
    if args.verificar_servico and not (info["habilitado"] and info["registro_recente_do_servico"]):
        return 3
    return int(bool(set(info["elegiveis_por_estado"]) & {"falha", "erro", "erro_leitura"}))


if __name__ == "__main__":
    raise SystemExit(main())
