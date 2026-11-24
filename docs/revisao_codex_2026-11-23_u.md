ACHADOS: 2

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | **A1 — A análise rápida após produzir um despacho de correções recebe dois formatos incompatíveis para o histórico dos pedidos.** | `CLAUDE.md:124–126,191`, `.claude/commands/atualizar-analise.md:1,5`, `jasei/sei_chrome.py:418–429` | O cartão oferecido depois de produzir o documento chama `atualizar-analise.md` e publica a análise atualizada. O comando manda seguir o CLAUDE.md e, para o novo despacho de correções, diz “registre-os em `atendimento_anteriores` com "situacao": "aguardando reapresentação"”. O manual especifica `"situacao": "atendido \| em parte \| não atendido \| não verificável"` e manda manter “não atendido” e “em parte” como reiteração em pendências. Num despacho com uma nova exigência e sem reapresentação, a mesma lista recebe uma decisão conflitante. Seguir o esquema comum elimina a distinção entre um pedido recém-feito e um pedido cuja resposta já foi conferida. A instrução compilada contém a ordem nas quatro unidades. [Simulação de contexto](reproducoes_2026-11-23_u/contexto_atualizacao.py) | Definir no manual e no comando o mesmo estado para uma exigência já expedida à espera de reapresentação, com a origem e a transição após receber novos documentos. Explicitar que a atualização conserva os resultados de verificações anteriores que continuam válidos. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | **B1 — O cartão do orçamento perde os preços de insumos SINAPI com código validado.** | `.claude/commands/orcar-projeto.md:7,18–20`, `sei_montagem.py:2212–2223`, `sei_orcamento.py:674–686`, `jasei/unidades/gercon.py:633–646,669–675,798–805` | O comando exemplifica `"tabela": "SINAPI"`. Com esse rótulo e código sintético 42 presente somente em `insumo`, a validação diz “código conferido em SINAPI 2026-09” e encontra R$ 12,34 no onerado e R$ 11,11 no desonerado. A busca que alimenta o cartão procura somente composição, devolve dois preços nulos e a linha perde os dois valores. Esperado: exibir os dois preços oficiais da data-base. Com o índice real de setembro/2026 o código 45333 também perde os dois preços de R$ 178,46. [Reprodução](reproducoes_2026-11-23_u/b1_sinapi_insumo.py) | Preservar a categoria e a fonte identificadas ao validar a sugestão e usá-las na consulta por regime. Para SINAPI, encaminhar o insumo como `SINAPI INS.` no caminho de sugestões. Em caso de código ambíguo, exigir a categoria antes de mostrar preço. O efeito verificado no índice real é acrescentar os preços à linha sugerida. A mudança proposta fica no cartão e em seu JSON, sem alterar células dos três modelos XLS ou a leitura e os valores do BDI. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito técnico confirmado pelos controles executados. | — | — | — |

## Robustez (não reabre o ciclo)

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | Uma tentativa interrompida pode publicar sugestões provisórias do orçamento. | `jasei/unidades/gercon.py:633–646,903–920` | Simulei uma execução que grava um item provisório de quantidade 9 e termina com código 1. O chamador lê e grava o JSON como saída validada e retorna o item para o cartão. Esperado: zero sugestões publicadas daquela tentativa. A ocorrência depende de interrupção após a gravação da saída. [Reprodução](reproducoes_2026-11-23_u/robustez_sugestoes_interrompidas.py) | Publicar sugestões somente após sucesso e confirmação de saída nova e válida. Usar arquivo de tentativa ou a proteção já usada pelo pré-parecer para evitar recuperar saída parcial em retentativas. |

## Sugestões não obrigatórias

- Incluir as instruções compostas da atualização rápida em uma regressão de esquema. O comando é compilado a partir de um arquivo separado do manual que define a saída.

## Suspeitas não confirmadas

- Quatro referências a exemplos da redação não estão no Git, mas os quatro arquivos existem nos caminhos indicados no projeto publicado. A cópia de teste não reproduz a biblioteca local de exemplos.
- A checagem dos modelos XLS confirmou três arquivos binários OLE. A tentativa de conversão pelo LibreOffice no sandbox não produziu XLSX. Ficou sem verificação a comparação célula por célula dos três modelos. B1 foi exercitado no caminho posterior à montagem, com o índice de preços real.
- A política efetiva de permissões da CLI e a entrega de mensagens em produção ficaram sem teste ao vivo. A leitura de configurações geradas e a simulação de contexto conferiram os bloqueios declarados.

## O que conferiu

- **Versão e histórico.** Cópia local existente e árvore publicada em `1d69a8c`, versão `2026-11-23.22`. Cruzei os resultados com os relatórios e entregas de 22 e 23/11, inclusive as seções de revisão. O checkout auditado ficou limpo.
- **Instruções.** Conferi o manual, os quatro perfis, o perfil-modelo, regras, roteiros e comandos. A varredura de 40 arquivos verificou 126 referências literais de regras, roteiros, comandos e arquivos de texto em normas e modelos. Cruzei a competência e os modelos de empreendimento da GEREST, a distribuição por item na DIRPPO, a medição e a classificação da GERAAM e a triagem, a instrução de contratação e o orçamento da GERCON. Conferi o campo `alertas`, a barreira comum para conteúdo de documentos, o perfil anexado e os `deny` de edição gerados para cada unidade. O campo `alertas` de análise permanece gravado para uso futuro, conforme a decisão registrada.
- **Correções da rodada 25.** Os três testes focados passaram. A prévia DWG já disponível conta na cobertura e fornece valores quando é a única fonte, no manual, na regra de desenhos e no comando da avulsa. A regra de pranchas remete à exceção e a falta da prévia tem registro definido. A troca de decisão invalida o identificador de conclusão em `pt:`, com validação sob a trava e emissão da escolha vigente. O teste usa 49 bytes com índice de dois dígitos, abaixo dos 64 bytes. A correção manual e “Vale como regra” passam pela mesma trava global de leitura, atualização e troca atômica de `aprendizados.md`.
- **Programação e operação.** Conferi a escolha dos tetos de 70% e 90%, a comparação com uso observado e previsto, o bloqueio semanal e a nova verificação na fila do Pergunte. Examinei transporte do contexto da unidade, publicação de JSON, saneamento do dossiê, retenção de PDF e anexos compartilhados na manutenção e os controles de sessão do painel e portal. Os testes de HTTP com sockets locais dependem do ambiente.
- **Controles independentes.** Manning no DN 400 a 1% deu 208,257 L/s. A semi-distância deu 122,5 m³. A integração numérica da carga de terra para DN 600 e recobrimento de 1,25 m deu 25,8539 kN/m. A descarga de um orifício de 300 mm com 1,85 m de carga deu 0,2640 m³/s. Sem o dado do orifício e sem vazão declarada, a descarga ficou nula no JSON e o volume inconclusivo. O caso de sarjeta deu 394,507 L/s. [Controles](reproducoes_2026-11-23_u/controles_tecnicos.py)
- **Acervo e orçamento.** Rodei a conferência em memória sobre 201 arquivos reais de entrada, com zero falhas de seção e três alertas de vazão de cabeceira sem base. Não foi proposta mudança nos cálculos dessa amostra. Nas tabelas reais de BDI, os 27 XLSX das edições reconhecidas retornaram 33 quadros e zero alertas. A suíte também cobriu DXF, DWG, desenho, tubos, montagem, composições e tabelas com entradas de teste. [Conferência do acervo](reproducoes_2026-11-23_u/conferencia_acervo.py)
- **Suíte completa.** A primeira execução terminou com código 137. A repetição detalhada com HOME temporário e configuração fictícia completou 1.605 testes em 225 s. Passaram 1.546, houve 16 ignorados, 42 erros e uma falha. Os 43 nomes de testes coincidem com os da entrega da rodada 25. São os erros de socket, de planilhas que dependem de conversão, o teste `test_termo_nome_arvore` e a falha de recálculo de XLSX.
- **Reproduções.** A partir da pasta do relatório, use `PYTHONPATH=./repo`, o Python indicado no pedido e um HOME temporário com o vínculo `sei_coleta` para o checkout e a configuração fictícia. As reproduções de programação simulam a execução do Claude e conferem a saída persistida ou apresentada ao servidor.
