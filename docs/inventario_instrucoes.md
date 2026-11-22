# Inventário das instruções originais

Cada linha cobre a seção inteira do arquivo de origem. Quando uma seção mistura regras compartilhadas e locais, a linha indica os destinos de ambas.

## GEREST

Origem `CLAUDE.md`.

| Seção original | Destino e tratamento |
|---|---|
| Caixa do SEI – SEINFRA (instruções para o Claude Code) | Comum (contexto institucional e leitores) e perfil GEREST (identidade, Regimento e matéria) |
| Contexto | Comum (contexto institucional e leitores) e perfil GEREST (identidade, Regimento e matéria) |
| Regras invioláveis | Comum, na seção correspondente |
| Roteiro de cada análise | Comum, na seção correspondente |
| Economia de uso (o plano tem limite) | Comum, na seção correspondente |
| Estrutura da pasta | Regra `.claude/regras/estrutura_da_pasta.md`, com chamada no comum |
| Siglas conhecidas | Comum (consulta e cadastro de siglas) e perfil GEREST (tabela e fontes) |
| Competência da GEREST e correções dos servidores | Comum (correções, dever de responder, competência e confiança) e perfil GEREST (art. 23, matéria, normas e atos) |
| Análise incremental e profundidade | Comum (CLAUDE.md), por inteiro: usada em quase toda análise |
| Desenhos, digitalizados e imagens | Comum, na seção correspondente |
| Documento do pedido | Comum, na seção correspondente |
| Classificação (use exatamente um destes valores) | Comum, na seção correspondente |
| Prioridade | Comum, na seção correspondente |
| Processo de fora da GEREST ou com acesso restrito | Comum, na seção correspondente |
| Rede de competências da Prefeitura | Comum, na seção correspondente |
| Processo como um todo e pedidos anteriores | Comum (CLAUDE.md), por inteiro: usada em quase toda análise |
| Situação na GEREST e sugestão de resposta | Comum (CLAUDE.md), por inteiro: usada em quase toda análise |
| Pedidos de projeto, respostas a órgãos judiciais ou de controle vistorias e processos de pessoal | Regra `.claude/regras/pedidos_especificos.md`, com chamada no comum |
| Biblioteca de normas e procedimento interno | Regra `.claude/regras/biblioteca_normas.md`, com chamada no comum |
| Citação de normas por extenso | Comum (CLAUDE.md), por inteiro: usada em quase toda análise |
| Orçamento fora das análises e dos documentos de projeto; o que nunca é fundamento | Regra `.claude/regras/orcamento_e_regras_internas.md` e perfil GEREST (limite de orçamento); comum (vedação de norma interna e chamada) |
| Conferência dos cálculos de drenagem, pavimentação e terraplenagem e conferência técnica de projeto | Comum, na seção correspondente |
| Palavras-chave | Regra `.claude/regras/palavras_chave.md`, com chamada no comum |
| Processos relacionados | Comum, na seção correspondente |
| Redação e revisão de documentos | Comum, na seção correspondente |
| Saída por processo: `<processo>/analise.json` | Comum, na seção correspondente |

## DIRPPO

Origem `unidades/DIRPPO/CLAUDE.md`.

| Seção original | Destino e tratamento |
|---|---|
| Caixa do SEI – SEINFRA/DIRPPO (instruções para o Claude Code) | Comum (contexto institucional e leitores) e perfil DIRPPO (identidade, Regimento e matéria) |
| Contexto | Comum (contexto institucional e leitores) e perfil DIRPPO (identidade, Regimento e matéria) |
| Regras invioláveis | Removida por duplicação no comum (Regras invioláveis). **Promovidos** CNPJ do processo, exemplos de afirmações, preços, códigos de tabela e datas-base |
| Roteiro de cada análise | Removida por duplicação no comum (Roteiro de cada análise); regra `licitacao.md` (diligências e referências); perfil DIRPPO (roteiro e conferências próprios) |
| Economia de uso (o plano tem limite) | Removida por duplicação no comum (Economia de uso e regra estrutura_da_pasta.md); regra `licitacao.md` (acervo, manual do TCU e Projeto Básico); perfil DIRPPO (acervo próprio, quando houver) |
| Estrutura da pasta | Removida por duplicação no comum (Economia de uso e regra estrutura_da_pasta.md); regra `licitacao.md` (acervo, manual do TCU e Projeto Básico); perfil DIRPPO (acervo próprio, quando houver) |
| Siglas conhecidas | perfil DIRPPO (tabela e fontes); linha sobre siglas duplicada no comum |
| Competência da unidade e correções dos servidores | Removida por duplicação no comum (correções, confiança e encaminhamento); perfil DIRPPO (atribuições, atos e artigos das áreas próximas) |
| Análise incremental e profundidade | Removida por duplicação na CLAUDE.md (comum) e no comum |
| Documento do pedido | Removida por duplicação no comum (Documento do pedido); regra `licitacao.md` (**promovido** interessado em diligência de licitação) |
| Classificação (use exatamente um destes valores) | Removida por duplicação no comum (Classificação) |
| Prioridade | Removida por duplicação no comum (Prioridade); comum (**promovidos** sessão, impugnação e julgamento no passo de prazo) |
| Processo de fora da unidade ou com acesso restrito | Removida por duplicação no comum (Processo de fora da unidade ou com acesso restrito) |
| Processo como um todo e diligências anteriores | regra `licitacao.md` (**promovidos** fontes, buscas e exemplo); CLAUDE.md (comum) (**promovida** a explicação da resposta anterior insuficiente e mantida a mecânica geral) |
| Situação na unidade e sugestão de resposta | Na seção "Situação na unidade e sugestão de resposta" do `CLAUDE.md` (situação da passagem); regra `licitacao.md` (**promovidas** resposta à diligência e peças a revisar) |
| Conferências da unidade | perfil DIRPPO |
| Biblioteca de normas e procedimento interno | regra `licitacao.md` (jurisprudência) e perfil GERCON (vigência); regra compartilhada `biblioteca_normas.md` (**promovida** a instrução normativa na hierarquia) |
| Citação de normas por extenso | regra `licitacao.md` (índice e exemplos do acervo de licitações); CLAUDE.md (comum) (formato e transcrição duplicados) |
| Palavras-chave | Regra `licitacao.md` (**promovidos** exemplos) e regra `palavras_chave.md` (critérios gerais duplicados); perfil DIRPPO (despacho consolidado) |
| Processos relacionados | Removida por duplicação no comum (Processos relacionados) |
| Redação e revisão de documentos | perfil DIRPPO (exemplos, modelos e instruções próprias); comum (regras gerais duplicadas) |
| Saída por processo: `<processo>/analise.json` | Comum (campos e tipos compartilhados, inclusive exemplos gerais); perfil DIRPPO (campo unidade) |

## GERAAM

Origem `unidades/GERAAM/CLAUDE.md`.

| Seção original | Destino e tratamento |
|---|---|
| Caixa do SEI – SEINFRA/GERAAM (instruções para o Claude Code) | Comum (contexto institucional e leitores) e perfil GERAAM (identidade, Regimento e matéria) |
| Contexto | Comum (contexto institucional e leitores) e perfil GERAAM (identidade, Regimento e matéria) |
| Regras invioláveis | Removida por duplicação no comum (Regras invioláveis). **Promovidos** CNPJ do processo, exemplos de afirmações, preços, códigos de tabela e datas-base |
| Roteiro de cada análise | Removida por duplicação no comum (Roteiro de cada análise); regra `licitacao.md` (diligências e referências); perfil GERAAM (roteiro e conferências próprios) |
| Economia de uso (o plano tem limite) | Removida por duplicação no comum (Economia de uso e regra estrutura_da_pasta.md); regra `licitacao.md` (acervo, manual do TCU e Projeto Básico); perfil GERAAM (acervo próprio, quando houver) |
| Estrutura da pasta | Removida por duplicação no comum (Economia de uso e regra estrutura_da_pasta.md); regra `licitacao.md` (acervo, manual do TCU e Projeto Básico); perfil GERAAM (acervo próprio, quando houver) |
| Siglas conhecidas | perfil GERAAM (tabela e fontes); linha sobre siglas duplicada no comum |
| Competência da unidade e correções dos servidores | Removida por duplicação no comum (correções, confiança e encaminhamento); perfil GERAAM (atribuições, atos e artigos das áreas próximas) |
| Análise incremental e profundidade | Removida por duplicação na CLAUDE.md (comum) e no comum |
| Documento do pedido | Removida por duplicação no comum (Documento do pedido); regra `licitacao.md` (**promovido** interessado em diligência de licitação) |
| Classificação (use exatamente um destes valores) | Perfil GERAAM (nove classes operacionais do cadastro, incluindo medição, apostilamento, cadastro e desapropriação) |
| Prioridade | Removida por duplicação no comum (Prioridade); comum (**promovidos** sessão, impugnação e julgamento no passo de prazo) |
| Processo de fora da unidade ou com acesso restrito | Removida por duplicação no comum (Processo de fora da unidade ou com acesso restrito) |
| Processo como um todo e diligências anteriores | regra `licitacao.md` (**promovidos** fontes, buscas e exemplo); CLAUDE.md (comum) (**promovida** a explicação da resposta anterior insuficiente e mantida a mecânica geral) |
| Situação na unidade e sugestão de resposta | Na seção "Situação na unidade e sugestão de resposta" do `CLAUDE.md` (situação da passagem); regra `licitacao.md` (**promovidas** resposta à diligência e peças a revisar) |
| Conferências da unidade | perfil GERAAM |
| Biblioteca de normas e procedimento interno | regra `licitacao.md` (jurisprudência) e perfil GERCON (vigência); regra compartilhada `biblioteca_normas.md` (**promovida** a instrução normativa na hierarquia) |
| Citação de normas por extenso | regra `licitacao.md` (índice e exemplos do acervo de licitações); CLAUDE.md (comum) (formato e transcrição duplicados) |
| Palavras-chave | Regra `licitacao.md` (**promovidos** exemplos) e regra `palavras_chave.md` (critérios gerais duplicados) |
| Processos relacionados | Removida por duplicação no comum (Processos relacionados) |
| Redação e revisão de documentos | perfil GERAAM (exemplos, modelos e instruções próprias); comum (regras gerais duplicadas) |
| Saída por processo: `<processo>/analise.json` | Comum (campos e tipos compartilhados, inclusive exemplos gerais); perfil GERAAM (campo unidade) |

## GERCON

Origem `unidades/GERCON/CLAUDE.md`.

| Seção original | Destino e tratamento |
|---|---|
| Caixa do SEI – SEINFRA/GERCON (instruções para o Claude Code) | Comum (contexto institucional e leitores) e perfil GERCON (identidade, Regimento e matéria) |
| Contexto | Comum (contexto institucional e leitores) e perfil GERCON (identidade, Regimento e matéria) |
| Regras invioláveis | Removida por duplicação no comum (Regras invioláveis). **Promovidos** CNPJ do processo, exemplos de afirmações, preços, códigos de tabela e datas-base |
| Roteiro de cada análise | Removida por duplicação no comum (Roteiro de cada análise); regra `licitacao.md` (diligências e referências); perfil GERCON (roteiro e conferências próprios) |
| Economia de uso (o plano tem limite) | Removida por duplicação no comum (Economia de uso e regra estrutura_da_pasta.md); regra `licitacao.md` (acervo, manual do TCU e Projeto Básico); perfil GERCON (acervo próprio, quando houver) |
| Estrutura da pasta | Removida por duplicação no comum (Economia de uso e regra estrutura_da_pasta.md); regra `licitacao.md` (acervo, manual do TCU e Projeto Básico); perfil GERCON (acervo próprio, quando houver) |
| Siglas conhecidas | perfil GERCON (tabela e fontes); linha sobre siglas duplicada no comum |
| Competência da unidade e correções dos servidores | Removida por duplicação no comum (correções, confiança e encaminhamento); perfil GERCON (atribuições, atos e artigos das áreas próximas) |
| Análise incremental e profundidade | Removida por duplicação na CLAUDE.md (comum) e no comum. Perfil GERCON (fila automática de aprofundamento de orçamento e peças de instrução) |
| Documento do pedido | Removida por duplicação no comum (Documento do pedido); regra `licitacao.md` (**promovido** interessado em diligência de licitação) |
| Classificação (use exatamente um destes valores) | perfil GERCON (classes operacionais e pistas) |
| Prioridade | Removida por duplicação no comum (Prioridade); comum (**promovidos** sessão, impugnação e julgamento no passo de prazo) |
| Processo de fora da unidade ou com acesso restrito | Removida por duplicação no comum (Processo de fora da unidade ou com acesso restrito) |
| Processo como um todo e diligências anteriores | regra `licitacao.md` (**promovidos** fontes, buscas e exemplo); CLAUDE.md (comum) (**promovida** a explicação da resposta anterior insuficiente e mantida a mecânica geral) |
| Situação na unidade e sugestão de resposta | Na seção "Situação na unidade e sugestão de resposta" do `CLAUDE.md` (situação da passagem); regra `licitacao.md` (**promovidas** resposta à diligência e peças a revisar) |
| Conferências da GERCON | Roteiro `.claude/roteiros/gercon_conferencias.md`, indicado pelo perfil GERCON |
| Orçamento a partir de projeto (📐) | Roteiro `.claude/roteiros/gercon_conferencias.md`, indicado pelo perfil GERCON |
| Pré-parecer de licitação e banco de exigências | Roteiro `.claude/roteiros/gercon_conferencias.md`, indicado pelo perfil GERCON |
| Biblioteca de normas e procedimento interno | regra `licitacao.md` (jurisprudência) e perfil GERCON (vigência); regra compartilhada `biblioteca_normas.md` (**promovida** a instrução normativa na hierarquia) |
| Citação de normas por extenso | regra `licitacao.md` (índice e exemplos do acervo de licitações); CLAUDE.md (comum) (formato e transcrição duplicados) |
| Palavras-chave | Regra `licitacao.md` (**promovidos** exemplos) e regra `palavras_chave.md` (critérios gerais duplicados) |
| Processos relacionados | Removida por duplicação no comum (Processos relacionados) |
| Redação e revisão de documentos | perfil GERCON (exemplos, modelos e instruções próprias); comum (regras gerais duplicadas) |
| Saída por processo: `<processo>/analise.json` | Comum (campos e tipos compartilhados, inclusive exemplos gerais); perfil GERCON (campo unidade e demanda); roteiro `gercon_conferencias.md` (fase_licitacao e exigencias_novas) |

A ordem de prioridade permanece judicial/controle, cobrança, prazo e tipo. As três unidades já tratavam sessão de licitação marcada, prazo de esclarecimento/impugnação e julgamento como prioridade alta. A instrução está no passo de prazo do comum, quando o processo trata dessas matérias. Diligência como documento do pedido e a identificação de resposta anterior insuficiente valem para todas as unidades e passam ao material comum.

O exemplo de saída de cada manual de unidade repetia o modelo comum. Os campos e tipos permanecem no modelo compartilhado, com os campos adicionais documentados nos perfis. Em DIRPPO e GERAAM, a referência aos achados das “Conferências da GERCON” era um texto copiado. O passo 8 agora aponta para as conferências do perfil ativo.
