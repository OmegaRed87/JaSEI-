"""29/12/2026 (dono): ❌ Está errado, só do administrador, com o alcance escolhido por ele; páginas de atribuições."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_unidades as U
from jasei import analise as AN
from jasei import comandos as CM
from jasei import menu as MN
from jasei import nucleo as N
from jasei import roteador as RO
from jasei import usuarios as US

D = "26180000000010"
RAIZ = Path(__file__).resolve().parents[1]


class TestEstaErrado(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)
        self.pasta = self.p / "processo"
        self.pasta.mkdir()
        (self.pasta / "dados.json").write_text("{}")
        for s in ("DIRPPO", "GERCON"):
            (self.p / "unidades" / s).mkdir(parents=True)
        (self.p / "unidades/DIRPPO/aprendizados.md").write_text("# t\n\n- antiga\n")
        (self.p / "unidades/GERCON/aprendizados.md").symlink_to(self.p / "aprendizados.md")
        self.enviados, self.editados, self.analises, self.restrito = [], [], [], False
        for alvo in (patch.object(AN, "pasta_do_processo", lambda d: self.pasta), patch.object(AN, "ARQ_APRENDIZADOS", self.p / "aprendizados.md"),
                     patch.object(AN, "_pasta_avulsa_restrita", lambda p: self.restrito), patch.object(AN, "ERROS_APONTADOS", {}),
                     patch.object(AN, "inspecionar_coletas", lambda *_: (set(), set())),
                     patch.object(AN, "cmd_analisar", self.analises.append), patch.object(N, "registrar"),
                     patch.object(N, "identificacao_processo", str), patch.object(US, "nome_de", lambda c: "Dono"),
                     patch.object(N, "enviar", lambda t, **k: self.enviados.append((t, k))),
                     patch.object(N, "editar", lambda m, t, **k: self.editados.append(t)), patch.dict(vars(N.ATUAL), chat=N.CHAT_ID)):
            alvo.start()
            self.addCleanup(alvo.stop)

    def tocar(self, alcance):
        AN.perguntar_alcance(D, "não cabe à\nGERAAM")
        ficha = next(iter(AN.ERROS_APONTADOS))
        AN.aplicar_erro(f"{ficha}:{alcance}", 1)
        return ficha

    def correcoes(self):
        arq = self.pasta / "correcao.json"
        return json.loads(arq.read_text()) if arq.exists() else []

    def test_so_neste_processo(self):
        ficha = self.tocar("processo")
        self.assertEqual(len(self.correcoes()), 1)
        self.assertFalse((self.p / "aprendizados.md").exists())
        self.assertEqual(len(self.analises), 1)
        AN.aplicar_erro(f"{ficha}:regra", 1)                 # segundo toque não repete
        self.assertEqual((len(self.correcoes()), len(self.analises)), (1, 1))

    def test_regra_chega_tambem_a_dirppo_e_uma_vez_so(self):
        self.tocar("regra")
        for arq in ("aprendizados.md", "unidades/DIRPPO/aprendizados.md"):
            t = (self.p / arq).read_text()
            self.assertEqual(t.count("REGRA DO DONO"), 1, arq)
            self.assertIn("não cabe à GERAAM", t)
        self.assertIn("- antiga", (self.p / "unidades/DIRPPO/aprendizados.md").read_text())
        self.assertTrue((self.p / "unidades/GERCON/aprendizados.md").is_symlink())

    def test_cancelar_nao_guarda(self):
        self.tocar("cancelar")
        self.assertEqual((self.correcoes(), self.analises), ([], []))

    def test_restrito_nao_vira_regra(self):
        self.restrito = True
        self.tocar("regra")
        self.assertNotIn(":regra", json.dumps(self.enviados[0][1]))
        self.assertEqual(len(self.correcoes()), 1)
        self.assertFalse((self.p / "aprendizados.md").exists())

    def test_restrito_em_outra_coleta_tambem_nao_vira_regra_nem_vai_ao_registro(self):
        with patch.object(AN, "inspecionar_coletas", lambda *_: ({D}, set())), patch.object(N, "registrar") as reg:
            self.tocar("regra")
        self.assertFalse((self.p / "aprendizados.md").exists())
        self.assertNotIn("GERAAM", str(reg.call_args))

    def test_cartao_antigo_corrige_a_caixa_dele(self):
        visto = []
        with patch.object(MN, "perguntar", lambda a, e: visto.append((U.ativa(), a, e))), patch.object(RO.US, "permitido", return_value=True), \
                patch.object(RO.US, "nivel_de", return_value="admin"), patch.object(N, "api"), patch.object(RO.RT, "avisar_rotina_em_curso"), \
                U.usar("DIRPPO"):
            RO.tratar_botao({"id": "1", "data": f"er:{D}:GERCON", "message": {"message_id": 1, "chat": {"id": N.CHAT_ID}}})
        self.assertEqual(visto, [("GERCON", "erro", f"{D}:GERCON")])

    def test_so_o_administrador_ve_o_botao(self):
        def dados(nivel):
            with patch.object(US, "nivel_de", lambda c: nivel), patch.object(CM, "minuta_com_justificativas", return_value=""), \
                    patch.object(CM, "botoes_mais_acoes", return_value={"inline_keyboard": []}), \
                    patch.object(US, "sem_caixa", return_value=False):
                return [b.get("callback_data") for l in CM.botoes_processo(D, True)["inline_keyboard"] for b in l]
        self.assertIn(f"er:{D}:{U.ativa()}", dados("admin"))
        self.assertNotIn("er:", json.dumps(dados("servidor")))
        self.assertIn("erro", MN.PERGUNTAS)


class TestAtribuicoes(unittest.TestCase):
    def test_toda_caixa_diz_o_que_faz_e_o_que_nao_faz(self):
        for s in U.perfis():
            t = (RAIZ / "unidades" / s / "perfil.md").read_text(encoding="utf-8")
            self.assertIn("- **Fazemos:**", t, s)
            self.assertIn("**Não fazemos:**", t, s)
        self.assertIn("## 5. Para quem mandar", (RAIZ / ".claude/regras/papel_da_unidade.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
