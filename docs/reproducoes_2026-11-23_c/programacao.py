"""Reproduções B1 a B5. Importa módulos, sem executar serviços ou subprocessos."""
import json
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from contextlib import ExitStack

from jasei import analise as AN, rotinas as RT
import sei_caixa as caixa
import sei_resumo


def restauracao(arq):
    anterior = {"profundidade": "triagem", "resumo": "anterior"}
    concorrente = {"profundidade": "completa", "resumo": "atualização independente"}
    arq.write_text(json.dumps(anterior))
    vigente = RT.AnaliseVigente(arq)
    arq.write_text('{"profundidade":"minuciosa","resumo":"rascunho"}')
    assert sei_resumo.analise_de(arq.parent, {})[0]["resumo"] == "rascunho"
    arq.write_text(json.dumps(concorrente))
    assert RT.resultado_minuciosa(vigente, "sintético", "", [], -9) == "erro"
    obtido = json.loads(arq.read_text())
    print("B1 após falha:", obtido, "| esperado:", concorrente)
    assert obtido == anterior


def espera(pasta):
    (pasta / "analise.json").write_text('{"profundidade":"triagem"}')
    entrou, liberar = threading.Event(), threading.Event()

    def aguardar(_):
        entrou.set()
        liberar.wait(3)
        return False

    with ExitStack() as recursos:
        for modulo, nome, valor in (
            (RT, "FUNDO_TRAVA", threading.Lock()),
            (RT, "_documentos_da_pasta", Mock(return_value=(None, []))),
            (RT, "estado_parcial", Mock(return_value="")),
            (RT, "_minuciosa_de_fundo", Mock(return_value="conexao")),
            (RT, "aguardar_conexao", aguardar),
            (RT.N, "modulo_resumo", Mock(return_value=SimpleNamespace(profundidade_de=lambda a: a["profundidade"]))),
            (AN, "pasta_do_processo", Mock(return_value=pasta)),
        ):
            recursos.enter_context(patch.object(modulo, nome, valor))
        tarefa = threading.Thread(target=RT.minuciosa_de_fundo, args=("sintético",))
        tarefa.start()
        try:
            assert entrou.wait(2)
            adquiriu = RT.FUNDO_TRAVA.acquire(blocking=False)
            if adquiriu:
                RT.FUNDO_TRAVA.release()
            print("B2 outra minuciosa pode adquirir trava durante a espera:", adquiriu, "| esperado: True")
            assert not adquiriu
        finally:
            liberar.set()
            tarefa.join()
        assert not RT.FUNDO_TRAVA.locked()


def cor(caminho):
    pix = caixa.fitz.Pixmap(str(caminho))
    return pix.pixel(pix.width // 2, pix.height // 2)[:3]


def imagens(pasta):
    docs = pasta / "documentos"
    docs.mkdir()
    arq = pasta / "prancha.pdf"
    with caixa.fitz.open() as pdf:
        for rgb in ((1, 0, 0), (0, 0, 1)):
            pg = pdf.new_page(width=1400, height=1400)
            pg.draw_rect(pg.rect, color=rgb, fill=rgb)
        pdf.save(arq)
    texto = docs / "001_prancha.txt"
    texto.write_text("--- página 1 do PDF ---\ntexto\n--- página 2 do PDF ---\ntexto\n")
    d = dict(id="A", ordem=1, tipo="pdf", arquivo=texto.name, original=str(arq), desenho=True)
    reg = {"documentos": [d]}
    caixa.gerar_imagens(reg, pasta, maximo=1)
    texto.write_text("--- página 1 do PDF ---\ntexto\n--- página 2 do PDF (OCR) ---\ntexto\n")
    caixa.gerar_imagens(reg, pasta, integral=True)
    assert "001_img_p1_folha2_q1.png" in d["imagens"]
    a, b = cor(docs / "001_img_p1.png"), cor(docs / "001_img_p1_folha2_q1.png")
    print("B3 vista/recorte da folha 2:", a, b, "| esperado: ambos azuis")
    assert a == (255, 0, 0) and b == (0, 0, 255)


def recuperar_original(raiz):
    numero = "26.18.000000001-1"
    pasta = raiz / "caixa" / "2026-11-23" / caixa.slug(numero)
    docs = pasta / "documentos"
    docs.mkdir(parents=True)
    previa = raiz / "previa.pdf"
    previa.write_text("PDF sintético interrompido")
    original = raiz / "original.pdf"
    with caixa.fitz.open() as pdf:
        for _ in range(2):
            pdf.new_page(width=100, height=100)
        pdf.save(original)
    (docs / "001_anexo.txt").write_text("[PDF de 2 página(s) com pouco ou nenhum texto]\n")
    reg = {"numero": numero, "unidade": "SEINFRA/GEREST", "andamentos": [], "documentos": [
        dict(id="A", ordem=1, tipo="digitalizado", arquivo="001_anexo.txt", previa=str(previa), nome="Anexo sintético")
    ]}
    (pasta / "dados.json").write_text(json.dumps(reg))
    cache = raiz / "cache_docs"
    cache.mkdir()
    (cache / "A.json").write_text(json.dumps({"original": str(original)}))
    with patch.object(caixa, "BASE", raiz), patch.object(caixa.sei_unidades, "raiz", return_value=raiz):
        n = caixa.mais_imagens(numero, integral=True)
        print("B4 imagens após recuperação:", n, "| esperado: 2")
        assert n == 0
        previa.unlink()
        assert caixa.mais_imagens(numero, integral=True) == 2


def journal():
    prefixo = "nov 23 04:04:00 dispositivo python[42]: "
    resposta = "aviso: MARCADOR_SINTETICO_DE_RESPOSTA"
    evento = "[profunda fundo] 26.18.000000001-1 · código=0 · ok=True · limite=False · 30s"
    linhas = ["[profunda fundo] 26.18.000000001-1: Resultado preliminar", resposta, evento]
    obtido = RT._journal_para_dossie("\n".join(prefixo + linha for linha in linhas))
    print("B5 marcador da resposta no dossiê:", resposta in obtido, "| esperado: False")
    assert resposta in obtido and evento in obtido


with TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    restauracao(pasta / "analise.json")
    espera(pasta)
    imagens(pasta)
    recuperar_original(pasta)
    journal()
