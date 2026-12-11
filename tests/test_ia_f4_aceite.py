"""Aceite conjunto da fase 4 pela fila real da conferência leve."""
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import sei_bot  # noqa: F401
import sei_unidades
from jasei import admissao, analise as AN, antigravity as AG, comandos as CM
from jasei import contas_claude as CC, cota_claude as Q, nucleo as N, rotinas as RT
from jasei.ia import catalogo, cotas, historico, piloto


ABERTURA = datetime(2026, 12, 9, 22, 30)
VIRADA_JANELA = datetime(2026, 12, 10, 1)
VIRADA_SEMANA = VIRADA_JANELA + timedelta(hours=10)
NOITE = "noite 2026-12-09"
PRIMEIRO = "26.18.000000001-1"
SEGUNDO = "26.18.000000002-1"
CONTA = "conta1"
ID_CLI = "claude-opus-aceite"
ESFORCO = "high"
ESTADO_PILOTO = (
    "_RESERVAS", "_DEBITOS", "_POR_IDENT", "_BLOQUEIOS",
    "_GRUPOS_VERIFICADOS", "_SONDAS_ATIVAS", "_PROXIMA_SONDA",
)


class AceiteFase4(unittest.TestCase):
    def trocar(self, obj, nome, valor):
        return self.enterContext(patch.object(obj, nome, valor))

    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.estado = self.base / "estado"
        self.agora = ABERTURA
        self.unidade = sei_unidades.PADRAO
        self.enterContext(sei_unidades.usar(self.unidade))
        self.trocar(sei_unidades, "BASE", self.base)
        self.trocar(N, "BASE", self.base)
        self.trocar(N, "PRIVADO", self.base / "privado")
        self.trocar(N, "ATUAL", threading.local())
        self.trocar(N, "tarefa", N.Tarefa())
        self.trocar(N, "analise_da_fila", N.Tarefa())
        self.trocar(N.FP, "pendentes", [])
        for nome in ("_RESERVAS", "_RECUSAS", "_FALHAS"):
            self.trocar(admissao, nome, getattr(admissao, nome).copy())
        self.enterContext(patch.dict(N.KILL, ativo=False))
        # O degrau de 64% é o da última noite antes da reta final, que começa na virada das 01:00.
        for nome, valor in {
            "ROTINA_ATIVA": True, "ROTINA_HORA": "22:00", "ROTINA_FIM": "06:00",
            "ROTINA_DIAS": (6, 0, 1, 2, 3), "TETO_ULTIMA_NOITE": 0.64,
            "RETA_FINAL_H": 10, "TETO_RETA": 0.90, "TETO_JANELA_NOITE": 0.90,
            "IA_RELER_DEBITO": 0.02, "ANALISE_ATIVA": True, "ANALISAR_APOS_VARREDURA": True,
        }.items():
            self.trocar(N, nome, valor)
        self.trocar(N, "dia_com_expediente", lambda dia: dia.weekday() < 5)

        teste = self

        class Relogio(datetime):
            @classmethod
            def now(cls, tz=None):
                return teste.agora if tz is None else teste.agora.astimezone(tz)

        for modulo in (AN, CC, Q, RT, admissao, cotas, historico, piloto):
            self.trocar(modulo, "datetime", Relogio)
        tempo = Mock(wraps=time)
        tempo.time.side_effect = lambda: self.agora.timestamp()
        for modulo in (AN, N, Q):
            self.trocar(modulo, "time", tempo)

        self.trocar(AN, "ARQ_ROTINA_ESTENDIDA", self.estado / "_rotina_estendida.json")
        for nome in ("ARQ_COTA", "ARQ_CONTA", "PASTA_COTAS"):
            self.trocar(Q, nome, self.estado / getattr(Q, nome).name)
        self.trocar(Q, "AVISAR_CLAUDE", False)
        for nome in ESTADO_PILOTO:
            self.trocar(piloto, nome, getattr(piloto, nome).copy())
        self.trocar(piloto, "_DEBITOS_ID", 0)
        self.trocar(piloto, "_DECIDIR", None)
        self.trocar(RT, "ROTINA", {})
        self.trocar(RT, "_TRAVAS_PROCESSO", {})
        self.reiniciar_memoria()

        self.evento = self.trocar(N, "evento", Mock())
        self.trocar(N, "Painel", Mock(return_value=Mock(chat=1)))
        self.trocar(N, "enviar", Mock(return_value=1))
        self.trocar(N, "em_thread", lambda fn, *args, **kwargs: fn(*args, **kwargs))
        self.trocar(CM, "unidades_coletadas", lambda: [self.unidade])
        self.trocar(CM, "varredura_rodando", lambda: False)
        self.trocar(AN.R, "avisar_pessoal_da_analise", Mock())
        self.trocar(AN, "inscrever_triagens_antigas", Mock())
        self.trocar(RT, "aprofundar_ate_o_fim", Mock(return_value=(0, 0)))
        self.trocar(RT.PZ, "conferir_pontos_da_noite", Mock())
        self.trocar(RT, "manutencao_da_rotina", Mock(return_value=""))

        # Habilita a leitura da retomada, que tem uma proteção própria para unittest.
        self.trocar(RT, "sys", SimpleNamespace(modules={}))
        self.trocar(AG, "ler_uso", Mock(return_value=None))
        self.rodar_externa = self.trocar(AG, "rodar", Mock(side_effect=AssertionError("Conta externa chamada")))
        self.trocar(AN, "achar_claude", lambda: "claude-simulado")
        self.execucoes = []
        self.sondas = []
        self.trocar(subprocess, "Popen", self.simular_analise)
        self.trocar(subprocess, "run", self.simular_comando)

        cfg = catalogo.ler()
        cfg["modelos"]["opus"].update(id_cli=ID_CLI, esforco=ESFORCO)
        catalogo.gravar(cfg)
        piloto.ligar(True)
        self.perfil = self.base / "perfil-conta1"
        N._gravar_json_atomico(self.perfil / ".claude.json", {
            "oauthAccount": {"emailAddress": "conta1@example.test"},
        })
        N._gravar_json_atomico(self.perfil / ".credentials.json", {"claudeAiOauth": {}})
        registro = N.PRIVADO / "contas_claude.json"
        self.trocar(CC, "arq", lambda: registro)
        N._gravar_json_atomico(registro, {
            "perfis": [{"id": CONTA, "dir": str(self.perfil)},
                       {"id": "conta2", "dir": str(self.base / "perfil-conta2")}],
            "ativo": "conta2",
            "gemini_desligadas": [conta for conta in cfg["contas"] if conta != CONTA],
        })
        CC.guardar_uso(CONTA, {
            "sessao_pct": 0.30, "sessao_reinicia": VIRADA_JANELA.isoformat(),
            "semana_pct": 0.48, "semana_reinicia": VIRADA_SEMANA.isoformat(),
            "lido_em": (ABERTURA - timedelta(minutes=1)).isoformat(),
        })

        comando = self.base / ".claude" / "commands" / "analisar-processo.md"
        comando.parent.mkdir(parents=True)
        comando.write_text("Analise o processo e grave analise.json.", encoding="utf-8")
        self.pastas = {}
        for numero in (PRIMEIRO, SEGUNDO):
            pasta = self.base / "caixa" / ABERTURA.date().isoformat() / numero
            N._gravar_json_atomico(pasta / "dados.json", {
                "numero": numero, "andamentos": [], "especificacao": "Loteamento",
            })
            self.pastas[numero] = pasta
        AN.guardar_para_a_noite((PRIMEIRO, SEGUNDO))

    def reiniciar_memoria(self):
        RT.ROTINA.clear()
        RT.ROTINA.update(em_curso=False, ultima="", etapa="", inicio="")
        for nome in ESTADO_PILOTO:
            getattr(piloto, nome).clear()

    def simular_comando(self, cmd, **opcoes):
        if cmd[:2] == [N.PY, "sei_planilha.py"]:
            return subprocess.CompletedProcess(cmd, 0, "")
        self.assertEqual(cmd[:3], ["claude-simulado", "-p", "ok"])
        self.assertIn("stream-json", cmd)
        if opcoes["env"].get("CLAUDE_CONFIG_DIR") != str(self.perfil):
            # O relógio pede a atualização de todos os perfis, inclusive o desligado.
            self.assertEqual(opcoes["env"]["CLAUDE_CONFIG_DIR"], str(self.base / "perfil-conta2"))
            return subprocess.CompletedProcess(cmd, 1, "")
        self.sondas.append((self.agora, piloto._DEBITOS.copy()))
        virou = self.agora > VIRADA_JANELA
        janela = VIRADA_JANELA + timedelta(hours=5) if virou else VIRADA_JANELA
        evento = {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {
            "five_hour": {"utilization": 0.04 if virou else 0.35, "resetsAt": janela.timestamp()},
            "seven_day": {"utilization": 0.65 if virou else 0.63, "resetsAt": VIRADA_SEMANA.timestamp()},
        }}}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(evento))

    def simular_analise(self, cmd, *, cwd, env, **_):
        self.assertEqual(cmd[:2], ["claude-simulado", "-p"])
        self.assertEqual(cwd, self.base)
        numero, = (n for n, pasta in self.pastas.items() if str(pasta) in cmd[2])
        self.execucoes.append((numero, env.get("CLAUDE_CONFIG_DIR"),
                              cmd[cmd.index("--model") + 1], cmd[cmd.index("--effort") + 1]))
        arq = self.pastas[numero] / "analise.json"
        N._gravar_json_atomico(arq, {"pedido": f"Pedido de {numero}", "profundidade": "completa"})
        os.utime(arq, (self.agora.timestamp(), self.agora.timestamp()))
        return SimpleNamespace(returncode=0, poll=lambda: 0, communicate=lambda **_: (
            json.dumps({"type": "result", "result": "Análise concluída", "total_cost_usd": 0.1}), None))

    def ler_historico(self):
        arq = self.estado / "gestao_ia_historico.jsonl"
        return [json.loads(linha) for linha in arq.read_text(encoding="utf-8").splitlines()]

    def conferir_resultado(self, numero):
        arq = self.pastas[numero] / "analise.json"
        dados = json.loads(arq.read_text(encoding="utf-8"))
        self.assertEqual(dados["pedido"], f"Pedido de {numero}")
        self.assertEqual((dados["motor"], dados["modelo"], dados["esforco"]), (CONTA, ID_CLI, ESFORCO))

    def test_pausa_por_cota_e_retoma_o_item_uma_vez_apos_reinicio(self):
        self.assertTrue(piloto.ligado())
        self.assertTrue(cotas.noite(self.agora))
        leitura = cotas.leituras()[CONTA]
        self.assertEqual(leitura["semana"], 0.48)
        self.assertEqual(cotas.tetos(leitura, self.agora, noite=True, interativo=False)["semana"], 0.64)
        RT.gravar_rotina(em_curso=True, ultima=NOITE, etapa="analise", inicio=ABERTURA.isoformat())
        RT.analisar_caixas_na_rotina()

        self.assertEqual(self.execucoes, [(PRIMEIRO, str(self.perfil), ID_CLI, ESFORCO)])
        self.conferir_resultado(PRIMEIRO)
        self.assertFalse((self.pastas[SEGUNDO] / "analise.json").exists())
        self.assertEqual(list(AN.ler_fila_da_noite()), [SEGUNDO])
        (hora_sonda, debitos), = self.sondas
        self.assertEqual(hora_sonda, ABERTURA)
        primeiro, = self.ler_historico()
        self.assertEqual(primeiro["antes"]["semana"], 0.48)
        grupo = ("claude", CONTA, "")
        por_periodo = {periodo: custo for periodo, _, _, custo in debitos[grupo]}
        self.assertEqual(por_periodo, primeiro["custo_previsto"])
        self.assertGreaterEqual(por_periodo["janela"], N.IA_RELER_DEBITO)
        self.assertGreater(0.63 + por_periodo["semana"], 0.64)
        self.assertEqual(cotas.leituras()[CONTA]["semana"], 0.63)
        self.assertFalse(piloto._DEBITOS)
        self.assertFalse(piloto._RESERVAS)
        self.assertFalse(piloto._POR_IDENT)
        self.assertFalse(N.tarefa.ocupada())
        self.assertFalse(N.analise_da_fila.ocupada())
        for numero in (PRIMEIRO, SEGUNDO):
            self.assertFalse(RT.trava_processo(numero).locked())

        ex, rot = RT.ler_interrupcao()
        espera = rot["espera_ia"]
        proxima = datetime.fromisoformat(espera["espera_ate"])
        self.assertLessEqual(proxima, self.agora + timedelta(minutes=30))
        self.assertFalse(rot["em_curso"])
        self.assertEqual(espera, {
            "noite": NOITE, "etapa_rotina": "analise", "etapa": "fila", "unidade": self.unidade,
            "item": SEGUNDO, "motivo": "Nenhuma combinação de conta e modelo cabe agora.",
            # Próxima tentativa em até 30 min; a virada prevista fica guardada à parte.
            "espera_ate": proxima.isoformat(), "previsao_virada": VIRADA_JANELA.isoformat(),
        })

        self.reiniciar_memoria()
        RT.retomar_depois_de_reiniciar(ex, rot)
        self.assertEqual(RT.ROTINA["espera_ia"], espera)
        self.agora = proxima - timedelta(seconds=1)
        RT.retomar_espera_relogio(self.agora)
        self.assertEqual(len(self.sondas), 1)
        self.assertEqual(len(self.execucoes), 1)

        self.agora = VIRADA_JANELA + timedelta(minutes=1)
        RT.retomar_espera_relogio(self.agora)
        RT.retomar_espera_relogio(self.agora)

        self.assertEqual(self.sondas[1:], [(self.agora, {})])
        self.rodar_externa.assert_not_called()
        self.assertEqual(self.execucoes, [(n, str(self.perfil), ID_CLI, ESFORCO) for n in (PRIMEIRO, SEGUNDO)])
        self.assertEqual(CC.ativo(), "conta2")
        self.assertEqual(AN.ler_fila_da_noite(), {})
        self.conferir_resultado(SEGUNDO)
        historico_final = self.ler_historico()
        self.assertEqual(len(historico_final), 2)
        self.assertEqual(historico_final[0], primeiro)
        segundo = historico_final[1]
        self.assertEqual(segundo["antes"]["semana"], 0.65)
        self.assertEqual(segundo["antes"]["janela"], 0.04)
        for registro in historico_final:
            self.assertEqual(
                (registro["tarefa"], registro["conta"], registro["id_cli"], registro["esforco"], registro["resultado"]),
                ("analise_empreendimento", CONTA, ID_CLI, ESFORCO, "ok"),
            )
        _, salvo = RT.ler_interrupcao()
        self.assertEqual(salvo["etapa"], "fim")
        self.assertIsNone(salvo["espera_ia"])
        self.assertEqual(
            [(c.kwargs["etapa"], c.kwargs["item"]) for c in self.evento.call_args_list
             if c.args[0] == "uso_noite_parada"],
            [("fila", SEGUNDO), ("retomou", SEGUNDO)],
        )
