ACHADOS: 6

Já SEI! — sexta rodada. Versão `2026-11-22.7`, `main`, commit `75822e893d3246f2a21e99d941dbd00e21171ece` (“fix: 8 achados da 5ª revisão de 22/11”). A revisão usou o clone do commit. A diferença local preexistente em `.claude/settings.json` apenas muda a posição de uma regra deny do perfil.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | A1 — A minuciosa recebe ordem de leitura integral e de leitura incremental na mesma coleta. | `.claude/commands/analisar-minucioso.md:5,15`, `CLAUDE.md:28–29`, `.claude/regras/incremental.md:2`, `sei_caixa.py:2350–2365` | O comando diz “Leia o `para_analise.txt` inteiro e TODOS os documentos lidos (não só os do pedido), em ordem” e “Se houver analise_anterior.json ou analise.json, parta deles e aprofunde”. O comum manda “com `analise_anterior.json`, análise incremental”, cuja regra diz “NÃO refaça tudo: parta dela e leia só os andamentos e documentos novos (e os que antes não abriam), mais os trechos necessários”. Com análise anterior e novidades, o próprio arquivo gerado diz “Complemente-a: releia só o que está abaixo e o que for necessário para atualizar os campos afetados.” A combinação comum + perfil + comando reproduz o conflito nas quatro unidades, inclusive quando a anterior é completa e não declara leitura faltante. | Explicitar que a minuciosa deve cumprir a cobertura integral mesmo em coleta incremental, e dizer que partes da análise anterior podem ser reaproveitadas como contexto. Rotular o bloco gerado como instrução aplicável à atualização incremental. |
| Média | A2 — Os limites de imagens impedem a leitura integral de digitalizados na minuciosa sem projeto. | `.claude/commands/analisar-minucioso.md:6`, `.claude/regras/desenhos_e_imagens.md:3–4` | O comando manda “abra as imagens de até 6 documentos que importem para o pedido”. A regra diz “Na minuciosa sem projeto, até 20 imagens, escolhendo as de que a conferência depende” e na linha seguinte “na análise minuciosa, leia TODAS as páginas”. Um processo sem projeto com um laudo de 21 páginas digitalizadas, todas com imagem, exige 21 aberturas e permite 20. Com sete documentos digitalizados de uma página, o comando permite seis, embora a regra peça todas as páginas. | Definir a cobertura dos digitalizados na minuciosa e remover os tetos que a impedem. Se houver orçamento operacional, definir como registrar e retomar uma análise parcial. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — A minuciosa automática aceita cobertura declaradamente incompleta como conclusão. | `jasei/rotinas.py:279–298,616–627,704–717`, `jasei/analise.py:939–947` | Subprocesso simulado, saída 0 e JSON novo com `profundidade: minuciosa`, confiança indicando 15 de 93 documentos e uma prancha `não verificada`. O caminho de fundo retorna `ok` e o da rotina retorna `(True, "")`. Ambos chamam a finalização. Uma análise com essa etiqueta normalmente sai da fila automática. Esperado registrar a cobertura parcial quando ainda há material disponível para leitura, com possibilidade de continuação. [Reprodução](./reproducoes/programacao.py) | Exigir cobertura estruturada dos documentos e pranchas e distinguir indisponibilidade justificada de trabalho pendente. Validar antes de carimbar a conclusão, contabilizar sucesso e retirar o processo da fila. |
| Alta | B2 — A saída textual da minuciosa noturna ainda entra no dossiê pelo caminho comum de execução. | `jasei/rotinas.py:704–713,1429–1470,1497–1501,1614`, `jasei/analise.py:860–888,942–948` | A minuciosa da rotina usa a execução comum, que imprime `texto` sem prefixo de profunda, e pode gravar um trecho de erro no evento de tipo `rotina`. O teste passa uma resposta sintética pelo executor real com subprocesso simulado e pela limpeza real do journal. O marcador permanece na linha que o exportador grava em `journal_72h.txt`. O controle histórico com prefixo `[profunda fundo]` remove o marcador. Esperado preservar só metadados operacionais dessa execução. [Reprodução](./reproducoes/programacao.py) | Aplicar o registro estruturado a todos os caminhos de minuciosa, suprimir texto livre da rotina e tratar seus eventos históricos. Para linhas antigas sem marcador inequívoco, usar uma projeção de campos operacionais conhecidos no dossiê. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | C1 — Sem cotas de terreno nas duas pontas, o recobrimento deixa de ser verificado sem diagnóstico. | `sei_calculos.py:441–450,515–520,682–696` | Trecho sob via, DN 600, 40 m, fundos 100 e 99 m, cotas de terreno omitidas. A coluna de recobrimento fica vazia e nenhum apontamento identifica a falta. A hidráulica tem os dados mínimos para prosseguir. Ao informar terreno 101 m em montante, a proteção conhecida é 1,00 − 0,60 − 0,06 = 0,34 m e o código emite VERIFICAR, com aviso sobre jusante. Esperado aviso de recobrimento não verificado também quando faltam as duas cotas de terreno. [Reprodução](./reproducoes/tecnica.py) | Verificar a disponibilidade de dados de recobrimento antes do ramo que exige uma ponta conhecida. Manter separadas a cobertura hidráulica, a verificação parcial e a verificação completa. |
| Média | C2 — A sarjeta aceita capacidade negativa de captação e aumenta a vazão de escape. | `sei_calculos.py:782–809` | Para a sarjeta de 8 ha, 2% de declividade e duas bocas de lobo, a vazão é 1.388,1 L/s. Com `cap_bl_ls: -60`, a tabela aceita −60 L/s e o escape calculado é 1.508,1 L/s, acima da própria afluência. Uma captação física sem aporte externo obedece a 0 ≤ escape ≤ afluência. Esperado sinalizar capacidade inválida e deixar o escape por captação sem verificação. [Reprodução](./reproducoes/tecnica.py) | Validar capacidade não negativa e finita, e quantidade inteira não negativa, antes de calcular o escape. Preservar a conversão de m³/s para L/s. |

## Sugestões não obrigatórias

- Expor no resumo operacional a quantidade de documentos lidos por inteiro e a de pranchas conferidas, com contagens próprias para material indisponível e material pendente.

## Suspeitas não confirmadas

- O fluxo automático configura `--max-budget-usd 7.0` e o timeout de minuciosa é de 40 minutos. Não há `--max-turns` nessa montagem. `--disable-slash-commands` é usado com o conteúdo do comando passado diretamente em `-p`. Não há evidência de que orçamento, tempo ou flags tenham interrompido a execução observada às 04:04. Para atribuir a causa, seriam necessários código de saída, consumo e indicação de interrupção daquela chamada. Nenhum dado daquele processo foi aberto.
- O teto de 70%/90% é aplicado sobre leituras com até 30 minutos. Não medi a diferença entre a leitura disponível e o consumo efetivo ao longo de chamadas concorrentes ou entre duas leituras.

## O que conferiu

- Li as revisões e entregas de 22/11, incluindo as seções “Revisão”. Cruzei o comum, o modelo de perfil, os perfis de GEREST, GERCON, GERAAM e DIRPPO, as regras e os roteiros com os comandos enviados pelo robô. Conferi referências literais por existência, a barreira contra ordens em documentos, o campo `alertas` e os deny de leitura/gravação do artefato versionado e da geração de regras por unidade. A conferência de permissões foi estática.
- Na coleta de documentos, a lista contém todos os documentos, mas a seleção do corpo pode limitar-se a dez, com inclusões suplementares. Cada corpo é cortado a 20.000 caracteres e recebe referência ao restante. O inventário gerado ainda diz “abrir o arquivo indicado se precisar” (`sei_caixa.py:2392`). As regras de leitura integral exigem abrir o que não estiver inteiro no resumo. O corte torna insuficiente ler só o agregado. Não há evidência de que o inventário omitisse documentos do processo observado.
- Em programação, conferi a ordem de checagem da pausa e do bloqueio, a escolha do teto por período, a troca de unidade no consumo da fila do Pergunte, a propagação de chat e unidade por thread, o selo da minuciosa, os destinos da exportação e a seleção da limpeza. Os testes de painel e portal que dependem de rede local estão sujeitos aos limites do sandbox.
- Como controle de cálculo independente, canal retangular com base 2 m e lâmina 0,50 m tem área 1 m² e raio hidráulico 1/3 m. Para n = 0,02 e declividade 1%, Manning dá 2,4037 m³/s e a rotina devolve a lâmina de 0,50 m. Usei também as regressões do clone de CAD, desenho, tubos, orçamento e manutenção.
- Nenhum achado altera leitura de orçamento em planilha, DWG/DXF ou BDI. Como controle complementar, o leitor atual de BDI leu 25 arquivos de civil (29 quadros) e dois de infra (quatro quadros) das tabelas reais, sem avisos. Localizei os três modelos XLS da instalação, que não estão no clone. O Python do venv não tem `xlrd`.

### Oito correções da quinta rodada

| Correção | Resultado |
|---|---|
| A1 — pranchas na completa | O comando de extração agora distingue coleta limitada e conferência integral. A completa manda registrar as folhas abertas e deixa explícito o exame integral pendente. O contrato anterior foi corrigido. |
| B1 — bloqueio na sequência | Pausa semanal e bloqueio até o reinício produziram `reservada` sem chamar o subprocesso. A trava de janela é chamada na mesma verificação. |
| B2 — fila do Pergunte | A pausa ativada depois do enfileiramento bloqueou o despacho e o aviso saiu no chat do remetente simulado. |
| B3 — dossiê da minuciosa | A saída de fundo e os eventos antigos com prefixo previsto foram saneados nos controles. A rotina noturna ainda tem o caminho independente de B2 desta rodada. |
| C1 — recobrimento parcial | Passaram a ponta conhecida a montante, a conhecida a jusante sob via e a conhecida no lançamento fora da via, com valor 0,34 m e severidades esperadas. A fronteira sem nenhuma ponta conhecida está no C1 desta rodada. |
| C2 — espessura de substituição | 100, `1 m`, `1,00 m`, `100 cm` e `1000 mm` passam no limiar de 1 m. `99 cm` e campo ausente emitem VERIFICAR com CBR inferior a 2%. |
| C3 — capacidade da boca de lobo | 60 L/s e `0,06 m³/s` produzem 60 L/s por boca e escape de 1.268,1 L/s. A fronteira negativa está no C2 desta rodada. |
| C4 — canal inválido | Vazão negativa, talude negativo e altura zero geram ALERTA interno e nenhuma linha hidráulica. O controle positivo confere com Manning. |

As nove regressões da quinta rodada passaram isoladamente.

### Contexto das quatro unidades

A simulação combina `CLAUDE.md`, o perfil anexado por `argumentos_perfil_claude` e o comando em texto. Os exemplos abaixo são sintéticos.

| Unidade | Pedido simulado | Instruções que chegam à análise |
|---|---|---|
| GEREST | Aprovação de galeria com coleta incremental | Perfil de aprovação de projetos, roteiro de empreendimento, leitura integral da minuciosa e reaproveitamento do relatório anterior. O conflito de A1 ocorre antes da conferência das pranchas. |
| GERCON | Orçamento a partir de projeto, com análise anterior | Perfil de orçamento, passo 3g e roteiro de orçamento. A análise completa distingue a extração limitada, enquanto a minuciosa pede a conferência integral. O bloco incremental ainda traz a restrição de A1. |
| GERAAM | Medição com laudo digitalizado e análise anterior | Perfil de medições e atribuição do art. 24. A leitura integral compete com a instrução incremental de A1 e com o teto para imagens de A2. |
| DIRPPO | Consolidação de demanda com manifestação anterior de gerência | Perfil de consolidação item a item e regra de análise herdada de outra unidade. A instrução de aproveitar a leitura anterior soma-se à restrição de A1 quando a coleta contém o bloco incremental. |

### Suíte e arquivos reais

A descoberta completa no venv, no clone, com HOME temporário e Telegram fictício, executou **1.481 testes em 207,585 s**. Foram **1.422 aprovados, 16 pulados, 42 erros e uma falha**. Comparei os 43 nomes com a entrega da quinta rodada e obtive igualdade exata. Os erros abrangem sockets do sandbox, conversão sem arquivo XLSX e índice local de tipos de documento ausente. A falha é a asserção de recálculo de fórmulas sem cache.

A tentativa complementar de converter os três modelos XLS reais com o LibreOffice isolado e saída temporária gerou zero XLSX. A leitura das células desses modelos ficou sem verificação nesta rodada. O controle de BDI real acima executou o leitor do projeto. Os casos de recobrimento e sarjeta reportados recebem JSON de cálculo e as correções propostas atuam depois da extração. Os caminhos dos leitores de planilhas e de CAD não seriam alterados.

O projeto de origem ficou em modo de leitura. As reproduções usam subprocessos simulados e dados sintéticos. Não houve conexão com SEI, Chrome, Telegram ou e-mail.
