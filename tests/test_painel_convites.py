import json
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_painel_acesso as A

T0 = datetime(2026, 11, 16, 9, 0, 0)
H = lambda n: T0 + timedelta(hours=n)


class Convites(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        for p in (patch.object(A, "PASTA", self.d / "painel"), patch.object(A, "ARQ_USUARIOS", self.d / "u.json"),
                  patch.object(A, "ARQ_TELEGRAM", self.d / "t.json"),
                  patch.object(A, "ARQ_ACESSOS", self.d / "acessos.jsonl")):
            p.start()
            self.addCleanup(p.stop)
        self.avisos = []

    def avisar(self, texto):
        self.avisos.append(texto)

    def entrar(self, c, agora=T0, **kw):
        return A.entrar_por_convite(c["token"], "1.1.1.1", "Firefox", self.avisar, agora=agora, **kw)

    def estado(self):
        return "".join(p.read_text() for p in (self.d / "painel").iterdir() if p.is_file())

    def log(self):
        f = self.d / "acessos.jsonl"
        return f.read_text() if f.exists() else ""

    def acoes(self):
        return [json.loads(l)["acao"] for l in self.log().splitlines()]

    def test_primeiro_uso_abre_sessao_e_avisa_uma_vez(self):
        c = A.criar_convite("  Prefeito Zé  ", "prefeito", agora=T0)
        t = self.entrar(c)
        s = A.sessao(t, agora=T0)
        self.assertEqual(s["quem"], "convidado:Prefeito Zé")
        self.assertEqual(s["papel"], "prefeito")
        self.assertEqual(s["permissoes"], A.permissoes({"convidado": "prefeito"}))
        self.assertEqual(len(self.avisos), 1)
        self.assertIn("Prefeito Zé", self.avisos[0])
        self.assertNotIn(c["token"], self.avisos[0])

    def test_mesma_sessao_volta_sem_nova_sessao_nem_aviso(self):
        c = A.criar_convite("Ana", "secretario", agora=T0)
        t = self.entrar(c)
        self.assertEqual(self.entrar(c, agora=H(1), sessao_atual=t), t)
        self.assertEqual(len(self.avisos), 1)
        self.assertEqual(len(json.loads((self.d / "painel" / "sessoes.json").read_text())), 1)

    def test_outro_navegador_recusado_e_avisa(self):
        c = A.criar_convite("Ana", "secretario", agora=T0)
        t = self.entrar(c)
        self.assertIsNone(self.entrar(c, agora=H(1)))
        self.assertIsNone(self.entrar(c, agora=H(1), sessao_atual="outra"))
        self.assertEqual(len(self.avisos), 3)
        self.assertIn("outro navegador", self.avisos[1])
        self.assertIsNotNone(A.sessao(t, agora=H(1)))   # a sessão original segue
        self.assertEqual(self.acoes().count("convite_recusado"), 2)

    def test_sessao_vencida_ou_encerrada_nao_reabre(self):
        c = A.criar_convite("Ana", "secretario", agora=T0)
        t = self.entrar(c)
        self.assertIsNone(self.entrar(c, agora=H(9), sessao_atual=t))
        c2 = A.criar_convite("Bia", "prefeito", agora=T0)
        t2 = self.entrar(c2)
        A.encerrar(t2)
        self.assertIsNone(self.entrar(c2, agora=H(1), sessao_atual=t2))

    def test_token_desconhecido_ou_vazio(self):
        self.assertIsNone(A.entrar_por_convite("x", "1.1.1.1", "F", self.avisar, agora=T0))
        self.assertIsNone(A.entrar_por_convite("", "1.1.1.1", "F", self.avisar, agora=T0))
        self.assertIsNone(A.entrar_por_convite(None, "1.1.1.1", "F", self.avisar, agora=T0))

    def test_vencido_nao_entra_e_derruba_sessao(self):
        c = A.criar_convite("Ana", "prefeito", dias=1, agora=T0)
        t = self.entrar(c, agora=H(17))   # a sessão (8 h) passa do vencimento do convite (24 h)
        self.assertIsNotNone(A.sessao(t, agora=H(23)))
        self.assertIsNone(A.sessao(t, agora=H(24)))
        c2 = A.criar_convite("Bia", "prefeito", dias=1, agora=T0)
        self.assertIsNone(self.entrar(c2, agora=T0 + timedelta(days=1)))

    def test_revogar_derruba_sessao_e_impede_uso(self):
        c = A.criar_convite("Ana", "prefeito", agora=T0)
        t = self.entrar(c)
        self.assertTrue(A.revogar_convite(c["id"]))
        self.assertIsNone(A.sessao(t, agora=T0))
        self.assertIsNone(self.entrar(c, sessao_atual=t))
        self.assertFalse(A.revogar_convite("naoexiste"))
        self.assertIn("convite_revogado", self.acoes())
        c2 = A.criar_convite("Bia", "prefeito", agora=T0)
        self.assertTrue(A.revogar_convite(c2["id"]))
        self.assertIsNone(self.entrar(c2))

    def test_sessao_do_convidado_morre_se_convite_some_do_arquivo(self):
        c = A.criar_convite("Ana", "prefeito", agora=T0)
        t = self.entrar(c)
        (self.d / "painel" / "convites.json").write_text("{}")
        self.assertIsNone(A.sessao(t, agora=T0))

    def test_so_resumo_gravado_e_nada_no_log(self):
        c = A.criar_convite("Ana", "prefeito", agora=T0)
        t = self.entrar(c)
        self.entrar(c)
        self.assertNotIn(c["token"], self.estado())
        self.assertNotIn(t, self.estado())
        self.assertIn(A._h(c["token"]), self.estado())
        self.assertNotIn(c["token"], self.log())
        self.assertNotIn(t, self.log())
        self.assertEqual(self.acoes()[:2], ["convite_criado", "entrou_convite"])
        self.assertNotIn(c["token"], "".join(self.avisos))

    def test_listagem(self):
        a = A.criar_convite("Ana", "prefeito", agora=T0)
        b = A.criar_convite("Bia", "secretario", dias=3, agora=H(1))
        self.assertRegex(a["id"], r"^[0-9a-f]{8}$")
        self.assertGreaterEqual(len(a["token"]), 32)
        self.entrar(a, agora=H(2))
        lista = A.convites(agora=H(3))
        self.assertEqual([x["nome"] for x in lista], ["Bia", "Ana"])
        self.assertEqual(set(lista[0]), {"id", "nome", "papel", "vence", "usado_em", "revogado"})
        self.assertIsNone(lista[0]["usado_em"])
        self.assertIsNotNone(lista[1]["usado_em"])
        self.assertFalse(lista[0]["revogado"])
        txt = json.dumps(lista)
        self.assertNotIn(a["token"], txt)
        self.assertNotIn(A._h(a["token"]), txt)

    def test_validacao(self):
        for args in (("", "prefeito"), ("   ", "prefeito"), ("x" * 81, "prefeito"), ("Ana", "admin"),
                     ("Ana", "prefeito", 0), ("Ana", "prefeito", 31)):
            with self.assertRaises(ValueError):
                A.criar_convite(*args)
        A.criar_convite("x" * 80, "secretario", 30)
        A.criar_convite("Ana", "prefeito", 1)

    def test_arquivo_malformado_nao_levanta(self):
        (self.d / "painel").mkdir()
        for lixo in ("[1]", "nada", '{"abc": 5, "d": {"nome": "x"}}'):
            (self.d / "painel" / "convites.json").write_text(lixo)
            self.assertEqual(A.convites(agora=T0), [])
            self.assertIsNone(A.entrar_por_convite("abc", "i", "n", self.avisar, agora=T0))
            self.assertFalse(A.revogar_convite("abc"))


class LinkDireto(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        (self.d / "t.json").write_text(json.dumps({"chat_id": 1, "token": "x"}))
        self.usu = self.d / "u.json"
        self.usu.write_text(json.dumps({"usuarios": {
            "21": {"nome": "Ana", "nivel": "servidor", "matricula": "m21"},
            "22": {"nome": "Sem", "nivel": "servidor"}}}))
        for p in (patch.object(A, "PASTA", self.d / "painel"), patch.object(A, "ARQ_USUARIOS", self.usu),
                  patch.object(A, "ARQ_TELEGRAM", self.d / "t.json"),
                  patch.object(A, "ARQ_ACESSOS", self.d / "acessos.jsonl"),
                  patch.object(A.sei_credencial, "ler", return_value={"usuario": "adm"})):
            p.start()
            self.addCleanup(p.stop)

    def entrar(self, tok, agora=T0):
        return A.entrar_por_link_direto(tok, "1.1.1.1", "Firefox", agora=agora)

    def test_cria_e_entra_uma_vez(self):
        r = A.criar_link_direto(21, agora=T0)
        self.assertEqual(r["situacao"], "ok")
        estado = "".join(p.read_text() for p in (self.d / "painel").iterdir() if p.is_file())
        self.assertNotIn(r["token"], estado)   # só o resumo fica gravado
        sess = self.entrar(r["token"])
        self.assertEqual(A.sessao(sess, agora=T0)["quem"], "m21")
        self.assertIsNone(self.entrar(r["token"]))   # segunda vez
        self.assertIn("entrada_link_direto", (self.d / "acessos.jsonl").read_text())

    def test_administrador_tem_link(self):
        r = A.criar_link_direto(1, agora=T0)
        self.assertEqual(r["situacao"], "ok")
        self.assertTrue(A.sessao(self.entrar(r["token"]), agora=T0)["permissoes"]["admin"])

    def test_vence_em_5_minutos(self):
        t = A.criar_link_direto(21, agora=T0)["token"]
        self.assertIsNone(self.entrar(t, agora=T0 + timedelta(minutes=5)))
        t = A.criar_link_direto(21, agora=T0)["token"]
        self.assertIsNotNone(self.entrar(t, agora=T0 + timedelta(minutes=4)))

    def test_suspenso_depois_de_criar(self):
        t = A.criar_link_direto(21, agora=T0)["token"]
        self.usu.write_text(json.dumps({"usuarios": {"21": {"nome": "Ana", "nivel": "servidor", "matricula": "m21",
                                                            "suspenso": True}}}))
        self.assertIsNone(self.entrar(t))

    def test_sem_cadastro_ou_sem_matricula(self):
        for chat in (22, 999, None):
            self.assertEqual(A.criar_link_direto(chat, agora=T0), {"situacao": "sem_cadastro", "token": None})
        self.usu.write_text(json.dumps({"usuarios": {"21": {"nome": "Ana", "nivel": "servidor", "matricula": "m21",
                                                            "suspenso": True}}}))
        self.assertEqual(A.criar_link_direto(21)["situacao"], "sem_cadastro")

    def test_token_desconhecido(self):
        for t in ("", None, "nada"):
            self.assertIsNone(self.entrar(t))

    def test_limite_de_5_por_hora(self):
        for i in range(5):
            self.assertEqual(A.criar_link_direto(21, agora=T0 + timedelta(minutes=i))["situacao"], "ok")
        r = A.criar_link_direto(21, agora=T0 + timedelta(minutes=10))
        self.assertEqual(r, {"situacao": "limite", "token": None})
        self.assertEqual(A.criar_link_direto(1, agora=T0 + timedelta(minutes=10))["situacao"], "ok")   # por chat
        self.assertEqual(A.criar_link_direto(21, agora=T0 + timedelta(minutes=61))["situacao"], "ok")

    def test_pedido_de_codigo_forjado_nao_gasta_o_limite_de_links(self):
        for _ in range(3):   # "matrícula" igual ao rótulo interno do limite de links
            A.pedir_codigo("link:21", "1.2.3.4", "x", lambda *a: True, agora=T0)
        for i in range(5):
            self.assertEqual(A.criar_link_direto(21, agora=T0 + timedelta(minutes=i))["situacao"], "ok")

    def test_link_vencido_e_limpo(self):
        A.criar_link_direto(21, agora=T0)
        A.criar_link_direto(21, agora=T0 + timedelta(minutes=10))
        self.assertEqual(len(json.loads((self.d / "painel" / "pedidos.json").read_text())["links"]), 1)


if __name__ == "__main__":
    unittest.main()
