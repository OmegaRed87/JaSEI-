"""Execute com o HOME fictício descrito no relatório e PYTHONPATH=./repo."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest.mock import Mock, patch

from jasei import analise as an, nucleo as n, rotinas as rt
import sei_unidades as un

NUMERO = "26.18.000000001-1"
with TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    arq = pasta / "analise.json"
    estado = pasta / "parcial.json"
    anterior = {"profundidade": "minuciosa", "pedido": "Análise sintética validada"}
    arq.write_text(json.dumps(anterior))
    with patch.object(rt, "arq_parcial", return_value=estado), patch.object(n, "enviar") as aviso:
        inicio = time.time() + 1
        obtido = rt.resultado_minuciosa(arq, inicio, NUMERO, "", ["A"], anterior, 0)
        print("B2 sem gravação:", obtido, json.loads(arq.read_text()), estado.exists())
        assert obtido == "parcial" and estado.exists()
        print("Esperado: erro, análise anterior intacta e sem criar estado de continuação.")
        anterior = {"profundidade": "minuciosa parcial", "pedido": "Dados aproveitáveis"}
        inicio = time.time() - 2
        arq.write_text(json.dumps({"profundidade": "minuciosa", "pedido": "Rascunho interrompido"}))
        obtido = rt.resultado_minuciosa(arq, inicio, NUMERO, "continuar", ["A"], anterior, -9,
                                      interrompida=True)
        print("B3 corte após gravação:", obtido, json.loads(arq.read_text()),
              rt.estado_parcial(NUMERO, ["A"]), aviso.call_count)
        assert obtido == "parcial" and rt.estado_parcial(NUMERO, ["A"]) == "esgotada"
        print("Esperado: erro, preservar análise útil e direito de continuar.")
    (pasta / "dados.json").write_text(json.dumps({"documentos": [{"id": "A", "tipo": "pdf"}]}))
    a = {"cobertura": {"documentos_total": 1, "documentos_lidos": 0,
                       "pranchas_total": 0, "pranchas_conferidas": 0,
                       "nao_lidos": [{"documento": "Anexo A",
                                      "motivo": "Não está indisponível: ficou para a próxima tentativa."}]}}
    assert rt.cobertura_suficiente(a, pasta)
    print("B4: cobertura aceita com anexo disponível por ler. Esperado: parcial.")
    a["cobertura"]["nao_lidos"][0]["motivo"] = "indisponível: arquivo corrompido"
    assert rt.cobertura_suficiente(a, pasta)

# Enfileira pelo ponto de entrada real. Toda saída e a chamada da análise são simuladas.
observado = []
def analisar(numero, painel, *, comando, manual):
    observado.append((numero, un.ativa(), Path(an.argumentos_perfil_claude()[1]).parent.name))
    return True, ""

with patch.object(an, "PROFUNDAS_PEDIDAS", []), patch.dict(rt.ROTINA, em_curso=True), \
     patch.object(n.tarefa, "ocupada", return_value=True), patch.object(n, "enviar"), \
     patch.object(rt, "candidatos_minuciosa", return_value=[]), \
     patch.object(rt, "completa_devida", return_value=False), \
     patch.object(an, "dentro_da_rotina", side_effect=[True, False]), \
     patch.object(an, "analisar_processo_agora", side_effect=analisar), \
     patch.object(n, "evento"), patch.object(rt.CM, "enviar_resumo"), \
     patch.object(rt.CM, "enviar_relatorio_conferencia"), patch.object(rt.CM, "avisar_pranchas"):
    chat_anterior = n.chat_atual()
    parar_anterior = n.tarefa.parar
    try:
        n.tarefa.parar = False
        n.ATUAL.chat = 987654
        with un.usar("GERCON"):
            an.analise_minuciosa(NUMERO)
        with un.usar("GEREST"):
            rt.aprofundar_ate_o_fim(Mock())
        print("B1 pedido GERCON:", observado, "× perfil e pasta da GERCON")
        assert observado == [(NUMERO, "GEREST", "GEREST")]
    finally:
        n.tarefa.parar = parar_anterior
        n.ATUAL.chat = chat_anterior

prefixo = "nov 23 03:00:00 pi python[123]: "
livre = prefixo + "(Conclusão técnica de documento sintético: MARCADOR_LIVRE)"
antiga = prefixo + f"[profunda fundo] {NUMERO}: Resposta curta"
operacional = prefixo + f"[profunda fundo] {NUMERO} · código=0 · ok=True · limite=False · 23s"
obtido = rt._journal_para_dossie(livre + "\n" + antiga + "\n" + operacional)
assert "MARCADOR_LIVRE" in obtido and "código=0" not in obtido
print("B7:", obtido, "× omitir conteúdo livre e manter a linha operacional reconhecível.")
