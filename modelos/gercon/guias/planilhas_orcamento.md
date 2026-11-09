# Planilhas de orçamento — formatos encontrados e o que importa para a conferência automática

Inspeção com openpyxl (`/home/gustavo/sei-venv/bin/python`), valores em cache (`data_only`). `.xls/.xlsb` convertidos para `.xlsx` em `_xls/`. Saídas brutas: `_xls/insp/*.txt` (scripts `xlsx_inspect.py`, `xlsx_sheets.py`).
Referência do desenho (§ 5.6): **Rua da Divisa R03** — 18 abas (RESUMO com quadro "TABELAS REFERENCIAIS", PREL/PAV/GAP/INT/PROJETO EXECUTIVO com MEMÓRIA DE CÁLCULO, L PAV/L GAP, COMPOSIÇÕES "CP nn", MAPA DE COTAÇÃO, BDI 22,00%/18,98%, CRONOGRAMA, EVENTOGRAMA, ABC).

Foram identificados **quatro formatos**:

| Formato | Onde | Quem fez |
|---|---|---|
| **F1 "infra SEINFRA"** (família Rua da Divisa) | João Leite R07, Petrópolis R11/R12 | GERCON |
| **F2 "edificação/remanescente"** (Memorial–Orçamento–Composições–Mapa–BDI–Cronograma–ABC) | PECs R04/R05 | GERCON, a partir do orçamento da contratada anterior |
| **F3 "paramétrico de contratação integrada"** | 05 Bairros R02 | GERCON |
| **F4 "projetista 5281.RB"** (orçamento sintético + MC + CPU + ANEXO de DTs) | Botafogo | projetista (Hidrostudio), revisado pela GERCON/GEREST |
| (F5) comparativo de ata | CIMLAGO, CDS | GERCON |

---

## F1 — João Leite R07 (`Atualização R.07`) e Petrópolis R12

### João Leite R07 — `2.05_Anexo V_Orcamento_Onerado/Desonerado_Av. João Leite_R07.xls`, `2.08_Anexo VIII_Memorial de Cálculo_R07.xls`
- **20 abas:** RESUMO ; PRELIMINARES ; L. PAV ; PAV JOÃO LEITE ; L. REC. ; REC SANTA GENOVEVA ; L. GAP ; RECUPERAÇÃO ; GAP ; PROJETO EXECUTIVO JOÃO LEITE ; COMPOSIÇÕES ; MAPA DE COTAÇÃO ; EVENTOGRAMA ; CRONOGRAMA ; BDI ; BDI PROJETOS ; DT CASCALHO ; DT ATERRO ; DT BRITA ; DT CBUQ.
- **RESUMO (cabeçalho, r1–r8):** SERVIÇO; LOCAL; "DATA BASE: DNIT JULHO 2026 / SINAPI AGOSTO 2026 - …"; `BDI = 0,22` e `BDI REDUZIDO = 0,1898` (desonerado: 0,2563 / 0,2253); quadro **TABELAS REFERENCIAIS** em colunas laterais: GOINFRA INFRA JUNHO/2026 · DNIT JULHO/2026 · SINAPI AGOSTO/2026 · ANP AGOSTO/2026; quadro **DISTÂNCIAS DE TRANSPORTE (KM)**: LOCAL 1 · ATERRO SANITÁRIO 16,8 · BRITA 21,8 · CASCALHO 12,2 · CBUQ 20,8; contagem de bocas de lobo (simples 16, dupla 43, tripla 60); duração 6 meses; responsável técnico com CREA.
- Grupos do RESUMO: 1.0 Serviços preliminares · 2.0 Terraplenagem e pavimentação · 3.0 Recuperação · 4.0 Galerias de águas pluviais · 5.0 Projeto executivo · TOTAL GERAL COM BDI.
- Valores: onerado **R$ 13.124.519,22** (= Justificativa do Preço de 07/10/2026) × desonerado **R$ 13.398.262,52** → onerado vantajoso.
- **BDI** (aba com 4 colunas): "BDI MÉDIO TCU ONERADO" (AC 4,01; S+G 0,40; R 0,56; DF 1,11; L 7,30; I 6,65 = PIS 0,65 + COFINS 3,00 + ISS 3,00) → **22,00%**; "ALTERADO ISS ONERADO" (AC 3,45; S+G 0,48; R 0,85; DF 0,85; L 5,11) → **18,98%** reduzido; "AGETOP DESONERADO" (CPRB 4,5%) → 27,26% e reduzido 17,27%. O RESUMO desonerado usa 25,63%/22,53% (= `BDI_TCU_MÉDIO_2026_04.xlsx` do Botafogo). Fórmula Ac. TCU 2.622/2013.
- **BDI PROJETOS** (tabela de consultoria): AC 10% CD, DF 1,35%, R 0,71%, S+G 0,14%, L 12%, PIS 1,65%, COFINS 7,60%, ISS 3% → **41,53% sobre CD** (29,35% sobre PV).
- DT por aba própria (prints de rota) em vez de só um quadro no RESUMO.
- **Diferenças vs. R03 da Rua da Divisa:** +L. REC/REC/RECUPERAÇÃO (disciplina recuperação), +BDI PROJETOS, +4 abas DT, sem aba ABC, sem aba INT; memória de cálculo em **workbook separado** (Anexo VIII), não em coluna; RESUMO rotula SICRO como "DNIT".
- **Abas de entrada (o que o 📐 robô preenche):** `L. GAP ` — cabeçalho na linha 4; blocos "REDE 01"/"REDE 02" com uma linha por trecho (A–E = PV, nº, "-", PV, nº), entradas sem fórmula em F (comprimento), G (seção Ø m), H (simples/dupla/tripla), I (classe ou POLIETILENO), L/M (profundidade do PV a montante/jusante) e O (largura da vala, premissa 2,8); J, K, N, P–X são fórmulas; TOTAIS na linha 39, lida pelas abas de itens (`GAP '!G12 = 'L. GAP '!P39…`). As redes do quadro do projetista não seguem a numeração dos blocos (o quadro "Rede 1" rev 03 = bloco REDE 02). `L. PAV ` (linha 14: estaqueamento, comp., largura útil, caimento, tráfego, espessura CBUQ; linha 19 "QUANT. CONFORME PROJETO") e `L. REC.` (segmentos de recuperação) ainda à mão. Gabaritos do robô: `modelos/gercon/orcamento/` (R07).
- ⚠️ **Memorial de Cálculo R07 dessincronizado:** RESUMO com DNIT ABRIL/2026, SINAPI JULHO/2026, GOINFRA ABRIL/2025, ANP JUNHO/2026 e `#REF!` nos totais.

### Simulação R.07 (06/11/2026)
- `Simulação Lançamento x Sem Lançamento.xls` (6 abas: RESUMO, EVENTOGRAMA, DT CASCALHO/ATERRO/BRITA/CBUQ): total R07 R$ 13.124.519,22; GAP R$ 7.204.047,01 decomposta em **rede sem lançamento R$ 4.399.289,89 (33,52%)** + **apenas lançamento R$ 2.804.757,12 (21,37%)**.
- `Apenas Lançamento.xls` (total R$ 8.725.229,33) e `Rede sem lançamento.xls` (total R$ 10.390.650,49; GAP R$ 4.470.178,28) — cópias do R07 com a GAP reduzida.
- **Finalidade (inferência):** medir quanto custa a estrutura de lançamento para decidir licitar/executar a rede sem ela ou em etapa própria. ⚠️ GAP da "Rede sem lançamento" (4.470.178,28) ≠ valor da simulação (4.399.289,89): diferença R$ 70.888,39 a conferir.

### Petrópolis R12 — `Novo Orçamento Onerado Jd Petrópolis - R12 - Outubro 2026.xlsx` (R11 tem a mesma estrutura)
- **20 abas:** RESUMO ; PREL I ; L GAP I ; GAP I ; L PAV I ; PAV I ; MEIO FIO ; L BACIA ; BACIA ; PROJETO ; COMPOSIÇÕES ; MAPA DE COTAÇÃO ; EVENTOGRAMA ; BDI PROJETOS ; BDI ; MEMÓRIA DE CÁLCULO PREL. ; MEMÓRIA DE CÁLCULO GAP ; MEMÓRIA DE CÁLCULO PAV ; MEMÓRIA DE CÁLCULO BACIA ; Plan1.
- RESUMO: nº de processo na célula de título (22.18.000000663-1); "DATABASE: SICRO ONERADO - JULHO/2026 / SINAPI ONERADO - AGOSTO/2026"; TABELAS REFERENCIAIS: SICRO JUL/2026, GOINFRA JUN/2026, SINAPI AGO/2026, ANP AGO/2026; DTs (aterro 2,6; bota-fora 2,6; CBUQ 21,7; brita 23,9; cascalho 18,8); BDI 22,00% / 18,98%.
- Abas de serviço: ITEM | TABELA ("SICRO REF.", "SICRO MO.", "SICRO EQ.", "SICRO MA.", "SINAPI REF.", "GOINFRA INFRA INS.") | CÓD | DISCRIMINAÇÃO | UN | DT (km) | QUANT. | UNITÁRIO | UNITÁRIO C/ BDI | PARCIAL | TOTAL | MEMÓRIA DE CÁLCULO (texto da fórmula e origem: "Conforme arquivos SEI nº …", "Quantidades fornecidas pelo projetista", "Estimado").
- Administração local em **SICRO MO mensalista** (P9812 engenheiro etc.), não SINAPI horista (diferente do paramétrico 05 Bairros).
- COMPOSIÇÕES "CP nn" com insumos SICRO/SINAPI/GOINFRA; PROJETO com SICRO/GOINFRA consultoria out/2025 e **BDI SICRO PROJETOS 41,53%**.
- MAPA DE COTAÇÃO: 3 fornecedores com razão social, CNPJ, contato, **data do contato**, e-mail, telefone; preço adotado. ⚠️ datas 20/12/2023, 01/02/2024 e 20/02/2024 num orçamento de out/2026.
- ⚠️ Totais: RESUMO R$ 1.647.781,86 × EVENTOGRAMA R$ 1.646.496,94 × Justificativa R$ 1.641.406,01.
- **Diferenças vs. R03:** abas de memória separadas por disciplina; disciplina BACIA; sem ABC e sem CRONOGRAMA (só EVENTOGRAMA, coerente com semi-integrada); BDI PROJETOS.

## F2 — PECs R04/R05 (edificação, remanescente)

Arquivos por lote: `ORÇAMENTO ONERADO_LOTE 0x … - R05 (VANTAJOSO).xlsx` (9 abas) e `ORÇAMENTO DESONERADO_… - R05.xlsx` (7 abas).
- **Abas:** Memorial ; Orçamento ; Composições ; Mapa ; BDI ; D aterro ; Cronograma ; (onerado) ABC ; ABC (2).
- **Memorial** = quadro do remanescente: ITEM | REF | COD | DESCRIÇÃO | UND | **23ª MEDIÇÃO QDES PREVISTAS** | **RELATÓRIO (A REALIZAR)** | ORÇAMENTO CONSÓRCIO | ORÇAMENTO SEINFRA ATUAL | MEMORIAL (justificativa textual: "NÃO CONSTA NA OBRA", "REBOCO SOLTO…", "USANDO DE MORADOR"). É a peça-chave do remanescente.
- **Orçamento:** cabeçalho com ONERADO/DESONERADO, `BDI Normal` e `BDI Reduzido`, OBRA, LOCAL, **"TABELAS REFERENCIAIS: SINAPI Julho 2026 - GOINFRA Abril 2026"**, "REVISÃO: 05 - Atualização"; colunas S/BDI | C/BDI | PARCIAL | TOTAL. Coluna REF com códigos de fonte: **S** (SINAPI), **G** (GOINFRA), **C** (composição própria, C01…C109), **I-S** (insumo SINAPI).
- **BDI:** onerado **23,19% / 18,65%**; desonerado **26,86% / 22,18%**. A aba traz 4 quadros: "GOINFRA ALTERADO ISS", "BDI MÉDIO TCU" (Acórdão 2.622/2013), "GOINFRA" e "BDI MÉDIO TCU ALTERADO ISS" (Acórdão 1.425/20xx citado para GOINFRA). Valores diferentes dos 22,00%/18,98% de infraestrutura → **o robô deve aceitar BDI por tipo de obra** (edificação × infra) e checar pela fórmula.
- **Mapa** de cotação com data do contato (jul–ago/2026 no R05 → atende os 6 meses da PGM).
- **Cronograma** 6 meses (30…180 dias), linha "TOTAL SIMPLES COM BDI" = total do orçamento; **ABC** com % acumulado (usada para as parcelas de maior relevância ≥ 4%).
- Totais lote 01 R05: onerado R$ 1.913.291,56; desonerado R$ 1.933.442,45.
- Encargos sociais: PDF à parte (`Encargos Sociais.pdf`, `ENCARGOS_SOCIAIS_SINAPI_11-22-mesclado.pdf`).
- Orçamentos de origem: `PC1_ORC_POC_000_EXE_RL00_02 - 300415.xlsb` (R03, projetista) e `PRAÇA PEC … REV 07_ONERADA.xls` (contratada anterior).
- **Diferenças vs. R03:** não há abas por disciplina nem RESUMO com quadro de tabelas (a referência está numa linha do cabeçalho); memória de quantidades é a aba Memorial (executado × a realizar); sem eventograma (preço unitário).

## F3 — 05 Bairros R02 (paramétrico)

`2.16_Anexo 16 Orçamento Paramétrico 05 Bairros R02.xlsx` — **15 abas:** RESUMO ; EVTG-LT01-CARA ; EVTG-LT02-ITANHANGÁ ; EVTG-LT03-MANS ; CRITÉRIOS DE PAGAMENTO ; RESULTADO FINAL ; BAIRROS LICITAÇÃO ; PARAMÉTRICOS ; RISCOS ; PROJETO Lote1/2/3 ; ADM Lote1/2/3.
- "DATA BASE DOS PREÇOS: GOINFRA INFRAESTRUTURA JULHO 2023 - ONERADA"; projetos "GOINFRA PROJETOS E CONSULTORIA JULHO 2023"; administração "SINAPI JULHO 2023 ONERADA".
- PARAMÉTRICOS: preço/m² de pavimentação (preliminares, pavimentação), GAP por m² de área do bairro, lançamento por m, a partir de 2 orçamentos-paradigma (Sítio de Recreio Ipê, Chácara São Joaquim) atualizados (`Editáveis/Atualização dos Orçamentos de Referência/*.xls`).
- RISCOS: **taxa de risco 5,15%** (média de aditivos de 5 bairros, "aditivos calculados na GERCCV") aplicada sobre obra e administração.
- ADM: BDI **21,09%** e reduzido **11,77%** (2023); PROJETO: GOINFRA consultoria, **encargos sociais 84,04%**.
- EVTG (eventograma por lote, meses de projeto + obra) e CRITÉRIOS DE PAGAMENTO (pesos por evento) → art. 46 § 9º.
- Proposta da licitante analisada no mesmo formato (17 abas, + BDI e Enc. Soc. da empresa).

## F4 — Botafogo (projetista 5281.RB)

`ORC_MARGINAL-BOTAFOGO_R04-geral.xlsx` (11 abas: ORC_MARGINAL-BOTAFOGO ; CRONOGRAMA ; MC-BARRAGEM ; MC-PARQUE BOTAFOGO ; MC - CANAL ; MC - POLDER ; MC-TRECHO EMERGENCIAL ; MC - REMOÇÃO TRAVESSIAS ; MC-AREIAO ; CPU ; ANEXO), `5281.RB.A4.086-ORC-EMERGENCIAL_R08.xlsx` (ORC_BARRAGEM-1 ; MEMORIA_BARRAGEM ; MEMORIA_POLDER ; CRONOGRAMA ; COMPO ; MEMOR.) e um ORC por estrutura (Areião R04, Canal Areião Rev01, Canal e Recapeamento R03, Leste-Oeste R01, Barragem-1 R02, Estrutura 2 R04, Remoção Travessias R05, Polder R04).
- Cabeçalho com **várias bases**: SINAPI-GO FEV ou MAR/2026; GOINFRA DEZ/2025 ou FEV/2026; SICRO JAN/2026; **SANEAGO DEZ/2024; SABESP SET/2024 ou JAN/2026; SP ÁGUAS JUL/2025; SUDECAP JAN/2026; INFRA-SP JAN–FEV/2026; MERCADO SET/2025**; ARQUIVO e DATA (revisão).
- Colunas: ITEM | FONTE (SUDECAP, SICRO, SINAPI…) | CÓD | DESCRIÇÃO | UN | QUANT | UNIT | TOTAL. BDI no emergencial: 22,00%/18,98% (onerado) e 25,63%/22,53% (desonerado).
- **CPU** = composições próprias ("CPU-001 Demolição de gabião, ref. SUDECAP 02.16.04" com insumos SICRO). **MC-*** = memória de cálculo por estrutura com referência a desenho ("CONF. DES. PLANTA GERAL"). **ANEXO** = distâncias (aterro sanitário 15,7 km; brita 10,8 km; terra 14,2 km).
- `BDI_TCU_MÉDIO_2026_04.xlsx`: abas "BDI SEINFRA 04_2026_ONERADA" (22,00%/18,98%; também 21,24%/11,85% numa célula auxiliar), "…_DESON" (25,63%/22,53%; coluna com `#REF!`) e "BDI 3,0% acórdão GAP" (31,16%, Ac. TCU 1.425 — parâmetros de "fluvial", conforme o Roteiro "Definir BDI – Fluvial TCU").
- **Diferenças vs. R03:** fontes fora do rol do art. 23 § 2º e IN SEMAD (tabelas de outros estados/concessionárias) e algumas com mais de 1 ano; sem colunas de unitário com BDI por item; MEMÓRIA em abas separadas.

## F5 — Comparativo de ata (CIMLAGO / CDS)

`Anexo 5 Planilha Orçamentária 3.xlsx` (15 abas: SICRO MO ; GOINFRA MO ; GOINFRA MA ; RESUMO ; ABC-2 ; PLANILHA ORÇAMENTÁRIA ; ANEXO 5 ; ADESÃO ; DEMANDA ; COMPOSIÇÃO ; BDI ; EQUIPAMENTO-SICRO ; COTAÇÃO ; ANEXO 3 - DEMANDA ; EMPRESA) e `x-ANÁLISE ATA CIMLAGO-1.xlsx` / `ANÁLISE ATA CDS.xlsx` (mesmo modelo, 11 abas).
- "Anexo 8: Planilha Comparativa de Preços": item SUDECAP | QUANT. TOTAL | **QUANT. A SER ADERIDA 50%** | preço da ata (data-base abr/24, BDI 20,21%) × **preço paradigma SEINFRA** (SICRO 07/2025, BDI 45,11%) | % de diferença.
- RESUMO: total SEINFRA (50%) R$ 33.119.294,07 × ata (50%) R$ 22.475.447,43 → desconto 32,1%; com desconto adicional R$ 22.178.855,71 (33,0%).
- Insumos: GOINFRA Tabela 314 Projetos e Consultoria (ago/25, data-base 01/06/2025), SICRO MO consultiva.

---

## O que a conferência automática precisa saber (síntese)

1. **Detectar o formato** pela lista de abas (F1: RESUMO + PREL/PAV/GAP + L *; F2: Memorial/Orçamento/Composições/Mapa; F3: PARAMÉTRICOS/RISCOS/EVTG; F4: ORC_* + MC-* + CPU). Não supor o layout da Rua da Divisa.
2. **Data-base:** ler do RESUMO (F1: quadro TABELAS REFERENCIAIS e linha "DATA BASE"), do cabeçalho "TABELAS REFERENCIAIS:" (F2), de "DATA BASE DOS PREÇOS" (F3) ou do bloco "BASE MMM/AAAA" (F4); conferir **igualdade entre orçamento, memorial, justificativa e ECO** (falhou no Memorial R07) e idade ≤ 1 ano (tabelas) / ≤ 6 meses (cotações).
3. **Código de fonte por item:** "SICRO REF./MO./EQ./MA.", "SINAPI REF.", "GOINFRA INFRA INS." (F1); S/G/C/I-S (F2); SUDECAP, SICRO… (F4). Normalizar antes de buscar preço na tabela.
4. **BDI:** não é constante — 22,00/18,98 (infra 2026), 23,19/18,65 (edificação PEC onerado), 26,86/22,18 (PEC desonerado), 25,63/22,53 (infra desonerado), 21,09/11,77 (2023), 41,53% sobre CD (projetos/consultoria), 31,16% (fluvial). Recalcular pela fórmula com os parâmetros da própria aba e comparar com o valor do RESUMO.
5. **Totais em cadeia:** RESUMO = soma das abas = EVENTOGRAMA/CRONOGRAMA = Justificativa = DFD/ETP (falhou em 05B, PEC, PET).
6. **Onerado × desonerado:** dois arquivos; o menor recebe "(VANTAJOSO)" e a Declaração de Vantajosidade; conferir que as quantidades são iguais e só mudam preços/BDI/encargos.
7. **Erros de célula:** varrer `#REF!`, `#DIV/0!`, `#N/D` (achados no Memorial R07 e no BDI desonerado do Botafogo).
8. **Mapa de cotação:** extrair "Data do Contato" de cada fornecedor e comparar com a data prevista do edital (6 meses); exigir 3 fornecedores com CNPJ.
9. **DT:** conferir DT dos itens de transporte contra o quadro de DTs/aba DT/ANEXO.
10. **Memória de cálculo:** em F1 é coluna e/ou workbook; em F2 é a aba Memorial; em F4, abas MC-*. Item sem memória ("Estimado") vira pendência.
