"""Regressões da auditoria 2026-12-22 — lote 11."""
import base64
import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import sei_bot  # noqa: F401
import sei_unidades as U
from jasei import (
    analise as AN,
    antigravity as AG,
    contas_claude as CC,
    menu as M,
    nucleo as N,
    pensar as PJ,
    pensar_modelos as PM,
    pensar_ponto as PZ,
    rotinas as RT,
    usuarios as US,
)
from jasei.ia import admin, catalogo as C, cotas, descoberta as DE, historico as H, onboarding as O, perfis, piloto as P

D = "25180000030750"
NUM = "25.18.000003075-0"
AGORA = datetime(2026, 12, 10, 3)
GEM = "Gemini Models"
OUT = "Claude and GPT models"


def _uso(t, janela=0.10):
    return {
        "janela": janela,
        "semana": 0.05,
        "janela_vira": t + timedelta(hours=3),
        "semana_vira": t + timedelta(days=3),
        "lido_em": t,
        "valida": True,
        "motivo": "",
    }


def _perfil_ag(pasta, nome):
    cli = pasta / "antigravity-cli"
    (cli / "log").mkdir(parents=True, exist_ok=True)
    (cli / AG.ARQ_CREDENCIAL_AGY).write_text("simulado", encoding="utf-8")
    (cli / "log" / "cli.log").write_text(f"authenticated successfully as <{nome}@example.test>\n", encoding="utf-8")


def _perfil_cc(casa, pasta, nome):
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / ".credentials.json").write_text("{}", encoding="utf-8")
    onde = casa if nome == "conta1" else pasta
    (onde / ".claude.json").write_text(
        json.dumps({"oauthAccount": {"emailAddress": f"{nome}@example.test"}}), encoding="utf-8"
    )


class AuditoriaLote11(unittest.TestCase):
    def duble(self, obj, nome, **kw):
        return self.enterContext(patch.object(obj, nome, **kw))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        raiz = Path(tmp.name)
        self.base = raiz / "base"
        self.casa = raiz / "home"
        (self.base / "estado").mkdir(parents=True)
        self.privado = self.base / "privado"
        self.privado.mkdir(parents=True)

        self.duble(N, "BASE", new=self.base)
        self.duble(N, "PRIVADO", new=self.privado)
        self.duble(N, "CHAT_ID", new=999)
        self.duble(N, "ATUAL", new=SimpleNamespace(chat=999, msg_id=None, pedido_admin=True))
        self.duble(N, "ESPERAS", new={})
        self.duble(N, "evento")
        self.duble(N, "registrar")
        self.enterContext(patch.dict(N.KILL, ativo=False))
        self.duble(U, "BASE", new=self.base)
        self.enterContext(U.usar("GEREST"))
        self.duble(CC.Path, "home", return_value=self.casa)
        self.duble(CC, "arq", return_value=self.privado / "perfis.json")
        self.duble(perfis.Path, "home", return_value=self.casa)
        self.duble(perfis, "_APLICADAS_AG", new=set())
        O._SESSOES.clear()
        O._DESFAZER.clear()
        self.enterContext(patch.object(P, "_DEBITOS", {}))
        self.enterContext(patch.object(P, "_RESERVAS", {}))
        self.enterContext(patch.object(P, "_POR_IDENT", {}))
        self.enterContext(patch.object(P, "_BLOQUEIOS", {}))
        P.marcar_reinicio()

        ag_base = {
            "agy": dict(tipo="agy", nome="Gemini 1", bin=self.casa / ".local/bin/agy", home=self.casa,
                        estado_cli=self.casa / ".gemini", modelo="Gemini Hydrogen (High)", ligada=True),
            "agy2": dict(tipo="agy", nome="Gemini 2", bin=self.casa / ".local/bin/agy", home=self.casa / ".agy-conta2",
                         estado_cli=self.casa / ".agy-conta2/.gemini", modelo="Gemini Neon (High)", ligada=True),
            "codex": dict(tipo="codex", nome="Codex", bin=self.casa / ".local/bin/codex", home=self.casa,
                          estado_cli=self.casa / ".codex", modelo="gpt-6.2-sol", ligada=True),
            "codex2": dict(tipo="codex", nome="Codex 2", bin=self.casa / ".local/bin/codex", home=self.casa,
                           estado_cli=self.casa / ".codex-conta2", modelo="gpt-6.2-astra", ligada=True),
        }
        self.enterContext(patch.dict(AG.CONTAS, ag_base, clear=True))
        for nome, caminho in CC.PADRAO:
            _perfil_cc(self.casa, self.casa / caminho[2:], nome)
        CC.ler(criar=True)
        for nome, reg in AG.CONTAS.items():
            pasta = reg["estado_cli"]
            if reg["tipo"] == "agy":
                _perfil_ag(pasta, nome)
            else:
                pasta.mkdir(parents=True, exist_ok=True)
                email = json.dumps({"email": f"{nome}@example.test"}).encode()
                valor = "x." + base64.urlsafe_b64encode(email).decode().rstrip("=") + ".x"
                (pasta / "auth.json").write_text(json.dumps({"tokens": {"id_token": valor}}), encoding="utf-8")
        C.gravar({**deepcopy(C.PADRAO), "gemini_desligadas_migradas": True})
        US.gravar_usuarios({
            "usuarios": {
                str(chat): {"nivel": "servidor", "lotacao": "GEREST", "nome": "Teste"}
                for chat in (125, 126)
            }
        })
        self.pasta = self.base / "caixa" / "2026-12-10" / NUM
        self.dados()
        self.duble(PZ.CM, "unidades_coletadas", return_value=["GEREST"])
        self.duble(P, "_renovar_sonda", return_value=None)
        self.uso = self.duble(
            cotas, "leituras", side_effect=lambda agora=None: {c: _uso(agora or datetime.now()) for c in C.PADRAO["contas"]}
        )
        self.fila = self.base / PM.ARQ_A_CONFERIR
        self.arq = PZ._caminho_conferido(D)
        self.api = self.duble(N, "api", return_value={"ok": True, "result": {"message_id": 42}})

    def dados(self, classe="Obras"):
        N._gravar_json_atomico(
            self.pasta / "dados.json",
            {"numero": NUM, "classificacao": classe, "acesso_coletado": "publico", "acesso_restrito": False, "andamentos": []},
        )

    def _relatorio(self):
        N.ATUAL.chat = 999
        reg = {
            "procede": "não",
            "motivo": "anterior",
            "correcao_proposta": "",
            "em": datetime.now().isoformat(),
            "pontos": [{"chat": 125, "nome": "Teste", "fala": "questão", "resposta": "resposta"}],
        }
        N._gravar_json_atomico(self.arq, reg)
        self.assertEqual(PZ.relatorio_da_manha(), 1)

    def _iniciar_ponto(self, fala="Dúvida", chat=125):
        N.ATUAL.chat = chat
        hist = PJ._carregar_para_turno(chat, D)
        PJ._gravar_turno(chat, D, fala, "Resposta", "Questão", None, hist, set())
        cfg = C.ler()
        cfg["camadas"]["ponta"] = ["astra63", "neon", "hydrogen"]
        C.gravar(cfg)
        self.executor = self.duble(
            AG, "executar_tarefa", return_value=("", {"parecer.json": '{"procede":"sim","motivo":"confere"}'})
        )

    def _botoes(self):
        linhas = json.loads(self.api.call_args.args[1]["reply_markup"])["inline_keyboard"]
        return [b["callback_data"] for linha in linhas for b in linha]

    def _clicar(self, opcao, msg=77):
        self.assertIn("gia:" + opcao, self._botoes())
        admin.tratar_botao(opcao, msg)

    def _cadastrar(self, conta="conta4", dias=0, modelos=(), so_ponta=False):
        self.hora = self.duble(O, "_agora_dt", return_value=AGORA)
        self.duble(O, "_sondar_cota", return_value={"sessao_pct": 0.1, "semana_pct": 0.05})
        if conta == "conta4":
            _perfil_cc(self.casa, self.casa / ".claude-conta4", conta)
        else:
            _perfil_ag(self.casa / ".agy-conta3" / ".gemini", conta)
            self.duble(DE, "descobrir_perfil", return_value=list(modelos))
        admin.tratar_botao("nc:ini", 77)
        for op in ("esc:0", "ok1", "p3", "p4a", "cap:1.0"):
            self._clicar("nc:" + op)
        for i, m in enumerate(O._SESSOES[999]["modelos_draft"]):
            if so_ponta and m["chave"] == "sonnet":
                for camada in ("padrao", "ponta"):
                    self._clicar(f"nc:mc:{i}:{camada}")
            self._clicar(f"nc:mp:{i}")
        self._clicar(f"nc:tst:{dias}")
        self._clicar("nc:salvar")
        return C.ler()

    def _decidir(self, tarefa, t, conta, modelo):
        d = P.decidir(tarefa, interativo=False, agora=t, restricoes={"contas": [conta], "modelos": [modelo]})
        if d["ok"]:
            try:
                P.preparar_tentativa(d, agora=t)
            finally:
                P.liberar(d["ident"])
        return d

    def test_11_01_validacao_bloqueia_referencia_restrita_com_sublinhado(self):
        oculto = "25180000039803"
        N._gravar_json_atomico(self.base / "estado" / f"{oculto}.json", {"numero": oculto, "acesso_coletado": "restrito"})
        self.assertFalse(US.pode_ver_processo(125, oculto))
        self._relatorio()
        PZ.tratar_botao(f"a:{D}", 42)
        detalhe = "Decisão reservada em 25_18_000003980_3"
        self.assertTrue(M.responder_pergunta(detalhe))
        self.api.reset_mock()
        PZ.tratar_botao(f"an:{D}", 42)
        enviados = [
            c for c in self.api.call_args_list
            if c.args[0] == "sendMessage" and c.args[1]["chat_id"] == 125 and detalhe in c.args[1]["text"]
        ]
        self.assertEqual(enviados, [])

    def test_11_02_limpeza_remove_cpf_separado_por_espacos(self):
        cpf = "CPF 123 456 789 01"
        self._iniciar_ponto(f"{cpf} e CNPJ 63.777.307/0001-13 processo 25.18.000003075-0")
        PM.ouvir(D, 42)
        self.assertEqual(self.executor.call_count, 3)
        for call in self.executor.call_args_list:
            prompt = call.args[3]
            self.assertNotIn("123 456 789 01", prompt)
            for grupo in ("123", "456", "789", "01"):
                self.assertNotIn(f"CPF {grupo}", prompt)
            self.assertIn("63.777.307/0001-13", prompt)
            self.assertIn("25.18.000003075-0", prompt)

    def test_11_03_falha_ao_gravar_fila_permite_retomar_sem_duplicar(self):
        self._iniciar_ponto()
        substituir = os.replace

        def falhar_fila(origem, destino, *a, **kw):
            if Path(destino) == self.fila:
                raise OSError("falha simulada")
            return substituir(origem, destino, *a, **kw)

        with patch.object(os, "replace", side_effect=falhar_fila), self.assertRaises(OSError):
            PM.ouvir(D, 42)
        PM.ouvir(D, 42)
        pontos = PM._ler_json(self.fila)[D]["pontos"]
        self.assertEqual(len(pontos), 1)
        self.assertEqual(PJ.carregar(125, D)["pontos"][0]["estado"], "enviado")

    def test_11_04_nova_conferencia_preserva_resposta_pendente(self):
        self._relatorio()

        def falhar_servidor(metodo, dados, **kw):
            if dados["chat_id"] == 125:
                raise OSError("simulação")
            return {"result": {"message_id": 43}}

        self.api.side_effect = falhar_servidor
        PZ.tratar_botao(f"s:{D}", 42)
        self.api.side_effect = None
        self._iniciar_ponto(chat=126)
        PM.ouvir(D, 42)
        self.duble(AN, "dentro_da_rotina", return_value=True)
        self.executor.return_value = ('{"procede":"não","motivo":"segunda"}', {})
        self.assertEqual(PZ.conferir_pontos_da_noite(), 0)
        depois = PM._ler_json(self.arq)
        self.assertEqual(depois["resposta_pendente"]["chats"], [125])
        self.assertEqual(len(PM._ler_json(self.fila)[D]["pontos"]), 1)

    def test_11_05_cadastro_atribui_grupo_certo_para_claude_e_gpt_no_agy(self):
        nomes = ("Claude 4 Sonnet", "GPT-5")
        cfg = self._cadastrar("agy3", modelos=nomes)
        for nome in nomes:
            chave = next(k for k, m in cfg["modelos"].items() if m["id_cli"] == nome)
            self.assertEqual(cotas.chave_grupo(cfg, "agy3", chave)[2], OUT)
        # Registro antigo com grupo errado também é corrigido ao ler o catálogo.
        chave_claude = next(k for k, m in cfg["modelos"].items() if m["id_cli"] == "Claude 4 Sonnet")
        cfg["modelos"][chave_claude]["grupo"] = GEM
        C.gravar(cfg)
        self.assertEqual(cotas.chave_grupo(C.ler(), "agy3", chave_claude)[2], OUT)

    def test_11_06_camada_de_uma_conta_nao_altera_ofertas_das_demais(self):
        def sonnets():
            inv = DE.atualizar_inventario(listar=lambda c: [])
            cfg = C.ler()
            return [[c for c, m in C.ofertas(cfg, t, inv) if m == "sonnet"] for t in ("analise", "minuciosa")]

        antes = sonnets()
        self._cadastrar(so_ponta=True)
        depois = sonnets()
        self.assertEqual(depois[0], antes[0])
        self.assertEqual(depois[1], ["conta4"])

    def test_11_07_conta_em_teste_continua_restrita_apos_vencimento_ate_liberar(self):
        cfg = self._cadastrar(dias=1)
        prazo = datetime.fromisoformat(cfg["contas"]["conta4"]["teste_ate"])
        DE.atualizar_inventario(listar=lambda c: [])
        self.uso.side_effect = lambda t: {"conta4": _uso(t, 0.71)}
        depois = prazo + timedelta(seconds=1)
        self.assertFalse(self._decidir("analise", depois, "conta4", "sonnet")["ok"])
        self.assertFalse(self._decidir("minuciosa", depois, "conta4", "opus")["ok"])
        admin.tratar_botao("nc:lib:conta4", 77)
        self.assertTrue(self._decidir("analise", depois, "conta4", "sonnet")["ok"])

    def test_11_08_falha_envio_relatorio_teste_nao_marca_avisado(self):
        self._cadastrar(dias=1)
        self.api.reset_mock()
        self.api.side_effect = [OSError("falha simulada"), {"result": {"message_id": 52}}]
        agora = AGORA + timedelta(days=1)
        RT._ultimo_teste_ia = None
        RT.teste_ia_relogio(agora)
        self.assertNotIn("conta4", O._ler_avisados())
        RT.teste_ia_relogio(agora + timedelta(minutes=16))
        self.assertIn("conta4", O._ler_avisados())
        self.assertEqual(self.api.call_count, 2)

    def test_11_09_desfazer_cadastro_nao_apaga_alteracao_posterior(self):
        self._cadastrar()
        self.hora.return_value = AGORA + timedelta(minutes=5)
        admin.tela(88, agora=self.hora.return_value)
        self._clicar("cam:ponta", 88)
        self._clicar("of:ponta:" + admin._token("conta1/opus"), 88)
        self.assertEqual(C.ler()["ofertas_desligadas"], ["conta1/opus"])
        admin.tratar_botao("nc:desf", 77)
        depois = C.ler()
        self.assertIn("conta1/opus", depois["ofertas_desligadas"])
        self.assertIn("conta4", depois["contas"])

    def test_11_10_modelo_aprovado_entra_na_lista_explicita_da_conta_que_o_anunciou(self):
        self._cadastrar("agy3", modelos=["Gemini Hydrogen (High)"])
        nome = "Gemini 5 Ultra (High)"
        inv = DE.atualizar_inventario(listar=lambda c: ["Gemini Neon (High)"] + ([nome] if c == "agy3" else []))
        admin.tela(77, agora=AGORA)
        token = admin._token(nome)
        self._clicar("apr:" + token)
        self._clicar(f"aprl:{token}:ponta")
        cfg = C.ler()
        chave = next(k for k, m in cfg["modelos"].items() if m["id_cli"] == nome)
        self.assertIn(chave, cfg["contas"]["agy3"]["modelos"])
        self.assertEqual([c for c, m in C.ofertas(cfg, "minuciosa", inv) if m == chave], ["agy3"])

    def test_11_11_recomecar_descarta_pergunta_pendente_antiga(self):
        class Relogio(datetime):
            hora = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)

            @classmethod
            def now(cls, tz=None):
                return cls.hora if tz is None else cls.hora.astimezone(tz)

        self.duble(PJ, "datetime", new=Relogio)
        self.duble(P, "datetime", new=Relogio)
        N.ATUAL.chat = 125
        PJ._gravar_turno(125, D, "Histórico antigo", "Resposta", None, None, PJ._carregar_para_turno(125, D), set())
        self.uso.side_effect = lambda t: {"agy": _uso(t, 0.99)}
        executor = self.duble(AG, "executar_tarefa", return_value=("Resolvido", {}))

        def enviar(texto):
            with patch.object(PJ.threading.Timer, "start"), patch.object(PJ, "JUNTAR_S", 0):
                PJ.receber(texto)
                PJ._temporizadores[125].run()

        PJ.abrir(D)
        enviar("antiga")
        PJ.recomecar(D)
        enviar("nova")
        Relogio.hora += timedelta(hours=4)
        self.uso.side_effect = lambda t: {"agy": _uso(t)}
        PJ._retomar_pendentes(Relogio.hora)
        executor.assert_called_once()
        recebido = executor.call_args.args[3].rsplit("Última mensagem da pessoa:\n", 1)[1]
        self.assertEqual(recebido, "nova")

    def test_11_12_previsao_custo_nao_rele_catalogo_por_oferta(self):
        cfg = C.ler()
        DE.atualizar_inventario(
            listar=lambda c: [m["id_cli"] for m in cfg["modelos"].values() if m["fabricante"] == cfg["contas"][c]["fabricante"]]
        )
        ler = self.duble(C, "ler", wraps=C.ler)
        ident = self.duble(C, "_identidade_conta", wraps=C._identidade_conta)
        contagens = []
        for restricao in ({"contas": ["agy"], "modelos": ["hydrogen"]}, {"contas": ["agy"]}, None):
            ler.reset_mock()
            ident.reset_mock()
            d = P.decidir("analise", interativo=True, agora=AGORA, restricoes=restricao)
            self.assertTrue(d["ok"])
            P.liberar(d["ident"])
            contagens.append((ler.call_count, ident.call_count))
        # As leituras de catálogo/identidade vêm apenas das duas passadas de decisão, não de cada oferta.
        self.assertEqual(contagens[0], contagens[1])
        self.assertEqual(contagens[1], contagens[2])


if __name__ == "__main__":
    unittest.main()
