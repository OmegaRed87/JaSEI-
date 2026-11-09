# Orçamento a partir de projeto (GERCON) — desenho

Data: 08/11/2026. Origem: item 3 do § 5.6 de `2026-11-06-multi-unidade-gercon-licitacao-design.md`.
Marcação: **[usuário]** = dito pelo usuário; **[minha decisão]** = escolhido por mim, pode ser revisto.

## 1. Intenção

O projeto chega à GERCON **completo, pronto para orçar** [usuário]. Hoje o orçamentista refaz o trabalho
do projetista: abre os desenhos e confere cada medida contra os quadros de quantidades e as notas de
serviço, mesmo quando eles vêm completos [usuário]. A dor maior é o **retrabalho a cada revisão nova do
projeto** [usuário].

O robô passa a fazer esse primeiro passe: mede, confere, monta a planilha no formato da unidade e, numa
revisão nova, mostra só o que mudou. O orçamentista recebe uma planilha para conferir — não para digitar —
e, quando aprovar, o próprio robô pode juntá-la ao processo no SEI [usuário: "a melhor forma para o
orçamentista pegar a planilha, conferir e às vezes o próprio script já disponibilizar no SEI"].

## 2. Objetivos

1. **Levantar as quantidades sozinho** a partir de DWG/DXF, PDF de pranchas e memoriais [usuário].
2. **Cruzar com os quadros e notas do projetista** e listar as divergências com local (prancha, estaca,
   trecho, nota) e tamanho (diferença absoluta e %) [usuário].
3. **Montar os itens** com código SINAPI/SICRO/GOINFRA da data-base escolhida, memória de cálculo com a
   origem de cada número, na planilha da unidade [usuário].
4. **Comparar revisões do projeto**: itens que entram/saem, quantidades que sobem/descem, valor que muda
   [usuário].
5. **Disponibilizar no SEI**, como documento externo, depois do OK do orçamentista [usuário + regra
   operacional: nada vai ao SEI sem OK explícito].

## 3. Não-objetivos (agora)

- **Edificações**: fica para a segunda etapa (arquitetura, estrutura, instalações). Este desenho cobre
  **infraestrutura urbana**: pavimentação, drenagem/galerias (GAP), meio-fio/sarjeta, terraplenagem,
  sinalização, preliminares e projeto executivo [minha decisão: infra primeiro, o usuário deixou a ordem
  comigo].
- Corrigir o projeto: o robô aponta a divergência, não altera o desenho nem o quadro do projetista.
- Assinar ou tramitar no SEI.
- Cronograma físico-financeiro e eventograma completos: o robô preenche o que a planilha-modelo já calcula
  por fórmula; não redesenha cronograma [minha decisão].
- Cotação de mercado: itens sem código oficial vão para a lista "precisa de cotação", não são inventados.

## 4. Anti-objetivos (falha mesmo que "funcione")

- Quantidade sem origem rastreável (arquivo + prancha/camada/estaca ou cálculo) [usuário].
- Código de composição inventado ou de outra data-base/UF/regime sem aviso [usuário].
- Divergência escondida ou "resolvida" em silêncio escolhendo um dos lados [usuário].
- Planilha que o orçamentista não consegue continuar editando no Excel (fórmulas quebradas, valores
  colados por cima de fórmulas da planilha-modelo).
- Documento colocado no SEI sem OK explícito.

## 5. Como funciona (fluxo)

### 5.1 Entrada

- **De onde vêm os projetos** [minha decisão]: dos dois lugares —
  (a) anexos do processo já coletados pelo robô (`caixa/<processo>/documentos/`, inclusive DWG que o
  `sei_dwg.preparar` já baixa e lê); (b) arquivos mandados ao robô no Telegram (zip, DWG, PDF, XLSX),
  como já ocorre com a conferência de planilha (`baixar_do_telegram`).
- **Gatilho**: botão "📐 Orçar projeto" no cartão do processo da GERCON e comando ao mandar um zip de
  projeto. Antes de começar o robô pergunta, num cartão só: data-base (padrão: a mais recente na
  biblioteca `tabelas/`), onerado/desonerado (padrão: os dois, como a unidade faz), BDI (padrão:
  22,00% / 18,98% reduzido do RESUMO da planilha-modelo) e qual planilha-modelo usar.
- Roda como trabalho pesado (fila das profundas, com teto de consumo), não no meio do dia se a fila
  estiver cheia [minha decisão: reaproveita `PROFUNDA_AUTO`/teto de consumo].

### 5.2 Levantamento (o robô mede)

Por disciplina, gera uma **lista de levantamento** — cada linha: grandeza, valor, unidade, origem
(arquivo, prancha, camada/bloco, estaca ou coordenadas) e método (medido no DWG, lido do PDF, calculado).

- **DWG/DXF** (principal): `sei_dwg` já extrai entidades, comprimentos, áreas e textos por camada.
  Ampliar para: comprimentos de redes por diâmetro (camada/legenda), contagem de blocos (bocas de lobo,
  poços de visita, caixas), áreas de pavimento por polígono/hachura, extensão de meio-fio, cotas e
  profundidades de PV lidas dos textos.
- **PDF de pranchas**: texto vetorial (pymupdf) para quadros, notas de serviço e legendas; OCR (tesseract)
  só quando não houver texto. Medida geométrica em PDF só com escala lida da prancha e marcada
  "medida em PDF — conferir" [minha decisão: PDF é fonte de conferência, DWG é fonte de medida].
- **Memoriais**: espessuras de camadas, larguras de pista, especificações (classe do tubo, tipo de CBUQ).
- **Terraplenagem**: volumes vêm das notas de serviço/seções do projetista; o robô confere somas e
  coerência com as larguras/estacas, sem recalcular seção a seção [minha decisão; recalcular volumes a
  partir de superfície fica fora desta etapa].
- O que não der para medir vira item "sem medida própria — usado o quadro do projetista", visível.

### 5.3 Conferência contra o projetista

- Lê os quadros de quantidades e notas de serviço (PDF/XLSX) e casa linha a linha com o levantamento.
- **Divergência** quando a diferença passa de uma tolerância por tipo de grandeza [minha decisão:
  padrão 2% ou 1 unidade para contagens, ajustável no CLAUDE.md da GERCON].
- Saída: aba **DIVERGÊNCIAS** (e mensagem no Telegram com as maiores): item, valor do robô, valor do
  projetista, diferença, onde olhar. Nenhuma divergência é resolvida pelo robô.
- **Qual número vai para a planilha** [minha decisão]: o do projetista, quando existir, com a divergência
  destacada; o do robô quando o projetista não informou. O orçamentista troca célula a célula se quiser.

### 5.4 Montagem da planilha

- **Base = planilha-modelo da própria unidade** [minha decisão, a partir do pedido do usuário de que o
  orçamentista "pegue e confira"]: o robô copia a pasta de trabalho de um orçamento anterior escolhido
  como modelo (gabaritos: Rua da Divisa R03 e João Leite R07) e **preenche as abas de levantamento**
  (L PAV, L GAP, L INT, L BACIA…) e as linhas de itens (TABELA, CÓD, DESCRIÇÃO, UN, QUANT., MEMÓRIA DE
  CÁLCULO), mantendo as fórmulas de preço (PROCV na `40_Tabelas Atuais`), BDI, RESUMO e totais.
  Onde a planilha-modelo tem fórmula, o robô não escreve valor por cima.
- Códigos: busca no índice de `sei_tabelas` (SINAPI GO, SICRO GO, GOINFRA) pela data-base escolhida.
  Prioridade de fonte segue a planilha-modelo da unidade (ex.: SICRO para pavimentação, SINAPI para
  drenagem urbana) [minha decisão: herdar da planilha-modelo; o `CLAUDE.md` da GERCON pode fixar].
  Se o item não existe na tabela da data-base: lista "precisa de composição própria ou cotação".
- **Memória de cálculo**: cada quantidade com a conta e a origem (ex.: "312,40 m × 7,00 m = 2.186,80 m²
  — DWG PAV-03, camada PISTA, estacas 0 a 15+12,40").
- O texto herdado da planilha-modelo (nome de outra obra, processo, data) é trocado ou apagado e
  conferido no fim (o teste do ETP achou "CMEI Jardim Real" herdado).
- Ao final, roda a **conferência existente** (`sei_orcamento.conferir`) na planilha gerada: contas, BDI,
  totais, vínculos externos, preço oficial pelo código. Erro da conferência bloqueia a etapa do SEI.
- Recalcula com LibreOffice (perfil próprio, `para_xlsx`) para entregar valores já calculados.

### 5.5 Revisão nova do projeto

- Cada orçamento guarda o levantamento em JSON (`minutas/orcamento/<processo>/R<n>_levantamento.json`)
  junto com a planilha.
- Revisão nova (novos arquivos do projeto no processo ou mandados ao robô): refaz o levantamento e gera
  **aba COMPARATIVO** + mensagem: itens novos, retirados, quantidades que subiram/desceram (com %),
  impacto no valor total. A planilha R+1 parte da planilha anterior **com as edições do orçamentista**
  (o robô relê a última planilha aprovada, não a sua própria versão), trocando só as quantidades que
  mudaram, e marca as células alteradas.
- Identificação da revisão: pelo carimbo da prancha (REV/R0x) e data do arquivo; na dúvida, pergunta.

### 5.6 Entrega e SEI

1. Telegram: cartão com o resumo (valor total onerado/desonerado, nº de itens, nº de divergências, itens
   sem código), a planilha `.xlsx`, a lista de divergências e, se houver, o comparativo.
2. O orçamentista baixa, confere/edita e devolve a planilha ao robô (ou aprova como está).
3. Botão **"📎 Juntar ao SEI"**: roda a conferência na versão final, exporta os PDFs (Anexos V e VIII) e os inclui como documentos externos
   pelo caminho que já existe (`sei_preparar.py externo`), sem assinar nem tramitar. Opcional: redigir o
   despacho de encaminhamento do orçamento (peça já existente em `modelos/gercon/pecas/`).
4. A versão aprovada passa a ser a base da próxima revisão.

### 5.7 Decisões depois da revisão do construtor

- **Formato** [usuário]: entrega em **.xlsx**. A planilha-modelo .xls é convertida uma vez pelo
  LibreOffice; o robô grava com openpyxl.
- **O que vai ao SEI** [usuário]: **só os PDFs**, sem assinatura: Anexo V onerado, Anexo V desonerado e
  Anexo VIII (memória). O robô exporta os PDFs da versão aprovada pelo LibreOffice.
- **Arquivos** [minha decisão]: segue o formato da unidade. Um orçamento são três pastas de trabalho
  geradas juntas a partir do mesmo levantamento (onerado, desonerado e Memória de Cálculo, o Anexo VIII),
  e a curva ABC fica na planilha, como no modelo. O robô confere que as três batem entre si; no R07 real
  a memória estava fora de sincronia.
- **PROCV** [minha decisão]: o arquivo entregue mantém o caminho de rede da unidade
  (`GER_CCV/40_Tabelas Atuais`) para recalcular no PC do orçamentista. O robô recalcula uma cópia que
  aponta para a biblioteca local (`tabelas/40_Tabelas Atuais`) só para conferir os valores.
- **O que não vem do desenho** [minha decisão]: distâncias de transporte, administração local,
  mobilização e cotações. Partem da planilha-modelo e são mostrados no cartão de início para confirmar
  ou trocar. Na planilha ficam marcados "premissa — conferir", com a origem.
- **Itens que o quadro do projetista não traz** (ex.: sinalização) [minha decisão]: o robô sugere numa
  lista separada, "itens sugeridos", e não os põe no orçamento sem o orçamentista aceitar.
- **Versão aprovada** [minha decisão]: é a última que voltou pelo Telegram ou passou pelo 📎. Se aparecer
  no processo do SEI uma planilha mais nova (a coleta já baixa os anexos), o robô avisa e pergunta se
  deve usá-la como base.

## 6. Restrições

- Raspberry Pi: LibreOffice e leitura de DWG grandes são lentos; rodar em fila, de preferência à noite,
  com aviso de tempo estimado.
- Consumo do Claude: o modelo decide casamento de itens e códigos; a geometria e as contas são feitas em
  Python, não pelo modelo [minha decisão]. Teto de consumo por orçamento.
- Planilhas reais da unidade (Excel, com PROCV para outra pasta): preservar fórmulas e formatação ao
  gravar (openpyxl sem `data_only`), sem quebrar os vínculos.
- Lei 14.133 e IN da unidade como base normativa; data-base e fonte declaradas no RESUMO.
- Nada no SEI sem OK; não matar processos do robô; sem commit manual.

## 7. Validação (como saber que ficou bom)

Teste cego com os orçamentos reais já feitos pela unidade [minha decisão]: Rua da Divisa R03 e João Leite
R07 — dar ao robô só o projeto e comparar com a planilha real: itens encontrados, quantidades por item
(meta: 90% dos itens com diferença ≤ 2%, cada diferença maior explicada), códigos iguais ou equivalentes,
valor total. Comparativo de revisões testado com duas revisões reais do mesmo projeto, se existirem.

**Dados do teste** [usuário]: começar pela **João Leite**, com os DWG e quadros que já estão em
`~/GERCON` (PAV e GAP rev 03). A revisão pode não ser a do R07: toda diferença precisa ser explicada como
"revisão diferente", "erro do robô" ou "erro da planilha". A Rua da Divisa fica de fora até haver arquivos
do projeto.

## 8. Fica para o construtor

Estrutura dos módulos (sugestão: `sei_levantamento.py` para a medição, montagem dentro de
`sei_orcamento.py`), formato exato dos JSON, mapeamento de camadas DWG → grandeza (começar pelas camadas
dos dois gabaritos e aprender por unidade), estratégia de casamento item a item, texto dos cartões.
