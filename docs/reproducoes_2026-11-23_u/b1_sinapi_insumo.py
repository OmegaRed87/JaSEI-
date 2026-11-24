"""Preço de insumo sugerido no orçamento, sem conversão nem acesso externo."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import json
import sei_montagem as M
import sei_orcamento as O
import sei_tabelas as T
from jasei.unidades import gercon as G

def conferir(indice, mes, cod):
    with TemporaryDirectory() as pasta:
        alvo = Path(pasta) / "sugestoes.json"
        def responder(_):
            alvo.write_text(json.dumps({"itens_sugeridos": [
                {"tabela": "SINAPI", "cod": cod, "descricao": "Material", "quant": 2}
            ]}))
            return 0, ""
        with (patch.object(M, "pedir_sugestoes", return_value=alvo),
              patch.object(T, "indice", return_value=indice),
              patch.object(O, "referencias_padrao", return_value=(lambda *_: indice, None)),
              patch.object(G.AN, "achar_claude", return_value="simulado"),
              patch.object(G.AN, "rodar_claude", side_effect=responder)):
            sugestoes = G.sugestoes_do_claude(Path(pasta), {"SINAPI": mes})
            item, = sugestoes["itens_sugeridos"]
            cartao = G.texto_orcamento("Processo fictício", {"rev": 1}, sugestoes)
    esperado = tuple(round(indice[r]["insumo"][cod][0], 2) for r in ("onerado", "desonerado"))
    obtido = item["preco_onerado"], item["preco_desonerado"]
    print(cod, item["situacao"], "obtido", obtido, "esperado", esperado)
    assert "Material" in cartao and "código conferido" in cartao
    assert "· onerado " not in cartao.split("Itens sugeridos", 1)[1]
    assert item["cod"] == cod and obtido == (None, None) and all(p > 0 for p in esperado)

conferir({"onerado": {"insumo": {"42": [12.34, "Material", "UN"]}},
          "desonerado": {"insumo": {"42": [11.11, "Material", "UN"]}}}, "2026-09", "42")

if __name__ == "__main__":
    arquivo = Path("/home/gustavo/sei_coleta/tabelas/indice/SINAPI_2026-09.json")
    if arquivo.is_file():
        dados = json.loads(arquivo.read_text())
        on, des = dados["onerado"], dados["desonerado"]
        codigo = next(c for c, v in on["insumo"].items()
                      if c in des["insumo"] and c not in on["composicao"]
                      and c not in des["composicao"] and v[0] > 0 and des["insumo"][c][0] > 0)
        conferir(dados, "2026-09", codigo)
