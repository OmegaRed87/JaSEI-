import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

import test_revisao_codex_2026_11_23_s as anterior

rd = anterior.rd
PROCESSO = anterior.PROCESSO
NID = anterior.NID


class Revisao25(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(self.enterContext(TemporaryDirectory()))

    preparar_revisao = anterior.Revisao24.preparar_revisao
    publicar = anterior.Revisao24.publicar
    botao = anterior.Revisao24.botao

    def test_a1_folha_so_em_dwg_na_avulsa(self):
        raiz = Path(__file__).resolve().parents[1]
        excecao = (
            'Na conferência avulsa, para uma folha que só existe em DWG, use a imagem '
            '`NNN_dwg_pN.png` se ela já estiver na pasta, para registrar a cobertura e ler valores '
            'quando for a única fonte, citando a prévia como fonte. Sem a prévia, registre a folha '
            'como "não verificada" com a observação "indisponível: folha só em DWG, não lido nesta conferência".'
        )
        for arquivo in (".claude/commands/conferir-calculos.md", "CLAUDE.md", ".claude/regras/desenhos_e_imagens.md"):
            with self.subTest(arquivo=arquivo):
                texto = (raiz / arquivo).read_text()
                self.assertIn(excecao, texto)
                self.assertNotIn("sempre vindo de PDF", texto)
                self.assertNotIn("DWG só na minuciosa", texto)
                self.assertNotIn("Nas demais, cite-os pelo nome.", texto)

    def test_b1_modelo_vence_quando_a_decisao_muda_no_mesmo_cartao(self):
        modelos = [{"id": f"modelo{i}", "nome": f"Modelo {i}", "arquivo": "modelo.md"} for i in range(10)]
        modelos.extend([{"id": "at_aprovacao", "nome": "Aprovação", "arquivo": "aprovacao.md"},
                        {"id": "at_correcoes", "nome": "Correções", "arquivo": "correcoes.md"}])
        self.preparar_revisao(modelos)
        manter = self.botao("pa:k:")
        justificar = self.botao("pa:j:")
        rd.PN.responder_novo("novo_justif", justificar[5:], "Justificativa técnica fictícia")
        antigo = self.botao(f"pt:{PROCESSO}:10")
        self.assertRegex(antigo, rf"^pt:{PROCESSO}:10:{NID}:[0-9a-f]{{12}}$")
        self.assertLessEqual(len(antigo.encode("utf-8")), 64)
        rd.tratar_botao_pend(manter[3:], 1)
        self.assertEqual(rd.ler_revisao(PROCESSO)["itens"][0]["status"], "mantida")

        with (patch.object(rd, "nova_minuta", return_value={}) as nova,
              patch.object(rd, "gravar_minuta") as gravar, patch.object(rd, "pedir_numero_peca"),
              patch.object(rd.PN, "caminho_novo", return_value=self.pasta / NID)):
            self.enviar.reset_mock()
            rd.PN.tratar_botao_novo("pt", antigo[3:], 2)
            nova.assert_not_called()
            gravar.assert_not_called()
            vigente = self.botao(f"pt:{PROCESSO}:11")
            self.assertLessEqual(len(vigente.encode("utf-8")), 64)
            rd.PN.tratar_botao_novo("pt", vigente[3:], 3)
            self.assertEqual(gravar.call_args.args[0]["modelo_id"], "at_correcoes")

    def test_b2_correcao_e_regra_preservam_os_dois_aprendizados(self):
        self.preparar_revisao([])
        rd.PN.responder_novo("novo_justif", self.botao("pa:j:")[5:], "Justificativa técnica fictícia")
        regra = self.botao("pa:r:")[3:]
        outra_pasta = self.pasta / "outro"
        outra_pasta.mkdir()
        (outra_pasta / "dados.json").write_text('{"acesso_restrito":""}')
        historico = self.pasta / "aprendizados.md"
        historico.write_text("# Aprendizados\n\n")
        leu_correcao, liberar_correcao, iniciou_regra, leu_regra = Event(), Event(), Event(), Event()
        ler = Path.read_text

        def ler_historico(caminho, *args, **kwargs):
            texto = ler(caminho, *args, **kwargs)
            if caminho == historico:
                if not leu_correcao.is_set():
                    leu_correcao.set()
                    self.assertTrue(liberar_correcao.wait(5))
                else:
                    leu_regra.set()
            return texto

        def guardar_regra():
            iniciou_regra.set()
            rd.tratar_botao_pend(regra, 1)

        outro_processo = "00180000000002"
        with (patch.object(rd.AN, "ARQ_APRENDIZADOS", historico),
              patch.object(rd.AN, "pasta_do_processo",
                           side_effect=lambda processo: outra_pasta if processo == outro_processo else self.pasta),
              patch.object(rd.N, "registrar"), patch.object(Path, "read_text", ler_historico),
              ThreadPoolExecutor(2) as executor):
            correcao = executor.submit(rd.AN.salvar_correcao, outro_processo, "Conferir a seção do trecho B")
            try:
                self.assertTrue(leu_correcao.wait(5))
                trabalho_regra = executor.submit(guardar_regra)
                self.assertTrue(iniciou_regra.wait(5))
                if leu_regra.wait(0.3):
                    trabalho_regra.result(timeout=5)
            finally:
                liberar_correcao.set()
            correcao.result(timeout=5)
            trabalho_regra.result(timeout=5)

        texto = historico.read_text()
        self.assertIn("Conferir a seção do trecho B", texto)
        self.assertIn("REGRA DO SERVIDOR", texto)
