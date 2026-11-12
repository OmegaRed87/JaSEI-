# Contrato do levantamento (etapa 2a → 2b), 09/11/2026

`sei_levantamento.levantamento(arquivos)` mantém as chaves antigas (`gap`, `pav`, `divergencias`, `sem_medida`, `erros`,
`arquivos`, `descartados`). `pav.trechos[*]` ganhou `tubo` e `largura_corte` (m; `None` fora da nota de recomposição).
`divergencias` ganhou o tipo `"comprimento (eixo do DWG) — conferir"` (trecho com eixo × quadro acima de 2 %).
Chaves novas, todas presentes mesmo vazias:

**`rede`** = `{"trechos": [...], "subredes": [...], "legenda": [...], "fora_do_orcamento": {...},
"bocas_de_lobo": {...}}`
- trecho: `grupo` ("1", "2": nº da REDE no nome do arquivo), `de`, `para`, `quadro` (m), `dwg` (m, eixo de centro a
  centro do PV; `None` = PV de montante não desenhado), `dif_pct`, `origem`, `cor` (ACI da polilinha medida; `None`
  sem desenho), `classe` ("a_executar" | "existente" | "executada" | `None` = sem legenda, cor fora dela ou trecho
  não desenhado: entra no orçamento, como antes), `legenda` (texto da linha da legenda ou `None`).
- subrede (trechos encadeados até o deságue): `grupo`, `pvs` (["PV 1", ...]), `sob_pavimento` (bool), `motivo`.
- `legenda` (11/11/2026): linhas da legenda de cada DWG de drenagem, `{"grupo", "tipo": "rede" | "bl", "texto",
  "cor", "classe", "origem"}`. Lida do próprio desenho (modelo ou folhas). Vale só o texto curto (≤ 60 caracteres)
  que está no bloco de um título "LEGENDA"/"LEGENDAS" (mesmo espaço, até 40 alturas de texto para os lados e 30 para
  baixo do título), começa por "Rede", "Galeria", "Tubulação" (tipo `rede`) ou "Boca de lobo", "BL" (tipo `bl`), não é
  de outra disciplina (esgoto, água, elétrica, gás, telefonia, fibra, iluminação) e diz a classe ("a ser executada",
  "a executar", "projetada", "a implantar" → `a_executar`; "executada", "executada em outro contrato" →
  `executada`; "existente" → `existente`; material, como "em concreto", não muda a classe). A amostra é a linha,
  polilinha ou hachura logo à esquerda, com o centro na altura do meio do texto (TEXT: ponto no pé; MTEXT: pela
  âncora `ancora` do `sei_dwg`, 1–3 topo, 4–6 meio, 7–9 pé); a cor é a resolvida ("pela camada" = cor da camada).
  Nenhuma cor fixa no código. Cor que a legenda põe em duas classes é descartada, com aviso de que a legenda se
  contradiz. Amostra dentro de bloco e legenda inteira num MTEXT não são lidas: com título e sem linha lida, o aviso
  diz "não foi possível ler a legenda".
- `fora_do_orcamento`: `{"trechos": [{"grupo", "de", "para", "comp" (m do quadro), "secao", "tipo", "bl" (do quadro),
  "classe", "origem" ("legenda do projeto: <texto> (cor N, DWG …); quadro: …")}], "m", "bl_quadro"}` — os trechos de
  classe `existente`/`executada`, com `pv_ligacao` (bool). **Saem de `gap.trechos`** (só o a executar vai à L. GAP),
  com duas exceções para o PV de montante (a planilha conta 1 PV na linha do trecho que sai dele):
  - **poço de ligação** (`pv_ligacao`): trecho fora do orçamento cujo PV de montante é a executar (círculo na cor a
    executar ou recebe trecho a executar) — a linha fica em `gap.trechos` só com o PV (`comp`, `bl`, `vol_esc`,
    `vol_reat`, `escoramento` = 0; `pv_ligacao: True`; `origem` = a do quadro + "— poço de ligação à rede
    executada…");
  - **PV existente** (`pv_existente: True` no trecho de `gap.trechos`): trecho a executar cujo PV de montante está
    desenhado como existente/executado e não recebe trecho a executar — a 2b zera, nessa linha, as colunas que contam
    o PV (do título "POÇOS DE VISITA" até antes de "ESCORAMENTO"); sem essas colunas no modelo, avisa.
  O PV que só recebe rede existente/executada sai com a linha do trecho. `rede.trechos` leva também `pv_ligacao` e
  `pv_existente`. A legenda é aplicada depois da troca do quadro pela revisão maior (`_revisao_dos_quadros`).
- `bocas_de_lobo`: `{classe | "sem legenda": n}` — grupos de caixas de BL (caixas encostadas = 1) ligados a algum ramal
  do levantamento, pela cor da caixa na legenda de boca de lobo. Só informativo.

**`ramais`** = `{"projeto": T, "bl_avulsa": T, "fora": T, "existente": T, "executada": T, "itens": [...],
"largura_recomposicao": {...}}`
- `T` = `{"n", "m", "com_corte": {"n", "m"}, "sem_corte": {"n", "m"}}`; em `projeto` e `bl_avulsa` também
  `area_recomposicao` (m² = com corte × largura; `None` sem largura). `n`/`m` incluem a premissa de PV ausente, que
  não entra em com nem sem corte (`corte` = `None`).
- `projeto`: ramais (PV-BL) e ligações BL-BL de PV do projeto (`NOME_PV` que não começa por "E") → orçamento.
  `bl_avulsa`: a executar em PV existente → linha e item próprios de DECISÕES. `existente` / `executada`: pela
  legenda do desenho (cor do ramal) → fora do orçamento, somados à parte. `fora`: cor que a legenda não explica em PV
  existente → só informativo. Só `projeto` e `bl_avulsa` vão à planilha.
- Com legenda, a cor do ramal na legenda manda (a executar em PV existente = `bl_avulsa`); sem legenda, ou cor fora
  dela, vale a regra de antes: `bl_avulsa` = cor do projeto (`cores_projeto` em `modelos/gercon/camadas_cad.json`,
  1 e 6) em PV existente. Em todos os casos "PV existente" = `NOME_PV` que começa por "E".
- item: `grupo`, `subrede` ("rede 2 — PV 8" ou ""), `pv` ("12", "EX", "" ou "PV 25, PV 26" na premissa), `tipo`
  ("PV-BL" | "BL-BL" | "premissa"), `classe` ("projeto" | "bl_avulsa" | "fora" | "existente" | "executada"), `comp`
  (m, 2 casas), `cor` (ACI), `corte` (True | False | None), `motivo_corte`, `premissa` (bool), `legenda` (texto da
  legenda que classificou o ramal ou `None`), `origem` (arquivo, tipo, cor, X/Y do meio).
- `largura_recomposicao`: `{"valor": 0.72 | None, "tubo": 0.40 | None, "premissa": bool, "origem"}` — do projetista
  (nota, linhas que começam por "BL", moda da largura do corte); sem nota, `valor` `None` e `premissa` True: a 2b usa
  a largura de vala do ramal da `L. GAP`.

**`recuperacao`** = `{"restauracao": R | None, "pav_rec": P | None}`
- `R` = `{"arquivo", "cores": [{"cor", "camada", "area", "placas", "comprimento" (placas × 20 m), "largura_media",
  "solucao_sugerida" ("1", "2", ... ou None), "origem"}], "solucoes": {"1": {"sub-base": 0.20, "base": 0.15,
  "cbuq": 0.05}, "2": {"fresagem": 0.03, "cbuq": 0.03}, ...} (m; chaves possíveis: sub-base, base, cbuq, fresagem,
  remoção), "sugestao": True}`. Cores em ordem de área decrescente. A ligação cor → solução é sempre sugestão.
- `P` = `{"tipos": {"1": {"area", "hachuras", "camada"}, ...}, "uniao" (m², Tipo 1 ∪ Tipo 2 sem dupla contagem),
  "copia" (texto: qual cópia valeu e quantas hachuras saíram), "origem"}`. Espessura por Tipo não é medida.

**`premissas`** = lista de `{"id", "item", "valor", "unidade", "texto", "origem"}` (+ `"n"` quando conta BL). O `texto`
começa por "premissa declarada —" ou "sugestão do robô —" e vai como está para ORIGEM e DECISÕES. `id` estável:
- `ramais_pv_ausente:<grupo>` — valor m = nº de BL do quadro × média dos ramais PV-BL do projeto da rede (`n` = BL);
- `largura_recomposicao_ramal` — só sem nota (valor `None`: preencher com a da planilha);
- `comprimento_ramal_desenhado`, `profundidade_ramal` — valor `None` (texto explica; a profundidade é a do modelo);
- `calcada_bl` — valor `None`, `n` = BL do quadro nos trechos a executar (área por BL do modelo);
- `cor_solucao` — valor `{"<cor>": "<solução>"}`; `comprimento_placas` — valor 20 (m por placa).

**`avisos`** = lista de frases (ex.: PV do quadro ausente no DWG, com m de tronco e nº de BL sem medição). Da
legenda: desenho sem legenda, ou com título LEGENDA mas sem linha lida (regra de antes); legenda que dá duas classes à
mesma cor; cor de trecho ou de ramal fora da legenda; trecho não desenhado (classe não lida, entra); poço de ligação
mantido e PV existente não contado; o que
ficou fora do orçamento por classe (m de rede por diâmetro e trechos, BL do quadro, ramais); BL avulsas a executar pela
legenda; contagem das bocas de lobo ligadas aos ramais por classe. A 2b leva os avisos à aba AVISOS e à mensagem do
bot, cada trecho fora do orçamento a uma linha da ORIGEM, e o aviso das bocas de lobo diz quantas BL do quadro saíram.

Regras: com corte = subrede sob pavimento existente (trecho ou ramal do projeto dentro de Pav-Rec, ou trecho na nota
de recomposição, comprimento ±2 %); fora dela, ramal dentro de Pav-Rec ou cruzando a camada `pavimento` (ASFALTO).
BL avulsa e BL-BL fora da rede do projeto: só o próprio ramal decide. Nada aqui traz geometria.

**Escopo do pedido** (11/11/2026, task 12): `levantamento(arquivos, escopo=None, o_que_entra=None)`; `escopo` é o
`demanda.escopo` da análise do processo (`.claude/roteiros/orcamento_gercon.md`) ou o `escopo:` do formulário do bot,
que vale mais. O que a legenda marca como existente ou executado fica **fora** em qualquer escopo (é o desenho dizendo
que já está feito); o escopo muda os avisos e o que se pede para confirmar. O primeiro de `avisos`, quando há:
- `None` (o processo não diz) ou `"tudo"` (regra): projeto sem legenda é o normal — nenhum aviso de "não traz
  legenda" nem de cor fora da legenda. Desenho com executado em outro contrato → 1º aviso "O processo pede obra nova,
  mas o projeto marca N m de rede[, N ramal(is)] e N bocas de lobo como executados em outro contrato; deixei fora.
  Confirme se é remanescente." (com `None`: "O processo não diz se é obra nova ou remanescente (considerei obra nova),
  mas …"), e os trechos executados ficam em `gap.trechos` como linhas zeradas para decisão: `fora_legenda: True`,
  `comp_projeto` (m do quadro), `comp`/`bl`/volumes/`escoramento` = 0, `pv_fora` (sem poço de ligação: a 2b zera as
  colunas de PV), `bl_projeto` (B.L do quadro). A 2b põe essas linhas no item `L. GAP:executado_outro_contrato`
  (valor = soma de `comp_projeto`); "alterar" para o comprimento devolve tubo e PV (as escritas guardam o valor do
  modelo em `original`) e as bocas de lobo desses trechos (a calçada das BL e a soma da coluna B.L passam a contar
  `bl_projeto`). Os ramais executados **não** voltam: o aviso e a descrição do item dizem "os N ramais (X m) não
  voltam: lance-os nos itens de ramal". Só ramais ou BL executados, sem trecho de tronco: o aviso não fala em metros
  de rede e diz que não há item de decisão para incluir.
- `"remanescente"`: legenda com "executada" → informação normal (o que ficou fora). Sem legenda de executado (ou sem
  legenda) → 1º aviso "O processo pede só o remanescente, mas o projeto não separa o que já foi executado: orcei tudo.
  Peça o levantamento do que foi executado."
- `"parcial"`: 1º aviso "O pedido é só de <o_que_entra>: o robô mediu o projeto inteiro; retire nas decisões o que não
  entra." (o "não traz legenda" continua).
- `"a confirmar"`: como a contradição de obra nova ("A análise do processo não fechou o escopo (obra nova ou
  remanescente), e o projeto marca …"), ou, sem executado no desenho, "… e o projeto não separa o que já foi
  executado: orcei tudo. Confirme o escopo."; linhas zeradas para decisão como em obra nova.
- "Rede existente" fica fora em todos, sem aviso de contradição e sem item de decisão (é onde a obra se liga).
O bot (`sei_bot.escopo_do_orcamento`) começa a resposta ao servidor por "🎯 Escopo: … — informado no formulário" /
"— da análise do processo: <fonte>" / "(premissa) — O processo não diz se é obra nova ou remanescente: considerei obra
nova, orçando tudo o que o projeto traz." (com `demanda.escopo` "não se aplica": "A análise do processo marcou que o
escopo não se aplica a este pedido; considerei obra nova…"). `demanda` malformada ou `analise.json` ilegível = sem
escopo.
