"""2026-12-06.8 (dono): fechamento do sistema em diretórios descartáveis."""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from jasei import relatorio_sistema as RS
from sei_arquivo import apagar


class RelatorioSistemaTests(TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(TemporaryDirectory()))
        self.base = self.raiz / "instalacao"
        self.logs = self.base / "logs"
        self.logs.mkdir(parents=True)
        self.arquivo = self.raiz / "arquivo"
        self.fim = datetime(2026, 12, 6, 6)
        self.inicio = self.fim - timedelta(days=1)

    def gravar(self, nome, *linhas):
        (self.logs / nome).write_text("\n".join(json.dumps(linha) for linha in linhas), encoding="utf-8")

    def test_soma_por_unidade_e_corte_exclusivo(self):
        em = self.inicio.isoformat()
        self.gravar("varreduras.jsonl", dict(fim=em, unidade="GEREST", completa=True, aberto=1, total_min=2),
                    dict(fim=em, unidade="DIRPPO", leve=True, reaproveitado=1))
        self.gravar("processos.jsonl", dict(t=em, unidade="GEREST", modo="aberto", lidos=7, segundos=12),
                    dict(t=em, unidade="DIRPPO", modo="reaproveitado", lidos=99, segundos=1),
                    dict(t=self.fim.isoformat(), unidade="GEREST", modo="aberto", lidos=99))
        self.gravar("eventos.jsonl", dict(t=em, tipo="cad", unidade="DIRPPO", lidos=2, falhas=1),
                    dict(t=em, tipo="conferencia_leve", unidade="GEREST", novos=3))
        total, dirppo, gerest, _, mecanica = RS.blocos(self.inicio, self.fim, self.logs)
        self.assertIn("<b>2</b> varreduras (1 verificação · 1 completa)", total)
        self.assertIn("<b>1</b> aberto · <b>1</b> reaproveitado", total)
        self.assertIn("7 docs", gerest)
        self.assertIn("3 entradas", gerest)
        self.assertIn("Desenhos · 2 sem formato discriminado", dirppo)
        self.assertNotIn("docs", dirppo)
        self.assertIn("média 12 s · 95 % em até 12 s", mecanica)

    # 2026-12-06.8 (dono): apenas logins e reaberturas reais aparecem em Funcionamento.
    def test_sei_ignora_conferencias_de_sessao(self):
        em = self.inicio.isoformat()
        self.gravar("eventos.jsonl", dict(t=em, tipo="sessao"),
                    dict(t=em, tipo="login", ok=True), dict(t=em, tipo="login", ok=False),
                    dict(t=em, tipo="login", ok=False, motivo="não tentou: navegador fechado"),
                    dict(t=em, tipo="chrome", ok=True, reaberto=True))
        resumo, _, funcionamento = RS.blocos(self.inicio, self.fim, self.logs)
        self.assertIn("⚠️ Atenção · 1 falha de login", resumo)
        self.assertIn("🔑 SEI · 1 login ok · 1 login com falha · 1 reabertura do navegador", funcionamento)
        self.assertNotIn("sessão", funcionamento)

    def test_fotos_atomicas_diferenca_e_reuso(self):
        estado = self.base / "estado"
        nos = self.base / "unidades"
        agy = self.arquivo / "agy_areas"
        nos.mkdir()
        agy.mkdir(parents=True)
        a = nos / "dado"
        a.write_bytes(b"a")
        c = agy / "copia"
        c.write_bytes(b"c" * 10)
        ontem = self.inicio.timestamp() - 90
        os.utime(c, (ontem, ontem))
        primeira = RS.fotos_do_disco(self.base, self.arquivo, self.inicio)
        a.write_bytes(b"x" * (2**20 + 1))
        os.utime(a, (self.inicio.timestamp(), self.inicio.timestamp()))
        segunda = RS.fotos_do_disco(self.base, self.arquivo, self.fim)
        antes, agora = primeira[self.inicio.isoformat()], segunda[self.fim.isoformat()]
        self.assertEqual(agora["pastas"]["Unidades"] - antes["pastas"]["Unidades"], 2**20)
        self.assertEqual(agora["gravados"]["Unidades"], 2**20 + 1)
        self.assertEqual(agora["gravados"]["Áreas do agy"], 0)
        self.assertEqual(antes["gravados"]["Áreas do agy"], 10)
        linhas = RS._linhas_disco(self.inicio, self.fim, segunda)
        self.assertTrue(any("gravado 1,0 MB · crescimento +1,0 MB" in linha for linha in linhas))
        self.assertEqual(json.loads((estado / "_relatorio_sistema_disco.json").read_text()), segunda)
        with patch.object(RS, "medir_pastas", side_effect=AssertionError("foto repetida")):
            self.assertEqual(RS.fotos_do_disco(self.base, self.arquivo, self.fim), segunda)
            self.assertEqual(RS.fotos_do_disco(self.base, self.arquivo, self.fim, semanal=True), segunda)
        linhas = RS._linhas_disco(self.fim - timedelta(days=7), self.fim, segunda)
        self.assertTrue(any("em 2 de 7 dias" in linha for linha in linhas))

    def test_limpeza_mede_antes_de_apagar_e_ignora_hardlink_externo(self):
        velha = self.base / "velha"
        velha.mkdir()
        (velha / "dados").write_bytes(b"a" * 2048)
        externo = self.base / "externo"
        externo.write_bytes(b"b" * 100)
        (velha / "link").hardlink_to(externo)
        with patch.dict(os.environ, SEI_EVENTOS_REAIS="1"):
            apagar(velha, "Área antiga", logs=self.logs, diretorio=True)
        self.assertFalse(velha.exists())
        self.assertEqual(externo.stat().st_size, 100)
        evento = json.loads((self.logs / "eventos.jsonl").read_text())
        self.assertEqual((evento["tipo"], evento["motivo"], evento["bytes"], evento["itens"]),
                         ("limpeza", "Área antiga", 2048, 3))
        self.assertIn("Área antiga · 2,0 KB · 3 itens", "\n".join(RS._linhas_limpeza([evento])))

    def test_semanal_preserva_eventos_dos_dias_fechados_apos_rotacao(self):
        self.gravar("eventos.jsonl", dict(t=self.inicio.isoformat(), tipo="erro", onde="leitura"))
        anterior = RS.fotos_do_disco(self.base, self.arquivo, self.fim)
        self.gravar("eventos.jsonl", dict(t=self.fim.isoformat(), tipo="erro", onde="outra leitura"))
        seguinte = self.fim + timedelta(days=1)
        texto = "\n".join(RS.blocos(seguinte - timedelta(days=7), seguinte, self.logs, anterior))
        self.assertIn("Erros registrados · 2", texto)
        self.assertIn("• leitura · 1", texto)
        self.assertIn("• outra leitura · 1", texto)

    def test_bloco_sem_dados(self):
        texto = "\n".join(RS.blocos(self.inicio, self.fim, self.logs))
        self.assertIn("sem varredura no período", texto)
        self.assertIn("sem medição para o período", texto)


class LimpezaDaManutencao(TestCase):
    def test_um_evento_por_categoria_sem_colidir_com_o_registro_local(self):
        # 2026-12-06.8: sei_manutencao tem um registrar_limpeza próprio (estado); o evento usa o de sei_arquivo
        import os, tempfile
        from pathlib import Path
        from unittest import mock
        import sei_manutencao as M
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for nome in ("a", "b"):
                (d / nome).mkdir()
                (d / nome / "x").write_text("y" * 1000)
            with (mock.patch.object(M, "candidatos_limpeza", return_value=[("caches", d / "a"), ("caches", d / "b")]),
                  mock.patch.object(M, "BASE", d), mock.patch.dict(os.environ, SEI_EVENTOS_REAIS="1")):
                res = M.limpar()
            linhas = (d / "logs" / "eventos.jsonl").read_text().splitlines()
        self.assertEqual(res["erros"], [])
        self.assertEqual(len(linhas), 1)
        self.assertIn('"itens": 2', linhas[0])
        self.assertIn('"bytes": 2000', linhas[0])


class TempoPorUnidade(TestCase):
    def test_varredura_e_analises_de_ia_por_unidade_sem_contar_duas_vezes(self):
        # 2026-12-06.8 (dono): tempo de varredura e das análises de IA na aba de cada unidade
        varreduras = [{"unidade": "GEREST", "total_min": 2.5, "leve": True}]
        eventos = [
            {"tipo": "claude", "unidade": "GEREST", "segundos": 60, "chamada": "analise"},
            {"tipo": "claude", "unidade": "GEREST", "segundos": 999, "chamada": "dom"},          # não é análise
            {"tipo": "minuciosa_fundo", "unidade": "DIRPPO", "segundos": 300},                  # Claude de fundo
            {"tipo": "chamada_ia", "unidade": "DIRPPO", "segundos": 600, "comando": "analisar-minucioso.md"},
            {"tipo": "minuciosa_fundo", "unidade": "DIRPPO", "segundos": 610, "motor": "gemini"},  # mesma do Gemini
        ]
        cont = RS._contagens(varreduras, [], eventos)
        self.assertEqual((cont["GEREST"]["varredura_s"], cont["GEREST"]["analise_s"]), (150, 60))
        self.assertEqual((cont["DIRPPO"]["analises_ia"], cont["DIRPPO"]["analise_s"]), (2, 900))
        linhas = "\n".join(RS._linhas_coleta(cont["DIRPPO"]))
        self.assertIn("🧠 2 análises · ⏳ 15 min 00 s", linhas)
        self.assertFalse(any("varreduras" in linha for linha in linhas))


class AnalisesDiaENoite(TestCase):
    def test_dia_e_noite_com_tempo_de_cada_e_media(self):
        eventos = [
            {"tipo": "claude", "t": "2026-12-04T10:00:00", "unidade": "GEREST", "segundos": 60, "chamada": "analise",
             "processo": "GEREST:26.18.000000001-1"},
            {"tipo": "claude", "t": "2026-12-04T15:30:00", "unidade": "GEREST", "segundos": 120, "chamada": "triagem",
             "tarefa": "Analisando 26.18.000000002-2"},
            {"tipo": "minuciosa_fundo", "t": "2026-12-04T23:10:00", "unidade": "GEREST", "segundos": 600,
             "processo": "26.18.000000003-3"},
        ]
        texto = "\n".join(RS._linhas_analises(eventos, "GEREST"))
        self.assertIn("Dia (2 rápidas) · média 1 min 30 s · total 3 min 00 s", texto)
        self.assertIn("10:00 · <code>26.18.000000001-1</code> · 1 min 00 s", texto)
        self.assertIn("15:30 · <code>26.18.000000002-2</code> · 2 min 00 s", texto)
        self.assertIn("🌙 Noite (1 completa) · média 10 min 00 s", texto)
        self.assertEqual(RS._linhas_analises(eventos, "DIRPPO"), [])
