import json
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_painel_acesso as A

T0 = datetime(2026, 11, 16, 9, 0, 0)
S = lambda n: T0 + timedelta(seconds=n)


class Entrada(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        self.usu = self.d / "usuarios.json"
        self.usu.write_text(json.dumps({"usuarios": {
            "11": {"nome": "Ana", "nivel": "gerente", "matricula": "M123", "unidades": ["GERCON"]}}}))
        (self.d / "telegram.json").write_text(json.dumps({"chat_id": 99, "matricula": "ADM1"}))
        for p in (patch.object(A, "PASTA", self.d / "painel"), patch.object(A, "ARQ_USUARIOS", self.usu),
                  patch.object(A, "ARQ_TELEGRAM", self.d / "telegram.json"),
                  patch.object(A, "ARQ_ACESSOS", self.d / "acessos.jsonl")):
            p.start()
            self.addCleanup(p.stop)
        self.msgs, self.ok = [], True

    def enviar(self, chat, texto, link):
        self.msgs.append((chat, texto, link))
        return self.ok

    def pedir(self, mat="M123", agora=T0, ip="1.1.1.1"):
        return A.pedir_codigo(mat, ip, "Firefox", self.enviar, agora=agora)

    def codigo(self):
        return re.search(r"Código: (\d{6})", self.msgs[-1][1]).group(1)

    def estado(self):
        return "".join(p.read_text() for p in (self.d / "painel").iterdir() if p.is_file())

    def acoes(self):
        return [json.loads(l)["acao"] for l in (self.d / "acessos.jsonl").read_text().splitlines()]

    def test_codigo_certo_abre_sessao(self):
        r = self.pedir()
        self.assertEqual(r["situacao"], "enviado")
        self.assertEqual(self.msgs[0][0], 11)
        self.assertIn("{link}", self.msgs[0][1])
        tok = A.conferir_codigo(r["pedido"], self.codigo(), agora=S(60))
        s = A.sessao(tok, agora=S(61))
        self.assertEqual((s["quem"], s["nome"]), ("M123", "Ana"))
        self.assertEqual(s["permissoes"], A.permissoes({"nivel": "gerente", "unidades": ["GERCON"]}))

    def test_codigo_vencido_e_reuso(self):
        r = self.pedir()
        c = self.codigo()
        self.assertIsNone(A.conferir_codigo(r["pedido"], c, agora=S(301)))
        r = self.pedir(agora=S(1000))
        c = self.codigo()
        self.assertTrue(A.conferir_codigo(r["pedido"], c, agora=S(1010)))
        self.assertIsNone(A.conferir_codigo(r["pedido"], c, agora=S(1020)))

    def test_sexta_tentativa_invalida_e_espera_crescente(self):
        r = self.pedir()
        certo = self.codigo()
        errado = "000000" if certo != "000000" else "111111"
        t = 10
        self.assertIsNone(A.conferir_codigo(r["pedido"], errado, agora=S(t)))
        # antes de 2 s: recusado sem contar (mesmo com o código certo)
        self.assertIsNone(A.conferir_codigo(r["pedido"], certo, agora=S(t + 1)))
        for espera in (2, 4, 8, 16):
            self.assertIsNone(A.conferir_codigo(r["pedido"], errado, agora=S(t + espera - 1)))  # cedo: não conta
            t += espera
            self.assertIsNone(A.conferir_codigo(r["pedido"], errado, agora=S(t)))
        # 5 erros contados: o certo já não vale
        self.assertIsNone(A.conferir_codigo(r["pedido"], certo, agora=S(t + 100)))

    def test_certo_passa_depois_da_espera(self):
        r = self.pedir()
        certo = self.codigo()
        errado = "000000" if certo != "000000" else "111111"
        A.conferir_codigo(r["pedido"], errado, agora=S(1))
        A.conferir_codigo(r["pedido"], errado, agora=S(3))   # 2 s depois: conta; próxima espera é 4 s
        self.assertIsNone(A.conferir_codigo(r["pedido"], certo, agora=S(6)))   # cedo: recusado
        self.assertTrue(A.conferir_codigo(r["pedido"], certo, agora=S(8)))

    def test_limites_por_par_e_endereco(self):
        for i in range(3):
            self.assertEqual(self.pedir(agora=S(i))["situacao"], "enviado")
        n = len(self.msgs)
        self.assertEqual(self.pedir(agora=S(5))["situacao"], "enviado")
        self.assertEqual(len(self.msgs), n)
        self.assertEqual(self.pedir(agora=S(3601 + 5))["situacao"], "enviado")   # passou 1 h
        self.msgs.clear()
        for i in range(10):
            self.assertEqual(self.pedir(mat="X%d" % i, agora=S(7000 + i), ip="2.2.2.2")["situacao"], "enviado")
        self.assertEqual(self.pedir(mat="M123", agora=S(7100), ip="2.2.2.2")["situacao"], "enviado")
        self.assertEqual(self.acoes()[-1], "pedido_limite")
        self.assertEqual(self.msgs, [])

    def test_falha_de_envio_conta_e_mantem_espera(self):
        self.ok = False
        for i in range(5):
            r = self.pedir(agora=S(i))
            self.assertEqual(r["situacao"], "enviado")
            esperado = "aguardando" if i < A.MAX_PEDIDOS_MATRICULA else "vencido"
            self.assertEqual(A.situacao_do_pedido(r["pedido"], agora=S(i))["situacao"], esperado)
        self.assertEqual(len(self.msgs), A.MAX_PEDIDOS_MATRICULA)
        self.assertIn("pedido_falha_envio", self.acoes())

    def test_link_confirma_so_com_autorizar(self):
        r = self.pedir()
        link = self.msgs[0][2]
        info = A.pedido_do_link(link, agora=S(30))
        self.assertEqual(info["ip"], "1.1.1.1")
        self.assertEqual(info["navegador"], "Firefox")
        self.assertIn("quando", info)
        self.assertEqual(A.situacao_do_pedido(r["pedido"], agora=S(31)), {"situacao": "aguardando", "sessao": None})
        self.assertTrue(A.autorizar_link(link, agora=S(40)))
        r1 = A.situacao_do_pedido(r["pedido"], agora=S(41))
        self.assertEqual(r1["situacao"], "autorizado")
        self.assertEqual(A.sessao(r1["sessao"], agora=S(42))["quem"], "M123")
        self.assertIsNone(A.situacao_do_pedido(r["pedido"], agora=S(43))["sessao"])
        self.assertFalse(A.autorizar_link(link, agora=S(44)))

    def test_link_vencido_ou_falso(self):
        self.pedir()
        self.assertIsNone(A.pedido_do_link(self.msgs[0][2], agora=S(301)))
        self.assertFalse(A.autorizar_link("falso", agora=S(1)))

    def test_matricula_desconhecida(self):
        r = self.pedir(mat="ZZZ")
        self.assertEqual(r["situacao"], "enviado")
        self.assertEqual(set(r), {"pedido", "situacao"})
        self.assertEqual(self.msgs, [])
        self.assertIsNone(A.conferir_codigo(r["pedido"], "123456", agora=S(5)))
        self.assertEqual(A.situacao_do_pedido(r["pedido"], agora=S(6))["sessao"], None)

    def test_sessao_8h_e_suspensao(self):
        r = self.pedir()
        tok = A.conferir_codigo(r["pedido"], self.codigo(), agora=S(1))
        self.assertTrue(A.sessao(tok, agora=S(1 + 8 * 3600 - 1)))
        self.assertIsNone(A.sessao(tok, agora=S(1 + 8 * 3600 + 1)))
        r = self.pedir(agora=S(100000))
        tok = A.conferir_codigo(r["pedido"], self.codigo(), agora=S(100001))
        self.usu.write_text(json.dumps({"usuarios": {"11": {"nome": "Ana", "matricula": "M123", "suspenso": True}}}))
        self.assertIsNone(A.sessao(tok, agora=S(100002)))
        self.usu.write_text("lixo")
        self.assertIsNone(A.sessao(tok, agora=S(100003)))

    def test_administrador_entra(self):
        r = self.pedir(mat="adm1")
        self.assertEqual(self.msgs[0][0], 99)
        s = A.sessao(A.conferir_codigo(r["pedido"], self.codigo(), agora=S(1)), agora=S(2))
        self.assertTrue(s["permissoes"]["admin"])

    def test_sessao_convidado_e_encerrar(self):
        c = A.criar_convite("Fulano", "prefeito", agora=S(0))
        tok = A.entrar_por_convite(c["token"], "1.1.1.1", "Firefox", lambda t: None, agora=S(0))
        s = A.sessao(tok, agora=S(1))
        self.assertEqual((s["quem"], s["nome"]), ("convidado:Fulano", "Fulano"))
        self.assertEqual(s["permissoes"], A.permissoes({"convidado": "prefeito"}))
        A.encerrar(tok)
        self.assertIsNone(A.sessao(tok, agora=S(2)))
        self.assertIn("saiu", self.acoes())
        sem_convite = A._abrir_sessao({"convidado": "prefeito", "nome": "Fulano"}, agora=S(0))
        self.assertIsNone(A.sessao(sem_convite, agora=S(1)))   # sessão de convidado sem convite válido: fechada

    def test_segredos_so_em_hash_e_registro(self):
        r = self.pedir()
        c, link = self.codigo(), self.msgs[0][2]
        tok = A.conferir_codigo(r["pedido"], c, agora=S(1))
        self.pedir(agora=S(2))
        link2 = self.msgs[1][2]
        A.autorizar_link(link2, agora=S(3))
        est = self.estado() + (self.d / "acessos.jsonl").read_text()
        for segredo in (c, link, link2, tok, r["pedido"]):
            self.assertNotIn(segredo, est)
        self.assertEqual(oct((self.d / "painel").stat().st_mode & 0o777), "0o700")
        for f in ("pedidos.json", "sessoes.json"):
            self.assertEqual(oct((self.d / "painel" / f).stat().st_mode & 0o777), "0o600")
        a = self.acoes()
        for x in ("pedido", "entrou_codigo"):
            self.assertIn(x, a)

    def test_registro_de_recusas(self):
        r = self.pedir()
        A.conferir_codigo(r["pedido"], "x", agora=S(1))
        for i in range(3):
            self.pedir(agora=S(2 + i))
        self.assertIn("codigo_errado", self.acoes())
        self.assertIn("pedido_limite", self.acoes())
        link = self.msgs[0][2]
        A.autorizar_link(link, agora=S(10))
        A.situacao_do_pedido(r["pedido"], agora=S(11))
        self.assertIn("entrou_link", self.acoes())

    def test_limite_por_matricula_vale_para_desconhecida(self):
        for i in range(3):
            self.assertEqual(self.pedir(mat="ZZZ", agora=S(i))["situacao"], "enviado")
        self.assertEqual(self.pedir(mat="zzz", agora=S(5))["situacao"], "enviado")
        self.assertEqual(self.acoes()[-1], "pedido_limite")
        self.assertEqual(self.msgs, [])

    def test_isca_conta_no_limite_do_endereco(self):
        for i in range(10):
            self.assertEqual(self.pedir(mat="U%d" % i, agora=S(i), ip="3.3.3.3")["situacao"], "enviado")
        self.assertEqual(self.pedir(mat="U99", agora=S(20), ip="3.3.3.3")["situacao"], "enviado")
        self.assertEqual(self.acoes()[-1], "pedido_limite")

    def test_estado_com_formato_errado_nao_levanta(self):
        r = self.pedir()
        tok = A.conferir_codigo(r["pedido"], self.codigo(), agora=S(1))
        pasta = self.d / "painel"
        for ped, ses in (({"pedidos": [], "hist": []}, {tok: "x"}),
                         ({"pedidos": {"a": 1}, "hist": [{"vence": "2099-01-01T00:00:00"}, 5]}, [1]),
                         ([], {"a": {"dono": 3, "vence": "2099-01-01T00:00:00"}})):
            (pasta / "pedidos.json").write_text(json.dumps(ped))
            (pasta / "sessoes.json").write_text(json.dumps(ses))
            self.assertIsNone(A.sessao(tok, agora=S(2)))
            self.assertEqual(self.pedir(agora=S(100000))["situacao"], "enviado")

    def test_sessao_nao_regrava_sem_mudanca(self):
        self.pedir()
        tok = A._abrir_sessao({"convidado": "prefeito", "nome": "F"}, agora=S(0))
        arqs = [self.d / "painel" / f for f in ("pedidos.json", "sessoes.json")]
        antes = [a.stat().st_mtime_ns for a in arqs]
        A.sessao(tok, agora=S(1))
        A.sessao(tok, agora=S(2))
        self.assertEqual(antes, [a.stat().st_mtime_ns for a in arqs])


if __name__ == "__main__":
    unittest.main()
