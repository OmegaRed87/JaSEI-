#!/usr/bin/env python3
"""Propõe a lotação (caixa principal) de cada usuário do cadastro; sem --gravar só imprime a tabela.

  python3 ferramentas/lotacao_migrar.py [--definir CHAT=SIGLA[:nivel]]... [--sem-extras CHAT]... [--gravar]

Proposta: a gerência do usuário, se for um perfil; senão a única caixa de `unidades`; senão "escolher" (fica sem
lotação, para os botões `ut:`). Quem já tem lotação não muda, salvo por --definir (que também pode trocar o nível)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sei_unidades                      # noqa: E402
from jasei import usuarios as U          # noqa: E402

ESCOLHER = "escolher"


def _depois(u, lotacao, nivel=None, sem_extras=False):
    """Cópia do usuário já com a lotação (e o nível novo): as caixas antigas viram extras, menos a própria lotação
    e as derivadas do nível NOVO; sem_extras zera os extras."""
    novo = dict(u, lotacao=lotacao)
    if nivel and nivel != u.get("nivel"):
        novo["nivel"] = nivel
        novo["relatorio"] = novo["relatorio_diario"] = U.recebe_relatorios(novo)   # como o `un:`
    propria = {lotacao, *(sei_unidades.gerencias_da_diretoria(lotacao) if novo.get("nivel") == "diretor" else [])}
    antigas = [] if sem_extras else [*(u.get("extras") or []), *(u.get("unidades") or [])]
    novo["extras"] = [x for x in antigas if x not in propria]
    novo.pop("unidades", None)
    return novo


def propor(u, definir=None, sem_extras=False):
    """(lotação proposta ou None, nível novo ou None, origem, usuário depois)."""
    nivel = None
    if definir:
        lot, nivel = definir
        origem = "definida"
    elif u.get("lotacao"):
        lot, origem = u["lotacao"], "já tem"
        if not sem_extras:
            return lot, None, origem, u
    else:
        lot, origem = U.sigla_curta(u.get("gerencia")), "gerência"
        if lot not in sei_unidades.perfis():
            unid = sei_unidades.unidades_de(u)
            lot, origem = (unid[0], "única caixa") if len(unid) == 1 else (None, ESCOLHER)
    if lot is None:
        return None, None, origem, u
    if sem_extras:
        origem += ", sem extras"
    return lot, nivel, origem, _depois(u, lot, nivel, sem_extras)


def analisar(cadastro, definir, sem_extras=()):
    """[(chat, usuário, lotação, nível novo, origem, usuário depois)] na ordem do cadastro."""
    saida = []
    for chat, u in cadastro["usuarios"].items():
        lot, nivel, origem, depois = propor(u, definir.get(chat), chat in sem_extras)
        saida.append((chat, u, lot, nivel, origem, depois))
    return saida


def tabela(linhas):
    cab = ("chat", "nome", "nível", "local", "caixas hoje", "lotação proposta", "caixas depois")
    rows = [cab]
    for chat, u, lot, nivel, origem, depois in linhas:
        nv = u.get("nivel") or "-"
        if nivel and nivel != nv:
            nv += f"→{nivel}"
        rows.append((chat, u.get("nome") or "-", nv, u.get("gerencia") or "-",
                     ",".join(sei_unidades.unidades_de(u)) or "-", f"{lot or ESCOLHER} ({origem})",
                     ",".join(sei_unidades.unidades_de(depois)) or "-"))
    larg = [max(len(str(r[i])) for r in rows) for i in range(len(cab))]
    return "\n".join(" · ".join(str(c).ljust(w) for c, w in zip(r, larg)).rstrip() for r in rows)


def ler_definir(itens):
    saida = {}
    for item in itens or []:
        chat, _, resto = item.partition("=")
        sigla, _, nivel = resto.partition(":")
        if sigla not in sei_unidades.perfis() or (nivel and nivel not in U.NIVEIS):
            raise SystemExit(f"--definir inválido: {item!r} (sigla de perfil e nível servidor/gerente/diretor/observador)")
        saida[chat.strip()] = (sigla, nivel or None)
    return saida


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--definir", action="append", metavar="CHAT=SIGLA[:nivel]")
    ap.add_argument("--sem-extras", action="append", default=[], metavar="CHAT", help="zera as caixas extras desse chat")
    ap.add_argument("--gravar", action="store_true", help="aplica a proposta; sem isso só imprime")
    a = ap.parse_args(argv)
    definir = ler_definir(a.definir)
    with U.USUARIOS_TRAVA:
        d = U.ler_usuarios()
        if d.get("_ilegivel"):
            raise SystemExit("cadastro ilegível: nada a fazer")
        for chat in [*definir, *a.sem_extras]:
            if chat not in d["usuarios"]:
                raise SystemExit(f"--definir/--sem-extras: chat {chat} não está no cadastro")
        linhas = analisar(d, definir, set(a.sem_extras))
        print(tabela(linhas))
        mudam = [(c, dep) for c, u, lot, _, _, dep in linhas if dep != u]
        if not a.gravar:
            print(f"\n(só leitura) {len(mudam)} usuário(s) mudariam; use --gravar para aplicar.")
            return 0
        for chat, dep in mudam:
            d["usuarios"][chat] = dep
        if mudam and not U.gravar_usuarios(d):
            raise SystemExit("O cadastro está ilegível: nada foi gravado.")
        print(f"\ngravado: {len(mudam)} usuário(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
