ACHADOS: 3

# Já SEI! · 12ª revisão · 2026-11-23.9

Base `main` em `2a1fa95`, com as correções da 9ª, 10ª e 11ª rodadas presentes na cópia de trabalho.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | A1 — A instrução de extração faz a verificação da substituição de 1 m usar o CBR do material substituto no lugar do CBR do subleito original. | `.claude/commands/conferir-calculos.md:24`, `.claude/roteiros/empreendimento_profunda.md:6`, `sei_calculos.py:1674–1696` | O roteiro manda gravar os dados “exatamente como manda `.claude/commands/conferir-calculos.md`”. O comando diz “CBR do subleito é o de projeto (o adotado no dimensionamento)” e pede `cbr_substituicao` e `espessura_substituicao_cm` quando houve substituição. Na minuciosa da GEREST, se a sondagem traz 1,5% e o memorial dimensiona com 8% após substituir 90 cm, seguir o comando dá `cbr_subleito=8`, `cbr_substituicao=8` e `espessura_substituicao_cm=90`. A saída dá OK no suporte e omite o DNER 667. Com 1,5% em `cbr_subleito`, a rotina usa os 8% do substituto no dimensionamento e gera o VERIFICAR de 1 m. [Reprodução](reproducoes/tecnica.py) | Definir `cbr_subleito` como o CBR do subleito antes da substituição, quando ela ocorrer. Dizer onde extrair o CBR do substituto e como registrar que o original ficou indisponível. Se o projeto distinguir outros valores para dimensionamento, nomeá-los separadamente. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — Uma consulta em espera pela trava pode recolocar pendências de cálculo antigas na minuciosa recém-publicada. A correção B2 da 11ª rodada preserva o texto da análise nova, mas ainda permite misturar versões. | `jasei/analise.py:1069–1095,1127–1148`, `jasei/rotinas.py:377–394,463–467` | A consulta avulsa lê a conferência antiga antes de esperar a trava. Enquanto detém a trava, o publicador grava a minuciosa e aplica a conferência nova. Ao obter a trava, a consulta relê a minuciosa, remove as pendências 🧮 novas e insere as antigas. Obtido `minuciosa ["nova análise", "🧮 antiga"]` × esperado `minuciosa ["nova análise", "🧮 nova"]`. A mesma mesclagem também atualiza avisos internos e metadados de cálculo. O teste da 11ª rodada troca apenas a análise durante a espera, mantendo a mesma conferência. [Reprodução](reproducoes/programacao.py) | Ler ou recalcular a conferência dentro da mesma trava usada para reler e atualizar a análise. Manter o caminho dos chamadores que já detêm a trava e testar a troca das duas versões durante a espera. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | C1 — Sem TR de projeto, o reservatório ainda recebe OK de volume com base numa estimativa para o TR mínimo. A correção C2 da 11ª rodada alcançou o item de período de retorno. | `sei_calculos.py:884–905,967–995` | Área 20 ha, C pós 0,60, tc 15 min, Kc 1,10, saída de 0,15 m³/s e volume declarado de 12.000 m³. A varredura independente dá 11.401,9 m³ para TR de 20 anos e 13.253,0 m³ para TR de 50 anos. Sem TR informado, o robô dá ALERTA no período e OK no volume. Os controles com TR declarado dão OK no volume para 20 anos e VERIFICAR para 50. A suficiência para o TR adotado é inconclusiva na primeira entrada. [Reprodução](reproducoes/tecnica.py) | Manter a estimativa para o TR mínimo e condicionar a conclusão positiva à identificação do TR de projeto. Uma deficiência que já exista no mínimo pode ser apontada como tal. |

## Sugestões não obrigatórias

- Incluir nos testes da minuciosa uma conferência nova que seja gravada enquanto uma consulta aguarda a trava, além do teste que troca apenas o JSON da análise.
- Exercitar o contrato de extração com casos em que o memorial distingue o CBR original, o CBR substituto e o valor adotado para dimensionar o pavimento.

## Suspeitas não confirmadas

- A guarda de `AnaliseVigente` preserva publicações concorrentes com quatro rótulos explícitos de profundidade. `sei_resumo.profundidade_de` também reconhece análises legadas sem esse campo. Ficou sem confirmação um produtor atual que publique o formato legado simultaneamente com uma minuciosa.
- A conversão real dos três XLS do acervo GERCON falhou no sandbox. A leitura das células pelo fluxo normal, incluindo os títulos de grupo, ficou sem verificação nesta execução.

## O que conferiu

- Cruzei os relatórios e as entregas anteriores de 22 e 23/11 com o diff e as regressões das três últimas rodadas. Os 24 testes focados da 9ª, 10ª e 11ª rodadas passaram em HOME temporário. As duas reproduções acima exercitam saídas que esses testes deixam passar.
- A suíte completa executou 1.543 testes em 260,548 s, com 1.484 aprovados, 16 pulados, 42 erros e uma falha. Os 43 resultados divergentes coincidiram por nome e tipo com a entrega da 11ª rodada, incluindo os casos de socket, LibreOffice e `test_termo_nome_arvore`.
- Simulei por leitura o contexto comum com os quatro perfis. Na GEREST, o roteiro de empreendimento aciona a extração de cálculo. Na DIRPPO, o roteiro comum se aplica às disciplinas da competência da unidade. Na GERAAM, a medição remete às conferências do perfil. Na GERCON, triagem de demanda de orçamento e redação consultam o roteiro e os guias contratuais correspondentes. Chequei a existência dos caminhos literais para arquivos de instrução, normas e modelos, incluindo o acervo local complementar. Verifiquei a barreira comum contra ordens em documentos, o destino de `alertas` na análise de documento e as entradas `deny` de Edit para os arquivos protegidos. O teste avulso confirma `--integral` e o registro de pranchas em `calculos_entrada.json`. Redação e roteiro mantêm o recobrimento fora da via como atenção e a biblioteca autoriza citar o acervo local no trecho efetivamente disponível.
- As regressões focadas cobriram a restauração de `{}`, arquivo ausente e raiz não objeto, a identidade de prévia e original e o reaproveitamento por hardlink. Também cobriram o filtro de candidatas por unidade e processo, inclusive desde a ocupação manual, a leitura antiga da cota com sonda e aviso único por janela e o bloqueio por consumo posterior e custo previsto. Com leituras de 45 minutos da mesma janela, a admissão passou a 69% e bloqueou a 70% de dia, passou a 89% e bloqueou a 90% à noite. Examinei os caminhos de publicação, as filas e o contexto das threads, o saneamento do dossiê e a seleção de limpeza noturna.
- Na técnica, os controles focados cobriram HUT com 1.440 minutos, registro de PS-2, tipos condicionais de dissipador, equivalência L/s e m³/s nos cinco chamadores, DN de lançamento, espessura em cálculos e desenho e detecção de patamar mínimo. A validação do CBR e do reservatório incluiu os controles numéricos nas reproduções. Para DN 600 e parede estimada de 60 mm, a profundidade de 1,30 m na ponta de jusante deu recobrimento de 0,64 m. O resultado foi ALERTA com posição desconhecida ou fora da via e VERIFICAR com `fora_da_via=false`. Os apontamentos internos de bueiro, dissipador, canal e lençol foram conferidos no filtro de exportação de pendências.
- Os controles independentes deram 0,798215 m³/s para PEAD DN 600 a 1% com n = 0,010, 408,571 L/s para a sarjeta triangular com lâmina de 0,15 m, declividade longitudinal de 1%, caimento transversal de 3% e n = 0,016, 60 kN/m de carga de roda sobre DN 600 com recobrimento de 0,50 m e 260 m³ por semi-distância nas estacas 0, 30 e 80 m com áreas de 1, 3 e 5 m². Os quatro valores coincidiram com o código.
- Usei os XLS reais instalados em `/home/gustavo/sei_coleta/modelos/gercon/orcamento/`, ausentes da cópia em `repo/`. O leitor tentou converter os dois orçamentos e o memorial com perfil e destino temporários. Para o BDI real, li 29 quadros em 25 arquivos civis e quatro quadros em dois arquivos de infraestrutura, distribuídos em 14 edições, sem alerta do leitor. As correções sugeridas atuam na extração de CBR, na consistência das versões da conferência e na classificação do volume. Elas não alteram os leitores de XLS, DWG/DXF ou BDI.

### Como executar as reproduções

A partir da pasta que contém `repo/` e `reproducoes/`:

```bash
casa_revisao=$(mktemp -d)
ln -s "$PWD/repo" "$casa_revisao/sei_coleta"
mkdir -p "$casa_revisao/.config/sei_coleta"
printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$casa_revisao/.config/sei_coleta/telegram.json"
for roteiro in reproducoes/programacao.py reproducoes/tecnica.py; do
    HOME="$casa_revisao" PYTHONPATH=./repo PYTHONDONTWRITEBYTECODE=1 \
        /home/gustavo/sei-venv/bin/python "$roteiro"
done
```
