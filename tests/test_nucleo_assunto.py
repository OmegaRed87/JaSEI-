"""Número de processo citado sozinho no Telegram ganha ' - assunto' para o usuário se situar."""
import unittest
from unittest.mock import patch

import sei_bot  # noqa: F401  (carrega o pacote jasei como nos outros testes)
import jasei.nucleo as N

DESC = "Análise/aprovação de projeto - Residencial Frei Galvão"


class ComAssuntoTests(unittest.TestCase):
    def setUp(self):
        p = patch.object(N, "campos_assunto_processo", side_effect=lambda n:
                         ("Análise/aprovação de projeto", "Residencial Frei Galvão", "")
                         if n == "24.18.000000718-3" else None)
        p.start()
        self.addCleanup(p.stop)

    def test_numero_sozinho_ganha_assunto_depois_do_code(self):
        self.assertEqual(f"Saiu: <code>24.18.000000718-3</code> - {DESC}",
                         N.com_assunto("Saiu: <code>24.18.000000718-3</code>"))

    def test_nao_repete_quando_a_linha_ja_tem_a_especificacao(self):
        t = "• <b>Residencial Frei Galvão</b> · <code>24.18.000000718-3</code>"
        self.assertEqual(t, N.com_assunto(t))

    def test_nao_mexe_em_link_nem_em_processo_desconhecido(self):
        for t in ('<a href="x/24.18.000000718-3">ver</a>', "<code>26.18.000003671-0</code>"):
            self.assertEqual(t, N.com_assunto(t))

    def test_preserva_exemplos_com_numero_conhecido(self):
        for exemplo in ("24.18.000000718-3 Corredor T-7",
                        "/acompanhar 24.18.000000718-3 marcador opcional",
                        "Comando:\n24.18.000000718-3\nOutra linha"):
            with self.subTest(exemplo=exemplo):
                texto = f"<code>{exemplo}</code>\nSaiu: <code>24.18.000000718-3</code>"
                self.assertEqual(f"{texto} - {DESC}", N.com_assunto(texto))

    def test_idempotente(self):
        uma = N.com_assunto("<code>24.18.000000718-3</code>")
        self.assertEqual(uma, N.com_assunto(uma))

    def test_numero_com_meio_de_um_digito(self):
        with patch.object(N, "assunto_do_processo", side_effect=lambda n: DESC if n == "24.6.000009315-7" else ""):
            self.assertEqual(f"<code>24.6.000009315-7</code> - {DESC}", N.com_assunto("<code>24.6.000009315-7</code>"))


class AssuntoSemColetaTests(unittest.TestCase):
    """Coleta que falhou deixa tipo/especificação vazios: o assunto vem de outra coleta ou do pedido da análise."""
    def _proc(self, raiz, dia, dados, analise=None):
        import json
        pasta = raiz / "caixa" / dia / "26_18_000003609-5"
        pasta.mkdir(parents=True)
        (pasta / "dados.json").write_text(json.dumps(dados), encoding="utf-8")
        if analise:
            (pasta / "analise.json").write_text(json.dumps(analise), encoding="utf-8")
        (raiz / "estado").mkdir(exist_ok=True)
        (raiz / "estado" / "26_18_000003609-5.json").write_text(json.dumps({"pasta": str(pasta)}), encoding="utf-8")

    def test_usa_outra_coleta_e_depois_o_pedido(self):
        import tempfile
        from pathlib import Path
        import sei_relatorio as R
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            self._proc(raiz, "2026-11-23", {"tipo": "", "especificacao": ""},
                       {"classificacao": "Não é competência", "pedido": "Manutenção de bocas de lobo. Outro trecho."})
            self.assertEqual("Não é competência - Manutenção de bocas de lobo", R.assunto_do_processo("26.18.000003609-5", raiz))
            outra = raiz / "caixa" / "2026-11-20" / "26_18_000003609-5"
            outra.mkdir(parents=True)
            (outra / "dados.json").write_text('{"tipo": "Manutenção", "especificacao": "Bocas de Lobo - Av. T-9"}', encoding="utf-8")
            self.assertEqual("Não é competência - Bocas de Lobo - Av. T-9", R.assunto_do_processo("26.18.000003609-5", raiz))


if __name__ == "__main__":
    unittest.main()
