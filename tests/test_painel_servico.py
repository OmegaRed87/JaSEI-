import http.client
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_painel as P
import sei_painel_acesso as A
import sei_painel_dados as D
import sei_unidades

SIGLAS = list(sei_unidades.perfis())
PROPRIA, OUTRA = "DIRPPO", "GEREST"


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        self.tel = self.d / "telegram.json"
        self.tel.write_text(json.dumps({"token": "0:teste", "chat_id": 1}))
        self.usu = self.d / "usuarios.json"
        self.usu.write_text(json.dumps({"usuarios": {
            "11": {"nome": "Dora", "nivel": "diretor", "matricula": "d1", "unidades": [PROPRIA]},
            "12": {"nome": "Sena", "nivel": "servidor", "matricula": "s1", "unidades": [PROPRIA]},
            "13": {"nome": "Ada", "nivel": "admin", "matricula": "a1", "unidades": [PROPRIA]}}}))
        self.chamadas = []
        self.enviados = []
        fakes = [patch.object(sei_unidades, "BASE", self.d), patch.object(A, "PASTA", self.d / "painel"), patch.object(A, "ARQ_USUARIOS", self.usu),
                 patch.object(A, "ARQ_TELEGRAM", self.tel), patch.object(A, "ARQ_ACESSOS", self.d / "acessos.jsonl"),
                 patch.object(P, "PAGINA", self.d / "pagina"), patch.object(P, "TEMPO_MINIMO_PEDIR", 0),
                 patch.object(A, "ENDERECO_PUBLICO", ""), patch.object(D, "_marca", return_value="-"),
                 patch.object(D, "unidade", side_effect=lambda s, p, **_: self.chamadas.append(("unidade", s, p)) or {"u": s, "p": p}),
                 patch.object(D, "comparativo", side_effect=lambda s, **_: self.chamadas.append(("comp", list(s))) or {"c": 1}),
                 patch.object(D, "geral", side_effect=lambda **_: self.chamadas.append(("geral",)) or {"g": 1}),
                 patch.object(P, "enviar_telegram", side_effect=lambda c, t, l: self.enviados.append((c, t, l)) or True)]
        for p in fakes:
            p.start()
            self.addCleanup(p.stop)
        D._CACHE.clear()
        (self.d / "pagina").mkdir()
        (self.d / "pagina" / "index.html").write_text("<html>oi</html>")
        self.srv = P.servir(0)
        self.porta = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close()))

    def req(self, metodo, caminho, corpo=None, cookie=None, cab=None, bruto=None):
        c = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=10)
        h = dict(cab or {})
        if cookie:
            h["Cookie"] = f"{P.COOKIE}={cookie}"
        if corpo is not None:
            bruto = json.dumps(corpo).encode()
            h["Content-Type"] = "application/json"
        c.request(metodo, caminho, body=bruto, headers=h)
        r = c.getresponse()
        dados = r.read()
        c.close()
        return r, dados

    def sessao_de(self, chat=11):
        return A._abrir_sessao({"chat": chat})

    def sessao_convidado(self, papel):
        c = A.criar_convite("Fulano", papel)
        return A.entrar_por_convite(c["token"] if isinstance(c, dict) else c, "1.1.1.1", "x", lambda t: None)


class TestPainelServico(Base):
    def test_acervo_indisponivel_retorna_503_sem_gerar_dados(self):
        with patch.object(P.sei_visibilidade, "_assinatura_coletas", side_effect=OSError("coleta concorrente")):
            r, dados = self.req("GET", "/painel/api/geral", cookie=self.sessao_de())
        self.assertEqual(r.status, 503)
        self.assertIn("Tente novamente", json.loads(dados)["erro"])
        self.assertFalse(self.chamadas)

    def test_sessao_de_9_horas_atras_401_e_cookie_limpo(self):
        from datetime import datetime, timedelta
        t = A._abrir_sessao({"chat": 11}, datetime.now() - timedelta(hours=9))
        r, _ = self.req("GET", "/painel/api/eu", cookie=t)
        self.assertEqual(r.status, 401)
        self.assertIn("Max-Age=0", r.getheader("Set-Cookie"))

    def test_ip_ignora_cf_e_usa_ultimo_do_xff(self):
        self._pedido(cab={"CF-Connecting-IP": "9.9.9.9"})
        self._pedido("s1", cab={"X-Forwarded-For": "1.2.3.4, 5.6.7.8"})
        ips = [json.loads(x)["ip"] for x in (self.d / "acessos.jsonl").read_text().splitlines() if '"acao": "pedido"' in x]
        self.assertEqual(ips, ["127.0.0.1", "5.6.7.8"])

    def test_limite_do_pedir_nao_espera(self):
        import time
        for _ in range(3):
            self._pedido()
        with patch.object(P, "TEMPO_MINIMO_PEDIR", 2):
            t = time.monotonic()
            r, d = self.req("POST", "/painel/api/pedir", {"matricula": "d1"})
            self.assertEqual(json.loads(d)["situacao"], "limite")
            self.assertLess(time.monotonic() - t, 1.5)

    def test_link_direto_get_nao_consome_e_post_entra(self):
        t = A.criar_link_direto(12)["token"]
        r, d = self.req("GET", f"/painel/entrar?t={t}")
        self.assertEqual(r.status, 200)
        self.assertIn(b"Entrar no Painel do J", d)
        self.assertIn(b'action="/painel/entrar"', d)
        r, _ = self.req("POST", "/painel/entrar", bruto=f"t={t}".encode())
        self.assertEqual(r.status, 302)
        self.assertEqual(r.getheader("Location"), "/painel/")
        cookie = r.getheader("Set-Cookie")
        for marca in (f"{P.COOKIE}=", "HttpOnly", "Secure", "SameSite=Strict", "Path=/painel"):
            self.assertIn(marca, cookie)
        self.assertEqual(r.getheader("X-Frame-Options"), "DENY")
        self.assertEqual(self.req("GET", "/painel/api/eu", cookie=cookie.split(";")[0].split("=", 1)[1])[0].status, 200)

    def test_link_direto_usado_ou_invalido(self):
        t = A.criar_link_direto(12)["token"]
        self.req("POST", "/painel/entrar", bruto=f"t={t}".encode())
        r, d = self.req("POST", "/painel/entrar", bruto=f"t={t}".encode())
        self.assertEqual(r.status, 403)
        self.assertIn("já foi usado ou venceu".encode(), d)
        self.assertIsNone(r.getheader("Set-Cookie"))
        self.assertEqual(self.req("POST", "/painel/entrar", bruto=b"t=nada")[0].status, 403)

    def test_link_direto_corpo_grande_413(self):
        self.assertEqual(self.req("POST", "/painel/entrar", bruto=b"t=" + b"x" * 5000)[0].status, 413)

    def test_link_direto_get_escapa(self):
        _, d = self.req("GET", "/painel/entrar?t=%22%3E%3Cscript%3E")
        self.assertNotIn(b"<script>", d)

    def test_convite_get_nao_consome_e_post_entra(self):
        c = A.criar_convite("Fulano", "prefeito")["token"]
        r, d = self.req("GET", f"/painel/convite?t={c}")
        self.assertEqual(r.status, 200)
        self.assertIn(b'method="post"', d)
        self.assertIsNone(r.getheader("Set-Cookie"))
        r, _ = self.req("POST", "/painel/convite", bruto=f"t={c}".encode())
        self.assertEqual((r.status, r.getheader("Location")), (302, "/painel/"))
        self.assertIn("HttpOnly", r.getheader("Set-Cookie"))
        self.assertEqual(self.req("POST", "/painel/convite", bruto=b"t=" + b"x" * 5000)[0].status, 413)

    def test_head_e_503_trazem_cabecalhos(self):
        r, _ = self.req("HEAD", "/painel/")
        self.assertEqual(r.getheader("X-Frame-Options"), "DENY")
        sem = threading.BoundedSemaphore(1)
        sem.acquire()
        with patch.object(P, "_CONEXOES", sem), patch.object(P, "ESPERA_CONEXAO", 0.1):
            r, _ = self.req("GET", "/painel/")
        self.assertEqual((r.status, r.getheader("X-Frame-Options"), r.getheader("Cache-Control")), (503, "DENY", "no-store"))

    def test_erro_ao_montar_dados_500(self):
        t = self.sessao_de(11)
        with patch.object(D, "geral", side_effect=OSError("x")):
            r, d = self.req("GET", "/painel/api/geral", cookie=t)
        self.assertEqual((r.status, json.loads(d)["erro"]), (500, "Não consegui montar os números agora."))

    def test_caminho_sem_prefixo_painel_e_tolerado(self):
        # o Funnel pode tirar o prefixo /painel antes de chegar aqui
        self.assertEqual(self.req("GET", "/api/eu")[0].status, 401)
        self.assertEqual(self.req("GET", "/painel/api/eu")[0].status, 401)
        (self.d / "pagina" / "painel.css").write_text("body{}")
        self.assertEqual(self.req("GET", "/painel.css")[0].status, 200)

    def test_sem_sessao_ou_vencida_401(self):
        for rota in ("eu", "geral", "comparativo", f"unidade?sigla={PROPRIA}"):
            r, _ = self.req("GET", f"/painel/api/{rota}")
            self.assertEqual(r.status, 401, rota)
            r, _ = self.req("GET", f"/painel/api/{rota}", cookie="token-que-nao-existe")
            self.assertEqual(r.status, 401, rota)
        self.assertEqual(self.chamadas, [])

    def test_diretor_so_a_propria_unidade(self):
        t = self.sessao_de(11)
        r, _ = self.req("GET", f"/painel/api/unidade?sigla={OUTRA}", cookie=t)
        self.assertEqual(r.status, 403)
        self.assertEqual(self.chamadas, [])
        r, d = self.req("GET", f"/painel/api/unidade?sigla={PROPRIA}", cookie=t)
        self.assertEqual((r.status, json.loads(d)["p"]), (200, False))

    def test_servidor_sem_pessoas(self):
        r, d = self.req("GET", f"/painel/api/unidade?sigla={PROPRIA}", cookie=self.sessao_de(12))
        self.assertEqual((r.status, json.loads(d)["p"]), (200, False))
        r, _ = self.req("GET", "/painel/api/comparativo", cookie=self.sessao_de(12))
        self.assertEqual(r.status, 403)

    def test_prefeito_recusado_em_comparativo_e_unidade(self):
        t = self.sessao_convidado("prefeito")
        self.assertTrue(t)
        self.assertEqual(self.req("GET", "/painel/api/comparativo", cookie=t)[0].status, 403)
        self.assertEqual(self.req("GET", f"/painel/api/unidade?sigla={PROPRIA}", cookie=t)[0].status, 403)
        self.assertEqual(self.req("GET", "/painel/api/geral", cookie=t)[0].status, 200)
        self.assertEqual(self.chamadas, [("geral",)])

    def test_sigla_desconhecida_404_e_estatico_fora_da_lista(self):
        t = self.sessao_de(11)
        self.assertEqual(self.req("GET", "/painel/api/unidade?sigla=XXXX", cookie=t)[0].status, 404)
        for c in ("/painel/../sei_painel.py", "/painel/%2e%2e/sei_painel.py", "/painel/segredo.txt", "/painel/api/nada"):
            self.assertEqual(self.req("GET", c)[0].status, 404, c)
        r, d = self.req("GET", "/painel/")
        self.assertEqual((r.status, d), (200, b"<html>oi</html>"))
        self.assertEqual(self.req("GET", "/painel/painel.css")[0].status, 404)    # na lista, mas ausente

    def test_cookie_e_cabecalhos(self):
        A.pedir_codigo  # noqa
        pedido = self._pedido_autorizado()
        r, _ = self.req("GET", f"/painel/api/espera?pedido={pedido}")
        ck = r.getheader("Set-Cookie")
        for parte in (f"{P.COOKIE}=", "HttpOnly", "Secure", "SameSite=Strict", "Path=/painel", "Max-Age=28800"):
            self.assertIn(parte, ck)
        for k, v in (("X-Robots-Tag", "noindex"), ("X-Frame-Options", "DENY"), ("Cache-Control", "no-store"),
                     ("Referrer-Policy", "no-referrer")):
            self.assertEqual(r.getheader(k), v)
        self.assertIn("default-src 'self'", r.getheader("Content-Security-Policy"))
        self.assertIn("X-Robots-Tag", dict(self.req("GET", "/painel/nada")[0].getheaders()))

    def _geral_completo(self):
        return {"unidades": 2, "processos_acompanhados": 1234, "prioridade_alta": 5, "documentos_lidos": 9876,
                "analises_feitas": 10, "minutas_preparadas": 3, "entradas_mes": 7, "saidas_mes": 8,
                "dias_medianos_na_unidade": 4.5, "desde": {"DIRPPO": "2026-10-20", "GEREST": "2026-11-01"},
                "lido_em": "2026-11-19T07:30:00",
                "vazou": [{"nome": "Fulano <b>Tal</b>", "processo": "26.18.000003671-0"}]}

    def test_apresentacao_so_administrador(self):
        for chat in (11, 12):
            self.assertEqual(self.req("GET", "/painel/api/apresentacao", cookie=self.sessao_de(chat))[0].status, 403)
        self.assertEqual(self.req("GET", "/painel/api/apresentacao")[0].status, 401)
        self.assertEqual(self.req("GET", "/painel/api/apresentacao", cookie=self.sessao_convidado("prefeito"))[0].status, 403)
        self.assertEqual(self.chamadas, [])

    def test_apresentacao_arquivo_unico_sem_nomes(self):
        import re
        with patch.object(P, "PAGINA", Path(P.__file__).parent / "painel"), \
                patch.object(D, "geral", side_effect=self._geral_completo):
            r, d = self.req("GET", "/painel/api/apresentacao", cookie=self.sessao_de(13))
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Content-Type"), "text/html; charset=utf-8")
        self.assertRegex(r.getheader("Content-Disposition"), r'^attachment; filename="painel-ja-sei-\d{4}-\d\d-\d\d\.html"$')
        self.assertEqual(r.getheader("X-Frame-Options"), "DENY")
        t = d.decode()
        self.assertRegex(t, r"Gerado em \d\d/\d\d/\d{4}, às \d\d:\d\d")
        self.assertIn("19/11/2026, às 07:30", t)
        self.assertIn("1.234", t)
        self.assertIn("4,5", t)
        self.assertIn('lang="pt-BR"', t)
        self.assertIn('<meta name="robots" content="noindex">', t)
        self.assertIn("O que é o Já SEI!", t)   # cartões tirados do index.html pelo marcador titulo-bloco
        self.assertNotIn("<script", t)
        self.assertNotIn("http", t)
        for ref in re.findall(r'(?:src|href)="([^"]*)"', t):
            self.assertTrue(ref.startswith(("data:", "#")), ref)
        for proibido in ("Dora", "Sena", "Ada", "Fulano", "26.18.000003671-0"):
            self.assertIsNone(re.search(r"\b" + re.escape(proibido) + r"\b", t), proibido)   # \b: base64 e CSS têm "Ada" solto
        acessos = [json.loads(x) for x in (self.d / "acessos.jsonl").read_text().splitlines()]
        self.assertEqual([a["acao"] for a in acessos if a["acao"] == "apresentacao"], ["apresentacao"])

    def _pedido(self, mat="d1", ua="teste", cab=None):
        r, d = self.req("POST", "/painel/api/pedir", {"matricula": mat}, cab={"User-Agent": ua, **(cab or {})})
        self.assertEqual(r.status, 200)
        return json.loads(d)["pedido"]

    def _pedido_autorizado(self):
        pedido = self._pedido()
        link = self.enviados[-1][2].split("t=")[1]
        self.assertTrue(A.autorizar_link(link))
        return pedido

    def test_get_autorizar_nao_autoriza_e_post_autoriza(self):
        pedido = self._pedido(ua="<b>x</b>")
        self.assertTrue(self.enviados[-1][2].startswith("http://127.0.0.1:8789/painel/autorizar?t="))
        link = self.enviados[-1][2].split("t=")[1]
        r, d = self.req("GET", f"/painel/autorizar?t={link}")
        self.assertEqual(r.status, 200)
        self.assertIn(b"&lt;b&gt;x&lt;/b&gt;", d)
        self.assertNotIn(b"<b>x</b>", d)
        self.assertEqual(json.loads(self.req("GET", f"/painel/api/espera?pedido={pedido}")[1])["situacao"], "aguardando")
        r, d = self.req("POST", "/painel/autorizar", bruto=f"t={link}".encode())
        self.assertEqual(r.status, 200)
        self.assertIn("outro aparelho".encode(), d)
        r, d = self.req("GET", f"/painel/api/espera?pedido={pedido}")
        self.assertEqual(json.loads(d)["situacao"], "autorizado")
        self.assertTrue(r.getheader("Set-Cookie"))

    def test_codigo_certo_da_cookie_e_errado_401(self):
        errado = self._pedido()
        self.assertEqual(self.req("POST", "/painel/api/codigo", {"pedido": errado, "codigo": "abcdef"})[0].status, 401)
        pedido = self._pedido()
        codigo = self.enviados[-1][1].split("Código: ")[1][:6]
        r, _ = self.req("POST", "/painel/api/codigo", {"pedido": pedido, "codigo": codigo})
        self.assertIn("HttpOnly", r.getheader("Set-Cookie"))

    def test_matricula_desconhecida_mesma_resposta_nada_enviado(self):
        self._pedido("nao-existe")
        self.assertEqual(self.enviados, [])

    def test_pedir_espera_o_tempo_minimo(self):
        import time
        with patch.object(P, "TEMPO_MINIMO_PEDIR", 0.4):
            t = time.monotonic()
            self._pedido("nao-existe")
            self.assertGreaterEqual(time.monotonic() - t, 0.4)

    def test_corpo_grande_413_e_json_invalido_400(self):
        for rota in ("pedir", "codigo", "sair"):
            r, _ = self.req("POST", f"/painel/api/{rota}", bruto=b"x" * 5000)
            self.assertEqual(r.status, 413, rota)
        r, _ = self.req("POST", "/painel/autorizar", bruto=b"t=" + b"x" * 5000)
        self.assertEqual(r.status, 413)
        self.assertEqual(self.req("POST", "/painel/api/pedir", bruto=b"{nao json")[0].status, 400)
        self.assertEqual(self.req("POST", "/painel/api/pedir", bruto=b"[1]")[0].status, 400)

    def test_nona_conexao_recebe_503(self):
        sem = threading.BoundedSemaphore(1)
        sem.acquire()
        with patch.object(P, "_CONEXOES", sem), patch.object(P, "ESPERA_CONEXAO", 0.1):
            self.assertEqual(self.req("GET", "/painel/")[0].status, 503)

    def test_acesso_registrado_com_camada_e_unidade(self):
        t = self.sessao_de(11)
        self.req("GET", f"/painel/api/unidade?sigla={PROPRIA}", cookie=t)
        self.req("GET", "/painel/api/geral", cookie=t)
        linhas = [json.loads(x) for x in (self.d / "acessos.jsonl").read_text().splitlines() if '"consulta"' in x]
        self.assertEqual([(x["quem"], x["camada"], x["unidade"], x["ip"]) for x in linhas],
                         [("d1", 3, PROPRIA, "127.0.0.1"), ("d1", 1, None, "127.0.0.1")])

    def test_so_admin_usa_cache_com_siglas(self):
        with patch.object(D, "em_cache", side_effect=lambda c, f, **k: f()) as em:
            for chat in (11, 13):
                token = self.sessao_de(chat)
                self.req("GET", f"/painel/api/unidade?sigla={PROPRIA}", cookie=token)
                self.req("GET", "/painel/api/geral", cookie=token)
        self.assertEqual([c.kwargs["siglas"] for c in em.call_args_list], [[PROPRIA], SIGLAS])

    def test_sair_encerra_sessao(self):
        t = self.sessao_de(11)
        r, _ = self.req("POST", "/painel/api/sair", {}, cookie=t)
        self.assertIn("Max-Age=0", r.getheader("Set-Cookie"))
        self.assertEqual(self.req("GET", "/painel/api/eu", cookie=t)[0].status, 401)

    def test_eu_devolve_nome_e_permissoes(self):
        r, d = self.req("GET", "/painel/api/eu", cookie=self.sessao_de(11))
        j = json.loads(d)
        self.assertEqual((j["nome"], j["permissoes"]["camadas"]), ("Dora", [1, 2, 3]))
        self.assertNotIn("papel", j)
        self.assertEqual(j["nomes"], {PROPRIA: sei_unidades.perfis()[PROPRIA]["nome"]})   # só as unidades que vê

    def test_eu_do_convidado_traz_o_papel_com_acento(self):
        for papel, rotulo in (("secretario", "Secretário"), ("prefeito", "Prefeito")):
            j = json.loads(self.req("GET", "/painel/api/eu", cookie=self.sessao_convidado(papel))[1])
            self.assertEqual((j["nome"], j["papel"]), ("Fulano", rotulo))

    def test_convite_invalido_403(self):
        self.assertEqual(self.req("POST", "/painel/convite", bruto=b"t=nada")[0].status, 403)


if __name__ == "__main__":
    unittest.main()
