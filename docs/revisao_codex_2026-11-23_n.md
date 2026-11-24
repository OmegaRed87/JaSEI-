ACHADOS: 4

Revisão 19 do Já SEI!, versão **2026-11-23.15**, commit `1bc47ad`. Usei a cópia local já existente, confirmada nesse commit. O projeto instalado foi consultado em leitura. As reproduções usam arquivos temporários e simulam a execução do Claude e os envios.

## A · Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — Medição e revisão processual recebem a ordem de registrar alertas, mas o comando omite o campo da saída. | `CLAUDE.md:16,19`; `jasei/analise.py:545–549,562,652–659,1362–1368`; `.claude/commands/conferir-medicao.md:15–24`; `.claude/commands/revisar-processo.md:14–29` | O manual manda “registre em `alertas`” e “Grave só o que o comando pede”. O robô acrescenta “registre o fato em "alertas"” e “só leia os arquivos e grave o arquivo pedido”. A medição diz “Grave `<processo>/medicao.json` na pasta da coleta, em linguagem simples:” e o esquema termina em `pendencias`. A revisão manda “Grave `revisao.json` na pasta do processo:” e o esquema termina em `recomendacoes`. [instrucoes.py](reproducoes_2026-11-23_n/instrucoes.py) confirma a lacuna nos dois pedidos gerados e o destino já definido na avulsa. | Acrescentar aos dois comandos `alertas` na raiz do JSON pedido, como lista opcional de textos. |

## B · Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — A revisão de saídas pode retirar da fila um processo cuja revisão não foi concluída. A proteção da rodada 18 cobre o comando manual e ficou fora deste caminho. | `jasei/analise.py:1759–1769,1789–1816`; `jasei/rotinas.py:1184`; `jasei/roteador.py:522` | [revisao_saidas.py](reproducoes_2026-11-23_n/revisao_saidas.py) usa a seleção real da fila. Com código 0 e nenhum JSON, obtém zero verificadas e fila vazia, pois grava `saida_revisada` mesmo sem saída. Com código 1 após gravar um rascunho, obtém uma verificada, o rascunho publicado e fila vazia. Em ambos os casos a saída deveria continuar pendente, com a revisão vigente preservada quando existir. | Usar a trava e `SaidaVigente` também no processamento da fila. Validar a revisão nova após uma execução bem-sucedida e só então gravar `saida_revisada` ou `remessas_revisadas`. Restaurar a saída em falhas, inclusive entre tentativas. |
| Alta | B2 — Refazer a medição ainda pode trocar a conferência vigente por um JSON com apenas o início do resumo. | `jasei/analise.py:1275–1292,1297–1306,1374–1388`; `.claude/commands/conferir-medicao.md:15–22` | [medicao.py](reproducoes_2026-11-23_n/medicao.py) parte de uma conferência publicada com uma divergência. A execução simulada termina com código 0 e grava `{"resumo":"Leitura do boletim iniciada"}`. O painel conclui, a mensagem sai sem o item divergente e o arquivo anterior é substituído. A validação aceita qualquer objeto não vazio. O esperado é preservar a conferência vigente e informar que a saída está incompleta. | Validar os campos e tipos requeridos por cada comando antes de concluir. Para medição, exigir resumo e as listas `itens` e `pendencias`, aceitando listas explicitamente vazias quando cabível. Para revisão, validar o contexto e os itens usados na entrega. |
| Média | B3 — Conformidade de 0% ou cobertura de 0% somem do aviso de saídas com ponto de atenção. | `sei_resumo.py:1332–1339`; `jasei/analise.py:1808–1821` | [revisao_saidas.py](reproducoes_2026-11-23_n/revisao_saidas.py) usa o cálculo real das notas. Um único item `nao_conforme` dá 0% de conformidade e 100% de cobertura. Um único item `nao_verificavel` dá conformidade indisponível e 0% de cobertura. Em ambos, a lista de problemas fica vazia e o aviso deixa de ser enviado. Com os limites atuais, cada revisão deveria gerar um ponto de atenção. | Comparar cada nota numérica com seu limite e testar ausência com `is None`. |

## C · Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito técnico confirmou os critérios desta rodada. | — | — | — |

## Sugestões não obrigatórias

- Incluir no teste de saída vigente os três resultados da fila automática e os dois extremos de nota, 0% e indisponível. O teste da 18ª rodada exercita a publicação manual com o subprocesso simulado.

## Suspeitas não confirmadas

- A conversão dos três modelos XLS em diretórios temporários terminou sem gerar XLSX. A suíte registrou a mesma limitação de LibreOffice da entrega anterior. A conferência ponta a ponta dos três XLS ficou pendente neste ambiente.
- Os bloqueios `deny Edit` foram verificados na configuração e no gerador de regras por unidade. A aplicação pela CLI ficou fora da execução por restrição da revisão.

## O que conferiu

- **Histórico e base.** Consultei as revisões e as entregas de 22/11 e 23/11, inclusive as seções “Revisão (Claude)”. A revisão usa a versão da instrução da rodada 19, `2026-11-23.15`.
- **A · Instruções.** Comparei manual comum, o perfil-modelo, perfis das quatro unidades, regras e roteiros com os comandos do robô. Conferi o contexto de projeto e redação na GEREST, orçamento e redação na GERCON, medição e redação na GERAAM, direção e redação na DIRPPO. Fiz uma busca de referências explícitas a arquivos com caminho entre crases, considerando também o acervo da instalação. Verifiquei a barreira textual e as regras de edição do manual, dos perfis, da coleta e do estado. Confirmei o destino de `alertas` na avulsa.
- **B · Programação.** Conferi os limites de 70% e 90%, o uso de custo previsto na admissão, a propagação da unidade nas threads e a chave da trava. Consultei os caminhos de publicação, a filtragem do dossiê, a limpeza dos caches compartilhados e a cobertura de testes do painel e portal. Na revisão manual com contexto `saida` confirmo que pasta e trava usam apenas o número, a instrução recebe o contexto e o código 1 restaura o arquivo anterior. Os três testes da entrega 18 passaram.
- **C · Técnica.** Reexecutei [192 entradas reais de cálculo](reproducoes_2026-11-23_n/acervo.py), em memória, com 582 OK, 5.073 ALERTA, 231 INTERNO e 3.858 VERIFICAR. Nenhuma seção falhou. Seções, contagens, pendências e cobertura de pranchas ficaram iguais às de `40da73f` nas mesmas 192 entradas. Hm teve 17 OK e 10 VERIFICAR. Nos [controles independentes](reproducoes_2026-11-23_n/controles.py), Manning deu 228,134 L/s, semi-distância 120 m³, orifício 0,132 m³/s, ensaio sem roda 16,636 kN/m e o preço de controle R$ 6.964,85. Para Hm, verifiquei o menor CBR na ausência de valor adotado, a exceção da troca de CBR inferior a 8% e a prioridade do valor explicitamente adotado. O controle CAD de um semicírculo de raio 2 deu área 6,283 e contorno 10,283 nas unidades do desenho. As autoconferências de `sei_calculos.py` e `sei_tubos.py` passaram. A suíte cobriu também perfis e recortes CAD, desenho, montagem, tabelas, composições e BDI.
- **C · Acervo de orçamento.** O [leitor vigente](reproducoes_2026-11-23_n/planilhas.py) reconheceu 29 quadros em 25 arquivos de BDI civil e quatro em dois arquivos de infraestrutura, de 14 edições, sem alertas. As correções sugeridas nesta rodada são de instrução e entrega e não mudam os resultados do cálculo, do CAD, dos XLS ou do BDI.
- **Suíte.** `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, na cópia, com HOME temporário e configuração fictícia. Foram 1.575 testes, 1.516 aprovados, 16 pulados, 42 erros e 1 falha. Os nomes das ocorrências coincidem com a entrega da rodada 18 no sandbox. Os erros envolvem sockets, conversão de planilhas e o teste conhecido `test_termo_nome_arvore`. A falha é o recálculo de fórmulas XLSX sem cache pelo LibreOffice.

Para executar uma reprodução a partir deste diretório, use `HOME="$HOME_TMP" PYTHONPATH=./repo /home/gustavo/sei-venv/bin/python reproducoes/<script>.py` com o HOME temporário e o Telegram fictício descritos na tarefa. O script do acervo também aceita o caminho da raiz e, opcionalmente, uma cópia de `sei_calculos.py` da revisão anterior para comparação em memória.
