ACHADOS: 11

Revisão do Já SEI! em `main`, versão `2026-11-22.5`, commit `aa93f78d5338c659eaacef1e0a9ad79b39465982`. O último commit tem por assunto “fix: 17 achados da 3ª revisão de 22/11 — instruções (forma do despacho por perfil, competência em parte, alertas, triagem GERCON), dossiê sem texto das ações, virada/teto, gravação da cota, DXF, limpeza, reservatório, dissipador, lançamento”. As linhas são dessa revisão. Os casos reproduzidos são sintéticos.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | A instrução acrescentada pelo robô restringe a gravação ao JSON de análise, apesar de a análise de projeto também exigir os dados para recalcular. | `jasei/analise.py:560,629–632`, `.claude/commands/analisar-processo.md:5`, `.claude/roteiros/empreendimento_profunda.md:19` | Para o fluxo comum de projeto, o comando diz “grave também `<processo>/calculos_entrada.json`”. Na minuciosa, o roteiro diz “O `calculos_entrada.json` (passo 3c) é obrigatório em toda análise aprofundada de projeto”. Nos dois comandos, o sufixo do robô diz “só leia os arquivos e grave o analise.json”. A GEREST recebe as duas instruções ao analisar um projeto de drenagem com memorial de cálculo. A DIRPPO recebe o mesmo conflito quando analisa projeto da sua competência. | No sufixo, permitir explicitamente os arquivos de saída identificados pelo comando, inclusive `calculos_entrada.json` quando exigido. |
| Média | A minuciosa manda refazer e deixar de refazer a mesma conta técnica. | `.claude/regras/conferencia_tecnica.md:2`, `.claude/roteiros/empreendimento_profunda.md:6,9` | A regra comum diz “Você não refaz as contas” e “Não repita como 📐 o que o 🧮 já confere com os dados que você gravou.” O próprio roteiro diz no passo 3c “Não refaça as contas” e, no passo de CÁLCULO, “Refaça as contas que der para refazer com os números do processo”, dando como exemplos “declividade = (cota montante − cota jusante) ÷ extensão” e “volume de reservatório”. Ambos entram na conferência automatizada. | No passo de CÁLCULO, delimitar as contas manuais às verificações que o robô não cobre ou à validação das premissas com dados do projeto. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B2 — Uma troca de conta interrompida pode sobrescrever o histórico arquivado da conta anterior com o da nova. | `jasei/cota_claude.py:1198–1215` | A tem histórico de uso e B tem pausa. A gravação da cota de B sucede e a gravação do identificador da conta ativa falha uma vez. O par persistido fica conta A + cota B. Na próxima chamada, a cota de B é arquivada como a de A. Esperado preservar o histórico de A e concluir ou recuperar a troca como uma operação única. [Reprodução](./reproducoes/programacao.py) | Vincular a cota à identidade em uma atualização atômica ou persistir a transição e retomá-la sem arquivar novamente a cota já substituída. |
| Média | B1 — Horário inválido recebido por `/cota` pode apagar um reinício semanal válido. | `jasei/cota_claude.py:51–54,160–175,1556–1576`, `jasei/nucleo.py:849–850` | Partindo de `seg 04:00` e controle semanal ativo, `/cota semana qua 99:99` responde “Não entendi o horário”, mas persiste `qua 99:99`. O próximo reinício fica indefinido. No ramo diário, `/cota 99:99 70%` levanta `ValueError`. Esperado rejeitar os dois horários, preservar o estado e responder com o formato válido. [Reprodução](./reproducoes/programacao.py) | Validar hora e minuto antes de tocar no estado ou calcular a próxima ocorrência. |
| Média | B3 — O dossiê conserva os e-mails das duas contas quando registra uma troca de conta do Claude. | `jasei/cota_claude.py:1219–1220`, `jasei/rotinas.py:1430–1437,1462–1468,1593,1770–1772` | Uma troca simulada emite os endereços fictícios em `antes` e `agora`. O saneador devolve os dois campos intactos. O evento saneado vai para `eventos_7dias.jsonl`, que também é extraído para a avaliação semanal. Plano e condição de conta conhecida bastam para esse diagnóstico. [Reprodução](./reproducoes/programacao.py) | Omitir os endereços no evento de diagnóstico ou substituí-los por identificadores opacos na exportação. |
| Baixa | B4 — A suíte de regressão de limpeza falha após o novo aviso de adiamento de anexos. | `sei_manutencao.py:135,170–173`, `tests/test_revisao_codex_2026_11_22_b.py:177–194` | Estado truncado da outra unidade e PDF compartilhado sintético. O PDF fica protegido e saem os avisos de PDF e de anexos. O teste exige exatamente uma chamada a `print` e falha com duas, também quando executado sozinho. [Reprodução](./reproducoes/manutencao.py) | Assertar a mensagem pertinente à proteção do PDF e cobrir separadamente o aviso de anexo. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | C1 — Resultados de bueiros e canais chegam como pendências da análise, embora devam ficar com o analista. | `sei_calculos.py:1204–1213,1374–1377,1883–1890`, `jasei/analise.py:1027–1033` | Bueiro com 2 × DN 1000 e Q = 20 m³/s, capacidade de orifício recalculada de 6,199 m³/s. Canal retangular com base 1 m, altura 0,10 m, n = 0,02 e declividade 1%, capacidade a essa altura de 0,095 m³/s para Q = 1 m³/s. Os dois são corretamente sinalizados na conferência, mas também entram como `🧮` em `pendencias`, que é incorporado a `analise.json`. Esperado sinalizar ambos apenas para o analista. [Reprodução](./reproducoes/tecnica.py) | Preservar os resultados técnicos e controlar a exportação para pendências por seção ou por destinatário do apontamento. Incluir nessa regra as falhas de cálculo das seções de uso interno. |
| Alta | C2 — O volume do reservatório recebe OK quando falta a descarga de fundo necessária para decidir. | `sei_calculos.py:883–903,913–937` | Bacia de 20 ha, C = 0,60, tc = 15 min, Kc = 1,1 e volume de 11.000 m³. Sem saída de fundo, a varredura independente dá 6.421,4 m³ usando a descarga de 1,3777 m³/s, e o código dá OK. Se o dado faltante for 0,05 m³/s, a mesma conta dá 12.627,2 m³ e o código dá VERIFICAR. Esperado manter a estimativa identificada e o resultado de suficiência inconclusivo sem a descarga. [Reprodução](./reproducoes/tecnica.py) | Só marcar OK com descarga informada ou calculada. Exibir o resultado condicionado à premissa como estimativa. |
| Alta | C4 — Um preço com BDI em branco pode excluir um item da conferência silenciosamente. | `sei_orcamento.py:336–375` | XLSX com quantidade 2, unitário R$ 100, BDI 20% e parcial R$ 240. Com H9 literalmente vazia, o retorno contém 0 itens e nenhum achado em H9. Preenchendo H9 com 120, retorna 1 item de R$ 240. A proteção anterior para fórmulas pendentes funciona por tipo de célula e não alcança o branco literal. [Reprodução](./reproducoes/tecnica.py) | Identificar linha de serviço pelo conteúdo do item e sinalizar as células obrigatórias faltantes antes de descartá-la do cálculo. |
| Média | C3 — O resumo CAD usa a corda para a área de um contorno mesmo quando o perímetro já considera o arco. | `sei_dwg.py:394–396,471–475,578–591,858–861` | DXF em metros com retângulo de 4 × 2 m e um lado de 4 m substituído por semicírculo externo. O perímetro considera o arco e dá 14,2832 m. A área no resumo é 8,00 m². Retângulo mais semicírculo dá 8 + 2π = 14,2832 m². O roteiro usa o resumo para cotejar as áreas com os quadros. [Reprodução](./reproducoes/tecnica.py) | Somar as contribuições algébricas dos segmentos circulares à área do polígono ou aproximar os arcos com tolerância explícita e aplicar a área à geometria resultante. |
| Média | C5 — Um quadro de quatro blocos com dois valores faltantes pode adotar os dois BDIs residuais como oficiais. | `sei_bdi.py:35–60,106–124` | Quatro rótulos de BDI, com fatores residuais de 1,91 e 1,81 e os valores do 2º e 4º blocos vazios. O leitor reduz o quadro a dois valores, aceita 91% e 81% e a conferência desses mesmos números retorna lista vazia. Esperado diagnóstico de quadro incompleto. [Reprodução](./reproducoes/tecnica.py) | Reconhecer o layout pela quantidade e posição dos rótulos. Validar os valores nas posições que efetivamente representam BDI de obra e reduzido. |

## Sugestões não obrigatórias

- Configurar a descoberta de testes para receber o caminho do acervo de integração por parâmetro. Isso permite executar a suíte local com uma fixture controlada e ativar a integração com o acervo de forma deliberada.

## Suspeitas não confirmadas

- Chamadas longas ou iniciadas em paralelo podem atravessar o teto antes da próxima medição. O teste isolado confirma o bloqueio no despacho quando a leitura recente já está no teto. O consumo de uma noite completa e a latência real entre medições ficaram sem validação.
- O carregamento efetivo das negações do Claude e a configuração do proxy em produção ficaram sem verificação dinâmica. A existência dos padrões e as decisões no código do painel e portal foram verificadas localmente.

## O que conferiu

### Instruções recebidas por unidade

Usei o manual comum com cada perfil e os comandos de triagem, análise completa, minuciosa, revisão e redação. Para GERAAM, incluí medição. Segui as referências no clone para regras, roteiros e checklists e conferi os nomes dos comandos usados por `instrucao_de`. A conferência dos exemplos locais de redação se limita às referências no material versionado.

| Unidade | Resultado da simulação |
|---|---|
| GEREST | A análise de projeto recebe a regra do art. 23 e os roteiros de projeto, com as duas instruções incompatíveis acima. Na redação, o perfil e o comando preservam o padrão GEREST e a numeração própria. |
| DIRPPO | O perfil distribui os itens entre gerências e prevê o despacho consolidado quando os subsídios chegaram. O formato Da/Para/Processo/Assunto prevalece. Para projeto analisado da sua competência, os comandos usam a regra comum de cálculos. |
| GERCON | O perfil define classes próprias e `demanda.escopo`. Os dois ramos de triagem já apontam para as leituras iniciais do roteiro de contratação. A redação de despacho recebe o bloco Da/Para e o fecho do perfil. |
| GERAAM | O perfil define classes próprias e a conferência de medição. O comando encontra o parágrafo “Medição” em “Conferências da unidade” e pede comparar valores contratuais, acumulados e saldo. O despacho segue o formato do perfil. |

Conferi a regra de competência parcial, a profundidade de triagem, `competencia_gerest`, `documento_gerest` e `alertas` no esquema, a barreira textual para documentos e as regras geradas de `deny Edit` para manual, perfis e diretórios de instruções. A montagem dos argumentos retornou o perfil correto nas quatro unidades em contextos locais. Consultei a seleção da unidade no roteador, na fila do Pergunte e nas rotinas por unidade. O campo `alertas` segue gravado, conforme a limitação conhecida de exibição.

### Programação e técnica

- Conferi o bloqueio a 70% no dia e a 90% na rotina noturna com leituras controladas. A virada a 70% foi coberta pelo teste da rodada anterior e a sonda de uso mantém a exceção necessária para renovar a leitura. Examinei a trava da cota, gravações atômicas, trocas de conta e filtros da exportação do dossiê.
- O painel e o portal foram revisados nos caminhos de permissão, sessão, unidade e encaminhamento de IP. Os testes HTTP que exigem sockets locais tiveram erro de ambiente. Em manutenção, confirmei preservação dos arquivos quando a leitura de estado compartilhado falha. O caso B4 diz respeito à suíte.
- Além das contas das reproduções, o volume por semi-distância em 0, 30 e 80 m, com áreas 1, 3 e 5 m², deu 260 m³. Para DN 600 e recobrimento de 1 m fora da via, recalculei a carga de terra de 21,25 kN/m e a carga de ensaio com o fator de equivalência. Testei a inclusão de carga de roda sob a via. Conferi os caminhos de geração de greide e os casos de recobrimento, DNER 667, rede, sarjeta, HUT e CAD da suíte, além dos fluxos de montagem, índices de tabelas, composições e BDI. Uma composição SICRO sintética deu R$ 47,00 por unidade, com R$ 35,00 de execução e R$ 12,00 de material. As contas independentes adicionais estão em [controles.py](./reproducoes/controles.py).
- Consultei os quatro documentos de rodadas anteriores de 22/11 e as seções “Revisão”. Os 18 testes em `test_revisao_codex_2026_11_22_c` passaram. C2 demonstra o efeito no resultado de suficiência que havia sido apontado como possibilidade. C3 trata de área de contorno curvo, além do reparo de comprimento. C4 trata de célula vazia sem fórmula, além do reparo de cache misto.

### Execução e limites

A descoberta com o Python do venv e HOME temporário contabilizou **1.459 testes, 1.399 aprovados, 16 pulados, 42 erros e 2 falhas**. Os erros se dividem em 38 de sockets, três de planilhas dependentes do LibreOffice e um do índice ausente em `test_termo_nome_arvore`. Das falhas, a de recálculo sem cache repete a limitação do LibreOffice registrada na entrega anterior. A de limpeza é B4 e foi confirmada isoladamente.

A descoberta também executou um teste de integração versionado que referencia um acervo por caminho absoluto fora do clone. Ele leu o PDF e as planilhas que usa como fixture durante a suíte. Nenhum dado desse acervo foi incluído nas reproduções ou nos achados. O clone permaneceu limpo no Git. Nenhum arquivo da instalação foi editado e nenhum serviço foi reiniciado. Os casos próprios usaram arquivos sintéticos e substituíram as integrações por mocks.

Para executar as reproduções a partir do diretório do relatório, com o clone em `./repo`:

```bash
home_jasei=$(mktemp -d)
ln -s "$PWD/repo" "$home_jasei/sei_coleta"
mkdir -p "$home_jasei/.config/sei_coleta"
printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$home_jasei/.config/sei_coleta/telegram.json"
for script in reproducoes/*.py; do
  HOME="$home_jasei" PYTHONPATH=./repo /home/gustavo/sei-venv/bin/python "$script" || break
done
```
