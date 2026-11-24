ACHADOS: 3

# Já SEI! · 18ª rodada · 2026-11-23.14

Revisão de `40da73f`, a versão indicada para a 18ª rodada. A cópia local já estava nesse commit e com a árvore de trabalho limpa.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — A conferência avulsa recebe uma ordem de gravar `alertas` sem um destino definido. | `CLAUDE.md:16,19`, `jasei/analise.py:565–566,545–549,652–659`, `.claude/commands/conferir-calculos.md:11,32–41` | A barreira acrescentada por `instrucao_de` manda “registre o fato em "alertas"”. No mesmo pedido, o robô diz “só leia os arquivos e grave `calculos_entrada.json` e `pranchas_conferidas.md` (registro imediato das pranchas)”. O comando diz “Não mexa no `analise.json`” e o esquema de `calculos_entrada.json` não prevê `alertas`. A reprodução gera o pedido efetivamente recebido com as três instruções, para uma avulsa cujo documento já foi sinalizado. [Reprodução](reproducoes_2026-11-23_m/instrucoes.py) | Dar à avulsa um destino explícito para o alerta, com formato e saídas coerentes. Condicionar o reforço do robô ao destino previsto pelo serviço. Manter o tratamento do texto como dado em todos os comandos. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — Uma medição interrompida pode ser anunciada como concluída e entregar arquivo antigo ou rascunho. | `jasei/analise.py:1297–1306,1361–1370,1380–1383` | No caminho real de `conferir_medicao(refazer=True)`, com a chamada externa simulada, saída 1 e arquivo anterior gravado 2 s antes do início → “Concluído” e entrega da conferência anterior. Saída 1 com JSON rascunhado durante a tentativa → “Concluído” e entrega do rascunho. A condição usa a existência e a janela de cinco segundos do mtime e ignora `codigo`. Esperado nos dois casos: informar a falha e preservar a última saída válida, quando houver. A revisão processual usa o mesmo ramo de aceitação. [Reprodução](reproducoes_2026-11-23_m/programacao.py) | Exigir sucesso sem interrupção e nova saída válida da tentativa, sob a trava do processo. Preservar a publicação anterior até aceitar a nova e aplicar o mesmo critério à revisão processual. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | C1 — A inequação Hm recebe OK com o CBR original quando uma substituição está declarada e falta o CBR adotado. | `sei_calculos.py:1690–1696,1804–1822`, `.claude/commands/conferir-calculos.md:25` | Em entrada real, N = 1,1 × 10⁶, CBR original 10%, material de troca 11%, troca de 15 cm e nenhum `cbr_dimensionamento`. CBUQ de 5 cm, base de 17 cm e sub-base de 15 cm dão 42 cm equivalentes. Resultado atual: OK para Hm = 39,0 cm, calculado com o CBR original de 10%. A conta de referência dá 38,96 cm para 10% e 36,59 cm para 11%. A entrada distingue os dois valores e não identifica nenhum deles como o adotado na inequação. Esperado: Hm inconclusivo até identificar o CBR de dimensionamento. Com 11% explicitamente declarado, o controle retorna OK com 36,6 cm. [Reprodução](reproducoes_2026-11-23_m/tecnica.py) | Quando houver substituição informada, usar `cbr_dimensionamento` para concluir Hm. Se faltar, usar o ALERTA de Hm já existente. Continuar verificando separadamente o CBR original e o do material de troca. |

## Sugestões não obrigatórias

- Adotar casos de regressão para os dois desfechos de B1 e para a conferência avulsa com alerta detectado.
- Incluir lado a lado, no teste de pavimentação, o caso sem substituição, o caso com CBR adotado explícito e o caso de C1.

## Suspeitas não confirmadas

- A publicação regenerada do par JSON/XLSX usa dois `replace` seguidos. Uma interrupção entre eles merece um controle de consistência, mas ficou fora dos achados sem perda reproduzida no fluxo normal. Os testes da rodada anterior passaram para versão antiga e regeneração dos arquivos.
- As três planilhas reais `.xls` foram submetidas ao leitor atual. O LibreOffice no sandbox não produziu os `.xlsx` intermediários. A conferência integral dessas planilhas ficou sem validação neste ambiente.

## O que conferiu

- Histórico de achados e entregas de 22 e 23/11, incluindo as decisões nas seções de revisão disponíveis. Para a 17ª rodada, confirmei a autorização de `pranchas_conferidas.md` no manual e em `instrucao_de`, o reaproveitamento da demanda já conferida na rápida da GERCON e a regeneração de JSON/XLSX conforme data e versão. Os quatro testes de `test_revisao_codex_2026_11_23_l.py` passaram.
- Na simulação do contexto de cada unidade, usei manual, perfil e tarefa correspondente. Para GEREST, análise de projeto e minuciosa. Para DIRPPO, distribuição das matérias por competência e redação. Para GERAAM, análise e conferência de medição. Para GERCON, triagem, atualização rápida de orçamento, pré-parecer e orçamento. Cruzei as referências textuais a arquivos com a cópia e a árvore publicada, bem como as saídas pedidas, os bloqueios de edição e a barreira para texto de anexos.
- Examinei a admissão pela cota, o contexto de unidade nos despachos e nas filas, a restauração e gravação dos resultados, o saneamento do dossiê e os caminhos de limpeza, painel e portal. O controle reproduziu o bloqueio diurno em 70% e o noturno em 90%, com admissão a 70% na rotina noturna.
- Reexecutei a conferência atual nas 180 cópias reais de `calculos_entrada.json` localizadas, somente em memória. A comparação com a mudança de C1 alterou uma entrada: Hm passou de OK para ALERTA, com zero pendências antes e depois. As outras 179 entradas conservaram seções e pendências. O resultado novo é coerente com a própria entrada, que traz CBR original e da troca distintos e deixa ausente o CBR adotado. [Comparação com o acervo](reproducoes_2026-11-23_m/acervo.py)
- Rodei `sei_calculos.py --teste`. Os controles independentes deram 228,134 L/s para Manning em DN 400, 120 m³ pela semi-distância e 0,132 m³/s para a descarga por orifício do caso sintético. A suíte exercitou também tubos, desenhos, CAD, limpeza, orçamento, montagem, tabelas, composições e BDI dentro dos limites do sandbox. Em `40_Tabelas Atuais`, o leitor atual reconheceu 33 quadros em 27 arquivos de edições válidas (2 de infraestrutura e 25 civis), sem alertas. C1 atua sobre o JSON já extraído. Nenhuma correção proposta altera leitores de planilha, BDI ou DWG/DXF.
- Suíte solicitada com o Python do ambiente virtual e HOME temporário, link para a cópia e configuração fictícia. Foram 1.572 testes, 1.513 aprovados, 16 pulados, 42 erros e 1 falha. Os erros incluem os bloqueios de socket, a conversão do LibreOffice e `test_termo_nome_arvore`. A falha foi o recálculo de fórmulas sem cache.
- Execute os scripts de `reproducoes/` da raiz desta entrega com `PYTHONPATH=./repo`, HOME temporário preparado como na suíte e `/home/gustavo/sei-venv/bin/python`. Os scripts de instruções e programação substituem as fronteiras externas por simulações locais.
