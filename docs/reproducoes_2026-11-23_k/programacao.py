"""Reproduções locais. Todos os envios e chamadas externas são simulados."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import sei_calculos
from jasei import analise as AN

NUMERO = "26.18.000000001-1"


def gravar(pasta, nome, valor):
    arquivo = pasta / nome
    arquivo.write_text(json.dumps(valor), encoding="utf-8")
    return arquivo


def consulta_guardada_apos_rapida():
    with TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        entrada = gravar(pasta, "calculos_entrada.json", {
            "abrangencia_pranchas": "integral", "pranchas": [],
            "pavimento": [{"via": "Via sintética", "cbr_subleito": 1.5}],
        })
        conferencia = sei_calculos.rodar(entrada)
        assert conferencia["pendencias"]
        arq = gravar(pasta, "analise.json", {"pedido": "Pedido", "pendencias": conferencia["pendencias"]})

        def atualizar(*args, **kwargs):
            gravar(pasta, "analise.json", {"pedido": "Pedido", "pendencias": []})
            return 0, ""

        with (patch.object(AN, "pasta_do_processo", return_value=pasta),
              patch.object(AN, "achar_claude", return_value="simulado"),
              patch.object(AN, "instrucao_de", return_value="simulada"),
              patch.object(AN, "rodar_claude", side_effect=atualizar) as escritor,
              patch.object(AN.N, "tarefa", SimpleNamespace(nome="", parar=False)),
              patch.object(AN.CM, "_filtrar", return_value=[]),
              patch.object(AN.N, "enviar"),
              patch.object(AN.N, "enviar_arquivo"),
              patch.object(AN, "tarefa_claude", side_effect=AssertionError("Nova extração"))):
            assert AN.analisar_processo_agora(NUMERO, comando="atualizar-analise.md", manual=True) == (True, "")
            assert json.loads(arq.read_text())["pendencias"] == []
            AN.conferir_calculos("26180000000011")
            escritor.assert_called_once()
            assert entrada.exists()
            atual = json.loads(arq.read_text())["pendencias"]
            assert atual == conferencia["pendencias"]
            print(f"B1 — após a rápida: 0; após abrir a conferência: {len(atual)}; esperado: 0")


def resumo_pdf_misto():
    with TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        documentos = pasta / "documentos"
        documentos.mkdir()
        nome = "Memorial e projeto (123456)"
        arquivo = "001_projeto.txt"
        (documentos / arquivo).write_text("[PDF de 10 páginas]\n", encoding="utf-8")
        gravar(pasta, "dados.json", {"documentos": [{
            "nome": nome, "arquivo": arquivo, "desenho": True,
            "imagens": ["001_img_p9.png", "001_img_p10.png"],
        }]})
        entrada = {
            "abrangencia_pranchas": "integral",
            "pranchas": [
                {"documento": nome, "folha": "págs. 1–8", "titulo": "memorial e planilhas (texto)", "resultado": "confere"},
                {"documento": nome, "folha": "HID-003 (pág. 9)", "titulo": "Planta", "resultado": "confere"},
                {"documento": nome, "folha": "HID-004 (pág. 10)", "titulo": "Perfil",
                 "resultado": "não verificada", "observacao": "Imagem ilegível após recortes"},
            ],
        }
        gravar(pasta, "calculos_entrada.json", entrada)
        assert AN.cobertura_integral_vigente(pasta)
        conf, _ = sei_calculos.conferir(entrada)
        resumo = AN.texto_conferencia(NUMERO, conf)
        assert "2 de 3 folhas conferidas" in resumo
        print("B3 — obtido: 2 de 3 folhas conferidas; esperado: 1 de 2 pranchas conferidas")


def minuciosa_rejeitada_mantem_rascunho():
    with TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        anterior = {"pedido": "Pedido vigente", "profundidade": "completa"}
        arq = gravar(pasta, "analise.json", anterior)
        entrada = gravar(pasta, "calculos_entrada.json", {"processo": NUMERO})
        dados_originais = entrada.read_bytes()

        def escrever(*args, **kwargs):
            gravar(pasta, arq.name, {"profundidade": "completa", "pedido": ""})
            gravar(pasta, entrada.name, {"pavimento": [{"via": "Via sintética", "cbr_subleito": 1.5}]})
            return -9, ""

        with (patch.object(AN, "pasta_do_processo", return_value=pasta),
              patch.object(AN, "achar_claude", return_value="simulado"),
              patch.object(AN, "instrucao_de", return_value="simulada"),
              patch.object(AN, "rodar_claude", side_effect=escrever),
              patch.object(AN.N, "tarefa", SimpleNamespace(nome="", parar=False))):
            ok, _ = AN.analisar_processo_agora(NUMERO, comando="analisar-minucioso.md", manual=True)
        assert not ok
        assert json.loads(arq.read_text())["pedido"] == ""
        assert entrada.read_bytes() != dados_originais
        print("B2 — minuciosa recusada, mas rascunho e insumos sobrevivem; esperado: restaurar os dois")


if __name__ == "__main__":
    consulta_guardada_apos_rapida()
    resumo_pdf_misto()
    minuciosa_rejeitada_mantem_rascunho()
