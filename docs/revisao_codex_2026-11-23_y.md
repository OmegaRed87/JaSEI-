ACHADOS: 1

# Já SEI! · Revisão 30

Versão 2026-11-23.26, commit `8cb7d73`. A revisão e os testes usaram o clone local existente em `./repo`.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A atualização incremental manda herdar uma profundidade que pode ser incompatível com a análise publicada. | `CLAUDE.md:70,73–75,177`, `.claude/regras/incremental.md:2`, `.claude/commands/atualizar-analise.md:1–5`, `.claude/commands/analisar-processo.md:1–3`, `jasei/sei_chrome.py:418–429`, `jasei/analise.py:997–1016`, `sei_resumo.py:760–766,1313–1328` | No fluxo do cartão “Análise rápida” após criação de um despacho, a coleta nova tem `analise_anterior.json` de uma minuciosa com cobertura dos dois documentos anteriores, além do despacho 003 novo. A regra que a rápida referencia diz “A incremental mantém a profundidade da anterior” e “Se houver documentos novos ou reabertos, retire qualquer `cobertura` herdada de uma minuciosa”. O manual ao mesmo tempo diz “O campo `cobertura` é obrigatório na minuciosa e registra o processo inteiro, inclusive quando a leitura for incremental.” Seguir as duas ordens da regra produz uma saída sem cobertura que o executor comum aceita e o cartão rotula “🔬 análise aprofundada”. Preservar a cobertura antiga registraria dois documentos para a coleta que agora tem três. No caso inverso, a mesma regra diz “Se a anterior foi triagem, a leitura completa do processo é agora”, mas ainda pede que se mantenha a profundidade da anterior. O manual reserva “triagem” ao lote ou pedido de triagem inicial e exige “A definir depois da leitura completa do processo.” como sugestão de resposta. Assim, a completa solicitada depois de uma triagem recebe ordens para entregar uma conclusão e para conservar uma profundidade cuja regra impede essa conclusão. A montagem contém as cláusulas nas quatro unidades. [Contextos e selo exibido](reproducoes_2026-11-23_y/contextos.py) | Vincular a profundidade publicada ao trabalho realizado. Depois de triagem, publicar como completa se a tarefa cumpriu a leitura e o roteiro da completa. Ao atualizar uma minuciosa, conservar as verificações anteriores que continuam válidas e usar a classificação correspondente à análise atual. Reservar o rótulo minuciosa para o caso que cumpre seu critério de leitura e tem cobertura atualizada. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito adicional confirmado no fluxo normal. | — | — | — |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito novo confirmado com os controles e as entradas reais conferidas. | — | — | — |

## Robustez (não reabre o ciclo)

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | O botão de rápida continua disponível quando falha a coleta após criar o documento. | `jasei/sei_chrome.py:388–429`, `jasei/analise.py:1372–1384,1419–1421` | Com uma coleta anterior disponível e a coleta pós-criação retornando 1 sem atualizar os arquivos, o cartão ainda oferece “Análise rápida”. Ao tocar, o executor recebe a pasta antiga, sem nova releitura. Quando o executor simulado aceita a atualização, a tarefa envia o resumo. O esperado após a falha simulada é obter o documento antes de analisar ou informar que a atualização não pôde começar. [Reprodução dos dois callbacks](reproducoes_2026-11-23_y/rapida_coleta_falhou.py) | Oferecer a rápida após confirmar a coleta do novo documento. Se a coleta falhar, dar acesso à tentativa de atualização e confirmar a presença do documento antes de disparar a análise. |

## Sugestões não obrigatórias

Nenhuma.

## Suspeitas não confirmadas

Nenhuma com alteração de resultado confirmada nos casos exercitados.

## O que conferiu

- **Instruções e histórico.** Cruzei as revisões e entregas de 22/11 e das rodadas 6–29, incluindo os ajustes da revisão do Claude. A simulação juntou o manual, o perfil da unidade e a instrução compilada de rápida e completa. Verificou 93 referências literais a comandos, regras e roteiros em 40 arquivos. Conferi os destinos de saída, os campos de situação e profundidade, a barreira que trata textos dos documentos como dados e os bloqueios de edição gerados para as unidades.
- **Correções das rodadas 28 e 29.** Os dois testes específicos passaram. Com despacho 001 já conferido e indisponível na coleta nova, relatório 002 reaberto e despacho 003 novo, a regra de leitura conserva a conferência do 001 e manda ler 002 e 003. A rápida parte do `analise_anterior.json` quando ele é a única análise na pasta. O script executa apenas as funções locais de cópia da análise, extraídas por AST, e a montagem do pedido. A simulação do achado usa uma segunda entrada, com profundidade minuciosa. [Contextos](reproducoes_2026-11-23_y/contextos.py)
- **Programação.** Revisei pontos de admissão e projeção de consumo, transferência de contexto da unidade às threads, restauração e gravação atômica, limpeza dos caches compartilhados, filtros do dossiê e tratamento de estado no painel e portal. O controle local admitiu abaixo de 70% durante o dia e no período geral e abaixo de 90% na rotina noturna. Recusou ao atingir os respectivos tetos e quando o custo previsto os ultrapassaria. [Controle de cota](reproducoes_2026-11-23_y/cota.py)
- **Cálculos e desenho.** Conferi em memória 202 arquivos reais `calculos_entrada.json`. Houve zero falhas de seção e seis alertas de vazão sem base. Os controles independentes reproduziram 208,257 L/s de capacidade plena por Manning, 394,507 L/s na sarjeta, 122,5 m³ pela semi-distância, 25,8539 kN/m de carga de terra e 0,2640 m³/s por descarga de orifício. A carga rodoviária no controle raso foi 60,0 kN/m. Para CBR de 1,9%, 99 cm geraram VERIFICAR e 100 cm atenderam à substituição mínima. Sem o diâmetro do orifício e sem vazão de saída declarada, a verificação do volume ficou inconclusiva. O controle de desenho reproduziu a declividade de 1,50%. [Acervo e Manning](reproducoes_2026-11-23_y/conferencia_acervo.py) · [Contas independentes](reproducoes_2026-11-23_y/controles_tecnicos.py) · [Desenho e orçamento](reproducoes_2026-11-23_y/orcamento_e_desenho.py)
- **Orçamento, BDI e CAD.** O leitor atual encontrou 33 quadros em 27 arquivos reais de BDI e emitiu zero alertas. Os três modelos XLS reais são OLE, e a conversão pelo LibreOffice no sandbox não produziu XLSX. A conferência de células do orçamento usou planilha sintética, com detecção de diferença de R$ 1,00 no controle. O índice SINAPI real consultado retornou R$ 178,46 nos dois regimes. O leitor CAD abriu dois DWG reais de uma amostra filtrada por formato e tamanho. A amostra não tinha DXF real. A correção proposta é de instruções de análise e preserva os resultados dos leitores e a aritmética para a mesma entrada. [Leituras reais](reproducoes_2026-11-23_y/leituras_reais.py) · [BDI](reproducoes_2026-11-23_y/conferencia_acervo.py) · [SINAPI](reproducoes_2026-11-23_y/preco_sinapi.py)
- **Suíte.** A descoberta executou 1.611 testes com HOME temporário e configuração fictícia. Passaram 1.552 e 16 foram pulados. Os 42 erros se dividiram em 38 bloqueios de socket, três arquivos XLSX que o LibreOffice não produziu e a ausência do estado local em `test_termo_nome_arvore`. A falha restante foi no teste de recálculo de célula sem resultado gravado, também dependente do LibreOffice. A verificação do painel e do portal ficou limitada aos caminhos que a suíte conseguiu exercer no sandbox.

Os scripts em `reproducoes/` foram executados do diretório da revisão com `PYTHONPATH=./repo` e o HOME temporário. O clone ficou com `git status --short` vazio.
