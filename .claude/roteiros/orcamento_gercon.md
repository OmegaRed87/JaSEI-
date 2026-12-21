# Roteiro: processos de orçamento, termo de referência e instrução de contratação (GERCON)

Vale para as classificações "Orçamento: elaboração a partir de projeto", "Orçamento: análise/aprovação",
"Orçamento: atualização de data-base / revisão" e "TR / ETP / ECO / Projeto Básico / instrução de licitação".
É dinheiro público: nenhum número sem origem, nenhuma premissa escondida, nenhuma dúvida decidida em silêncio.

## 1. Antes de tudo: o que está sendo pedido
Leia o processo no geral antes de entrar em qualquer documento: os documentos **iniciais** (documento de formalização
da demanda, ofício ou memorando de origem, estudo técnico preliminar, despacho que abriu a demanda) e os **finais** (os
últimos despachos dirigidos à unidade). Depois leia o projeto: memorial, legendas e quadros (na triagem, só os textos
do processo: a legenda do desenho fica para a aprofundada e, sem ela, o escopo sai do que o texto diz ou fica
"a confirmar"). Responda, sempre com o documento e o trecho entre aspas:

1. **Qual peça é pedida:** orçamento de obra nova; orçamento de remanescente (retomada de obra iniciada em outro
   contrato, paralisada, rescindida ou encerrada com serviços faltantes); atualização de orçamento (data-base ou revisão
   do projeto); análise de orçamento feito por terceiro; termo de referência; estudo técnico preliminar; projeto básico;
   pesquisa de preços; outra.
Para edificação, registre em `demanda.intervencao` a intervenção que os documentos pedem. Uma reforma, ampliação, manutenção ou demolição pode constituir o objeto integral de um projeto. Nesses casos use a peça “orçamento de intervenção civil” e identifique os serviços previstos. Mantenha o que já existe fora das quantidades, exceto os serviços expressos de remoção, reparo ou demolição. Só use retomada se houver indicação de saldo de contrato anterior. Para pedido limitado a um grupo, copie o nome do grupo em `o_que_entra` no formato “somente grupo Pintura”. Se houver mais de um recorte e a separação for incerta, registre “a confirmar”.

2. **O que entra (escopo):**
   - **Regra: orça-se tudo** o que o projeto traz e o processo pede (`"tudo"`). É o caso normal de obra nova.
   - **Exceção: remanescente** (`"remanescente"`): orça-se só o que não foi executado. Só vale quando o processo diz
     ("remanescente", "retomada", "serviços faltantes", "descontados os serviços executados", contrato anterior citado)
     ou o projeto separa o que já foi feito (legenda "executada em outro contrato", quadro PROJETO × EXECUTADO, medição
     final, levantamento do executado). Exemplo: na Av. João Leite, o estudo técnico preliminar diz "a presente licitação
     é decorrente do remanescente de obra iniciada por meio do Contrato nº 159/2020", e o projeto de drenagem traz na
     legenda "rede executada em outro contrato" e "rede a ser executada". Esse processo é a exceção, não o modelo.
   - **Pedido parcial** (`"parcial"`): só uma rede, só a pavimentação, só um lote. Diga qual parte e quem pediu.
   - O que já existia antes da obra ("rede existente", "boca de lobo existente") nunca é orçado como obra nova: é onde a
     obra se liga.
3. **O que o processo diz sobre como orçar:** data-base, regime (com ou sem desoneração), tabelas, BDI, prazo, lotes,
   revisão do projeto a usar e premissas impostas (largura de vala, espessura, distância de transporte).

Grave tudo no campo `demanda` do `analise.json` (formato no perfil GERCON).

**Quando os documentos se contradizem, não escolha.** O processo pede obra nova e o projeto marca trechos como
executados; o processo fala em remanescente e o projeto não separa o que foi executado; dois despachos pedem coisas
diferentes: ponha `"escopo": "a confirmar"`, e em `pendencias` diga o que precisa ser confirmado, com quem, e o valor
em jogo quando der para estimar.

## 2. Análise sempre aprofundada
Esses processos recebem a análise aprofundada ("minuciosa"): o robô os põe na fila sozinho. Na triagem e na análise
completa, faça o passo 1 inteiro e deixe os passos 3 a 5 para a aprofundada.

## 3. Leitura do projeto
- **Revisão:** vale a maior revisão de cada peça. Desenho editável (DWG) de revisão anterior à do PDF é pendência: peça
  o da revisão vigente e diga o que muda entre as duas.
- **Todas as pranchas:** na aprofundada e no orçamento a partir de projeto, toda prancha de todo desenho é aberta e
  conferida, com uma linha por prancha (`.claude/regras/pranchas.md`). Quantidade levantada sem a prancha de origem
  conferida não entra no orçamento como certa.
- **Legendas e convenções de cada prancha:** a executar × existente × executada em outro contrato; material do tubo;
  tipos de pavimento e de recuperação. Transcreva a legenda na análise e confira se o que o desenho mostra combina com o
  escopo do passo 1.
- **Quadros do projetista** (quantidades, notas de serviço), **memorial** (premissas de execução) e responsabilidade
  técnica do projeto.
- **O que o orçamento precisa e o projeto não traz:** sondagem, distâncias de transporte, jazida, bota-fora,
  interferências, licença ambiental. Cada falta é uma pendência.

## 4. Premissas: as diretrizes primeiro
Seguem-se as diretrizes municipais (Diretrizes de Projeto de Microdrenagem; Diretrizes de Execução e Medição de
Pavimentação e Drenagem; padrões de desenho da SEINFRA) e os critérios da tabela de preços usada. Só se afasta delas
quando algo no processo ou no projeto diz o contrário (memorial, despacho, decisão registrada do orçamentista): cite o
documento e diga o que a diretriz mandaria. Premissa sem fonte é pendência, não premissa.

## 5. Conferência do resultado
- **Tem de fechar com o que o orçamentista da unidade faria.** Havendo orçamento anterior da mesma obra (revisão
  anterior, orçamento do contrato encerrado, estimativa do estudo técnico preliminar), compare item a item e explique
  cada diferença acima de 2 %: vem da revisão do projeto, do escopo, da premissa, do preço (data-base) ou é erro.
  Diferença sem explicação é pendência.
- As conferências da seção "Conferências da GERCON" de `.claude/roteiros/gercon_conferencias.md`.
- Valor total igual em todas as peças do processo.

## 6. Termo de referência, estudo técnico preliminar e projeto básico
O passo 1 vale igual: diga qual peça é pedida, para qual objeto, e se há orçamento a fazer junto. Confira se a peça
descreve o mesmo escopo do orçamento (obra nova ou remanescente; lotes; prazo) e se as quantidades citadas no texto
batem com a planilha.

## 7. Saída
`demanda` preenchido; em `provavel_resposta`, o que a unidade produz (planilha com e sem desoneração, memorial de
cálculo, declarações) e o que falta receber antes; em `pendencias`, cada confirmação pedida, com o documento que a
motivou.

Fluxo da unidade depois do orçamento (perfil GERCON, "Fluxo de trabalho"): se a planilha de quantitativos veio junto
com o projeto (do projetista), diga item a item se bate com as pranchas, os quadros e o memorial (o que diverge vai em `pendencias`, com a prancha ou o quadro de
origem); as peças são apresentadas ao analista, que confere a tabela e faz a ART do serviço; só então viram PDF e entram
no SEI. Em `provavel_resposta`, diga o destino depois disso: de volta ao solicitante, quando houver, ou à SEMAD para o
andamento da licitação. Sem ART do analista no processo, registre em `pendencias` que ela falta.
