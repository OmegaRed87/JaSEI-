# Revisão do Já SEI! neste computador

**19 de dezembro de 2026 · versão 2026-12-18.5 · Git `dfd5db9` · horários de Brasília**

[Resumo de duas páginas em PDF](resumo_jasei_2026-12-19.pdf) · [Reproduções e propostas](reproducoes_2026-12-19/) · [Plano de ação](#plano-de-ação)

[Uso local](#o-que-se-usa-neste-computador) · [Caixa e fila](#lista-cartão-e-fila) · [Riscos de gravação](#onde-a-ação-pode-divergir-da-confirmação) · [Coleta](#coleta-e-atualidade) · [Consumo de IA](#uso-da-ia) · [Qualidade](#qualidade-das-análises) · [Testes](#como-conferir-os-resultados)

## Parecer

**O Já SEI! cumpre bem a função de localizar processos, organizar a primeira leitura e preparar trabalho para revisão humana. O atendimento é parcial na atualização da caixa, na profundidade da análise e na execução do que foi confirmado.** Às 10h37, 1.139 de 1.141 cartões comparáveis tinham algum resultado. Só 579 apareciam como leitura completa. Em 185 casos, lista e cartão discordavam sobre quem estava com o processo. Em teste isolado, um botão de assinatura passou a apontar para outro documento após a ordem mudar.

| Objetivo declarado | Evidência local | Decisão de uso |
|---|---|---|
| Dar visibilidade à caixa | Quatro unidades, 15 de 16 relatórios diários gerados de 15 a 18/12 | Útil para organizar a rotina. Conferir atribuições, urgências e saídas no SEI. |
| Orientar a análise | Todos os 258 identificadores de pedido comparáveis tinham correspondência na coleta. Cerca de metade dos cartões indicava leitura completa. | Usar como ponto de partida. Exigir evidência para cada conclusão que mude a providência. |
| Preparar minutas e documentos | 32 das 46 minutas locais continham número SEI e estado `no_sei`. Foi possível reproduzir divergências de versão e repetições de gravação. | Manter conferência humana do texto, do anexo, do nível de acesso e do recibo. |
| Aproveitar as contas de IA | 11.977 das 12.678 chamadas registradas consultaram limites. O seletor admite uma redução localizada em simulação. | Medir consultas por análise útil e tempo até a entrega. Ainda falta evidência para eleger um modelo vencedor. |

### Cuidados imediatos

1. **Assinar diretamente no SEI** até o botão ficar vinculado ao número e à versão do documento exibido. Descartar confirmações antigas após editar, atualizar ou reordenar a lista.
2. Conferir o texto efetivamente inserido e o nível de acesso de cada anexo. Se o fluxo não exibir essas informações, concluir a etapa diretamente no SEI.
3. Se houver demora, desconexão ou falha após a gravação, consultar o processo no SEI antes de repetir a operação. Conferir também o número de um documento já criado antes de aprovar uma revisão.
4. Na distribuição, conferir a caixa oficial além do filtro **Atribuídos a mim**. Tratar uma triagem, análise inválida ou leitura parcial como pendente de conferência.

Os riscos de escrita abaixo foram reproduzidos com substitutos locais do navegador e dos serviços. **Não encontrei comprovação de assinatura indevida, publicação de anexo ou duplicação real.** A revisão não praticou atos no SEI, não enviou documentos a modelos, não reiniciou serviços e não alterou o código em uso. As duas propostas de alteração estão em arquivos separados. Os exemplos têm dados fictícios.

## O que se usa neste computador

O [README](../README.md) descreve coleta, análise por IA, minutas e avisos por Telegram para GEREST, GERCON, GERAAM e DIRPPO. Acompanhei esses caminhos no código e confrontei os resultados com registros e arquivos locais. O recorte de chamadas cobre quatro dias fechados. As duas leituras da caixa são fotografias de uma base em atualização, sem bloquear o serviço.

- **Telegram.** De 19/11 a 18/12, o registro de atividade contém 1.464 ações associáveis a sete conversas do cadastro ativo, incluindo a administração. Foram 912 ações por botões. O administrador concentrou 1.347 ações, cerca de 92 %. Nos últimos sete dias desse período, foram 148 ações em três conversas, 140 do administrador. A adoção observada está concentrada.
- **Limite dessa contagem.** Excluí 1.248 eventos sem associação ao cadastro usado no cruzamento. O registro de atividade em `jasei/nucleo.py:1315–1367` também pode receber eventos de teste. A suíte isolada gerou registros sintéticos. As contagens representam interações registradas, sem inferir número de servidores, produtividade ou horas economizadas.
- **Painel e minutas.** O log do painel guardava 47 acessos desde 19/11, o último em 07/12. Entre os 46 arquivos JSON de minutas, 32 estavam no SEI segundo o registro local, oito aprovados e seis em rascunho. Dos 32, oito não tinham o campo de conformidade, possivelmente por serem antigos. O número SEI registrado por si só não comprova assinatura nem envio.
- **Operação.** Às 10h34, os grupos de processos de bot, painel e portal estavam ocupados, sem congelamento nem morte por falta de memória registrada nesses grupos. O último início do serviço observado foi às 10h07. O volume principal indicava 82 % de uso e cerca de 39 GiB disponíveis. Esses sinais não verificam a resposta de cada interface.

### Para que o Telegram está sendo usado

Entre as 1.464 ações, contei 912 toques em botões, 353 registros de texto, 174 comandos iniciados por barra e 25 outras ações. Nos comandos, `/status` apareceu 40 vezes e `/caixa` 29. Entre os botões, 194 eram de menu, 71 passavam pelo seletor de caixa, 44 eram de gestão de IA, 39 abriam a situação e 28 abriam a caixa. São categorias selecionadas pelas descrições e pelos códigos do aplicativo em `jasei/usuarios.py:479–548`, `jasei/roteador.py:669` e `jasei/ia/admin.py:193–210`.

De 12 a 18/12, **33 de 92 toques** foram na gestão de IA. Destes, 24 eram passos no cadastro de contas, seis abriam a tela de gestão e três pediam “Ler uso agora”. Havia dois toques em “Salvar conta”. O registro do botão precede a execução. Esses números não demonstram quantos cadastros terminaram nem permitem atribuir cada consulta ao provedor a uma pessoa. Tampouco apareceu nesses 30 dias uma confirmação de assinatura reconhecível pelo rótulo atual entre as ações vinculadas ao cadastro. Isso não exclui atos feitos por outros meios.

**Melhoria de uso.** No painel de situação e na gestão de IA, mostrar a idade da medição, qual tarefa pode começar agora, por que as outras esperam e a próxima tentativa. Na mesma tela, dar acesso à caixa ativa e informar a data da última coleta íntegra. Para medir se o fluxo melhorou, separar “abriu”, “confirmou”, “concluiu” e “precisa conferir” por operação, sem registrar o conteúdo da conversa.

## Lista, cartão e fila

Comparei a lista antes dos filtros pessoais com o cartão obtido por `carregar` e `valores_das_colunas`, unidade por unidade. Havia 1.165 linhas e 1.111 números distintos entre as unidades. Retirei 24 linhas marcadas como não visualizadas. O denominador de 1.141 é de pares de unidade e processo. Usei a categoria de leitura de `sei_resumo.leitura_de`, separada da profundidade pedida ao modelo.

| Unidade | Cartões | Completa às 04h25 | Completa às 10h37 | Parcial às 10h37 | Só triagem às 10h37 | Sem análise às 10h37 | Responsável divergente nas duas medições¹ |
|---|---:|---:|---:|---:|---:|---:|---:|
| GEREST | 621 | 446 | 458 | 151 | 10 | 2 | 141 |
| GERCON | 60 | 14 | 14 | 17 | 29 | 0 | 43 |
| GERAAM | 111 | 22 | 22 | 26 | 63 | 0 | 1 |
| DIRPPO | 349 | 83 | 85 | 52 | 212 | 0 | 0 |
| **Total** | **1.141** | **565** | **579** | **246** | **314** | **2** | **185** |

¹ As contagens por unidade se repetiram. As duas medições agregadas não demonstram identidade de todos os casos. O PDF usa o levantamento das 10h37, reproduzido às 10h43. No primeiro levantamento, entre 04h25 e 04h26, ainda durante a rotina, havia 243 leituras parciais, 326 triagens e sete cartões sem análise. Entre as duas verificações, a leitura completa passou de 49,5 % para 50,7 %. Excluindo as análises marcadas como anteriores ou econômicas, eram 562 e 575 completas.

### A lista pode esconder itens atribuídos ao usuário

Às 10h37, lista e cartão escolhiam pastas diferentes em 716 casos. Nos 185 conflitos de responsável, a listagem era mais nova. A coluna da lista estava sem atribuição em 169 e trazia outro responsável em 16. Simulando o filtro só com a matrícula reconhecida no cartão, **185 de 506** correspondências do cartão se perderam na lista. É um risco de omissão no filtro. Só a consulta à caixa oficial pode estabelecer qual atribuição está correta em cada caso. Na GERCON, o conflito atingiu 43 de 60 cartões.

Também divergiram 101 pedidos, 22 classificações e 13 prioridades. Em seis cartões a prioridade alta só aparecia no detalhe e em dois só na lista. Em 486 casos só a lista indicava andamento. Às 04h25, havia 715 pastas distintas entre leitores, 89 pedidos, 20 classificações e 14 prioridades divergentes.

**Causa e correção.** A coleta reaproveita documentos e mantém caminhos separados para conteúdo e listagem. O cartão combina informações mais recentes, enquanto lista e painel usam outro caminho. Ver `sei_caixa.py:4178–4185,5044–5055`, `sei_resumo.py:142–161,197–206,854–886,910–921,2431–2452,2499–2511,2687–2700` e `sei_painel_dados.py:82–104`. Usar uma única função para montar o registro por unidade e número, com data e origem por campo. Preservar uma desatribuição explícita mais nova e distinguir campo ausente de campo limpo. Vincular a análise à versão lida. Testar troca, remoção, novo andamento e reaproveitamento em lista, cartão, painel e filtro pessoal.

### Separar a fila ativa das saídas e das leituras já atendidas

| Fila noturna em 19/12 | 04h25 | 10h37 |
|---|---:|---:|
| Entradas brutas em `_analisar_a_noite.json` | 525 | 480 |
| Já atendidas pelo critério local de data, pedido e profundidade | 21 | 0 |
| Pendentes após esse desconto | 504 | 480 |
| Com saída registrada e fora da ordem da caixa | 184 | 184 |
| Fora da ordem, sem saída confirmada | 3 | 3 |
| Ainda na ordem, sem saída registrada | 317 | 293 |
| Destas, com mais de 48 horas de espera | 244 | 236 |
| Destas, com prioridade alta | 60 | 52 |

As duas últimas linhas são subconjuntos da fila ainda na ordem e podem se sobrepor. Às 10h37, os 293 se dividiam em 5 na GEREST, 17 na GERCON, 14 na GERAAM e 257 na DIRPPO. Os 236 acima de 48 horas eram da DIRPPO. Das 184 saídas, 182 eram dessa unidade. A fila separada de triagens antigas caiu de 207 para 101 e pode coincidir com a noturna. Não somar as duas sem deduplicar.

`jasei/analise.py:3617–3651,3877–3924` e `jasei/comandos.py:977` permitem que uma saída continue candidata na rotina noturna. A conferência de permanência já existe em outro fluxo. Antes de reservar IA, reconferir a unidade e o estado sob a trava da fila. Suspender os que saíram, guardar a data original para eventual retorno e verificar os três incertos na próxima lista íntegra. Preservar pedidos explícitos de revisão histórica em fila própria. Exibir os totais brutos, ativos e suspensos separadamente em `jasei/relatorio_sistema.py:127`.

**Critério de aceite.** Uma saída confirmada entre a montagem da fila e a reserva não deve consumir IA automática. Uma lista incompleta não deve apagar itens. Um retorno precisa recolocar o processo na unidade certa sem duplicidade. O ganho a medir é a redução da idade dos ativos, em especial dos urgentes.

## Onde a ação pode divergir da confirmação

A numeração entre parênteses corresponde aos cenários de [fluxos.py](reproducoes_2026-12-19/fluxos.py). A prioridade considera a consequência de uma ação real e a facilidade de detectar o problema antes de gravar. A frequência real de cada falha é desconhecida.

### Prioridade imediata · assinatura, anexos e texto final

**1. O botão identifica uma posição que pode mudar (caso 1).** O botão guardou processo e ordem. Exibi o documento fictício `1000001` na posição 2, mudei a ordem e executei a confirmação. A chamada preparada para o assinador passou a indicar `1000002`. Mesmo com a nova verificação de permissão, os dois documentos podem estar aptos. O problema ocorre antes da chamada ao SEI. Ver `jasei/redacao.py:59–81,145–166,204`, `jasei/roteador.py:575–584`, `jasei/menu.py:765–776`, `sei_caixa.py:3704,3714` e `sei_preparar.py:293–306`.

**A posição mudou no acervo real.** De 19/11 a 18/12, o [levantamento de posições](reproducoes_2026-12-19/ordens.py) encontrou 23.833 registros com documentos numerados. Foi possível comparar 22.264 pares de coletas sucessivas disponíveis, correspondentes a 1.478 pares de unidade e processo. Em 505.394 comparações da mesma posição com números reconhecíveis nas duas datas, houve 183 mudanças de número em 25 pares de unidade e processo. Reconstituí os cartões dessas posições com `sei_resumo.documento_cartao` e os dados de cada data. **Em seis trocas, os dois cartões indicavam documento assinável**, envolvendo cinco pares de unidade e processo. Foram três trocas na GEREST em dias consecutivos e três na DIRPPO em datas mais afastadas. Em quatro, o documento inicial ainda constava em outra posição na coleta seguinte.

A reconstrução verifica o critério local do cartão. Ela não mostra se um botão estava aberto, se o usuário tinha permissão naquele instante ou se o SEI aceitaria a assinatura. Uma posição pode ser comparada em várias datas. Os números não constituem uma taxa de assinaturas indevidas.

Guardar no servidor uma confirmação de uso único, com validade, autor, unidade, processo, número SEI e versão do conteúdo exibido. O botão deve referenciar essa confirmação. Conferir de novo a identidade e a versão no momento da ação, inclusive depois da espera pela senha ou pela fila. Na falta de identificador estável ou após edição, renovar a prévia. Testar reordenação, troca de unidade, edição mantendo o mesmo número, clique duplo e dois operadores. **Nenhum desses testes pode assinar outro conteúdo.**

**2. O anexo pode chegar com outro nível ou reaparecer após remoção (18 e 8).** Na simulação pelo Telegram, o classificador indicou um documento de identificação e o caminho até o formulário descartou `nivel`, `resumo` e `faltando`. A escolha chegou a **Público**. O portal possui tratamento de **Restrito** para essa categoria. Em outro caso, após remover o item 1, usar **Mais arquivos** e **Terminei** trouxe o arquivo de volta. Ver `jasei/processo_novo.py:397–405,442,491–512,595–602,636–665`, `sei_preparar.py:1334–1343` e `sei_portal.py:141–146,681–691`.

Unificar a regra dos dois canais e exigir escolha explícita quando faltar informação ou os sinais divergirem. Exibir, antes da confirmação, arquivo, tipo, nível, justificativa aplicável e faltantes. Preservar a exclusão por identificador do arquivo e invalidar a confirmação ao mudar a lista. Testar documento de identificação nos dois canais, nível ausente, reclassificação e remoção seguida de reenvio. O conjunto e o nível aplicados devem coincidir com a última prévia confirmada.

**3. “Manter o meu” pode conservar o texto revisto pela IA no HTML (7 e 17).** O texto exibido voltou ao original e o HTML escolhido para inserir manteve a revisão. Renumerar a análise também alterou apenas a versão textual. Ver `jasei/redacao.py:1157–1163,1525–1532` e `sei_preparar.py:419–421,801`. Gerar prévia e inserção da mesma versão. Recriar ou invalidar o HTML, a conformidade e a aprovação em qualquer edição. Comparar o conteúdo do editor com a versão confirmada antes de marcar sucesso, preservando tabelas, assinaturas de texto e numeração.

### Prioridade imediata · repetição de atos e recibos

| Situação reproduzida | Onde conferir | Comportamento esperado |
|---|---|---|
| Após falha ambígua do portal, a rotina tentou iniciar duas vezes (2). Um alerta de memória levou a três tentativas de criação sob uma confirmação (9). | `jasei/unidades/gerest.py:140–145`, `sei_portal.py:543,720`, `jasei/nucleo.py:1162,1198–1200` | Separar repetição de leituras e gravações. Se o ato pode ter ocorrido, consultar o resultado remoto antes de permitir outra gravação. |
| O formulário desapareceu sem árvore de documentos e o anexo ficou como sucesso sem número. Uma falha no registro local permitiu repetir a inclusão. A desconexão durante a conferência do editor também retornou sucesso (3, 4 e 12). | `sei_preparar.py:614–623,1424–1443,1463–1469` | Distinguir falha anterior ao envio, resultado incerto e sucesso comprovado. Guardar tentativa e recibo de forma durável. Reconciliar o documento pelo número e conteúdo ou solicitar conferência. |
| Um botão de aprovação antigo ou a revisão de uma minuta já criada permitiu nova criação após o estado mudar, apesar do número SEI anterior (6 e 16). | `jasei/redacao.py:791–797,835–841,878–880,1144–1150` | Usar o identificador remoto independentemente do estado do texto. Alterar uma minuta vinculada deve exigir ação explícita sobre o vínculo antes de criar outra. |

**Teste de aceite conjunto.** Interromper a execução antes e depois do clique remoto, durante a gravação do recibo e após reiniciar o bot. Repetir a mesma confirmação em duas tarefas. O resultado aceitável é um único documento comprovado ou uma pendência visível de conferência, sem novo envio automático enquanto houver dúvida.

### Prioridade alta · pendências, conformidade e distribuição

- **Dado ausente tratado como ausência de pendências (10 e 14).** JSON inválido, triagem e análise sem o campo `pendencias` levaram à recomendação `at_aprovacao` na GEREST. A existência do arquivo também pode dispensar nova análise mesmo se vazio. É uma sugestão de modelo, sem aprovação formal nesse passo. Ver `jasei/redacao.py:1611–1618,1664–1693,1799–1802` e `sei_resumo.py:888–896`. Exigir uma análise legível, atual, com profundidade adequada e lista explícita. Se faltar dado, explicar a lacuna e oferecer reanálise.
- **Revisão ou conformidade de outra versão (5 e 15).** A redação avulsa pôde usar revisão vencida, ignorar `correcao.json` e herdar o parecer de conformidade anterior. A resposta automática sem avaliação também permitiu aprovar e agendar a criação. Ver `jasei/redacao.py:396–398,440–442,500–509,677–678,727,1637–1646` e `jasei/analise.py:1322–1324`. Reutilizar a checagem da versão das pendências em todos os caminhos. Vincular conformidade ao texto efetivo. Mostrar “não avaliado” e exigir revisão quando a avaliação esperada faltar.
- **Escolha humana sobrescrita (11).** Aplicar sugestões de distribuição substituiu o responsável escolhido manualmente e incluiu um item pulado. Ver `jasei/distribuicao.py:401–431,510–553,596–610`. Registrar a origem de cada escolha e aplicar sugestões só nos itens intactos. Conferir o resumo final por processo.
- **Acompanhamento concorrente (13).** Uma segunda tarefa que saiu com código 6 retirou do acompanhamento o processo original ainda em execução. Ver `jasei/nucleo.py:73–91` e `jasei/juntada.py:254–309`. Registrar cada subprocesso pelo identificador da execução e liberar apenas a entrada do próprio encerramento. Testar conclusão fora de ordem e cancelamento simultâneo.

## Coleta e atualidade

A proteção contra listas incompletas em `sei_caixa.py:5137–5145` evita consolidar saídas quando há dúvida sobre a lista. Vale preservá-la. Há três limites na decisão de reaproveitar a coleta.

1. **Mudança de ordem.** Em `sei_caixa.py:3823–3848,4922–4927,4958,5136`, ao trazer primeiro o 3 e depois o 2 ao topo de `1 2 3 4 5`, a sequência `2 3 1 4 5` marcou só o 1. Uma subsequência crescente ajuda a reduzir trabalho, mas a nova ordem sozinha é ambígua. `sei_caixa.py:3870–3892` não impõe idade máxima absoluta. Em 1.167 estados com `em_caixa=true`, 448 tinham verificação ou coleta de mais de sete dias, 99 de mais de 14 e 23 sem data. Isso é idade da informação local. Proponho reabrir os envolvidos em inversões ambíguas conforme o risco e reservar parte de cada rodada para os mais antigos.
2. **Novo texto disponível.** A recuperação de texto por OCR pode mudar a evidência sem criar um novo andamento. Há oito cartões com andamento em que a análise era idêntica à anterior e mais antiga que os dados. Isso serve para inspeção, sem demonstrar que o OCR foi a causa. Em `sei_caixa.py:3997–4024,4085–4102,4319–4354`, registrar por documento a versão do texto efetivamente analisado. Se um arquivo antes ilegível se tornar legível, reabrir o trecho afetado e atualizar o indicador de cobertura.
3. **Pistas correlacionadas.** Em `sei_servidor.py:259–263,284–310`, “setor jardim america” e “jardim america” contaram como dois indícios. Em 549 pastas com pistas, incluindo histórico, havia 3.066 pistas, 800 só com nomes de lugares e 261 com termos encaixados. Essas contagens não medem falsos positivos. Agrupar variações do mesmo lugar antes de contar evidências e testar contra casos com endereço semelhante e contratos diferentes.

### O que aconteceu na última noite

De 15 a 18/12, o log registrou cinco erros de lista incompleta e um relatório diário sem sucesso, na DIRPPO. Três dos quatro encerramentos de rotina do período ocorreram após 06h. Esse horário é o limite para iniciar novos itens em `jasei/nucleo.py:138`. Uma tarefa já iniciada pode atravessá-lo.

A redistribuição da DIRPPO ajuda a explicar a carga. Nas seis varreduras completas com término de 08 a 14/12, foram 102 aberturas e 3.681 reaproveitamentos. Nas três de 15 a 18/12, foram 1.161 aberturas e 449 reaproveitamentos, em cerca de 1.008 minutos somados. A mudança de 16/12 que pôs essa unidade por último em `jasei/comandos.py:873–880` protege as outras caixas.

Na rotina seguinte, iniciada às 22h01 de 18/12, GEREST, GERCON e GERAAM terminaram a coleta com código zero até 00h52. **A DIRPPO parou por falta de conexão às 06h22 de 19/12, após 202 de 353 itens**, conforme o evento de tarefa e o tratamento em `sei_caixa.py:5150–5153`. A rotina terminou às 06h27. Assim, o fechamento geral não confirma atualização completa da DIRPPO. Informar no resumo a última varredura íntegra por unidade, o ponto de interrupção e o saldo da retomada. Os indicadores locais das 10h37 devem ser lidos com essa ressalva.

## Uso da IA

Considerei os eventos `chamada_ia` e `claude` de `logs/eventos.jsonl` com `executada` diferente de falso. Separei `finalidade=plano` das demais finalidades, aqui chamadas de trabalho. O arquivo cobria todo o período, de antes de 15/12 até depois de 18/12. Não inclui consumo de outros aplicativos ou chamadas que não geraram esses eventos.

| Dia | Consultas de limite | Chamadas de trabalho |
|---|---:|---:|
| 15/12 | 2.731 | 133 |
| 16/12 | 2.865 | 87 |
| 17/12 | 3.411 | 260 |
| 18/12 | 2.970 | 221 |
| **Total** | **11.977** | **701** |

- **94,5 % das chamadas consultaram o plano**, cerca de 17,1 para cada chamada de trabalho. Foram 6.845 consultas Codex e 5.132 Claude. As de trabalho foram 419 Claude, 271 Codex e 11 Gemini. Pelas finalidades registradas, 340 eram de análise e 309 de triagem. As outras 52 incluíam Diário Oficial, contexto, revisão, pedidos curtos, redação e melhoria. Houve 189 consultas com saída diferente de zero.
- As medianas foram de 14 segundos por consulta e 53 por trabalho. As durações somadas foram 180.012 e 51.903 segundos, respectivamente. Há sobreposição. O campo `tk_entrada` somou 20.235.921 em 11.789 consultas e 10.846.399 em 689 trabalhos com essa informação. O campo isolado exclui outras categorias de tokens e não permite estimar cobrança ou horas recuperáveis.
- Os eventos de resultado indicam 308 triagens, 303 completas e 25 aprofundadas com sucesso, além de uma aprofundada parcial. Houve um erro de triagem e cinco de análise completa. Nas aprofundadas houve 1.783 registros de espera em 356 pares de processo e unidade, chegando a 34 por par. Todas as 865 esperas de pelo menos um minuto continham alguma consulta de plano. Ao todo, 8.074 consultas ocorreram inteiramente dentro de um ou mais intervalos de espera. Há simultaneidade entre tarefas. Isso não atribui a duração de cada espera à consulta.
- Em 9.467 das consultas, outra da mesma conta havia ocorrido menos de cinco minutos antes, sem trabalho intermediário do bot naquela conta. Mudanças de cota, uso externo e grupos compartilhados restringem o reaproveitamento.

### Duas medições que respondem a perguntas diferentes

**Qual é a dimensão da repetição no histórico?** [metricas.py](reproducoes_2026-12-19/metricas.py) mantém a demanda original, conta o intervalo desde a última consulta preservada com sucesso e invalida essa referência após trabalho na conta. O exercício ignora uso externo, consultas manuais, viradas de período, diferenças entre grupos e a reação da fila. Em intervalos de 2, 5, 10 e 15 minutos, ele omitiria respectivamente 1.096, 5.788, 7.653 e 8.595 consultas. Os 48,3 % do cenário de cinco minutos servem para dimensionar uma experiência. Não equivalem à economia da alteração proposta.

**O que ocorreu ao mudar de fato o seletor em uma cópia?** Em `jasei/ia/piloto.py:225–263,315–343`, pouca folga pode provocar nova consulta após cinco segundos. Há chamadas reais ao provedor nos caminhos de `jasei/antigravity.py:200–203,238–266` e `jasei/cota_claude.py:954–979`. Com consumo semanal simulado de 100 % e virada em três dias, dez consultas espaçadas por seis segundos geraram dez sondagens. Às 04h58 nenhuma das 14 leituras locais inspecionadas marcava 100 %. Por isso, a proposta considera também o teto da rotina.

[consulta_ia.diff](reproducoes_2026-12-19/consulta_ia.diff) só evita uma nova sondagem na **consulta prévia automática**, antes de reservar. Requer uma leitura válida de menos de cinco minutos, renovação do período conhecida e futura, e uso medido mais custo previsto já acima do teto aplicável mesmo sem contar reservas e débitos. Preserva a verificação dos débitos relevantes, os pedidos interativos, a reserva efetiva e o modo `queima_diurna`. Se houver um único grupo de cota, a consulta segue a regra normal. Se nenhuma alternativa couber após dispensar uma sondagem, o seletor faz mais uma verificação pela política original. A proposta acrescenta dez testes.

| Grade simulada com 448 cenários | Versão instalada | Proposta na cópia |
|---|---:|---:|
| Consultas automáticas ao provedor | 232 | 152 |
| Consultas interativas ao provedor | 80 | 80 |
| Diferenças na admissão, conta ou modelo | referência | 0 |

A redução de **80 consultas automáticas, ou 34,5 % nessa grade**, ocorreu com leituras fixas. A grade combina quatro níveis semanais, sete níveis de janela, dois prazos de renovação, dois modos de atendimento e quatro idades da leitura, com duas opções de modelo. A sequência de decisões gerou o mesmo identificador `42642b5cf41b9598` nas duas cópias. A grade oferece uma segunda conta disponível. Quando todas estiverem limitadas, a economia tende a cair. A verificação final ao reservar também pode gerar chamadas.

**Teste de mudança inesperada.** Em um caso adicional, a fonte corrigiu o consumo de 41 % para 38 % antes da renovação anunciada, com custo previsto de 1 % e teto de 40 %. A versão instalada admitiu a tarefa imediatamente. O primeiro protótipo recusou e só percebeu a mudança quando consultado de novo cinco minutos depois. O cálculo de espera de `jasei/rotinas.py:206–212` chegava a 30 minutos nesse caso. Por isso, descartei essa versão. A proposta entregue admitiu a tarefa imediatamente, repetiu o resultado após cinco minutos e preservou a redução na grade de 448 cenários.

Nas 590 chamadas de trabalho com medições comparáveis, sem concorrência ou virada registrada, não houve queda de consumo na janela ou na semana entre início e fim. Os eventos de consulta de limite não fornecem as mesmas duas medições. O caso adicional é hipotético. Ainda pode haver diferença na conta escolhida se uma leitura mudar antecipadamente e houver outra conta livre. Uma recusa com várias contas pode exigir uma segunda avaliação local. Medir esses casos separadamente. A grade não estabelece a economia em produção nem a distribuição real de mudanças na cota.

**Experiência recomendada.** Primeiro registrar, sem suprimir chamadas, quando a regra teria dispensado uma consulta e se a leitura nova teria liberado a conta. Depois comparar noites de carga e composição semelhantes, mantendo opção de reversão. Acompanhar consultas por análise válida, tempo até a primeira resposta humana no percentil 95, adiamentos indevidos, recusas do provedor, entregas por unidade e idade dos urgentes. Reverter se pedidos interativos piorarem ou se aumentarem os adiamentos de urgentes.

### Como melhorar a escolha e a entrega dos modelos

1. **Decidir com os dados do processo.** A consulta genérica em `jasei/analise.py:3833–3839,3877` adiou a fila inteira em um teste no qual uma diligência cabia na camada de maior capacidade. Em `jasei/analise.py:1448–1457`, a escolha da camada perdeu o sinal da análise anterior que `jasei/analise.py:3517–3521` ainda usa para priorizar a fila. Centralizar os sinais de classe e risco. Antes de adiar tudo, testar uma vez cada combinação de tarefa, camada e tamanho presente na fila. Só reservar quando o item puder começar.
2. **Aplicar a mesma validação antes de publicar e antes de retirar da fila.** Em simulação de análise completa, Claude aceitou um arquivo contendo apenas `pedido` e Codex o recusou. Ambos aceitaram uma triagem estruturada e removeram o item, embora `_analise_atende_fila` o recusasse. Ver `jasei/analise.py:2093–2095,2115–2137,3603–3606,3909–3924` e `jasei/antigravity.py:1191–1200`. Validar fora do arquivo vigente o tipo dos campos, profundidade exigida, unidade, versão das entradas, cobertura e pendências. Preservar a última boa leitura, manter a inscrição e registrar o motivo se a validação falhar. Uma tentativa de correção deve levar só as lacunas detectadas.
3. **Dar um único destino ao arquivo de revisão.** Em 17/12, quatro tarefas de revisão com Haiku registraram saída zero do provedor e falha posterior por ausência de `revisao.json`. `.claude/commands/revisar-processo.md:16` pede gravação na pasta do processo. A instrução montada e o leitor em `jasei/analise.py:698–701,1545–1548,1619,2988–2997` esperam a raiz da área de trabalho. Reproduzi a falha gravando em `processo/` e o sucesso gravando na raiz. É uma explicação plausível para os registros, sem comprovação do destino usado nessas quatro execuções. Unificar caminho e instrução e verificar o arquivo antes de contabilizar sucesso.
4. **Calibrar a estimativa de consumo.** Em 590 comparações válidas de 15 a 18/12, sem concorrência ou virada registrada, 76 variações da janela superaram a previsão e 466 variações semanais ficaram em zero. A leitura disponível pode ter pouca resolução. Em `jasei/ia/historico.py:257–318`, manter a separação por tarefa, porte, modelo e capacidade. Comparar a soma prevista com o consumo observado por janela e testar a previsão em dias posteriores. Evitar interpretar cada zero individual como chamada gratuita.
5. **Reduzir as cópias de contexto.** `jasei/antigravity.py:315–366` prepara uma área isolada e pode copiar até quatro arquivos leves de cada outro processo coletado na unidade, inclusive os que saíram. As áreas antigas são limpas em uma preparação futura após sete dias. Em `estado/_relatorio_sistema_disco.json`, a categoria “Áreas do agy” cresceu de cerca de 0,48 para 14,65 GiB lógicos de 06 a 18/12. O volume copiado não determina o volume lido pelo modelo. Na triagem, começar pelo processo atual e um índice mínimo permitido. Trazer só relacionados justificados e autorizados, com cópias isoladas e escopo por unidade. Medir bytes, tempo de preparação e referências úteis perdidas antes de ampliar a mudança.

## Qualidade das análises

Usei os cartões disponíveis na madrugada com `analisado_em` de 15 a 18/12. O conjunto muda quando uma análise é substituída. Por isso, os 275 cartões desse recorte e os eventos de execução respondem a perguntas diferentes.

| Verificação | Resultado observado | Limite da evidência |
|---|---|---|
| Estrutura | 96 triagens, 161 completas e 18 minuciosas pela profundidade. Havia 17 análises anteriores. Todos os 275 tinham objeto `resposta` e lista `pendencias`. | A estrutura presente não garante que o conteúdo seja suficiente. |
| Documento que originou o pedido | 268 tinham `documento_pedido`. Nos 258 comparáveis, todos os números explícitos de 6 a 9 dígitos entre parênteses constavam nos nomes dos documentos coletados, usando `sei_docs.numero_sei`. | Os outros 17 ficaram fora da comparação. A existência do arquivo não garante que ele contenha o pedido correto. |
| Fundamentação | Nas 179 análises além da triagem, `sei_normas.citacoes` encontrou texto para 779 de 788 referências reconhecidas, com limite de 100 por análise. Em 172 das 179, todas as reconhecidas tinham texto. | A busca local não verifica o mérito da aplicação nem mede citações que o leitor deixou de reconhecer. |
| Resposta sugerida | 222 cartões com `resposta.destinatario` e 193 com `resposta.tipo_sei` preenchidos. | O tipo de documento e o destinatário precisam de campos de referência equivalentes para avaliar acerto. |
| Cálculos | Autoteste de `sei_calculos.py` aprovado. Entre 1.037 arquivos históricos de entrada, havia 76 conteúdos distintos. `conferir` não gerou seções internas de falha e seis entradas ficaram sem seções. | Isso verifica execução e estrutura. Não demonstra que os valores foram extraídos ou calculados corretamente em cada projeto. |

**Confiança e cobertura.** Na primeira medição, 11 dos 140 cartões com confiança alta e leitura completa tinham ao menos um documento marcado `nao_lido` ou `sem_acesso`. A segunda encontrou 11 de 146. A análise incremental pode ter evidência válida de uma leitura anterior. `jasei/analise.py:349–359` e `.claude/regras/incremental.md` precisam ser interpretados em conjunto. Exibir, por conclusão, o documento, página ou trecho, a versão lida e o que ainda falta conferir. Se um documento decisivo estiver indisponível e sem evidência anterior compatível, sinalizar leitura parcial.

**Aproveitar a revisão humana.** Nas últimas revisões concluídas encontradas por par de unidade e processo, havia oito registros, todos na GEREST, com 124 pendências mantidas e 16 descartadas. Só um era de 04/12 em diante. Nenhum dos oito estava na pasta mais recente com `dados.json` daquele processo. `sei_caixa.py:4058–4083` deixa a revisão de fora do reaproveitamento e `jasei/redacao.py:1553–1567` busca na pasta corrente. Guardar o histórico por unidade, processo, evidência e versão da análise. Reapresentar a justificativa anterior apenas se a evidência continuar válida. Não converter automaticamente o descarte de um caso em regra geral.

### O gabarito atual ainda não permite escolher o melhor agente

O conjunto local de 09/12 em `~/sei_coleta_arquivo/gabarito` reúne 26 casos, 22 da GEREST, dois da DIRPPO, dois da GERAAM e nenhum da GERCON. Havia 26 resultados válidos de Codex e 12 de agy2. Nos 12 pareados, dez eram saídas e dois correções. Pelo avaliador antigo, ambos obtiveram 6 de 10 no tipo e 0 de 4 nos destinos comparáveis. Nas correções, a aproximação textual marcou possível repetição em 7 de 22 itens para Codex e 12 de 22 para agy2. Uma coincidência de palavras pode dar falso positivo.

Em `ferramentas/gabarito.py:1261–1280,1466–1485`, o tipo é inferido de texto livre ou de documento anterior. Conforme `CLAUDE.md:70,204,216,224`, `destino_sugerido` identifica a unidade competente em casos de competência ausente ou parcial. O destinatário da resposta é outro campo. O avaliador ignora os dois campos estruturados de `resposta` e deixa análises inválidas fora do placar. O resumo da análise original e a versão enviada ao juiz também omitem `resposta` em `ferramentas/gabarito.py:785–790,1310–1328`. No exemplo sintético, os campos corretos “Despacho” e “SEINFRA/XYZ” receberam dois erros. Parte dos resultados antigos antecede os campos atuais. O exemplo demonstra uma limitação do avaliador atual e não autoriza corrigir retroativamente aquelas notas.

**Próxima comparação.** Preservar o isolamento do gabarito em `ferramentas/gabarito.py:930–975`. Usar os mesmos casos e versões de entrada em todos os modelos. Balancear as quatro unidades, incluir devoluções, urgências, documentos incompletos e mudanças de responsável. Separar unidade competente, destinatário e documento final. Publicar entrega válida sobre tentativas, acerto por campo comparável, cobertura, referências sem apoio, pendências indevidas, tempo e consumo por resultado aceito. Contar falhas de entrega no denominador. Reservar a segunda leitura por outro modelo para divergências relevantes ou casos de maior consequência, com decisão humana registrada.

## Manutenção da instalação

- **Dados operacionais no Git.** A regra inicial de `.gitignore` separa código de dados, mas as exceções para `unidades/` não excluem `medicoes/`. Há dois JSON de trabalho rastreados em `unidades/GERAAM/medicoes/`, também presentes na referência local `origin/main`. Ver `jasei/analise.py:2643`. Identificar o que precisa continuar na instalação, preservar cópia fora da árvore versionada, incluir o padrão de exclusão e revisar o rastreamento e o acesso ao histórico. Não removi arquivos nem alterei o histórico.
- **Manifesto e instruções.** O último registro de `.manifesto_instalacao` é `dab5b1a`, de 06/12. Das 53 entradas, 47 diferem dos arquivos atuais e seis conferem. Os arquivos rastreados coincidem com `dfd5db9`. Atualizar o manifesto por versão para que a comparação seja útil. O README ainda apresenta o fluxo como preparação de rascunhos e anuncia a rotina de domingo a quinta. A assinatura já existe e `jasei/nucleo.py:138–157` inclui as sete noites. Sincronizar também `docs/LINGUAGEM.md`.
- **Isolamento de testes.** Uma pasta temporária com “teste” no nome fez cinco testes de SICRO falharem. `sei_composicoes.py:126–132` procura `TESTE` no caminho inteiro. Os dez testes do grupo passaram em um caminho neutro. Restringir a regra à parte pertinente da fonte e testar uma instalação sob diretório com essa palavra. Separar também o armazenamento de atividade do bot e o das simulações por configuração explícita.

## Plano de ação

| Ordem | Entrega proposta | Como decidir se ficou pronta |
|---|---|---|
| 1 · Antes de confiar nas gravações | Vínculo único entre confirmação e documento, prévia final, nível do anexo e recibo recuperável. Revisar em paralelo os arquivos operacionais rastreados. | Trocar a ordem ou o texto invalida a confirmação quando necessário. Nenhum clique duplo, interrupção ou nova tentativa cria um segundo ato. Nenhum anexo perde o nível escolhido. |
| 2 · Próxima correção de caixa | Compartilhar o leitor entre interfaces, distinguir leitura incompleta, suspender saídas e recuperar a coleta interrompida. | Para os mesmos dados, lista, filtro, painel e cartão concordam. Medir novamente a DIRPPO após uma varredura íntegra. Nenhuma saída confirmada entra em análise automática. |
| 3 · Próxima correção de IA | Validar o resultado por tarefa e versão, unificar o destino de revisão e escolher a camada por caso. | Uma triagem não encerra uma análise completa. Todos os provedores passam pelos mesmos testes de arquivo ausente, inválido ou desatualizado. |
| 4 · Experiência de eficiência | Medir a redução de consultas de limite e de cópias de contexto. | O número de consultas por entrega válida cai sem piorar a espera dos usuários, a cobertura ou a fila de urgentes. |
| 5 · Comparação de qualidade | Corrigir o gabarito, registrar as decisões humanas e repetir casos comparáveis nas quatro unidades. | Demonstrar, por tarefa, a taxa de entrega e de acerto, os erros de maior impacto e o consumo por resultado aproveitado. |

## Como conferir os resultados

As referências de linha apontam para a versão revisada. Os arquivos em [reproducoes_2026-12-19](reproducoes_2026-12-19/) acompanham o diagnóstico. Executar na raiz local com o ambiente do Já SEI!. Os comandos abaixo não instalam as propostas.

```bash
cd ~/sei_coleta
PY=~/sei-venv/bin/python
D=docs/reproducoes_2026-12-19
"$PY" -I -B "$D/caixas.py"
"$PY" -I -B "$D/ordens.py"
"$PY" -I -B "$D/metricas.py" 2026-12-15 2026-12-18
"$PY" -I -B "$D/fluxos.py"
"$PY" -I -B "$D/verificar.py" coleta
"$PY" -I -B "$D/verificar.py" seletor
"$PY" -I -B "$D/verificar.py" qualidade
"$PY" -I -B "$D/verificar.py" grade
"$PY" -I -B "$D/verificar.py" grade-proposta
git apply --check "$D/consulta_ia.diff" "$D/ordem_noturna.diff"
```

- [caixas.py](reproducoes_2026-12-19/caixas.py) lê os dados locais e mostra apenas totais. Não atualiza o índice de busca. Para reduzir varreduras no disco, indexa nomes de pastas e compara uma amostra com `achar_pasta`. A repetição às 10h43 reproduziu os totais das 10h37. [ordens.py](reproducoes_2026-12-19/ordens.py) consulta o histórico de dados locais, com o mesmo bloqueio de gravação e rede. Pode levar alguns minutos. [metricas.py](reproducoes_2026-12-19/metricas.py) mostra o intervalo coberto pelo registro rotativo. A base corrente pode mudar e os dias antigos podem sair do arquivo.
- [fluxos.py](reproducoes_2026-12-19/fluxos.py) executa corpos das funções extraídos do código local, sem os decoradores de fila, com navegador e serviços simulados. [verificar.py](reproducoes_2026-12-19/verificar.py) cria uma árvore temporária com configuração sintética e provedores simulados. `grade-proposta` aplica apenas a mudança do seletor nessa cópia antes de executar a mesma grade. A execução de cada caso é local. Algumas asserções documentam o defeito observado e devem ser revistas quando a correção mudar o resultado.
- As propostas [consulta_ia.diff](reproducoes_2026-12-19/consulta_ia.diff) e [ordem_noturna.diff](reproducoes_2026-12-19/ordem_noturna.diff) são independentes. A segunda ajusta apenas testes para preservar a verificação de sobreposição entre coleta e análise com a nova ordem da noite. A ordem das verificações leves continua separada. Nenhuma delas corrige os riscos de gravação descritos neste relatório.

### Testes do repositório

Usei cópias temporárias dos arquivos versionados, com o Python local, diretório de usuário temporário para a aplicação, configuração sintética do Telegram e bloqueio das conexões externas no processo de teste. A suíte inclui casos com arquivos de referência locais disponíveis neste computador. Os testes pulados dependiam de configuração para casos reais, pastas de unidades, capturas, relatórios, tabelas ou catálogo ausentes na cópia. Não fiz validação ao vivo por navegador.

**Versão instalada.** Dos 3.069 testes descobertos, 3.045 passaram, quatro falharam, 20 foram pulados e não houve erros de execução na medição de referência. As quatro falhas estão em `tests/test_caixas_em_paralelo.py:140,204,230,250`. As expectativas e a sincronização ainda colocavam DIRPPO primeiro. A rotina observada usa GEREST, GERCON, GERAAM e DIRPPO, como definido em `jasei/comandos.py:873–880`. Os 12 testes do módulo passaram com a adaptação. O conjunto dirigido da proposta final de IA passou em 176 testes. Esses dois conjuntos estão incluídos na validação geral e não devem ser somados a ela.

**Cópia com as duas propostas finais.** Em uma execução completa de 19/12, terminada às 11h16, conferi **3.079 identificadores distintos**. Foram 3.059 testes aprovados, 20 pulados, nenhuma falha e nenhum erro. A diferença de dez casos vem dos novos testes de IA. A correção das quatro expectativas antigas foi feita exclusivamente nos testes. Os riscos de assinatura, anexos, minutas e fila são reproduções separadas e continuam presentes no código em uso.

| Execução | Descobertos | Passaram | Falhas | Erros | Pulados |
|---|---:|---:|---:|---:|---:|
| `dfd5db9` | 3.069 | 3.045 | 4 | 0 | 20 |
| Cópia com `consulta_ia.diff` e `ordem_noturna.diff` | 3.079 | 3.059 | 0 | 0 | 20 |

Uma execução exploratória de um protótipo anterior foi interrompida e conferida em lotes. A tabela considera apenas as duas execuções completas de referência. O desempenho varia com a carga do computador.

**Como encurtar o retorno durante o desenvolvimento.** A execução final levou cerca de 18 min e 28 s incluindo a descoberta. Somados os intervalos por teste, 95 casos de `test_planilha_edificacao`, `test_infra_normas` e `test_orcamento_quantidades` concentraram aproximadamente 702,5 s, ou 63,4 % do tempo total. Os 188 testes direcionados à gestão de IA e à ordem das caixas somaram cerca de 8,4 s dentro dessa execução, sem contar o custo de iniciar a suíte. Rodar primeiro os módulos afetados em ambiente separado e manter a suíte completa antes de uma nova versão. Evitar que testes usem o cadastro real ou gravem no histórico de atividades do serviço.

---

**Limites da revisão.** A análise cobre o código, os registros disponíveis, exemplos históricos e cenários controlados. A operação ao vivo do SEI, a entrega de documentos a provedores externos e a correção técnica de cada parecer ficaram fora dos testes. Uma análise rotulada como completa, um número localizado e uma tarefa com saída zero são sinais distintos. Para avaliar o resultado final, conferir no SEI a providência efetivamente tomada e colher a avaliação do servidor responsável.
