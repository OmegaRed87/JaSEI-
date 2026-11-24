ACHADOS: 2

# Já SEI! — 29ª revisão

Versão 2026-11-23.25, commit `4f0a16d`. As reproduções usam dados fictícios. Os controles do acervo só imprimem contagens e resultados agregados.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — A rápida após a inclusão de um documento pode receber a ordem de abrir um arquivo de análise ausente, embora a coleta tenha preservado a análise anterior. | `.claude/commands/atualizar-analise.md:3`, `.claude/commands/atualizar-analise.md:5`, `.claude/regras/incremental.md:1`, `CLAUDE.md:70`, `sei_caixa.py:3808`, `jasei/sei_chrome.py:401`, `jasei/sei_chrome.py:426` | O botão de rápida aparece depois da coleta do documento recém-produzido. Na primeira coleta do processo no dia, com novo andamento, o coletor copia a análise para `analise_anterior.json` e o resumo manda completá-la. Na mesma pasta, o comando manda “Leia o `analise.json` atual” e prevê “Se não houver análise anterior, faça uma análise padrão curta”. O manual manda seguir a regra incremental e ela diz, com `analise_anterior.json` na pasta, “parta dela”. Na reprodução, a cópia real da rotina deixa apenas `analise_anterior.json`, e o pedido montado pelo robô exige a leitura do arquivo ausente nas quatro unidades. O despacho 001 lido na anterior limita o exame à rede pluvial e sustenta uma pendência de memória de cálculo. O relatório 002 foi reaberto e o despacho 003 é novo. Pela instrução incremental, as duas conclusões anteriores continuam válidas e só 002 e 003 precisam ser lidos. A análise curta a partir da coleta atual perde a base do 001, cujo original está indisponível. O controle reproduz a divergência nas instruções, sem executar o Claude. [Reprodução](reproducoes_2026-11-23_x/contextos.py) | Identificar a fonte no comando. Quando existir análise vigente atualizada na pasta, partir dela. Se a coleta incremental trouxe apenas `analise_anterior.json`, partir desse arquivo e aplicar a regra por documento. Reservar a análise curta para quando ambas as fontes estiverem ausentes ou inaproveitáveis. Gravar em `analise.json`. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | B1 — O ZIP de `/log` e o dossiê semanal exportam contatos pessoais de títulos de documentos baixados. | `jasei/documentos.py:290`, `sei_caixa.py:3972`, `jasei/nucleo.py:769`, `jasei/nucleo.py:789`, `jasei/rotinas.py:1742`, `jasei/rotinas.py:1788`, `jasei/rotinas.py:1929`, `jasei/rotinas.py:1942`, `jasei/rotinas.py:2120` | O download normal imprime o título da árvore. O executor repassa a linha ao journal e inclui as últimas linhas no evento de tarefa. O filtro do journal admite o prefixo `baixando:` e o de eventos preserva `ultimas` nessa tarefa. Entrada controlada: download concluído com código 0 e título “Comprovante de contato - pessoa.ficticia@example.invalid (123)”. Obtido: o endereço fictício aparece nos dois membros do ZIP efetivamente gerado, `journal_72h.txt` e `eventos_7dias.jsonl`. Esperado: o pacote entregue por `/log` e os mesmos arquivos encaminhados ao avaliador semanal preservam a operação e seu resultado, com o contato omitido. A entrega da 24ª rodada saneou três fontes em `qualidade.md`, distintas destes dois membros. [Reprodução](reproducoes_2026-11-23_x/log_download.py) | No log do download, registrar o identificador e o resultado da operação sem o título livre. Na exportação, sanear títulos e caminhos já gravados nas linhas de download do journal e nos campos `ultimas` do evento correspondente. Cobrir os dois membros no mesmo teste. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito técnico novo confirmado nos casos exercitados. | — | — | — |

## Robustez (não reabre o ciclo)

Nenhum item novo com reprodução.

## Sugestões não obrigatórias

Nenhuma.

## Suspeitas não confirmadas

A regra incremental remete ao item 8 de `pranchas.md`, que manda reabrir as pranchas não verificadas. O escopo da mesma regra exclui rápida e completa, e o comando da completa usa coleta limitada. Não confirmei um efeito novo na análise entregue que justifique outro achado nessa família.

## O que conferiu

- **Histórico e instruções.** Cruzei o histórico das revisões e entregas de 22/11 e das rodadas 6–28, incluindo as seções de revisão do Claude e as decisões registradas. Conferi 92 referências literais a comandos, regras ou roteiros nos 40 arquivos do escopo. Todas tinham destino no clone. Montei o manual, perfil e pedido da rápida e da completa para GEREST, DIRPPO, GERAAM e GERCON. Cruzei a seleção do perfil, as saídas pedidas, campos de análise, regras de edição e a barreira contra ordens vindas dos documentos. Na regra incremental e na completa, o documento já conferido continua válido quando falta o original. O documento reaberto ou ainda não lido é aberto por inteiro. A regra incremental e a seção de exceções da leitura completa reservam a leitura prévia do processo inteiro para quando a anterior foi triagem. O teste da 28ª rodada passou. A1 mostra a divergência restante na escolha da fonte pela rápida. [Contextos](reproducoes_2026-11-23_x/contextos.py)
- **Programação.** Examinei a admissão por janela, o encadeamento com a cota semanal, a passagem de unidade e chat a threads, a restauração de gravações, a seleção de arquivos da limpeza em raízes compartilhadas e o empacotamento do dossiê. O controle de janela bloqueou no teto de 70% no período diurno e geral, e de 90% no noturno. Também bloqueou quando o custo previsto ultrapassaria o teto. Painel e portal foram verificados pelo código e pela suíte, com as limitações de socket descritas abaixo. [Cota](reproducoes_2026-11-23_x/cota.py)
- **Cálculos e desenho.** Rodei a conferência atual em memória sobre 202 entradas reais `calculos_entrada.json`. Houve zero falhas de seção e seis ocorrências do alerta de vazão desconhecida de cabeceira. Os controles independentes deram 208,257 L/s por Manning, 122,5 m³ pela semi-distância, 25,8539 kN/m de carga de terra por integração numérica, 60,0 kN/m de carga móvel no caso raso e 0,2640 m³/s de descarga por orifício. Sem diâmetro, o volume do reservatório ficou inconclusivo. O caso de sarjeta deu 394,507 L/s. Com CBR de 1,9%, 99 cm de substituição geraram VERIFICAR e 100 cm atenderam ao mínimo. O SVG mostrou 1,50% para queda de 0,36 m em 24 m. [Acervo](reproducoes_2026-11-23_x/conferencia_acervo.py) · [Controles técnicos](reproducoes_2026-11-23_x/controles_tecnicos.py) · [Orçamento e desenho](reproducoes_2026-11-23_x/orcamento_e_desenho.py)
- **Orçamento, tabelas, BDI e CAD.** No XLSX sintético, R$ 7,35 com 22% de BDI geraram R$ 8,97 por unidade e R$ 112,13 para 12,5 unidades. A conferência acusou uma diferença de R$ 1 introduzida no parcial. O controle SINAPI reproduziu R$ 178,46 para o insumo validado nos dois regimes na tabela real. O leitor de BDI extraiu 33 quadros de 27 arquivos reais, sem alertas. Os três modelos XLS reais são binários OLE. O LibreOffice no sandbox ficou sem gerar XLSX para os três, o que limitou a verificação desses modelos à assinatura. O leitor CAD abriu os dois DWG da amostra por assinatura e tamanho. A amostra não incluiu DXF real. A suíte inclui DXF, composições, tabelas por unidade e montagem. As correções sugeridas incidem sobre a fonte da análise rápida e a exportação do log. Para a mesma entrada técnica, os leitores e os cálculos continuam com o mesmo resultado. [Leituras reais](reproducoes_2026-11-23_x/leituras_reais.py) · [BDI](reproducoes_2026-11-23_x/conferencia_acervo.py) · [SINAPI](reproducoes_2026-11-23_x/preco_sinapi.py)
- **Suíte.** Rodei `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests` no clone com HOME temporário e configuração fictícia. Dos 1.610 testes, 1.551 passaram, 16 foram pulados, 42 deram erro e um falhou. Foram 38 erros de socket, três pela falta dos XLSX que a conversão deveria gerar e um de `test_termo_nome_arvore` pelo estado de execução ausente no clone. A falha foi de recálculo pelo LibreOffice, com valor de fórmula ausente. O Git do clone permaneceu limpo.

## Como executar as reproduções

A partir do diretório deste relatório, com `repo/` no commit revisado:

```bash
home_teste=$(mktemp -d)
ln -s "$PWD/repo" "$home_teste/sei_coleta"
mkdir -p "$home_teste/.config/sei_coleta"
printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$home_teste/.config/sei_coleta/telegram.json"
for script in reproducoes/*.py; do
    HOME="$home_teste" PYTHONPATH=./repo PYTHONDONTWRITEBYTECODE=1 \
        /home/gustavo/sei-venv/bin/python "$script"
done
```

Os controles de cota, acervo, aritmética, leitura real e SINAPI reaproveitam scripts da 28ª rodada. `contextos.py`, `log_download.py` e `orcamento_e_desenho.py` são desta rodada.
