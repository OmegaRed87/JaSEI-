"""Casos sintéticos. Rodar com ~/sei-venv/bin/python reproducoes/revisao.py."""
import json
import math
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "repo"))
os.environ.pop("SEI_EVENTOS_REAIS", None)
import sei_calculos as C
import sei_dwg as D
import sei_desenho as S
import sei_orcamento as O
import sei_tubos as T


def secao(entrada, nome):
    return next(s for s in C.conferir(entrada)[1].secoes if s["id"] == nome)


def trecho(m, j, **dados):
    return {
        "pv_mont": m, "pv_jus": j, "dn": "60 cm", "extensao": 50,
        "cota_fundo_mont": 100, "cota_fundo_jus": 99.5, **dados,
    }


def rede():
    campos = {"q_proj_ls": "0,10 m³/s"}
    unidades = secao({"rede": [trecho("A", "B", **campos)]}, "rede")["tabela"][0]
    assert unidades["Q norma (L/s)"] == 0.1
    print("Unidade vazão: 0,1 L/s × 100 L/s")

    trechos = [
        trecho("A", "C", q_proj_ls=100),
        trecho("B", "C", q_proj_ls=200),
        trecho("C", "D", q_proj_ls=100, cota_fundo_mont=99.5, cota_fundo_jus=99),
    ]
    montante = secao({"rede": trechos}, "rede")["tabela"][-1]
    assert montante["Q norma (L/s)"] == 100
    print("Confluência: 100 L/s × 300 L/s")

    t = trecho("A", "B", area_ha=1, cota_terreno_mont=102,
               cota_terreno_jus=99.5 + 0.6 + T.parede(0.6))
    linha = secao({"rede": [t]}, "rede")["tabela"][0]
    assert linha["Recobrimento (m)"] is None
    print("Recobrimento: None × 0,00 m")
    t = trecho("PV1", "LANÇAMENTO", area_ha=1, fora_da_via=False,
               cota_terreno_mont=101, cota_terreno_jus=100.5)
    itens = secao({"rede": [t]}, "rede")["itens"]
    recobrimentos = [i["status"] for i in itens if i["texto"].startswith("Recobrimento estimado")]
    assert recobrimentos == ["ALERTA"]
    print("Lançamento sob via com pontas igualmente rasas: ALERTA × VERIFICAR")
    chuva = 60 * 56.7928 * 2 ** ((0.1471 + 0.22 / 2 ** 0.09) * 0.6274) / (
        linha["tc montante (min)"] + 24.8
    ) ** 0.974711
    assert abs(linha["i (mm/h)"] - chuva) < 0.0051
    plena = math.pi * 0.6 ** 2 / 4 * (0.6 / 4) ** (2 / 3) * math.sqrt(0.01) / linha["n"]
    assert abs(linha["Q plena (L/s)"] - 1000 * plena) < 0.051
    assert abs(linha["Q norma (L/s)"] - chuva * 0.5 / 0.36) < 0.051
    y = linha["h/D (%)"] / 100
    angulo = 2 * math.acos(1 - 2 * y)
    area = 0.6 ** 2 * (angulo - math.sin(angulo)) / 8
    perimetro = 0.6 * angulo / 2
    v = (area / perimetro) ** (2 / 3) * math.sqrt(0.01) / linha["n"]
    assert abs(linha["V (m/s)"] - v) < 0.01
    assert math.isclose(C.n_retrocalculado(.6, .01, area * v, 1, hd=y), linha["n"])
    afluente = trecho("PV1", "PV2", area_ha=1)
    jusante = trecho("PV2", "PV3", dn=400, cota_fundo_mont=100, cota_fundo_jus=99)
    conflitos = secao({"rede": [jusante, afluente]}, "rede")
    assert conflitos["tabela"][0]["Trecho"] == "PV1→PV2"
    assert any(i["status"] == "VERIFICAR" and "fundo de chegada" in i["texto"] for i in conflitos["itens"])
    assert any(i["status"] == "ALERTA" and "geratriz superior" in i["texto"] for i in conflitos["itens"])
    jusante.update(dn=3000, cota_fundo_mont=97, cota_fundo_jus=96.5)
    degrau = secao({"rede": [afluente, jusante]}, "rede")
    assert any("Degrau de 2,50 m" in i["texto"] for i in degrau["itens"])
    print("IDF, Racional, Manning e lâmina:", linha["i (mm/h)"], linha["Q norma (L/s)"],
          linha["Q plena (L/s)"], linha["h/D (%)"], linha["V (m/s)"])


def reservatorio():
    r = {"area_ha": 20, "c_pos": 0.6, "tc_min": 15, "kc": 1.1,
         "volume_proj": 99999, "qs_proj": -1}
    s = secao({"reservatorio": r}, "reservatorio")
    assert any(i["ref"] == "Vazão de saída" and i["status"] == "OK" for i in s["itens"])
    print("Descarga negativa: OK × dado inválido")

    r.pop("qs_proj")
    lei = Path("/home/gustavo/sei_coleta/normas/lei_9511_2014_drenagem.txt")
    if lei.exists():
        texto = lei.read_text(encoding="utf-8")
        artigo = texto.split("Art. 15.", 1)[1].split("Art. 16.", 1)[0]
        alinea = artigo.split("\na)\n", 1)[1].split("\nb)\n", 1)[0]
        assert "Coeficiente de Escoamento Superficial" in alinea and "0,15" in alinea
        assert "vazão" not in alinea.lower()
        s = secao({"reservatorio": r}, "reservatorio")
        assert any("alínea a" in i["base"] and "máximo que a lei admite" in i["texto"] for i in s["itens"])
        print("Descarga não verificada: art. 15, V, a fixa o coeficiente, sem máximo literal de descarga")

    r.update(profundidade_util=2, d_orificio="300 mm", qs_proj=0.5, cd_orificio="")
    s = secao({"reservatorio": r}, "reservatorio")
    assert any(i["status"] == "VERIFICAR" and "não confere" in i["texto"] for i in s["itens"])
    esperado = 0.62 * math.pi * 0.3 ** 2 / 4 * math.sqrt(2 * 9.81 * 1.85)
    assert abs(s["tabela"][0]["Q saída (m³/s)"] - esperado) < 0.00006
    print("Cd vazio: VERIFICAR × ALERTA; orifício de referência:", round(esperado, 4))
    assert [C.tr_por_kc(k) for k in (1.2, 1.2001)] == [20, 10]
    chuva_20 = lambda t: 60 * 64.3044 * 20 ** 0.1471 / (t + 24.8) ** 0.974711
    pre = .15 * 20 * chuva_20(15) / 360
    volumes = [(t * .6 * 20 * chuva_20(t) / 360 - (t + 15) * min(pre, esperado) / 2) * 60
               for t in range(15, 1441)]
    assert abs(s["tabela"][0]["V necessário pela lei (m³)"] - max(volumes)) < .051
    print("Aron–Kibler: volume", round(max(volumes), 1), "m³; duração", volumes.index(max(volumes)) + 15, "min")


def terraplenagem():
    estacas = [{"estaca": str(i), "dist_m": dist, "area_corte_m2": area}
               for i, (dist, area) in enumerate([(0, 0), (20, 2), (20, 8), (60, 0)])]
    volumes = []
    for ordem in (estacas, list(reversed(estacas))):
        e = {"terraplenagem": {"vias": [{"estacas": ordem}]}}
        volumes.append(secao(e, "terraplenagem")["tabela"][0]["Corte semi-distância (m³)"])
    assert volumes == [180, 120]
    print("Estacas coincidentes: 180 ou 120 m³ × alertar sobre áreas conflitantes")
    estacas = [{"estaca": str(i), "dist_m": 20 * i, "area_corte_m2": 3,
                "cota_terreno": 100, "cota_greide": 99 + i / 10} for i in range(2)]
    for ordem in (estacas, list(reversed(estacas))):
        via = {"via": "Rua Aurora", "estacas": ordem, "espessura_pavimento_cm": 20}
        e = {"terraplenagem": {"vias": [via]}}
        assert secao(e, "terraplenagem")["tabela"][0]["Corte semi-distância (m³)"] == 60
        modelo = S.desenho_automatico("Corte no subleito da Rua Aurora", e)
        assert modelo is not None
        assert bool(S.figura(modelo)) == (ordem[0]["dist_m"] == 0)
    print("Estacas 20→0 m: conta dá 60 m³, mas figura fica vazia × mesmo perfil da ordem 0→20 m")


def planilha(pasta):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["J3"], ws["K3"] = "BDI =", 0.2
    for coluna, titulo in zip("ABCDEG", ("ITEM", "TABELA", "CÓD", "DISCRIMINAÇÃO", "UN", "QUANT.")):
        ws[f"{coluna}7"] = titulo
    for coluna, titulo in zip("HIJK", ("UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL")):
        ws[f"{coluna}8"] = titulo
    for coluna, valor in zip("ABCDEGHIJ", ("1.1", "COMP.", "CP01", "SERVIÇO", "M", 2, 100, "=H9*1.2", "=I9*G9")):
        ws[f"{coluna}9"] = valor
    original = pasta / "original.xlsx"
    wb.save(original)
    misto = pasta / "misto.xlsx"
    with ZipFile(original) as fonte, ZipFile(misto, "w") as alvo:
        for membro in fonte.namelist():
            conteudo = fonte.read(membro)
            if membro == "xl/worksheets/sheet1.xml":
                conteudo = conteudo.replace(b"<f>I9*G9</f><v />", b"<f>I9*G9</f><v>240</v>")
                conteudo = conteudo.replace(b"<f>I9*G9</f><v></v>", b"<f>I9*G9</f><v>240</v>")
            alvo.writestr(membro, conteudo)
    valores = openpyxl.load_workbook(misto, data_only=True)
    assert (valores.active["I9"].value, valores.active["J9"].value) == (None, 240)
    r = O.conferir(misto)
    assert r["itens"] == 0 and not any(a["aba"] in ("fórmulas", ws.title) for a in r["achados"])
    print("Cache parcial: 0 itens sem aviso da aba × 1 item de R$ 240 ou aviso em I9")

    assert O.num("1.234,56") == 1234.56 and O.r2(9286.46 * 0.75) == 6964.85
    ws["I9"] = "#N/D"
    ws["J9"] = 240
    literal = pasta / "erro.xlsx"
    wb.save(literal)
    assert any("#N/D" in a["texto"] for a in O.conferir(literal)["achados"])
    ws.merge_cells("C5:G5")
    ws["C5"] = "DATA BASE: SINAPI - AGOSTO/2026"
    segunda = wb.create_sheet("SEGUNDA")
    segunda["C5"] = "DATA BASE: SICRO - JULHO/2026"
    arq = pasta / "fontes Onerado.xlsx"
    wb.save(arq)
    bases, regime = O.data_base_da_planilha(arq)
    assert bases == {"SINAPI": "2026-08"} and regime == "onerado"
    print("Bases em duas abas: só SINAPI 2026-08 × SINAPI 2026-08 e SICRO 2026-07")


def desenho(pasta):
    p = pasta / "dwg.json"
    p.write_text('{"HEADER":{},"OBJECTS":[{"entity":"LINE"}', encoding="ascii")
    assert D.ler_json_grande(p) == ({}, [{"entity": "LINE"}])
    print("JSON truncado: 1 entidade aceita × erro de leitura")
    import ezdxf
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_lwpolyline([(0, 0, 1), (2000, 0, 0)], format="xyb")
    arq = pasta / "arco.dxf"
    doc.saveas(arq)
    des = D.do_dxf(arq)
    assert des["unid"] == 4
    compr = D.comprimento(des["ents"][0])
    assert compr == 2000
    print(f"DXF arco: {compr / 1000:.3f} m × {math.pi:.3f} m")


def verificacoes_adicionais(pasta):
    terra = 18 * 1.32 ** 2 * (1 - math.exp(-.30 / 1.32)) / .30
    assert math.isclose(T.carga(.6, 1, False)["ensaio"], terra / 1.5)
    assert T.classe_nbr(.6, 1, False)[0] == "PA1"
    assert T.classe_seinfra(.6, 2.03)[0] == "PA2"
    print("Tubo DN600: carga de ensaio sem roda", round(terra / 1.5, 2), "kN/m")
    z = 1 / 0.03
    h = 0.15
    area = z * h ** 2 / 2
    perimetro = math.hypot(h, z * h) + h
    capacidade = area * (area / perimetro) ** (2 / 3) * 0.01 ** .5 / C.N_SARJETA
    assert math.isclose(C.q_sarjeta(h, 0.01), capacidade)
    vcrit = math.sqrt(9.81 * 2 / 3)
    assert all(math.isclose(a, b) for a, b in zip(C.bueiro_canal("celular", 1, 2), (4 / 3 * vcrit, vcrit)))
    assert math.isclose(C.bueiro_orificio(2, 2), .63 * 2 * math.sqrt(4 * 9.81))
    assert math.isclose(C.h_dner(1e6, 20), 25)
    assert math.isclose(C.h_dner(1e6, 12), 34.25)
    assert [C._revest_min(n) for n in (1e6, 2e6, 6e6, 2e7, 6e7)] == [0, 5, 7.5, 10, 12.5]
    v = {"via": "Via sintética", "N": 2e6,
         "camadas": [{"camada": "revestimento", "material": "TSD", "espessura_cm": 5}]}
    itens = secao({"pavimento": [v]}, "pavimento")["itens"]
    assert any("Tabela 7" in i["ref"] and i["status"] == "OK" for i in itens)
    print("Tabela 7 em N 2 milhões: TSD de 5 cm com OK × alerta sobre o material recomendado")
    dner = Path("/home/gustavo/sei_coleta/normas/biblioteca/dner_667_metodo_pavimentos_flexiveis.txt")
    if dner.exists():
        texto = dner.read_text(encoding="utf-8")
        passagem = texto.split("No caso de ocorréncia de materiais", 1)[1][:500]
        assert "preferivel" in passagem and "1,00 m" in passagem
        entrada = {"pavimento": [{"cbr_subleito": 1.5, "cbr_substituicao": 8,
                                  "espessura_substituicao_cm": 90}]}
        itens = secao(entrada, "pavimento")["itens"]
        assert any(i["status"] == "VERIFICAR" and "manda substituir pelo menos" in i["texto"] for i in itens)
        print("DNER com CBR 1,5% e substituição de 90 cm: obrigação de 1 m × recomendação do método")

    w = 2.0
    y = 0.5
    area = w * y
    rh = area / (w + 2 * y)
    vazao = area * rh ** (2 / 3) * 0.01 ** .5 / .02
    c = {"canais": [{"q_m3s": vazao, "base_m": w, "altura_m": 1, "n": .02, "declividade": "1%"}]}
    assert secao(c, "canais")["tabela"][0]["Lâmina Manning (m)"] == .5
    assert math.isclose(C.volume_semidistancia([0, 20, 50], [2, 4, 6]), 3 * 20 + 5 * 30)
    s = secao({"dissipadores": [{"tipo": "bacia SAF", "v_ms": 3}]}, "dissipadores")
    assert s["tabela"][0]["Froude"] is None and any(i["status"] == "OK" for i in s["itens"])
    print("Dissipador SAF: OK com Fr indisponível × faixa de Fr não verificada")
    s = secao({"dissipadores": [{"tipo": "bacia SAF", "v_ms": 3, "lamina_m": .25}]}, "dissipadores")
    assert s["tabela"][0]["Froude"] == round(3 / math.sqrt(9.81 * .25), 2)
    hu = C.hut_vazao(1, 60, 86, 10, 24)
    tp = (60 / 8 / 2 + 0.6 * 60) / 60
    assert math.isclose(hu["tp"], tp) and math.isclose(hu["qp"], 2.08 / tp)
    assert math.isclose(hu["tb"], 2.67 * tp)
    assert abs(hu["vol_mm"] / hu["Pe"] - 1) < .015
    chuva_acum = [64.3044 * 10 ** .1471 * t / (t + 24.8) ** .974711
                  for t in (7.5 * i for i in range(25))]
    incrementos = sorted((f - i for i, f in zip(chuva_acum, chuva_acum[1:])), reverse=True)
    ordem_central = [11] + [i for d in range(1, 13) for i in (11 + d, 11 - d) if 0 <= i < 24]
    blocos = dict(zip(ordem_central, incrementos))
    chuva = efetiva = 0.0
    excesso = []
    armazenamento = 25400 / 86 - 254
    for i in range(24):
        chuva += blocos[i]
        util = max(chuva - .2 * armazenamento, 0)
        novo = util * util / (util + armazenamento)
        excesso.append((novo - efetiva) / 10)
        efetiva = novo
    base = 2.67 * tp
    resposta = [2.08 / tp * max(0, min(t / tp, (base - t) / (base - tp)))
                for t in (i / 8 for i in range(40))]
    convolucao = [0.0] * (len(resposta) + len(excesso) - 1)
    for i, e in enumerate(excesso):
        for j, u in enumerate(resposta):
            convolucao[i + j] += e * u
    assert math.isclose(max(convolucao), hu["Qmax"], rel_tol=1e-12)
    print("HUT: pico unitário", round(hu["qp"], 3), "m³/s/cm, pico de cheia", round(max(convolucao), 3), "m³/s e razão volume/chuva útil",
          round(hu["vol_mm"] / hu["Pe"], 4))
    print("Controles: Manning da sarjeta e canal, seção crítica/orifício de bueiro, ábaco e semi-distância")

    import sei_manutencao as M
    base = pasta / "manutencao"
    estado_a = base / "estado"
    estado_b = base / "unidades" / "GERCON" / "estado"
    cache = base / "cache_pdf"
    for d in (estado_a, estado_b, cache):
        d.mkdir(parents=True)
    agora = datetime.now()
    velho = agora - timedelta(days=M.LIMPEZA_PDF_DIAS + 2)
    arquivo = cache / "sintetico.pdf"
    arquivo.write_bytes(b"%PDF-sintetico")
    (estado_a / "sintetico.json").write_text('{"em_caixa": false}', encoding="ascii")
    os.utime(estado_a / "sintetico.json", (velho.timestamp(), velho.timestamp()))
    (estado_b / "sintetico.json").write_text('{"em_caixa": true}', encoding="ascii")
    with patch.object(M, "BASE", base):
        assert arquivo not in [p for _, p in M.candidatos_limpeza(agora)]
        (estado_b / "sintetico.json").write_text('{"em_caixa":', encoding="ascii")
        assert arquivo in [p for _, p in M.candidatos_limpeza(agora)]
    print("Limpeza: PDF compartilhado vira candidato com estado de GERCON ilegível × preservar")


def programacao(pasta):
    config = pasta / ".config/sei_coleta/telegram.json"
    existe, ler = Path.exists, Path.read_text
    with patch.object(Path, "home", return_value=pasta), \
         patch.object(Path, "exists", lambda p: p == config or existe(p)), \
         patch.object(Path, "read_text", lambda p, *a, **kw:
                      '{"token":"SINTETICO","chat_id":0}' if p == config else ler(p, *a, **kw)), \
         patch("os.chmod"):
        import sei_bot
        from jasei import rotinas as R
        from jasei import roteador as A
        from tests.test_melhoria_relogio import _dispara, _visto
    estado = _visto(datetime(2026, 11, 22, 12), "seg 04:00")
    assert _dispara(datetime(2026, 11, 22, 12, 10), "qua 04:00", estado) is None
    assert _dispara(datetime(2026, 11, 23, 4, 5), "qua 04:00", estado) is None
    estado = _visto(datetime(2026, 11, 22, 12), "seg 04:00")
    assert _dispara(datetime(2026, 11, 23, 4, 5), "qua 04:00", estado) == "2026-W48"
    print("Mudança detectada após o horário antigo: avaliação disparada × reinício não confirmado")

    estado = {"feitas": []}
    assert _dispara(datetime(2026, 11, 23, 13, 20), "sem horário", estado) == "2026-W47"
    print("Plano semanal com horário inválido: disparo fixo × aguardar horário semanal válido")

    agora = datetime(2026, 11, 23, 14, 0)
    janela = (agora - timedelta(hours=2), agora + timedelta(hours=3))
    plano = {"dados": {"sessao_pct": .75, "sessao_reinicia": janela[1].isoformat()}}
    with patch.object(R.Q, "PLANO", plano), patch.object(R.Q, "ler_cota", return_value={}), \
         patch.object(R.Q, "janela_atual", return_value=janela), \
         patch.object(R.Q, "fracao_janela", return_value=.75), \
         patch.object(R.Q, "controle_semanal", return_value=False):
        assert R.Q.cota_batida(agora) is None and R.Q.cota_permite(agora)[0]
    print("Janela diurna a 75%: chamada permitida × teto solicitado de 70%")

    from time import time
    from jasei import analise as AN

    cortes = pasta / "cortes.jsonl"

    def falha_com_corte(*_):
        cortes.write_text(json.dumps({"t": time(), "retomar_em": 0, "mb": 4000, "cmd": "sintetico"}) + "\n",
                          encoding="ascii")
        return -9, "", 0

    with patch.multiple(AN, ARQ_CORTES=cortes), patch.object(AN, "_rodar_claude", side_effect=falha_com_corte), \
         patch.object(AN, "tokens_ultimos", return_value={}), patch.object(R.Q, "cota_permite", return_value=(True, "")), \
         patch.object(R.Q, "registrar_uso_claude"), patch.object(R.N, "evento"), \
         patch.object(R.N.tarefa, "parar", False), patch.object(R, "tem_internet", return_value=False), \
         patch.object(AN, "aguardar_memoria") as memoria, \
         patch.object(R, "aguardar_conexao", return_value=False) as conexao:
        assert AN.rodar_claude("analisar-minucioso.md caso-sintetico") == (-9, "")
        assert conexao.called and not memoria.called
    print("Corte de memória com rede indisponível: vai para espera de conexão × reconhecer o corte registrado")

    cota = pasta / "cota_sintetica.json"
    cota.write_text('{"reset_semanal":"seg 04:00"}', encoding="ascii")
    with patch.object(R.Q, "ARQ_COTA", cota), \
         patch.object(R.N, "_gravar_json_atomico", side_effect=OSError("disco cheio")) as gravacao, \
         patch.object(R.N, "evento") as evento:
        assert R.Q.gravar_cota({"reset_semanal": "qua 04:00"}) is None
        assert gravacao.called and not evento.called
        assert R.Q.ler_cota() == {"reset_semanal": "seg 04:00"}
    print("Cota com escrita recusada: horário antigo e nenhum aviso × falha de persistência explícita")

    logs = pasta / "logs"
    logs.mkdir()
    marcador = "MARCADOR_SINTETICO_DE_DADO_PRIVADO"
    from queue import Empty, Queue
    fila = Queue()
    fila.put({"message": {"text": marcador}})
    fila.put({"callback_query": {"data": marcador}})
    get = fila.get
    with patch.object(fila, "get", side_effect=lambda: get(block=False)), \
         patch.object(A, "atender_update"), patch.object(A.time, "time", side_effect=[0, 1000, 0, 1000]), \
         patch.object(R.N, "evento") as evento:
        try:
            A._trabalhar_fila({"fila": fila})
        except Empty:
            pass
        assert [ch.kwargs["acao"] for ch in evento.call_args_list] == ["mensagem", "botão"]
    with patch.object(A, "tratar", side_effect=ValueError(marcador)), \
         patch.object(R.N, "enviar"), patch.object(R.N, "evento") as evento:
        A.atender_update({"message": {"text": "teste"}})
        assert marcador in evento.call_args.kwargs["erro"]
        erro = evento.call_args.kwargs
    eventos = [
        {"tipo": "lento", "acao": marcador, "segundos": 9},
        {"tipo": "lento", "acao": "botão", "segundos": 9},
        {"tipo": "lento", "acao": "mensagem", "segundos": 9},
        {"tipo": "erro", **erro},
    ]
    (logs / "eventos.jsonl").write_text("".join(
        json.dumps({**e, "t": datetime.now().isoformat()}) + "\n" for e in eventos), encoding="utf-8")
    journal = f"AÇÃO teste: texto · {marcador}\nERRO {marcador}\n"
    with patch.multiple(R.N, BASE=pasta, PASTA_LOGS=logs, ARQ_ATIVIDADE=pasta / "ausente"), \
         patch.object(R.subprocess, "run", return_value=type("Journal", (), {"stdout": journal})()), \
         patch.object(R.Q, "ler_cota", return_value={}), patch.object(R.Q, "linhas_tokens", return_value=[]):
        destino = R.gerar_log_estudo()
    with ZipFile(destino) as z:
        ev = [json.loads(l) for l in z.read("eventos_7dias.jsonl").decode().splitlines()]
        assert [e["acao"] for e in ev[:3]] == ["atendimento", "botão", "mensagem"]
        assert marcador in ev[3]["erro"]
        exportado = z.read("journal_72h.txt").decode()
        assert "[texto omitido]" in exportado and f"ERRO {marcador}" in exportado
    print("Dossiê: rótulos saneados; marcador preservado em erros de evento e journal")


if __name__ == "__main__":
    rede()
    reservatorio()
    terraplenagem()
    with TemporaryDirectory(prefix="jasei-revisao-") as tmp:
        raiz = Path(tmp)
        planilha(raiz)
        desenho(raiz)
        verificacoes_adicionais(raiz)
        programacao(raiz)
