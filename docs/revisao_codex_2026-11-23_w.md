ACHADOS: 1

# Já SEI! — revisão 28

Versão 2026-11-23.24, commit `cb262fc`. Revisão sobre o clone local. As reproduções usam dados fictícios ou imprimem apenas contagens do acervo.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — A correção da 27ª rodada ainda deixa duas instruções para um documento já conferido quando **outro** documento faltou na análise anterior. | `.claude/commands/analisar-processo.md:3`, `.claude/regras/incremental.md:2`, `.claude/regras/leitura_completa.md:7–17,50–53`, `.claude/commands/atualizar-analise.md:3`, `CLAUDE.md:70` | A completa manda “mantenha a conferência anterior mesmo se o original faltar na coleta nova e leia por inteiro os documentos novos, reabertos ou que ela não leu”. O manual manda “siga `.claude/regras/incremental.md`”, que ainda diz “se a anterior foi triagem, ou disse que não leu algum documento, a leitura completa é agora.” A rápida repete a segunda condição em “ou diga que não leu algum documento (aí vale a leitura completa”. A regra de leitura integral manda abrir “Cada documento da lista "TODOS OS DOCUMENTOS DO PROCESSO"”. O caminho normal do botão de completa entrega esse comando (`jasei/processo_novo.py:775–777`). A coleta de novo andamento prevê documentos que antes não abriram (`sei_caixa.py:3798–3809`). Na simulação, o despacho 001 já foi lido e delimita o pedido, o relatório 002 foi reaberto e o memorial 003 é novo. Na coleta atual o original do 001 está indisponível. Pela regra de releitura integral, “nenhuma conclusão pode depender do que ele diria”, e a confiança deve baixar por causa do 001. Pela regra corrigida, a delimitação do pedido feita com base no 001 continua válida e só 002 e 003 precisam de leitura. As duas ordens chegam aos contextos das quatro unidades. [Reprodução](reproducoes_2026-11-23_w/contextos.py) | Em `incremental.md`, aplicar a condição por documento. Manter a conferência dos lidos integralmente, inclusive quando falte o original, e ler por inteiro os novos, reabertos e ainda não lidos. Ajustar a cláusula equivalente da rápida e remeter à mesma regra. Reservar a leitura integral para triagem ou ausência de anterior aproveitável, preservando o critério próprio da minuciosa. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito novo confirmado no fluxo normal. | — | — | — |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito novo confirmado no fluxo normal. | — | — | — |

## Robustez (não reabre o ciclo)

Nenhum item novo foi reproduzido.

## Sugestões não obrigatórias

Nenhuma.

## Suspeitas não confirmadas

Nenhuma com efeito novo identificado nos casos exercitados.

## O que conferiu

- **Instruções e histórico.** Cruzei os achados e as entregas de 22/11 e das rodadas 6–27, incluindo as decisões da revisão do Claude. Montei a completa e a rápida com manual, comando e perfil de GEREST, DIRPPO, GERAAM e GERCON. Verifiquei 97 referências explícitas a regras, roteiros, comandos e guias nos 40 arquivos de instruções, todas com destino existente no clone. Cruzei comandos com pontos de chamada, os campos de análise afetados, a barreira contra ordens nos documentos e as regras `deny Edit` do manual, dos perfis e de dados da coleta. A alteração da 27ª no comando da completa e na regra de leitura funciona quando a anterior não deixou documento por ler. O caso com leitura anterior parcial permanece no A1. Perfil, guia e comando da GERCON convergem na SUPOSI para despacho externo. [Contextos](reproducoes_2026-11-23_w/contextos.py)
- **Programação.** Examinei admissão por janela e semana, passagem de contexto de unidade para as tarefas, restauração de análise, gravação de estado, critérios de limpeza compartilhada e filtros do dossiê. O controle da janela admitiu abaixo do teto e bloqueou ao atingir 70% no período diurno e geral e 90% no noturno. Também bloqueou o custo previsto que cruzaria cada teto. [Controle de cota](reproducoes_2026-11-23_w/cota.py)
- **Técnica.** Rodei a conferência atual em memória sobre 202 arquivos reais `calculos_entrada.json`, com zero falhas de seção e seis ocorrências do alerta de vazão de cabeceira sem base. Os controles reproduziram 208,257 L/s por Manning, distingiram vazão ausente de zero declarado, deram 122,5 m³ pela semi-distância, 25,8539 kN/m de carga de terra por integração numérica e 0,2640 m³/s de descarga por orifício. Sem o diâmetro do orifício, a verificação do volume ficou inconclusiva. O controle de sarjeta retornou 394,507 L/s. A carga móvel do tubo no caso raso foi 60,0 kN/m. Na checagem do DNER 667 com CBR de 1,9%, 99 cm geraram VERIFICAR e 100 cm atenderam ao mínimo. [Acervo](reproducoes_2026-11-23_w/conferencia_acervo.py) · [Controles técnicos](reproducoes_2026-11-23_w/controles_tecnicos.py)
- **Orçamento, BDI e CAD.** O leitor atual do BDI examinou 27 arquivos reais e extraiu 33 quadros, sem alertas. Os três modelos XLS reais são binários OLE. O LibreOffice no sandbox não gerou XLSX para nenhum dos três, o que limitou a conferência às assinaturas dos arquivos e aos testes com planilhas sintéticas. O leitor CAD abriu os dois DWG da amostra filtrada por assinatura e tamanho. A amostra não incluiu DXF real nem validação geométrica de toda a base. No índice real SINAPI consultado, a validação de um insumo entregou R$ 178,46 nos dois regimes. A correção sugerida em A1 altera quais fontes o Claude pode reaproveitar numa análise incremental. Ela não altera a saída dos leitores nem a aritmética para uma mesma entrada. [Acervo](reproducoes_2026-11-23_w/conferencia_acervo.py) · [Leituras reais](reproducoes_2026-11-23_w/leituras_reais.py) · [SINAPI](reproducoes_2026-11-23_w/preco_sinapi.py)
- **Suíte.** Executei a descoberta de `tests` com o Python do ambiente indicado, HOME temporário, configuração fictícia e bloqueio adicional de conexões e dos executáveis externos proibidos. Dos 1.609 testes, 1.550 passaram, 16 foram pulados, 42 deram erro e um falhou. Os 42 erros se dividiram em 38 de socket, três pela ausência do XLSX de teste que o LibreOffice deveria produzir e um pela falta do estado em disco no `test_termo_nome_arvore`. A falha foi a de recálculo pelo LibreOffice, com fórmula sem resultado gravado. Os dois testes da 27ª rodada passaram. A simulação desta rodada acrescenta a condição que aqueles testes não exercitam, a análise anterior que já conferiu um documento e registrou outro como não lido. O estado do Git permaneceu limpo no clone.

Os scripts em `reproducoes/` foram verificados a partir deste diretório com `PYTHONPATH=./repo` e o HOME temporário indicado no pedido. Os controles de cota, acervo, aritmética e SINAPI retomam os da 27ª rodada para comparação. O caso incremental parcial e a amostra de leitura DWG são desta rodada.
