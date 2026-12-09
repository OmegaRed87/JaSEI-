# Orçamento de retomada de obra civil a partir do levantamento (GERCON): desenho

09/12/2026. Substitui, para a primeira entrega, o rascunho de 10/11/2026
(`2026-11-10-orcamento-obras-civis-design.md`), que continua valendo como pano de fundo: normativa, regras de
fracasso e reaproveitamento. As decisões estão marcadas assim: **(dono)** para decisões do dono e **(minha escolha)**
para escolhas minhas que ele pode vetar.

## 1. Intenção

A GERCON orça a conclusão de obras civis paradas: CMEI, escola, PEC, unidade de saúde. A supervisão de obras
(GERSOE) faz o levantamento do que falta. O orçamentista transforma esse levantamento numa planilha precificada.
O tempo vai quase todo nas **composições próprias**, isto é, nos serviços sem código em tabela, que ele monta
**adaptando uma composição oficial parecida** **(dono, 09/12)**.

O robô passa a fazer esse trabalho. Ele lê o levantamento do processo, transforma cada linha num item da planilha
(código de tabela ou composição adaptada), precifica na data-base e entrega a planilha completa, onerada e
desonerada, no formato da unidade. O orçamentista confere e decide.

**Por que agora:** o dono quer testar o módulo de orçamento num processo real com orçamento pronto, o
25.24.000019313-3 (CMEI Residencial Barravento). O módulo atual (📐 Orçar projeto) só faz infraestrutura.

## 2. Objetivos, o que fica de fora, o que seria fracasso

**Objetivos**
1. Ler os levantamentos de remanescentes do processo (memorial de cálculo, planilhas de hidrossanitário e de
   elétrica, memorial de revestimentos) e montar a lista de serviços a concluir. Cada serviço leva descrição,
   unidade, quantidade e origem (documento, página, linha).
2. Para cada serviço, escolher o item:
   - código SINAPI, GOINFRA civil ou ORSE da data-base, nessa ordem de preferência (IN SEMAD 004/2026, que
     revogou a 001/2022);
   - sem código adequado, uma **composição adaptada**;
   - sem composição possível, cotação, que entra no mapa de cotações em branco.
3. Montar a planilha completa no formato de obras civis da unidade: orçamento analítico por grupos,
   composições, memória de quantitativos, BDI, cronograma e curva ABC, nas versões onerada e desonerada. A de
   menor valor fica indicada como vantajosa.
4. Mostrar ao orçamentista as decisões item a item (🧑‍💼 Decisões, como na infraestrutura) e aceitar a planilha
   de volta com as correções.
5. Fazer o teste cego no Barravento: o robô parte só dos levantamentos e do processo, sem ver a planilha final,
   e o resultado é comparado com a planilha aprovada (doc 066, rev. 3, onerada, R$ 1.794.818,36).

**Fica de fora desta entrega**
- Obra nova, que mede no projeto: fica para a segunda entrega **(dono: "se for obra nova olhamos o projeto")**.
- Reforma, ampliação e obra mista **(minha escolha)**.
- Pedir cotação a fornecedor, assinar, tramitar e juntar ao SEI sem confirmação.
- Vistoria: o executado e o que falta vêm da GERSOE, não do robô.

**Seria fracasso mesmo funcionando** (as regras do módulo de infraestrutura continuam valendo)
- Coeficiente sem origem. Toda composição adaptada diz de qual composição oficial partiu, o que trocou e por quê.
- Código inexistente, de outra data-base ou de outro regime.
- Quantidade que não bate com o levantamento, ou linha do levantamento que some sem aviso.
- Item "verba" ou unidade genérica (Súmula TCU 258).
- Percentual de BDI, encargo ou tributo fixado no código. Esses valores vêm da tabela e do demonstrativo da
  data-base.
- Planilha que o orçamentista não consegue abrir e editar no Excel.

## 3. O que já existe (conferido em 09/12/2026)

- **Tabelas lidas pelo robô** (`sei_tabelas.py`, `sei_tabelas_unidade.py`, `tabelas/`):
  - SINAPI analítico com coeficientes por composição (`tabelas/analitico/SINAPI_2026-10.json`, 10.712
    composições, no formato `{"d","u","itens":[[C|I, código, coef]]}`);
  - índices de preço SINAPI e GOINFRA civil (`tabelas/indice/`);
  - composições abertas da unidade (11/11/2026).
- **ORSE:** só existe como planilha em `~/40_Tabelas Atuais/7-DIVERSAS/ORSE SINAPI OUTROS/` (a pasta `ORSE/`
  está vazia). O robô ainda não lê o ORSE.
- **BDI civil da unidade:** `~/40_Tabelas Atuais/11-BDI CIVIL/<mês>/BDI ONERADO|DESONERADO`.
- **Modelos de formato e bancos de composições da unidade** (planilhas editáveis em `~/GERCON`):
  - PEC Jardins do Cerrado e Buena Vista, R05 (set/2026);
  - Jardim Petrópolis, R12 (out/2026).

  As duas são retomadas.
- **Fluxo de infraestrutura que se reaproveita** (`jasei/unidades/gercon.py`, `sei_montagem.py`,
  `.claude/commands/orcar-projeto.md`):
  - revisões R<n>;
  - abas do robô (ORIGEM, DIVERGÊNCIAS, AVISOS, DECISÕES);
  - 🧑‍💼 Decisões, aprovação da planilha devolvida e conferência final;
  - juntada de PDFs com confirmação;
  - retomada por etapas e por grupos (fase 5, A3, 09/12) e admissão pelo carrossel de IAs.
- **O gabarito, o Barravento** (`caixa/2026-12-09/25_24_000019313-3/documentos/`):
  - levantamentos nos docs 034, 036, 037, 038 e 043;
  - planilha final nos docs 066 (onerada) e 040 (desonerada);
  - memorial da planilha no doc 065 e cotação no doc 064.

  A planilha tem 1.209 itens: 669 SINAPI, 283 GOINFRA e 257 composições próprias, em 108 grupos por bloco do
  CMEI Padrão. As referências são SINAPI ago/2026, GOINFRA jun/2026 e ORSE ago/2026, com BDI normal de 23,19 % e
  reduzido de 18,65 %. Só existe o texto e as imagens do PDF, não o Excel.

## 4. Caminhos considerados

1. **Assistente de composições** (o orçamentista pede, o robô devolve uma composição): pequeno, mas não monta a
   planilha.
2. **Planilha completa a partir do levantamento**: o que o teste do Barravento compara inteiro.
3. **O 1 primeiro e depois o 2.**

**Escolha do dono (09/12): o caminho 2.** As composições adaptadas são uma etapa interna da planilha, não um
produto separado.

## 5. Como funciona

**Passo 1. Entrada.** O processo está na caixa da GERCON com a classificação de orçamento. O orçamentista toca
em 📐 Orçar e o robô reconhece que é retomada de edificação. Pela análise do processo, ele reconhece o tipo de
obra, a natureza "conclusão" e a presença de levantamento de remanescentes. Se não houver levantamento legível,
a resposta é a pendência "falta o levantamento do que resta executar", sem chute.

**Passo 2. Lista de serviços.**
- O Claude lê os levantamentos e transcreve cada linha: grupo ou bloco, descrição, unidade, quantidade a
  concluir, documento, página e memória do cálculo quando houver.
- **A conta é do Python:** ele soma as parcelas, confere o total que o levantamento declara e marca as
  diferenças.
- Na planilha de hidrossanitário e de elétrica, a quantidade é a coluna "a concluir/residual". As linhas com "-"
  ficam fora, com registro.
- Linha que aparece em dois levantamentos vira um item, com aviso.

**Passo 3. Item para cada serviço, nesta ordem:**
1. **Banco da unidade (para achar candidatos; código oficial adequado vence, ver §10.3):** serviço igual ou equivalente já usado nas planilhas da unidade (PEC R05, Jardim
   Petrópolis R12 e as que vierem), com o mesmo código ou a mesma composição própria. **(minha escolha:** é o
   que o orçamentista faria primeiro).
2. **Código de tabela** pela descrição, com unidade compatível: SINAPI, depois GOINFRA civil, depois ORSE.
3. **Composição adaptada:**
   - o Claude escolhe a composição oficial mais parecida (SINAPI analítico; GOINFRA ou ORSE quando houver
     analítico) e propõe as trocas de insumo (por exemplo, bloco cerâmico por bloco de vidro) e os ajustes de
     coeficiente, cada um com a justificativa;
   - o Python valida: os códigos existem na data-base, as unidades conferem e as contas fecham;
   - insumo sem preço em tabela vira cotação.
4. **Cotação:** entra no mapa de cotações em branco, com a especificação pronta.

Todo item que não é igual ao banco nem código direto vai para 🧑‍💼 Decisões. Composição adaptada confirmada pelo
orçamentista entra no banco da unidade.

**Passo 4. Preço e planilha.**
- Preço onerado e desonerado da data-base escolhida (a mais recente de cada tabela, ou a que o orçamentista
  informar).
- BDI normal e reduzido lidos do demonstrativo da unidade na pasta do mês. A regra de qual item leva o BDI
  reduzido (equipamentos e materiais de fornecimento relevante) vem do modelo.
- Grupos por bloco e disciplina, como no modelo da unidade.
- Administração local e canteiro saem do prazo e da equipe informados em ✏️ Dados da obra. Sem esses dados, ficam
  em Decisões.
- Abas: orçamento analítico, composições, memória de quantitativos (uma linha por parcela, com a origem no
  levantamento), BDI, cronograma (proposto, marcado como premissa), curva ABC, mapa de cotações e as abas do
  robô.

**Passo 5. Conferir, decidir, revisar, juntar:** igual à infraestrutura. Orçamento grande demais para uma
chamada de IA é dividido por grupo do levantamento, com retomada por etapas (fase 5, A3).

## 6. Teste cego no Barravento e critério de acerto

- O robô roda com os levantamentos e o processo **sem** os docs 039, 040, 041, 042, 064, 065 e 066 (orçamentos e
  memoriais prontos), na mesma data-base da planilha (SINAPI ago/2026, GOINFRA jun/2026, ORSE ago/2026).
- A comparação é item a item, casando pela descrição e pelo código. Ela mede:
  - (a) itens do gabarito que o robô achou;
  - (b) mesmo código ou composição equivalente;
  - (c) quantidade a até 2 %;
  - (d) preço unitário a até 2 %;
  - (e) composições próprias: mesma base e coeficientes a até 5 %;
  - (f) total por grupo e total geral.
- Referência: o teste cego da infraestrutura (João Leite) teve 81 % dos itens a até 2 %. A meta inicial **(minha
  escolha)** é 80 % em (a) e (c) e 70 % em (b). Fica registrado o que errou e por quê.

## 7. Entregas

| Fase | Entra | Já serve para |
|---|---|---|
| 1 | Lista de serviços a partir dos levantamentos, com origem e conferência das somas | Memória de quantitativos |
| 2 | Leitura do ORSE; banco da unidade a partir da PEC R05 e do Jardim Petrópolis R12; busca por descrição | Achar o código de cada serviço |
| 3 | Composições adaptadas, com validação e Decisões | O trabalho que mais toma tempo |
| 4 | Planilha completa nos dois regimes, BDI, ABC, cronograma, revisões e juntada | Orçamento entregável |
| 5 | Teste cego no Barravento e relatório de acerto | Saber quanto acerta |

## 8. Restrições

- O robô não abre o SEI nem o Chrome para isso: usa só o que a coleta já guardou e as pastas `~/40_Tabelas
  Atuais` e `~/GERCON`.
- Nada vai ao SEI sem a confirmação do orçamentista.
- A IA passa pelo carrossel (`piloto.chamada`). Cada etapa grande é retomável.
- Memória do Pi: o SINAPI analítico tem cerca de 10 mil composições, e a leitura deve ser por índice, sem carregar
  tudo em toda chamada.
- A planilha sai em `.xlsx` editável, com fórmulas próprias (total = quantidade × preço; BDI aplicado por
  fórmula). Não usa PROCV para `K:\` **(minha escolha:** a pasta da rede não existe no Pi; os preços entram como
  valor, com a origem na aba ORIGEM).

## 9. O que fica para quem constrói

- O formato exato das abas, copiado do modelo da unidade (PEC R05 ou Jardim Petrópolis R12: o mais próximo de
  edificação).
- Como casar a descrição do levantamento com o banco e as tabelas: palavras, unidade e o índice de busca que já
  existe.
- A estrutura dos arquivos de trabalho na pasta da obra (`R<n>/`).
- O texto do cartão no Telegram, no padrão do robô (blocos, número clicável).

## 10. Decisões tomadas depois da leitura do construtor (09/12/2026)

Aprovadas pelo dono ("siga com sua proposta"):

1. **Evidência para mudar um coeficiente** (dono):
   - o robô faz sozinho, citando a fonte: (a) manter a mão de obra da composição oficial de base e trocar só o
     material, com o consumo por conta das dimensões; (b) tirar a produtividade de outra composição oficial mais
     parecida;
   - (c) experiência própria ou referência técnica (TCPO, catálogo de fabricante, composição de outra tabela) só
     entra como proposta em 🧑‍💼 Decisões, para o orçamentista confirmar;
   - nenhum número sem fonte.
2. **BDI** (dono): vale o demonstrativo mais recente que não seja posterior à data-base da planilha, com aviso no
   cartão quando o mês não coincidir com o das tabelas.
3. **Banco × código oficial:** o banco da unidade serve para achar candidatos. Havendo código oficial adequado, ele
   vence (IN SEMAD 004/2026). Composição própria do banco só entra onde não há código adequado. Isso corrige a
   ordem do passo 3.
4. **Componentes soltos:** linhas como poste, luminária e lâmpada são agrupadas em serviço instalado como a
   unidade fez no banco. Na dúvida, entram separadas em Decisões, sem cobrar a instalação duas vezes nem omiti-la.
5. **Quantidade:**
   - residual negativo vira zero, com aviso, e nunca compensa outro item;
   - quando as fontes divergem (memória por ambiente, total declarado, remanescentes), vale o levantamento de
     remanescentes, com aviso em DIVERGÊNCIAS.
6. **Cotações em branco:**
   - o orçamentista as preenche na planilha devolvida;
   - o robô recalcula as composições que usam aquele insumo;
   - enquanto houver cotação aberta, o cartão diz que o regime vantajoso ainda não pode ser indicado.
7. **Corte do teste cego:**
   - ficam de fora os docs 039, 040, 041, 042, 064, 065 e 066;
   - também ficam de fora as curvas ABC anteriores (014 e 015), a declaração de vantajosidade (047), o relatório
     que analisa o orçamento (055) e todo documento produzido depois do orçamento.
8. **Contagem do acerto:**
   - o denominador são os itens do gabarito;
   - várias linhas do levantamento que formam um item do gabarito contam como um acerto;
   - itens que o PDF do gabarito não permite conferir saem do denominador e são listados à parte.

## 11. Parâmetros legais: Lei nº 14.133/2021 e IN SEMAD nº 004/2026 (dono, 09/12/2026)

O dono mandou usar a Lei e a IN como parâmetro dos passos do orçamento. Os textos estão em
`normas/gercon/lei_14133_2021.txt` e `normas/gercon/in_004_2026_semad.txt`. As citações abaixo foram conferidas
nesses arquivos.

**11.1 Origem do recurso decide a ordem das fontes (Lei 14.133, art. 23, §§ 2º e 3º; IN 004, arts. 15, 16 e 17, § 3º).**
O robô identifica a origem do recurso no processo: termo de compromisso, convênio, fonte orçamentária,
solicitação financeira.
- **Com recurso da União** (no Barravento, o Termo de Compromisso PAC 2 nº 7844/2014, do FNDE, doc 021/075, junto
  com a fonte 220, além da fonte 101 municipal), vale só a ordem do art. 23, § 2º:
  - I: SINAPI, com custo menor ou igual à mediana (IN 004, art. 23, § 1º);
  - II: mídia especializada, tabela de referência aprovada pelo Poder Executivo federal e sítios com data e hora
    de acesso;
  - III: contratações similares de até 1 ano, atualizadas pelo INCC no caso de edificações (IN 004, art. 15, § 2º);
  - IV: base nacional de notas fiscais.

  Nesse caso, GOINFRA e ORSE **não** entram como parâmetro I (IN 004, art. 16, § 2º). O item que só tiver GOINFRA
  ou ORSE vai para Decisões, com o aviso "recurso da União: fonte fora da ordem do art. 23, § 2º; justificar ou
  trocar". A regra do instrumento de transferência também vale.
- **Recurso misto:** prevalece a regra mais restritiva (a da União) em todo o orçamento, com aviso **(minha
  escolha)**. O orçamentista pode separar as parcelas em Decisões.
- **Sem recurso da União:** SINAPI, depois GOINFRA (IN 004, art. 15, § 1º), depois outros sistemas oficiais
  formalmente aprovados, com justificativa de adequação (art. 16, § 1º). O ORSE entra aqui. A justificativa vai
  para a Justificativa do Preço Referencial (JPR).
- **Origem não identificada:** pendência "confirmar a origem do recurso", e a ordem da União vale até a
  confirmação **(minha escolha:** a mais restritiva é a mais segura).

No teste cego, o item do gabarito com GOINFRA ou ORSE em obra com recurso da União **não conta como erro do robô**.
Ele vai para uma lista à parte, "divergência normativa do gabarito".

**11.2 Cotação subsidiária (IN 004, art. 17; Lei, art. 23, § 1º, IV, aplicado por remissão).** A cotação só é
aberta quando não há referência adequada nas fontes da ordem, e essa inexistência é demonstrada (art. 17, § 3º).
O mapa de cotações traz:
- a composição analítica e a justificativa técnica;
- espaço para pelo menos 3 fornecedores, com a justificativa da escolha;
- a data de cada cotação, com alerta quando passar de 6 meses antes do edital (art. 17, § 1º);
- os documentos de origem.

Com menos de 3 preços válidos, vale a regra excepcional do art. 22, § 2º, citada no mapa.

**11.3 Edição das tabelas (IN 004, art. 18, §§ 2º e 3º).** Cada fonte usa a edição mais recente disponível e
tecnicamente aplicável, com competência, data-base e data de acesso. A edição anterior só entra com a
justificativa técnica registrada em Decisões. No teste cego, as edições são as do gabarito, porque o objetivo é
comparar. A atualização por índice, quando houver, registra o índice (INCC para edificação), o período e a memória
(art. 18, § 1º).

**11.4 Planilha (IN 004, art. 19).** Cada linha tem código quando houver, descrição, unidade, quantidade, preço
unitário, total e fonte do preço unitário (incisos I a III).
- "Verba" não se usa em regra. Uso excepcional só com composição ou orçamento estimado (§§ 1º e 2º), sempre em
  Decisões.
- O BDI e os encargos sociais são compatíveis com o objeto, o regime tributário e as condições de execução, e têm
  composição detalhada ou indicação do sistema de origem (§§ 3º e 5º). O BDI não pode ser reduzido só pela
  variação do ISS (§ 4º): se o BDI de um regime diferir do outro só pelo ISS, o robô avisa.
- O arquivo é editável (§ 5º, e art. 7º, § 5º).
- A ART do orçamento é exigida e fica como pendência para o orçamentista (§ 6º; IN TCM-GO 009/2023).

**11.5 Preço referencial e preço máximo (IN 004, art. 23, caput e § 1º; art. 28).**
- O preço de cada item sai das fontes na ordem, **sem exigir 3 cotações** (art. 23).
- O preço do SINAPI não passa da mediana (§ 1º).
- O preço máximo é o próprio preço referencial (art. 28). O robô nunca eleva o preço por cálculo sobre os preços
  coletados, como usar o maior preço ou somar o desvio padrão (art. 28, § 3º).
- Ajuste excepcional (art. 28, § 1º) só por decisão do orçamentista, com justificativa e memória.

**11.6 Rascunho da Justificativa do Preço Referencial (IN 004, arts. 6º, 7º e 19).** É uma nova saída, rascunho
para o orçamentista assinar. A aprovação é de outro agente público (art. 6º, § 2º). O rascunho traz o conteúdo
mínimo do art. 6º adaptado à obra:
- objeto e valor por bloco e total;
- fontes usadas, a ordem seguida e o porquê de cada fonte fora da ordem;
- data-base, competência e datas de acesso;
- cotações e o método aplicado a elas;
- origem do recurso e a regra aplicada;
- BDI e encargos, com a origem;
- a declaração de compatibilidade com o mercado, deixada em branco para o responsável.

Vai junto o quadro das cotações subsidiárias. Usa o modelo da unidade quando houver; no Barravento, o doc 048 é
um exemplo de formato, fora do teste cego.

**11.7 Taxa de risco (IN 004, art. 29):** só em contratação integrada ou semi-integrada com matriz de riscos.
Fora do escopo desta entrega. Se o processo trouxer matriz de riscos, fica uma pendência.

**11.8 Reajuste (Lei 14.133, art. 25, § 7º):** o cartão lembra que o edital precisa do índice de reajuste com
data-base vinculada à data do orçamento. O robô informa a data-base usada.

## 12. A mesma base legal no orçamento de infraestrutura (dono, 09/12/2026)

O dono mandou aplicar ao 📐 Orçar de infraestrutura (drenagem e pavimentação) o que for pertinente da seção 11.
Vale no fluxo de infraestrutura que já existe (`jasei/unidades/gercon.py`, `sei_montagem.py`,
`.claude/commands/orcar-projeto.md`). A montagem das abas L. GAP / L. PAV continua como está.

**Pertinente e aplicado:**
- **12.1 Origem do recurso e ordem das fontes (Lei 14.133, art. 23, §§ 2º e 3º; IN 004, arts. 15 e 16):** igual
  à 11.1. A diferença está no parâmetro I:
  - SICRO para infraestrutura de transportes, que inclui pavimentação viária;
  - SINAPI para as demais obras e serviços, como a drenagem urbana.

  A classificação de cada grupo fica registrada. Na dúvida, o item vai para Decisões **(minha escolha)**.
  - Com recurso da União, misto ou não identificado: GOINFRA e as tabelas da SEINFRA não entram como parâmetro I;
    o item vai para Decisões com o mesmo aviso.
  - Sem recurso da União: SICRO ou SINAPI, depois GOINFRA (art. 15, § 1º), depois outros sistemas oficiais com
    justificativa (art. 16, § 1º).
- **12.2 Cotação subsidiária:** igual à 11.2.
- **12.3 Edição das tabelas:** igual à 11.3. A atualização por índice usa preferencialmente o índice do DNIT na
  infraestrutura de transportes (IN 004, art. 18, § 1º).
- **12.4 Planilha:** igual à 11.4 (campos, verba, aviso de BDI só pelo ISS, ART como pendência).
- **12.5 Preço:** SICRO ou SINAPI até a mediana, e nada de elevar o preço (11.5).
- **12.6 Rascunho da Justificativa do Preço Referencial:** igual à 11.6.
- **12.7 Lembrete do índice de reajuste:** igual à 11.8.

**Não pertinente agora:** taxa de risco (11.7), salvo matriz de riscos no processo, que vira pendência.

**Regra máxima:** a montagem de infraestrutura não muda de resultado quando a origem do recurso é municipal e as
fontes já seguem a ordem. Muda só o que a Lei exige: avisos, Decisões, mapa de cotações e rascunho da JPR. Os
testes atuais de infraestrutura continuam passando sem alteração de expectativa, a não ser onde a regra nova
obriga a mudar, com justificativa.
