"""Executa só funções locais extraídas por AST, sem importar o coletor ou executar seu CLI."""
import ast
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import fitz

fonte = Path("repo/sei_caixa.py")
arvore = ast.parse(fonte.read_text())
funcoes = {"paginas_escaneadas", "paginas_para_imagem", "gerar_imagens", "previas_cortadas",
           "recortes_quadrantes", "eh_prancha", "mais_imagens"}
mod = ast.Module([no for no in arvore.body if isinstance(no, ast.FunctionDef) and no.name in funcoes], [])
with TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    ambiente = {
        "BASE": pasta, "fitz": fitz, "Path": Path, "re": re, "json": json,
        "slug": str, "MAX_PAGINAS_IMAGEM": 2, "MAX_IMAGENS_PROFUNDA": 8,
        "A3_PONTOS": 1190, "SEM_TEXTO": "[página sem texto: imagem ou digitalização]", "liberar_mupdf": lambda: None,
        "gravar_json_atomico": lambda p, d: p.write_text(json.dumps(d)),
        "FORMATOS_IMAGEM": (), "formato_arquivo": lambda _: "", "cabeca_arquivo": lambda _: b"",
    }
    exec(compile(mod, str(fonte), "exec"), ambiente)
    docs = pasta / "documentos"
    docs.mkdir()
    previa = pasta / "previa.pdf"
    with fitz.open() as pdf:
        for _ in range(8):
            pdf.new_page(width=100, height=100)
        pdf.save(previa)
    (docs / "001_anexo.txt").write_text("[PDF de 12 página(s) com pouco ou nenhum texto: digitalizado ou desenho; veja as imagens das páginas, se houver]\n")
    d = {"id": "A", "ordem": 1, "tipo": "digitalizado", "arquivo": "001_anexo.txt",
         "previa": str(previa), "nome": "Anexo síntese"}
    reg = {"documentos": [d]}
    ambiente["gerar_imagens"](reg, pasta, integral=True)
    cortadas = ambiente["previas_cortadas"](reg, pasta, integral=True)
    print("B5: imagens =", len(d["imagens"]), "prévia cortada =", cortadas,
          "× 8 imagens disponíveis e solicitação das 4 páginas restantes")
    assert len(d["imagens"]) == 8 and cortadas == []
    assert ambiente["previas_cortadas"](reg, pasta, integral=True) == []
    (docs / "001_anexo.txt").write_text("\n".join(f"--- página {i} do PDF ---" for i in range(1, 13)))
    assert ambiente["previas_cortadas"](reg, pasta, integral=True) == ["A"]

    desenho = pasta / "desenho.pdf"
    with fitz.open() as pdf:
        for texto in ("Folha 1", "Folha 2"):
            pg = pdf.new_page(width=1500, height=1250)
            pg.insert_text((50, 50), texto)
        pdf.save(desenho)
    (docs / "002_desenho.txt").write_text("[Desenho/prancha: 2 de 2 folha(s) maiores que A3]")
    d = {"id": "B", "ordem": 2, "tipo": "pdf", "arquivo": "002_desenho.txt",
         "original": str(desenho), "desenho": True, "nome": "Desenho sintético"}
    ambiente["gerar_imagens"]({"documentos": [d]}, pasta, integral=True)
    assert len([x for x in d["imagens"] if "_p" in x]) == 2
    assert len([x for x in d["imagens"] if "_q" in x]) == 4
    print("B6: 2 folhas A3+ e 4 recortes, todos da primeira folha × 8 recortes, 4 por folha.")

    # Simula o estado dos arquivos depois de o baixador guardar um original novo.
    coleta = pasta / "caixa" / "2026-11-23" / "NUMERO"
    coleta.mkdir(parents=True)
    (coleta / "documentos").symlink_to(docs)
    original = pasta / "original.pdf"
    with fitz.open() as pdf:
        for _ in range(12):
            pdf.new_page(width=100, height=100)
        pdf.save(original)
    doc_legado = reg["documentos"][0]
    (coleta / "dados.json").write_text(json.dumps(reg))
    cache = pasta / "cache_docs"
    cache.mkdir()
    (cache / "A.json").write_text(json.dumps({"original": str(original)}))
    ambiente.update(
        sei_unidades=SimpleNamespace(raiz=lambda: pasta), formatar_numero=str,
        gravar_processo=lambda p, r, imagens_integrais: ambiente["gerar_imagens"](
            r, p, integral=imagens_integrais),
    )
    for _ in range(2):
        assert ambiente["mais_imagens"]("NUMERO", integral=True) == 8
    assert doc_legado["previa"] == str(previa)
    print("B8: após original completo no cache, segundo preparo mantém 8 imagens e CORTADAS: A × 12.")
