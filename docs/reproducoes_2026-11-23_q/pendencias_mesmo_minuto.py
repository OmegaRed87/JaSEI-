"""Reproduz a reutilização da revisão após uma nova análise."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from jasei import redacao as rd

with TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    arq = pasta / "analise.json"
    digitos = "26180000000011"
    minuto = 1_790_000_040

    def publicar(pendencia, segundo):
        arq.write_text(json.dumps({"pendencias": [pendencia], "profundidade": "minuciosa"}))
        os.utime(arq, (minuto + segundo,) * 2)

    with (
        patch.object(rd.AN, "pasta_do_processo", return_value=pasta),
        patch.object(rd.N, "enviar"),
        patch.object(rd, "mostrar_pendencia"),
        patch.object(rd, "oferecer_peca") as oferecer,
        patch.object(rd.PN, "ler_modelos", return_value=[
            {"id": "at_correcoes"}, {"id": "at_aprovacao"},
        ]),
        patch.object(rd.US, "nome_de", return_value="Servidor fictício"),
    ):
        publicar("Anexar documento A", 1)
        rd.produzir_analise(digitos)
        rd.marcar_pendencia(digitos, 0, "descartada")
        oferecer.reset_mock()
        publicar("Corrigir projeto B", 35)
        rd.produzir_analise(digitos)
        itens = rd.ler_revisao(digitos)["itens"]
        print("Obtido:", [(i["texto"], i["status"]) for i in itens],
              "| modelo sugerido:", oferecer.call_args.args[-1])
        print("Esperado: [('Corrigir projeto B', 'pendente')] e nenhuma sugestão de aprovação")
        assert [(i["texto"], i["status"]) for i in itens] == [("Anexar documento A", "descartada")]
        assert oferecer.call_args.args[-1] == 1
