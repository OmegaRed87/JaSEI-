ACHADOS: 3

# Já SEI! · Revisão 31

Versão 2026-11-23.27, commit `604255e`, no clone local `./repo`.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A rápida e a completa incrementais podem eliminar a relação com outro processo já confirmada em uma minuciosa. | `CLAUDE.md:169,177`; `.claude/regras/incremental.md:2`; `.claude/commands/atualizar-analise.md:5`; `sei_resumo.py:801,973–983` | Os contextos das quatro unidades trazem “Nas demais análises, "relacionados" fica de fora.” O mesmo pedido manda “Mantenha o que continua válido” e conserva a profundidade da minuciosa anterior. Caso controlado: a minuciosa confirmou a relação com outro processo pela mesma rede, e um despacho novo só encaminha os autos para assinatura. Manter o campo exibe “Processos relacionados (1)” com o motivo. Omitir o campo elimina a relação confirmada do cartão. A alternativa automática do cartão, se houver, oferece apenas possíveis relacionados. A reprodução monta os pedidos do robô e exercita as duas saídas no renderizador. [Reprodução](reproducoes_2026-11-23_z/relacionados_incremental.py) | Reservar a pesquisa de novos relacionados ao serviço minuciosa e mandar preservar explicitamente os vínculos confirmados ainda válidos na rápida ou completa incremental. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | Uma segunda coleta com novidade no mesmo dia pode entregar à análise completa a base de ontem, mesmo depois de já ter sido publicada uma análise mais recente. | `sei_caixa.py:3571–3603,3798–3809,2364–2387`; `.claude/regras/incremental.md:2`; `jasei/analise.py:722–730` | Ontem, análise com “Falta ART.” Hoje, análise completa após receber a ART, com pendências vazias. Ainda hoje, entra um andamento sem efeito sobre a ART. A coleta atualiza a pasta de hoje e a rotina de cópia exclui essa pasta tanto na busca por data quanto ao considerar a pasta apontada pelo estado. Resultado reproduzido da chamada real de cópia: `analise_anterior.json` com “Falta ART.” de ontem. Esperado: a análise de hoje, com pendências vazias. O cabeçalho apresenta o arquivo de ontem como base incremental e lista mudanças desde a coleta de hoje. Com isso, a análise completa recebe uma pendência já superada e o documento que a resolveu pode ficar fora da lista de novos. O controle mudando a data da coleta selecionou corretamente a análise mais recente. [Reprodução](reproducoes_2026-11-23_z/coleta_mesmo_dia.py) | Na cópia para um nome diferente, incluir a análise já publicada na pasta de destino entre as fontes elegíveis. Conservar a proteção contra autocópia e alinhar a lista de novidades à base escolhida. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A conferência de terraplenagem omite o motivo de um volume declarado ficar sem verificação quando faltam áreas das seções. | `sei_calculos.py:1906–1938,2049–2067,2123–2125,2142–2143` | Nota de serviço sintética com duas estacas a 20 m, cotas válidas, volume declarado de corte de 60 m³ e sem áreas de corte. Obtido: 60 m³ na coluna declarada, célula vazia na coluna da semi-distância e nenhum apontamento de volume no resumo da conferência. Esperado: cálculo inconclusivo com indicação da área faltante. Controle com áreas de 2 e 4 m² nas mesmas estacas: o conferidor retorna 60 m³, igual a `20 × (2 + 4) / 2`. No acervo, 8 arquivos com conteúdo idêntico têm uma via com pelo menos duas posições válidas, sem conflito entre seções, volumes positivos declarados de corte e de aterro e áreas ausentes em ambas as séries. A mudança faria essa via ganhar dois avisos, um por volume, nas oito cópias. O cálculo continuaria inconclusivo, como exigem os dados. [Reprodução](reproducoes_2026-11-23_z/volumes_sem_areas.py) | Com pelo menos duas seções, volume declarado e áreas ausentes após a fusão de estacas coincidentes, emitir `ALERTA` no resumo com a via, o lado e a causa. Manter em branco o volume recalculado enquanto faltarem áreas e aproveitar o diagnóstico já existente quando houver conflito entre seções. |

## Robustez (não reabre o ciclo)

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Sem novo item confirmado nesta rodada. | — | — | — |

## Sugestões não obrigatórias

Sem sugestões adicionais.

## Suspeitas não confirmadas

- O sandbox impediu a conversão dos três modelos GERCON `.xls`. Confirmei que os três são arquivos OLE binários. A interpretação das células e a comparação do resultado integral do leitor nesses três arquivos ficaram sem validação. Nenhum dos achados envolve esse leitor, BDI ou CAD.

## O que conferiu

- **Histórico e instruções.** Consultei as revisões e as entregas anteriores de 22/11 e da série de 23/11, incluindo as seções de revisão do Claude e as decisões do dono. Montei o manual, o perfil e os pedidos de rápida e completa para GEREST, DIRPPO, GERAAM e GERCON. Conferi 94 referências literais a comandos, regras e roteiros em 40 arquivos, com todos esses destinos presentes. Conferi a barreira que trata documentos como dados, o campo `alertas` nas saídas, os nomes dos comandos e os padrões de negação de Edit gerados por unidade. A aplicação efetiva das permissões foi avaliada pelo código e pela configuração local.
- **Correções das rodadas 28–30.** No caso entre dias, a rápida partiu de `analise_anterior.json` quando faltava `analise.json`. O roteiro manteve a leitura por documento para um despacho já lido, um relatório reaberto e um despacho novo. A incremental após triagem passou a mandar gravar `completa`. A cobertura passou a ser obrigatória no serviço minuciosa. O contexto da rápida ou completa sobre uma minuciosa preserva a profundidade `minuciosa` e manda retirar a cobertura herdada quando houver documento novo ou reaberto. [Controle dos contextos](reproducoes_2026-11-23_z/contextos.py)
- **Programação.** Examinei admissão por cota, pausa semanal, seleção do contexto de unidade em filas e threads, publicação e restauração de saídas, gravação atômica, limpeza noturna, filtros de log e dossiê, painel e portal. Os controles com capacidade conhecida admitem 69% de dia ou fora das rotinas e 89% na rotina noturna. Bloqueiam a 70% e 90%, respectivamente, e também quando a chamada projetada ultrapassa o teto. [Controle de cota](reproducoes_2026-11-23_z/cota.py)
- **Técnica.** Rodei 202 entradas reais de cálculo em memória, sem falha de seção. Os controles independentes cobriram vazão de Manning (208,257 L/s no DN 400 a 1%), sarjeta (394,507 L/s no caso controlado), vazão do orifício (0,2640 m³/s), volume pela semi-distância (122,5 m³), carga de terra e carga de roda ABTC, além do limiar de substituição do DNER 667. Conferi o desenho de perfil a 1,50% e um orçamento com BDI de 22%, unitário de R$ 8,97 com BDI e parcial de R$ 112,13, com detecção de erro de R$ 1. A suíte também cobriu orçamento, montagem, tabelas, composições, BDI, CAD e manutenção. [Acervo e Manning](reproducoes_2026-11-23_z/conferencia_acervo.py) · [Controles técnicos](reproducoes_2026-11-23_z/controles_tecnicos.py) · [Orçamento e desenho](reproducoes_2026-11-23_z/orcamento_e_desenho.py)
- **Arquivos reais.** O leitor atual leu dois DWG locais. A busca de DXF na mesma amostra de cache ficou sem candidato elegível. Em `40_Tabelas Atuais`, o leitor atual encontrou 33 quadros em 27 planilhas de BDI, sem alertas. [Controle de leitura](reproducoes_2026-11-23_z/leituras_reais.py)
- **Suíte.** Executei `unittest discover -s tests` com o Python do ambiente indicado, HOME temporário e configuração fictícia. Dos 1.612 testes, 1.553 passaram e 16 foram pulados. Dos 42 erros, 38 foram bloqueios de socket, três vieram de arquivos XLSX que o LibreOffice deixou de produzir e um foi `test_termo_nome_arvore`, por ausência de `estado/_tipos_documento.json`. A única falha de asserção foi no teste de recálculo de fórmula sem resultado gravado pelo LibreOffice.
- **Limites operacionais.** A revisão usou o clone já presente no commit solicitado, que permaneceu limpo. Os arquivos reais foram usados em leitura e os arquivos sintéticos foram gravados em diretórios temporários. As reproduções são executáveis a partir da pasta do relatório com `PYTHONPATH=./repo`, HOME temporário e o mesmo Python da suíte.
