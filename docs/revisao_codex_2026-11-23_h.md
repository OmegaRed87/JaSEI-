ACHADOS: 6

# Já SEI! · 13ª revisão · 2026-11-23.9

Versão publicada em `main`, commit `72ec818`. Revisão em clone local, com execuções isoladas em HOME temporário.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — A minuciosa de empreendimento e a redação técnica dão duas classificações para a ponta rasa de um lançamento comprovadamente sob o pavimento. | `.claude/commands/analisar-minucioso.md:10,12`, `.claude/roteiros/empreendimento_profunda.md:10`, `.claude/commands/conferir-calculos.md:20`, `.claude/commands/redigir-documento.md:30` | A minuciosa manda ler inteiro o roteiro e aplicar o comando de extração. Para a mesma ponta, o roteiro manda “Na ponta rasa no lançamento, registre ALERTA” e “Sob a via, recobrimento insuficiente é VERIFICAR”. A redação repete “Na ponta rasa no lançamento, registre ALERTA para o analista” e “Sob a via, o recobrimento insuficiente é VERIFICAR”. Na extração a precedência já é explícita: “o resultado é VERIFICAR quando estiver confirmada sob o pavimento e ALERTA nos outros dois casos”. O conflito chega à minuciosa da GEREST e à produção de peça técnica dessa unidade. | Repetir a distinção da extração no roteiro e na redação. Para posição desconhecida, distinguir a ponta de lançamento identificada dos demais trechos. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — Uma minuciosa interrompida deixa insumos de cálculo capazes de alterar a análise restaurada. | `jasei/rotinas.py:280–290,310–353`, `jasei/analise.py:1069–1101,1139–1144` | Uma completa sem pendências é seguida por uma tentativa que grava a entrada de pavimento de outra via, CBR 1%, e um rascunho. Após código −9, a completa volta byte a byte. A consulta seguinte recalcula a entrada sobrevivente e publica duas pendências 🧮 da via da tentativa interrompida na completa. Esperado: preservar as pendências da versão restaurada. A checagem de identidade da 12ª rodada passa porque a consulta começa depois da restauração. [Reprodução](reproducoes/programacao.py) | Preparar os arquivos de cálculo numa área por tentativa. Publicar os insumos da versão aceita sob a trava do processo e manter a conferência vinculada a esses insumos. |
| Alta | B2 — A minuciosa de fundo omite o custo previsto na admissão pelo teto da janela. | `jasei/rotinas.py:404–427,443–453`, `jasei/analise.py:780`, `jasei/cota_claude.py:602–629` | Às 03h, uma leitura marca 89% numa janela com teto de 90%, capacidade estimada em 100 e custo típico de 4 para minuciosa. A admissão com a previsão recusa 93%. A minuciosa contínua chama a criação do processo mesmo assim, pois consulta a cota sem passar a previsão. A criação foi interceptada por mock. [Reprodução](reproducoes/programacao.py) | Passar `custo_previsto("minuciosa")` à checagem do fundo, como faz o executor comum, e aplicar a checagem perto do lançamento. |
| Média | B3 — A conferência avulsa grava a cobertura de pranchas, mas perde essa informação nas saídas entregues. | `.claude/commands/conferir-calculos.md:11`, `sei_calculos.py:2064–2085,2169–2182`, `jasei/analise.py:1110–1151` | A entrada registra a folha 2/2 como “não verificada”, com motivo “Página ausente da fonte local”. A conferência gerada, o resumo de envio e o XLSX omitem a folha e a causa. Esperado: o analista recebe a lacuna registrada pela extração. A gravação corrigida na 10ª rodada funciona até o arquivo de entrada. [Reprodução](reproducoes/programacao.py) | Carregar e entregar a cobertura com totais e identificação das folhas indisponíveis. Atualizar a leitura das conferências em cache para recuperar a cobertura quando a entrada correspondente ainda existir. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | C1 — Um PV terminal é tratado como lançamento só por estar menos profundo que o PV a montante. | `sei_calculos.py:486–519,2051–2061`, `.claude/commands/conferir-calculos.md:20` | PV1 → PV2, DN 600, parede de 60 mm, profundidades 2,00 m e 1,00 m. O recobrimento a jusante é 1,00 − 0,60 − 0,06 = 0,34 m. Com posição desconhecida e sem indicação de lançamento, o resultado é “na chegada ao lançamento (PV2)”, ALERTA, sem pendência de recobrimento. Esperado: VERIFICAR por posição desconhecida. Nos controles, o destino LANÇAMENTO conserva ALERTA com posição desconhecida, e `fora_da_via: false` conserva VERIFICAR. [Reprodução](reproducoes/tecnica.py) | Exigir evidência do lançamento antes de aplicar a regra de sua ponta. Usar a regra geral de recobrimento para PV terminal comum. |
| Média | C2 — A notação científica de N perde a mantissa e reprova o tráfego de uma via que passa pelo critério. | `sei_calculos.py:1567–1576,1654–1667`, `.claude/commands/conferir-calculos.md:14,24` | Para arterial pesada com `N: "5,10E+06"`, a expressão reconhece apenas o sufixo “10E+06” e produz 1.000.000, VERIFICAR. A conta independente dá 5,10 × 10⁶ = 5.100.000, acima do mínimo de 5.000.000. O mesmo projeto com N numérico de 5.100.000 dá OK. É a notação científica usual de uma memória de pavimento e o comando pede copiar os valores. [Reprodução](reproducoes/tecnica.py) | Reconhecer a notação E sobre o valor inteiro antes da forma com multiplicação explícita por 10. Testar a vírgula e o ponto decimais com mantissa terminada em 10. |

## Sugestões não obrigatórias

- Incluir a origem da medição de capacidade da janela no diagnóstico local da cota para facilitar a auditoria das previsões.

## Suspeitas não confirmadas

- A checagem de cota e a contabilização ocorrem em momentos distintos. Examinei a possibilidade de duas admissões concorrentes contarem a mesma folga. A reprodução de cota deste relatório demonstra a omissão da previsão no fundo. O efeito combinado de duas chamadas simultâneas ficou sem reprodução representativa.
- A qualidade dos valores recalculados em XLS pelo LibreOffice ficou sem confirmação neste ambiente. Os três modelos instalados foram encontrados e testados individualmente com saída e perfil temporários. Nenhum gerou XLSX.

## O que conferiu

- Li os relatórios e entregas de 22 e 23/11, incluindo as seções de revisão, e comparei as correções das rodadas 9–12 com o código publicado. Os 27 testes focados dessas quatro rodadas e o teste legado de hardlink passaram.
- **A · Contextos de instrução.** Cruzei o manual, o perfil-modelo, os quatro perfis ativos, regras, roteiros e os comandos chamados pelo robô. Simulei a minuciosa e a redação de projeto da GEREST, a consolidação por competência e a redação da DIRPPO, a conferência de medição da GERAAM e a triagem, os roteiros de orçamento e os atos contratuais da GERCON. Conferi os caminhos literais nos 40 arquivos de instrução contra o clone e o acervo instalado. Revisei o esquema de análise, os campos legados de competência e situação, a cobertura de pranchas, o destino `analises_docs/NNN.json` para alertas do documento e a barreira textual e as regras geradas de `deny` para edição.
- **B · Versões, filas e cota.** Verifiquei a restauração de análise ausente, raiz não objeto e rascunho vazio, a proteção da publicação concorrente, o descarte de aplicação iniciada antes de a análise mudar, o vínculo unidade–processo da fila ao ocupar a tarefa, a propagação de unidade para threads e o filtro de candidatas nos dois planos. Conferi a transição de prévia para original, o reaproveitamento por hardlink e `--integral` no preparo avulso. Cobri a leitura de cota envelhecida, sonda, aviso único por janela, consumo posterior à leitura, reserva e pausa semanal. Examinei os filtros do dossiê, as gravações atômicas, a elegibilidade da limpeza e as rotas de dados do painel e do portal por leitura e testes locais.
- **C · Contas e regressões.** Recalculei Manning para DN 600 PEAD a 1%, com n = 0,010 (0,798215 m³/s), sarjeta a 1% longitudinal e 3% transversal com lâmina de 0,15 m (408,571 L/s), recobrimento e volume por semi-distância (260 m³). Rodei 178 testes técnicos focados, com 170 aprovados e oito pulados. O recorte incluiu desenho, carga ABTC, DXF, BDI, composições, índices de preços e montagem. Cobri HUT de 1.440 min, PS-2, dissipador condicional, equivalência L/s e m³/s nos cinco chamadores, DN, espessuras e patamar mínimo. Confirmei o alerta de suficiência do reservatório sem TR para o caso com volume acima do mínimo. Para CBR conferi 1,5% original com 9% de troca e 80 cm de substituição (usa 9% no dimensionamento e mantém a exigência de 1 m), 8% original com troca de 12% (usa 8%), 6% original com troca de 7% (usa 6%) e o campo explícito de 12% (usa 12%).
- **Arquivos reais.** A leitura com o módulo do projeto encontrou 29 quadros em 25 arquivos de BDI civil e quatro quadros em dois arquivos de infraestrutura, em 14 edições, sem alertas. Os três XLS de orçamento e memorial estão no acervo instalado; a conversão falhou neste sandbox. C2 é do analisador de números no JSON de pavimento, fora dos leitores de XLS de orçamento, BDI e DWG/DXF. As correções sugeridas preservam os resultados desses leitores. Nenhum achado depende da leitura de células ou de CAD real.
- **Suíte completa.** `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests` executou 1.546 testes em 239,091 s. Foram 1.487 aprovados, 16 pulados, 42 erros e uma falha. O padrão coincide com o documentado na entrega da 12ª rodada: 38 erros de socket, três erros de orçamento, um erro em `test_termo_nome_arvore` e uma falha no recálculo de XLSX sem cache.
- O clone ficou sem mudanças versionadas. Os ensaios de publicação e de cálculo usaram dados sintéticos, e a tentativa de lançamento da minuciosa foi simulada. A revisão ocorreu sem operação dos serviços reais.

### Executar as reproduções

Na raiz da entrega, com o clone em `./repo`:

```bash
rev_home=$(mktemp -d)
ln -s "$PWD/repo" "$rev_home/sei_coleta"
mkdir -p "$rev_home/.config/sei_coleta"
printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$rev_home/.config/sei_coleta/telegram.json"
export HOME="$rev_home" PYTHONPATH=./repo PYTHONDONTWRITEBYTECODE=1
/home/gustavo/sei-venv/bin/python reproducoes/programacao.py
/home/gustavo/sei-venv/bin/python reproducoes/tecnica.py
```
