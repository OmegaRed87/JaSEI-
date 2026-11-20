import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_unidades
import sei_bot  # noqa: F401  (monta o pacote jasei como os outros testes)
from jasei import usuarios as U
from ferramentas import lotacao_migrar as M

USUARIOS = {"usuarios": {
    "1": {"nome": "Ana", "nivel": "servidor", "gerencia": "SEINFRA/GERCON", "unidades": ["GEREST", "GERCON"]},
    "2": {"nome": "Bia", "nivel": "servidor", "gerencia": "Gerência X", "unidades": ["GERAAM"]},
    "3": {"nome": "Cid", "nivel": "servidor", "gerencia": "Gerência Y", "unidades": ["GEREST", "GERAAM"]},
    "4": {"nome": "Dan", "nivel": "servidor", "gerencia": "SEINFRA/GEREST", "unidades": ["GEREST"]},
    "6": {"nome": "Fla", "nivel": "diretor", "gerencia": "SEINFRA/DIRPPO", "unidades": ["DIRPPO"], "extras": ["GERAAM"],
          "relatorio": True, "relatorio_diario": True},
    "5": {"nome": "Eva", "nivel": "servidor", "lotacao": "GERAAM", "gerencia": "GEREST"}}}


class LotacaoMigrarTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.arq = Path(tmp.name) / "usuarios.json"
        self.arq.write_text(json.dumps(USUARIOS), encoding="utf-8")
        p = patch.object(U, "ARQ_USUARIOS", self.arq)
        p.start()
        self.addCleanup(p.stop)

    def rodar(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as s:
            M.main(list(args))
        return s.getvalue()

    def propostas(self, *definir):
        d = U.ler_usuarios()
        return {c: (lot, niv, o) for c, _, lot, niv, o, _ in M.analisar(d, M.ler_definir(definir))}

    def test_dedução(self):
        p = self.propostas()
        self.assertEqual(p["1"], ("GERCON", None, "gerência"))
        self.assertEqual(p["2"], ("GERAAM", None, "única caixa"))
        self.assertEqual(p["3"], (None, None, "escolher"))
        self.assertEqual(p["5"][0], "GERAAM")        # já tinha: fica como está

    def test_definir_com_nivel(self):
        self.assertEqual(self.propostas("3=GEREST:gerente")["3"], ("GEREST", "gerente", "definida"))

    def test_sem_gravar_nao_escreve(self):
        antes = self.arq.read_text(encoding="utf-8")
        saida = self.rodar("--definir", "3=GEREST:gerente")
        self.assertEqual(self.arq.read_text(encoding="utf-8"), antes)
        self.assertIn("GEREST (definida)", saida)
        self.assertIn("escolher", self.rodar())                          # sem override o 3 fica para o botão ut:
        self.assertIn("servidor→gerente", saida)

    def depois(self, chat, *definir, sem=()):
        d = U.ler_usuarios()
        return next(x[5] for x in M.analisar(d, M.ler_definir(definir), set(sem)) if x[0] == chat)

    def test_diretor_rebaixado_perde_so_as_derivadas_do_nivel_novo(self):
        U_ = sei_unidades.unidades_de
        d = self.depois("6", "6=DIRPPO:servidor")
        self.assertEqual((d["nivel"], d["extras"]), ("servidor", ["GERAAM"]))
        self.assertEqual(U_(d), ["DIRPPO", "GERAAM"])
        self.assertEqual(U_(self.depois("6", "6=DIRPPO")), U_(self.depois("6", "6=DIRPPO:diretor")))

    def test_promovido_a_diretor_nao_deixa_extra_redundante(self):
        d = self.depois("1", "1=DIRPPO:diretor")
        self.assertEqual(d["extras"], [])                # GEREST e GERCON vêm da diretoria

    def test_mudar_nivel_recalcula_relatorios(self):
        d = self.depois("6", "6=DIRPPO:servidor")
        self.assertEqual((d["relatorio"], d["relatorio_diario"]), (False, False))
        d = self.depois("6", "6=DIRPPO")                       # sem mudar o nível, a marca fica
        self.assertTrue(d["relatorio"])

    def test_sem_extras(self):
        d = self.depois("1", sem=["1"])
        self.assertEqual((d["lotacao"], d["extras"]), ("GERCON", []))
        self.assertEqual(sei_unidades.unidades_de(d), ["GERCON"])
        d = self.depois("5", sem=["5"])                          # já tinha lotação: só zera os extras
        self.assertEqual(d["lotacao"], "GERAAM")
        self.assertIn("sem extras", self.rodar("--sem-extras", "1"))

    def test_gravar_so_extras_verdadeiros(self):
        self.rodar("--gravar", "--definir", "3=GEREST:gerente")
        u = json.loads(self.arq.read_text(encoding="utf-8"))["usuarios"]
        self.assertEqual((u["1"]["lotacao"], u["1"]["extras"], "unidades" in u["1"]), ("GERCON", ["GEREST"], False))
        self.assertEqual((u["3"]["lotacao"], u["3"]["nivel"], u["3"]["extras"]), ("GEREST", "gerente", ["GERAAM"]))
        self.assertEqual(u["5"]["lotacao"], "GERAAM")
        self.assertEqual(sorted(__import__("sei_unidades").unidades_de(u["1"])), ["GERCON", "GEREST"])


if __name__ == "__main__":
    unittest.main()
