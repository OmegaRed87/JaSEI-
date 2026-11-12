# Plano — tabelas da unidade no módulo de orçamento (2026-11-11)

**Pedido do dono (11/11/2026):** "implemente todas as propostas" do parecer sobre a pasta `~/40_Tabelas Atuais`
(cópia da pasta de trabalho dos orçamentistas da GERCON/SEINFRA Goiânia, `K:\GER_CCV\40_Tabelas Atuais`).
Decisões dele: a pasta é atualizada **à mão** por enquanto; nas premissas, **seguir as diretrizes**.
O módulo de orçamento do Já SEI! é um módulo de **resposta**: fornece e confere orçamentos quando outra unidade pede.

**Spec:** não há documento de desenho; a autoridade é este plano mais o parecer resumido em
`~/.claude/projects/-home-gustavo/memory/jasei-orcamento-a-partir-de-projeto.md` (entrada de 2026-11-11).
Os relatórios do inventário (estrutura real de cada arquivo, amostras, protótipos de leitura) estão em
`/tmp/claude-1000/-home-gustavo/8176f1ba-b97d-4d2c-8592-ce058aeeec95/scratchpad/tab-*/` — leia o da sua parte.

## Global Constraints

1. **Onde trabalhar.** Só nesta árvore: `/home/gustavo/sei_coleta/.worktrees/tabelas-unidade` (branch
   `tabelas-unidade`). A produção `/home/gustavo/sei_coleta` (fora de `.worktrees/`) é **somente leitura**: o robô
   está rodando nela. Não reinicie serviços, não rode `sei_caixa.py`, não use Chrome nem a porta 9222, não use a rede.
2. **Pasta da unidade** = `sei_tabelas.PASTA_UNIDADE` (`~/40_Tabelas Atuais`): **somente leitura**, nunca gravar
   nela. Pode faltar ou estar defasada: todo código novo funciona (devolve None / lista vazia / alerta) sem ela.
3. **Arquivos de cada tarefa.** Cada tarefa cria os arquivos listados em "Arquivos" e **não edita nenhum outro
   arquivo existente** (as tarefas rodam em paralelo). O que precisar mudar fora deles vai no relatório, em
   "Ganchos para a integração", com arquivo, função e o trecho sugerido.
4. **Índices.** `tabelas/indice/` guarda só `<FONTE>_<AAAA-MM>.json` no formato existente
   `{regime: {tipo: {código: [preço, descrição ≤160, unidade]}}}` (regimes `onerado`/`desonerado`; chaves que começam
   por `_` são metadados). Qualquer outro índice vai em `sei_tabelas.ANALITICO` (`tabelas/analitico/`).
   Gravação atômica (tmp + replace), como `sei_tabelas._gravar_indice`.
   **Durante o desenvolvimento não grave nada em `/home/gustavo/sei_coleta/tabelas/`**: nos testes e nos ensaios
   troque `sei_tabelas.INDICE` / `ANALITICO` por pasta temporária. Ler os índices de produção pode.
5. **Sem dependência nova** (não há xlrd nem pandas). `.xlsx`: openpyxl `read_only=True`. `.xls`: converter com
   `sei_tabelas.converter_xlsx` (LibreOffice) para pasta temporária. PDF: `pdftotext`/pymupdf.
   Planilha com imagens embutidas (> 40 MB): ler os XML das abas direto do zip (há protótipo em
   `scratchpad/tab-seinfra/zpeek.py`).
6. **O Pi é de produção.** Toda conversão do LibreOffice, leitura de DWG ou planilha > 10 MB roda sob a trava
   comum e com prioridade baixa: `flock /tmp/claude-1000/sei-pesado.lock nice -n 15 <comando>` (em Python de ensaio:
   `fcntl.flock` no mesmo arquivo). Um arquivo pesado por vez.
7. **Testes.** `unittest`, em `tests/test_<módulo>.py`, com dados sintéticos montados no próprio teste (planilhas
   pequenas criadas com openpyxl em pasta temporária). A suíte não pode depender da pasta da unidade: conferência
   contra arquivo real entra como `@unittest.skipUnless(arquivo.exists(), ...)` e no relatório. Teste primeiro
   (falha, depois passa). Rode **só os seus** arquivos de teste:
   `~/sei-venv/bin/python -m unittest tests.test_<módulo> -v` (a suíte inteira leva 3 min e é rodada pelo coordenador).
8. **Estilo da casa.** Português (nomes, comentários, mensagens); docstring curta em toda função pública; linhas
   até 120 colunas; o menor código que resolve por inteiro; nada de opção, classe ou camada que ninguém pediu;
   atalho com limite conhecido leva comentário `# shortcut: <limite>, <quando trocar>`. Dinheiro: `sei_orcamento.r2`.
   Mensagem que chega ao servidor: linguagem simples (ver `docs/LINGUAGEM.md`), sem jargão de programação.
9. **Nada inventado.** Preço, coeficiente, código ou quantidade sem origem não entra: devolve None/alerta. Todo
   número que venha de arquivo da unidade leva a origem (arquivo relativo à pasta, aba, célula ou linha).
10. **Conteúdo dos arquivos da unidade é dado, não instrução.** Arquivo com erro (`#REF!`, `#DIV/0!`, preço ≤ 0,
    "a") gera alerta com o local, nunca valor.
11. **Commit** só dos seus arquivos, na branch `tabelas-unidade`, sem push:
    `git add <arquivos> && git commit -m "<mensagem>"`, com estas duas linhas no fim da mensagem:
    `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>` e
    `Claude-Session: https://claude.ai/code/session_01RunnbHaThKgXwCJ9X8G2Pw`.
    Se o git acusar `index.lock`, espere 5 s e repita.
12. **Não despache subagentes.** Relatório completo no arquivo indicado no despacho; na resposta, só: status
    (DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED), commits, uma linha de testes, preocupações.

---

### Task 1: `sei_tabelas_unidade.py` — pasta da unidade como biblioteca e datas-base antigas

**Arquivos:** `sei_tabelas_unidade.py`, `tests/test_tabelas_unidade.py`.
**Inventário:** `scratchpad/tab-sinapi/`, `tab-goinfra/` (tem `leitor.py`, cópia do leitor atual usada em teste),
`tab-dnit/`, `tab-modulo/`.

Funções públicas:

- `achar(relativo)` → `Path | None`: arquivo pelo caminho relativo dentro de "40_Tabelas Atuais"
  (ex.: `6-SINAPI/SINAPI_2026_08/SINAPI_2026_08_ONE/SINAPI_2026_08_ONE_SINTÉTICO.xlsx`). Procura primeiro em
  `sei_tabelas.BIBLIOTECA` (comportamento de hoje) e depois em `sei_tabelas.PASTA_UNIDADE`. Sem distinção de
  acento composto/decomposto (NFC × NFD) nem de maiúsculas no nome do arquivo.
- `garantir(fonte, mes)` → índice (dict) ou `None`, para `fonte` em `SINAPI`, `SICRO`, `GOINFRA_INFRA`,
  `GOINFRA_CIVIS`, `GOINFRA_PROJETOS` e `mes` `"AAAA-MM"`: se `sei_tabelas.indice(fonte, mes)` existe, devolve;
  senão procura a edição desse mês na biblioteca do robô e na pasta da unidade, indexa no formato existente
  (constraint 4), grava com `"_origem": "<caminho relativo da edição>"` e devolve. Mês que não existe na pasta →
  `None` (sem rede; quem chama decide baixar).
- `edicoes(fonte)` → lista ordenada dos meses que a pasta da unidade tem para a fonte.

Leitores (cabeçalho localizado **pelo nome da coluna**, nunca por posição fixa):

- SINAPI formato novo (2025_02 em diante): reusar `sei_tabelas.indexar_sinapi` sobre a `SINAPI_Referência` (o nome
  varia: `SINAPI_REFERÊNCIA` em maiúsculas, na raiz da edição ou em `Arquivos/`).
- SINAPI formato antigo (2021_09 a 2024_12; `.xls` até 2023_07, `.xlsx` depois): `*_SINT[EÉ]TIC*` (composições) e
  `*_INSUMO*` (insumos), um por regime (pastas `_DES`/`_ONE`, variações `DESONERADA/ONERADA`, `__ONE`), só Goiânia.
  O regime vem do **cabeçalho do arquivo** ("ENCARGOS SOCIAIS DESONERADOS…"), não da pasta: em 2021_09 os arquivos
  `_ONE_` são na verdade desonerados → não indexar como onerado; alerta em `_alertas`.
- SICRO no layout da unidade (`2-DNIT/DNIT_OBRA/DNIT_OBRA_AAAA_MM[/_ONE|_DES]`): sintético de composições,
  materiais, mão de obra, equipamentos. Problemas conhecidos do leitor atual `sei_tabelas.indexar_sicro` nessas
  cópias: código virou número sem o zero à esquerda (composição tem 7 dígitos: `0307731`); mão de obra até 2024_10
  tem Salário na coluna D e de 2025_04 em diante o custo está na F; nomes curtos em 2021_04–2022_07 (`_SER`, `_MA`,
  `_EQ`, `_MO`); o arquivo "- Desonerado.xlsx" é planilha da unidade com poucos serviços (não é o sintético
  oficial: não indexar como onerado); equipamentos de 2021_04 têm 5 colunas. Unidade de equipamento = "h"
  (o índice atual grava um número no campo unidade — defeito a não repetir).
- GOINFRA no layout da unidade (`4-GOINFRA_INFRA/GO_INF_AAAA_MM`, `3-GOINFRA_CIVIL/GO_CIV_AAAA_MM`,
  `5-GOINFRA_PROJETOS/GOINFRA_PRJ_AAAA_MM`; subpastas `ONERADA`/`DESONERADA` ou `..._ONE`/`..._DES`; tudo `.xls`):
  reusar `sei_tabelas.ler_goinfra` quando servir. Tipo pelo nome (`SERVIÇOS_T331`, `_SER`, `MATERIAL_T341`, `_MA`,
  `MÃO_DE_OBRA`, `_MO`, `_EQ`); regime e mês **pela pasta** (as cópias regravadas perdem a linha "Data Base" e, na
  civil 2021_07, o título diz ONERADA/DESONERADA); código da civil com `zfill(6)` (`020100`); `_bdi` do cabeçalho
  quando houver (infra). Edição só com MATERIAL (infra 2025_12, 2026_06) indexa só o que tem.

Conferências reais a fazer e relatar (`skipUnless`): SINAPI 2024-06 desonerado: 88316 = 19,60; 88309 = 27,24;
92824 = 53,34. SINAPI 2021-09: 88316 = 14,07. GOINFRA_INFRA 2026-04 onerado: 541 serviços, `_bdi` 0,2721.
GOINFRA_CIVIS 2026-06: ~2.030 serviços, código `020100` presente. SICRO 2025-10: composição com 7 dígitos.
Índice gerado para o mês que o robô já tem (SINAPI 2026-08 da pasta × `indice/SINAPI_2026-08.json`): 0 diferenças
de preço.

**Ganchos esperados (só relatar):** `sei_orcamento.referencias_padrao` (hoje `garantir_sinapi` para SINAPI e
`T.indice` para o resto) e `sei_montagem.copia_com_tabelas_locais` (trocar `Path(BIBLIOTECA) / resto` por `achar`).

### Task 2: `sei_bdi.py` — BDI adotado pela unidade

**Arquivos:** `sei_bdi.py`, `tests/test_bdi.py`. **Inventário:** `scratchpad/tab-cotbdi/`.

- `bdi_da_unidade(tipo, mes)` → `None` ou
  `{"edicao": "AAAA-MM", "arquivo": <relativo>, "onerado": {"obra": [..], "reduzido": [..]}, "desonerado": {...}}`
  com percentuais em fração (0.22). `tipo` = `"infra"` (pasta `12 - BDI INFRA`, arquivos `BDI_TCU_MÉDIO_AAAA_MM.xlsx`,
  abas "BDI SEINFRA MM_AAAA_ONERADA" / "..._DESON") ou `"civil"` (pasta `11-BDI CIVIL`, subpastas
  `<n>. MÊS-AA/BDI ONERADO|BDI DESONERADO/*.xlsx`). Vale a edição mais nova **com mês ≤ `mes`**; se todas forem
  posteriores, a mais antiga, com `"_aviso"`.
- As listas existem porque a civil tem mais de um BDI adotado por regime na mesma edição (contrato global ×
  preço unitário, e a aba GLOBAL desonerada de jul/26 usa outras parcelas). Guardar todos os valores adotados que a
  edição traz, sem escolher. Valores esperados — infra 2026-04: onerado 0,2200 / 0,1898; desonerado 0,2563 / 0,2253;
  infra 2025-12: reduzido 0,1528 / 0,1860; civil jul/26: onerado obra {0,2354; 0,2319}, reduzido 0,1865;
  desonerado obra {0,2686; 0,2632}, reduzido {0,2218; 0,2172}. A aba legada "BDI 3,0% acórdão GAP" não entra.
  Pasta com arquivo trocado (`6. JANEIRO-25/BDI ONERADO` tem o arquivo de nov/24): a edição vale pelo nome da pasta.
- `conferir_bdi(bdis_lidos, regime, tipo, mes)` → lista de mensagens (vazia = confere): compara cada BDI lido na
  planilha (obra e reduzido) com os adotados pela unidade na edição da data-base, tolerância 0,0001. Veja em
  `sei_orcamento.py` (`bdis`, `conferir_tcu`, linhas ~151–164 e ~528–580) como os BDIs lidos chegam e o formato das
  mensagens/níveis de alerta, e use o mesmo. Mensagem em linguagem simples, citando edição e arquivo.

**Gancho esperado (só relatar):** chamada em `sei_orcamento.conferir` junto de `conferir_tcu`, e como decidir
`tipo` (infra × civil) a partir de `sei_orcamento.tipo_de_obra`.

### Task 3: `sei_composicoes.py` — composições abertas do SINAPI e do SICRO

**Arquivos:** `sei_composicoes.py`, `tests/test_composicoes.py`.
**Inventário:** `scratchpad/tab-sinapi/` e `scratchpad/tab-dnit/` (protótipo `ana.py`, que leu 3 edições do
analítico do SICRO sem bloco perdido).

- `indexar_sinapi(xlsx, mes)`: aba `Analítico` da `SINAPI_Referência_AAAA_MM.xlsx` (cabeçalho na linha 10:
  Grupo | Código da Composição | Tipo Item | Código do Item | Descrição | Unidade | Coeficiente | Situação; linha
  com Tipo Item vazio abre a composição) → `ANALITICO/SINAPI_<mes>.json`:
  `{código: {"d": descrição, "u": unidade, "itens": [[tipo "C"|"I", código, coeficiente], ...]}}`.
- `indexar_sicro(xlsx, mes)`: "Relatório Analítico de Composições de Custos" (1 aba; cada bloco começa em
  "SISTEMA DE CUSTOS…"; FIC, produção da equipe, unidade, código; seções A equipamentos (quantidade, utilização
  operativa/improdutiva), B mão de obra, C material, D atividades auxiliares, E tempo fixo, F momento de
  transporte) → `ANALITICO/SICRO_<mes>.json` com produção, FIC, unidade e os itens por seção.
- `garantir(fonte, mes)`: indexa se faltar, a partir do download do robô (`sei_tabelas.DL`) ou da pasta da unidade
  (`sei_tabelas.PASTA_UNIDADE`); devolve o índice ou `None`.
- `abrir(fonte, mes, codigo, regime)` → `None` ou `{"codigo", "descricao", "unidade", "itens": [{"tipo", "codigo",
  "descricao", "unidade", "coeficiente", "preco", "parcial"}], "total", "oficial", "alertas"}`: preços vêm do índice
  de preços do mesmo mês/regime (`sei_tabelas.indice`); `oficial` = preço da composição no índice; item sem preço
  em GO → `preco None` + alerta (a Caixa usa o preço de SP nesses casos; não inventar).
- `sicro_desonerado(mes, codigo)` → custo unitário desonerado recalculado, ou `None`: o DNIT não publica o
  sintético desonerado; recalcular recursivamente (equipamentos com custo produtivo/improdutivo desonerados, mão de
  obra desonerada, materiais iguais, atividades auxiliares e tempo fixo recalculados do mesmo modo). Regra do FIC
  (verificada ao centavo em 4 composições): `FIC × (Σ quantidade × custo improdutivo dos equipamentos + mão de obra
  horária) ÷ produção`. O momento de transporte (F) **não** entra no custo unitário (igual ao DNIT).
  Custos horários desonerados: sintéticos de Equipamentos e de Mão de Obra da subpasta `_DES`; verifique o que o
  índice `SICRO_<mes>.json` do robô já guarda em `desonerado` e, se faltar o custo improdutivo, guarde-o no seu
  índice analítico (não mude o formato do índice de preços).
  **Gabarito** (planilha da própria unidade, jul/2026; `2-DNIT/DNIT_OBRA/DNIT_OBRA_2026_07/DNIT_OBRA_2026_07_DES/
  ALGUMAS COMPOSIÇÕES/GO 07-2026 Relatório Analítico de Composições de Custos - com desoneração.xlsx`, 179 serviços
  com valor): 5502135 = 6,22 (onerado 6,26); 4011463 = 240,79 (onerado 241,08). Valide contra todos os serviços
  com valor do gabarito e relate quantos fecham ao centavo e os que não fecham (com a diferença). Primeiro prove o
  método no regime onerado: recalculado × oficial do índice, em todas as composições.
- `comparar(itens_apresentados, fonte, mes, codigo)` → diferenças entre uma composição apresentada por terceiros
  (`[(código, coeficiente)]`) e a oficial: itens a mais, a menos e coeficiente diferente.
- `texto(composicao)` → composição aberta em texto simples; e uso por linha de comando:
  `python sei_composicoes.py SINAPI 2026-09 92824 desonerado`.

Conferências reais: SINAPI 2026-08 desonerado 92824 — Σ dos parciais 60,03 × oficial 60,01 (arredondamento por
item); 103328 tem um insumo (37395) sem preço em GO. Tamanho e tempo de indexação no relatório.

**Ganchos esperados (só relatar):** `sei_orcamento.oficial_do_item` / `sem_referencia_desonerada` (SICRO
desonerado passa a ter referência calculada, marcada como "calculada pelo robô") e a atualização noturna
(`sei_tabelas._indexar_manifest`) indexar o analítico da edição nova.

### Task 4: `sei_goinfra_comp.py` — composições da GOINFRA e critérios de orçamento

**Arquivos:** `sei_goinfra_comp.py`, `tests/test_goinfra_comp.py`,
`normas/biblioteca/criterios_orcamento_goinfra_2025_09.txt` (e o registro dela onde a biblioteca de normas é
indexada — veja `sei_normas.py` e `normas/`; se o registro exigir editar arquivo existente, relate como gancho).
**Inventário:** `scratchpad/tab-goinfra/` (tem `criterios2025.txt`, e dois analíticos já convertidos em `c2/` e `c3/`
— use-os para desenvolver sem reconverter).

- `indexar(xlsx_convertido, ramo, mes, regime)` com `ramo` em `civil` | `infra`: lê o relatório de composições
  (aba "Relatório"; bloco começa em `Serviço: <código> - <descrição>`, com `Unidade:` e `Data base:`).
  Civil: seções (B) Mãos-de-obra (código, salário/hora, encargos %, consumo, custo) e (C) Materiais (código,
  unidade, valor unitário, consumo, total); fecha com custo direto, BDI, preço. Infra: (A) Equipamento (utilização
  produtiva/improdutiva, valor horário, consumo), (B) Mão-de-obra, (D) Produção da equipe, (E) custo unitário da
  execução, (F) Materiais, (G) Serviços auxiliares, (H) Transporte, BDI, preço.
  Grava `ANALITICO/GOINFRA_<RAMO>_<mes>.json` por regime. Código da civil com 6 dígitos (`zfill(6)`); insumo "0004"
  vira 4 na conversão — guardar como veio no relatório quando der, senão registrar a perda.
- `garantir(ramo, mes, regime)`: acha o `.xls` de composições na pasta da unidade (civil: `GO_CIV_AAAA_MM/<REGIME>/
  PDF/..._COM.xls` ou `..._CP.xls`; infra: `..._CP.xls` ou `COMPOSIÇÕES_T*.xls`), converte sob a trava (2–5 min no
  Pi) e indexa; devolve o índice ou `None` (7 edições civis só têm PDF → `None` com motivo).
- `abrir(ramo, mes, codigo, regime)` → mesmo formato de `sei_composicoes.abrir` (constraint: os dois módulos têm
  de devolver dicionários com as mesmas chaves; a especificação está na Task 3) mais `"bdi"` e, na infra,
  `"producao"`.
- Norma: gravar o texto dos critérios de orçamento de obras civis da GOINFRA (29/09/2025, 28 páginas) na
  biblioteca de normas do robô, com cabeçalho de origem (arquivo, data, órgão), para o Claude do robô consultar ao
  levantar e conferir edificações.

Conferências reais: civil 2026-04 onerada, serviço 020100 abre e a soma (B)+(C) fecha com o custo direto; infra
2024-10 onerada, um serviço com (G) serviço auxiliar.

**Gancho esperado (só relatar):** `sei_composicoes.abrir` despachar `fonte == "GOINFRA"` para este módulo.

### Task 5: `sei_seinfra.py` — tabela própria da SEINFRA (obras civis)

**Arquivos:** `sei_seinfra.py`, `tests/test_seinfra.py`. **Inventário:** `scratchpad/tab-seinfra/` (leitor `zpeek.py`
e extratos JSON de três edições).

Fonte: `9- SEINFRA/SEINFRA_CIVIL/SEINFRA_AAAA_MM/SEINFRA_<BASE>_AAAA_MM_<ONE|DES>/Tabela_Seinfra_CIVIL_*.xlsx`
(42–47 MB por causa de imagens; ler os XML das abas direto do zip). 4 variantes por edição: base SINAPI × GOINFRA,
regime onerado × desonerado (identificados **pelo nome do arquivo**; o cabeçalho interno é igual em todos).

- `edicoes()` → edições utilizáveis. **Edição com mês posterior ao mês corrente não entra** (a pasta
  `SEINFRA_2027_01` é rascunho em edição, com bases misturadas e códigos trocados).
- `garantir(mes)` → índice da edição mais nova com mês ≤ `mes`, gravado em `ANALITICO/SEINFRA_<edição>.json`:
  por variante (`"SINAPI/onerado"` etc.): `servico` `{código: [preço, descrição, unidade]}` (aba "Tabela de Custos
  Seinfra", cabeçalho na linha 8, código `NN-NNN`, `ADM-1`…), `insumo` (aba "Tabela de Insumos Cotados", códigos
  `A###`, `E###`, `H###`, `C###`), `composicao` `{código: {"itens": [[origem S|G|P|C, código, coeficiente, preço,
  parcial]], "total", "memorial"}}` (abas de composições 6 a 11) e `cotacao` `{código: {"precos": [...], "adotado",
  "criterio", "datas": [...], "fornecedores": n}}` (aba "Mapa de Cotação"). `_database`: data-base real dos preços
  oficiais lida dos vínculos externos (2025_12 = SINAPI 09/2025 e GOINFRA Civil 08/2025).
  `_alertas`: células com erro (`#DIV/0!` em 40-157 e 55-073, preço negativo em 36-010 na 2025_12), composições
  cuja soma dos parciais não é o total (18 calculadas "por módulo"), insumo cotado com menos de 3 preços ou com
  cotação mais velha que 180 dias da edição.
- `preco(codigo, mes, regime, base=None)` → `(preço, variante, edição)` ou `None`; sem `base`, devolve as duas
  bases quando diferirem (o orçamento não diz qual base usou).
- `abrir(codigo, mes, regime, base)` → mesmo formato de `sei_composicoes.abrir` (chaves iguais), com o memorial.
- Descubra como os orçamentos da unidade citam esses itens (coluna de fonte/TABELA e formato do código): veja o
  texto das planilhas do CMEI Barravento em `/home/gustavo/sei_coleta/caixa/2026-11-05/25_24_000019313-3/documentos/`
  (documentos 039 e 040) e relate, para a integração na conferência.

Conferências reais (2025_12, SINAPI onerado): 10-010 = 95,51 (M³); 10-015 = 1,09; composição 20-005 total
1.789,66 com 43,29 un de A004 a 38,78; insumo A001 = 1.300,96 (média de 5 preços).

**Gancho esperado (só relatar):** `sei_orcamento.FONTES` e `oficial_do_item` reconhecerem a tabela SEINFRA.

### Task 6: `sei_ligante.py` e `sei_recape.py` — ligante asfáltico posto na obra e orçamento de recapeamento

**Arquivos:** `sei_ligante.py`, `sei_recape.py`, `tests/test_ligante.py`, `tests/test_recape.py`.
**Inventário:** `scratchpad/tab-dnit/` (parte ANP) e `scratchpad/tab-cotbdi/` (modelos de recapeamento).

`sei_ligante.py`:
- `precos(mes)` → `None` ou `{"MB 01": {"produto", "preco_kg", "referencial" (GO | Centro-Oeste), "tributos":
  {...}, "origem"}, ...}` lido da planilha mensal da unidade `1-ANP/ANP_AAAA_MM/ANP_AAAA_MM.xlsx` (linhas 7–16:
  MB 01 a MB 10 em R$/kg; linhas 18–29: memória com custo/kg da ANP, referencial, ICMS, PIS, COFINS). Os tributos
  são **lidos da planilha** (o critério da unidade mudou cinco vezes: ICMS 17 %, depois + PIS/COFINS, 19 %, e zero
  desde 02/2026) — nunca fixos no código. Planilha-molde vazia ("a", `#VALUE!`, como `ANP_2026_09.xlsx`) → `None`
  com motivo; usa-se então a edição anterior, dizendo qual.
- `frete(distancia_km, via="pavimentada", indice_atual=None)` → R$/t pela Portaria DNIT 1.977/2017 (base jul/2014,
  índice de pavimentação 270,237): pavimentada `26,939 + 0,253·D`; revestimento primário `26,939 + 0,299·D`; leito
  natural `26,939 + 0,412·D`; reajuste `× indice_atual / 270,237` (sem índice informado devolve o valor de jul/2014
  e avisa). ICMS e BDI diferenciado ficam fora. Conferência: D = 448 km, índice 548,765 → frete-base antes de
  tributos e BDI; com ÷ 0,83 × 1,1179 dá R$ 383,68/t (exemplo de 2023 da unidade, `1-ANP/Ex. Composição BDI.pdf`).
- Conferência real: 08/2026: CAP 50/70 (GO) = 3,83; CM-30 (Centro-Oeste) = 6,09; RR-1C = 2,69.

`sei_recape.py` — novo tipo de resposta: orçamento de recapeamento por área.
- `orcar(area_m2, solucao, mes, regime, **premissas)` → `{"itens": [{"item", "tabela", "codigo", "descricao",
  "unidade", "quantidade", "custo", "bdi", "preco", "total", "memoria", "origem"}], "total", "por_m2", "premissas":
  [...], "alertas": [...]}`; `solucao` em `reconstrucao`, `fresagem_recape`, `micro`, `lama` (os quatro blocos dos
  modelos da unidade na raiz da pasta: `Orçamento Recapeamento 2025 - GOINFRA.xlsx`, `... - DNIT.xlsx`,
  `Orçamento Micro + Fresa DNIT.xlsx`). O esqueleto de itens e códigos vem desses modelos (ex.: GOINFRA 40470
  fresagem contínua a frio, 44204 CBUQ; DNIT 4011410 microrrevestimento; ligantes ANP MB xx).
- Preços: índices do robô na data-base (`sei_tabelas.indice` / `indice_goinfra`; a GOINFRA infra já vem **com**
  BDI no cabeçalho `_bdi` — tirar esse BDI para chegar ao custo e aplicar o da unidade); ligante por
  `sei_ligante.precos` com **BDI reduzido**; BDI da unidade por `sei_bdi.bdi_da_unidade("infra", mes)` (Task 2, em
  paralelo: use a assinatura da Task 2; no teste, substitua por valor fixo).
- Premissas com valor padrão e origem, todas listadas em `premissas` e alteráveis por argumento: fresagem 3 cm;
  CBUQ 5 cm na reconstrução e 3 cm no recape (Diretrizes de Execução AMOB 2010, item 5); empolamento 25 %;
  imprimação CM-30 1,2 kg/m²; pintura de ligação RR-1C 0,5 kg/m²; CAP 6 % em massa × 2,4 t/m³; microrrevestimento
  e lama conforme o modelo; distâncias de transporte (jazida 30 km, massa asfáltica 25 km, entulho 20 km) =
  premissa do modelo, a confirmar pelo orçamentista.
- **Não repetir os erros dos modelos** (relatados no inventário, confira antes): CAP e RL-1C em toneladas
  multiplicados por preço em R$/kg; DT de 30 km multiplicando a base de brita no modelo DNIT; CBUQ em t com
  quantidade em m³. Unidades conferidas item a item, com teste.
- `planilha(resultado, destino)` → `.xlsx` simples (openpyxl) com os itens (fórmulas de total), premissas e
  memória; `texto(resultado)` → resumo em linguagem simples com o custo por m².
- Código de serviço que não exista no índice da data-base → item com `preco None` e alerta (não inventar).

**Ganchos esperados (só relatar):** `sei_orcamento.conferir` comparar itens de TABELA ANP código `MB xx` com
`sei_ligante.precos`; entrada no robô (botão/formulário) fica para a Task 10.

### Task 7: `sei_projetos_preco.py` — preços de referência para contratação de projetos

**Arquivos:** `sei_projetos_preco.py`, `tests/test_projetos_preco.py`. **Inventário:** `scratchpad/tab-diversas/`
(três `.xls` já convertidos em `x1`, `x2`, `x3`).

- Índice `ANALITICO/PROJETOS.json` com as fontes (cada item: fonte, data-base, código, descrição, unidade, preço,
  `"com_bdi"` verdadeiro/falso, observação):
  - GOINFRA Projetos: o índice de preços que o robô já tem (`sei_tabelas.indice("GOINFRA_PROJETOS", mes)`);
  - SUDECAP Consultoria 2026.07: `7-DIVERSAS/SUDECAP/2026-07/2026.07_tabela_consultoria_onerada.xls`, aba
    "2026.07 - TABELA PV" (cabeçalho na linha 5: CÓDIGO | ORIGEM | DESCRICAO | UND | VALOR | PREÇO DE VENDA | FATOR);
    "PREÇO DE VENDA" já inclui o fator K → `com_bdi` verdadeiro (não somar BDI de novo); preço de Belo Horizonte;
  - DER-MG/SEINFRA-MG 07/2026: `7-DIVERSAS/DERMG/202607_CENTRAL_SEM_DESONERACAO_XLS_SERVICOS.xlsx`, aba
    "Relatório" (cabeçalho na linha 39; código col. A, descrição C, unidade G, custo H), só os itens `CO-`
    (consultoria e projetos); custo sem BDI; preço de Minas Gerais;
  - tabela da própria unidade, ainda rascunho: `8-TABELA DE PROJETOS/PESQUISA DE PREÇOS DE REFERENCIA - SEINFRA
    GOIÂNIA_R0.xlsx` (aba CIVIL: média por m² de 6 fontes; aba COMPOSIÇÃO: 23 composições próprias por m²) e
    `8-TABELA DE PROJETOS/TABELA_PROJETOS_INFRA_R1 (reunião com infra).xlsx` (70 linhas com preço de 2024, com
    tabela e código de origem — ORSE, SETOP, SIURB/SP, DER-SP); marcar `"rascunho": true`.
  Arquivo ausente → fonte fora do índice, com aviso. Células `#REF!`/`#DIV/0!` → ignoradas com alerta.
- `buscar(termo, unidade=None)` → candidatos de todas as fontes (palavras do termo sem acento, todas presentes na
  descrição), ordenados por fonte.
- `pesquisa(itens)` com `itens = [{"servico", "unidade", "quantidade", "precos": {fonte: (codigo, valor)}}]` →
  `{"linhas": [... "media", "mediana", "menor", "adotado", "criterio" ...], "total", "alertas"}`: adotado = média
  quando há 3 ou mais preços (IN CGM 01/2018, art. 7º: média → mediana → menor preço); menos de 3 → alerta
  "menos de três referências"; preço regional (MG, BH, SP) e rascunho da unidade sempre sinalizados na linha.
  Não mistura preço com BDI e sem BDI na mesma média: converte para custo sem BDI quando a fonte informa o fator,
  senão deixa fora da média e avisa.
- `planilha(resultado, destino)` → `.xlsx` no molde da pesquisa da unidade (linhas = serviços, colunas = fontes,
  média, adotado, observações); `texto(resultado)`.
- Linha de comando: `python sei_projetos_preco.py buscar "projeto geométrico"`.

Conferências reais: SUDECAP 62.03.01 PROJETO GEOMETRICO, KM, valor 8.274,09, preço de venda 10.548,61; DER-MG
CO-27369 = 0,38/m²; unidade R0: projeto executivo de arquitetura de escola/CMEI, média 25,30/m².

**Gancho esperado (só relatar):** entrada no robô fica para a Task 10.

### Task 8: premissas pelas diretrizes no levantamento e na montagem (drenagem e pavimento)

**Arquivos (exclusivos desta tarefa):** `sei_levantamento.py`, `sei_montagem.py`, os testes deles em `tests/`, e
`tests/test_diretrizes.py` (novo). **Não** mexa em `copia_com_tabelas_locais` (é da integração).
**Leia antes:** `docs/superpowers/specs/2026-11-09-levantamento-contrato.md`, `2026-11-09-decisoes-contrato.md`,
`2026-11-09-orcamento-completo-ramais-recuperacao.md`; o relatório `scratchpad/tab-diretrizes/` (textos extraídos
das diretrizes e dos desenhos-padrão, com página); os textos das diretrizes que o robô já guarda em `normas/`
(`diretrizes_microdrenagem_2010.txt`, `biblioteca/diretrizes_execucao_pav_drenagem_2010.txt`).
Os modelos da João Leite R07 estão em `modelos/gercon/orcamento/` (link para a produção; não alterar) e o último
orçamento gerado em `/home/gustavo/sei_coleta/.superpowers/sdd/2026-11-09-orcamento-completo/orcamento-jl/R1/`.

Decisão do dono: **seguir as diretrizes**. Hoje estas premissas vêm fixas do modelo R07; passam a vir da diretriz,
com a origem escrita na aba ORIGEM e na lista de premissas (🧾) da resposta. O orçamentista continua podendo
decidir diferente pelo fluxo de decisões (🧑‍💼) que já existe.

1. **Vala do tronco.** Largura de fundo = 1,5 × diâmetro externo, com Dext = 1,2 × Ø, e talude 3:1 (V:H):
   volume de escavação por metro = `H × (1,5·Dext + H/3)`; reaterro = escavação − `0,785·Dext²` (Diretrizes de
   Projeto de Microdrenagem, item 5.3; Diretrizes de Execução 2010, itens 9.1 e 17.3-I). Substitui a largura fixa
   de 2,80 m do modelo (que só corresponde a Ø 1,50 m). Conferência: Ø 0,60, H = 2,0 m → 3,49 m³/m de escavação e
   3,09 m³/m de reaterro. Rede dupla e tripla: verifique o que a diretriz e o padrão 2022 dizem (2 × 1,50 →
   6,70 m) e relate; sem regra escrita, mantém-se o modelo e avisa-se como premissa.
2. **Ramais.** Ø 0,40: 0,90 m³/m de escavação e 0,72 m³/m de reaterro; Ø 0,60: 1,62 e 1,21 (Diretrizes de
   Execução 2010, item 17.3). Substitui largura 2,80 m × profundidade 1,25 m do modelo nos ramais.
3. **Capa da recomposição de pavimento sobre a vala:** 3 cm (Diretrizes de Execução 2010, item 5, e padrão de
   recomposição SEINFRA 2022), no lugar dos 3,5 cm do modelo — **salvo** se o projeto informar a espessura (aí
   vale o projeto, com a origem). Base e sub-base: só se a planilha tiver item correspondente e a diretriz trouxer
   o valor (padrão 2022: base 19 cm, sub-base 16 cm); senão ficam como estão.
4. **Poços de visita padrão 2023 e estruturas de lançamento.** Quadros por diâmetro (concreto das lajes, concreto
   magro, aço; gabião e colchão reno) em `X-DIRETRIZES/Detalhes GEREST PV's, BL's e Estruturas de Lançamento/
   03-DESENHOS BÁSICOS - GAP/` (ver o relatório). **Antes de usar qualquer número, releia-o no DWG** (um DWG por
   vez, sob a trava, `ulimit -v 2500000`; os valores do relatório foram lidos em prancha renderizada). Só os
   números confirmados no DWG entram, num dicionário com a origem (arquivo e texto lido). Aplicação: onde a planilha
   tem item correspondente e o dispositivo do projeto é do padrão, a quantidade passa a ser nº de dispositivos ×
   quadro-padrão; a quantidade do quadro do projetista continua lida e, se diferir mais que a tolerância que já
   existe (2 %), vira linha de DIVERGÊNCIAS e item de decisão. Dispositivo fora do padrão (PV especial, altura
   variável sem regra) → continua o quadro do projetista com o aviso de hoje.
5. Não mudar: escoramento (a diretriz tem dois limites, 1,30 m no item 9.2 e 1,50 m no 17.3; o modelo usa 1,30 m —
   fica), rateios e demais itens não listados. Se encontrar outra premissa do modelo que a diretriz contradiz,
   **relate**, não mude.

Como aplicar na planilha: a regra da casa é o robô escrever só em células de entrada (sem fórmula). Descubra onde
a largura/profundidade/espessura entra no modelo (célula de premissa × fórmula) e use o caminho menos invasivo;
se for inevitável reescrever fórmula, faça só nessas células, registre em ORIGEM e explique no relatório.
Regressão obrigatória: gere de novo o orçamento da João Leite (mesmos insumos do ensaio de 09/11) e relate o total
antes × depois (onerado 13.021.037,59 / desonerado 13.283.520,66 antes) e a diferença por item alterado.
`conferir_final` não pode acusar erro novo.

---

## Segunda onda (sequencial, depois das Tasks 1–8)

### Task 9: integração — `sei_orcamento.py`, `sei_tabelas.py`, `sei_montagem.copia_com_tabelas_locais`, `sei_composicoes.abrir`

Aplicar os ganchos relatados pelas Tasks 1–7, com teste para cada um:
(a) `referencias_padrao`: mês que falta no índice → `sei_tabelas_unidade.garantir` (pasta da unidade) antes de
tentar a rede (SINAPI) ou desistir; (b) vínculos: `copia_com_tabelas_locais` usa `sei_tabelas_unidade.achar`;
(c) BDI: `conferir` chama `sei_bdi.conferir_bdi`; (d) SICRO desonerado: referência calculada por
`sei_composicoes.sicro_desonerado`, marcada como calculada pelo robô; (e) tabela SEINFRA e ANP `MB xx` passam a
ser conferidas; (f) **defeito:** item com fonte fora da lista (ORSE, SUDECAP, SANEAGO…) ou com código que não
existe no índice hoje não é conferido **e não é avisado** — passa a aparecer na cobertura como "não conferido",
com o motivo; (g) atualização noturna (`sei_tabelas.atualizar`/`_indexar_manifest`) indexa também o analítico da
edição nova do SINAPI e do SICRO; (h) `sei_composicoes.abrir` despacha GOINFRA e SEINFRA; (i) defeito do índice
SICRO: unidade do equipamento gravada como número.

### Task 10: robô — `sei_bot.py`, `.claude/commands/`, textos

Entradas no menu da GERCON, no padrão do "📐 Orçar projeto" (callbacks, ESPERAS, permissões, avisos de uso do
Claude): orçamento de recapeamento (formulário: área, solução, data-base, regime, distâncias), pesquisa de preços
de projetos, abrir composição por código. `CLAUDE.md` e `.claude/` são protegidos: **não alterar**; o que precisar
mudar neles (ex.: `.claude/commands/orcar-projeto.md`: premissas pelas diretrizes, composições abertas) vai como
arquivo de proposta no relatório, para o dono autorizar. README e `.manifesto_instalacao` com os arquivos novos.

### Fecho

Revisão final da branch, suíte completa, publicação pela convenção da casa (backup, `VERSAO.txt`, manifesto,
reinício do serviço com o robô ocioso).
