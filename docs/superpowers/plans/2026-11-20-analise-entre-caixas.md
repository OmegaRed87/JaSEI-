# Análise aproveitada entre caixas — plano

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Steps use `- [ ]`.

**Goal:** quando o processo chega à caixa B sem coleta própria e outra unidade já tem análise completa ou minuciosa
dele, a análise da outra vira `analise_anterior.json` de B e a análise de B é o complemento incremental pela função.

**Architecture:** reaproveita a análise incremental que já existe: a coleta de B copia a análise e monta
`reg["_novidades_analise"]` (o gatilho do bloco "ANÁLISE INCREMENTAL"); uma regra nova diz o que vale e o que se
refaz; o carimbo da análise leva a marca de origem para o `analise.json`, e o cartão a mostra.

**Tech Stack:** Python 3, unittest. **Spec:** `docs/superpowers/specs/2026-11-20-analise-entre-caixas-design.md`

## Global Constraints
- Só copia análise de profundidade "completa" ou "minuciosa" (`sei_resumo.profundidade_de`); triagem não serve.
- A análise da própria caixa nunca é sobrescrita (`copiar_extras` já não troca arquivo mais novo; a função nova só
  roda quando B não tem coleta própria). Entre outras unidades, vale a análise mais recente (mtime).
- Marca: `"de_outra_unidade": {"unidade": "<SIGLA>", "analisado_em": "<AAAA-MM-DD HH:MM>", "profundidade": "<prof>"}`.
- Linha do `para_analise.txt`, exata: `A análise anterior é da <UNIDADE>, de dd/mm (<profundidade>). A leitura do
  processo vale; refaça só o que é da função desta unidade (.claude/regras/analise_de_outra_unidade.md).`
- Cartão: `📎 Partiu da análise da <UNIDADE> de dd/mm`.
- Minutas e documentos redigidos não são copiados.
- Não rodar `sei_caixa.py` nem tocar no SEI/Chrome.

## Review Focus
1. Outra unidade com `analise.json` numa pasta de dia mais nova que a `pasta` do estado (a profunda grava na coleta
   mais recente): deve achar a mais nova. → teste na Task 1.
2. `analise.json` ilegível ou sem profundidade na outra unidade: não copia, não quebra a coleta. → teste na Task 1.
3. Processo coletado só pela própria unidade (nenhuma outra): nada muda. → teste na Task 1.
4. O Claude copiou `"unidade": "<outra>"` da anterior para a análise nova: o carimbo corrige para a unidade ativa. →
   teste na Task 2.
5. A minuciosa da outra unidade não volta à fila: a incremental mantém a profundidade (regra existente) e
   `candidatos_minuciosa` já pula minuciosa. Nenhum código novo; conferir na revisão.

---

### Task 1: cópia na coleta + linha no para_analise (sei_caixa.py)

**Files:** Modify `sei_caixa.py` (perto de `ligar_de_outra_unidade` ~3464; chamada ~3741; bloco incremental ~2350).
Test: `tests/test_analise_de_outra_unidade.py` (novo; cabeçalho de stub do playwright igual a
`tests/test_extras_profunda.py`).

**Interfaces — Produces:**
`analise_de_outra_unidade(numero: str, chaves: list[str], ids: list[str], docs: list[dict], pasta_proc: Path) -> dict | None`
- Procura, como `ligar_de_outra_unidade`, os `estado/<slug>.json` das outras unidades (`sei_unidades.BASE/estado` =
  GEREST, `BASE/unidades/<SIGLA>/estado` = SIGLA; pula a raiz ativa). Para cada uma, o `analise.json` mais novo
  (mtime) entre a `pasta` do estado e `<raiz da unidade>/caixa/????-??-??/<pasta.name>/analise.json`.
- Descarta ilegível ou profundidade fora de completa/minuciosa; fica com o mais novo de todos.
- Se `pasta_proc/analise.json` ou `pasta_proc/analise_anterior.json` já existe, não faz nada (None).
- Grava `pasta_proc/analise_anterior.json` (o JSON da outra + `de_outra_unidade`; sigla = campo `unidade` da análise
  sem o prefixo "SEINFRA/", ou a da pasta), e copia da mesma pasta de origem, se existirem e B não tiver:
  `correcao.json`, `calculos_entrada.json`, `analises_docs/` (copytree).
- Devolve o dict para `reg["_novidades_analise"]`: `{"desde": <analisado_em[:16]>, "andamentos": [chaves que não
  estão nas chaves do estado da outra, parte depois do 2º "|"][:30], "ids_novos": [d["id"] de docs fora dos ids do
  estado da outra], "ids_antes_nao_lidos": []}` (mesmo formato do bloco existente ~3721).
- Chamada: no ramo `if not (pasta_ant and (pasta_ant / "documentos").exists()):` (~3740), antes de
  `ligar_de_outra_unidade`: `nov = analise_de_outra_unidade(numero, chaves, ids, docs, pasta_proc)`; se `nov` e não
  há `reg.get("_novidades_analise")`, `reg["_novidades_analise"] = nov`. Exceção dentro dela: imprime e devolve None.

**Bloco incremental (~2355):** se `analise_anterior.json` tem `de_outra_unidade`, insere a linha exata das
Global Constraints logo depois da 2ª linha do bloco (dd/mm a partir de `analisado_em`).

- [ ] Testes (falham antes): `test_copia_completa_da_outra_unidade` (marca certa, correcao.json e analises_docs
  copiados, novidades com andamento e id novos), `test_triagem_nao_e_copiada`, `test_analise_propria_nao_e_trocada`,
  `test_vale_a_mais_recente` (duas unidades), `test_acha_analise_em_pasta_de_dia_mais_nova`,
  `test_analise_ilegivel_nao_quebra`, `test_linha_no_para_analise` (chama `gravar_processo` ou só o trecho, o que for
  mais simples, e acha a linha exata).
- [ ] Implementar; `python3 -m unittest tests.test_analise_de_outra_unidade tests.test_extras_profunda -v` passa.
- [ ] Commit.

### Task 2: marca na análise gravada + rodapé do cartão

**Files:** Modify `jasei/analise.py:carimbar_arquivo` (~308), `sei_resumo.py` (cartão, linha "📎 N documentos" ~808).
Test: `tests/test_analise_de_outra_unidade_cartao.py` (novo).

- `carimbar_arquivo`: se `arq.parent/"analise_anterior.json"` tem `de_outra_unidade` e `a` não tem, copia a marca
  para `a` e força `a["unidade"] = sei_unidades.ativa()`.
- Cartão: se `a.get("de_outra_unidade")`, acrescenta `📎 Partiu da análise da <UNIDADE> de dd/mm` (h() no texto)
  logo antes da linha `LINHA` + "📎 N documentos". Vale também quando `a` é a anterior (`_anterior`).
- [ ] Testes: `test_carimbo_leva_a_marca_e_a_unidade`, `test_carimbo_sem_anterior_nao_muda`,
  `test_cartao_mostra_origem` (monte o cartão com a função pública que `tests/test_cartao_justificativas.py` usa).
- [ ] Implementar; testes passam. Commit.

### Task 3: regra nova (eu mesmo)

**Files:** Create `.claude/regras/analise_de_outra_unidade.md` (texto do item 3 do desenho); Modify
`.claude/regras/incremental.md` (uma linha: "Se o bloco disser que a análise anterior é de outra unidade, leia
`.claude/regras/analise_de_outra_unidade.md`."). Commit.

### Task 4: versão e instalação (eu mesmo)
`VERSAO.txt` → 2026-11-20.5; suíte inteira; revisão final do ramo (opus); merge no main; suíte na produção;
`flock .sei_caixa.lock systemctl --user restart sei-bot sei-painel`.
