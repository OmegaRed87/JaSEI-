import json
import time

import sei_unidades as U
from jasei import licoes as LI, minutas_guardadas as MG, nucleo as N, redacao as RD, usuarios as US
from sei_visibilidade import filtro_sem
from test_ia_f4_fluxos import NUMERO
from test_minutas_guardadas import DIG, OK, Guardadas as _Base

REGRA = "Responda cada item perguntado antes de encaminhar os autos."


def _numeros(n):
    return [f"26.18.00000{i:04d}-0" for i in range(n)]


class Licoes(_Base):
    def setUp(self):
        super().setUp()
        self.mock(LI, "_ESPERAR", new={})
        self.ocultos = set()
        self.mock(LI, "filtro_restritos", side_effect=lambda: filtro_sem({LI.so_digitos(n) for n in self.ocultos}))
        self.saida = [{"regra": REGRA, "processos": _numeros(3)}]

    def ia(self, *args, **kw):
        if "licoes.json" in (kw.get("insumos_json") or {}):
            self.pedido = kw["insumos_json"]["licoes.json"]
            return {"resultado.json": json.dumps({"licoes": self.saida})}
        return super().ia(*args, **kw)

    def semente(self, n=12, **extra):
        LI._gravar({"historico": [{"em": "2026-12-30T10:00", "numero": x, "pontos": ["Falta o item b"]} for x in _numeros(n)],
                    "licoes": [], "recusadas": [], "novas": n, **extra})

    def test_do_apontamento_ate_a_proxima_redacao(self):
        self.semente()
        self.assertEqual(LI.aprender(("GEREST",)), 5)
        self.assertEqual(LI.vigentes(), [REGRA])
        self.assertIn(REGRA, self.enviar.call_args.args[0])
        MG._redigir(NUMERO, self.pasta, self.painel)
        redigir = next(c for c in self.executar.call_args_list if c.args[0] == NUMERO)
        self.assertIn(REGRA, redigir.kwargs["orientacao_saida"])
        self.assertEqual(LI._ler()["historico"][-1]["regras"], 1)
        self.assertIsNone(LI.aprender(("GEREST",)))          # uma vez por dia

    def test_registra_so_a_primeira_versao(self):
        self.saidas = [dict(OK, problemas=["Falta o item b"]), OK]
        MG._redigir(NUMERO, self.pasta, self.painel)
        self.assertEqual([(x["numero"], x["pontos"]) for x in LI._ler()["historico"]], [(NUMERO, ["Falta o item b"])])

    def test_regra_fraca_ou_com_dado_de_processo_nao_entra(self):
        self.semente()
        p = _numeros(3)
        self.saida = [{"regra": "Só dois casos.", "processos": p[:2]},
                      {"regra": "Processo inventado.", "processos": p[:2] + ["99.99.000000009-9"]},
                      {"regra": "Cite o Despacho 777/2026.", "processos": p},
                      {"regra": "Veja o SEI 12431061.", "processos": p},
                      {"regra": "Encaminhe sempre à GEREST.", "processos": p},
                      {"regra": "Aprovação é obrigatória.", "processos": p},
                      {"regra": "Regra com nulo\0.", "processos": p},
                      {"regra": "x" * 221, "processos": p}, "texto", {"regra": REGRA, "processos": p}]
        LI.aprender(("GEREST",))
        self.assertEqual(LI.vigentes(), [REGRA])

    def test_restrito_nao_vai_para_a_ia(self):
        self.semente()
        self.ocultos = {_numeros(1)[0]}
        LI.aprender(("GEREST",))
        self.assertNotIn(_numeros(1)[0], json.dumps(self.pedido))
        self.assertEqual(len(self.pedido["apontamentos"]), 11)

    def test_ponto_que_cita_restrito_fica_fora_e_acesso_e_revalidado(self):
        self.semente()
        d = LI._ler()
        d["historico"][0]["pontos"] = ["Falta o item b", "Veja o 26.18.000009999-0"]
        LI._gravar(d)
        self.ocultos = {"26.18.000009999-0"}
        LI.aprender(("GEREST",))
        self.assertEqual(self.pedido["apontamentos"][0]["pontos"], ["Falta o item b"])
        acesso = self.executar.call_args.kwargs["acesso_lote"]
        self.assertTrue(acesso())
        self.ocultos = {_numeros(1)[0]}
        self.assertFalse(acesso())

    def test_registro_ilegivel_nao_para_a_fila(self):
        self.semente()
        LI._arquivo().write_text("{")
        self.assertIsNone(LI.aprender(("GEREST",)))
        self.assertEqual((LI.vigentes(), LI.para_redigir()), ([], ""))
        MG._redigir(NUMERO, self.pasta, self.painel)

    def test_minuta_certa_nao_pede_nova_sintese(self):
        self.semente(n=0)
        LI.registrar(NUMERO, [], 0)
        self.assertEqual(LI._ler()["novas"], 0)

    def test_recusada_nao_volta(self):
        self.semente()
        LI.aprender(("GEREST",))
        US.nivel_de.return_value = "analista"
        LI.recusar(f"GEREST:{LI._id(REGRA)}", 1)
        self.assertEqual(LI.vigentes(), [REGRA])
        US.nivel_de.return_value = "admin"
        LI.recusar(f"GEREST:{LI._id(REGRA)}", 1)
        self.assertEqual((LI.vigentes(), LI.para_redigir()), ([], ""))
        d = LI._ler()
        LI._gravar({**d, "novas": 20, "feita_em": "2026-01-01"})
        LI.aprender(("GEREST",))
        self.assertEqual((LI.vigentes(), self.pedido["recusadas"]), ([], [REGRA]))

    def test_falha_nao_perde_licao_nem_trava_as_minutas(self):
        self.semente(licoes=[{"regra": REGRA, "processos": 3}])
        self.saida = "errado"
        self.assertEqual(LI.aprender(("GEREST",)), 5)
        self.assertEqual(LI.vigentes(), [REGRA])
        self.assertGreater(LI._ESPERAR["GEREST"], time.time() + 3600)
        self.assertIsNone(LI.aprender(("GEREST",)))

    def test_primeira_vez_aproveita_as_guardadas(self):
        with U.usar("GEREST"):
            for n in _numeros(12):
                arq = MG._arquivo(LI.so_digitos(n))
                arq.parent.mkdir(parents=True, exist_ok=True)
                arq.write_text(json.dumps({"numero": n, "criado_em": "2026-12-30T01:00",
                                           "conferencia_guardada": {"conferida": True, "problemas": ["Falta o item b"]}}))
        LI.aprender(("GEREST",))
        self.assertEqual(LI.vigentes(), [REGRA])

    def test_uma_caixa_nao_recebe_a_licao_da_outra(self):
        self.semente()
        LI.aprender(("GEREST",))
        with U.usar("GERCON"):
            self.assertEqual(LI.para_redigir(), "")


for _nome in [n for n in dir(_Base) if n.startswith("test_")]:   # herda só a preparação
    setattr(Licoes, _nome, None)
del _Base
