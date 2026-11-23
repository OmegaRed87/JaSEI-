ACHADOS: 4

# Já SEI! · 16ª revisão · 2026-11-23.12 (`7dd4409`)

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — Na conferência avulsa, o robô restringe a gravação à saída pedida, mas a regra convocada pelo comando exige também o registro em Markdown. | `.claude/commands/conferir-calculos.md:9,11,13`, `.claude/regras/pranchas.md:9`, `CLAUDE.md:16`, `jasei/analise.py:562–567,651–654` | O comando manda «registre a conferência conforme `.claude/regras/pranchas.md`» e «grave a cobertura em "pranchas" de `calculos_entrada.json`». A regra manda «acrescente a linha dela em `pranchas_conferidas.md`, na pasta do processo». O robô anexa «só leia os arquivos e grave o arquivo pedido» e o manual diz «Grave só o que o comando pede». Para um processo com pranchas, o prompt exige o registro imediato em outro arquivo sem identificá-lo como saída autorizada. A montagem confirmou a mesma instrução nos quatro perfis. [Reprodução](reproducoes_2026-11-23_k/instrucoes.py) | Identificar explicitamente `calculos_entrada.json` e `pranchas_conferidas.md` como saídas autorizadas da avulsa, se o registro imediato se aplica a ela. Se a avulsa deve usar apenas o JSON, declarar essa exceção no item 3 da regra de pranchas. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — Consultar a conferência guardada repõe pendências que a rápida já marcou como atendidas. A correção da 15ª rodada cobre o término da rápida. | `jasei/analise.py:1005–1009,1098–1115,1162–1168,1208–1218`, `.claude/commands/atualizar-analise.md:5` | Entrada de pavimento sintética com CBR de 1,5% gera duas pendências. A rápida registra a resposta da unidade e entrega zero pendências, sem regravar a entrada. Abrir a conferência guardada, sem nova extração, recoloca as duas no `analise.json`. Esperado manter zero ao visualizar o resultado guardado. [Reprodução](reproducoes_2026-11-23_k/programacao.py) | Entregar a conferência guardada sem republicar a análise. Vincular a mesclagem de pendências à publicação de uma extração pertinente e preservar a situação revista pela rápida. |
| Alta | B2 — A minuciosa pode devolver erro e deixar seu rascunho no lugar do pedido vigente. | `jasei/analise.py:980–987`, `jasei/rotinas.py:339–370,447,470–472` | Com uma completa válida, a tentativa minuciosa regrava a análise mantendo `profundidade: "completa"`, deixa `pedido` vazio, grava insumos novos e termina com código −9. Há um só escritor no ensaio. O executor devolve falha, mas ficam o pedido vazio e os insumos novos. Esperado restaurar ambos. A proteção de publicação concorrente usa apenas a etiqueta de profundidade para preservar a gravação. [Reprodução](reproducoes_2026-11-23_k/programacao.py) | Distinguir a gravação da tentativa de uma publicação concorrente válida. A gravação isolada por tentativa permite descartar os dois arquivos ao rejeitar a saída e preservar o resultado de outro trabalhador. |
| Média | B3 — O resumo da avulsa conta o intervalo de páginas de texto como uma prancha conferida. | `.claude/regras/pranchas.md:11–15`, `sei_relatorio_conferencia.py:162–179`, `jasei/analise.py:1146–1154,1177–1203` | PDF sintético com memorial nas páginas 1–8, planta legível na página 9 e perfil ilegível na página 10. A validação aceita a cobertura prevista na regra, e o resumo entregue diz «2 de 3 folhas conferidas». O projeto tem duas pranchas, com uma conferida. O total de páginas do PDF é dez. O resumo conta três linhas JSON, incluindo a linha de texto. [Reprodução](reproducoes_2026-11-23_k/programacao.py) | Identificar as linhas de texto no registro estruturado e excluí-las do total de pranchas da mensagem, preservando-as na validação por página. Manter o motivo de indisponibilidade do perfil. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito técnico atingiu os critérios de evidência desta rodada. | — | — | — |

## Sugestões não obrigatórias

- Uma regressão que exercite a sequência rápida → consulta guardada pode verificar o estado final entregue ao servidor. O teste atual termina logo após a rápida.

## Suspeitas não confirmadas

- O validador da avulsa agrega registros por desenho e interpreta numeração do carimbo e páginas do PDF. Nesta rodada, a lacuna comprovada em PDF misto foi no total entregue. A conferência em memória das entradas reais de caixa não encontrou linhas de intervalo escritas como `págs.`.
- A conversão local dos três `.xls` reais da pasta `modelos/gercon/orcamento/` terminou com `RuntimeError` do conversor. A leitura de células desses arquivos ficou sem verificação nesta execução. Nenhuma correção de leitura de planilha, CAD ou BDI é proposta nos achados.

## O que conferiu

- **Histórico e versão.** Usei o clone existente em `./repo`, cujo HEAD é `7dd4409`, conforme a atualização da 16ª rodada. Consultei as revisões e entregas indicadas, inclusive as seções de revisão do Claude. O projeto permaneceu sem alterações rastreadas.
- **A.** Cruzei manual, perfil e comandos para DIRPPO, GERAAM, GERCON e GEREST. Revisei os limites de escopo da competência, os nomes de campos utilizados, as regras de profundidade, a barreira contra ordens vindas de documentos e a geração das regras `deny` de edição. Os exemplos de redação ausentes do clone estavam presentes no projeto instalado, verificados por existência.
- **Entrega da 15ª rodada.** Os cinco testes do arquivo de regressão passaram. O manual explicita a exceção de `/analisar <número>`. A minuciosa com rótulo correto exige `pedido` textual preenchido. A rápida só mescla cálculos na sua própria execução se a entrada foi regravada. A avulsa usa `pranchas_faltando(..., conferir_fonte=True)` tanto para aceitar a extração como para reutilizá-la. O Pergunte inclui o custo previsto de `pergunta` na admissão. B1 e B2 deste relatório mostram caminhos que escapam às regressões da entrega.
- **B.** Examinei os caminhos de cota diurna e noturna, pausa, previsão, fila e propagação de unidade, além de publicação e restauração dos resultados, saneamento do dossiê, elegibilidade de limpeza, fluxo de dados do painel e portal. As reproduções chamaram os pontos de entrada da análise em disco temporário, com processo do Claude e envios simulados.
- **Suíte completa.** Em HOME temporário, a suíte executou 1.563 testes em 226,714 s, com 1.504 aprovados, 16 pulados, 42 erros e uma falha. Comparei os 43 resultados por nome e tipo com a entrega anterior no sandbox. Todos coincidiram, incluindo a falha de recálculo XLSX e o erro conhecido de `test_termo_nome_arvore`. O recorte de regressões das revisões de 23/11 e módulos técnicos teve 396 testes, 388 aprovados e oito pulados.
- **C.** Executei a conferência atual em memória nas 179 entradas reais localizadas nas caixas consultadas, com 4.039 trechos de rede e zero falhas de seção. Nenhum dado pessoal ou identificador real foi levado às reproduções. Cruzei as contas e testes de drenagem, pavimento, tubos, desenhos, manutenção, montagem, tabelas e composições. Os controles independentes coincidiram com Manning em PEAD DN 600 a 1% com n = 0,010 (0,798215 m³/s), sarjeta triangular (408,571 L/s), semi-distância (210 m³), H20 próximo a 25 cm e preço unitário com BDI (R$ 154,93). [Controles](reproducoes_2026-11-23_k/controles.py)
- **Planilhas.** A leitura atual dos 27 arquivos reais de BDI reconhecidos pelo catálogo encontrou 33 quadros e zero alertas. Para a data-base de novembro de 2026, foram selecionadas as edições civil de julho e infra de abril. Nos `.xls` reais, a tentativa de conversão foi feita com perfil e saída do LibreOffice em diretório temporário.

### Reproduções

A partir do diretório do relatório, use um HOME temporário com `sei_coleta` apontando para `./repo` e `.config/sei_coleta/telegram.json` contendo apenas o token falso do teste. Execute cada script com `PYTHONPATH=./repo` e `/home/gustavo/sei-venv/bin/python`. Os scripts de A e B verificam as condições observadas nesta versão. O script de controles verifica a igualdade com as contas independentes.
