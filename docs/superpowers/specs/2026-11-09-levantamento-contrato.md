# Contrato do levantamento (etapa 2a → 2b), 09/11/2026

`sei_levantamento.levantamento(arquivos)` mantém as chaves antigas (`gap`, `pav`, `divergencias`, `sem_medida`, `erros`,
`arquivos`, `descartados`). `pav.trechos[*]` ganhou `tubo` e `largura_corte` (m; `None` fora da nota de recomposição).
`divergencias` ganhou o tipo `"comprimento (eixo do DWG) — conferir"` (trecho com eixo × quadro acima de 2 %).
Chaves novas, todas presentes mesmo vazias:

**`rede`** = `{"trechos": [...], "subredes": [...]}`
- trecho: `grupo` ("1", "2": nº da REDE no nome do arquivo), `de`, `para`, `quadro` (m), `dwg` (m, eixo de centro a
  centro do PV; `None` = PV de montante não desenhado), `dif_pct`, `origem`.
- subrede (trechos encadeados até o deságue): `grupo`, `pvs` (["PV 1", ...]), `sob_pavimento` (bool), `motivo`.

**`ramais`** = `{"projeto": T, "bl_avulsa": T, "fora": T, "itens": [...], "largura_recomposicao": {...}}`
- `T` = `{"n", "m", "com_corte": {"n", "m"}, "sem_corte": {"n", "m"}}`; em `projeto` e `bl_avulsa` também
  `area_recomposicao` (m² = com corte × largura; `None` sem largura). `n`/`m` incluem a premissa de PV ausente, que
  não entra em com nem sem corte (`corte` = `None`).
- `projeto`: ramais (PV-BL) e ligações BL-BL de PV do projeto (`NOME_PV` que não começa por "E") → orçamento.
  `bl_avulsa`: cor do projeto (`cores_projeto` em `modelos/gercon/camadas_cad.json`, 1 e 6) em PV existente → item
  próprio de DECISÕES. `fora`: outras cores em PV existente → só informativo, nunca vai à planilha.
- item: `grupo`, `subrede` ("rede 2 — PV 8" ou ""), `pv` ("12", "EX", "" ou "PV 25, PV 26" na premissa), `tipo`
  ("PV-BL" | "BL-BL" | "premissa"), `classe` ("projeto" | "bl_avulsa" | "fora"), `comp` (m, 2 casas), `cor` (ACI),
  `corte` (True | False | None), `motivo_corte`, `premissa` (bool), `origem` (arquivo, tipo, cor, X/Y do meio).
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
- `calcada_bl` — valor `None`, `n` = BL do quadro (área por BL do modelo);
- `cor_solucao` — valor `{"<cor>": "<solução>"}`; `comprimento_placas` — valor 20 (m por placa).

**`avisos`** = lista de frases (ex.: PV do quadro ausente no DWG, com m de tronco e nº de BL sem medição).

Regras: com corte = subrede sob pavimento existente (trecho ou ramal do projeto dentro de Pav-Rec, ou trecho na nota
de recomposição, comprimento ±2 %); fora dela, ramal dentro de Pav-Rec ou cruzando a camada `pavimento` (ASFALTO).
BL avulsa e BL-BL fora da rede do projeto: só o próprio ramal decide. Nada aqui traz geometria.
