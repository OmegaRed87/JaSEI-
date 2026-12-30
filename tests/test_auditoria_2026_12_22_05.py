"""Regressões da auditoria 2026-12-22 — lote 05 (05-01 a 05-13)."""
import asyncio
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import ExitStack
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

import sei_afastamentos as A
import sei_bot as B
import sei_busca as Q
import sei_caixa as C
import sei_manutencao as M
import sei_mapa as G
import sei_normas as N_NORMAS
import sei_relacionados as V
import sei_relatorio as L
import sei_relatorio_conferencia as F
import sei_resumo as R
import sei_servidor as S
import sei_unidades as U
import sei_visibilidade as VIS
from tests.test_sei_servidor import CAB_A, CAB_P, log as srv_log, pasta as srv_pasta

P = "26.18.000000001-1"
T = "26.18.000000002-2"
HOJE = date.today()
ONTEM = HOJE - timedelta(days=1)


def _evento(desc, hora="11:00", unidade=None):
    return {
        "data": f"{ONTEM:%d/%m/%Y} {hora}",
        "usuario": "m123",
        "usuario_nome": "Ana Teste",
        "unidade": unidade or R.sei_un(),
        "descricao": desc,
    }


def _salvar(arq, dados):
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")


class AuditoriaLote05Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.estado = self.base / "estado"
        self.estado.mkdir(parents=True)
        self.pilha = ExitStack()
        self.addCleanup(self.pilha.close)
        self.pilha.enter_context(U.usar("GEREST"))
        for mod in (U, C, R, M, L):
            self.pilha.enter_context(patch.object(mod, "BASE", self.base))
        self.pilha.enter_context(patch.object(S, "BASE", self.base / "indice"))
        self.pilha.enter_context(patch.object(A, "ARQ", self.estado / "_afastamentos.json"))
        self.pilha.enter_context(patch.object(M, "ARQ_ESTADO", self.estado / "_manutencao.json"))
        self.pilha.enter_context(patch.object(M, "EVENTOS", self.base / "logs" / "eventos.jsonl"))
        self.pilha.enter_context(patch.object(G, "ARQ_GEOCODE", self.estado / "_geocode.json"))
        self.pilha.enter_context(patch.object(G, "ARQ_MANUAL", self.estado / "_localizacoes.json"))
        self.pilha.enter_context(patch.object(Q, "LISTA", self.base / "palavras.txt"))
        self.pilha.enter_context(patch.object(N_NORMAS, "N", self.base / "normas"))
        arq_u = self.estado / "_usuarios.json"
        _salvar(arq_u, {"usuarios": {
            "111": {"nome": "Ana", "nivel": "servidor", "lotacao": "GEREST"},
            "222": {"nome": "Bia", "nivel": "servidor", "lotacao": "GERCON"},
        }})
        self.pilha.enter_context(patch.object(B.US, "ARQ_USUARIOS", arq_u))
        self.pilha.enter_context(patch.object(B.N, "CHAT_ID", 999))
        self.pilha.enter_context(patch.dict(vars(B.N.ATUAL), chat=999))

    def coleta(self, numero=P, dia=ONTEM, esp="Obra", restrito=False, **campos):
        pasta = R.caixa_dir() / dia.isoformat() / C.slug(numero)
        reg = C.registro_basico({"numero": numero, "especificacao": esp, "tipo": "Demanda", "linha": numero}, R.sei_un())
        reg.update(
            em_caixa=True,
            andamentos=[_evento("Processo recebido na unidade", "08:00")],
            acesso_restrito="Restrito" if restrito else "",
            restrito=restrito,
        )
        reg.update(campos)
        C.gravar_processo(pasta, reg, leve=True)
        estado = {"em_caixa": True, "pasta_lista": str(pasta)}
        if reg["andamentos"]:
            estado["pasta"] = str(pasta)
        else:
            estado["sem_coleta"] = "erro na coleta"
        C.marcar_estado(numero, **estado)
        return pasta

    def _termo(self, texto, restrito=False):
        alvo = R.caixa_dir() / ONTEM.isoformat() / C.slug(P)
        docs = C.gravar_documentos(
            alvo,
            [{"id": "1", "texto": "Termo de Aprovação de Projeto (1234567)"}],
            {"1": {"tipo": "html", "texto": texto}},
        )
        self.coleta(
            documentos=docs,
            andamentos=[_evento("Assinado documento 1234567", unidade="SEINFRA/DIRPPO")],
            restrito=restrito,
        )
        return L.dados_da_semana(HOJE - timedelta(days=6), HOJE)["aprovacoes"][0]

    def test_05_01_restrito_que_saiu_continua_visivel_a_caixa(self):
        with U.usar("GERCON"):
            self.coleta(restrito=True, andamentos=[], esp="Assunto reservado")
            self.assertTrue(B.US.pode_ver_processo(222, P))
            C.marcar_estado(P, em_caixa=False, saida={"acao": "Saiu da caixa"})
            self.assertTrue(B.US.pode_ver_processo(222, P))        # 30/12/2026 (dono): a saída não tira o acesso

    def test_05_01_restrito_abre_so_as_unidades_do_tramite(self):
        with U.usar("GERCON"):
            self.coleta(restrito=True, andamentos=[])
            pasta = R.achar_pasta(P)
            dona = R.ler_json(pasta / "dados.json")["unidade"]
            (pasta / "andamentos.txt").write_text(f"01/12/2026|{dona}|x\n02/12/2026|SEINFRA/GEREST|y\n", encoding="utf-8")
            C.marcar_estado(P, em_caixa=False, saida={"acao": "Saiu da caixa"})
        permitidos = VIS._ler_coletas(VIS.raizes_das_caixas(), None, admin=False)[1]
        chave = R.so_digitos(P)
        self.assertEqual({u for u, ns in permitidos.items() if chave in ns}, {dona, "SEINFRA/GEREST"})

    def test_05_02_cartao_publico_oculta_pista_servidor_de_restrito(self):
        with U.usar("GERCON"):
            self.coleta(T, restrito=True)
        idx = S.BASE / "GEREST"
        idx.mkdir(parents=True)
        (idx / "pastas.tsv").write_text(
            "\n".join([CAB_P, srv_pasta(T + " Licença médica"), srv_pasta("Obra Rua Alfa"), ""]),
            encoding="utf-8",
        )
        (idx / "arquivos.tsv").write_text(CAB_A + "\n", encoding="utf-8")
        srv_log(idx, 2)
        S.montar()
        alvo = R.caixa_dir() / ONTEM.isoformat() / C.slug(P)
        docs = C.gravar_documentos(
            alvo,
            [{"id": "1", "texto": "Ofício (1234567)"}],
            {"1": {"tipo": "html", "texto": f"Ver processo {T} na Rua Alfa"}},
        )
        self.coleta(documentos=docs)
        _salvar(alvo / "analise.json", {
            "pedido": "Pavimentação",
            "profundidade": "minuciosa",
            "relacionados": [{"processo": T, "motivo": "ocultar"}],
        })
        B.N.ATUAL.chat = 111
        with patch.object(B.N, "api", return_value={"result": {"message_id": 1}}) as api:
            B.CM.enviar_cartao(P, buscar_no_sei=False)
            msg = api.call_args.args[1]["text"]
        self.assertNotIn(T, msg)
        self.assertNotIn("Licença médica", msg)
        self.assertNotIn("srv\\gerest\\" + T, msg)

    def test_05_03_geocodificacao_nao_envia_texto_livre_nem_restrito(self):
        consultas = []

        def fake_urlopen(req, timeout=20):
            consultas.append(parse_qs(urlsplit(req.full_url).query)["q"][0])
            return io.BytesIO(b"[]")

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            self._termo("Projeto localizado na Rua Alfa, imóvel de Fulano, CPF 123.456.789-00, nesta capital.")
        self.assertTrue(all("Fulano" not in q and "CPF" not in q and "123.456.789-00" not in q for q in consultas), consultas)

        consultas.clear()
        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            self._termo("Projeto localizado na Rua Beta, Setor Sul, nesta capital.", restrito=True)
        self.assertEqual(consultas, [])

    def test_05_04_falha_leitura_afastamentos_nao_apaga_estado(self):
        self.coleta(esp="Férias")
        A.atualizar()
        self.assertTrue(A.definir_manual(P, [(ONTEM, HOJE)]))
        A.marcar_avisados(["entregue"])
        original = A.ARQ.read_text(encoding="utf-8")
        ler = Path.read_text

        def falha_uma(p, *args, **kwargs):
            if p == A.ARQ:
                raise OSError("leitura indisponível")
            return ler(p, *args, **kwargs)

        with patch.object(Path, "read_text", falha_uma):
            with self.assertRaises(OSError):
                A.atualizar()
        self.assertEqual(A.ARQ.read_text(encoding="utf-8"), original)

    def test_05_05_limpeza_preserva_vigente_e_exige_coleta_completa(self):
        dia = HOJE - timedelta(days=40)
        ant = R.caixa_dir() / dia.isoformat() / C.slug(P)
        nova = R.caixa_dir() / HOJE.isoformat() / C.slug(P)
        docs = [{"id": str(i), "texto": f"Ofício ({1000000 + i})"} for i in range(10)]
        textos = {d["id"]: {"tipo": "html", "texto": "Conteúdo " + d["id"]} for d in docs}
        registros = C.gravar_documentos(ant, docs, textos)
        self.coleta(dia=dia, documentos=registros)
        C.marcar_estado(P, ids=list(textos), coletado_em=dia.isoformat())
        # Coleta nova interrompida sem dados.json
        (nova / "documentos").mkdir(parents=True, exist_ok=True)
        (nova / "documentos" / "001_oficio.txt").write_text("parcial", encoding="utf-8")
        alvos = [p for cat, p in M.candidatos_limpeza() if cat.startswith("cópias antigas")]
        self.assertFalse(any(p.is_relative_to(ant) for p in alvos), alvos)

    def test_05_06_indice_busca_corrompido_reconstroi(self):
        p = self.coleta(esp="Ametistazul")
        self.assertEqual(Q.buscar("ametistazul")["total"], 1)
        (Q.pasta_indice() / f"{p.name}.json").write_text("{", encoding="utf-8")
        self.assertEqual(Q.buscar("ametistazul")["total"], 1)

    def test_05_07_revisao_anterior_avisa_e_gera_markdown(self):
        ant = self.coleta()
        _salvar(ant / "revisao.json", {"conclusao": "Parecer Alfa", "revisado_em": ONTEM.isoformat()})
        nova = R.caixa_dir() / HOJE.isoformat() / ant.name
        C.copiar_extras(ant, nova, (("revisao.json", "revisao_anterior.json"),))
        self.coleta(dia=HOJE, houve_andamento=True, andamentos=[_evento("Gerado documento 1234567")])
        cartao = R.revisao_cartao(P)
        self.assertIsNotNone(cartao)
        self.assertIn("anterior", cartao["texto"].lower())
        md = R.revisao_markdown(P)
        self.assertIn("Parecer Alfa", md)
        self.assertIn("anterior", md.lower())

    def _simular_saida(self, andamentos):
        self.coleta(
            data_chegada=f"{ONTEM - timedelta(days=3):%d/%m/%Y} 08:00",
            andamentos=[_evento("Autuação do processo", "08:00")],
        )
        with ExitStack() as pilha:
            for funcao, valor in (
                ("abrir_processo", None),
                ("ler_andamentos", andamentos),
                ("reabrir", None),
                ("listar_documentos", ("raiz", [])),
                ("voltar_controle", None),
            ):
                pilha.enter_context(patch.object(C, funcao, AsyncMock(return_value=valor)))
            sd = asyncio.run(C.consultar_saida(None, P, R.sei_un(), {}))
        C.marcar_estado(P, em_caixa=False, saida=sd)
        return sd

    def test_05_08_sobrestamento_nao_conta_como_envio_nem_media(self):
        sd = self._simular_saida([_evento("Sobrestamento do processo")])
        self.assertEqual(sd["como"], "Sobrestado")
        msg = R.desempenho_unidade()
        self.assertNotIn("enviados", msg)
        self.assertNotIn("em média", msg)

    def test_05_09_estatisticas_incluem_documentos_do_dia_da_saida(self):
        self._simular_saida([
            _evento("Processo remetido pela unidade " + R.sei_un(), unidade="SEINFRA/GAB"),
            _evento("Assinado documento 1234567", "10:01"),
            _evento("Gerado documento 1234567", "10:00"),
        ])
        msg = R.desempenho_mensagem(30, "m123")[0]
        self.assertIn("1 enviados", msg)
        self.assertIn("1 assinados", msg)
        self.assertIn("1 documentos gerados", msg)

    def test_05_10_utm_brasileira_agrupada_localiza(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError) as http:
            local = G.coordenadas_do_texto("E=686.300,000 N=8.163.625,000")
            http.assert_not_called()
        self.assertIsNotNone(local)
        self.assertIn("UTM", local[2])
        self.assertAlmostEqual(G._f_utm("8.163.625"), 8163625.0, places=2)
        self.assertAlmostEqual(G._f_utm("8163625.000"), 8163625.0, places=2)

    def test_05_11_paragrafo_ordinal_e_dispositivo_ausente(self):
        N_NORMAS.N.mkdir(parents=True, exist_ok=True)
        (N_NORMAS.N / "lei_9511_2014_drenagem.txt").write_text(
            "Art. 15. Caput fictício\n" + "\n".join(f"§ {i}º Texto fictício {i}" for i in range(1, 9)),
            encoding="utf-8",
        )
        linhas = N_NORMAS.linhas_do_artigo("lei_9511_2014_drenagem.txt", 15)
        self.assertEqual(N_NORMAS.selecionar(linhas, "§ 7º"), [0, 7])
        self.assertEqual(N_NORMAS.selecionar(linhas, "§ 9º"), [0])
        disp = F.dispositivos("Lei 9.511/2014, art. 15, § 7º")[0]
        self.assertEqual(re.findall(r"§ (\d+)", disp["texto"]), ["7"])

    def test_05_12_aspas_no_mapa_nao_quebram_relacionados(self):
        self.coleta(esp='"Residencial Alfa')
        self.coleta(T, esp="Obra")
        mapa = R.gerar_mapa()
        self.assertEqual(len(mapa.read_text(encoding="utf-8").splitlines()), 3)
        rel = V.atualizar(0)
        self.assertIsInstance(rel, dict)

    def test_05_13_estado_zero_bytes_aparece_em_estado_ilegivel(self):
        R.ARQ_GESTAO.write_bytes(b"")
        self.assertIn(R.ARQ_GESTAO.name, M.estado_ilegivel())


if __name__ == "__main__":
    unittest.main()
