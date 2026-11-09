# Orçamento a partir de projeto (GERCON) — plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a partir dos arquivos do projeto (DWG + quadros/notas do projetista), o robô preenche a planilha-modelo da GERCON (onerado, desonerado, memória), lista as divergências com o projetista, compara revisões e, com OK, junta os PDFs ao SEI.

**Architecture:** a planilha-modelo da unidade já é uma "máquina": as abas de itens (GAP, PAV…) puxam a quantidade das abas de levantamento (`L. GAP `, `L. PAV `) por fórmula, e o preço por PROCV. O robô **não reescreve itens**; preenche só as células de entrada das abas de levantamento (as que não têm fórmula), a linha "QUANT. CONFORME PROJETO" e duas abas novas (ORIGEM, DIVERGÊNCIAS). A medição e as contas ficam em Python; o Claude entra só para sugerir itens e códigos que o modelo não cobre.

**Tech Stack:** Python 3.13 (`~/sei-venv`), openpyxl, LibreOffice headless (`sei_orcamento.para_xlsx`, perfil próprio), `sei_dwg` (LibreDWG), `sei_tabelas` (índices SINAPI/SICRO/GOINFRA), `sei_preparar.py externo`, bot Telegram em `sei_bot.py`.

**Spec:** `docs/superpowers/specs/2026-11-08-orcamento-a-partir-de-projeto-design.md`

## Global Constraints

- Entrega em **.xlsx**; ao SEI vão **só os PDFs**, sem assinar: Anexo V onerado, Anexo V desonerado, Anexo VIII (memória).
- Nada vai ao SEI sem OK explícito do usuário (botão). Não assinar, não tramitar.
- Onde a planilha-modelo tem fórmula, o robô não escreve valor por cima.
- Toda quantidade escrita tem origem (arquivo + prancha/camada/trecho ou "quadro do projetista"); nada de código inventado.
- Tolerância de divergência: **2 %**, ou **1 unidade** em contagens (constante `TOLERANCIA = (0.02, 1)`).
- Número que vai à planilha: o do projetista quando existir (divergência destacada); o do robô quando o projetista não informou.
- O arquivo entregue mantém os PROCV com o caminho de rede da unidade; o recálculo de conferência usa uma cópia com a biblioteca local `tabelas/40_Tabelas Atuais`.
- Pastas de trabalho: `sei_unidades.raiz() / "minutas" / "orcamento" / <dígitos do processo> / "R<n>"`.
- Testes: `~/sei-venv/bin/python -m unittest discover -s tests` (hoje 157 OK; devem continuar OK).
- **Sem commit manual** (o timer `git-bots-push` versiona às 06:30). Arquivo novo entra na lista branca do `.gitignore` e no `.manifesto_instalacao`.
- Não matar processos do robô; reiniciar só com `systemctl --user restart sei-bot` no fim.

## Review Focus

1. **Quadro do projetista com mais ou menos trechos que a planilha-modelo** — esperado: o robô insere/remove linhas dentro do bloco, copiando as fórmulas da linha de cima, e o TOTAIS continua somando tudo. (Teste na Task 4: `test_mais_trechos_que_o_modelo`, `test_menos_trechos`.)
2. **Planilha de terceiros com cabeçalho deslocado ou rótulos com quebra de linha/espaços** ("COMP.\n(m)", aba `'L. GAP '` com espaço no fim) — esperado: achar colunas por rótulo normalizado, nunca por letra fixa. (Task 1: `test_cabecalho_com_quebra_de_linha`; Task 4: `test_aba_com_espaco_no_nome`.)
3. **Resumo do projetista herdado de outra obra** (o `Resumos` da João Leite rev 03 traz "Rua BD-08"…) — esperado: divergência "quadro-resumo não bate com a planilha de cálculo", nunca uso silencioso. (Task 3: `test_resumo_herdado`.)
4. **Texto herdado na planilha-modelo** (nome da obra anterior em RESUMO, títulos) — esperado: listado em `alertas` e trocado pelo nome da obra nova. (Task 4: `test_texto_herdado`.)
5. **Planilha editada pelo orçamentista como base da revisão** — esperado: a R+1 parte da aprovada e só as células de quantidade que mudaram são trocadas e pintadas. (Task 6: `test_revisao_preserva_edicao`.)

---

### Task 1: Ler os quadros do projetista

**Files:**
- Create: `sei_levantamento.py`
- Test: `tests/test_levantamento_quadros.py`

**Interfaces:**
- Produces:
  - `norm_rotulo(v) -> str` — minúsculas, sem acento, espaços e quebras colapsados.
  - `achar_colunas(ws, rotulos: dict[str, tuple[str, ...]], max_linhas=30) -> tuple[int, dict[str, int]]` — linha do cabeçalho e coluna (1-based) de cada chave; aceita cabeçalho em 2–3 linhas mescladas.
  - `ler_notas_gap(xlsx: Path) -> list[dict]` — da aba que tiver "TRECHO" + "COMP." + "SEÇÃO" (na João Leite: `Planilha de Cálculo`). Cada trecho: `{"rede": "1", "de": "PV 1", "para": "PV 2", "logradouro": str, "comp": float, "secao": float, "tipo": "simples|dupla|tripla", "classe": str, "material": str, "prof_mont": float, "prof_jus": float, "origem": "<arquivo>, aba <aba>, linha <n>"}`. "tipo" sai de "3x"/"DUPLA" na seção ou do quadro; ausente = "simples".
  - `ler_resumo_gap(xlsx) -> dict[str, float]` — totais por seção da aba `Resumos` (ou equivalente), com o logradouro.
  - `ler_nota_pav(xlsx: Path) -> list[dict]` — trechos da nota de pavimentação: `{"local", "largura", "comp", "area", "caimento", "inicio", "fim", "origem"}`.

- [ ] **Step 1: testes** com planilhas sintéticas criadas no próprio teste (openpyxl), copiando os rótulos reais da João Leite (veja as linhas 7–14 da `Planilha de Cálculo` em `~/GERCON/23.18.000001744-2_Av. João Leite/Projetos/DRENAGEM/JOÃO LEITE_PLANILHA_GAP_REDE 1_rev 03.xlsx`):
  - `test_le_trechos_gap`: 2 trechos → `comp == 72.57`, `secao == 0.6`, `classe == "PA1"`, `prof_mont == 1.0`, `prof_jus == 1.25`, `de == "PV 1"`, `origem` contém "linha 11".
  - `test_secao_tripla`: seção "3x0,90" → `secao == 0.9`, `tipo == "tripla"`.
  - `test_cabecalho_com_quebra_de_linha`: rótulo "COMP.\n(m)" deslocado duas linhas para baixo → lido igual.
  - `test_nota_pav`: 2 linhas → `largura == 9.0` ("9 (Duplicada)"), `area` lida, `origem` com a linha.
- [ ] **Step 2:** rodar `~/sei-venv/bin/python -m unittest tests.test_levantamento_quadros -v` → falha (módulo não existe).
- [ ] **Step 3:** implementar as funções acima. Números com vírgula decimal (`"72,57"`) e texto ("9 (Duplicada)") passam por `sei_orcamento.num` (já existe) ou regex do primeiro número.
- [ ] **Step 4:** rodar de novo → PASS.
- [ ] **Step 5:** conferir no arquivo real (só leitura): `ler_notas_gap` da Rede 1 rev 03 devolve 9 trechos e a soma de `comp` bate com `F39` da `L. GAP ` da R07 para a Rede 1 (diferença esperada só se a revisão mudou: anotar).

### Task 2: Medir no DWG

**Files:**
- Modify: `sei_levantamento.py`
- Create: `modelos/gercon/camadas_cad.json` (camadas por grandeza; padrão: `{"rede": ["GAP", "DRENAGEM", "REDE"], "pv": ["PV"], "boca_lobo": ["BL", "BOCA"], "pavimento": ["ASFALTO", "PAVIMENTO", "F-HZ-BORDO"], "eixo_estaca": ["F-HZ-ESTACA"]}`)
- Test: `tests/test_levantamento_dwg.py`

**Interfaces:**
- Consumes: `sei_dwg.do_json(arq) -> {"ents": [...], "unid", ...}` (cada entidade tem `cam`, `esp` ("modelo"/folha), `t`, e `txt` nos textos); `sei_dwg.comprimento(e)`, `sei_dwg.area_poligono(pts)`.
- Produces:
  - `medir_gap(des: dict, camadas: dict, nome_arquivo: str) -> dict` → `{"rotulos": [{"comp": 72.57, "secao": 0.6, "tipo": "simples", "texto": "72,57m - Ø600mm", "pos": (x, y)}], "redes_medidas": [{"comp": float, "camada": str, "pos": (x, y)}], "pv": int, "boca_lobo": int, "origem": str}`.
    Rótulos pela regex `(\d+[.,]\d+)\s*m\s*-\s*Ø\s*(?:(\d)\s*x\s*)?(\d+)\s*mm` no espaço "modelo". Redes medidas = PLINE/LINE das camadas de rede no espaço modelo, **excluindo** camadas de perfil (prefixo `F-VT`). PV = CIRCLE/INSERT nas camadas de PV, contando só os do espaço modelo e fora de perfil.
  - `casar_rotulos(medida: dict) -> list[dict]` — associa cada rótulo à polilinha de rede mais próxima (distância do ponto do texto ao segmento) e devolve `{"comp_rotulo", "comp_medido", "secao", "tipo", "origem"}`.
  - `medir_pav(des: dict, camadas: dict, nome_arquivo: str) -> dict` → `{"areas": [{"area": float, "camada", "pos"}], "origem"}`: só polilinhas **fechadas** das camadas de pavimento no espaço modelo. Sem polígono fechado = `{"areas": []}`, e a PAV fica em `sem_medida` (Task 3).
  - `medir_pdf(pdf: Path) -> dict` — mesma regex de rótulos sobre o texto das pranchas (pymupdf), com `origem` "PDF <arquivo>, pág. N — lido em PDF, conferir". Fonte de conferência quando não há DWG; não mede geometria.
  - `medir_dwg(arq: Path, camadas=None) -> dict` — `do_json` + `medir_gap` + `medir_pav`; em erro do LibreDWG devolve `{"erro": str}` (não levanta).
  - Espessuras e especificações dos memoriais não são lidas aqui: vêm do quadro, da planilha-modelo ou das premissas sugeridas na Task 7.

- [ ] **Step 1: testes** com `des` sintético (sem dwgread): duas polilinhas na camada `GAP` (72,6 m e 101,1 m), rótulos "72,57m - Ø600mm" e "101,13m - Ø3x800mm" perto de cada uma, uma linha `F-VT-MALHA` longa (ignorada), 3 CIRCLE em `PV`.
  - `test_rotulos`: 2 rótulos; o 2º com `tipo == "tripla"`, `secao == 0.8`.
  - `test_ignora_perfil`: a linha `F-VT-*` não entra em `redes_medidas`.
  - `test_casar`: `comp_medido` ≈ 72,6 do 1º rótulo (tolerância 0,05).
  - `test_pv`: `pv == 3`.
  - `test_pav_so_poligono_fechado`: polilinha fechada 10×20 em `ASFALTO` → `area == 200`; aberta → ignorada.
  - `test_pdf_rotulos`: PDF gerado no teste (pymupdf) com "55,77m - Ø900mm" → 1 rótulo, `origem` contém "lido em PDF".
- [ ] **Step 2:** rodar `~/sei-venv/bin/python -m unittest tests.test_levantamento_dwg -v` → FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar → PASS.
- [ ] **Step 5:** só leitura, no DWG real `JOÃO LEITE_GAP_PB_REDE 1_rev 03.dwg`: `medir_dwg` deve achar os 7 rótulos de trecho (72,57 / 101,13 / 55,77 / 39,71 / 96,36 / 110,20 3x / 135,06 3x). Anotar `pv` e o casamento.

### Task 3: Cruzar robô × projetista

**Files:**
- Modify: `sei_levantamento.py`
- Test: `tests/test_levantamento_cruzamento.py`

**Interfaces:**
- Consumes: Tasks 1 e 2.
- Produces:
  - `TOLERANCIA = (0.02, 1)`
  - `diverge(a: float, b: float, contagem=False) -> bool`
  - `cruzar_gap(notas: list[dict], dwg: dict | None, resumo: dict | None) -> list[dict]` — cada divergência: `{"item": "Trecho PV 1–PV 2 (Ø0,60)", "robo": 72.6, "projetista": 72.57, "dif": 0.03, "dif_pct": 0.04, "onde": "DWG <arquivo>, camada GAP; Planilha de Cálculo linha 11", "tipo": "comprimento | seção | contagem | resumo | só no desenho | só no quadro"}`. Casa trecho a trecho por (comprimento ± 2 % e seção); rótulo do DWG sem trecho no quadro = "só no desenho"; o inverso = "só no quadro". Soma por seção do quadro ≠ `resumo` = "resumo".
  - `levantamento(arquivos: list[Path]) -> dict` — classifica os arquivos por nome/conteúdo (DWG de GAP/PAV, planilha GAP, nota PAV), chama Tasks 1–2 e devolve `{"gap": {"trechos": [...], "dwg": {...}}, "pav": {"trechos": [...]}, "divergencias": [...], "sem_medida": [...], "arquivos": [{"nome", "sha256", "tipo"}]}`. Trecho sem medida própria entra em `sem_medida` ("usado o quadro do projetista").

- [ ] **Step 1: testes**
  - `test_dentro_da_tolerancia`: 72,57 × 72,60 → sem divergência; 100 × 103 → divergência com `dif_pct == 3.0`.
  - `test_contagem`: PV 13 × 14 → sem; 13 × 15 → divergência.
  - `test_so_no_desenho`: rótulo sem trecho → `tipo == "só no desenho"`.
  - `test_resumo_herdado`: quadro com 0,60 m somando 157,76 e resumo com 0,60 = 919,30 → divergência `tipo == "resumo"`.
- [ ] **Step 2:** rodar `~/sei-venv/bin/python -m unittest tests.test_levantamento_cruzamento -v` → FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar → PASS.

### Task 4: Preencher a planilha-modelo

**Files:**
- Create: `sei_montagem.py`
- Test: `tests/test_montagem_planilha.py`

**Interfaces:**
- Consumes: `levantamento(...)` (Task 3); `sei_levantamento.achar_colunas`, `norm_rotulo`.
- Produces:
  - `ENTRADAS_GAP = {"de_tipo": ("trecho",), "comp": ("comp.",), "secao": ("secao",), "tipo": ("tipo (simples ou dupla)",), "classe": ("classificacao tubo",), "prof_mont": ("prof. pv mont",), "prof_jus": ("prof. pv jus",), "largura": ("largura fundo vala",)}` e `ENTRADAS_PAV` análogo (estaqueamento, comp, largura útil, caimento, tráfego, espessura CBUQ), rótulos normalizados tirados das linhas 4 (`L. GAP `) e 14 (`L. PAV `) da R07.
  - `aba(wb, nome) -> Worksheet` — acha a aba por nome normalizado (`"L. GAP"` casa `'L. GAP '`).
  - `bloco_de_linhas(ws, col_primeira: int, linha_cab: int) -> tuple[int, int]` — primeira e última linha de dados de cada rede, até a linha "TOTAIS".
  - `ajustar_linhas(ws, inicio: int, fim: int, quantas: int) -> int` — insere (copiando fórmulas e estilo da última linha, com referências relativas deslocadas pelo tradutor do openpyxl `openpyxl.formula.translate.Translator`) ou apaga linhas; corrige as fórmulas `SUM(...)` do TOTAIS e as referências de outras abas a células abaixo do bloco (varrer todas as abas e deslocar referências `'L. GAP '!<col><linha>` com linha > fim).
  - `preencher(modelo: Path, lev: dict, saida: Path, obra: str, regime: str) -> dict` → `{"saida": Path, "escritas": [{"aba", "celula", "valor", "origem"}], "alertas": [str], "nao_coube": [str]}`. Regras: só escreve em célula sem fórmula; largura de vala e espessuras ficam as do modelo quando o projetista não informou (alerta "premissa do modelo — conferir"); `L. PAV ` linha "QUANT. CONFORME PROJETO" recebe os totais do projetista; cria abas `ORIGEM` (cada escrita com origem) e `DIVERGÊNCIAS` (de `lev["divergencias"]`); troca o nome da obra no RESUMO e lista o texto herdado encontrado (nome de obra/logradouro do modelo que não aparece nos arquivos do projeto) em `alertas`.
  - Grava com `openpyxl.load_workbook(modelo)` (sem `data_only`, `keep_links=True`).

- [ ] **Step 1: testes** com uma pasta de trabalho sintética montada no teste que imite a `L. GAP ` da R07 (cabeçalho na linha 4, rede na linha 6, 3 linhas de trecho com as fórmulas `J=+G*1.2`, `N=(L+M)/2`, linha TOTAIS `=SUM(F7:F9)`) e uma aba `GAP` com `G12 = ROUND('L. GAP '!P10*0.01,2)` apontando para o TOTAIS:
  - `test_preenche_entradas`: 3 trechos → F7:F9 com os comprimentos, fórmulas de J e N intactas (`ws["J7"].value.startswith("=")`).
  - `test_mais_trechos_que_o_modelo`: 5 trechos → TOTAIS vira `=SUM(F7:F11)` e `GAP!G12` passa a apontar para a linha 12.
  - `test_menos_trechos`: 2 trechos → linha sobrando apagada, TOTAIS `=SUM(F7:F8)`.
  - `test_nao_escreve_sobre_formula`: coluna com fórmula no modelo não é tocada mesmo que o levantamento traga o valor; vai para `alertas`.
  - `test_aba_com_espaco_no_nome`: `aba(wb, "L. GAP")` acha `'L. GAP '`.
  - `test_texto_herdado`: RESUMO com "AV. JOÃO LEITE" e obra "RUA X" → RESUMO trocado e alerta com "AV. JOÃO LEITE".
  - `test_abas_origem_divergencias`: as duas abas existem, com uma linha por escrita/divergência.
- [ ] **Step 2:** rodar `~/sei-venv/bin/python -m unittest tests.test_montagem_planilha -v` → FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar → PASS.

### Task 5: Três arquivos, recálculo, conferência e PDF

**Files:**
- Modify: `sei_montagem.py`
- Modify: `sei_orcamento.py` (só acrescentar `exportar_pdf`)
- Test: `tests/test_montagem_orcamento.py`

**Interfaces:**
- Consumes: `preencher` (Task 4); `sei_orcamento.para_xlsx(arq, pasta)`, `sei_orcamento.vinculos_externos(xlsx)`, `sei_orcamento.conferir(arquivo, referencias=..., ultimas=...)`, `sei_orcamento.referencias_padrao()`; `sei_tabelas.BIBLIOTECA`.
- Produces:
  - `modelos_da_obra(pasta: Path) -> dict[str, Path]` — acha onerado/desonerado/memória por nome (`Onerado`, `Desonerado`/`DES`, `Anexo VIII`/`Memorial`), na revisão mais alta.
  - `copia_com_tabelas_locais(xlsx: Path, destino: Path) -> Path` — copia e reescreve os alvos dos vínculos externos (`xl/externalLinks/_rels/*.rels`) que terminam em `40_Tabelas Atuais/...` para o arquivo de mesmo nome em `sei_tabelas.BIBLIOTECA`; alvo sem correspondente local → alerta.
  - `recalcular(xlsx: Path) -> Path` — LibreOffice headless com o perfil próprio de `sei_orcamento` (recalcula e salva xlsx com valores em cache).
  - `exportar_pdf(xlsx: Path, saida: Path) -> Path` em `sei_orcamento.py` — `soffice --convert-to pdf` com o perfil próprio, `nice 19`.
  - `montar_orcamento(numero: str, arquivos: list[Path], modelos: dict[str, Path], obra: str, rev: int) -> dict` → grava em `.../orcamento/<dig>/R<rev>/`: `levantamento.json`, `onerado.xlsx`, `desonerado.xlsx`, `memoria.xlsx`, `resultado.json` = `{"rev", "obra", "arquivos", "total_onerado", "total_desonerado", "divergencias": int, "sem_medida": int, "alertas": [...], "conferencia": {"onerado": res, "desonerado": res}, "coerentes": bool}`. `coerentes` = as abas de levantamento das três pastas têm os mesmos valores de entrada. Totais lidos do RESUMO da cópia recalculada.
  - `pdfs(dir_rev: Path) -> list[Path]` — `Anexo V Onerado.pdf`, `Anexo V Desonerado.pdf`, `Anexo VIII Memória.pdf` da versão aprovada (Task 6 diz qual).

- [ ] **Step 1: testes** (LibreOffice e conferir são lentos: mocká-los com `unittest.mock.patch` em `recalcular`, `exportar_pdf` e `sei_orcamento.conferir`; testar a lógica):
  - `test_modelos_da_obra`: pasta temporária com os nomes reais da João Leite R06/R07 → escolhe os três da R07.
  - `test_copia_com_tabelas_locais`: xlsx sintético com um externalLink apontando `file:///X:/GER_CCV/40_Tabelas Atuais/SICRO GO.xlsx` e o arquivo existindo em uma `BIBLIOTECA` temporária → `.rels` da cópia aponta para o local; o original fica igual.
  - `test_coerencia`: três pastas preenchidas com o mesmo levantamento → `coerentes is True`; mudar uma célula de entrada numa delas → `False`.
  - `test_resultado_json`: chaves acima presentes.
- [ ] **Step 2:** rodar `~/sei-venv/bin/python -m unittest tests.test_montagem_orcamento -v` → FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar → PASS.

### Task 6: Revisões do projeto e versão aprovada

**Files:**
- Modify: `sei_montagem.py`
- Test: `tests/test_montagem_revisao.py`

**Interfaces:**
- Consumes: Tasks 3–5.
- Produces:
  - `estado_obra(dig: str) -> dict` / `gravar_estado_obra(dig, est)` — `.../orcamento/<dig>/estado.json`: `{"rev": n, "aprovada": {"onerado": path, "desonerado": path, "memoria": path, "em": "AAAA-MM-DD", "origem": "telegram | 📎 | robô"}, "obra": str}`.
  - `marcar_aprovada(dig: str, arquivo: Path, papel: str, origem: str) -> None` — `papel` em `onerado|desonerado|memoria`.
  - `comparar(lev_ant: dict, lev_novo: dict) -> dict` → `{"entram": [...], "saem": [...], "mudam": [{"item", "antes", "depois", "dif_pct"}]}` por trecho (chave: rede + de + para) e por total de PAV.
  - `revisar(numero: str, arquivos: list[Path]) -> dict` — novo levantamento; base = a **aprovada** do `estado.json` (se não houver, a última do robô); `preencher` sobre ela; células trocadas pintadas (`PatternFill` amarelo `FFFF00`); aba `COMPARATIVO`; grava `R<n+1>/` e o resultado como na Task 5, com `"comparativo"`.
  - `revisao_do_desenho(nome: str) -> str | None` — "rev 03", "R03", "REV.02" → "03"/"02".

- [ ] **Step 1: testes**
  - `test_comparar`: trecho novo, trecho retirado, comprimento 100 → 110 → aparecem em entram/saem/mudam com `dif_pct == 10.0`.
  - `test_revisao_preserva_edicao`: aprovada com uma célula de entrada editada pelo orçamentista e uma célula fora das entradas editada (ex.: observação) → na R+1 a observação continua; só a quantidade que mudou no projeto foi trocada e está pintada.
  - `test_sem_aprovada_usa_ultima_do_robo`.
  - `test_revisao_do_desenho`: os três formatos.
- [ ] **Step 2:** rodar `~/sei-venv/bin/python -m unittest tests.test_montagem_revisao -v` → FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar → PASS.

### Task 7: Sugestões do Claude (itens e códigos que o modelo não cobre)

**Files:**
- Create: `.claude/commands/orcar-projeto.md`
- Modify: `sei_montagem.py`
- Test: `tests/test_montagem_sugestoes.py`

**Interfaces:**
- Consumes: `sei_bot.rodar_claude(instrucao, ...)` e `sei_bot.instrucao_de(arquivo, argumentos)` (já existem); `sei_tabelas.indice(fonte, mes)`.
- Produces:
  - `pedir_sugestoes(dir_rev: Path) -> Path` — grava `sugestoes_pedido.json` (`{"levantamento", "itens_do_modelo": [{"aba", "item", "tabela", "cod", "descricao"}], "nao_coube", "data_base", "indices": [caminhos em tabelas/indice/]}`) e devolve o caminho do `sugestoes.json` a ser gravado pelo Claude.
  - `validar_sugestoes(sug: dict, data_base: str) -> dict` — descarta código que não existe no índice da data-base (vira "sem código — cotação/composição própria"), com o motivo.
  - Comando `orcar-projeto.md`: lê o pedido, propõe `{"itens_sugeridos": [{"descricao", "un", "quant", "origem", "tabela", "cod", "motivo"}], "premissas": [{"nome": "DT aterro", "valor", "origem": "planilha-modelo RESUMO O5"}]}`; código só se achado no índice (grep); nunca altera a planilha; segue as regras invioláveis do CLAUDE.md da unidade.

- [ ] **Step 1: testes** — `test_validar_descarta_codigo_inexistente` (índice sintético com `{"95875": ...}`; sugestão com `95875` fica, com `99999` vira "sem código"); `test_pedido_tem_itens_do_modelo` (pasta sintética → lista com aba/código).
- [ ] **Step 2:** rodar `~/sei-venv/bin/python -m unittest tests.test_montagem_sugestoes -v` → FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar → PASS.

### Task 8: Robô — 📐 Orçar projeto, aprovação e 📎 Juntar ao SEI

**Files:**
- Modify: `sei_bot.py` (cartão do processo GERCON perto de `menu_pacote`; despacho de callbacks na lista da linha ~3643; `planilha_para_conferir`/`conferir_planilha`)
- Test: `tests/test_bot_orcar_projeto.py`

**Interfaces:**
- Consumes: `sei_montagem.montar_orcamento`, `revisar`, `marcar_aprovada`, `estado_obra`, `pdfs`, `pedir_sugestoes`; `em_thread`, `rodar_claude`, `baixar_do_telegram`, `enviar`, `enviar_arquivo`, `rodar_preparar(["externo", numero, json], painel, de, ate)`; `PROFUNDA_AUTO`/teto de consumo existentes.
- Produces:
  - Callbacks `op:` (prefixo novo, acrescentado à lista de prefixos de licitação): `op:ini:<dig>` (cartão de início), `op:ok:<dig>` (rodar), `op:sei:<dig>` (confirmar 📎), `op:seiok:<dig>` (incluir), `op:apr:<dig>:<papel>` (usar planilha recebida como aprovada).
  - `menu_orcar(dig, msg_id=None)` — cartão de início: arquivos do projeto achados (anexos coletados em `caixa/.../documentos/` com extensão dwg/dxf/xls/xlsx/pdf e os mandados ao robô), planilha-modelo escolhida por `modelos_da_obra` (ou a dos gabaritos em `modelos/gercon/`), data-base (mais recente do índice), BDI do modelo e as premissas (DT, administração local) lidas do RESUMO; botões "▶️ Orçar", "Cancelar".
  - `orcar_projeto(dig)` — roda em `em_thread`: `revisar` se `estado_obra(dig)["rev"]` existe, senão `montar_orcamento`; depois `pedir_sugestoes` + `rodar_claude(instrucao_de("orcar-projeto.md", ...))` com o teto `TETO_CONSUMO_PROFUNDA_AUTO`; envia o cartão-resumo (totais onerado/desonerado, nº de divergências, sem medida, itens sugeridos, alertas, comparativo quando houver) e os três `.xlsx` com `enviar_arquivo`; botão "📎 Juntar ao SEI".
  - `juntar_ao_sei(dig)` — bloqueia se a conferência da versão aprovada tiver erro ou `coerentes` for falso; exporta os PDFs; grava `.../R<n>/sei.json` no formato do `sei_preparar.py externo`: `{"classificacao": [{"arquivo": "<pdf>", "tipo": "Planilha", "nome_arvore": "Anexo V Orçamento Onerado R<n>", "formato": "nato-digital"}, ...]}` e chama `rodar_preparar(["externo", numero, str(sei_json)], ...)`; mensagem final diz "Nada foi assinado nem enviado". Pede confirmação antes (`op:sei` → `op:seiok`).
  - Planilha recebida no Telegram cujo nome contém o de uma obra com `estado.json` (ou legenda com "aprovad"): depois do `conferir_planilha`, botões "✅ Usar como versão aprovada (onerado | desonerado | memória)" → `marcar_aprovada(..., origem="telegram")`.

- [ ] **Step 1: testes** (no estilo de `tests/test_bot_licitacao.py`: `enviar`, `editar`, `rodar_preparar`, `rodar_claude` e `sei_montagem.*` mockados):
  - `test_cartao_inicio_lista_arquivos_e_premissas`.
  - `test_orcar_envia_tres_planilhas_e_botao_sei`.
  - `test_juntar_ao_sei_pede_confirmacao`: `op:sei` não chama `rodar_preparar`; `op:seiok` chama com `"externo"` e o JSON tem 3 PDFs, nenhum `.xlsx`.
  - `test_juntar_bloqueado_com_erro_de_conferencia`.
  - `test_aprovar_planilha_recebida`: callback `op:apr:<dig>:onerado` grava `estado.json` com `origem == "telegram"`.
- [ ] **Step 2:** rodar `~/sei-venv/bin/python -m unittest tests.test_bot_orcar_projeto -v` → FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar → PASS, e a suíte inteira `~/sei-venv/bin/python -m unittest discover -s tests` → tudo OK.

### Task 9: Teste cego na João Leite, documentação e instalação

**Files:**
- Create: `/tmp/claude-1000/-home-gustavo/8b488599-501d-4f96-ae14-1f3e3c6d0995/scratchpad/teste_orcar_jl.py`
- Modify: `unidades/GERCON/CLAUDE.md` (seção curta "Orçamento a partir de projeto": tolerância, regra do número do projetista, camadas em `modelos/gercon/camadas_cad.json`), `modelos/gercon/guias/planilhas_orcamento.md` (abas de entrada e as colunas de entrada da R07), `VERSAO.txt` (→ `2026-11-08.1`), `.gitignore` (lista branca: `sei_levantamento.py`, `sei_montagem.py`, `modelos/gercon/camadas_cad.json`, `.claude/commands/orcar-projeto.md`, os testes novos, o spec e o plano), `.manifesto_instalacao` (regenerar como nas versões anteriores).

- [ ] **Step 1:** script do teste cego: copia a R07 (onerado, desonerado, memória) para uma pasta temporária como modelo, **zera as entradas das abas de levantamento**, roda `montar_orcamento` com os arquivos de `~/GERCON/23.18.000001744-2_Av. João Leite/Projetos/` e compara, item a item, a QUANT. de cada aba de itens e o total do RESUMO com a R07 original (as duas recalculadas com as tabelas locais).
- [ ] **Step 2:** rodar (em segundo plano, Pi lento) e gravar o relatório em `resultado_teste/orcar_jl.json`: % de itens com diferença ≤ 2 % (meta 90 %) e, para cada diferença maior, a explicação: "revisão diferente", "erro do robô" ou "erro da planilha". Corrigir os "erro do robô" voltando à task dona.
- [ ] **Step 3:** atualizar os documentos e a instalação listados acima; suíte inteira OK; `systemctl --user restart sei-bot` e conferir no log que subiu sem erro.
- [ ] **Step 4:** mandar ao usuário o resumo do teste cego e as divergências achadas no projeto real (ex.: o `Resumos` da planilha GAP rev 03 com logradouros "Rua BD-xx", herdados de outra obra).
