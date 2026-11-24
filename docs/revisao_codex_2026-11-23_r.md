ACHADOS: 5

# 23ª revisão do Já SEI!

Versão 2026-11-23.19, commit `403933e`. Revisão em leitura. Os casos abaixo usam arquivos temporários e substituem as chamadas externas.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — O avaliador semanal recebe um caminho que aponta para a pasta errada quando `/melhorias` parte de outra unidade. | `.claude/commands/avaliar-agentes.md:3,8,16,33`; `jasei/roteador.py:155–159`; `jasei/nucleo.py:357–374`; `jasei/rotinas.py:2098–2109,2119`; `jasei/analise.py:84–92,203–210,897` | A linha 3 recebe “Argumento: relatorios/melhorias/…” e a linha 16 manda ler “`<pasta>/dossie/resumo.md`”. O robô cria o arquivo sob a raiz do projeto, mas resolve o comando a partir de `unidades/<SIGLA>`. Na simulação de GERCON, GERAAM e DIRPPO, a leitura pelo caminho indicado aponta para arquivo inexistente. A linha 8 também determina “Você SÓ grava dentro da pasta do argumento (o robô bloqueia o resto)”, enquanto a regra gerada na unidade bloqueia a pasta central de relatórios. O controle GEREST resolve o caminho na raiz. [Reprodução](reproducoes_2026-11-23_r/avaliacao.py) | Executar a avaliação global com diretório de trabalho e regras da raiz. Indicar o caminho da avaliação e validar a correspondência com o diretório de saída. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — O cartão da pendência anterior pode descartar a nova e levar à sugestão de aprovação. A correção da 22ª rodada protege a abertura da revisão, mas o cartão continua sem vínculo com a versão. | `jasei/redacao.py:1198–1207,1244–1249,1257–1268,1310–1324,1327–1328`; `jasei/processo_novo.py:974–976` | Abri o cartão “Anexar planta A”, publiquei análise com “Corrigir cálculo B” no mesmo minuto e abri a nova revisão. O hash mudou e B começou pendente. Ao acionar o botão **Descartar** capturado do cartão A, a revisão gravou B como descartada e sugeriu `at_aprovacao`. Esperado: B continuar pendente. [Reprodução](reproducoes_2026-11-23_r/pendencias.py) | Vincular botões e esperas de justificativa a uma identidade da revisão e validar essa identidade antes de alterar os itens. Recusar ações de cartões vencidos e mostrar a revisão vigente. |
| Alta | B2 — Uma redação descartada pode apagar a nova minuta do mesmo processo. A correção da 22ª rodada marca o caminho ativo como descartado, mas o caminho fica disponível para reutilização. | `jasei/redacao.py:185–205,230–249,893–899,1004–1025`; `jasei/processo_novo.py:803–805` | Selecionei um modelo, iniciei a redação, descartei a minuta e, com a redação antiga ainda em curso, selecionei o modelo outra vez. A nova minuta foi gravada com o mesmo ID e entrou na etapa de orientação. No fim do trabalhador antigo, o arquivo novo foi apagado. Esperado: preservar a nova minuta. [Reprodução](reproducoes_2026-11-23_r/minuta.py) | Reservar o identificador enquanto houver redação ativa e usar IDs que não se repitam após descarte. Fazer o trabalhador limpar apenas sua própria saída. |
| Média | B3 — Refazer a revisão e manter uma pendência deixa registrada a instrução anterior de suprimi-la. | `jasei/redacao.py:1283–1301,1343–1349`; `CLAUDE.md:59`; `.claude/commands/analisar-minucioso.md:15` | Descartei “Anexar planta A”, usei **Revisar de novo** e marquei **Mantém** para o mesmo item. A revisão fechou com A mantida, mas `correcao.json` continuou com “NÃO PROCEDE: Anexar planta A”, sob “não exigir de novo”. Esperado: retirar a exclusão revogada. O manual manda aplicar a correção do servidor e a minuciosa diz “Se houver correcao.json, ela prevalece.” [Reprodução](reproducoes_2026-11-23_r/pendencias.py) | Atualizar o registro automático ao fechar a revisão também quando ele ficar vazio. Preservar as demais correções do servidor. |
| Média | B4 — O avaliador semanal entrega JSON parcial de uma execução interrompida e marca a semana como feita. | `jasei/rotinas.py:2114,2119–2139`; `.claude/commands/avaliar-agentes.md:32–56` | Executor simulado grava apenas `{"semana":"controle"}` e retorna código 1. O robô passa esse objeto para entrega e grava `{"feitas":["controle"]}`. Esperado: sinalizar execução malsucedida, preservar eventual resultado anterior e manter a semana elegível para nova tentativa. [Reprodução](reproducoes_2026-11-23_r/avaliacao.py) | Condicionar publicação e marcação de sucesso ao fim bem-sucedido e à validação da estrutura. Usar saída temporária até a validação, preservando a avaliação vigente em caso de falha. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito técnico confirmado. | — | Os achados desta rodada tratam de instruções e estado dos fluxos. As correções sugeridas não alteram os cálculos nem os leitores de planilha, CAD ou BDI. | — |

## Sugestões não obrigatórias

Nenhuma nesta rodada.

## Suspeitas não confirmadas

- A leitura dos itens, fórmulas e títulos dos grupos nos três XLS instalados do orçamento ficou pendente. Os três arquivos foram entregues ao conversor atual em destinos temporários e nenhum gerou XLSX no sandbox. Os controles sintéticos e os quadros reais de BDI são verificações independentes dessa conversão.

## O que conferiu

- **Histórico e correções da 22ª.** Comparei os achados e as entregas de 22/11 e das rodadas de 23/11 de `a` a `q`, incluindo os ajustes em “Revisão (Claude)”. As três regressões da 22ª passam. O comando de classificação recebe ambos os caminhos absolutos. Pendências diferentes no mesmo minuto começam revisão nova, com os controles antigos por minuto preservados. O descarte simples permanece efetivo após falha da redação. A reprodução de B2 acrescenta a criação de outra minuta durante o intervalo em que a redação descartada ainda está ativa.
- **Instruções.** Cruzei manual comum, perfis, modelo, comandos e regras da análise. Conferi as referências ligadas a unidade ativa, gravação de resultados, barreira documental e bloqueio de edição. O contexto normal combina o manual e a classificação, conferência e redação próprias de cada unidade. Na GEREST, o perfil orienta aprovação e análise de projetos. Na GERCON, orçamento e instrução de contratação. Na GERAAM, medições. Na DIRPPO, a distribuição por item e a manifestação da Diretoria. O avaliador semanal segue uma rota especial que dispensa o perfil, mas herda o diretório de trabalho da unidade de origem. A simulação de A1 cobriu as quatro unidades.
- **Programação.** Revisei a admissão pela janela de cinco horas, o uso observado e o previsto, os tetos de 70% e 90%, e o contexto de unidade por thread. Examinei os caminhos de publicação e restauração de análises, revisões e minutas, o saneamento do dossiê, os bloqueios de edição e a seleção de anexos compartilhados para limpeza. As 106 regressões de 23/11 passaram com HOME temporário.
- **Suíte completa.** Dos 1.591 testes, 1.532 passaram, 16 foram pulados, 42 terminaram em erro e um falhou. Houve 38 erros de permissão em testes de socket, três erros por XLSX de conversão ausente e o erro conhecido de `test_termo_nome_arvore` pela falta da lista oficial no clone. A falha também depende do LibreOffice, cuja célula recalculada ficou vazia. Os lotes focados de técnica e perfis somaram 221 testes, com 212 aprovados, oito pulados e o mesmo erro conhecido.
- **Cálculos reais.** Rodei o conferidor em memória sobre 201 `calculos_entrada.json` reais, sem erro de leitura e sem seguir diretórios simbólicos. Foram emitidas 153 seções de rede, 77 de reservatório, 37 de HUT, 34 de sarjetas, 24 de lançamentos, 17 de pavimento, 10 de terraplenagem e duas de dissipadores. Nos dez casos em que a vazão total declarada passou do limite com a descarga calculada abaixo dele, o resultado atual marcou `VERIFICAR`. Nenhuma correção técnica é proposta. [Conferência em memória](repo/docs/reproducoes_2026-11-23_q/conferencia_real.py)
- **Contas e arquivos técnicos.** Manning com DN 400, n 0,013 e declive 0,012 deu 228,134 L/s. Semi-distâncias com estações 0, 20 e 50 m e áreas 4, 10 e 2 m² deram 320 m³. No controle do reservatório, o limite foi 1,8674 m³/s, a descarga pelo orifício 0,6945 m³/s e a vazão total declarada 2,9500 m³/s. O resultado sinalizou a divergência. No acervo de BDI, a leitura em modo somente leitura encontrou 29 quadros em 25 arquivos civis e quatro quadros em dois arquivos de infraestrutura, sem alertas. Os controles de planilha XLS reais ficaram limitados pela conversão descrita acima. [Controles técnicos](repo/docs/reproducoes_2026-11-23_q/controles_tecnicos.py)

### Como rodar as reproduções

A partir da pasta do relatório, com o clone em `./repo`:

```bash
temp_home=$(mktemp -d)
ln -s "$PWD/repo" "$temp_home/sei_coleta"
mkdir -p "$temp_home/.config/sei_coleta"
printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$temp_home/.config/sei_coleta/telegram.json"
export HOME="$temp_home" PYTHONPATH=./repo
for caso in pendencias minuta avaliacao; do
    /home/gustavo/sei-venv/bin/python "reproducoes/$caso.py"
done
```

As asserções demonstram o comportamento defeituoso na versão revisada.
