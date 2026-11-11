# Orçamento de obras civis (edificações) na GERCON — desenho

Rascunho de 10/11/2026, ainda **não aprovado pelo dono**. O que é decisão dele está marcado "(dono)"; o que é
escolha minha, "(minha escolha)"; o que falta decidir está na seção 10.

## 1. Intenção

Pedido do dono (10/11/2026): o módulo da GERCON deve ser "um projetista capaz de analisar e fazer o orçamento
completo de obras civis e de obras de infra". O orçamento de infraestrutura (pavimentação e drenagem) já existe
(📐 Orçar projeto). Falta o de **obras civis**: escolas, CMEIs, unidades de saúde, praças, reformas.

Ponto de partida fixado pelo dono: o processo é montado em **outra unidade** (ex.: GEREST), com os projetos a
orçar, e enviado à GERCON. O robô parte daí: lê na caixa o processo que pede um orçamento, um termo de
referência ou outra coisa, e responde; depois lê os projetos (PDF), a normativa e faz o estudo para o orçamento.
A normativa é a vigente (federal, do Estado, do TCU) e a da Prefeitura de Goiânia.

## 2. Objetivos, o que fica de fora e o que seria fracasso

**Objetivos**
1. Reconhecer, no processo que chega, o que se pede à GERCON e que tipo de obra é (infraestrutura, edificação,
   as duas), e sugerir a resposta (inclusive devolver o processo quando o projeto não dá para orçar).
2. Levantar as quantidades por disciplina a partir dos projetos, com a origem de cada número (prancha, página,
   quadro), e cruzar com os quadros do projetista.
3. Montar o orçamento completo no formato de obras civis da unidade: sintético, composições, memória de
   quantitativos, BDI, encargos, cronograma, curva ABC, mapa de cotações, nas versões onerada e desonerada.
4. Entregar ao orçamentista para conferir e decidir item a item (as mesmas telas 🧑‍💼 de hoje) e tratar as
   revisões de projeto mostrando o que mudou.

**Fora do escopo desta entrega** (minha escolha): pedir cotação a fornecedor; assinar ou tramitar; projeto ou
dimensionamento (o robô orça o que está projetado); vistoriar a obra (o que já foi executado vem do
levantamento da supervisão de obras, não do robô).

**Seria fracasso mesmo funcionando** (regras do módulo de infra, mantidas — dono, 08 e 09/11/2026)
- quantidade ou preço sem origem rastreável; código inventado ou de data-base, estado ou regime errados;
- divergência escondida ou resolvida em silêncio; fórmula da planilha quebrada;
- item "verba" ou unidade genérica (Súmula TCU 258);
- percentual de BDI, encargo ou tributo fixado no código: tudo vem da tabela e do demonstrativo da data-base.

## 3. O que já existe e se reaproveita (levantado em 10/11/2026)

- **Como está:** `sei_dwg` (leitura de DWG/DXF), controle de revisões e tolerância de 2 % ou 1 unidade
  (`sei_levantamento`), `ajustar_linhas`, abas ORIGEM/DIVERGÊNCIAS/AVISOS/DECISÕES, decisões do orçamentista,
  recálculo pelo LibreOffice, PDFs, versão aprovada, sugestões do Claude com validação de código
  (`sei_montagem`), índices de preço (`sei_tabelas`), telas de decisão, juntada ao SEI, pacote de instrução e
  pré-parecer (`sei_bot`).
- **Com mudança:** o despacho de `levantamento()` (hoje só quadro GAP e nota PAV); `montar_orcamento`/`revisar`
  (supõem três planilhas e abas "L."); `conferir_final`; `sei_orcamento.conferir`, cujo leitor espera o formato
  de infraestrutura e, pelo código, não reconhece o de obras civis (não testado); `menu_orcar`, o formulário de
  dados da obra e `.claude/commands/orcar-projeto.md`.
- **Só de infraestrutura** (precisa de par para edificação): leitores GAP/PAV/REC, ramais, mapa de camadas
  `camadas_cad.json`, todo `_preencher_*`, premissas do modelo.
- **Tabelas no Pi:** SINAPI de Goiás 2026-08 e 2026-09 (3,7 mil insumos, 10,6 mil composições, com as de
  edificação), GOINFRA Obras Civis 2026-04 (2.026 serviços, sem o BDI), SICRO 2026-07. **Não indexados:** os
  coeficientes das composições do SINAPI (arquivo baixado, sem uso) e as composições da GOINFRA civil. Busca
  por descrição não existe (só por código). A última atualização das tabelas falhou por DNS.

## 4. O que os processos guardados ensinam (`~/GERCON`)

- Só **um** processo de obra civil: `23.18.000001318-8_Licitação Conclusão PECs` (duas Praças dos Esportes e da
  Cultura). É obra **remanescente**: as quantidades vêm da 23ª medição e de relatório fotográfico. Não serve de
  gabarito para "orçar a partir do projeto".
- Serve de **modelo de formato**. Planilha R05 (set/2026), abas: Memorial, Orçamento, Composições, Mapa
  (cotações), BDI, D aterro, Cronograma, ABC. Colunas do Orçamento: ITEM | REF (S = SINAPI, G = GOINFRA,
  C = composição própria) | CÓD | DESCRIÇÃO | UND | QDE | unitário sem BDI | unitário com BDI | PREÇO | MÊS 1–6.
  Descrição e preço por PROCV em `K:\GER_CCV\40_Tabelas Atuais` (não existe no Pi). Dois BDIs (normal e
  reduzido). Cerca de 300 itens em 43 grupos; composições próprias C01–C109; cotação com três fornecedores.
- Projetos da PEC: só PDF (arquitetura 63 p., concreto 21 p., metálica 14 p., hidrossanitário 38 p., elétrico
  18 p., SPDA 17 p., ar-condicionado 20 p., alarme, lógica, iluminação). **Sem DWG.**
- Orçamentos de CMEI feitos pela GERCON (Parque Atheneu, Barravento, Solar Ville, Jardim Real, Grande Retiro,
  Maria Odete) aparecem só citados em despachos; os arquivos não estão no Pi.
- Apoio: `25.18…CIMLAGO/x-Material Apoio/CIDRUS/202308_Composicoes_Edificacao_Central_SEM_DESONERACAO.pdf`
  e `Processos/…/Modelos/` (TR de metodologia de orçamento da PF-AL, CBMRS).

### 4.1 Gabarito indicado pelo dono (10/11/2026): processo 25.24.000019313-3, CMEI Residencial Barravento

Lido pelo robô em 05/11/2026 (`caixa/2026-11-05/25_24_000019313-3/`, 51 documentos; no Pi há o **texto** de cada
um e as 8 primeiras páginas em imagem; os arquivos originais não estão guardados).

- **O caso**: a Educação pede à SEINFRA que atualize o projeto e a planilha orçamentária para licitar a
  **conclusão** da obra, parada com 77,20 % executados. A GERCON pediu o levantamento do que falta à supervisão
  de obras (GERSOE), que pediu os projetos na última versão à GEREST. É o fluxo que o dono descreveu.
- **Projetos**: arquitetura de implantação e padrão (16 p. cada, PDF vetorial com nomes e áreas dos ambientes),
  elétrico (28 p.), hidrossanitário, calçada.
- **Levantamentos**: planilha hidrossanitária (colunas "quantidade da lista de materiais do projeto" × "a
  concluir"), elétrica (PROJETO × EXECUTADO × RESIDUAL), memorial de cálculo dos serviços remanescentes (27 p.),
  memorial de cálculo da planilha (25 p.), memorial dos revestimentos por ambiente (11 p.).
- **Orçamento** (97 p.): 1.209 itens — 669 SINAPI, 283 GOINFRA, 257 composições próprias — em 108 grupos,
  organizados por bloco do CMEI Padrão 2010 (Administrativo, Educativo, Educação Infantil A–D e E–F, Recreativo,
  Serviços), implantação e resumo da conclusão. Referências: SINAPI ago/2026, GOINFRA jun/2026 e **ORSE**
  ago/2026. BDI normal 23,19 % e reduzido 18,65 % (onerado). Há cotação de preços, declarações de
  compatibilidade e de vantajosidade e justificativa do preço referencial.
- **O que ele muda no desenho**: os dois casos reais de obra civil (PEC e Barravento) e os outros CMEIs citados
  são **conclusão de obra parada**. A quantidade do orçamento é PROJETO − EXECUTADO = RESIDUAL. O robô levanta
  a coluna PROJETO a partir dos projetos; a coluna EXECUTADO vem do levantamento da supervisão de obras, que é
  um documento do processo. Obra nova é o mesmo cálculo com EXECUTADO igual a zero. Por isso a conclusão de obra
  **entra** na primeira entrega (corrige a seção 2).
- **Como gabarito**: a coluna PROJETO dos levantamentos confere o que o robô mede nos projetos; a planilha
  final confere itens, códigos, quantidades e preços.

## 5. Normativa que o orçamento tem de cumprir

Levantada por pesquisa em 10/11/2026 (um agente abriu as fontes; **eu não reconferi cada uma**). Antes de
codificar qualquer regra, o texto é conferido de novo e gravado em `normas/gercon/`, com a vigência em
`_vigencia.md`. Boa parte já está na biblioteca da GERCON (Lei 14.133 compilada, Decreto 7.983, IN SEMAD,
acórdãos e súmulas do TCU, notas do IBRAOP).

| Norma | O que exige do orçamento |
|---|---|
| Lei 14.133/2021, art. 6º XXV "f", art. 18, art. 23 § 2º | Orçamento detalhado com composições; BDI e encargos de referência; fontes em ordem: SINAPI (mediana), mídia ou tabela aprovada, contratações similares, notas fiscais. § 3º: sem recurso da União, o município pode usar outros sistemas. |
| Decreto 7.983/2013 (alterado até 2026) | SINAPI como teto; BDI com administração central, tributos, risco, seguro, garantia e lucro; BDI reduzido para fornecimento relevante; ART das planilhas. Obrigatório com recurso da União. |
| IN SEMAD nº 001/2022 (Goiânia), arts. 8º a 10 | Ordem municipal de fontes: SINAPI/SICRO → GOINFRA e tabelas oficiais → mídia → contratações similares → notas fiscais → cotação com 3 fornecedores. Código, unidade, quantidade, preço e fonte por item; "verba" vedada; ART. |
| TCU, Acórdão 2622/2013-P | Faixas de BDI. Edifícios: 20,34 % / 22,12 % / 25,00 %; materiais e equipamentos: 11,10 % / 14,02 % / 16,80 %. Fora da faixa, justificar. |
| Súmulas TCU 253, 254, 258, 260, 261 | BDI reduzido; IRPJ e CSLL fora do BDI; composições e demonstrativos no orçamento, sem "verba"; ART; projeto básico adequado. |
| TCU, "Engenharia de Custos em Obras Públicas" (2026) | Peças: sintético, analítico, memória de quantitativos, curvas ABC, demonstrativos de encargos e de BDI, cotações. Administração local como item único de custo direto, medido pela execução financeira. Comparar onerado × desonerado e adotar o menor. |
| IBRAOP OT-IBR 001/2006 e 004/2012 | Conteúdo do projeto básico; precisão esperada do orçamento (± 10 % no projeto básico, ± 5 % no executivo). |
| SINAPI, cadernos técnicos | A composição se escolhe pela árvore de fatores, e a quantidade se mede pelo **critério da própria composição** (ex.: alvenaria por área líquida, descontando os vãos). |
| GOINFRA, Tabela de Obras Civis | Bimestral, onerada e desonerada, com demonstrativo de BDI próprio. Em 2026 o ISSQN saiu do BDI e passou a ser destacado na planilha. |

**Mudanças em curso** (apontadas pela pesquisa; conferir): reoneração da folha em degraus (2026, 2027, 2028),
nova jornada de trabalho a partir de dez/2026, CBS no lugar de PIS/Cofins em 2027, ISSQN fora do BDI da
GOINFRA. Consequência de projeto: **nada de percentual no código**; BDI, encargos e tributos são lidos da tabela
e do demonstrativo da data-base escolhida.

Não foi achada norma municipal que fixe BDI, administração local ou composição própria.

## 6. Como funciona

**Passo 1 — Entender o pedido** (o processo chegou à caixa da GERCON)
- A análise já classifica "Orçamento: elaboração a partir de projeto". Acrescenta-se: tipo de obra
  (infraestrutura, edificação, mista), natureza (obra nova, reforma, ampliação, remanescente), o que se pede
  (orçamento, TR, atualização de data-base, conferência de orçamento pronto) e a origem do recurso (com recurso
  da União, vale só a ordem do art. 23 § 2º).
- **Conferência de completude por disciplina**: arquitetura, fundações e estrutura, hidrossanitário, elétrica,
  incêndio, SPDA, climatização, lógica, memorial e especificações. Disciplina ausente ou sem prancha que permita
  medir vira pendência, e a resposta sugerida é devolver à unidade de origem dizendo o que falta. O robô não
  inventa projeto.

**Passo 2 — Levantar as quantidades**, disciplina por disciplina, em duas fontes independentes
- *Quadros do projetista*: quadro de áreas, de esquadrias, resumo de aço e de fôrmas, lista de materiais das
  instalações, quadro de cargas. Lidos do texto e das tabelas do PDF.
- *Medição do robô nas pranchas*: do DWG quando houver (`sei_dwg`); do PDF vetorial pela geometria e pela escala
  da prancha; em prancha digitalizada, pela leitura de cotas e textos. O Claude localiza e transcreve (qual
  prancha, qual ambiente, qual cota); **a conta é do Python**.
- Cada quantidade guarda origem, critério de medição e confiança. Diferença acima de 2 % ou 1 unidade entre as
  duas fontes vai para DIVERGÊNCIAS. O que só o quadro do projetista traz entra com aviso para o orçamentista
  rever (regra de 08/11/2026). O que não se mede vira item de DECISÕES, nunca zero silencioso.
- O critério de medição é o da composição que vai precificar o item.

**Passo 3 — Itens e preços**
- Estrutura do orçamento: a da unidade (seção 4). Para obra nova sem modelo, a sequência de 19 macro-serviços
  do FNDE como padrão (minha escolha).
- Catálogo de edificações: para cada serviço, a composição SINAPI escolhida pela árvore de fatores; sem
  SINAPI, GOINFRA Civil; sem as duas, composição própria com insumos de tabela; por último, cotação. É a ordem
  da IN SEMAD 001/2022.
- Preço onerado e desonerado da data-base, BDI normal e reduzido lidos do demonstrativo, comparados com as
  faixas do TCU. Administração local como item único. Canteiro e mobilização como custo direto.
- Item sem preço em tabela entra no Mapa de cotações **em branco**, com a especificação pronta para cotar.

**Passo 4 — Planilha e peças**
- Planilha no formato de obras civis da unidade, com as abas do robô (ORIGEM, DIVERGÊNCIAS, AVISOS, DECISÕES),
  nas versões onerada e desonerada, indicando a de menor valor.
- Memória de quantitativos analítica (uma linha por parcela, com a prancha), curva ABC de serviços e de
  insumos, demonstrativos de BDI e de encargos, cronograma proposto pelo robô e marcado como premissa.

**Passo 5 — Conferir, decidir, revisar, juntar**: iguais aos de hoje (🧑‍💼 Decisões, nova revisão quando o
projeto muda, conferência final que bloqueia a juntada com erro, 📎 só PDFs sem assinatura, com confirmação).

## 7. Entregas, cada uma utilizável sozinha

| Fase | O que entra | Para que serve já |
|---|---|---|
| 0 | Conferência reconhece a planilha de obras civis; índice ganha coeficientes do SINAPI, composições e BDI da GOINFRA civil, busca por descrição | Conferir orçamento de obra civil pronto e atualizar data-base |
| 1 | Entender o pedido, tipo de obra, completude por disciplina, resposta sugerida | Triagem dos processos que chegam |
| 2 | Levantamento pelos quadros do projetista (PDF), com memória | Memória de quantitativos e primeira planilha |
| 3 | Medição do robô nas pranchas e cruzamento | Divergências projetista × desenho |
| 4 | Catálogo, composições, BDI, cronograma, ABC, decisões, revisões, juntada | Orçamento completo |
| 5 | Teste cego contra um orçamento real da unidade | Saber quanto ele acerta |

## 8. Testes

- Cada leitor com teste de unidade e desenho ou PDF sintético montado no próprio teste (padrão da suíte atual).
- A planilha R05 da PEC como amostra de formato (estrutura, não quantidades).
- Teste cego (fase 5) com um par projeto + orçamento de obra nova; revisão adversária por agentes
  independentes antes de cada publicação.
- Publicação pela rotina de sempre: cópia de trabalho, suíte inteira, versão, manifesto, reinício com o robô
  ocioso.

## 9. Riscos

- **Leitura de arquitetura em PDF** é a parte mais incerta; em prancha digitalizada só há cota e texto. A fase 3
  pode ter de se limitar a algumas disciplinas.
- **Sem gabarito**, o acerto não se prova (seção 10).
- **Regras em mudança** entre dez/2026 e jan/2027 (encargos, tributos, ISSQN): mitigado pela leitura dos
  percentuais da data-base.
- **Uso do Claude**: cada orçamento usa bastante leitura, e hoje a medição de consumo do robô está parada.

## 10. O que falta decidir com o dono

Em ordem de peso (as quatro últimas vieram da leitura de um revisor independente, em 10/11/2026):

1. **Gabarito**: um par "projeto completo + orçamento final" de obra civil nova (um CMEI).
2. **Alcance**: só obra nova nesta entrega, ou também reforma, ampliação e obra mista (infraestrutura +
   edificação no mesmo orçamento)? Reforma pede demolições e separar o existente do novo; a mista pede juntar os
   dois fluxos de planilha. Proposta: obra nova primeiro.
3. **Planilha e tabelas**: usar a R05 da PEC como modelo ou há modelo próprio de obra nova? As células de preço
   continuam com PROCV para `K:\GER_CCV\40_Tabelas Atuais` (como na infraestrutura, para o orçamentista
   recalcular no Excel)? Se sim, é preciso uma cópia dessa pasta, ou ao menos dos arquivos de SINAPI e GOINFRA
   civil que a planilha usa, para conhecer a estrutura.
4. **BDI**: qual BDI a unidade usa hoje em obra civil e como trata o ISSQN depois que a GOINFRA o tirou do BDI?
   O SINAPI não publica BDI. Proposta: vale a aba BDI da planilha-modelo da unidade; o robô não calcula BDI, só
   o compara com as faixas do TCU e com o demonstrativo da GOINFRA e avisa a diferença.
5. **Cronograma**: o robô propõe (marcado como premissa) ou o orçamentista informa?
6. **Ordem das fases** da seção 7 e se alguma fica para depois.

## 11. Escolhas minhas, para o dono vetar se quiser

- **Coeficiente nunca é inventado.** Composição própria só entra se já existir numa planilha da unidade (banco
  de composições da unidade, semeado com as C01–C109 da PEC e alimentado a cada orçamento aprovado) ou se for
  composição de tabela. O que não tiver composição vai para DECISÕES e para o Mapa de cotações.
- **Administração local, canteiro e mobilização** não saem do desenho: o robô calcula com o prazo e a equipe
  informados no formulário de dados da obra e marca como premissa; sem esses dados, ficam em DECISÕES.
- **Catálogo de edificações misto**: começa com os serviços e códigos que a própria unidade já usou (PEC e os
  CMEIs que vierem). Serviço fora do catálogo é proposto pelo Claude, com a justificativa dos fatores da
  descrição do SINAPI, validado (código existe na data-base, unidade confere) e fica em DECISÕES até o
  orçamentista confirmar; confirmado, entra no catálogo.
- **Atualização de data-base (fase 0)**: item de SINAPI e de GOINFRA é reprecificado pelo código no mês novo;
  composição própria é recalculada pelos insumos; cotação não é atualizada, é marcada como vencida quando passa
  de 6 meses (IN SEMAD 001/2022, art. 8º, VI). Saem a planilha R+1 nos dois regimes e o relatório de diferenças.
