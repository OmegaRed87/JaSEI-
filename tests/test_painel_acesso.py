import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_painel_acesso as A
import sei_unidades

TODAS = list(sei_unidades.perfis())
CASOS = [
    ({"nivel": "admin", "unidades": TODAS},
     {"camadas": [1, 2, 3], "unidades": TODAS, "pessoas": TODAS, "restritos": TODAS, "linhas": TODAS, "admin": True}),
    ({"convidado": "prefeito"}, {"camadas": [1], "unidades": [], "pessoas": [], "restritos": [], "linhas": [], "admin": False}),
    ({"convidado": "secretario"}, {"camadas": [1, 2, 3], "unidades": TODAS, "pessoas": [], "restritos": [], "linhas": TODAS, "admin": False}),
    ({"nivel": "diretor", "unidades": ["DIRPPO"]},
     {"camadas": [1, 2, 3], "unidades": ["DIRPPO"], "pessoas": [], "restritos": ["DIRPPO"], "linhas": ["DIRPPO"], "admin": False}),
    ({"nivel": "gerente", "unidades": ["GEREST"]},
     {"camadas": [1, 2, 3], "unidades": ["GEREST"], "pessoas": [], "restritos": ["GEREST"], "linhas": ["GEREST"], "admin": False}),
    ({"nivel": "servidor", "unidades": ["GEREST"]},
     {"camadas": [1, 3], "unidades": ["GEREST"], "pessoas": [], "restritos": ["GEREST"], "linhas": [], "admin": False}),
    ({"nivel": "observador", "unidades": ["GERCON"]},
     {"camadas": [1, 3], "unidades": ["GERCON"], "pessoas": [], "restritos": ["GERCON"], "linhas": [], "admin": False}),
    ({"nivel": "completo", "unidades": ["GEREST"]},   # nível antigo vale como servidor
     {"camadas": [1, 3], "unidades": ["GEREST"], "pessoas": [], "restritos": ["GEREST"], "linhas": [], "admin": False}),
]
NADA = {"camadas": [], "unidades": [], "pessoas": [], "restritos": [], "linhas": [], "admin": False}


class Permissoes(unittest.TestCase):
    def test_tabela(self):
        for pessoa, esperado in CASOS:
            with self.subTest(pessoa=pessoa):
                self.assertEqual(A.permissoes(pessoa), esperado)

    def test_desconhecido_nao_ve_nada(self):
        self.assertEqual(A.permissoes({"nivel": "xyz"}), NADA)
        self.assertEqual(A.permissoes({"convidado": "vizinho"}), NADA)
        self.assertEqual(A.permissoes({}), NADA)

    def test_entrada_invalida(self):
        for ruim in (None, "admin", ["admin"], {"nivel": ["admin"]}, {"nivel": 3}, {"convidado": ["prefeito"]}):
            with self.subTest(ruim=ruim):
                self.assertEqual(A.permissoes(ruim), NADA)

    def test_listas_independentes(self):
        for pessoa in ({"nivel": "admin"}, {"convidado": "secretario"}, {"nivel": "gerente", "unidades": ["GEREST"]}):
            p = A.permissoes(pessoa)
            p["unidades"].append("X")
            self.assertNotIn("X", p["pessoas"] + p["linhas"])
            p["linhas"].append("Y")
            self.assertNotIn("Y", p["pessoas"] + p["unidades"])


class Cadastro(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        self.usu, self.tel = self.d / "usuarios.json", self.d / "telegram.json"
        for p in (patch.object(A, "ARQ_USUARIOS", self.usu), patch.object(A, "ARQ_TELEGRAM", self.tel),
                  patch.object(A.sei_credencial, "ler", return_value={"usuario": "m999", "senha": "segredo"})):
            p.start()
            self.addCleanup(p.stop)
        self.tel.write_text(json.dumps({"chat_id": 7}))

    def _usuarios(self, d):
        self.usu.write_text(json.dumps(d))

    def test_acha_sem_diferenciar_maiusculas_e_espacos(self):
        self._usuarios({"usuarios": {"11": {"nome": "Ana", "nivel": "gerente", "matricula": "M123", "unidades": ["GERCON"]}}})
        self.assertEqual(A.pessoa_da_matricula(" m 123 "), {"chat": 11, "nome": "Ana", "nivel": "gerente",
                                                            "matricula": "M123", "unidades": ["GERCON"]})

    def test_matricula_com_vinculo_ou_so_numeros(self):
        self._usuarios({"usuarios": {"11": {"nome": "Ana", "nivel": "gerente", "matricula": "m1042009", "unidades": ["GERCON"]}}})
        for digitado in ("1042009-01", "1042009", "M1042009/2"):
            self.assertEqual(A.pessoa_da_matricula(digitado)["chat"], 11, digitado)

    def test_arquivo_antigo_e_nivel_antigo(self):
        self._usuarios({"11": {"nome": "Ana", "nivel": "consulta", "matricula": "m1"}})
        p = A.pessoa_da_matricula("m1")
        self.assertEqual((p["nivel"], p["unidades"]), ("observador", []))

    def test_sem_matricula_suspenso_desconhecida(self):
        self._usuarios({"usuarios": {"1": {"nome": "A"}, "2": {"matricula": "m2", "suspenso": True}}})
        self.assertIsNone(A.pessoa_da_matricula("m2"))
        self.assertIsNone(A.pessoa_da_matricula(""))
        self.assertIsNone(A.pessoa_da_matricula("m3"))

    def test_ilegivel(self):
        self.usu.write_text("{quebrado")
        self.assertIsNone(A.pessoa_da_matricula("m1"))

    def test_administrador_pela_credencial(self):
        self._usuarios({"usuarios": {}})
        p = A.pessoa_da_matricula("M999")
        self.assertEqual((p["chat"], p["nome"], p["nivel"], p["unidades"]), (7, "Administrador", "admin", TODAS))
        self.assertNotIn("senha", p)

    def test_admin_entra_com_cadastro_ilegivel_e_os_outros_nao(self):
        self.usu.write_text("{quebrado")
        self.assertEqual(A.pessoa_da_matricula("m999")["nivel"], "admin")
        self.assertIsNone(A.pessoa_da_matricula("m1"))

    def test_chat_id_malformado_ou_telegram_ausente_sem_admin(self):
        self._usuarios({"usuarios": {"11": {"matricula": "m1"}}})
        for conteudo in ('{"chat_id": "abc"}', '{"chat_id": null}', '{}', '{quebrado', '[]'):
            self.tel.write_text(conteudo)
            self.assertIsNone(A.pessoa_da_matricula("m999"), conteudo)
            self.assertEqual(A.pessoa_da_matricula("m1")["chat"], 11)
        self.tel.unlink()
        self.assertIsNone(A.pessoa_da_matricula("m999"))

    def test_chave_nao_numerica_no_cadastro_e_ignorada(self):
        self._usuarios({"usuarios": {"abc": {"matricula": "m1"}, "12": {"matricula": "m1", "nome": "B"}}})
        self.assertEqual(A.pessoa_da_matricula("m1")["chat"], 12)
        self._usuarios({"usuarios": {"abc": {"matricula": "m2"}}})
        self.assertIsNone(A.pessoa_da_matricula("m2"))

    def test_administrador_pela_matricula_do_telegram_json(self):
        self.tel.write_text(json.dumps({"chat_id": "7", "matricula": "m555"}))
        self.assertEqual(A.pessoa_da_matricula("m555")["chat"], 7)
        self.assertIsNone(A.pessoa_da_matricula("m999"))


class Acessos(unittest.TestCase):
    def test_cria_pasta_e_grava_uma_linha_por_registro(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        arq = d / "faltando" / "a.jsonl"
        with patch.object(A, "ARQ_ACESSOS", arq):
            A.registrar_acesso("m1", "entrou", ip="x")
            A.registrar_acesso("m2", "saiu")
        l = [json.loads(x) for x in arq.read_text().splitlines()]
        self.assertEqual([(x["quem"], x["acao"]) for x in l], [("m1", "entrou"), ("m2", "saiu")])
        self.assertEqual(l[0]["ip"], "x")
        self.assertRegex(l[0]["t"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")

    def test_campos_extras_nao_sobrescrevem_os_fixos(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        with patch.object(A, "ARQ_ACESSOS", d / "a.jsonl"):
            A.registrar_acesso("m1", "entrou", t="x", ip="z")
        l = json.loads((d / "a.jsonl").read_text())
        self.assertEqual((l["quem"], l["acao"], l["ip"]), ("m1", "entrou", "z"))
        self.assertRegex(l["t"], r"^\d{4}-")

    def test_nao_levanta_erro(self):
        with patch.object(A, "ARQ_ACESSOS", Path("/proc/nao/da")):
            A.registrar_acesso("m1", "x")
