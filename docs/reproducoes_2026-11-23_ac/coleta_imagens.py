"""Exercita apenas o renderizador local, sem importar ou executar o coletor."""
import ast
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import fitz
import sei_unidades
from jasei import analise

raiz = Path(sei_unidades.__file__).parent
arquivo = raiz / "sei_caixa.py"
arvore = ast.parse(arquivo.read_text())
funcoes = {
    "cabeca_arquivo", "paginas_escaneadas", "paginas_para_imagem",
    "recortes_quadrantes", "fonte_pdf_imagens", "gerar_imagens", "eh_prancha",
}
constantes = {"MAX_PAGINAS_IMAGEM", "FORMATOS_IMAGEM", "SEM_TEXTO", "A3_PONTOS"}
nos = [no for no in arvore.body if
       (isinstance(no, ast.FunctionDef) and no.name in funcoes) or
       (isinstance(no, ast.Assign) and any(
           isinstance(alvo, ast.Name) and alvo.id in constantes for alvo in no.targets
       ))]

with TemporaryDirectory() as tmp:
    base = Path(tmp)
    pasta = base / "processo"
    docs = pasta / "documentos"
    docs.mkdir(parents=True)
    pdf = base / "projeto.pdf"
    with fitz.open() as projeto:
        for numero in range(1, 10):
            folha = projeto.new_page(width=1684, height=1190)
            # Geometria vetorial, sem camada de texto que permita extrair o quadro.
            folha.draw_rect(fitz.Rect(600, 400, 1050, 850))
            for linha in range(numero):
                folha.draw_line((650, 420 + 18 * linha), (750, 420 + 18 * linha))
        projeto.save(pdf)
    documento = {"ordem": 1, "id": "1", "original": str(pdf), "desenho": True,
                 "tipo": "pdf", "arquivo": "001_projeto.txt"}
    (docs / documento["arquivo"]).write_text("Projeto com quadro vetorial por folha.")
    ambiente = {
        "fitz": fitz, "json": json, "os": os, "re": re, "Path": Path, "BASE": base,
        "slug": str, "formato_arquivo": lambda _: "pdf", "liberar_mupdf": lambda: None,
        "gravar_json_atomico": lambda arq, dados: arq.write_text(json.dumps(dados)),
    }
    exec(compile(ast.Module(body=nos, type_ignores=[]), str(arquivo), "exec"), ambiente)
    gerar = ambiente["gerar_imagens"]
    gerar({"documentos": [documento]}, pasta)
    assert "001_img_p8.png" in documento["imagens"]
    assert "001_img_p9.png" not in documento["imagens"]
    assert "001_img_p2_q1.png" not in documento["imagens"]
    (pasta / "analise_anterior.json").write_text(json.dumps({"profundidade": "triagem"}))
    (pasta / "para_analise.txt").write_text("ANÁLISE INCREMENTAL\n001 [DESENHO] Projeto")
    with patch.object(analise, "aviso_injecao", return_value=""), \
            patch.object(analise.subprocess, "run", side_effect=AssertionError("subprocesso proibido")) as rodar:
        for comando in ("analisar-processo.md", "atualizar-analise.md"):
            instrucao = analise.instrucao_de(comando, "Processo fictício", pasta)
            assert "calculos_entrada.json" in instrucao
        rodar.assert_not_called()
    print("Coleta comum: 8/9 vistas, quadrantes apenas na primeira prancha.")
    gerar({"documentos": [documento]}, pasta, integral=True)
    assert "001_img_p9.png" in documento["imagens"]
    assert "001_img_p9_q4.png" in documento["imagens"]
    assert len(documento["imagens"]) == 9 * 5
    print("Com preparo local integral: 9/9 vistas, 36/36 quadrantes.")
