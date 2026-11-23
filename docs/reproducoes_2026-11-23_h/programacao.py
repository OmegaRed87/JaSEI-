"""Reproduções locais. Usa apenas arquivos sintéticos e captura as mensagens em memória."""
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jasei import analise, cota_claude, rotinas

NUMERO = "26.18.000000001-1"


def gravar(arquivo, dados):
    arquivo.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")


def restauracao():
    with TemporaryDirectory() as temporaria:
        pasta = Path(temporaria)
        publicacao = pasta / "analise.json"
        entrada = pasta / "calculos_entrada.json"
        anterior = {"profundidade": "completa", "pendencias": []}
        gravar(publicacao, anterior)
        vigente = rotinas.AnaliseVigente(publicacao)
        gravar(entrada, {"processo": NUMERO, "pavimento": [
            {"via": "Rua da tentativa interrompida", "cbr_subleito": 1}
        ]})
        gravar(publicacao, {"profundidade": "minuciosa"})
        resultado = rotinas.resultado_minuciosa(vigente, NUMERO, "", [], -9)
        assert resultado == "erro"
        assert json.loads(publicacao.read_text()) == anterior
        with patch.object(analise, "pasta_do_processo", return_value=pasta):
            analise.aplicar_calculos(NUMERO)
        pendencias = json.loads(publicacao.read_text())["pendencias"]
        assert any("Rua da tentativa interrompida" in p for p in pendencias), pendencias
        print("B1 — obtido após a restauração:", pendencias)
        print("B1 — esperado: as pendências da análise restaurada continuam vazias.")


def cobertura():
    with TemporaryDirectory() as temporaria:
        pasta = Path(temporaria)
        folha = {"documento": "Projeto (SEI 123)", "folha": "2/2", "titulo": "Perfil",
                 "resultado": "não verificada", "observacao": "Página ausente da fonte local"}
        gravar(pasta / "calculos_entrada.json", {"processo": NUMERO, "pranchas": [folha]})
        with patch.object(analise, "pasta_do_processo", return_value=pasta):
            conf = analise.aplicar_calculos(NUMERO)
        resumo = analise.texto_conferencia(NUMERO, conf)
        from openpyxl import load_workbook

        with (pasta / "conferencia_calculos.xlsx").open("rb") as arquivo:
            wb = load_workbook(arquivo, read_only=True)
            planilha = " ".join(str(c) for aba in wb for linha in aba.values for c in linha if c is not None)
            wb.close()
        assert "pranchas" not in conf
        assert folha["observacao"] not in resumo and folha["observacao"] not in planilha
        print("B3 — obtido: JSON, resumo e XLSX derivados omitem a lacuna.")
        print("B3 — esperado: a folha 2/2 e a causa da falta chegam ao analista.")


def cota_de_fundo():
    agora = datetime(2026, 11, 23, 3)
    estado = {"inicio": "2026-11-23T00:00", "fim": "2026-11-23T05:00",
              "leituras_janela": [{"em": "2026-11-23T02:55", "fim": "2026-11-23T05:00",
                                    "pct": 0.89, "uso_robo": 89}],
              "uso": [["2026-11-22T01:00:00", 4, "minuciosa"]]}
    with TemporaryDirectory() as temporaria:
        pasta = Path(temporaria)
        with (patch.object(cota_claude, "ler_cota", return_value=estado),
              patch.object(cota_claude, "datetime", wraps=datetime) as calendario,
              patch.object(cota_claude, "periodo_atual", return_value="noturna"),
              patch.object(cota_claude, "registrar_uso_claude"),
              patch.object(analise, "instrucao_de", return_value="instrução sintética"),
              patch.object(analise, "comando_claude", return_value=["SIMULADO"]),
              patch.object(analise, "ambiente_claude", return_value={}),
              patch.object(rotinas.N, "cwd_claude", return_value=pasta),
              patch.object(rotinas.N, "evento"),
              patch.object(rotinas, "_documentos_da_pasta", return_value=(None, [])),
              patch.object(rotinas, "estado_parcial", return_value=""),
              patch.object(rotinas.subprocess, "Popen", side_effect=OSError("lançamento simulado")) as iniciar):
            calendario.now.return_value = agora
            previsto = cota_claude.custo_previsto("minuciosa")
            pode, motivo = cota_claude.cota_permite(previsto=previsto, regra_manha=False)
            assert previsto == 4 and not pode and "ultrapassaria" in motivo, motivo
            rotinas._minuciosa_de_fundo(None, NUMERO, "continua", pasta)
            iniciar.assert_called_once()
        print("B2 — obtido: a minuciosa de fundo inicia com 89% e custo previsto de 4 pontos.")
        print("B2 — esperado: a admissão bloqueia a previsão de 93% com teto de 90%.")


if __name__ == "__main__":
    restauracao()
    cota_de_fundo()
    cobertura()
