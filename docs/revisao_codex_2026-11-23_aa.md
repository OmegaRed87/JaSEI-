ACHADOS: 2

# Já SEI! · Revisão 32

Versão 2026-11-23.28, commit `b0d0512` em `main`. Usei o clone local já disponível em `./repo`.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A rápida de um projeto após a triagem pode publicar como completa uma análise sem os cálculos que a leitura completa exige. A autorização de saída da revisão de 22/11 ficou incompleta para esse comando. | `jasei/sei_chrome.py:418,426–429`; `.claude/commands/atualizar-analise.md:3,5`; `CLAUDE.md:36,70`; `.claude/regras/conferencia_tecnica.md:2`; `jasei/analise.py:562–569,653–657,1004–1015` | Na sessão montada para um projeto de drenagem com memória de cálculo e análise anterior de triagem, a rápida abre a exceção “ou que a análise anterior seja triagem (aí vale a leitura completa” e o manual manda “depois de uma triagem, grave ‘completa’”. A regra de projeto exige “grave `<processo>/calculos_entrada.json`”, mas o comando da rápida pede “Atualize `<processo>/analise.json`” e o robô acrescenta “só leia os arquivos e grave o arquivo pedido”. O botão chama esse comando sem distinguir a profundidade anterior. Seguir a restrição deixa o robô publicar a análise se houver `pedido`, mesmo sem a extração, pois a rápida só chama `aplicar_calculos` quando o arquivo de entrada foi criado ou alterado. A montagem com os quatro perfis confirma a divergência. A completa individual, usada como controle, recebe autorização expressa para o arquivo de cálculos. [Reprodução](reproducoes_2026-11-23_aa/contextos.py) | Dizer no comando e na autorização de saída que, quando a rápida virar completa após triagem em projeto com cálculos, ela grava também `calculos_entrada.json` conforme a regra técnica. Aplicar a mesma autorização quando o documento novo exigir refazer os cálculos. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Sem novo defeito confirmado em fluxo normal. | — | — | — |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A rede usa uma vazão parcial como vazão total a jusante de um afluente sem dados. A correção da 24ª rodada sinaliza a cabeceira, mas a presença de área local ou vazão declarada pode interromper a propagação dessa lacuna. | `sei_calculos.py:429–465,594–626,654–690,724–734` | Caso controlado: A→B sem área ou vazão. B→C tem área local de 0,10 ha, Q declarada de 150 L/s e tubo DN 400 com declividade de 1%. Obtido para B→C: Q norma de 17,4 L/s e `VERIFICAR` para a diferença em relação à declaração. Pela conta independente, 17,4 L/s é só a parcela da área local. A Q total é indeterminada e a capacidade plena permanece 208,3 L/s. Com contribuição explicitamente zero em A→B, a saída atual e a prova em memória coincidem. No acervo, as duas cópias afetadas trazem dois trechos DN 600 com área própria e sem área acumulada. Cada trecho recebe ramal de boca de lobo DN 400 sem área nem vazão informadas. Um desses ramais também recebe drenagem interna do lote. As Q norma de 246,0 e 380,5 L/s e as velocidades de 2,90 e 3,29 m/s aparecem como totais, embora a entrada não permita fechar a conta. A prova em memória deixa as vazões recalculadas, lâmina e velocidade inconclusivas, alerta sobre a lacuna e preserva as vazões declaradas de 246,32 e 382,72 L/s e capacidades plenas de 989,6 e 996,3 L/s. Nenhum `VERIFICAR` real foi retirado. [Reprodução e comparação do acervo](reproducoes_2026-11-23_aa/vazao_afluente.py) | Propagar a falta de base enquanto a contribuição de montante não estiver demonstrada como incluída em outro dado do projeto. Identificar a origem da lacuna no alerta. Manter capacidade plena, geometria e Q declarada, e só comparar a Q declarada contra o recálculo quando houver base suficiente para o total. |

## Robustez (não reabre o ciclo)

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Baixa | A coleta que sobrescreve os dados no mesmo minuto da publicação pode ocultar um documento ainda não analisado na próxima coleta. | `sei_caixa.py:743,3571–3576,3605–3641,3837–3843`; `jasei/analise.py:315–325` | A análise das 10:00:05 registra “Falta ART”. Uma coleta às 10:00:45 inclui a ART (doc. 2) e atualiza `dados.json` sem publicar análise. Outra coleta acrescenta o encaminhamento (doc. 3). A cópia escolhe a análise certa, mas ambas as horas gravadas são 10:00. Resultado da comparação: só o doc. 3 aparece como novo. Esperado: o doc. 2 também, pois é posterior à análise. Quando o horário de coleta gravado passa a 10:01, o controle volta a incluir todos os documentos por precaução. Depende de duas operações no mesmo minuto, seguidas de nova coleta antes da publicação de outra análise. [Reprodução](reproducoes_2026-11-23_aa/coletas_no_mesmo_minuto.py) | Tratar a igualdade no minuto como ambígua e aplicar a releitura conservadora já usada quando a coleta aparece como posterior. Se passar a gravar os horários com mais precisão, manter esse tratamento para arquivos legados. |

## Sugestões não obrigatórias

Sem sugestões adicionais.

## Suspeitas não confirmadas

- Os três modelos GERCON `.xls` reais são arquivos OLE e não produziram XLSX no sandbox. Ficou pendente a conferência de suas células pelo leitor atual. Nenhum achado envolve esse leitor, BDI ou CAD. A amostra de cache usada para CAD não tinha DXF elegível.

## O que conferiu

- **Histórico e instruções.** Consultei as revisões e as entregas disponíveis de 22 e 23/11, inclusive as seções “Revisão (Claude)”. A série de 23/11 vai de `_a` a `_z` neste commit. Conferi 94 referências literais entre 40 arquivos de instrução. Comparei manual, perfil e pedidos da rápida e da completa para GEREST, DIRPPO, GERAAM e GERCON. Conferi a barreira que trata documentos como dados, o destino do campo `alertas` e a geração das regras de negação de Edit para manual, regras, dados e perfis. A aplicação dessas permissões em sessão foi avaliada pela configuração e pelo código.
- **Correções da 31ª rodada.** Os três testes dirigidos passaram. A rápida e a completa incrementais mandam preservar os vínculos confirmados e ainda válidos. A segunda coleta do dia selecionou a análise publicada hoje com seus dados no cenário normal do teste. A coleta que a sobrescreve no mesmo minuto tem a limitação anotada em Robustez. A terraplenagem alerta por lado quando há volume declarado e faltam áreas após a união de estacas compatíveis. Com as áreas de 2 e 4 m² em 20 m, o controle obteve 60 m³. No conflito de estacas, manteve o aviso específico.
- **Programação.** Examinei os caminhos de cota e pausa, contexto de unidade em filas e threads, publicação e restauração de saídas, gravação atômica, limpeza, filtros de logs e dossiê, painel e portal. Os controles de cota admitiram 69% no uso geral e 89% na rotina noturna, bloquearam em 70% e 90%, respectivamente, e bloquearam quando o custo previsto ultrapassava o teto aplicável.
- **Técnica.** A conferência atual processou 202 entradas reais na raiz de produção, incluindo 201 em `caixa/`, sem falha de seção. A comparação em memória do achado C cobriu as 201 entradas de `caixa/` e mudou só as duas cópias descritas. Repeti os controles independentes de Manning (208,257 L/s), sarjeta (394,507 L/s), orifício (0,2640 m³/s), semi-distância (122,5 m³), carga de terra (25,8539 kN/m), roda ABTC (60 kN/m no caso raso) e substituição do subleito com CBR menor que 2% (99 cm gera `VERIFICAR`, 100 cm atende ao mínimo). Sem os dados de descarga necessários, o controle do volume de detenção ficou inconclusivo. O desenho devolveu 1,50% para 0,36 m em 24 m. O orçamento sintético com BDI de 22% deu unitário de R$ 8,97 e parcial de R$ 112,13 e identificou um erro de R$ 1. A suíte também exerceu montagem, tabelas, composições, BDI, manutenção e leitura de CAD.
- **Arquivos reais.** Em `/home/gustavo/40_Tabelas Atuais/`, o leitor encontrou 33 quadros em 27 planilhas de BDI, sem alertas. Dois DWG locais foram lidos. A conversão dos três modelos GERCON `.xls` ficou limitada pelo ambiente, conforme acima.
- **Suíte.** Com o Python indicado, HOME temporário e configuração fictícia, executei 1.615 testes. Passaram 1.556 e foram pulados 16. Houve 42 erros, sendo 38 bloqueios de socket, três conversões de orçamento sem XLSX produzido e a ausência de `estado/_tipos_documento.json` em `test_termo_nome_arvore`. A falha de asserção foi a de recálculo de fórmula sem valor gravado pelo LibreOffice. Os nomes e tipos dessas ocorrências coincidem com os da entrega anterior.
- **Reproduções.** A partir do diretório da rodada, use `PYTHONPATH=./repo HOME=<HOME_temporário> /home/gustavo/sei-venv/bin/python reproducoes/<script>.py`, com o link e a configuração falsa indicados no pedido. A prova de cálculo compara a saída publicada com uma variante carregada em memória. Dados reais foram lidos apenas para a conferência agregada. O clone permaneceu limpo.
