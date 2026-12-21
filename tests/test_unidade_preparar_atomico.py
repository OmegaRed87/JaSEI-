import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import sei_bot
import sei_preparar


class PrepararUnidadeTests(unittest.TestCase):
    def executar(self, numero, arquivo, resultado):
        from jasei import minutas, usuarios
        m = {"id": arquivo.stem, "numero": numero, "texto": "Texto aprovado", "nivel_acesso": "Restrito"}
        minutas.aprovar(m)
        entrada = {"chat": 1234, "token": minutas.preparar_confirmacao(m, 1234)}
        arquivo.write_text(json.dumps(m))
        with (patch.object(usuarios, "nivel_de", return_value="admin"),
              patch.object(usuarios, "pode_ver_processo", return_value=True),
              patch("sys.stdin", io.StringIO(json.dumps(entrada)))):
            return asyncio.run(sei_preparar.principal(["criar", numero, str(arquivo), str(resultado)]))

    def verificar_acao_bloqueada(self, falha):
        with tempfile.TemporaryDirectory() as d:
            res = Path(d) / "_preparar.json"
            pw = MagicMock()
            pw.__aenter__ = AsyncMock(return_value=MagicMock(chromium=MagicMock(connect_over_cdp=AsyncMock())))
            pw.__aexit__ = AsyncMock(return_value=False)
            criar = AsyncMock()
            voltar = AsyncMock()
            minuta = Path(d) / "m.json"
            minuta.write_text("{}", encoding="utf-8")
            with patch.object(sei_preparar, "RESULTADO", res), patch.object(sei_preparar, "travar", return_value=True), \
                    patch.object(sei_preparar, "async_playwright", return_value=pw), \
                    patch.object(sei_preparar, "pagina_sei", AsyncMock(return_value=MagicMock())), \
                    patch.object(sei_preparar.sei_caixa, "entrar_na_unidade", AsyncMock(return_value=falha)), \
                    patch.object(sei_preparar.sei_caixa, "voltar_para_padrao", voltar), \
                    patch.object(sei_preparar, "criar_documento", criar), \
                    patch.dict("os.environ", {"SEI_UNIDADE": "GERCON"}):
                codigo = self.executar("25.18.000003980-3", minuta, res)
            r = json.loads(res.read_text(encoding="utf-8"))
        self.assertEqual(codigo, falha)
        self.assertFalse(r["ok"])
        self.assertIn("GERCON", r["mensagem"])
        criar.assert_not_called()
        voltar.assert_awaited()
        return r["mensagem"]

    def test_sem_acesso_a_unidade_nao_executa_a_acao(self):
        self.assertIn("não tem acesso", self.verificar_acao_bloqueada(7))

    def test_troca_inconclusiva_nao_executa_a_acao(self):
        self.assertNotIn("acesso", self.verificar_acao_bloqueada(8))

    def test_unidade_padrao_tambem_troca(self):
        # 01/12/2026: o Chrome estava na DIRPPO e a AT 115/2026 da GEREST não achou "Incluir Documento"
        with tempfile.TemporaryDirectory() as d:
            pw = MagicMock()
            pw.__aenter__ = AsyncMock(return_value=MagicMock(chromium=MagicMock(connect_over_cdp=AsyncMock())))
            pw.__aexit__ = AsyncMock(return_value=False)
            entrar = AsyncMock(return_value=7)
            minuta = Path(d) / "m.json"
            minuta.write_text("{}", encoding="utf-8")
            with patch.object(sei_preparar, "RESULTADO", Path(d) / "_preparar.json"), \
                    patch.object(sei_preparar, "travar", return_value=True), \
                    patch.object(sei_preparar, "async_playwright", return_value=pw), \
                    patch.object(sei_preparar, "pagina_sei", AsyncMock(return_value=MagicMock())), \
                    patch.object(sei_preparar.sei_caixa, "entrar_na_unidade", entrar), \
                    patch.object(sei_preparar.sei_caixa, "voltar_para_padrao", AsyncMock()), \
                    patch.object(sei_preparar, "criar_documento", AsyncMock()), \
                    patch.dict("os.environ", {"SEI_UNIDADE": sei_preparar.sei_unidades.PADRAO}):
                self.executar("26.18.000000196-8", minuta, Path(d) / "resultado.json")
        entrar.assert_awaited_once()
        self.assertEqual(entrar.await_args.args[1], sei_preparar.sei_unidades.PADRAO)


class EscritaAtomicaTests(unittest.TestCase):
    def test_atomico_nao_deixa_arquivo_parcial_nem_sobras(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "a.json"
            sei_bot.N._gravar_json_atomico(arq, {"x": 1})
            with patch.object(sei_bot.os, "replace", side_effect=OSError("disk")):
                with self.assertRaises(OSError):
                    sei_bot.N._gravar_json_atomico(arq, {"x": 2})
            self.assertEqual(json.loads(arq.read_text(encoding="utf-8")), {"x": 1})
            self.assertEqual(list(Path(d).glob(".*.tmp")), [])

    def test_assinatura_preserva_campos_do_analise_json(self):
        with tempfile.TemporaryDirectory() as d:
            pasta = Path(d)
            (pasta / "dados.json").write_text(json.dumps({"documentos": []}), encoding="utf-8")
            (pasta / "analise.json").write_text(json.dumps({
                "documento_gerest": {"documento": "Despacho 1 (123456)", "situacao": "em construção"},
                "profunda_nova": "gravada pela profunda"}), encoding="utf-8")
            with patch.object(sei_bot.AN, "pasta_do_processo", return_value=pasta):
                sei_bot.RD.registrar_assinatura_local("25180000039803", 1, "123456", "Fulano", "01/01/2026 10:00")
            a = json.loads((pasta / "analise.json").read_text(encoding="utf-8"))
        self.assertEqual(a["documento_gerest"]["situacao"], "pronto e assinado")
        self.assertEqual(a["profunda_nova"], "gravada pela profunda")


if __name__ == "__main__":
    unittest.main()
