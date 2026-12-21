"""Revisão geral, 2ª rodada (2026-11-15): correções do sei_bot.py (cada teste falhava antes da correção)."""
import fcntl
import json
import threading
import time
import unittest
from unittest.mock import patch

import sei_bot as B
import sei_unidades as U
from tests.test_rev_bot_correcoes import Base, _Painel, fonte_do_robo


class RotinaEsperaAVaga(Base):
    """A rotina da noite escrevia tarefa.nome por cima de quem estivesse com a vaga."""

    def setUp(self):
        super().setUp()
        p = patch.dict(B.RT.ROTINA, {"em_curso": True})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lambda: B.RT.ROTINA.update(em_curso=False))

    def test_espera_o_pedido_do_usuario_terminar(self):
        self.assertTrue(B.N.tarefa.ocupar("pedido de um usuário"))
        res = {}
        with patch.object(B.AN, "dentro_da_rotina", return_value=True), patch.object(B.time, "sleep", lambda s: time_sleep(0.01)):
            t = threading.Thread(target=lambda: res.update(ok=B.RT.ocupar_na_rotina("análise da caixa")))
            t.start()
            time_sleep(0.2)
            self.assertTrue(t.is_alive())                         # esperando, sem tomar a vaga
            self.assertIn("pedido de um usuário", B.N.tarefa.nome)
            B.N.tarefa.liberar()
            t.join(5)
        self.assertTrue(res["ok"])
        self.assertIn("análise da caixa", B.N.tarefa.nome)

    def test_noite_acabou_esperando_encerra_sem_atropelar(self):
        B.N.tarefa.ocupar("pedido de um usuário")
        gravado = {}
        with patch.object(B.AN, "dentro_da_rotina", return_value=False), \
                patch.object(B.RT, "gravar_rotina", lambda **k: gravado.update(k)):
            self.assertFalse(B.RT.ocupar_na_rotina("rotina da noite"))
        self.assertIn("pedido de um usuário", B.N.tarefa.nome)
        self.assertEqual(gravado.get("em_curso"), False)
        self.assertTrue(any("próxima noite" in t for t in self.enviadas))

    def test_rotina_continuar_nao_toma_a_vaga(self):
        B.N.tarefa.ocupar("pedido de um usuário")
        with patch.object(B.AN, "dentro_da_rotina", return_value=False), patch.object(B.RT, "gravar_rotina", lambda **k: None), \
                patch.object(B.AN, "revisar_saidas", side_effect=AssertionError("rodou por cima")), \
                patch.object(B.RT, "aprofundar_ate_o_fim", side_effect=AssertionError("rodou por cima")):
            B.RT.rotina_continuar()
        self.assertIn("pedido de um usuário", B.N.tarefa.nome)

    def test_fonte_sem_escrita_direta_do_nome_na_rotina(self):
        fonte = fonte_do_robo()
        self.assertNotIn('tarefa.nome, tarefa.inicio, tarefa.parar = "análise da caixa"', fonte)
        self.assertNotIn('tarefa.nome, tarefa.inicio, tarefa.parar = "rotina da noite"', fonte)


time_sleep = time.sleep          # o sleep verdadeiro, para os testes que trocam B.time.sleep


class SegundoRascunho(Base):
    """"Criar no SEI" continuava disponível depois de criado e criava outro documento no processo."""

    def _minuta(self, status):
        m = {"id": "26180000011112_1", "numero": "26.18.000001111-2", "tipo": "Despacho", "tipo_sei": "Despacho",
             "modo": "redigir", "status": status, "texto": "texto A", "nivel_acesso": "Público", "versoes": [],
             "documento_sei": "Despacho 123 (9999)", "numero_sei": "9999"}
        if status == "aprovada":
            m.pop("numero_sei")
            m.pop("documento_sei")
            B.RD.MI.aprovar(m)
            B.RD.MI.preparar_confirmacao(m, B.N.chat_atual())
        B.RD.gravar_minuta(m)
        return m

    def test_minuta_ja_criada_nao_cria_de_novo(self):
        self._minuta("no_sei")
        with patch.object(B.N, "rodar_em_segundo_plano", side_effect=AssertionError("criou de novo")), \
                patch.object(B.SC, "modo_chrome", lambda: "visivel"), \
                patch.object(B.N, "modulo_resumo", lambda: type("R", (), {
                    "formatar_numero": staticmethod(lambda d: "26.18.000001111-2")})):
            B.RD.preparar_no_sei("criar", "26180000011112", "26180000011112_1")
        self.assertTrue(any("já foi criado no SEI" in t for t in self.enviadas))

    def test_minuta_aprovada_continua_criando(self):
        m = self._minuta("aprovada")
        chamou = []
        with patch.object(B.N, "rodar_em_segundo_plano", lambda *a, **k: chamou.append(a[1])), \
                patch.object(B.SC, "modo_chrome", lambda: "visivel"), \
                patch.object(B.N, "modulo_resumo", lambda: type("R", (), {
                    "formatar_numero": staticmethod(lambda d: "26.18.000001111-2")})):
            B.RD.preparar_no_sei("criar", "26180000011112", "26180000011112_1", m["confirmacao_criar"]["token"])
        self.assertEqual(len(chamou), 1)
        self.assertIn("criar", chamou[0])


class NavegadorEmUso(Base):
    """Trocar o modo do navegador fechava o Chrome no meio da leitura dos desenhos (que não marca a tarefa)."""

    def test_trava_do_coletor_segura_a_troca_de_modo(self):
        self.assertFalse(B.SC.chrome_em_uso())
        with open(self.tmp / ".sei_caixa.lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertTrue(B.SC.chrome_em_uso())
            with patch.object(B.subprocess, "run", side_effect=AssertionError("fechou o navegador em uso")):
                B.SC.trocar_modo_chrome("visivel")
        self.assertFalse(B.SC.chrome_em_uso())
        self.assertTrue(any(B.N.MSG_NAVEGADOR_OCUPADO in t for t in self.enviadas))


class FilaDeDesconhecidos(Base):
    """Cada chat sem cadastro criava uma fila e uma thread permanentes, sem limite."""

    def test_desconhecidos_dividem_uma_fila(self):
        arq = self.tmp / "usuarios.json"
        arq.write_text(json.dumps({"usuarios": {"555": {"nome": "Ana", "nivel": "servidor"}}}), encoding="utf-8")
        with patch.object(B.US, "ARQ_USUARIOS", arq), patch.dict(B.RO.FILAS, clear=True), \
                patch.object(B.RO, "_trabalhar_fila", lambda f: None):
            for chat in (9001, 9002, 9003, 9004):
                B.RO.despachar({"message": {"chat": {"id": chat}, "text": "oi"}})
            B.RO.despachar({"message": {"chat": {"id": 555}, "text": "oi"}})
            self.assertEqual(sorted(map(str, B.RO.FILAS)), ["555", "sem cadastro"])
            self.assertEqual(B.RO.FILAS["sem cadastro"]["fila"].qsize(), 4)


class PortalIniciando(Base):
    """Robô que cai entre o Salvar e a anotação do número não pode reabrir o pedido sozinho."""

    def test_estado_iniciando_durante_a_criacao_e_volta_se_nada_foi_criado(self):
        import sei_portal
        pasta = self.tmp / "portal" / "fila" / "p1"
        pasta.mkdir(parents=True)
        arq = pasta / "novo.json"
        arq.write_text(json.dumps({"classificacao": []}), encoding="utf-8")
        estados = []

        def anotar(p, **campos):
            if "estado" in campos:
                estados.append(campos["estado"])

        def rodar(args, *a, **k):
            estados.append("<iniciar>")
            return {"ok": False, "sem_gravacao": True, "mensagem": "tipo de processo não encontrado"}
        pedido = {"estado": "recebido", "requerimento": {"empreendimento": "Res. X"}}

        def reservar(p):
            anotar(p, estado="iniciando")
            return pedido
        with patch.object(sei_portal, "ler_pedido", return_value=pedido), \
                patch.object(sei_portal, "reservar_abertura", reservar), \
                patch.object(sei_portal, "anotar", anotar), patch.object(sei_portal, "preparar_abertura", return_value=arq), \
                patch.object(B.SC, "sessao_para_tarefa", return_value=0), patch.object(B.PN, "rodar_preparar", rodar), \
                patch.object(B.SC, "avisar_erro_admin", lambda *a: None):
            B.E.abrir_pedido_do_portal(pasta)
        self.assertEqual(estados, ["iniciando", "<iniciar>", "recebido"])

    def test_pedido_parado_no_meio_avisa_o_administrador_uma_vez(self):
        import sei_portal
        fila = self.tmp / "portal" / "fila"
        (fila / "p1").mkdir(parents=True)
        pedido = {"estado": "iniciando", "requerimento": {"empreendimento": "Res. X", "nome": "Fulano", "processo": ""},
                  "arquivos": {}}
        anotado = {}

        def anotar(p, **campos):
            anotado.update(campos)
            pedido.update(campos)
        with patch.object(sei_portal, "PASTA", self.tmp / "portal"), patch.object(sei_portal, "ler_pedido", lambda p: pedido), \
                patch.object(sei_portal, "anotar", anotar), patch.object(sei_portal, "proximo_da_fila", lambda: None):
            B.E.portal_relogio(None)
            B.E.portal_relogio(None)
        self.assertTrue(anotado.get("avisado_iniciando"))
        self.assertEqual(sum("parado no meio da abertura" in t for t in self.enviadas), 1)


if __name__ == "__main__":
    unittest.main()
