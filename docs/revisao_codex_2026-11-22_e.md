ACHADOS: 8

Revisão do Já SEI! versão `2026-11-22.6`, no `main` em `82469585c7ac8867075f5ba452a3a70f6f9883d8`. O último commit trata dos 11 achados da quarta rodada. A instalação tinha uma alteração local preexistente em `.claude/settings.json`; a revisão de código e instruções usou o conteúdo do commit. Os dados das reproduções são sintéticos.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — Uma análise completa com cálculos recebe instruções conflitantes sobre abrir todas as pranchas. | `.claude/commands/analisar-processo.md:5`, `.claude/commands/conferir-calculos.md:8`, `.claude/regras/pranchas.md:3` | Para uma análise completa de pavimentação com memória de cálculo, o primeiro comando manda “grave também `<processo>/calculos_entrada.json` como manda `.claude/commands/conferir-calculos.md`”. O passo 2 do comando referido diz “abra TODAS as pranchas e quadros do projeto, sem limite” e remete a `.claude/regras/pranchas.md`. A regra diz “Não vale para a triagem nem para a análise rápida ou completa”. A cadeia não define se a coleta de cálculos dentro dessa análise ativa a conferência de todas as pranchas. | Enunciar a exceção ou o limite no passo de extração quando chamado pela análise completa. Fixar o conjunto de pranchas a abrir e o registro correspondente nessa modalidade. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — A minuciosa em sequência inicia análise durante a pausa semanal. | `jasei/rotinas.py:397–407,237–256`, `jasei/cota_claude.py:160–165,213–219,596–603` | Com `semanal=pausa` e sem leitura recente da janela, `cota_permite()` recusou. O caminho usado pela sequência chegou uma vez ao `Popen` simulado. Esperado `reservada` com zero tentativas. | Aplicar a pausa semanal e o bloqueio até o reinício antes do subprocesso, preservando as regras de previsão e reserva próprias de cada modalidade. |
| Alta | B3 — A saída textual da minuciosa aparece no pacote que alimenta o avaliador semanal. | `jasei/rotinas.py:272–291,1429–1452,1463–1481,1575–1578,1591–1597,1772–1785` | A minuciosa imprime parte da resposta e, quando falha, inclui trecho da saída em `erro`. Simulei os dois registros com um marcador de conteúdo documental. O ZIP real do exportador manteve o marcador em `eventos_7dias.jsonl`, `journal_72h.txt` e `resumo.md`. Esperado preservar os dados operacionais e omitir o conteúdo documental. É um caminho remanescente do saneamento das rodadas anteriores. | Gravar códigos técnicos e metadados operacionais nesse fluxo. Sanear o campo de erro da minuciosa e suas linhas históricas de journal antes de gerar o ZIP e o resumo. |
| Média | B2 — A fila do Pergunte despacha uma pergunta aceita antes da pausa semanal. | `jasei/pergunte.py:79–118,172–181`, `jasei/cota_claude.py:213–216,596–603` | Durante a primeira resposta simulada, a segunda pergunta entrou na fila. Ativei a pausa antes de consumir a fila. `cota_permite()` recusou, mas o consumidor iniciou a preparação da consulta da segunda pergunta. A reprodução foi interrompida por mock antes de montar o comando. Esperado recusar antes da preparação. | Revalidar os bloqueios vigentes no despacho de cada pergunta da fila e devolver o motivo à pessoa que a enviou. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | C1 — Falta de cota de terreno em uma ponta elimina a verificação do recobrimento conhecido na outra. | `sei_calculos.py:516–518,533–577,682`, `sei_tubos.py:62–65` | Trecho sob via, DN 600, parede de 60 mm, fundo 100 m e terreno 101 m em montante. O recobrimento conhecido é 0,34 m. Com o terreno de jusante ausente, a tabela deixou o recobrimento vazio e nenhum aviso saiu. Ao completar a ponta de jusante com 3,00 m de profundidade, a tabela mostrou 0,34 m e o aviso virou VERIFICAR. O dado ausente em jusante não altera a desconformidade comprovada em montante. | Verificar separadamente cada ponta com cota de terreno, marcar a outra como não verificada e distinguir o menor recobrimento conhecido do mínimo do trecho completo. |
| Média | C2 — A substituição de subleito de 1 m pode ser interpretada como 1 cm. | `.claude/commands/conferir-calculos.md:10,20`, `sei_calculos.py:80–112,1565–1581` | CBR original 1,5%, CBR do material substituto 10%, `espessura_substituicao_cm: "1,00 m"` → VERIFICAR com “o projeto substitui 1 cm”. O mesmo dado como `100` não gera esse aviso. Esperado 100 cm nos dois casos, mantendo obrigatória a substituição mínima de 1 m. O comando pede que se preserve a unidade da fonte. | Converter a espessura para centímetros antes de aplicar o limiar e construir a mensagem. Preservar centímetros para números sem sufixo. |
| Média | C3 — A capacidade da boca de lobo fica mil vezes menor se declarada em m³/s. | `.claude/commands/conferir-calculos.md:10,43–45`, `sei_calculos.py:115–117,771–790,797–801` | Sarjeta com duas bocas de lobo. `cap_bl_ls: 60` → 60 L/s por boca; `cap_bl_ls: "0,06 m³/s"` → 0,06 L/s por boca. No cálculo de escape, a dedução passa de 120 L/s para 0,12 L/s e o aviso de escape sobe de 1.268,1 para 1.388,0 L/s. Esperado 60 L/s por boca e escape de 1.268,1 L/s nas duas representações. | Reutilizar `vazao_ls` na leitura da capacidade por boca de lobo. |
| Média | C4 — Canal com vazão negativa gera resultado hidráulico sem aviso. | `sei_calculos.py:1363–1377,1386–1397` | Canal retangular de base 2 m, altura 1 m, Manning 0,020 e declividade 1%. Com Q de −0,5 m³/s, tabela mostra lâmina 0,00 m e velocidade de cerca de −2,88×10¹⁷ m/s, sem aviso. Controle independente com área molhada 1 m² e raio hidráulico 1/3 m dá Q ≈ 2,404 m³/s para lâmina de 0,50 m, reproduzida pelo código. Para a vazão negativa, esperado diagnóstico ao analista e ausência de resultado hidráulico. | Validar vazão e geometria antes de resolver a lâmina e dividir pela área molhada. Manter o diagnóstico do canal na conferência interna. |

## Sugestões não obrigatórias

- Registrar a unidade normalizada junto ao valor nos controles de entrada de cálculo facilitaria identificar em qual campo uma unidade foi descartada.

## Suspeitas não confirmadas

- Não medi o consumo ocorrido entre duas leituras da janela quando chamadas longas se sobrepõem. Os tetos foram conferidos sobre o uso observado e a vigência da leitura.
- A seleção para limpeza e a remoção ocorrem em momentos distintos. Não confirmei uma disputa entre o agendador e a entrada de um processo em outra unidade nesse intervalo.

## O que conferiu

Li as revisões e entregas de 22/11 encontradas em `docs/`, incluindo as notas de revisão posteriores às entregas. O resultado de B3 identifica o caminho de saída da minuciosa que ainda entra no dossiê. Os casos já corrigidos ficaram fora das tabelas de achados.

### A — Contexto recebido por unidade

Simulação estática do `CLAUDE.md`, do perfil e do comando da tarefa, incluindo a leitura das regras e roteiros referidos. Cruzei chamadas de `instrucao_de` com os comandos existentes e verifiquei referências literais e os caminhos de exemplos na instalação por existência.

| Unidade | Contexto obtido |
|---|---|
| GEREST | Perfil delimita estudos, projetos e aprovação. Roteiros de empreendimento conduzem a minuciosa e a revisão técnica. A redação usa atos, exemplos e numeração próprios. |
| DIRPPO | Perfil distingue atribuição da Diretoria e instrução das gerências, e define Da/Para/Processo/Assunto. Análise e revisão recebem o fluxo comum. |
| GERCON | Perfil e roteiro dão classificação, instrução da contratação, escopo de orçamento, regras de preços e exceção de leitura dos documentos de origem na triagem. O comando de redação dá precedência ao perfil no despacho sem modelo. |
| GERAAM | Perfil cobre medição, apostilamento e desapropriação. O comando de medição aponta para o parágrafo de Medição em Conferências da unidade. A redação usa a abertura definida no perfil. |

Conferi a montagem do perfil por unidade, os campos `competencia_gerest`, `documento_gerest`, `alertas`, `demanda.escopo`, profundidade, classificações e os estados de atendimento anterior consumidos pelo resumo. A barreira textual cobre ordens em documentos e anexos. As regras geradas incluem `deny Edit` para o manual, perfis e instruções protegidas. A verificação das negações foi estática e por testes de montagem.

### B — Fluxos e testes

- Conferi os caminhos do teto da janela diurna de 70% e da rotina noturna de 90%, inclusive a virada, a validade da leitura, a reserva da manhã, a minuciosa manual e a leitura de uso no teto. A pausa semanal e a drenagem de fila estão nos achados B1 e B2.
- Conferi o transporte da unidade pela fila do Pergunte e por `em_thread`, a resolução do diretório para o subprocesso e as travas da troca de conta. Conferi a substituição atômica dos JSONs e a preservação de anexos e PDF compartilhados quando outra unidade tem estado ilegível. Os testes de painel e portal que exigem sockets ficaram limitados pelo sandbox.
- A suíte completa executou **1.472 testes em 210,160 s**. Resultado: **1.413 aprovados, 16 pulados, 42 erros e 1 falha**, com os grupos conhecidos de sockets, LibreOffice e ausência de `estado/_tipos_documento.json`. A falha foi o recálculo de fórmulas de XLSX sem cache. O recorte de instruções, cota, unidades e conferência técnica executou **169 testes, 161 aprovados e 8 pulados**. As sete reproduções novas passaram ao confirmar o comportamento descrito nas tabelas.

### C — Contas, orçamento e arquivos reais

- Controles independentes: Manning para tubo PEAD DN 600, n=0,010 e declividade de 1% deu 0,798215 m³/s à seção plena. A carga ABTC de roda isolada para DN 600, diâmetro externo de 0,72 m e recobrimento de 0,50 m deu 60 kN/m. A semi-distância das seções a 0, 30 e 80 m, com 1, 3 e 5 m², deu 260 m³. A figura de perfil de queda de 1 m em 20 m exibiu 5%. A hachura de 100 m² com ilha de 4 m² deu 96 m².
- Conferi por regressões o tratamento da ponta rasa no lançamento, o DNER 667, as pendências internas, a saída desconhecida do reservatório e o contorno curvo em CAD. Conferi também a leitura de fórmulas, títulos de grupo, data-base, preços e composições de referência, deslocamento de fórmulas na montagem e quadros de BDI.
- Nos três `.xls` reais de `modelos/gercon/orcamento/`, abri em leitura o contêiner OLE e confirmei a estrutura BIFF com 20 abas em cada arquivo. A conversão pelo LibreOffice em pasta temporária, inclusive em modo headless sem display, não gerou XLSX. Ficou sem validação integral o resultado do conferidor nesses modelos.
- Em `40_Tabelas Atuais`, executei o leitor de BDI sobre os arquivos das edições reconhecidas. Foram 2 de infraestrutura e 25 de obras civis, todos com quadro reconhecido e zero alertas. Os achados técnicos desta entrega estão no processamento do JSON de cálculos. As correções sugeridas não alteram os leitores de planilha, BDI ou CAD. Não encontrei DWG/DXF em `modelos/`.

### Reproduções

Os scripts verificam a saída observada desta versão. Em um clone com HOME temporário configurado conforme o pedido, a partir do diretório deste relatório:

```bash
HOME="$HOME_TMP" PYTHONPATH=./repo /home/gustavo/sei-venv/bin/python reproducoes/programacao.py
HOME="$HOME_TMP" PYTHONPATH=./repo /home/gustavo/sei-venv/bin/python reproducoes/tecnica.py
```
