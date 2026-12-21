"""Revisão do sei_preparar: cargo da assinatura que não existe para o robô; novo.json gravado sem risco de ficar
pela metade."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import sei_preparar
from jasei import anexos


class CargoTests(unittest.TestCase):
    OPCOES = ["Analista de Obras", "Gerente de Estudos e Projetos"]

    def test_cargo_que_casa(self):
        self.assertEqual(sei_preparar.escolher_cargo(self.OPCOES, "gerente"), "Gerente de Estudos e Projetos")

    def test_sem_cargo_pedido_usa_o_primeiro(self):
        self.assertEqual(sei_preparar.escolher_cargo(self.OPCOES, ""), "Analista de Obras")
        self.assertIsNone(sei_preparar.escolher_cargo([], None))

    def test_cargo_pedido_que_nao_existe_para(self):
        with self.assertRaises(sei_preparar.Parou) as e:
            sei_preparar.escolher_cargo(self.OPCOES, "Diretor")
        self.assertIn("Diretor", str(e.exception))


class NovoJsonTests(unittest.TestCase):
    def test_queda_ao_anotar_o_anexado_nao_corrompe_o_novo_json(self):
        pasta = Path(self.enterContext(tempfile.TemporaryDirectory()))
        arq, pdf = pasta / "novo.json", pasta / "a.pdf"
        pdf.write_bytes(b"teste")
        numero = "26.18.000000001-1"
        doc = dict(arquivo=pdf.name, caminho=str(pdf), sha256=anexos.resumo_arquivo(pdf),
                   nivel="Restrito", tipo_sei="Projeto")
        novo = dict(numero=numero, classificacao=[doc], unidade=sei_preparar.sei_unidades.ativa())
        novo["versao_confirmada"] = anexos.versao_envio(novo)
        anexos.gravar_duravel(arq, novo)
        original = json.dump

        def cai_no_meio(dados, destino, **kw):
            if dados.get("anexados"):
                destino.write('{"numero":')
                raise OSError("queda")
            return original(dados, destino, **kw)

        async def salvar(*args, registrar):
            registrar()
            return {"arquivo": pdf.name, "ok": True, "numero_sei": "1234567"}

        incluir = AsyncMock(side_effect=salvar)
        with patch.object(sei_preparar, "incluir_externo", incluir), patch.object(json, "dump", cai_no_meio):
            for _ in range(2):
                novo = json.loads(arq.read_text(encoding="utf-8"))
                r = asyncio.run(sei_preparar.incluir_externos(None, {}, numero, novo, arq))
                self.assertTrue(r["incerto"])
        incluir.assert_awaited_once()
        self.assertEqual(novo["pendente_sei"]["arquivo"], pdf.name)
        self.assertEqual(novo["numero"], numero)
        self.assertNotIn("anexados", novo)


if __name__ == "__main__":
    unittest.main()
