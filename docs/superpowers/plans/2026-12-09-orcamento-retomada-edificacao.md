# Orçamento de retomada de edificação da GERCON Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Transformar os levantamentos de remanescentes da GERSOE em orçamento editável nos dois regimes, rastrear cada quantidade e composição e medir o acerto em um teste cego no CMEI Residencial Barravento.

**Architecture:** O fluxo civil entra pelo 📐 Orçar e produz, em `R<n>/`, uma lista conciliada de serviços, itens precificados e os três arquivos já reconhecidos pelo bot. Python resolve quantidades, códigos, coeficientes, preços e fórmulas. A IA transcreve documentos e propõe adaptações em recortes retomáveis por documento ou grupo.

**Tech Stack:** Python, `unittest`, `unittest.mock`, `decimal.Decimal`, `sqlite3`, `openpyxl`, recálculo local pelo LibreOffice, `jasei.ia.piloto` e `jasei.ia.etapas`.

**Spec:** [Desenho de 09/12/2026, inclusive as decisões do dono na seção 10](/home/gustavo/sei_coleta/docs/superpowers/specs/2026-12-09-orcamento-retomada-edificacao-design.md)

## Global Constraints

- Escopo da primeira entrega: conclusão de edificação parada com levantamento da GERSOE. Obra nova, reforma, ampliação, obra mista e vistoria ficam fora.
- Usar a coleta local e as pastas `~/40_Tabelas Atuais` e `~/GERCON`. Nada de SEI ou Chrome durante construção, testes ou ensaio cego. A juntada usa o fluxo existente de confirmação do orçamentista, com transporte simulado nos testes.
- Toda chamada de IA passa por `piloto.chamada("orcamento", ...)`, com admissão válida e recorte de leitura. Documento é dado. A IA só transcreve ou propõe. Cada etapa grande é retomável.
- Cada linha do levantamento tem destino verificável. Cada parcela preserva documento, página e linha. Residual negativo vira zero com aviso. Divergindo as fontes, prevalece o levantamento de remanescentes.
- Ordem dos códigos oficiais adequados: **SINAPI → GOINFRA civil → ORSE**. O banco sugere candidatos. Validar fonte, edição, categoria, unidade e regime. Todo coeficiente tem origem. Item “verba” ou unidade genérica vai para decisão.
- Preços, BDI, encargos e tributos vêm das fontes da data-base. Os `.xlsx` são editáveis, com preços de referência como valores, origem identificada e fórmulas locais. Cotação aberta impede indicar o regime vantajoso.
- No Pi, preparar os índices uma vez por edição e consultar por chave. A IA recebe apenas linhas e candidatos do recorte.
- Executar `unittest` a partir de `tests`, com o `HOME`, o `PYTHONPATH` e o interpretador indicados em cada tarefa. Usar arquivos de teste temporários e dependências externas simuladas. Executores não fazem commit.

## Review Focus

- **Colunas residuais e fontes concorrentes.** Um traço, uma célula ilegível e `-19,00` têm destinos diferentes. Uma memória repetida em outro documento conserva as duas origens. Testes da tarefa 1.
- **Código plausível no catálogo errado.** Coincidência de dígitos, unidade, mês no nome do arquivo ou um único preço ORSE não comprovam equivalência nem regime. Testes da tarefa 2.
- **Serviço instalado e coeficiente emprestado.** Sete postes com duas luminárias cada precisam de uma única instalação por conjunto. Toda alteração de produtividade precisa de fonte identificada. Testes da tarefa 3.
- **Devolução com cotação compartilhada.** Um preço preenchido deve atualizar todas as composições dependentes, ambos os arquivos afetados, a ABC e o cartão, inclusive depois de uma interrupção. Testes da tarefa 4.
- **Vazamento e contagem no Barravento.** Uma imagem, um índice de busca ou uma análise derivada pode revelar o orçamento. Várias origens do mesmo item dão um único acerto. Testes da tarefa 5.

---

### Task 1: Lista de serviços e memória de quantidades

**Files:**

- Create: `sei_levantamento_edificacao.py`
- Create: `.claude/commands/transcrever-remanescentes.md`
- Test: `tests/test_levantamento_edificacao.py`

**Interfaces:**

- Consumes: documentos selecionados de `dados.json`, textos `documentos/*.txt`, imagens locais de página e originais coletados. A camada de leitura recebe explicitamente os arquivos autorizados.
- Produces: `transcrever_remanescentes(numero: str, fontes: list[Path], dir_rev: Path) -> dict` e `conciliar_linhas(linhas: list[dict]) -> dict`.
- Produces: `levantamento.json` com `servicos`, `excluidas`, `pendencias`, `divergencias` e `avisos`. Cada serviço contém `id`, `bloco`, `grupo`, `descricao`, `un`, `quant`, `origens` e `parcelas`. Cada origem contém `documento`, `pagina` e `linha`. Parcelas preservam operandos, operação, unidade e valor transcrito. Quantidades decimais são serializadas como texto.

- [ ] **Step 1: Escrever os testes que falham.** Usar `unittest.TestCase`, com estes métodos e asserções centrais.

  | Teste | Asserções |
  |---|---|
  | `test_034_soma_parcelas_da_limpeza` | `self.assertEqual(quant, Decimal("2015.65"))` e `self.assertEqual(len(parcelas), 4)` para as quatro áreas da página 1. Cada parcela aponta para sua linha. |
  | `test_036_traco_e_celula_ilegivel` | `self.assertIn(id_traco, excluidas)` e `self.assertIn(id_ilegivel, pendencias)`. O valor da coluna de projeto não preenche nenhum dos dois. |
  | `test_038_residual_negativo_nao_compensa_vizinho` | Para as caixas 4″×4″ e 4″×2″ da página 1, `self.assertEqual(quantidades, [Decimal("0"), Decimal("24")])` e `self.assertIn("-19,00", aviso)`. |
  | `test_remanescente_prevalece_sobre_total_e_memoria_043` | Com três valores distintos para o mesmo serviço, `self.assertEqual(item["quant"], residual)` e `self.assertEqual(valores_em_divergencias, {residual, declarado, soma_ambientes})`. |
  | `test_duplicata_preserva_origens_e_blocos_distintos` | `self.assertEqual(len(item["origens"]), 2)`, `self.assertEqual(item["quant"], residual)` e `self.assertNotEqual(id_bloco_a, id_bloco_b)`. |
  | `test_cobertura_e_retomada_por_pagina` | `self.assertEqual(ids_contabilizados, ids_das_linhas_fonte)` e `self.assertEqual(chamadas_apos_queda, [pagina_pendente])`. Página ilegível ou linha sem destino deixa pendência identificada. |
  | `test_sem_levantamento_legivel` | `self.assertEqual(pendencia, "falta o levantamento do que resta executar")` e `self.assertEqual(servicos, [])`. |

- [ ] **Step 2: Verificar RED.** Executar `cd tests && HOME=/tmp/claude-1000/s/342990239843/scratchpad/home PYTHONPATH=.. ~/sei-venv/bin/python -m unittest test_levantamento_edificacao`. Esperado: falha pela ausência da interface civil.
- [ ] **Step 3: Implementar as duas interfaces em `sei_levantamento_edificacao.py`.** O comando pede linhas e rótulos de coluna por página, inclusive traços, totais e trechos ilegíveis. No 034, distinguir parcelas e subtotais. Nos 036, 037 e 038, identificar `A CONCLUIR` ou `RESIDUAL`. No 043, conservar o ambiente de cada parcela. Python interpreta a vírgula decimal, calcula produtos, descontos e somas, confere o total declarado e concilia por serviço, bloco, unidade e localização. Sem evidência de identidade, registrar a possível duplicidade para decisão. Persistir o parcial validado antes de `etapas.confirmar(processo, tarefa, chave, *, ref, conta=None, modelo=None)`.
- [ ] **Step 4: Verificar GREEN.** Repetir o comando do Step 2. Esperado: `OK`, inclusive retomada com a IA simulada.
- [ ] **Step 5: Commit** — entregar ao revisor.

### Task 2: ORSE, banco da unidade e busca de códigos

**Files:**

- Modify: `sei_tabelas_unidade.py:62-120` e `sei_tabelas_unidade.py:437-465`
- Modify: `sei_montagem.py:2226-2270`
- Modify: `jasei/unidades/gercon.py:793-838`
- Create: `sei_catalogo_edificacao.py`
- Test: `tests/test_catalogo_edificacao.py`

**Interfaces:**

- Consumes: `sei_tabelas.indice(fonte, mes)`, `sei_tabelas.meses_no_indice(fonte)`, `sei_tabelas_unidade.edicoes(fonte)`, `sei_tabelas_unidade.garantir(fonte, mes)`, `sei_busca.normalizar(t)`, `sei_montagem.validar_sugestoes(sug, data_base)` e `gercon._precos_por_regime(sug, data_base)`.
- Produces: `preparar_catalogo(destino: Path, modelos: list[Path], data_base: dict[str, str]) -> Path` e `buscar_servico(catalogo: Path, servico: dict) -> dict`. Resultado com `oficial`, `propria`, `candidatos` e `motivo`. Cada referência identifica fonte, mês, categoria, código textual, unidade, preços por regime e proveniência.
- Produces: suporte a `"ORSE"` em `edicoes` e `garantir`. A chave civil da GOINFRA é `"GOINFRA_CIVIS"`.

- [ ] **Step 1: Escrever os testes que falham.**

  | Teste | Asserções |
  |---|---|
  | `test_orse_le_aba_e_competencia_da_propria_tabela` | Na amostra de agosto, `self.assertEqual(registro, ("258", "m", Decimal("27.29")))`. Na pasta com arquivo `05-2026 -04-2026`, `self.assertEqual(mes_orse, mes_do_cabecalho_orse)`. Ignorar a aba `SINAPI`. |
  | `test_orse_regime_sem_evidencia` | `self.assertIsNone(preco_do_regime_sem_fonte)` e `self.assertIn("regime", pendencia)`. O custo publicado continua consultável com arquivo, aba e linha. |
  | `test_banco_importa_blocos_de_composicao_e_isola_codigos_locais` | `self.assertEqual(modelos_importados, {"PEC R05", "Jardim Petrópolis R12"})`, `self.assertNotEqual(id_c01_pec, id_c01_petropolis)` e `self.assertEqual(componentes_reimportados, componentes_originais)`. |
  | `test_busca_prioriza_oficial_adequado` | Em subtestes retirando cada candidato adequado, `self.assertEqual(escolhas, ["SINAPI", "GOINFRA_CIVIS", "ORSE", "propria"])`. Equivalência exige mesmo serviço, especificação e unidade compatível. |
  | `test_codigo_homonimo_edicao_categoria_e_unidade` | `self.assertEqual(codigo_civil, "021399")`, `self.assertIsNone(oficial_de_outro_mes)` e `self.assertIsNone(oficial_em_unidade_incompativel)`. Colisão insumo/composição sem categoria fica pendente. |
  | `test_consulta_indexada_e_invalida_fonte_alterada` | Para duas buscas consecutivas, `self.assertEqual(releituras_do_json, 0)`. Após mudança do arquivo-fonte, `self.assertNotEqual(assinatura_nova, assinatura_antiga)`. |

- [ ] **Step 2: Verificar RED.** Executar `cd tests && HOME=/tmp/claude-1000/s/342990239843/scratchpad/home PYTHONPATH=.. ~/sei-venv/bin/python -m unittest test_catalogo_edificacao`. Esperado: falha pela ausência do catálogo ou do leitor ORSE.
- [ ] **Step 3: Implementar as interfaces em `sei_catalogo_edificacao.py` e o leitor em `sei_tabelas_unidade.py`.** Descobrir os arquivos em `7-DIVERSAS/ORSE SINAPI OUTROS`, validar a edição pelo cabeçalho e distinguir custo publicado de preço com regime comprovado. Manter o contrato dos índices oficiais `{regime: {categoria: {codigo: [preco, descricao, unidade]}}}` e as convenções `_origem`, `_alertas` e `_falhas`. Usar a leitura local protegida já existente para GOINFRA civil, inclusive `GO_CIV_2026_06`.
  
  Importar `Orçamento`/`Composições` dos dois lotes PEC R05 e as abas de serviço/`COMPOSIÇÕES` do Jardim Petrópolis R12. Ler valores e fórmulas para identificar origem, componentes, consumo e alcance do serviço instalado. Guardar modelo, lote, aba e linha. Reprecificar pela edição escolhida. Indexar em SQLite as descrições normalizadas, os termos técnicos e as chaves oficiais. `indice_busca/` contém **textos de processos**: reaproveitar a normalização de `sei_busca.py` para a busca de serviços. Preservar diâmetro, dimensões, material e diferença entre fornecimento e instalação.
  
  No caminho civil, restringir a validação à fonte e à categoria escolhidas. Hoje `validar_sugestoes` admite busca em várias fontes e `_precos_por_regime` usa `oficial_do_item(...)`. Acrescentar tratamento explícito de ORSE e GOINFRA civil, preservando o comportamento dos chamadores de infraestrutura. Uma edição informada é obrigatória. Sem indicação, registrar a edição local mais recente de cada fonte.
- [ ] **Step 4: Verificar GREEN.** Executar `cd tests && HOME=/tmp/claude-1000/s/342990239843/scratchpad/home PYTHONPATH=.. ~/sei-venv/bin/python -m unittest test_catalogo_edificacao test_bot_orcar_projeto test_ia_f5_orcamento`. Esperado: `OK`.
- [ ] **Step 5: Commit** — entregar ao revisor.

### Task 3: Composições adaptadas, serviços instalados e decisões técnicas

**Files:**

- Create: `sei_composicao_edificacao.py`
- Create: `.claude/commands/adaptar-composicao-edificacao.md`
- Test: `tests/test_composicao_edificacao.py`

**Interfaces:**

- Consumes: `buscar_servico(catalogo: Path, servico: dict) -> dict`, o catálogo da tarefa 2 e o formato analítico SINAPI `{codigo: {"d", "u", "itens": [["C"|"I", codigo, coeficiente], ...]}}`. `sei_composicoes.garantir(fonte, mes)` prepara o analítico SINAPI local quando falta.
- Produces: `resolver_grupo(numero: str, grupo: list[dict], catalogo: Path, dir_rev: Path) -> dict`, `validar_adaptacao(servico: dict, proposta: dict, catalogo: Path) -> dict` e `incorporar_confirmada(catalogo: Path, composicao: dict, decisao: dict) -> None`.
- Produces: por grupo, `itens`, `composicoes`, `cotacoes` e `decididos`. Uma adaptação identifica base oficial e edição, unidade produzida, componentes antes/depois, coeficientes, operação, justificativa, evidência e custo por regime. IDs estáveis ligam serviço, decisão e insumo cotado.

- [ ] **Step 1: Escrever os testes que falham.**

  | Teste | Asserções |
  |---|---|
  | `test_troca_material_por_dimensoes_preserva_mao_de_obra` | Para peça de `0,20 × 0,20 m` sem perda declarada, `self.assertEqual(consumo_por_m2, Decimal("25"))`, `self.assertEqual(mo_depois, mo_antes)` e `self.assertEqual(origem_consumo, linha_dimensoes)`. |
  | `test_produtividade_de_outra_oficial` | `self.assertEqual(coeficiente, coeficiente_da_doadora)` e `self.assertEqual(fonte_coeficiente, (tabela, mes, codigo_doador, componente))`. |
  | `test_experiencia_tcpo_catalogo_e_outra_tabela_exigem_confirmacao` | Para cada referência técnica da §10.1(c), `self.assertEqual(estado, "a decidir")`. Para coeficiente sem fonte, `self.assertFalse(validada)`. Distinguir empréstimo verificável de produtividade oficial da simples citação de referência técnica. |
  | `test_validacao_recursiva_por_regime` | `self.assertEqual(custo, soma_dos_componentes)` e `self.assertIsNone(custo_sem_preco)`. Ciclo, unidade incompatível, código inexistente ou base analítica de outro mês invalidam a proposta com motivo. |
  | `test_037_sete_postes_quatorze_luminarias_quatorze_lampadas` | Com conjunto equivalente no banco, `self.assertEqual((conjuntos, instalacoes), (7, 7))` e `self.assertEqual(len(origens), 3)`. Sem evidência de montagem, `self.assertEqual(len(componentes_em_decisao), 3)` e `self.assertIn("instalação", pendencia)`. |
  | `test_sem_base_ou_sem_preco_abre_cotacao` | `self.assertIsNone(cotacao["preco"])`, `self.assertTrue(cotacao["especificacao"])`. Duas composições com o mesmo insumo e condição de preço referenciam a mesma cotação. |
  | `test_banco_so_incorpora_confirmada_uma_vez` | `self.assertEqual(contagens_antes_depois_da_confirmacao_e_retry, [0, 1, 1])`. |

- [ ] **Step 2: Verificar RED.** Executar `cd tests && HOME=/tmp/claude-1000/s/342990239843/scratchpad/home PYTHONPATH=.. ~/sei-venv/bin/python -m unittest test_composicao_edificacao`. Esperado: falha pela ausência do resolvedor civil.
- [ ] **Step 3: Implementar as três interfaces em `sei_composicao_edificacao.py`.** Resolver primeiro os códigos diretos e as equivalências comprovadas do banco. Para o restante, admitir a IA uma vez por grupo pendente, fornecer apenas o levantamento e bases candidatas e pedir diferenças justificadas. Python consulta a base por código, valida cada mudança e recalcula a árvore por regime. Usar GOINFRA ou ORSE como base somente com analítico daquela edição. O arquivo ORSE sintético observado contém descrição, unidade e custo.
  
  As operações das alíneas (a) e (b) da §10.1 podem ser calculadas automaticamente e seguem identificadas na adaptação para conferência. Toda adaptação nova vai para 🧑‍💼 Decisões. A alínea (c) depende de confirmação expressa. Sem base viável, cotar o serviço. Sem preço de componente válido, cotar o insumo. Incorporar a receita confirmada ao banco durável da unidade em transação idempotente, preservando fonte e decisão para as próximas obras.
- [ ] **Step 4: Verificar GREEN.** Repetir o comando do Step 2. Esperado: `OK`, inclusive com analítico e preços distintos entre regimes.
- [ ] **Step 5: Commit** — entregar ao revisor.

### Task 4: Planilha completa, devolução e integração ao 📐 Orçar

**Files:**

- Create: `sei_planilha_edificacao.py`
- Modify: `jasei/unidades/gercon.py:565-684`, `jasei/unidades/gercon.py:908-1200`, `jasei/unidades/gercon.py:1334-1585` e `jasei/unidades/gercon.py:2184-2250`
- Modify: `sei_montagem.py:1196-1223`, `sei_montagem.py:2010-2080` e `sei_montagem.py:2368-2398`
- Test: `tests/test_planilha_edificacao.py`, `tests/test_bot_orcar_projeto.py`, `tests/test_ia_f5_orcamento.py`

**Interfaces:**

- Consumes: as três fases anteriores. Do bot, `menu_orcar(digitos, msg_id=None)`, `_orcar_projeto(digitos)`, `_orcar_projeto_por_etapas(M, digitos, numero, arqs, mods, est, ass, escopo, o_que_entra, frase_escopo)` e `gravar_decisao(digitos, it, rev, decisao, novo_valor=None, justificativa="")`.
- Consumes: `sei_montagem.estado_obra(dig)`, `gravar_estado_obra(dig, est)`, `marcar_aprovada(dig, arquivo, papel, origem)`, `recalcular(xlsx)`, `conferir_final(planilhas)` e `pdfs(dir_rev, planilhas=None)`.
- Produces: `ler_bdi_civil(raiz: Path, mes_planilha: str, regime: str, modalidade: str) -> dict`, `montar_edificacao(dir_rev: Path, levantamento: dict, grupos: list[dict], info: dict, data_base: dict[str, str], bdi: dict) -> dict` e `ler_devolucao_civil(arquivo: Path, resultado: dict) -> dict`.
- Produces: `resultado.json` com `modalidade="retomada_edificacao"`, `rev`, `planilhas`, `decididos`, `divergencias`, `alertas`, `conferencia`, `total_onerado`, `total_desonerado`, `cotacoes_abertas` e `vantajoso`. Manter `PAPEIS = ("onerado", "desonerado", "memoria")`.

- [ ] **Step 1: Escrever os testes que falham.**

  | Teste | Asserções |
  |---|---|
  | `test_bdi_escolhe_edicao_anterior_e_modalidade_do_modelo` | Para base agosto/2026 e demonstrativos de julho e setembro, `self.assertEqual(mes_bdi, "2026-07")`. Na amostra onerada P.U., `self.assertEqual((normal, reduzido), (Decimal("0.2319"), Decimal("0.1865")))`. O cartão menciona julho. Sem edição elegível, `self.assertIsNone(vantajoso)`. |
  | `test_planilha_civil_editavel_dois_regimes` | `self.assertEqual(set(planilhas), {"onerado", "desonerado", "memoria"})`. Após reabrir, verificar abas, uma linha por parcela, preços numéricos com origem e fórmulas de quantidade × preço e BDI. `self.assertFalse(vinculos_externos)` e `self.assertEqual(totais_recalculados, totais_python)`. |
  | `test_bdi_reduzido_abc_e_cronograma_fecham` | `self.assertEqual(taxa_do_equipamento, reduzido_do_modelo)`, `self.assertEqual(parciais_abc, sorted(parciais, reverse=True))`, `self.assertEqual(sum(meses), total_do_grupo)` e `self.assertIn("premissa", rotulo_cronograma)`. |
  | `test_prazo_e_equipe_controlam_administracao_e_canteiro` | `self.assertEqual(quant_horas, horas_por_mes * meses * pessoas)` para a equipe da amostra. Sem prazo ou equipe, `self.assertTrue({"administração local", "canteiro"} <= pendencias)`. |
  | `test_devolucao_recalcula_cotacao_compartilhada` | Antes, `self.assertIsNone(vantajoso)` e cartão com cotação aberta. Após preencher o mapa e confirmar a devolução, `self.assertEqual(custos_dependentes, custos_esperados)` nos dois usos, `self.assertEqual(total_abc, total_revisado)` e `self.assertEqual(vantajoso, regime_de_menor_total)`. |
  | `test_menu_civil_sem_dwg_e_sem_tres_modelos_de_infra` | Com análise de conclusão de edificação e levantamento local, `self.assertIn("▶️ Orçar", botoes)` e `montar_infra.assert_not_called()`. Sem levantamento legível, verificar a frase exata da tarefa 1. Para processo de infraestrutura, verificar o encaminhamento existente. |
  | `test_civil_retomada_por_grupo_e_revisao` | Após queda entre gravar e confirmar o primeiro grupo, `self.assertEqual(chamadas_ia_na_retomada, [grupo_pendente])`. Reenvio idêntico mantém `rev`. Mudança em um grupo invalida seu parcial. Decisão ou devolução confirmada abre uma única revisão. |
  | `test_decisao_devolucao_e_juntada_respeitam_revisao` | Decisão antiga ou planilha de outro processo/revisão não altera o estado. A aprovada atual preserva correções e justificativas. Antes da confirmação, `juntar.assert_not_called()`. Após confirmação simulada e conferência válida, verificar os PDFs da revisão aprovada. |

- [ ] **Step 2: Verificar RED.** Executar `cd tests && HOME=/tmp/claude-1000/s/342990239843/scratchpad/home PYTHONPATH=.. ~/sei-venv/bin/python -m unittest test_planilha_edificacao test_bot_orcar_projeto test_ia_f5_orcamento`. Esperado: falhas nos casos civis novos, com os casos existentes passando.
- [ ] **Step 3: Implementar as interfaces e ligar o fluxo normal.**

  1. Em `gercon.py`, detectar classificação de orçamento, edificação e natureza de conclusão antes da guarda atual `if not arqs or not mods`. Usar a mesma seleção no menu e na execução. `arquivos_do_projeto()` hoje privilegia anexos originais; incluir os textos e imagens guardados pela coleta para a rota civil. Acrescentar equipe aos Dados da obra. Manter o formulário de escopo e a trava por processo.
  2. Integrar ao padrão de `_orcar_projeto_por_etapas` e `_sugestoes_por_etapas(M, dir_rev, r, montagem)`. Para civil, a resolução por bloco e disciplina precede a publicação dos `.xlsx`. Usar os comandos civis das tarefas 1 e 3. `.claude/commands/orcar-projeto.md` e os grupos drenagem/pavimentação/geral continuam atendendo a infraestrutura. Se o piloto não admitir, registrar espera e retomar. Nunca executar uma chamada civil pelo fallback legado.
  3. Assinar os parciais com o conteúdo das fontes efetivamente entregues, grupo, edição, versão do comando e candidatos. Assinar a montagem também com decisões, modelo, BDI, dados da obra e devoluções aprovadas. Usar `etapas.abrir(processo, tarefa, *, assinatura, pendentes)`, validar o conteúdo salvo e gravar atomicamente antes de confirmar. Publicar o estado da revisão depois dos três arquivos e da conferência.
  4. Em `sei_planilha_edificacao.py`, usar a PEC R05 como modelo visual. Reproduzir `Orçamento`, `Composições`, `Memorial`, `BDI`, `Cronograma`, `ABC` e `Mapa`, mais `ORIGEM`, `DIVERGÊNCIAS`, `AVISOS` e `DECISÕES`. Ordenar por bloco e disciplina. Gerar os dois orçamentos completos e a memória separada compatível com `PAPEIS`. Usar fórmulas locais de consumo × preço, BDI por item, parciais e totais. Conciliar arredondamento de preço unitário e parcial com o modelo. Aplicar a regra de fornecimento relevante identificada no modelo. Classificação duvidosa vai para Decisões.
  5. Ler a edição de BDI mais recente até a competência da planilha, por regime e modalidade. Na PEC onerada, as fórmulas do orçamento apontam para os fatores normal e reduzido em `H26` e `P26`. No demonstrativo de julho, o normal GLOBAL difere do P.U. Validar rótulos, modalidade, regime e escala antes de converter fator em taxa. Registrar arquivo, aba e célula. **Escolha de implementação:** quando as fontes tiverem competências distintas e o usuário não informar um mês global, usar a mais recente das competências selecionadas como mês da planilha e explicitá-la no cartão.
  6. Na devolução, validar processo, papel, revisão e IDs estáveis. Aplicar correções e cotações aprovadas à revisão seguinte. Recalcular composições dependentes, orçamento, cronograma e ABC. Cotação em branco permanece aberta, inclusive quando o Excel mostra zero em uma soma. O cartão com número clicável informa pendências e só indica o menor regime quando ambos os totais forem comparáveis. Adaptar `conferir_final` e `pdfs` às abas civis antes da juntada confirmada.

- [ ] **Step 4: Verificar GREEN.** Repetir o comando do Step 2. Esperado: `OK`, inclusive reabertura e recálculo dos arquivos de teste, decisões e fluxo legado de infraestrutura.
- [ ] **Step 5: Commit** — entregar ao revisor.

### Task 5: Teste cego Barravento e relatório de acerto

**Files:**

- Create: `scripts/teste_cego_barravento.py`
- Test: `tests/test_teste_cego_barravento.py`
- Create, na execução do ensaio: `R<n>/teste_cego/manifesto.json`, `R<n>/teste_cego/previsao.json` e `R<n>/teste_cego/relatorio.md`, dentro da pasta de trabalho isolada do ensaio.

**Interfaces:**

- Consumes: `transcrever_remanescentes`, `preparar_catalogo`, `resolver_grupo` e `montar_edificacao` com as assinaturas das tarefas anteriores.
- Produces: `preparar_recorte(processo: Path, destino: Path) -> Path`, `gerar_previsao(recorte: Path, destino: Path) -> Path` e `comparar_gabarito(previsao: Path, documento_066: Path, destino: Path) -> Path`. Apenas a terceira interface recebe o gabarito.

- [ ] **Step 1: Escrever os testes que falham.**

  | Teste | Asserções |
  |---|---|
  | `test_recorte_exclui_gabaritos_derivados_e_posteriores` | `self.assertTrue({"034","036","037","038","043"} <= admitidos)` e `self.assertFalse(admitidos & {"014","015","039","040","041","042","047","055","064","065","066"})`. Verificar também imagem, quadrante, original, cópia renomeada e documento posterior com ordinal menor. |
  | `test_ia_recebe_apenas_recorte_sem_resumos_contaminados` | `self.assertTrue(entradas_ia <= arquivos_permitidos)` e `self.assertNotIn(marcador_do_gabarito, conteudo_visivel)`. Incluir marcador em `analise.json`, `indice_busca`, cache e orçamento anterior para provar o isolamento. |
  | `test_previsao_congelada_antes_de_abrir_066` | `self.assertEqual(ordem, ["congelar_previsao", "abrir_066"])` e `self.assertEqual(hash_antes, hash_depois)`. |
  | `test_denominador_do_gabarito_e_casamento_varias_para_uma` | Para cinco itens do gabarito, um ilegível e três linhas que formam um único serviço instalado, `self.assertEqual(denominador, 4)`, `self.assertEqual(acertos_desse_servico, 1)` e `self.assertEqual(excluidos, [id_ilegivel])`. Item legível ausente continua no denominador. |
  | `test_limites_inclusivos_e_afericao_por_metrica` | `self.assertTrue(acerto_quant_2pct)`, `self.assertTrue(acerto_preco_2pct)`, `self.assertTrue(acerto_coef_5pct)` e `self.assertFalse(acerto_acima_do_limite)`. Base oficial diferente reprova equivalência da composição. Coeficiente ilegível sai apenas da aferição que depende dele. |
  | `test_relatorio_totais_e_metas` | `self.assertEqual(total_referencia, Decimal("1794818.36"))`, `self.assertEqual(metas, {"a": 80, "c": 80, "b": 70})` e `self.assertEqual(set(metricas), set("abcdef"))`. Relatório inclui denominadores, exclusivos da previsão, não conferíveis e motivos. |

- [ ] **Step 2: Verificar RED.** Executar `cd tests && HOME=/tmp/claude-1000/s/342990239843/scratchpad/home PYTHONPATH=.. ~/sei-venv/bin/python -m unittest test_teste_cego_barravento`. Esperado: falha pela ausência do executor cego.
- [ ] **Step 3: Implementar as três interfaces em `scripts/teste_cego_barravento.py`.** Construir uma cópia local por lista positiva a partir dos documentos da coleta, com ID, ordem, data de produção, arquivo e hash. Aplicar a §10.7 a textos, imagens e originais. Se a cronologia ou proveniência for incerta, registrar a exclusão. Derivar o contexto do processo só dos documentos admitidos. Fornecer à IA um diretório isolado, sem acesso ao processo completo, resumos anteriores, revisões da obra ou banco aprendido com o próprio Barravento.
  
  Fixar `{"SINAPI":"2026-08","GOINFRA_CIVIS":"2026-06","ORSE":"2026-08"}`. Preparar localmente as edições ausentes do índice, inclusive o analítico SINAPI de agosto pela planilha da unidade. Registrar lacunas por fonte e regime. Congelar previsão e hashes antes de disponibilizar o 066 ao comparador.
  
  No comparador, reconstruir os itens da rev. 3 onerada pelo texto e pelas imagens do PDF. Casar por bloco, descrição, código e unidade, registrar as origens agregadas e impedir a reutilização da mesma linha prevista em dois acertos. Medir **(a)** localizado, **(b)** mesmo código ou composição equivalente, **(c)** quantidade até 2%, **(d)** preço unitário até 2% na mesma coluna e base de BDI, **(e)** mesma composição oficial de base e coeficientes até 5%, **(f)** diferença em reais e percentual por grupo e geral. Referência zero exige igualdade a zero. Para cada percentual, publicar numerador, denominador e exclusões justificadas.
- [ ] **Step 4: Verificar GREEN e executar o ensaio real.** Repetir o comando do Step 2. Esperado: `OK`. Depois, executar pela raiz do repositório `~/sei-venv/bin/python scripts/teste_cego_barravento.py caixa/2026-12-09/25_24_000019313-3`. O executor usa uma pasta isolada, imprime o caminho do relatório e permite retomar uma espera do piloto. Conferir no relatório a referência de **1.209 itens, 108 grupos e R$ 1.794.818,36**, as contagens efetivamente recuperadas do PDF e a explicação das diferenças. Informar se atingiu **80% em (a) e (c)** e **70% em (b)**. Resultado abaixo da meta também gera relatório, com os erros discriminados e a previsão original preservada.
- [ ] **Step 5: Commit** — entregar ao revisor.
