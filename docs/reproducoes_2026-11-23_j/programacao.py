"""Reproduções da 15ª revisão. Entradas e saídas externas simuladas."""
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import sei_calculos
from jasei import analise as an, pergunte, rotinas

NUMERO = "26.18.000000001-1"


def gravar(pasta, nome, dados):
    arq = pasta / nome
    arq.write_text(json.dumps(dados), encoding="utf-8")
    return arq


def minuciosa_sem_pedido():
    with TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        anterior = {"pedido": "Pedido vigente", "profundidade": "completa"}
        arq = gravar(pasta, "analise.json", anterior)
        gravar(pasta, "dados.json", {"documentos": [{"id": "123456", "tipo": "externo"}]})
        nova = {"profundidade": "minuciosa", "cobertura": {
            "documentos_total": 1, "documentos_lidos": 1, "pranchas_total": 0,
            "pranchas_conferidas": 0, "nao_lidos": [],
        }}

        def escritor(*args, **kwargs):
            gravar(pasta, arq.name, nova)
            return 0, ""

        with (patch.object(an, "pasta_do_processo", return_value=pasta),
              patch.object(an, "achar_claude", return_value="simulado"),
              patch.object(an, "instrucao_de", return_value="simulada"),
              patch.object(an, "rodar_claude", side_effect=escritor),
              patch.object(an.N, "tarefa", SimpleNamespace(nome="", parar=False)),
              patch.object(rotinas, "arq_parcial", return_value=pasta / "parcial.json")):
            resultado = an.analisar_processo_agora(NUMERO, comando="analisar-minucioso.md", manual=True)
        assert resultado == (True, "") and "pedido" not in json.loads(arq.read_text())
        print("Minuciosa sem pedido → sucesso e pedido anterior perdido × rejeitar e manter o anterior.")


def avulsa_com_folha_ausente():
    with TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        documentos = pasta / "documentos"
        documentos.mkdir()
        nome = "Projeto (123456)"
        arquivo = "001_projeto.txt"
        (documentos / arquivo).write_text("[Desenho/prancha: 1 de 2 folhas]\n")
        gravar(pasta, "dados.json", {"documentos": [{
            "id": "123456", "ordem": 1, "nome": nome, "arquivo": arquivo, "desenho": True,
            "imagens": ["001_img_p1.png"],
        }]})
        gravar(pasta, "calculos_entrada.json", {"abrangencia_pranchas": "integral", "pranchas": [{
            "documento": nome, "folha": "pág. 1", "resultado": "confere",
        }]})
        sei_calculos.rodar(pasta / "calculos_entrada.json")
        with (patch.object(an, "pasta_do_processo", return_value=pasta),
              patch.object(an.N, "enviar") as enviar,
              patch.object(an.N, "enviar_arquivo"),
              patch.object(an.CM, "_filtrar", side_effect=lambda x: x),
              patch.object(an, "tarefa_claude") as extrair):
            an.conferir_calculos(NUMERO)
        assert not extrair.called and "1 de 1 folhas conferidas" in enviar.call_args.args[0]
        print("Avulsa, fonte de 2 folhas e 1 imagem → 1 de 1 × exigir registro das 2 folhas.")


def pergunta_sem_previsao():
    agora = datetime(2026, 11, 23, 14)
    cota = {"inicio": "2026-11-23T12:00:00", "fim": "2026-11-23T17:00:00",
            "obs_janela": [100], "uso": [["2026-11-23T11:00:00", 2, "pergunta"]],
            "leituras_janela": [{"em": "2026-11-23T13:55:00", "fim": "2026-11-23T17:00:00",
                                 "pct": 0.69, "uso_robo": 0}]}
    q = pergunte.Q
    cota_permite = q.cota_permite
    chamar = MagicMock(side_effect=RuntimeError("fim da simulação antes do processo"))
    with (patch.object(q, "ler_cota", return_value=cota),
          patch.object(q, "cota_permite", side_effect=lambda **kw: cota_permite(agora, **kw)),
          patch.object(pergunte.N, "enviar"),
          patch.object(pergunte.N, "registrar") as registro,
          patch.object(an, "pasta_consulta", side_effect=chamar)):
        assert not q.cota_permite(regra_manha=False, previsto=q.custo_previsto("pergunta"))[0]
        try:
            pergunte._responder_ja_sei("Pergunta sintética")
        except RuntimeError as e:
            assert str(e) == "fim da simulação antes do processo"
        assert chamar.called and registro.called
    print("Pergunte, 69% + 2 pontos previstos → admitido × barrar porque 71% excede 70%.")


def rapida_reintroduz_pendencia():
    with TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        arq = gravar(pasta, "analise.json", {"pedido": "Pedido vigente", "pendencias": []})
        entrada = gravar(pasta, "calculos_entrada.json", {
            "pavimento": [{"via": "Via sintética", "cbr_subleito": 1.5}],
        })
        conferida = sei_calculos.rodar(entrada)
        anterior = json.loads(arq.read_text())
        gravar(pasta, arq.name, {**anterior, "pendencias": conferida["pendencias"]})
        nova = {**anterior, "provavel_resposta": "Correção recebida. Sem pendências."}

        def escritor(*args, **kwargs):
            gravar(pasta, arq.name, nova)
            return 0, ""

        with (patch.object(an, "pasta_do_processo", return_value=pasta),
              patch.object(an, "achar_claude", return_value="simulado"),
              patch.object(an, "instrucao_de", return_value="simulada"),
              patch.object(an, "rodar_claude", side_effect=escritor),
              patch.object(an.N, "tarefa", SimpleNamespace(nome="", parar=False))):
            resultado = an.analisar_processo_agora(NUMERO, comando="atualizar-analise.md", manual=True)
        atual = json.loads(arq.read_text())
        assert resultado == (True, "") and atual["pendencias"] and atual["pendencias"] == conferida["pendencias"]
        print("Rápida, correção atendida → pendência antiga reintroduzida × manter o resultado da atualização.")


if __name__ == "__main__":
    minuciosa_sem_pedido()
    avulsa_com_folha_ausente()
    pergunta_sem_previsao()
    rapida_reintroduz_pendencia()
