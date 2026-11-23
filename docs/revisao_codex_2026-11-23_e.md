ACHADOS: 5

Já SEI! · 10ª rodada · versão `2026-11-23.9` · `main` em `2a1fa95` com as alterações locais da 9ª rodada.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A conferência avulsa pede um registro de cobertura sem dizer em qual saída gravá-lo nem qual formato usar. | `jasei/analise.py:620–623,643–646`, `.claude/commands/conferir-calculos.md:8–12,30–35`, `.claude/regras/pranchas.md:11–12`, `CLAUDE.md:174` | Com `CORTADAS: 123` após a nova tentativa, o pedido avulso recebe “registre em cobertura cada folha indisponível”. O comando diz “Não mexa no `analise.json`” e manda gravar `calculos_entrada.json` “no formato abaixo”. A regra de pranchas diz “Serviço que grava outro arquivo […] grava o mesmo campo ‘pranchas’ nele”. O manual só define `cobertura` no esquema da análise minuciosa. [Reprodução](reproducoes/programacao.py) | No pedido avulso, instruir a registrar cada folha em `calculos_entrada.json.pranchas`, com resultado “não verificada” e a causa. Manter a instrução de `cobertura` na minuciosa. |
| Baixa | O botão de análise de um documento recebe a ordem de gravar alertas de conteúdo, mas o formato específico da saída não indica o campo. | `CLAUDE.md:18,174`, `.claude/commands/analisar-documento.md:1,7–17`, `jasei/documentos.py:196–201` | O manual manda “registre em `alertas`”, e define o campo como parte de `analise.json`. O comando chamado pelo botão manda “Grave `<pasta do processo>/analises_docs/NNN.json` […] neste formato” e enumera `tipo`, `resumo`, `pontos`, `valores`, `prazos`, `relacao_pedido` e `confianca`. Se o único documento analisado contiver uma ordem ao assistente, o comando não dá local para registrar o alerta dentro do formato que ele próprio exige. | Definir `alertas` como campo opcional no JSON do documento e preservar a barreira comum. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | Uma minuciosa interrompida deixa um objeto vazio no lugar da análise vigente. Correção B1 da 9ª rodada incompleta. | `jasei/rotinas.py:310–335,341–350` | Análise anterior completa e válida → trabalhador grava `{}` e é interrompido com código −9 → o resultado é `erro`, mas `analise.json` continua como `{}` × esperados os bytes da análise anterior. A guarda que preserva publicações concorrentes aceita qualquer objeto sem profundidade iniciada por `minuc`, inclusive um objeto vazio. [Reprodução](reproducoes/programacao.py) | Distinguir rascunho vazio de publicação concorrente válida. Manter a revalidação da versão antes de restaurar e os controles para preservação de análises rápida, triagem e completa válidas. |
| Média | O filtro de candidatas ainda inclui o processo do pedido manual durante a releitura. Correção B4 da 9ª rodada incompleta. | `jasei/analise.py:1194–1202,1235–1238,1261–1265,951–957`, `jasei/nucleo.py:692–705`, `jasei/rotinas.py:815–818` | Pedido manual real por `analise_minuciosa`, com releitura e trabalhador simulados → na releitura a tarefa se chama `[GERCON] análise aprofundada de …`, a chave vale `None` e a mesma triagem segue elegível na GERCON × esperada a exclusão desde a ocupação da tarefa. O teste da entrega atribui diretamente o nome `análise de …`, que só é atribuído pelo caminho real depois da releitura. A trava posterior continua a serializar a análise do mesmo processo. [Reprodução](reproducoes/programacao.py) | Registrar explicitamente o par unidade–processo ao ocupar a tarefa manual, junto com os demais dados da tarefa. Limpar o par ao liberar a tarefa. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | Quatro caminhos leem vazões em L/s como m³/s. A conversão da 9ª rodada cobre o bueiro, mas a mesma vazão de projeto continua errada nas demais conferências. | `sei_calculos.py:80–113,921–946,1107–1123,1341–1356,1424–1447`, `.claude/commands/conferir-calculos.md:13,25–27,49–65,84` | A extração manda “Copie os números como estão […] Não arredonde, não converta, não calcule nada”. No reservatório, `150 L/s` → saída de 150 m³/s, `VERIFICAR` e volume com a saída declarada de 0 m³ × 0,15 m³/s, `OK` para a saída e 11.401,9 m³ pela varredura independente de Aron–Kibler. No HUT, `32500 L/s` → comparação com 32.500 m³/s × 32,5 m³/s. Na bacia SAF, `3000 L/s` com Fr ≈ 4,95 → “fora da faixa” × 3 m³/s e `OK` para a faixa. No canal retangular, 2.403,749 L/s → lâmina de 128 m e aviso de transbordamento × lâmina de 0,50 m pela conta independente de Manning. Os avisos de dissipador e canal ficaram na conferência do analista. [Reprodução](reproducoes/tecnica.py) | Usar o mesmo conversor para m³/s nos campos de vazão dessas quatro seções e no bueiro. Preservar o significado de entradas numéricas sem sufixo e aplicar a validação de domínio de cada campo depois da conversão. |

## Sugestões não obrigatórias

- Usar entradas equivalentes em L/s e m³/s nas regressões das seções que usam a mesma vazão de dimensionamento.
- Testar a seleção de candidatas antes da releitura pelo próprio ponto de entrada do pedido manual, como complemento ao teste que atribui a chave indiretamente pela tarefa.

## Suspeitas não confirmadas

- A validação de alterações de renderização no CAD ficou restrita aos desenhos sintéticos da suíte. Não localizei DWG/DXF nos diretórios de modelos, normas e testes do checkout.
- A conferência integrada dos três XLS reais em `/home/gustavo/sei_coleta/modelos/gercon/orcamento/` parou na conversão pelo LibreOffice. Não obtive resultados de itens, grupos ou preços desses arquivos nesta rodada.

## O que conferiu

- Cruzei os achados e as entregas anteriores de 22/11 e 23/11, incluindo os ajustes de revisão, com o diff e os arquivos novos. A análise considerou as decisões registradas sobre minuciosa integral, reaproveitamento excepcional, indisponibilidade com causa, uma continuação e a etiqueta “minuciosa parcial”.
- Simulei o contexto de cada unidade pela leitura de `CLAUDE.md`, perfil, comandos e regras invocadas. Na GEREST conferi projeto, instrução de cálculo e minuta. Na GERCON conferi triagem de orçamento e contratação, caminhos de guias e pré-parecer. Na GERAAM conferi medição e despacho. Na DIRPPO conferi atribuições de coordenação e despacho. Comparei os campos e valores com os caminhos de chamada, incluindo `alertas`, `competencia_gerest` e `documento_gerest`. Conferi a barreira no manual e as regras `deny` de `Edit` construídas para a raiz e para as unidades, por inspeção.
- As 11 regressões focadas da 9ª rodada e do hardlink passaram. Confirmei restauração com arquivo ausente ou raiz não objeto, preservação da publicação concorrente válida, troca de prévia por original com regeneração das vistas e quadrantes e reaproveitamento por hardlink. Verifiquei também leitura velha que continua a bloquear, aviso deduplicado na janela, liberação por fim de janela ou atualização da leitura e passagem da sonda simulada. Os testes de candidatas por par passam com a análise já identificada. Os caminhos anteriores à identificação e do objeto vazio estão na parte B.
- As regressões focadas também confirmaram `--integral` na conferência avulsa, preparo limitado da completa, os três estados de posição sob a via, DN do lançamento, espessuras e SVGs, vazão de bueiro em L/s e captação no patamar mínimo com as bordas conhecidas. A reprodução também confirma `--integral` nas duas chamadas de geração, em torno da tentativa simulada de recuperar a fonte.
- O conjunto complementar de regressões executou 176 testes, com 174 aprovados e 2 pulados. Incluiu multiunidade, cota semanal, instruções por unidade, desenhos, pavimento, tubos ABTC, CAD, BDI, montagem e composições. Usei ainda os casos de Manning, Froude e Aron–Kibler da reprodução técnica para comparar grandezas e estados. Conferi no filtro do código que bueiros, dissipadores, canais e lençol permanecem fora das pendências automáticas.
- Consultei o BDI real por `sei_bdi.bdi_da_unidade`, direcionando a raiz para `/home/gustavo/40_Tabelas Atuais/` em leitura. Infra 2025-12 e 2026-04 e civil 2026-01 e 2026-07 devolveram pares de valores por regime, sem alertas nessas edições. Por exemplo, na edição infra 2026-04 o BDI onerado foi 22,00% para obra e 18,98% reduzido. As correções propostas atuam sobre instruções, estado da análise, seleção de candidatas e vazões. Elas não alteram a leitura de planilhas, arquivos CAD nem quadros de BDI.
- A suíte integral executou 1.529 testes em 298,247 s, com 1.470 aprovados, 16 pulados, 42 erros e 1 falha. A contagem coincide com a entrega da 9ª rodada, incluindo sockets, conversão de planilhas e `test_termo_nome_arvore` por ausência de `estado/_tipos_documento.json` no checkout. A falha foi a regressão conhecida de recálculo do XLSX sem cache, que obteve `None` em vez de 6 no sandbox. A regressão de limpeza com estado ilegível e PDF compartilhado passou no conjunto complementar. As verificações HTTP do painel e portal ficaram limitadas pelas restrições de socket.
- Usei HOME temporário e credencial fictícia. O trabalho no projeto foi de leitura. Nas reproduções os pontos de coleta, de execução externa e de estado operacional foram simulados.

### Como executar as reproduções

Da raiz desta entrega, com o HOME temporário preparado conforme o ambiente da revisão:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=./repo /home/gustavo/sei-venv/bin/python reproducoes/programacao.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=./repo /home/gustavo/sei-venv/bin/python reproducoes/tecnica.py
```
