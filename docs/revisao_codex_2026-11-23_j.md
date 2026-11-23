ACHADOS: 6

# Já SEI! · 15ª revisão · 2026-11-23.11

Revisei `fd99916`, a versão indicada para esta rodada, e usei `0e31db7` como base de comparação da 14ª. O checkout local já estava no commit em revisão. O projeto instalado e os arquivos reais foram consultados em leitura. As reproduções usam dados sintéticos e interceptam as chamadas externas.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — A análise completa solicitada para um processo sem andamento recebe ordens opostas sobre executar a tarefa. | `CLAUDE.md:39–43`, `.claude/commands/analisar-processo.md:1`, `jasei/analise.py:977,1041–1047` | O manual manda «Analise só os processos **novos na caixa** ou **com andamento novo** em `_novidades.txt`» e «"Sem andamento" não se reanalisa». O comando começa «Faça a análise completa do processo $ARGUMENTS seguindo o CLAUDE.md, mesmo que esteja "sem mudança".» O caminho de `/analisar <número>` relê o processo e chama a completa mesmo sem mudança. A montagem confirmou o par de instruções para os quatro perfis ativos. [Reprodução](reproducoes_2026-11-23_j/instrucoes.py) | Restringir o filtro de novidades à seleção automática da caixa e explicitar no manual a exceção do pedido de análise de um processo. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — A minuciosa pode substituir uma análise válida por um JSON sem `pedido` e anunciar sucesso. A validação da 14ª rodada só chegou à rápida e à completa. | `jasei/analise.py:980–1008,1278–1284,1313–1315`, `jasei/rotinas.py:358–375,463–474` | Com uma completa vigente e um documento no inventário, a saída simulada termina com código 0 e grava apenas `profundidade: minuciosa` e cobertura coerente de 1/1 documento, sem `pedido`. Obtido `(True, "")` e o pedido anterior some. Esperado rejeitar a gravação e restaurar o arquivo vigente. O mesmo validador atende a minuciosa de fundo. [Reprodução](reproducoes_2026-11-23_j/programacao.py) | Exigir um `pedido` textual preenchido antes de avaliar a cobertura ou mudar o estado da continuação. Na rejeição, restaurar a análise e os insumos. |
| Alta | B2 — A análise rápida recoloca pendências de cálculo que a atualização acabou de retirar. | `jasei/sei_chrome.py:426–429`, `jasei/analise.py:1278–1279,1005–1008,1096–1113`, `.claude/commands/atualizar-analise.md:5` | A completa tem pendências 🧮 de pavimento a partir de CBR original de 1,5%. Na rápida, o escritor simulado registra a resposta que trata os itens e grava `pendencias: []`, como permite «marque como atendidas ou repassadas as que o documento novo tratou». A execução devolve sucesso, mas `aplicar_calculos` repõe todas as pendências da conferência anterior e a resposta passa a dizer «Sem pendências» com a lista preenchida. Em `0e31db7`, o ramo da rápida carimbava e entregava essa atualização sem invocar a mesclagem. [Reprodução](reproducoes_2026-11-23_j/programacao.py) | Manter a rápida sob a trava e com validação de publicação nova. Na atualização de situação, preservar a lista revisada e só mesclar cálculos quando houver extração atual compatível com o ato. |
| Média | B3 — A avulsa aceita cobertura integral com folha ausente quando a fonte foi cortada e a linha usa página em vez de carimbo N/total. Correção da 14ª rodada incompleta. | `jasei/analise.py:623–630,1175–1203,1210–1214,1292–1298`, `sei_relatorio_conferencia.py:129–155`, `sei_caixa.py:4129–4141` | Texto da coleta declara «[Desenho/prancha: 1 de 2 folhas]», o inventário contém a imagem da página 1 e a extração declara `integral` com uma única linha, «pág. 1». Obtido «1 de 1 folhas conferidas» e reutilização do cache. Esperado duas folhas registradas, incluindo a página 2 como indisponível com causa enquanto faltar a fonte. O validador da avulsa usa totais escritos nas linhas N/total e as imagens produzidas. A contagem declarada pela coleta já é usada no preparo, mas não chega ao validador. [Reprodução](reproducoes_2026-11-23_j/programacao.py) | Usar a contagem conhecida da fonte também na validação, inclusive o cabeçalho da coleta quando houver prévia. Exigir identificação única de cada folha disponível ou indisponível antes de aceitar ou reutilizar a cobertura. |
| Média | B4 — O Pergunte admite chamada cujo custo previsto ultrapassa o teto diurno. | `jasei/pergunte.py:180–189,266`, `jasei/cota_claude.py:121–125,226–253,618–627` | Às 14 h, janela de 12–17 h com 69% usados, capacidade medida de 100 unidades e mediana de 2 unidades para `pergunta`. O caminho do Pergunte passa pela admissão e começa o preparo. Com a previsão já registrada pelo próprio robô, a mesma checagem recusa 69% + 2 p.p. = 71%. Esperado recusar antes do preparo, pelo teto de 70%. [Reprodução](reproducoes_2026-11-23_j/programacao.py) | Incluir `custo_previsto("pergunta")` na admissão, mantendo a regra de atendimento do Pergunte. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | C1 — Em trecho sem área e com posição desconhecida, o título da fonte ainda pode suprimir a pendência de recobrimento e a carga de tráfego. A 14ª rodada retirou o atalho direto por `sem_area`, mas a localização ainda é inferida por palavras em `fonte`. | `sei_calculos.py:332–354,449–455,475–480,503–505,526–544`, `sei_tubos.py:81–103,116–126`, `.claude/commands/conferir-calculos.md:15,20` | PV1 → PV2, DN 600, terreno e fundo a jusante em 101,00 e 100,00 m, sem área, com Q declarada de 100 L/s e posição desconhecida. A fonte é «Memorial da rede e do lançamento, tabela de PV». O recobrimento é 1,00 − 0,60 − 0,06 = 0,34 m. Obtido ALERTA e 15,9 kN/m. Esperado VERIFICAR e 70,7 kN/m com tráfego estimado, pois o título cita um lançamento sem localizar o trecho entre PVs. No acervo, limitar a inferência pelo título nesses trechos alterou 16 linhas em nove entradas: 16 recobrimentos passaram de ALERTA para VERIFICAR e as 16 cargas aumentaram. Nas classes estimadas, 14 passaram de PA1 para acima de PA4 e duas de PA2 para PA4. Os totais contam cópias de entrada. [Reprodução e comparação](reproducoes_2026-11-23_j/tecnica.py) | Para trechos sem área, usar a localização explícita ou evidência que identifique o trecho, como destino ou descrição de sua posição. Tratar como sob a via quando a posição permanecer desconhecida, mantendo a regra própria da ponta rasa no lançamento identificado. |

## Sugestões não obrigatórias

- Registrar na ficha da conferência a evidência usada para distinguir trecho sob a via de trecho fora da via. Nos 16 casos reais alterados pela simulação, a planta ainda é necessária para confirmar a posição e a classe que de fato se aplica.
- Aproveitar a identificação de revisão do acervo para testar, no Raspberry Pi, a leitura integral dos três XLS e repetir a comparação dos títulos de grupo com o recálculo disponível.

## Suspeitas não confirmadas

- A admissão simultânea de pergunta e análise de fundo pode usar a mesma folga da janela. B4 é sequencial e comprova a previsão omitida no Pergunte. O efeito de duas admissões concorrentes sobre o consumo ainda precisa de medição.
- A leitura de resultados e fórmulas dos três XLS reais ficou sem validação neste sandbox. As três cópias locais falharam na conversão pelo LibreOffice com perfil temporário.

## O que conferiu

- **Histórico e 14ª rodada.** Cruzei as revisões e entregas de 22 e 23/11, incluindo os ajustes registrados nas seções de revisão sobre orçamento e BDI. Comparei a mudança de `0e31db7` para `fd99916`. O trecho de execução e publicação da rápida, completa e minuciosa em `analisar_processo_agora` usa a trava por unidade e processo, com a opção para chamadores que já a detêm. `tarefa_claude` encaminha as saídas `analise.json` ao executor comum. A completa tem os controles de sucesso, mudança do arquivo e `pedido`, além de restauração dos insumos nas regressões. A minuciosa ainda aceita B1 e o novo caminho da rápida introduz B2. A avulsa invalida cache limitado, legado ou anterior à coleta e registra indisponibilidade no caso nominal testado. B3 reproduz uma lacuna no cálculo da cobertura esperada.
- **A.** Revisei os 40 arquivos do escopo. Cruzei 137 referências literais e verifiquei no acervo instalado os cinco caminhos de exemplos que estavam ausentes no clone. Montei 16 combinações dos quatro perfis com completa, rápida, minuciosa e redação. Conferi o esquema da análise, a seleção do perfil, a barreira de conteúdo e as regras geradas de `deny` para edição do manual, regras e perfis. A instrução de abrir imagem DWG quando a mesma folha não existir em PDF ou estiver ilegível ficou centralizada em `pranchas.md:8`, com remissão do roteiro em `empreendimento_profunda.md:23`.
- **B.** Examinei o teto de 70% e 90%, a previsão de custo nos caminhos comum e de fundo, os bloqueios de semana e janela e a propagação da unidade nas filas e threads. Conferi a persistência da análise, o saneamento do journal para o dossiê, as proteções da limpeza de anexos compartilhados e as rotinas de acesso do painel e de recebimento/conclusão do portal. A validação por HTTP local ficou limitada pelos testes de socket bloqueados no sandbox.
- **C.** Recalculei Manning em tubo cheio DN 600, PEAD com n = 0,010 a 1% (0,798215 m³/s), sarjeta triangular com guia, lâmina de 0,15 m, inclinações de 1% e 3% e n = 0,016 (408,571 L/s), volume pela semi-distância em três estações (210 m³) e unitário de R$ 123,45 com BDI de 25,5% (R$ 154,93 após arredondamento). Cruzei os testes de DNER, drenagem, terraplenagem, desenhos, tubos, CAD, orçamento, montagem, tabelas, composições e BDI. Em memória, a conferência atual processou 180 entradas reais com 4.105 linhas de rede e zero falhas de seção. A comparação de C1 alterou a classificação e a carga em 16 dessas linhas, sem presumir que os projetos reais confirmem a localização.
- **Arquivos reais.** Rodei o leitor de BDI vigente em 14 edições. Foram 29 quadros em 25 arquivos civis e quatro quadros em dois arquivos de infraestrutura, sem alertas. Dos três XLS de `modelos/gercon/orcamento`, nenhum converteu no ambiente de teste. Os 217 resumos CAD consultados na caixa têm linha de imagens e ao menos uma imagem associada. As correções propostas preservam os leitores de DWG/DXF, XLS e BDI. B3 muda a validação e a publicação da cobertura de folhas usando o inventário e o texto já produzidos pela coleta.
- **Suíte.** Executei 1.558 testes em 233,821 s, com 1.499 aprovados, 16 pulados, 42 erros e uma falha. Os 43 nomes coincidem com a entrega da 14ª rodada. São 38 erros de socket, três erros de orçamento dependentes de conversão/recálculo, o erro conhecido de `test_termo_nome_arvore` e a falha em fórmulas sem resultado gravado. Em execução separada, as 73 regressões das rodadas de 23/11 passaram, incluindo as cinco da 14ª. O checkout ficou sem alterações versionadas.

### Como reproduzir

Na pasta deste relatório, com `./repo` no commit `fd99916`:

```bash
rev_home=$(mktemp -d)
ln -s "$PWD/repo" "$rev_home/sei_coleta"
mkdir -p "$rev_home/.config/sei_coleta"
printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$rev_home/.config/sei_coleta/telegram.json"
export HOME="$rev_home" PYTHONPATH=./repo PYTHONDONTWRITEBYTECODE=1
/home/gustavo/sei-venv/bin/python reproducoes/instrucoes.py
/home/gustavo/sei-venv/bin/python reproducoes/programacao.py
/home/gustavo/sei-venv/bin/python reproducoes/tecnica.py
find /home/gustavo/sei_coleta -name calculos_entrada.json -type f |
  /home/gustavo/sei-venv/bin/python reproducoes/tecnica.py --acervo
```
