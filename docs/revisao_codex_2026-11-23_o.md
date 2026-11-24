ACHADOS: 4

Rodada 20 do Já SEI!, versão **2026-11-23.16**, commit `88510a4`. Usei a cópia local já existente no commit indicado no adendo da rodada. O projeto instalado foi consultado em leitura.

## A · Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — O pré-parecer e a classificação de anexos recebem a ordem de registrar tentativas de dar ordens, mas o formato pedido não define onde registrar o alerta. | `CLAUDE.md:16,19`, `.claude/commands/pre-parecer.md:5,14–27`, `.claude/commands/classificar-anexos.md:6,13–18`, `jasei/analise.py:564,652–655` | O manual diz “Grave só o que o comando pede” e “registre em `alertas`”. O pré-parecer manda “Grave o JSON indicado no argumento (mantenha os campos que já estiverem nele)” e seu esquema termina em `resumo`. A classificação manda “Acrescente no novo.json, sem apagar os outros campos” e enumera `classificacao`, `resumo` e `faltando`, seguidos de “Grave só o novo.json”. Nos dois pedidos o robô acrescenta “só leia os arquivos e grave o arquivo pedido”. Assim, ao ler um ECO na GERCON ou um anexo de um processo novo na GERAAM, o modelo recebe a ordem de registrar a ocorrência e um formato sem destino para ela. [Instruções geradas](reproducoes_2026-11-23_o/instrucoes_alertas.py) | Incluir uma lista opcional de textos `alertas` na raiz de cada JSON, identificando a peça ou o anexo. |

## B · Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — A fila pode marcar duas remessas como revisadas com duas conferências da mesma remessa. | `jasei/analise.py:1325–1327,1798–1801,1812–1833`, `.claude/commands/revisar-processo.md:3,8–12` | Duas remessas mantidas em aberto, para GERCON às 15h e DIRPPO às 14h. A fila seleciona chaves diferentes, mas gera o mesmo pedido nas duas execuções, com apenas número e contexto `saida`. O subprocesso simulado entrega em ambas uma revisão válida da remessa mais recente. Obtido: duas chaves marcadas, fila vazia e revisão referente à GERCON. Esperado: a conferência da GERCON baixar a chave da GERCON, e a remessa à DIRPPO receber um pedido próprio e continuar pendente até ser conferida. [Reprodução](reproducoes_2026-11-23_o/remessas.py) | Passar ao comando a chave, a data e o destino da remessa selecionada. Vincular a saída à chave antes de baixar a fila. O vínculo pode ser próprio das novas revisões de remessas e independente do bloco opcional `tramite`. |
| Alta | B2 — Um pré-parecer interrompido substitui o resultado vigente e pode informar que a instrução está pronta. | `jasei/unidades/gercon.py:375–395` | Pré-parecer vigente aponta ausência da análise de riscos. Na nova tentativa, o subprocesso simulado grava só o primeiro item, com situação `ok`, e retorna código 1. Obtido: “Pré-parecer pronto”, contagem `falta 0` e perda do resultado anterior. A rotina aceita o arquivo recente com `itens` preenchido e usa o código de saída só no ramo que rejeita o arquivo. Esperado: informar a interrupção e conservar o pré-parecer vigente. [Reprodução](reproducoes_2026-11-23_o/pre_parecer.py) | Preparar os insumos da nova chamada em arquivo de trabalho e publicar só após execução bem-sucedida e validação da saída. |
| Média | B3 — A correção da 19ª rodada para medição ainda aceita item vazio e substitui uma conferência útil. | `jasei/analise.py:1287–1292,1309–1315,1335–1341,1403–1411`, `.claude/commands/conferir-medicao.md:18–22` | Com uma divergência publicada, “Conferir de novo” recebe código 0 e `{"resumo":"Leitura do boletim iniciada","itens":[{}],"pendencias":[]}`. Obtido: painel conclui, a mensagem traz uma linha “❓ :”, e a divergência vigente some do arquivo. O valor padrão de `situacao` é uma string vazia que passa no teste de tipo. Esperado: rejeitar o item sem identificação e sem situação, restaurar a medição anterior e informar saída incompleta. [Reprodução](reproducoes_2026-11-23_o/medicao_item.py) | Validar cada item da medição, exigindo identificação não vazia e uma das situações do comando. Continuar aceitando uma lista explicitamente vazia. |

## C · Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito técnico confirmado pelos critérios da rodada. | — | — | — |

## Sugestões não obrigatórias

- Acrescentar aos testes existentes uma medição com item vazio, duas remessas pendentes no mesmo processo e um pré-parecer interrompido após a primeira gravação.

## Suspeitas não confirmadas

- A conversão dos três modelos XLS reais, copiados para diretórios temporários, terminou sem gerar XLSX. A conferência de leitura de ponta a ponta desses três modelos ficou pendente pela limitação de LibreOffice. A leitura do BDI real foi concluída.
- A aplicação dos bloqueios de edição pela CLI fica sem teste de execução. A revisão conferiu as regras na configuração e sua geração no código.

## O que conferiu

- **Histórico e base.** Cruzei as revisões e entregas anteriores de 22 e 23/11, incluindo as seções “Revisão (Claude)”, com as mudanças em `88510a4`. As cinco regressões da entrega 19 passaram. Os esquemas de medição e revisão agora têm `alertas`. Uma revisão inválida mantém a saída na fila e restaura o arquivo anterior. O validador rejeita uma medição que traz apenas resumo, mas ainda aceita o item vazio reproduzido em B3. As notas de 0% de conformidade e 0% de cobertura entram no aviso.
- **A · Contextos.** Cruzei o manual comum, o perfil-modelo, as regras, os roteiros e os comandos. Na GEREST, conferi análise e minuciosa de projeto e redação técnica. Na GERCON, triagem de contratação, orçamento e pré-parecer. Na GERAAM, medição e redação. Na DIRPPO, distribuição por competência e redação. Conferi as referências ao banco de exigências no diretório ativo da GERCON, os campos históricos de competência, os argumentos de `instrucao_de`, a barreira contra ordens em documentos e os bloqueios de edição.
- **B · Cota e execução.** Os controles de janela bloquearam nos limiares de 70% de dia e 90% durante a rotina noturna. Inspecionei a admissão com custo previsto, o vínculo de chat e unidade na criação de threads, a trava por processo, as publicações de saídas, a filtragem do dossiê e a seleção de candidatos à limpeza. A suíte exerceu também painel e portal, com as limitações de socket descritas abaixo.
- **C · Cálculo real.** Reexecutei em memória 196 arquivos reais `calculos_entrada.json`. Foram 591 OK, 5.198 ALERTA, 234 INTERNO e 3.926 VERIFICAR, sem falha de seção. A conferência de Hm deu 17 OK e 10 VERIFICAR. Os achados desta rodada tratam das instruções e dos caminhos de publicação. As correções sugeridas preservam as contas do acervo.
- **C · Controles independentes.** Manning em DN 400 resultou em 228,134 L/s, semi-distância em 120 m³, orifício em 0,132 m³/s, ensaio sem roda em 16,636 kN/m e preço arredondado em R$ 6.964,85. O controle CAD de semicírculo com raio 2 deu área 6,283 e contorno 10,283. Em Hm, o controle deu 38,96 cm com o menor CBR de 10% e 36,59 cm com o CBR declarado de 11%. A suíte cobriu também desenho, orçamento, montagem, tabelas, composições e BDI.
- **C · Planilhas reais.** O leitor vigente reconheceu 29 quadros em 25 arquivos de BDI civil e quatro quadros em dois arquivos de infraestrutura, cobrindo 14 edições de `40_Tabelas Atuais`, com zero alertas. As correções propostas não alteram a leitura desses arquivos, dos três XLS ou do CAD.
- **Suíte.** `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, na cópia, com HOME temporário e configuração fictícia. Dos 1.580 testes, 1.521 passaram, 16 foram pulados, 42 tiveram erro e um falhou. Os erros se distribuíram entre sockets, conversão de planilhas e `test_termo_nome_arvore`. A falha foi o recálculo de fórmulas XLSX sem cache pelo LibreOffice. A árvore de trabalho do clone continuou limpa.

Para executar as reproduções, configure o HOME temporário conforme a tarefa e use `HOME="$HOME_TMP" PYTHONPATH=./repo /home/gustavo/sei-venv/bin/python reproducoes/<script>.py`, a partir do diretório que contém este relatório.
