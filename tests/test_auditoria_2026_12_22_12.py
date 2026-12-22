import json
import re
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import openpyxl

import sei_afastamentos as AF
import sei_bot
import sei_planilha as PL
import sei_relatorio as S
import sei_relatorio_conferencia as C
import sei_relatorio_diario as D
import sei_resumo as R
import sei_unidades as U
import sei_visibilidade as V
from jasei import processo_novo as PN
from jasei import relatorio_sistema as RS
from jasei import relatorios as J


def numero(i):
    return f"26.18.{i:09d}-3"


def salvar(arq, dados):
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")


A = numero(1)
B = numero(2)
ABRE = "Processo público gerado"
FECHA = "Conclusão do processo na unidade"
VOLTA = "Reabertura do processo"


class AuditoriaLote12Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)
        for sub in ("logs", "estado", "caixa"):
            (self.p / sub).mkdir(parents=True, exist_ok=True)
        for mod in (U, S, D, R):
            self._troca(mod, "BASE", self.p)
        self._troca(AF, "ARQ", self.p / "estado" / "_afastamentos.json")
        self._troca(J.N, "BASE", self.p)
        self._troca(J.N, "_recarregar", lambda m: m)
        self._troca(J.US, "ARQ_USUARIOS", self.p / "usuarios.json")
        self._troca(J, "ARQ_RELATORIO_DIARIO", self.p / "diario.json")
        self._troca(J, "ARQ_ACOMP", self.p / "acomp.json")
        self._troca(J, "ARQ_RELATORIO", self.p / "semanal.json")
        self._troca(J, "ARQ_RELATORIO_PERIODO", self.p / "periodo.json")
        self._troca(J.N, "CHAT_ID", 101)
        self._troca(J.N, "SERVIDORES_DONO_ATIVO", False)
        self.usuario = {"nivel": "gerente", "lotacao": "GEREST", "relatorio_diario": True, "relatorio": True}
        self.cadastro = {"usuarios": {"202": self.usuario}}
        salvar(J.US.ARQ_USUARIOS, self.cadastro)
        self.api = []

        def api(metodo, dados, **kw):
            self.api.append((metodo, dados))
            return {"result": {"message_id": len(self.api)}}

        self._troca(J.N, "api", api)
        self._troca(J, "enviar_gestao_tokens", lambda **kw: None)
        self._troca(J, "_gestao_ia_diario", lambda: {})
        self._troca(J, "modulo_relatorio_diario", lambda: D)
        self._troca(J, "modulo_relatorio", lambda: S)

    def _troca(self, obj, nome, valor):
        p = patch.object(obj, nome, valor)
        self.addCleanup(p.stop)
        return p.start()

    def _processo(self, num, eventos, esp=""):
        chave = num.replace(".", "_")
        pasta = self.p / "caixa" / "2026-11-10" / chave
        salvar(pasta / "dados.json", {
            "numero": num, "especificacao": esp, "unidade": S._unidade(),
            "andamentos": [{"data": f"10/11/2026 {h}", "descricao": d, "unidade": S._unidade()}
                           for h, d in reversed(eventos)],
        })
        salvar(self.p / "estado" / f"{chave}.json", {
            "numero": num, "pasta": str(pasta), "acesso_coletado": "publico",
        })
        return pasta

    def _logs(self, *listas, leve=False, caixa_inteira=None):
        with (self.p / "logs" / "processos.jsonl").open("w", encoding="utf-8") as procs, \
             (self.p / "logs" / "varreduras.jsonl").open("w", encoding="utf-8") as fins:
            for i, lista in enumerate(listas):
                ini = datetime(2026, 11, 9 + i, 20)
                for n in lista:
                    print(json.dumps({
                        "varredura": ini.isoformat(), "processo": numero(n),
                        "de": len(lista), "modo": "aberto",
                    }), file=procs)
                l = bool(leve and i == 1)
                reg = {"fim": (ini + timedelta(minutes=15)).isoformat(), "total_min": 15,
                       "leve": l, "completa": not l}
                if caixa_inteira is not None:
                    reg["caixa_inteira"] = caixa_inteira[i]
                print(json.dumps(reg), file=fins)

    def test_12_1_botao_diario_oculta_referencia_fora_do_recorte(self):
        self._logs(range(3, 60), range(1, 60))
        self._processo(A, [("11:00", ABRE)], f"Projeto - {B}")
        salvar(self.p / "estado" / f"{B.replace('.', '_')}.json", {"numero": B, "acesso_coletado": "restrito"})
        self.assertTrue(J.gerar_e_enviar_relatorio_diario(automatico=True))
        msgs = [d for _, d in self.api if d.get("chat_id") == 202]
        self.assertTrue(msgs)
        texto = "".join(d.get("text", "") for d in msgs)
        teclado = "".join(json.dumps(d.get("reply_markup", "")) for d in msgs)
        self.assertNotIn(B, texto)
        self.assertNotIn(B, teclado)

    def test_12_2_semanal_nao_envia_apos_revogacao_na_legenda(self):
        self._processo(A, [("09:00", ABRE)])
        self._troca(S, "compilar", lambda *args: (True, ""))
        resumo_real = S.resumo_semana

        def revogar(*args, **kw):
            if kw.get("pode_ver") is not None:
                self.usuario["suspenso"] = True
                salvar(J.US.ARQ_USUARIOS, self.cadastro)
            return resumo_real(*args, **kw)

        self._troca(S, "resumo_semana", revogar)
        J.gerar_e_enviar_relatorio(date(2026, 11, 9), automatico=True)
        self.assertFalse(any(m == "sendDocument" and d.get("chat_id") == 202 for m, d in self.api))

    def test_12_3_diario_rejeita_coleta_leve_e_aceita_caixa_pequena(self):
        self._logs(range(300), range(55), leve=True)
        self.assertIsNone(D.janela())
        self._logs(range(300), range(55), range(300), leve=True)
        j = D.janela()
        self.assertIsNotNone(j)
        self.assertEqual([v["de"] for v in j], [300, 300])
        self._logs(range(40), range(40))
        jp = D.janela()
        self.assertIsNotNone(jp)
        self.assertEqual([v["de"] for v in jp], [40, 40])

    def test_12_4_chegada_entre_corte_e_varredura_nao_duplica(self):
        self._logs(range(2, 60), range(1, 60), range(1, 60))
        self._processo(A, [("19:58", ABRE)])
        j1 = D.janela(dia=date(2026, 11, 10))
        j2 = D.janela(desde=j1[1]["corte"])
        total = sum(
            1 for par in (j1, j2)
            for x in D.dados(*par, pode_ver=lambda n: True)["chegadas"]
            if x["numero"] == A
        )
        self.assertEqual(total, 1)

    def test_12_5_entrega_parcial_mantem_pendencia_por_destinatario(self):
        self._logs(range(2, 60), range(1, 60))
        self._processo(A, [("09:00", ABRE)])
        api_ok = J.N.api

        def falha_202(metodo, dados, **kw):
            if dados.get("chat_id") == 202:
                raise OSError("indisponível")
            return api_ok(metodo, dados, **kw)

        with patch.object(J.N, "api", falha_202):
            self.assertTrue(J.gerar_e_enviar_relatorio_diario(automatico=True))
        # Simula nova coleta e reinício de memória: só 202 deve recuperar a chegada perdida, sem reenviar o dia anterior ao 101.
        self._logs(range(2, 60), range(1, 60), range(1, 60))
        J._TENTOU.clear()
        self.api.clear()
        self.assertTrue(J.gerar_e_enviar_relatorio_diario(automatico=True))
        t_101 = "".join(d.get("text", "") for _, d in self.api if d.get("chat_id") == 101)
        t_202 = "".join(d.get("text", "") for _, d in self.api if d.get("chat_id") == 202)
        self.assertNotIn(A, t_101)
        self.assertIn(A, t_202)

    def test_12_5_quem_bloqueou_nao_faz_repetir_o_dia_todo(self):
        J._FALHAS_ENTREGA.clear()
        self.assertEqual([J._vale_repetir("diário", 202) for _ in range(6)], [True] * 4 + [False] * 2)

    def test_12_6_conferencia_integral_rejeita_carimbo_fora_do_total(self):
        pasta = self.p / "proc_conf"
        nome = "Projeto (123456)"
        (pasta / "documentos").mkdir(parents=True)
        (pasta / "documentos" / "001.txt").write_text("[PDF de 2 páginas]\n", encoding="utf-8")
        salvar(pasta / "dados.json", {
            "numero": A,
            "documentos": [{"nome": nome, "arquivo": "001.txt", "desenho": True,
                            "imagens": ["001_img_p1.png", "001_img_p2.png"]}],
        })
        salvar(pasta / "calculos_entrada.json", {
            "processo": A, "abrangencia_pranchas": "integral",
            "pranchas": [{"documento": nome, "folha": f, "resultado": "confere"} for f in ("1/2", "3/2")],
        })
        self.assertFalse(sei_bot.AN.cobertura_integral_vigente(pasta))
        def faltam(*folhas):
            return C.pranchas_faltando(pasta, {"pranchas": [{"documento": nome, "folha": f} for f in folhas]},
                                            conferir_fonte=True)
        self.assertTrue(faltam("1/2", "3/2"))
        self.assertFalse(faltam("12/47", "13/47"))      # numeração do projeto inteiro, maior que o PDF

    def test_12_7_situacao_desconhecida_escapada_no_latex(self):
        pasta = self._processo(A, [])
        modelo = self.p / "modelo.tex"
        modelo.write_text("@@CORPO@@", encoding="utf-8")
        self._troca(S, "MODELO_LATEX", modelo)
        valor = "não verificável (50% legível) & A_B"
        salvar(pasta / "analise.json", {"conferencia_tecnica": {
            "calculo": [{"item": "Vazão", "situacao": valor}],
            "pranchas": [{"folha": "1", "resultado": valor}],
        }})
        tex = C.gerar(A, so_tex=True)[0].read_text(encoding="utf-8")
        self.assertEqual(tex.count(valor), 0)
        self.assertEqual(tex.count(S.esc(valor)), 2)

    def test_12_8_analise_e_revisao_mesmo_dia_comparam_horario(self):
        pasta = self._processo(A, [("08:00", ABRE), ("09:00", FECHA), ("11:00", VOLTA)])
        salvar(pasta / "analise.json", {
            "analisado_em": "2026-11-10 15:00",
            "documento_gerest": {"situacao": "pronto", "atende": "não"},
        })
        self.assertEqual(S.ler_tudo()[0][0]["resposta"]["nivel"], "nao_revisada")
        salvar(pasta / "revisao.json", {
            "revisado_em": "2026-11-10 08:30",
            "itens": [{"eixo": S.EIXO_RESPOSTA, "item": "Responde ao pedido", "status": "conforme"}],
        })
        self.assertEqual(S.ler_tudo()[0][0]["resposta"]["nivel"], "nao_revisada")

    def test_12_9_primeira_passagem_duracao_zero_nao_e_retorno(self):
        dia = date(2026, 11, 10)
        self._processo(A, [("10:15", ABRE), ("10:15", FECHA)])
        m1 = S.metricas(*S.ler_tudo()[:2], dia, dia)
        self.assertEqual(m1["n_retornos"], 0)
        self._processo(A, [("10:15", ABRE), ("10:15", FECHA), ("10:15", VOLTA)])
        m2 = S.metricas(*S.ler_tudo()[:2], dia, dia)
        self.assertEqual((m2["chegadas"], m2["n_retornos"]), (2, 1))

    def test_12_10_avisos_relacionados_paginados_gravam_so_enviados(self):
        novos = [{
            "numero": numero(i),
            "especificacao": "Projeto de ampliação do sistema de drenagem e pavimentação - Residencial Santa Clara, quadra " + str(i),
        } for i in range(10)]
        salvar(self.p / "caixa" / "2026-11-10" / "_novidades.json", {"novos": novos})
        with (self.p / "caixa" / "_mapa.tsv").open("w", encoding="utf-8") as mapa:
            print("Processo\tSituação\tEspecificação\tResumo\tPalavras-chave\tEndereços\tProcessos citados", file=mapa)
            for i in range(40):
                citados = ";".join(numero(i * 3 + 10 + k) for k in range(3)) if i < 10 else ""
                print(numero(i), "Na caixa", "Projeto", "", "", "", citados, sep="\t", file=mapa)
        self.assertTrue(J.avisar_relacionados_novos())
        avisados = json.loads(J.arq_rel_avisados().read_text(encoding="utf-8"))
        enviado = "".join(d.get("text", "") for _, d in self.api)
        self.assertGreater(len(self.api), 1)
        self.assertEqual(len(avisados), 10)
        for num in avisados:
            self.assertIn(num, enviado)

    def test_12_11_downloads_repetidos_mesmo_file_id_bloqueiam_terminei(self):
        self._troca(PN, "PASTA_NOVOS", self.p / "novos")
        nid = "20261110_080000"
        (PN.PASTA_NOVOS / nid / "arquivos").mkdir(parents=True)
        PN.gravar_novo({"id": nid, "unidade": "GEREST", "etapa": "arquivos", "origem": "anexar",
                        "arquivos": [], "anexados": [], "numero": A})
        PN.NOVO_ATIVO[J.N.chat_atual()] = nid
        self.addCleanup(PN.NOVO_ATIVO.pop, J.N.chat_atual(), None)
        self.addCleanup(PN.DOWNLOADS_PENDENTES.pop, nid, None)
        fila = []
        self._troca(J.N, "em_thread", lambda f, *args, **kw: fila.append(lambda: f(*args, **kw)))
        self._troca(PN, "baixar_do_telegram", lambda fid: b"pdf")
        for i in (1, 2):
            PN.receber_arquivo({"message_id": i, "caption": f"legenda {i}",
                                "document": {"file_id": "mesmo", "file_name": "doc.pdf"}})
        fila[0]()
        PN.novo_terminei(nid)
        self.assertEqual(PN.ler_novo(nid)["etapa"], "arquivos")
        fila[1]()
        self.assertEqual(len(PN.ler_novo(nid)["arquivos"]), 2)

    def test_12_12_relatorio_sistema_nao_duplica_minuciosa_carrossel(self):
        t = datetime(2026, 11, 10, 22)
        with (self.p / "logs" / "eventos.jsonl").open("w", encoding="utf-8") as arq:
            for extra, s in [
                ({"tipo": "claude", "chamada": "minuciosa", "processo": f"GEREST:{A}"}, 300),
                ({"tipo": "minuciosa_fundo", "motor": "carrossel", "processo": A}, 310),
            ]:
                print(json.dumps({**extra, "t": (t + timedelta(seconds=s)).isoformat(),
                                  "segundos": s, "unidade": "GEREST", "finalidade": "analise"}), file=arq)
        texto = "\n".join(RS.blocos(t, t + timedelta(days=1), self.p / "logs"))
        self.assertIn("1 análise · ⏳ 5 min 00 s", texto)
        self.assertNotIn("2 análises", texto)

    def test_12_13_erro_leitura_acompanhamento_preserva_arquivo(self):
        orig = {"processos": {R.so_digitos(numero(i)): {"numero": numero(i)} for i in range(10, 40)}, "rodadas": [1]}
        salvar(J.ARQ_ACOMP, orig)
        read_orig = Path.read_text
        falhou = []

        def erro_uma_vez(path, *args, **kw):
            if path == J.ARQ_ACOMP and not falhou:
                falhou.append(1)
                raise OSError("leitura transitória")
            return read_orig(path, *args, **kw)

        with patch.object(Path, "read_text", erro_uma_vez):
            J.acomp_adicionar(f"/acompanhar {A}")
        depois = json.loads(J.ARQ_ACOMP.read_text(encoding="utf-8"))
        self.assertEqual(len(depois["processos"]), 30)
        self.assertEqual(depois["rodadas"], [1])

    def test_12_14_planilha_ultimos_sete_dias_soma_sete_datas(self):
        class Relogio(datetime):
            @classmethod
            def now(cls):
                return datetime(2026, 12, 22, 13)

        self._troca(PL, "datetime", Relogio)
        (self.p / "caixa" / "2026-12-22").mkdir(parents=True)
        for i in range(15, 23):
            salvar(self.p / "estado" / f"{numero(i).replace('.', '_')}.json", {
                "numero": numero(i), "em_caixa": False, "saida": {"data": f"{i}/12/2026 10:00"},
            })
        self.assertEqual(PL.main(diretorio=self.p, argv=[]), 0)
        wb = openpyxl.load_workbook(next(self.p.glob("*.xlsx")))
        try:
            painel = wb["Painel"]
            formula = painel["B15"].value
            ref = painel["B2"].value
            lo, hi = [ref + timedelta(days=int(k)) for k in re.findall(r"\$B\$2([-+]\d+)", formula)]
            datas = [c.value for c in wb["Saíram da unidade"]["C"][1:] if c.value is not None]
            self.assertEqual(sum(lo <= d < hi for d in datas), 7)
        finally:
            wb.close()


if __name__ == "__main__":
    unittest.main()
