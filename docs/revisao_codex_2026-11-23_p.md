ACHADOS: 4

# Já SEI! — 21ª rodada de revisão

Versão 2026-11-23.17, commit `ab4f01f`. Esta é a versão indicada para a 21ª rodada e confirmada tanto no projeto original quanto no clone.

## A. Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
| --- | --- | --- | --- | --- |
| Média | **A1 — Responder automático indica uma lista oficial ausente da pasta ativa de três unidades.** | `.claude/commands/redigir-documento.md:14`, `jasei/redacao.py:259`, `jasei/redacao.py:275`, `jasei/nucleo.py:357`, `jasei/analise.py:220` | O comando recebido diz «senão, um tipo da lista oficial do SEI em estado/_tipos_documento.json (procure com grep» e, na linha 15, «Grave o nome exato da lista em "tipo_sei" e em "tipo"». A minuta repete o mesmo caminho relativo no campo `tipos_sei`. Na simulação com os quatro perfis, o caminho resolve em GEREST e está ausente no diretório de trabalho de GERCON, GERAAM e DIRPPO. O arquivo oficial existe na raiz global, que o robô já disponibiliza como diretório adicional. O ramo sem modelo aplicável precisa dessa lista para escolher o tipo exato. [Reprodução](reproducoes_2026-11-23_p/tipos_documento.py) | Grave o caminho absoluto de `ARQ_TIPOS_DOCUMENTO` no campo `tipos_sei` e mande consultar esse campo no comando. |

## B. Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
| --- | --- | --- | --- | --- |
| Alta | **B1 — Ajustar minuta pode entregar e deixar vigente um texto de uma execução que falhou.** | `jasei/redacao.py:229`, `jasei/redacao.py:233`, `jasei/redacao.py:236`, `jasei/redacao.py:240` | No fluxo `processar_minuta`, a minuta continha «Texto vigente». O executor simulado gravou «Trecho da tentativa incompleta» e retornou código 1. O robô persistiu o trecho como rascunho, anunciou «Texto pronto. Confira abaixo.» e chamou a entrega uma vez. Esperado após falha: preservar a minuta vigente, informar a falha e fazer zero entregas. [Reprodução](reproducoes_2026-11-23_p/redacao_interrompida.py) | Capture o arquivo com `SaidaVigente` antes da chamada e passe a captura ao executor. Confirme o término e valide a nova saída antes de aceitar os campos ou chamar a entrega. Preserve o caso previsto pelo comando em que o executor conclui com texto vazio e explica por que não há resposta a redigir. |
| Média | **B2 — Classificar anexos aceita a classificação produzida antes de uma falha.** | `jasei/processo_novo.py:479`, `jasei/processo_novo.py:483`, `jasei/processo_novo.py:486`, `jasei/processo_novo.py:491` | No fluxo `classificar_novo`, um PDF já estava classificado como «Planta». O executor simulado gravou «Ofício» e retornou código 1. A contagem bateu com a quantidade de anexos, então o robô persistiu «Ofício» e anunciou «Concluído». Esperado: preservar «Planta» e informar a falha. [Reprodução](reproducoes_2026-11-23_p/classificacao_interrompida.py) | Valide o desfecho da chamada e a atualização do arquivo antes de aceitar a lista. Restaure o estado vigente em caso de falha ou interrupção. Se for a primeira classificação, use a alternativa pelo nome do arquivo com o aviso que o fluxo já prevê. |

## C. Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
| --- | --- | --- | --- | --- |
| Média | **C1 — A vazão de saída do reservatório recebe OK quando a vazão total declarada supera o limite.** | `sei_calculos.py:947`, `sei_calculos.py:954`, `sei_calculos.py:960`, `sei_calculos.py:967`, `.claude/commands/conferir-calculos.md:19` | Caso controlado: área de 26,41 ha, TR de 10 anos, tc de 10,1 min, um orifício de 600 mm, Cd 0,62, profundidade útil de 1,10 m e saída declarada de 2,95 m³/s. A conta independente dá 0,6945 m³/s no orifício e 1,8674 m³/s antes da ocupação. O código emite **OK** para a vazão de saída usando 0,6945 m³/s e, separadamente, **VERIFICAR** pela diferença para os 2,95 m³/s. `qs_proj` é a vazão total segundo o contrato do comando. A condição ocorre em **10 dos 195 arquivos reais** recalculados, com os mesmos três valores. A vazão declarada nesses insumos excede o limite em cerca de 58%, acima da tolerância de 5%. A conferência do orifício faz sentido como estimativa, mas a divergência impede concluir que a saída total atende. [Reprodução e conferência real](reproducoes_2026-11-23_p/vazao_reservatorio.py) | Compare o limite com a vazão total declarada também quando há cálculo pelo orifício. Quando os dois resultados ficam em lados opostos do limite, registre os três valores e marque a saída para verificação até esclarecer qual vazão representa a descarga total. Nos dez arquivos, isso retira o OK de conformidade da saída e explicita o excesso declarado. |

## Sugestões não obrigatórias

- Incluir casos de falha após gravação nos testes de redação e classificação. As reproduções usam os pontos de entrada do robô, com executor e envio simulados.

## Suspeitas não confirmadas

- A validação em disco do pré-parecer depende da restauração em memória se a tentativa falhar. A entrega da 20ª rodada já registra a possibilidade de encerramento abrupto do robô durante a publicação. Nesta rodada foi verificada a recuperação quando o executor retorna, sem simular o encerramento do serviço.
- A conversão dos três modelos reais `.xls` não produziu XLSX neste ambiente. Assim, o resultado do leitor de orçamento nesses modelos ficou sem confirmação nesta rodada. Os achados acima não dependem dessa leitura.

## O que conferiu

- **Histórico e instruções.** Relatórios e entregas de 22/11 e 23/11 até a rodada 20, incluindo as decisões das seções «Revisão (Claude)». Conferi o manual, os quatro perfis e o perfil-modelo, referências a regras e roteiros, campos de saída dos comandos, barreira contra ordens nos documentos e geração das regras `deny`. Para A1, rodei a montagem do comando com cada perfil e verifiquei a resolução do caminho na instalação, sem abrir a lista.
- **Correções da 20ª.** Os quatro testes de regressão passaram. O manual define o destino de `alertas` para JSONs sem o campo. A revisão recebe a chave da remessa, rejeita uma chave divergente e aceita sua omissão conforme a decisão do revisor. O pré-parecer captura o resultado vigente sob a trava e o teste confirma a restauração em caso de falha. A medição rejeita item sem identificação ou com situação fora da lista prevista.
- **Programação.** Conferi a admissão com custo previsto nos tetos de janela de 70% e 90%, a propagação da unidade nas threads, a trava por processo e a publicação das saídas. A suíte também exercitou limpeza, fluxos de múltiplas unidades, painel e portal. O bloqueio de sockets limitou a verificação de integração de painel e portal.
- **Técnica.** Reexecutei o cálculo atual em memória para 195 arquivos reais, deduplicados por caminho físico, e comparei o caso C1 com conta independente. Em casos controlados, conferi Manning em seção circular plena, interpolação do ábaco DNER, volume por semidistância e arredondamento monetário. O autoteste de `sei_calculos.py` passou. A suíte cobriu também desenhos, DWG/DXF, tubos, orçamento, montagem, tabelas e composições. A leitura em modo somente leitura dos arquivos reais de BDI retornou 4 quadros em 2 arquivos de infraestrutura e 29 quadros em 25 arquivos civis, sem alertas do leitor.
- **Suíte integral.** `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, no clone com HOME temporário e Telegram fictício. Dos **1.584** testes, **1.525 passaram**, **16 foram pulados**, **42 deram erro** e **1 falhou**. Os nomes dos testes com erro ou falha coincidem com a linha de base da 20ª rodada: sockets, conversão ou recálculo de XLSX e o índice local ausente no clone usado por `test_termo_nome_arvore`.
- **Reproduções.** Rode cada script de `reproducoes/` com `PYTHONPATH=./repo`, HOME temporário e o Python do projeto. Para incluir a checagem em memória nos dados reais de C1, acrescente `--reais` ao script correspondente. As duas reproduções de execução interrompida usam arquivos sintéticos e substituem o executor, o painel e a entrega. O clone terminou sem alterações no Git.
