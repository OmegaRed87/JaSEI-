ACHADOS: 9

# Já SEI! · 11ª revisão · 2026-11-23.9

Revisão de `repo/` em `main` (`2a1fa95`) com o diff local e os arquivos novos das duas últimas entregas. Reproduções com dados sintéticos em [reproducoes/programacao.py](reproducoes/programacao.py) e [reproducoes/tecnica.py](reproducoes/tecnica.py).

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A conferência avulsa de ligação predial dá duas ordens incompatíveis sobre o JSON. | `.claude/commands/conferir-calculos.md:11,17,30,33–39` | O passo 2 manda “grave a cobertura em "pranchas" de `calculos_entrada.json`, com uma entrada por folha”. O passo 3 diz “Um processo só de ligação predial de águas pluviais tem só "ligacao_predial": true e "lancamentos".” Simulação comum às quatro unidades: uma ligação predial com uma prancha própria deve registrar a folha, mas seguir a segunda ordem literalmente elimina `pranchas`. A frase também omite `processo`, obrigatório no esquema. | Restringir o “só” às seções de cálculo. Explicitar que `processo`, a cobertura de pranchas e os demais campos comuns continuam aplicáveis. |
| Média | A redação manda cobrar recobrimento fora da via e entrega ao analista a decisão de cobrar o mesmo item. | `.claude/commands/redigir-documento.md:30`; `.claude/roteiros/empreendimento_profunda.md:10`; `.claude/commands/conferir-calculos.md:20` | Para um trecho em área verde com 0,80 m, a redação manda “CONTINUE cobrando todos os trechos com menos de 1,00 m” e na mesma linha prescreve “o analista decide se cobra”. O roteiro diz “o item é "atenção" […] mas continua cobrado”, enquanto a extração diz “O recobrimento mínimo de 1,00 m vale sob o pavimento.” Na GEREST, a mesma peça técnica pode receber de partida a cobrança externa que a decisão do dono deixa como atenção. | Alinhar a redação e o roteiro à decisão do dono. Registrar a proteção e a condição fora da via para o analista decidir, preservando o tratamento sob pavimento e a regra da ponta rasa no lançamento. |
| Baixa | A regra de biblioteca afirma que nenhuma NBR existe na árvore e impede usar o acervo que a conferência pede. | `.claude/regras/biblioteca_normas.md:4`; `.claude/roteiros/empreendimento_profunda.md:53`; `normas/biblioteca/abnt_nbr_8890_2020_tubos_concreto.txt:19–39` | “Não há NBR em `normas/`: cite só a que constar dos documentos do processo”. O D23 exige conferir contra “tabela da SEINFRA e NBR 8890/2020” e a regra de citação do roteiro exige fonte aberta (linhas 13–15). O arquivo local existe e contém as classes e a tabela de espessuras. Num processo sem cópia anexada, o texto comum veta recorrer a essa fonte local para a citação exigida. | Listar a NBR 8890 disponível, explicando quando o resumo local sustenta a referência e quando é necessário consultar o texto integral. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | A atualização de pendências de cálculo pode sobrescrever uma minuciosa publicada no mesmo processo. | `jasei/analise.py:1077–1087,1122–1124,1137–1143`; `jasei/rotinas.py:377–397` | `programacao.py`, B2. Começa com completa e conferência em cache. Entre a leitura e a gravação de `aplicar_calculos`, outra publicação troca o arquivo por uma minuciosa com uma pendência nova. A gravação atômica da conferência recoloca a completa anterior e perde a pendência nova. Esperado: a minuciosa continua vigente. O caminho de exibir a conferência existente chama a mesma atualização sem adquirir a trava que o trabalhador de fundo usa. | Serializar a leitura, mesclagem e gravação com a publicação por unidade e processo. Considerar os chamadores que já detêm a trava e reaplicar a mesclagem sobre a versão vigente. |
| Média | O teto da janela desconsidera o consumo que o robô já registrou depois da leitura. | `jasei/cota_claude.py:127–150,204–232,591–623`; `jasei/analise.py:779` | `programacao.py`, B1. Às 14h, janela 12h–17h, capacidade medida de 100 unidades, leitura de 69% às 13h50 e chamada de 2 unidades às 13h55. `fracao_janela` retorna 71%, mas `cota_permite` devolve `(True, "")`. Esperado: bloquear outra chamada comum até a virada ou nova leitura aplicável. A correção da 9ª mantém uma leitura antiga que já bateu o teto, mas deixa passar quando o consumo local posterior faz cruzar o teto. | Usar a última leitura válida da mesma janela acrescida do consumo posterior quando estimável. Aplicar o custo previsto na admissão quando houver capacidade medida. Manter a leitura observada como piso, a exceção da sonda e o aviso único. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | O HUT corta a chuva declarada, calcula outra duração e atribui o resultado à duração original. | `sei_calculos.py:1103–1122`; `.claude/commands/conferir-calculos.md:58–59` | `tecnica.py`, C1. Bueiro, 1 km², CN 86, TR 10 anos, tc 20 min, chuva de 1.440 min, Q declarada de 27,60 m³/s. Com passo de 2,5 min, a convolução independente dá 26,320 m³/s em 576 blocos, diferença de 4,86%, dentro dos 5%. A rotina limita a 144 blocos (360 min), obtém 25,37 m³/s e emite VERIFICAR afirmando que calculou 1.440 min. | Calcular na duração declarada. Se houver limite computacional ou discretização que impeça a comparação, informar a duração efetiva e deixar a comparação inconclusiva. |
| Média | O reservatório dá OK no período de retorno sem o TR adotado. | `sei_calculos.py:874–892` | `tecnica.py`, C2. Área 20 ha, C pós 0,60, tc 15 min, Kc 1,10 e nenhum `T`. Resultado “OK — Kc = 1,10 → T = 20 anos.” Os 20 anos são o mínimo derivado do Kc. Falta o TR do projeto para conferir atendimento. | Usar o mínimo para as estimativas e registrar que o período de retorno adotado ficou sem verificação. |
| Média | Um tubo de concreto com classe PS-2 declarada aparece sem classe. | `sei_tubos.py:48–51,116–127`; `sei_calculos.py:389,677–701,714`; `.claude/commands/conferir-calculos.md:19` | `tecnica.py`, C4. Trecho DN 600, com profundidade de 2,00 m nas duas pontas, `classe_tubo: "PS-2"`. A coluna “Classe do projeto” fica vazia e a seção diz “O projeto não informa a classe dos tubos de concreto.” Esperado: mostrar PS-2, classe prevista no comando e no acervo local para DN 600, e informar separadamente o alcance da verificação para concreto simples. | Preservar a classe declarada e diferenciar falta de declaração de ausência de verificação específica do tipo de tubo. |
| Baixa | A tabela sugere dissipadores adequados com vazão ausente, mesmo quando ela é um limite eliminatório. | `sei_calculos.py:1329–1334,1358–1367,1381–1399` | `tecnica.py`, C3. SAF, velocidade 4 m/s, lâmina 0,20 m, Fr = 2,86, sem vazão. O item corretamente avisa que a verificação é parcial, mas a coluna “Tipos adequados” inclui SAF. Seu limite é 11,3 m³/s. A correção do antigo OK indevido cobre o item de status e deixou a recomendação conclusiva na tabela. | Indicar os tipos condicionais e o dado pendente na tabela. Reservar adequação para tipos com todos os critérios aplicáveis efetivamente conferidos. |

## Sugestões não obrigatórias

- Usar casos de regressão que combinem o JSON sintético com os textos que chegam ao Claude e ao analista. A correção do cálculo pode preservar a conta e ainda deixar uma alegação incorreta na saída.
- Manter uma regressão de orçamento baseada em títulos de grupo e quadros com a mesma estrutura dos arquivos reais já usados como controle pelo mantenedor.

## Suspeitas não confirmadas

- A ressalva de privacidade já indicada nas revisões anteriores continua limitada ao saneamento por campo dos eventos e do journal. Nesta rodada examinei os caminhos e os regressivos sintéticos, sem examinar mensagens ou dossiês reais.
- O teste de restauração revalida a versão antes da troca. Os casos de publicação concorrente cobertos pelos testes passaram. A publicação do B2 ocorre em outro caminho, na mesclagem de pendências, e foi reproduzida separadamente.

## O que conferiu

### Instruções por unidade

| Contexto simulado | Trechos aplicáveis conferidos |
|---|---|
| GEREST | Triagem e completa com as atribuições do art. 23. Minuciosa usa os roteiros de empreendimento e a lista por disciplina. O despacho sem modelo tem formato local. A conferência avulsa e a análise de documento recebem os destinos de saída corrigidos na 10ª rodada, com as ressalvas de A. |
| DIRPPO | Triagem, completa e redação recebem o art. 21, divisão do pedido por atribuição e o formato de despacho do perfil. A completa mantém coleta de cálculo limitada e a minuciosa aplica a regra integral quando pertinente. |
| GERAAM | Competência e redação conforme o perfil, com instruções específicas para medição. As rotas comuns de análise e de documento conservam a unidade do perfil. |
| GERCON | Triagem de orçamento remete ao roteiro próprio e aos documentos iniciais. Conferência e redação usam as regras de contrato, o padrão da unidade e o acervo quando há exemplo. Tipos sem exemplo seguem o padrão geral da unidade. |
| Perfil-modelo | Cabeçalho `Contexto` e instruções de atribuição, normas, atos e conferências para a unidade que vier a usar o perfil. |

- Cruzei `CLAUDE.md`, perfis, regras, roteiros, comandos e `instrucao_de`, incluindo destinos de `analise.json`, `analises_docs/NNN.json` e `calculos_entrada.json`. O esquema da análise de documento inclui `alertas` e a instrução gerada pede o arquivo correto. A conferência avulsa pede as folhas em `pranchas`, com resultado e motivo para indisponíveis. A incompatibilidade específica de ligação predial está em A.
- Verifiquei a barreira contra ordens em documentos e os padrões de `deny` de edição no arquivo de configuração, por inspeção estática. Confirmei no acervo instalado a presença dos quatro exemplos de redação que estão fora do clone de revisão. Conferi as regras sobre IN-01/2024, Apêndice 9, cobertura e continuação conforme as decisões do dono.

### Programação e regressões da 9ª e 10ª rodadas

- Suíte completa com HOME temporário e configuração falsa: 1.534 testes em 228,626 s, com 1.475 aprovados, 16 pulados, 42 erros e 1 falha. Os 43 nomes e resultados de erro/falha coincidem com a lista do sandbox na entrega da 8ª rodada. Incluem os testes dependentes de sockets e LibreOffice e `test_termo_nome_arvore`, que precisa de um arquivo de estado ausente no clone.

- Os 25 testes focados das rodadas 8–10 passaram. Eles cobriram a restauração de `{}`, arquivo ausente e raiz não objeto, a preservação das publicações válidas nos cenários simulados, a troca de fonte prévia/original e o reaproveitamento via hardlink.
- Passaram o filtro por unidade e processo no fundo e em primeiro plano e a ocupação manual desde a releitura, com liberação da chave ao fim. O teste do prompt avulso preserva `--integral` nas novas tentativas. A cota medida antiga acima do teto continua bloqueada na mesma janela e o teste da sonda permite renovar a leitura com aviso único.
- Examinei a seleção de limpeza noturna e seus controles de estado, o saneamento de eventos e de journal no dossiê, o uso de gravações atômicas e os caminhos do painel e portal cobertos pela suíte. Os testes de servidor que precisam abrir socket dependem do ambiente.

### Contas e arquivos reais

- A conversão comum passou com vazões equivalentes em L/s e m³/s nos cinco chamadores da 10ª rodada. Também passaram os casos da 9ª rodada para DN, espessura em cálculo e desenho, vazão de bueiro, patamar mínimo e bordas do patamar.
- Recalculei Manning para PEAD DN 600, n = 0,010 e I = 1% (0,798215 m³/s), sarjeta triangular de lâmina 0,15 m, greide de 1%, caimento transversal de 3% e n = 0,016 (408,571 L/s), carga de roda ABTC para DN 600 a 0,50 m sob via (60 kN/m) e volume por semi-distância em 0/30/80 m com áreas 1/3/5 m² (260 m³). Para N = 10⁶ e CBR 20, a espessura H20 foi 25 cm.
- O recorte técnico de 169 testes cobriu cálculo, desenho, CAD, orçamento, montagem, tabelas, composições e BDI. Foram 161 aprovados e 8 pulados. Em leitura dos arquivos reais de BDI, o leitor reconheceu 4 quadros em 2 arquivos de infraestrutura e 29 em 25 arquivos civis, zero alertas nas 14 edições. Os três XLS instalados no diretório de modelos GERCON foram encontrados. A conversão pelo leitor com perfil e saída temporários retornou erro para os três neste sandbox, então os resultados de suas células ficaram sem verificação. Os achados desta rodada atuam sobre instruções, cota, atualização de análise e conferências hidráulicas/estruturais. Nenhuma correção proposta altera o leitor de XLS, DWG/DXF ou BDI ou a classificação de linhas de orçamento.

### Como executar as reproduções

A partir do diretório que contém `repo/` e `reproducoes/`:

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

As asserções confirmam a saída defeituosa da versão revisada. As gravações da simulação de concorrência ficam em diretório temporário.
