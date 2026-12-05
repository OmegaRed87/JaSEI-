#!/usr/bin/env python3
"""Orçamento de recapeamento por área (custo por m²), no esqueleto dos modelos da unidade na raiz da pasta
`40_Tabelas Atuais`: "Orçamento Recapeamento 2025 - GOINFRA.xlsx" (reconstrução, fresagem + recape, lama) e
"Orçamento Micro + Fresa DNIT.xlsx" (microrrevestimento SICRO 1,5 cm; GOINFRA 44211 de 1,0 cm como alternativa e
queda, quando não há recursos da União, conforme a Instrução Normativa SEMAD nº 4, de 3 de dezembro de 2026
[IN 004/2026-SEMAD], art. 15, I e § 1º).

Preços: índices do robô (GOINFRA infra sem o BDI do cabeçalho; SICRO), ligantes pela planilha da ANP da unidade
(`sei_ligante`) com BDI reduzido, BDI da unidade por `sei_bdi.bdi_da_unidade("infra", mes)`.
Corrige os erros dos modelos: ligante em kg × R$/kg (os modelos multiplicam toneladas por R$/kg), DT só nos
transportes, CBUQ em m³ com preço por m³, estabilização granulométrica no volume compactado.

Terminal: python sei_recape.py <área m²> <solução> <AAAA-MM> <onerado|desonerado> [destino.xlsx]
"""
import re
import sys

import sei_ligante
import sei_tabelas
from sei_orcamento import brl, fmt, norm, oficial_do_item, pct, r2

MOD_GO = "Orçamento Recapeamento 2025 - GOINFRA.xlsx"
MOD_MICRO = "Orçamento Micro + Fresa DNIT.xlsx"
DIRETRIZ = "Diretrizes de Execução AMOB 2010, item 5"
A_CONFIRMAR = "premissa do modelo, a confirmar pelo orçamentista"
# nome: (valor, unidade, rótulo para o servidor, origem)
PREMISSAS = {
    "fresagem_cm": (3, "cm", "Espessura da fresagem", f"{MOD_GO}, quantitativos pavimentação!F18 (VOLUME E=3,0CM)"),
    "cbuq_reconstrucao_cm": (5, "cm", "Espessura do CBUQ na reconstrução",
                             f"{DIRETRIZ}; {MOD_GO}, quantitativos pavimentação!J12"),
    "cbuq_recape_cm": (3, "cm", "Espessura do CBUQ no recapeamento",
                       f"{DIRETRIZ}; {MOD_GO}, quantitativos pavimentação!H21"),
    "base_cm": (35, "cm", "Espessura da base de cascalho", f"{MOD_GO}, quantitativos pavimentação!I12"),
    "empolamento": (0.25, "fração", "Empolamento do cascalho no transporte",
                    f"{MOD_GO}, quantitativos pavimentação!T4"),
    "taxa_cm30_kg_m2": (1.2, "kg/m²", "Taxa de ligante na imprimação",
                        f"{MOD_GO}, quantitativos pavimentação!G4 (0,0012 t/m²)"),
    "taxa_rr1c_kg_m2": (0.5, "kg/m²", "Taxa de RR-1C na pintura de ligação",
                        f"{MOD_GO}, quantitativos pavimentação!H4 (0,0005 t/m²)"),
    "teor_cap": (0.06, "fração da massa", "Teor de CAP no CBUQ", f"{MOD_GO}, quantitativos pavimentação!I4"),
    "densidade_cbuq_t_m3": (2.4, "t/m³", "Densidade do CBUQ",
                            f"{MOD_GO}, quantitativos pavimentação!V12 e PAVIMENTAÇÃO!G22"),
    "tabela_micro": ("SICRO", "", "Tabela do microrrevestimento",
                     "Instrução Normativa SEMAD nº 4, de 3 de dezembro de 2026 [IN 004/2026-SEMAD], "
                     "art. 15, inciso I e § 1º (SICRO para infraestrutura de transportes e SINAPI para as demais obras; "
                     "GOINFRA também no inciso I quando não há recursos da União)"),
    "taxa_rc1ce_micro_kg_m2": (2.36, "kg/m²", "Taxa de RC1C-E no microrrevestimento SICRO de 1,5 cm",
                               f"{MOD_MICRO}, quantitativos pavimentação!G22"),
    "taxa_rc1ce_micro_goinfra_kg_m2": (1.4, "kg/m²", "Taxa de RC1C-E no microrrevestimento GOINFRA de 1,0 cm",
                                       f"{MOD_GO}, quantitativos pavimentação!H5 (taxa do micro 44211, lá com "
                                       f"RR-1C) — {A_CONFIRMAR}"),
    "taxa_rl1c_lama_kg_m2": (0.6, "kg/m²", "Taxa de RL-1C na lama",
                             f"{MOD_GO}, quantitativos pavimentação!J6 (0,0006 t/m²)"),
    "dt_jazida_km": (30, "km", "Distância até a jazida", f"{MOD_GO}, PAVIMENTAÇÃO!F13 — {A_CONFIRMAR}"),
    "dt_massa_km": (25, "km", "Distância da usina de asfalto", f"{MOD_GO}, PAVIMENTAÇÃO!F22 — {A_CONFIRMAR}"),
    "dt_entulho_km": (20, "km", "Distância até o bota-fora", f"{MOD_GO}, PAVIMENTAÇÃO!F29 — {A_CONFIRMAR}"),
    "ligante_imprimacao": ("CM-30", "", "Ligante da imprimação", f"taxa CM-30 de {MOD_GO}, quantitativos "
                           "pavimentação!G3:G4 (o modelo põe o preço da emulsão MB 01 nessa taxa)"),
    "dt_ligante_km": (None, "km", "Distância do frete do ligante",
                      "Portaria DNIT 1.977/2017; os modelos não incluem frete"),
    "indice_pav": (None, "", "Índice de pavimentação do mês", "reajuste do frete (jul/2014 = 270,237)"),
    "bdi": (None, "fração", "BDI", "BDI da unidade (12 - BDI INFRA)"),
    "bdi_reduzido": (None, "fração", "BDI reduzido (ligantes e frete)", "BDI reduzido da unidade (12 - BDI INFRA)"),
}
USADAS = {"reconstrucao": ["base_cm", "empolamento", "dt_jazida_km", "taxa_cm30_kg_m2", "ligante_imprimacao",
                           "taxa_rr1c_kg_m2", "cbuq_reconstrucao_cm", "teor_cap", "densidade_cbuq_t_m3",
                           "dt_massa_km"],
          "fresagem_recape": ["fresagem_cm", "dt_entulho_km", "taxa_rr1c_kg_m2", "cbuq_recape_cm", "teor_cap",
                              "densidade_cbuq_t_m3", "dt_massa_km"],
          "micro": ["tabela_micro", "taxa_rc1ce_micro_kg_m2"],
          "lama": ["taxa_rl1c_lama_kg_m2"]}
NOMES = {"reconstrucao": "reconstrução do pavimento", "fresagem_recape": "fresagem com recapeamento",
         "micro": "microrrevestimento a frio de 1,5 cm", "lama": "lama asfáltica fina"}
MICRO = {"SICRO": "4011410", "GOINFRA": "44211"}
# carga do fresado: o caminhão já trabalha junto da fresadora na composição 40470
CARGA_NA_FRESAGEM = ("carga no caminhão inclusa: a composição GOINFRA 40470 (relatório de composições da "
                     "infra de 10/2024, onerado, linha 12511) tem caminhão basculante 10 m³ junto da fresadora")
CONFIRMAR = "Premissa a confirmar pelo orçamentista: "


def _avisos(sol, p):
    """O que o orçamentista precisa confirmar ou saber do que ficou fora, por solução."""
    emp = pct(p["empolamento"])
    return {"reconstrucao": [
        "Não entram a remoção do pavimento antigo, a escavação da caixa nem o bota-fora: o modelo da unidade "
        "não tem esses serviços.",
        CONFIRMAR + f"a escavação da jazida está no volume da base compactada e o transporte no mesmo volume com "
        f"{emp} de empolamento, como no modelo. O critério de medição da GOINFRA para esses serviços não está na "
        "pasta da unidade; se a escavação for medida no volume natural, ela sobe.",
        CONFIRMAR + "a pintura de ligação sobre a base imprimada, como no modelo, só cabe se a imprimação ficar "
        "exposta antes do CBUQ."],
        "fresagem_recape": [
        CONFIRMAR + "o transporte do material fresado está no volume medido na pista, sem empolamento, como no "
        f"modelo; se a GOINFRA medir pelo volume solto da carga, ele sobe cerca de {emp}.",
        "A carga do material fresado não entra à parte: a composição GOINFRA 40470 de 10/2024 já tem o caminhão "
        "junto da fresadora (confirmar na edição da data-base)."],
        "micro": [CONFIRMAR + "o microrrevestimento não inclui o transporte da brita até a obra (a composição usa "
                  "brita comercial ou posta na pedreira)."],
        "lama": [CONFIRMAR + "a lama asfáltica não inclui o transporte da areia até a obra (a composição usa "
                 "areia posta na pedreira)."]}[sol]


def _esqueleto(sol, a, p):
    """[(item, tabela, código ou produto ANP, unidade esperada, quantidade, memória)] da solução para a área a."""
    if sol == "reconstrucao":
        vb, ec = a * p["base_cm"] / 100, p["cbuq_reconstrucao_cm"] / 100
        im = (f"{fmt(a)} m² × {fmt(p['taxa_cm30_kg_m2'])} kg/m²" if p["ligante_imprimacao"] == "CM-30"
              else f"{fmt(a)} m² × {fmt(p['taxa_cm30_kg_m2'])} kg/m² (taxa do CM-30)")
        base = [("1.1", "GOINFRA", "44052", "m2", a, f"área {fmt(a)} m²"),
                ("1.2", "GOINFRA", "40315", "m3", vb, f"{fmt(a)} m² × {fmt(p['base_cm'])} cm de base"),
                ("1.3", "GOINFRA", "44102", "m3km", vb * (1 + p["empolamento"]) * p["dt_jazida_km"],
                 f"{fmt(vb)} m³ × (1 + {fmt(p['empolamento'])} de empolamento) × {fmt(p['dt_jazida_km'])} km"),
                ("1.4", "GOINFRA", "44150", "m3", vb, f"{fmt(vb)} m³ de base compactada (sem empolamento)"),
                ("1.5", "GOINFRA", "44200", "m2", a, f"área de imprimação {fmt(a)} m²"),
                ("1.6", "ANP", p["ligante_imprimacao"], "kg", a * p["taxa_cm30_kg_m2"], im)]
        n = 7
    else:
        base, n, ec = [], 1, p["cbuq_recape_cm"] / 100
    if sol == "fresagem_recape":
        vf = a * p["fresagem_cm"] / 100
        base = [("1.1", "GOINFRA", "40470", "m3", vf,
                 f"{fmt(a)} m² × {fmt(p['fresagem_cm'])} cm; {CARGA_NA_FRESAGEM}"),
                ("1.2", "GOINFRA", "44011", "m3km", vf * p["dt_entulho_km"],
                 f"{fmt(vf)} m³ × {fmt(p['dt_entulho_km'])} km")]
        n = 3
    if sol in ("reconstrucao", "fresagem_recape"):
        v = a * ec
        t = v * p["densidade_cbuq_t_m3"]
        return base + [
            (f"1.{n}", "GOINFRA", "44201", "m2", a, f"área de CBUQ {fmt(a)} m²"),
            (f"1.{n + 1}", "ANP", "RR-1C", "kg", a * p["taxa_rr1c_kg_m2"],
             f"{fmt(a)} m² × {fmt(p['taxa_rr1c_kg_m2'])} kg/m²"),
            (f"1.{n + 2}", "GOINFRA", "44204", "m3", v, f"{fmt(a)} m² × {fmt(ec * 100)} cm"),
            (f"1.{n + 3}", "ANP", "CAP 50/70", "kg", t * p["teor_cap"] * 1000,
             f"{fmt(v)} m³ × {fmt(p['densidade_cbuq_t_m3'])} t/m³ × {fmt(p['teor_cap'] * 100)} % × 1.000 kg/t"),
            (f"1.{n + 4}", "GOINFRA", "44301", "tkm", t * p["dt_massa_km"],
             f"{fmt(v)} m³ × {fmt(p['densidade_cbuq_t_m3'])} t/m³ × {fmt(p['dt_massa_km'])} km")]
    if sol == "micro":
        tab = p["tabela_micro"]
        taxa = p["taxa_rc1ce_micro_kg_m2" if tab == "SICRO" else "taxa_rc1ce_micro_goinfra_kg_m2"]
        return [("1.1", tab, MICRO[tab], "m2", a, f"área {fmt(a)} m²"),
                ("1.2", "ANP", "RC1C-E", "kg", a * taxa, f"{fmt(a)} m² × {fmt(taxa)} kg/m²")]
    return [("1.1", "GOINFRA", "44208", "m2", a, f"área {fmt(a)} m²"),
            ("1.2", "ANP", "RL-1C", "kg", a * p["taxa_rl1c_lama_kg_m2"],
             f"{fmt(a)} m² × {fmt(p['taxa_rl1c_lama_kg_m2'])} kg/m²")]


def _un(u):
    return str(u or "").strip().lower().replace("²", "2").replace("³", "3").replace(" ", "")


def _oficiais(mes, fontes, alertas):
    """Índices GOINFRA e SICRO da edição mais nova com mês ≤ data-base: ({fonte: índice}, {fonte: AAAA-MM})."""
    idx, meses = {}, {}
    for fonte, arq, ler in (("GOINFRA", "GOINFRA_INFRA", sei_tabelas.indice_goinfra),
                            ("SICRO", "SICRO", lambda m: sei_tabelas.indice("SICRO", m))):
        if fonte not in fontes:
            continue
        ms = [m for m in sei_tabelas.meses_no_indice(arq) if m <= mes]
        if not ms:
            alertas.append(f"Não há tabela {fonte} até {mes[5:]}/{mes[:4]} no robô: itens {fonte} sem preço.")
            continue
        idx[fonte], meses[fonte] = ler(ms[-1]), ms[-1]
        if ms[-1] != mes:
            alertas.append(f"Tabela {fonte} de {ms[-1][5:]}/{ms[-1][:4]}, a mais nova até a data-base.")
    return idx, meses


def _bdi_unidade(mes, regime, alertas):
    """(obra, reduzido, origem) do BDI da unidade; None no que faltar, com alerta."""
    try:
        import sei_bdi
        b = sei_bdi.bdi_da_unidade("infra", mes)
    except ImportError:
        b = None
    if not b:
        alertas.append("BDI da unidade não encontrado (12 - BDI INFRA): informe o BDI e o BDI reduzido.")
        return None, None, None
    alertas += [f"BDI da unidade: {a}" for a in b.get("_alertas", [])] + ([b["_aviso"]] if b.get("_aviso") else [])
    reg = b.get(regime) or {}
    obra, red = reg.get("obra") or [], reg.get("reduzido") or []
    if not obra or not red:
        alertas.append(f"A edição {b['edicao']} do BDI ({b['arquivo']}) não traz o BDI {regime} completo: "
                       "informe o BDI e o BDI reduzido.")
    if len(obra) > 1 or len(red) > 1:
        alertas.append(f"A edição {b['edicao']} do BDI tem mais de um valor adotado; usei o primeiro.")
    return (obra or [None])[0], (red or [None])[0], f"{b['arquivo']} (edição {b['edicao']})"


def _micro_falta(oficiais, tab, regime):
    """Por que o microrrevestimento da tabela não serve (sem preço ou descrição de outro serviço); "" se serve."""
    achado = oficial_do_item(oficiais, tab, MICRO[tab], regime) if tab in oficiais else None
    if not achado:
        return f"não tem preço no regime {regime}"
    return "" if "MICRORREVEST" in norm(achado[0][1]) else f"não é de microrrevestimento na tabela ({achado[0][1]})"


def orcar(area_m2, solucao, mes, regime, **premissas):
    """Orçamento de `solucao` (reconstrucao, fresagem_recape, micro, lama) para `area_m2` na data-base `mes`
    (AAAA-MM) e `regime` (onerado/desonerado). Premissas alteráveis por nome (ver PREMISSAS).
    → {"itens", "total", "por_m2", "premissas", "alertas", "solucao", "titulo", "area_m2", "mes", "regime"}."""
    if solucao not in USADAS:
        raise ValueError(f"solução deve ser uma de {', '.join(USADAS)}")
    if not area_m2 or area_m2 <= 0:
        raise ValueError("a área deve ser maior que zero")
    errados = set(premissas) - set(PREMISSAS)
    if errados:
        raise TypeError(f"premissa desconhecida: {', '.join(sorted(errados))}")
    p = {k: premissas.get(k, v[0]) for k, v in PREMISSAS.items()}
    if p["tabela_micro"] not in MICRO:
        raise ValueError(f"tabela_micro deve ser uma de {', '.join(MICRO)}")
    alertas, titulo = [], NOMES[solucao]
    fontes = {"GOINFRA", "SICRO"} if solucao == "micro" else {e[1] for e in _esqueleto(solucao, area_m2, p)}
    oficiais, meses = _oficiais(mes, fontes, alertas)
    if solucao == "micro":
        tab, outra = p["tabela_micro"], "GOINFRA" if p["tabela_micro"] == "SICRO" else "SICRO"
        falta = _micro_falta(oficiais, tab, regime)
        if falta and not _micro_falta(oficiais, outra, regime):
            alertas.append(f"O código {tab} {MICRO[tab]} {falta}; usei o {outra} {MICRO[outra]}.")
            p["tabela_micro"] = outra
    esqueleto = _esqueleto(solucao, area_m2, p)
    bdi, red = p["bdi"], p["bdi_reduzido"]
    orig_bdi = {"bdi": "informado no pedido", "bdi_reduzido": "informado no pedido"}
    if bdi is None or red is None:
        b_obra, b_red, orig = _bdi_unidade(mes, regime, alertas)
        for nome, lido in (("bdi", b_obra), ("bdi_reduzido", b_red)):
            if p[nome] is None:
                orig_bdi[nome] = orig or "não encontrado"
        bdi = b_obra if bdi is None else bdi
        red = b_red if red is None else red
    ligantes = sei_ligante.precos(mes)
    if ligantes is None:
        alertas.append(f"Não há planilha da ANP da unidade (1-ANP) até {mes[5:]}/{mes[:4]}: ligantes sem preço.")
    else:
        alertas += ([ligantes["_aviso"]] if ligantes.get("_aviso") else []) + ligantes.get("_alertas", [])
    alertas += _avisos(solucao, p)
    itens, kg_ligante = [], 0.0
    for item, tabela, cod, un, q, memo in esqueleto:
        q = round(q, 2)
        it = {"item": item, "tabela": tabela, "codigo": cod, "descricao": cod, "unidade": un, "quantidade": q,
              "custo": None, "bdi": None, "preco": None, "total": None, "memoria": memo, "origem": ""}
        if tabela == "ANP":
            kg_ligante += q
            mb = sei_ligante.codigo_do_produto(ligantes, cod)
            it["bdi"] = red
            if mb:
                v = ligantes[mb]
                it.update(codigo=mb, descricao=v["descricao"], custo=v["preco_kg"], origem=v["origem"])
            else:
                alertas.append(f"Ligante {cod} não está na planilha da ANP da unidade: item sem preço.")
            itens.append(it)
            continue
        achado = oficial_do_item(oficiais, tabela, cod, regime) if tabela in oficiais else None
        it["bdi"] = bdi
        if achado:
            it["descricao"] = achado[0][1]
        if not achado:
            alertas.append(f"Código {tabela} {cod} não está na tabela do robô ({regime}): item sem preço.")
        elif _un(achado[0][2]) != un:
            alertas.append(f"Código {tabela} {cod}: a tabela traz a unidade {achado[0][2]}, e a quantidade foi "
                           f"calculada em {un}; item sem preço até conferir.")
        elif tabela == "GOINFRA" and not (oficiais["GOINFRA"].get("_bdi") or {}).get(regime):
            alertas.append(f"A tabela GOINFRA de {meses['GOINFRA'][5:]}/{meses['GOINFRA'][:4]} não informa o BDI "
                           f"embutido no preço ({regime}): {cod} sem preço, para não cobrar BDI duas vezes.")
        elif solucao == "micro" and "MICRORREVEST" not in norm(achado[0][1]):
            alertas.append(f"O código {tabela} {cod} não é de microrrevestimento na tabela ({achado[0][1]}): "
                           "item sem preço.")
        else:
            v = achado[0]
            it.update(custo=v[0], origem=f"índice {'GOINFRA_INFRA' if tabela == 'GOINFRA' else tabela}_"
                                         f"{meses[tabela]} ({regime})")
            if len(v) > 3:
                it["memoria"] += f"; custo = {fmt(v[3])} (preço GOINFRA com BDI) ÷ {fmt(1 + v[4], 4)}"
            m = re.search(r"(\d+(?:,\d+)?)\s*CM", norm(v[1])) if solucao == "micro" else None
            if m:
                titulo = f"microrrevestimento a frio de {m[1]} cm"
                if m[1] != "1,5":
                    alertas.append(f"O microrrevestimento {tabela} {cod} é de {m[1]} cm (o da SICRO é de 1,5 cm); "
                                   f"taxa de emulsão de {fmt(p['taxa_rc1ce_micro_goinfra_kg_m2'])} kg/m², "
                                   f"{A_CONFIRMAR}.")
        itens.append(it)
    if p["dt_ligante_km"] is None:
        alertas.append("Ligantes no preço da distribuidora (ANP), sem frete até a obra: informe a distância do "
                       "frete do ligante e o índice de pavimentação do mês para incluí-lo.")
    else:
        f = sei_ligante.frete(p["dt_ligante_km"], indice_atual=p["indice_pav"])
        it = {"item": f"1.{len(itens) + 1}", "tabela": "DNIT", "codigo": "Portaria 1.977/2017",
              "descricao": "Transporte de material asfáltico (rodovia pavimentada), sem ICMS", "unidade": "t",
              "quantidade": round(kg_ligante / 1000, 2), "custo": None, "bdi": red, "preco": None, "total": None,
              "memoria": f"{fmt(kg_ligante)} kg de ligantes; frete {f['memoria']}",
              "origem": "Portaria DNIT 1.977/2017 (1-ANP/ANP_2022_03/IN 1977_2017.pdf)"}
        if f["aviso"]:
            alertas.append(f["aviso"] + " Frete do ligante sem preço.")
        else:
            it["custo"] = round(f["valor"], 4)
        itens.append(it)
    if bdi is None or red is None:
        alertas.append("Sem BDI os itens ficam sem preço com BDI.")
    for it in itens:
        if it["custo"] is not None and it["bdi"] is not None:
            it["preco"] = r2(it["custo"] * (1 + it["bdi"]))
            it["total"] = r2(it["quantidade"] * it["preco"])
    sem = [it["item"] for it in itens if it["total"] is None]
    if sem:
        alertas.append(f"Total incompleto: {len(sem)} item(ns) sem preço ({', '.join(sem)}).")
    total = r2(sum(it["total"] or 0 for it in itens))
    nomes = USADAS[solucao] + ["dt_ligante_km", "indice_pav"]
    if solucao == "micro" and p["tabela_micro"] == "GOINFRA":
        nomes[nomes.index("taxa_rc1ce_micro_kg_m2")] = "taxa_rc1ce_micro_goinfra_kg_m2"
    lista = [{"nome": k, "rotulo": PREMISSAS[k][2], "valor": p[k], "unidade": PREMISSAS[k][1],
              "origem": "informado no pedido" if k in premissas else PREMISSAS[k][3]}
             for k in nomes if p[k] is not None or k in premissas]
    lista += [{"nome": n, "rotulo": PREMISSAS[n][2], "valor": v, "unidade": "fração", "origem": orig_bdi[n]}
              for n, v in (("bdi", bdi), ("bdi_reduzido", red))]
    return {"itens": itens, "total": total, "por_m2": r2(total / area_m2), "premissas": lista, "alertas": alertas,
            "solucao": solucao, "titulo": titulo, "area_m2": area_m2, "mes": mes, "regime": regime}


def planilha(resultado, destino):
    """Grava o orçamento em .xlsx simples: aba Orçamento (preço e total por fórmula), Premissas e Alertas."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Orçamento"
    r = resultado
    ws.append([f"Recapeamento por área — {r['titulo']} — {fmt(r['area_m2'])} m² — data-base "
               f"{r['mes'][5:]}/{r['mes'][:4]} — {r['regime']}"])
    ws.append([])
    ws.append(["ITEM", "TABELA", "CÓD", "DISCRIMINAÇÃO", "UD", "QUANT.", "CUSTO SEM BDI", "BDI", "PREÇO COM BDI",
               "TOTAL", "MEMÓRIA DE CÁLCULO", "ORIGEM DO PREÇO"])
    ini = ws.max_row + 1
    for it in r["itens"]:
        n = ws.max_row + 1
        ws.append([it["item"], it["tabela"], it["codigo"], it["descricao"], it["unidade"], it["quantidade"],
                   it["custo"], it["bdi"],
                   f"=ROUND(G{n}*(1+H{n}),2)" if it["custo"] is not None and it["bdi"] is not None else None,
                   f"=ROUND(F{n}*I{n},2)" if it["total"] is not None else None, it["memoria"], it["origem"]])
    fim = ws.max_row
    ws.append(["", "", "", "TOTAL", "", "", "", "", "", f"=SUM(J{ini}:J{fim})"])
    ws.append(["", "", "", "CUSTO POR m²", "", "", "", "", "", f"=ROUND(J{fim + 1}/{r['area_m2']},2)"])
    for col, larg in zip("ABCDEFGHIJKL", (6, 9, 12, 60, 6, 12, 12, 8, 12, 14, 60, 60)):
        ws.column_dimensions[col].width = larg
    for row in ws.iter_rows(min_row=ini, max_row=fim + 2):
        for c in row[5:10]:
            c.number_format = "0.00%" if c.column_letter == "H" else "#,##0.00"
    wp = wb.create_sheet("Premissas")
    wp.append(["PREMISSA", "VALOR", "UNIDADE", "ORIGEM"])
    for q in r["premissas"]:
        wp.append([q["rotulo"], q["valor"], q["unidade"], q["origem"]])
    wa = wb.create_sheet("Alertas")
    for a in r["alertas"] or ["Nenhum."]:
        wa.append([a])
    wb.save(destino)
    return destino


def texto(resultado):
    """Resumo em linguagem simples, com o custo por m²."""
    r = resultado
    cab = [f"🛣️ Orçamento de {r['titulo']}", "",
           f"📐 Área: {fmt(r['area_m2'])} m²",
           f"📅 Data-base: {r['mes'][5:]}/{r['mes'][:4]}",
           f"🏷️ Regime: {'sem' if r['regime'] == 'onerado' else 'com'} desoneração",
           f"💰 Total com BDI: {brl(r['total'])}",
           f"📏 Custo por m²: {brl(r['por_m2'] or 0)}"]
    itens_txt = [f"• {it['descricao'][:70]}: {fmt(it['quantidade'])} {it['unidade']}"
                 + (f" × {brl(it['preco'])} = {brl(it['total'])}" if it["total"] is not None else " — sem preço")
                 for it in r["itens"]]
    prem_txt = [f"• {q['rotulo']}: " + (pct(q["valor"]) if q["unidade"].startswith("fração") else
                                         f"{fmt(q['valor'], 4) if isinstance(q['valor'], float) else q['valor']} "
                                         f"{q['unidade']}".strip()) for q in r["premissas"] if q["valor"] is not None]
    alert_txt = [f"• {a}" for a in r["alertas"]]

    def montar(ni, na):
        L = list(cab)
        L += ["", "📋 Itens:", ""] + itens_txt[:ni]
        if ni < len(itens_txt):
            L.append(f"… e mais {len(itens_txt) - ni}")
        L += ["", "📌 Premissas (confirme antes de usar):", ""] + prem_txt
        if alert_txt:
            L += ["", "⚠️ Atenção:", ""] + alert_txt[:na]
            if na < len(alert_txt):
                L.append(f"… e mais {len(alert_txt) - na}")
        return "\n".join(L)

    return montar(len(itens_txt), len(alert_txt))   # completo: itens e alertas não podem sumir (o envio parte se precisar)


if __name__ == "__main__":
    a = sys.argv[1:]
    res = orcar(float(a[0]), a[1], a[2], a[3])
    print(texto(res))
    if len(a) > 4:
        print(planilha(res, a[4]))
