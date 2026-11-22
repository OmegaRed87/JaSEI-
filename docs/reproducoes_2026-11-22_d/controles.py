"""Controles offline de perfil, cota, tubos, volume e SICRO."""
from datetime import datetime, timedelta
from math import exp, isclose
from pathlib import Path
from unittest.mock import patch

from jasei import analise as A, cota_claude as Q
import sei_calculos as C
import sei_composicoes as S
import sei_tubos as T
import sei_unidades as U


def perfis():
    base = A.N.BASE
    for sigla in ("GEREST", "DIRPPO", "GERCON", "GERAAM"):
        with U.usar(sigla):
            opcao, caminho = A.argumentos_perfil_claude()
            assert opcao == "--append-system-prompt-file"
            assert Path(caminho).parent.name == sigla
            assert f"Edit(//{str(base).lstrip('/')}/unidades/*/perfil.md)" in A.regras_da_pasta(sigla)
    print("Perfis e regra deny Edit conferidos para as quatro unidades.")


def cota():
    agora = datetime(2026, 11, 22, 14)
    fim = agora + timedelta(hours=1)
    estado = {"fim": fim.isoformat(), "leituras_janela": [
        {"em": agora.isoformat(), "fim": fim.isoformat(), "pct": 0.70}]}
    with patch.object(Q, "periodo_atual", return_value="diurna"):
        assert not Q.permite_janela(agora, estado)[0]
    with patch.object(Q, "periodo_atual", return_value="noturna"):
        assert Q.permite_janela(agora, estado)[0]
        estado["leituras_janela"][0]["pct"] = 0.90
        assert not Q.permite_janela(agora, estado)[0]
    print("Teto observado: 70% diurno e 90% noturno.")


def contas():
    solo = T.PREMISSAS
    largura = 0.6 + 2 * T.parede(0.6) + solo["folga_vala"]
    terra = (1 - exp(-2 * solo["k_mu"] / largura)) * solo["peso_solo"] * largura ** 2 / (2 * solo["k_mu"])
    assert isclose(T.carga(0.6, 1, False)["ensaio"], terra / solo["fator_equivalencia"])
    assert T.carga(0.6, 1, True)["roda"] > 0
    assert C.volume_semidistancia([0, 30, 80], [1, 3, 5]) == 30 * 2 + 50 * 4
    composicao = {"p": 2, "A": [("E", 1, 0.5, 0.5)], "B": [("M", 2)],
                  "C": [("C", 3)], "D": [], "E": [], "F": []}
    ana = {"1": composicao, "_equipamentos": {"onerado": {"E": [80, 20]}}}
    precos = {"onerado": {"mao_de_obra": {"M": [10, "M", "h"]}, "material": {"C": [4, "C", "kg"]}}}
    total, _, _, alertas = S._sicro_conta(ana, precos, "onerado", "1", {})
    assert total == ((80 + 20) / 2 + 2 * 10) / 2 + 3 * 4 and not alertas
    print(f"Contas de controle: terra {terra:.2f} kN/m, volume 260 m³ e SICRO R$ {total:.2f}.")


perfis()
cota()
contas()
