"""Monta o pedido real da GERCON e renderiza um pré-parecer controlado."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jasei import analise as analise
from jasei.unidades import gercon
import sei_unidades

BASE = Path(__file__).resolve().parents[1] / "repo"
NUMERO = "26.18.000000001-1"

with TemporaryDirectory() as temporaria, sei_unidades.usar("GERCON"):
    pasta = Path(temporaria)
    (pasta / "documentos").mkdir()
    (pasta / "documentos/001_dwg.txt").write_text("FOLHA: 1. Largura de pista: 7 m.", encoding="utf-8")
    with patch.object(analise.N, "BASE", BASE), patch.object(analise, "aviso_injecao", return_value=""):
        instrucao = analise.instrucao_de("pre-parecer.md", f"{NUMERO} {pasta / 'saida.json'}", pasta)
    perfil = (BASE / "unidades/GERCON/perfil.md").read_text(encoding="utf-8")
    regra = (BASE / ".claude/regras/pranchas.md").read_text(encoding="utf-8")
    desenhos = (BASE / ".claude/regras/desenhos_e_imagens.md").read_text(encoding="utf-8")
    assert "GERCON" in perfil and "vale `.claude/regras/pranchas.md`" in instrucao
    assert "consulte o `NNN_dwg.txt` para obter os valores exatos" in regra
    assert "Arquivos DWG/DXF: só a análise minuciosa os lê" in desenhos
    print("Pré-parecer de projeto na GERCON: a regra manda consultar o resumo do DWG e reserva a leitura à minuciosa.")

locais = ["Projeto Básico, item 4.1 (SEI 10000101)", "Projeto Básico, item 8.2 (SEI 10000101)"]
resultado = {
    "itens": [
        {"exigencia": "Corrigir prazo divergente", "situacao": "falta", "onde": local,
         "providencia": "Alinhar o prazo ao cronograma."}
        for local in locais
    ],
    "resumo": "Ajustar as divergências antes de encaminhar.",
}
assert gercon._pre_parecer_valido(resultado)
mensagem = gercon.texto_pre_parecer(NUMERO, resultado)
print(mensagem)
assert all(local not in mensagem for local in locais)
assert mensagem.count("Corrigir prazo divergente") == 2
