ACHADOS: 10

Já SEI! · 9ª revisão · versão 2026-11-23.3 · main, commit 8659c66b21c617fdf3b62ba36c0a1ba8247ed316.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — O comando ensina a registrar trecho fora da via e omite como registrar um trecho comprovadamente sob a via. | `.claude/commands/conferir-calculos.md:19`, `sei_calculos.py:478–493` | O comando diz “Trecho de rede fora do leito da via […] grave `"fora_da_via": true`” e “o recobrimento de 1,00 m da norma vale sob o pavimento”. A entrada com DN 600, 1 m de profundidade e destino LANÇAMENTO gera ALERTA de 0,34 m ao omitir a chave. Se a planta confirma que a ponta está sob o pavimento, o esperado é VERIFICAR, que o código só produz para essa ponta com `false`. O controle com `true` dá ALERTA. [Reprodução](./reproducoes/tecnica.py) | Ensinar os três estados. Gravar `false` quando o projeto confirma a ponta sob pavimento e omitir a chave quando a posição é desconhecida. |
| Média | A2 — A conferência de cálculos avulsa exige todas as pranchas, mas o preparo pode entregar só 80 folhas. | `.claude/commands/conferir-calculos.md:9`, `.claude/regras/pranchas.md:3–5`, `jasei/analise.py:604–625`, `sei_caixa.py:143,2214,2255,4137–4139,4165` | O comando manda “abra TODAS as pranchas e quadros do projeto, sem limite”. A regra reforça “Não existe limite de imagens para pranchas de projeto.” O robô chama o preparo avulso sem `--integral`. Um PDF sintético de 81 folhas gera 80 vistas e zero IDs cortados. Esperado para cumprir o comando: 81 vistas disponíveis. [Reprodução](./reproducoes/programacao.py) | Usar o preparo integral na conferência avulsa e manter o preparo limitado para a análise completa. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — A minuciosa interrompida perde a análise vigente se o escritor deixou o caminho ausente ou um JSON com estrutura inválida. | `jasei/rotinas.py:276–345` | Antes da tentativa há uma completa publicada. Com saída −9, se o escritor deixa o caminho ausente, o arquivo continua ausente. Se deixa `[]`, o arquivo continua contendo `[]`. Ambos retornam `erro` mesmo tendo a cópia anterior em memória. Esperado: restaurar os bytes da completa. A regressão da 8ª rodada verifica a preservação de objetos concorrentes válidos de triagem, completa e rápida. [Reprodução](./reproducoes/programacao.py) | Restaurar também diante de ausência ou raiz JSON que não seja objeto, sob a trava do processo e com revalidação da versão atual para preservar publicação concorrente válida. |
| Média | B2 — A vista da prévia permanece publicada quando entra um original diferente com a mesma contagem de folhas. | `sei_caixa.py:2196–2205,2242–2269` | Mesmo ID, prévia de uma folha vermelha e original posterior de uma folha azul. A fonte efetiva troca de prévia para original, mas o registro `{id, folhas, paginas}` permanece igual. A vista mantém os bytes da prévia. Ao renderizar o original com a vista ausente, os bytes mudam. Esperado: publicar a vista azul quando a fonte muda. [Reprodução](./reproducoes/programacao.py) | Invalidar vistas e quadrantes na transição de prévia para original, mantendo o reaproveitamento do mesmo conteúdo entre hardlinks. |
| Média | B3 — O teto já observado deixa de bloquear na mesma janela quando a leitura envelhece. | `jasei/cota_claude.py:204–231,576–603` | Às 14 h, janela até 16 h, última leitura de 75%, sem pausa nem bloqueio do plano. Aos 30 min a chamada é recusada. Aos 31 min, na mesma janela e sem leitura nova, `cota_permite` permite trabalho. Esperado pelo teto de 70%: manter a recusa nessa janela até reinício ou leitura válida que desfaça o bloqueio. [Reprodução](./reproducoes/programacao.py) | Conservar o bloqueio observado para a janela, mantendo disponível a sonda de atualização. |
| Média | B4 — A seleção de candidatas ainda exclui pelo número sozinho, embora a trava distinga as unidades. | `jasei/rotinas.py:184–189,401,754–812,869–883` | A GERCON tem uma triagem elegível. A lista contém o processo quando livre. Se o mesmo número está ativo no fundo da GEREST, a lista da GERCON fica vazia, apesar de sua trava ser distinta e estar livre. Esperado: continuar elegível na GERCON. Com esse único item, a rotina pode encerrar a etapa por falta de candidatas. [Reprodução](./reproducoes/programacao.py) | Consultar unidade e processo como par nos estados de execução e no filtro, inclusive para a tarefa em primeiro plano. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | C2 — Um cruzamento sobre um patamar mínimo perde a verificação de captação. | `normas/diretrizes_pavimentacao_2010.txt:382–386`, `sei_calculos.py:1891–1915` | Greides a cada 20 m de 101, 100, 100 e 101 m, cruzamento na segunda estaca e `captacao=false`. O patamar a 100 m é um mínimo entre cotas de 101 m, mas o critério não gera registro. O controle 101, 100, 101 e 102 gera VERIFICAR. O controle 101, 100, 100 e 99 tem saída descendente e não pede captação por ponto baixo. [Reprodução](./reproducoes/tecnica.py) | Identificar o patamar e verificar suas duas bordas antes de avaliar a captação nos cruzamentos sobre o mínimo. Sinalizar borda sem cota. |
| Média | C3 — A normalização de espessura aceita área como comprimento e conserva espessura negativa. | `sei_calculos.py:80–118,1650,1821–1825,1856–1865`, `sei_desenho.py:247,338–352` | `400 mm`, `0,4 m` e `40` normalizam para 40 cm. `"40 m²"` também vira 40 cm e gera o mesmo SVG da camada válida. `-40` vira −40 cm, que a fórmula subtrai do greide e com isso eleva o subleito em 0,40 m. Esperado: diagnosticar espessura inválida nos dois casos. [Reprodução](./reproducoes/tecnica.py) | Validar dimensão, finitude e positividade na conversão. Informar o dado inválido nos consumidores. |
| Média | C4 — Vazão de bueiro expressa em L/s é usada como m³/s e vazão negativa passa sem diagnóstico. | `.claude/commands/conferir-calculos.md:13,25,84`, `sei_calculos.py:80–113,1234–1254,1264–1277` | Bueiro celular de 1 × 1 m, uma célula, nível de montante de 1 m. Para `1` m³/s, a carga necessária é 0,13 m pela fórmula `(1/(0,63 × 1))²/(2 × 9,81)`. Com `"1000 L/s"`, a tabela indica 1.000 m³/s, carga de 128.416,22 m e vazão acima da capacidade. Esperado: o mesmo resultado de 1 m³/s. Com `-1`, a tabela ainda indica 0,13 m, sem alerta de entrada inválida. [Reprodução](./reproducoes/tecnica.py) | Normalizar para m³/s e validar o domínio antes da conta. Manter os avisos no material do analista. |
| Baixa | C1 — O OK interno do lançamento predial aceita unidade incompatível no DN. | `sei_calculos.py:80–95,1145–1166,1179–1186` | Ligação à sarjeta, Q de 0,01 m³/s, limite de 100 mm e 20 L/s. As entradas `"80 mm"`, `"80 m²"` e `"80 L/s"` dão DN de 80 mm e OK. Esperado: OK com a medida em mm e DN sem verificação nas outras duas. [Reprodução](./reproducoes/tecnica.py) | Preservar o sufixo detectado, validar unidade de comprimento e impedir o OK agregado quando o DN for inválido. |

## Sugestões não obrigatórias

Sem sugestões nesta rodada.

## Suspeitas não confirmadas

- A espera por conexão, recuperação de memória ou renovação de limite pode prolongar a posse da trava de um processo. A regressão demonstra que uma tarefa manual de outro processo ou de outra unidade avança durante a espera simulada. A duração operacional e a experiência de um segundo pedido do mesmo par ficaram sem medição.
- A restauração revalida a versão antes de `os.replace`. Ficou sem reprodução a colisão com um escritor externo entre a última verificação e a troca.
- As proteções do Claude foram verificadas no gerador de regras e no texto. A aplicação efetiva pela CLI ficou sem teste de execução.

## O que conferiu

- Histórico de 22/11 e 23/11, com revisões, entregas e ajustes do revisor. Mantive as decisões sobre leitura integral, cobertura indisponível com causa, uma continuação automática e a etiqueta `minuciosa parcial`.
- Contextos com manual, perfil e comando da GEREST para projeto e redação, GERCON para orçamento, pré-parecer e redação sem acervo, GERAAM para medição e DIRPPO para consolidação e análise anterior de outra unidade. Cruzei referências, esquema de `analise.json`, barreira documental e negações de escrita. Os exemplos de redação da GEREST ausentes do Git estavam na instalação.
- Cota, fila manual por unidade e chat, trava por unidade e processo, restauração, retentativas de `rodar_claude`, cache de imagens, recortes, reconciliação da prévia corrompida e filtro de journal. As regressões incluem entregas no chat enfileirado, conservação de análises concorrentes válidas, recortes por folha, reaproveitamento por hardlink e encerramento da omissão do journal legado por evento estruturado. Examinei a limpeza compartilhada e os caminhos de acesso, sessão e unidade do painel e do portal pelas regressões disponíveis.
- Cálculos, desenhos, tubos, CAD, montagem, composições, tabelas e BDI por inspeção e regressões. Controles independentes incluem Manning em seção plena para PEAD DN 600, n = 0,010 e declividade de 1% (0,798215 m³/s), semi-distância para áreas de 1, 3 e 5 m² nas distâncias 0, 30 e 80 m (260 m³), e a carga de orifício de C4.
- Arquivos reais. O leitor do projeto abriu **27 XLSX de 14 edições** de BDI civil e de infraestrutura em `/home/gustavo/40_Tabelas Atuais/`, sem alertas. A conversão isolada dos três XLS reais de `modelos/gercon/orcamento/` terminou com código 1 e zero XLSX. A leitura das células ficou sem validação. As correções propostas não mudam os leitores de XLS/XLSX, DWG/DXF ou BDI nem seus valores extraídos. Os achados de imagem dizem respeito a fontes PDF.
- Suíte completa no clone com HOME temporário e Telegram fictício. **1.515 testes em 208,033 s**. **1.456 aprovados**, 16 pulados, 42 erros e uma falha. Os erros abrangem sockets locais, dependência do LibreOffice e índice local ausente de `test_termo_nome_arvore`. A falha é a regressão de fórmula sem cache, que recebeu célula sem valor em vez de 6 após recálculo. Os 34 testes das regressões de 23/11 também passaram em execução isolada. A instalação foi usada em leitura e o clone ficou limpo no Git. As reproduções usam dados controlados e chamadas externas simuladas.

### Como executar as reproduções

    home_jasei=$(mktemp -d)
    ln -s "$PWD/repo" "$home_jasei/sei_coleta"
    mkdir -p "$home_jasei/.config/sei_coleta"
    printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$home_jasei/.config/sei_coleta/telegram.json"
    for script in reproducoes/*.py; do
      HOME="$home_jasei" PYTHONPATH=./repo /home/gustavo/sei-venv/bin/python "$script" || break
    done
