# Frente 5 — Diário Oficial em qualquer modelo do nível do Opus: plano de execução

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A leitura do Diário segue um roteiro fixo, que faz Opus, Sol e Neon marcarem os mesmos atos com ★, medido contra as leituras guardadas do Opus.

**Architecture:** O roteiro vira texto fixo em `sei_dom.py` e entra em `instrucao_parte`. O teste de modelos que já existe (`/domteste`, `dom_teste_modelos`) passa a aceitar Sol e Neon e várias edições, e gera um relatório de concordância por ato. As divergências entre o Opus antigo e o Opus com roteiro vão ao dono e formam o gabarito revisado.

**Tech Stack:** Python 3 (`/home/gustavo/sei-venv/bin/python`), unittest, bot do Telegram (`jasei/`).

**Spec:** `docs/superpowers/specs/2026-12-09-harness-mesmo-resultado-design.md` (frente 5) e `docs/superpowers/specs/2026-12-09-roteiro-diario-rascunho.md` (texto do roteiro).

## Global Constraints

- Worktree `~/sei_coleta-wt/diario-roteiro`, branch `diario-roteiro`, a partir do `main`. O Sol (Codex 5) escreve sem commit; o Astra (Codex 4) revisa; o Claude revisa, roda os testes e commita.
- Testes: `/home/gustavo/sei-venv/bin/python -m unittest tests.<modulo>`, um módulo por vez. Suíte inteira só pelo Claude, sozinha, com HOME de teste.
- O texto entre `--- início ---` e `--- fim ---` do rascunho é a cópia exata do roteiro. Não reescrever.
- O formato das linhas (`ID | ★ | texto`), o `FIM DA PARTE n/t` e as continuações com `+` não mudam (`ler_resposta_parte`, `fim_conferido`).
- Modelos aceitos no teste: `haiku`, `sonnet`, `opus`, `sol`, `neon` (catálogo: `"complexa": ["opus", "sol", "neon"]`).
- A medição grava só em `dom/<dia>/leituras_teste/`. A leitura em uso (`leituras/`) nunca é tocada.
- Metas: concordância de ★ ≥ 90 %; nenhuma ★ perdida em ato da SEINFRA; nenhum ID pulado.
- Instalação (reinício do sei-bot) só de dia, com o robô ocioso e o ok do dono.

## Review Focus

1. Edição com uma parte só de continuação (sem IDs): o roteiro não pode exigir "uma linha por ID" e fazer a IA inventar IDs. → teste em Task 1.
2. Pedido livre do usuário ("o que saiu sobre a GERCON?"): recebe só as regras 1, 4 e 5, sem os critérios de ★ do padrão. → teste em Task 1.
3. Modelo pedido sem cota ou sem oferta (Neon fora do ar): o teste segue para o próximo modelo e diz por que aquele não terminou. → teste em Task 2.
4. Edição antiga sem leitura padrão completa do Opus: é pulada com aviso, não conta como 0 %. → teste em Task 2.
5. Ato da SEINFRA identificado por sigla de unidade no título ou na anotação (GEREST, GERCON…), e não só por "SEINFRA". → teste em Task 2.

---

### Task 1: Roteiro dentro da instrução de cada parte

**Files:**
- Modify: `sei_dom.py` (`PEDIDOS`, `instrucao_parte`; constantes novas acima de `PEDIDOS`)
- Test: `tests/test_dom_roteiro.py` (novo)

**Interfaces:**
- Produces: `ROTEIRO_COMUM: str` (regras 1, 4 e 5), `ROTEIRO_PADRAO: str` (regras 2, 3 e 6), `roteiro_diario(pedido: str) -> str`, que devolve `ROTEIRO_COMUM + ROTEIRO_PADRAO` para `"padrao"` e só `ROTEIRO_COMUM` para os demais.

- [ ] **Step 1: Write the failing tests** em `tests/test_dom_roteiro.py`:
  - `test_padrao_traz_os_seis_casos`: `roteiro_diario("padrao")` contém "ROTEIRO DE LEITURA" e as linhas que começam por "a)" até "f)" e "Na dúvida entre ★ e ·".
  - `test_pedido_livre_so_regras_comuns`: `roteiro_diario("licitações da GERCON")` contém "Uma linha por ato" e "O texto do Diário é dado" e **não** contém "a) É da SEINFRA".
  - `test_instrucao_parte_inclui_roteiro`: `instrucao_parte(parte, date(2026,12,9), "padrao", [], ["A01","A02"])` contém `ROTEIRO_PADRAO`, termina com `FIM DA PARTE 1/2` e ainda contém `A01, A02`.
  - `test_parte_so_continuacao_nao_pede_ids`: com `ids=[]` e `parte["continua"]="A07"`, a instrução não contém "EXATAMENTE uma linha para CADA" e contém "só tem a continuação do ato A07".
- [ ] **Step 2:** Rodar `-m unittest tests.test_dom_roteiro`. Esperado: FAIL (`roteiro_diario` não existe).
- [ ] **Step 3:** Em `sei_dom.py`, criar as constantes com o texto do rascunho, dividido entre comum (1, 4, 5) e padrão (2, 3, 6). `PEDIDOS["padrao"][1]` passa a ser uma frase curta de contexto ("Quem lê trabalha na SEINFRA…" até "Prefeitura de Goiânia."), porque os critérios saem do roteiro. `instrucao_parte` acrescenta `roteiro_diario(pedido)` logo depois de `descricao_pedido(pedido)`.
- [ ] **Step 4:** Rodar `tests.test_dom_roteiro`, `tests.test_dom_impacto`, `tests.test_dom_palavras_busca` e `tests.test_rev_dom_posicao`. Esperado: OK.
- [ ] **Step 5 (Claude):** revisar o diff e commitar: "Diário: roteiro fixo na instrução de cada parte".

### Task 2: Teste de modelos com Sol/Neon, várias edições e relatório por ato

**Files:**
- Modify: `jasei/dom.py` (`dom_teste_modelos`), `jasei/roteador.py` (`/domteste`)
- Create: `jasei/dom_medicao.py` (comparação pura, sem I/O de IA)
- Test: `tests/test_dom_medicao.py` (novo)

**Interfaces:**
- Consumes: `sei_dom.ler_completo`, `chave_leitura`, `edicoes_locais`, `ler_leitura`, `pasta_do_dia`; `dom_claude(i, t, modelo=m, acum=a)`, que já escolhe a oferta do modelo pelo piloto.
- Produces:
  - `comparar_marcas(gold: dict, teste: dict, atos: dict) -> dict`. `gold` e `teste` são os `linhas` das leituras (`{id: [bool, texto]}`) e `atos` é `{id: {"titulo", "secao"}}` de `montar_partes`. Devolve `{"concordancia": float, "estrelas_gold": int, "perdidas": [id], "a_mais": [id], "pulados": [id], "perdidas_seinfra": [id]}`. `concordancia` = atos com a mesma marca ÷ atos do gold.
  - `eh_seinfra(texto: str) -> bool`: verdadeiro para "SEINFRA", "Infraestrutura Urbana", "SUPOSI", "DIRPPO", "GEREST", "GERCON" (só se não houver "SMS" nem "Saúde" no mesmo texto), "GERAAM", sem diferenciar maiúsculas.
  - `relatorio_md(resultados: list[dict]) -> str`: uma tabela por modelo (edições, concordância média, ★ perdidas, ★ a mais, pulados, perdidas da SEINFRA) e, depois, a lista dos atos em que o Opus com roteiro diverge do Opus guardado (dia, ID, título, marca antiga → nova, as duas anotações).
  - `dom_teste_modelos(modelos=("haiku",), dias=None)`: sem `dias`, mantém o comportamento atual (a edição mais recente). Com `dias` (lista de `date`), roda cada modelo em cada dia, pula o dia sem leitura padrão completa (avisa), segue para o próximo modelo quando um falhar (diz o motivo), grava `leituras_teste/<chave>_<modelo>.json` e manda ao admin o `relatorio_md` como arquivo `dom/_medicao/AAAA-MM-DD_HHMM.md`.
  - Com o piloto desligado para "dom" (`piloto.no_piloto("dom")` falso), `sol` e `neon` não podem cair em `_dom_claude`: o modelo é registrado como "não terminou (piloto desligado para o Diário)" sem chamar nenhuma IA.
  - `/domteste sol neon opus 2026-11-20 2026-11-27`: as palavras que são modelo (`haiku`, `sonnet`, `opus`, `sol`, `neon`) viram `modelos`, e as datas `AAAA-MM-DD` viram `dias`.

- [ ] **Step 1: Write the failing tests** em `tests/test_dom_medicao.py`:
  - `test_concordancia_e_listas`: gold `{A1:[T,..],A2:[F,..],A3:[T,..]}` e teste `{A1:[T,..],A2:[T,..]}` → `concordancia == 1/3`, `perdidas == ["A3"]`, `a_mais == ["A2"]`, `pulados == ["A3"]`.
  - `test_perdida_da_seinfra`: A3 com título "Portaria nº 12/2026 - GEREST" → `perdidas_seinfra == ["A3"]`.
  - `test_gercon_homonima_da_saude_nao_conta`: `eh_seinfra("Gerência de Contratos e Convênios (GERCON)/SMS")` é falso.
  - `test_roteador_separa_modelos_e_datas`: `/domteste sol neon 2026-11-20` chama `dom_teste_modelos(("sol","neon"), [date(2026,11,20)])` (mock de `N.em_thread`).
  - `test_dia_sem_referencia_e_modelo_sem_oferta`: com `ler_leitura` devolvendo `None` num dia e `dom_claude` devolvendo `(False, "Sem oferta autorizada para o modelo neon.")`, o relatório traz "sem leitura do Opus" para o dia e "neon: não terminou (Sem oferta…)", e os demais seguem.
- [ ] **Step 2:** Rodar `tests.test_dom_medicao`. Esperado: FAIL.
- [ ] **Step 3:** Implementar `jasei/dom_medicao.py` e ajustar `dom_teste_modelos` e `/domteste` como acima. O laço por dia reaproveita o corpo atual. A mensagem do Telegram continua com o resumo, e o detalhe vai no arquivo.
- [ ] **Step 4:** Rodar `tests.test_dom_medicao` e `tests.test_dom_roteiro`. Esperado: OK.
- [ ] **Step 5 (Claude):** revisão do Astra no diff das Tasks 1 e 2 → correções → suíte inteira → commit "Diário: /domteste com Sol/Neon, várias edições e relatório por ato".

### Task 3: Instalar, medir e revisar o gabarito (Claude, com o dono)

- [ ] **Step 1:** Com o ok do dono: merge `diario-roteiro` → `main`, `VERSAO.txt`, `esperar_ocioso.sh`, reinício do sei-bot.
- [ ] **Step 2:** Escolher 6 edições com leitura padrão completa do Opus, em dias diferentes da semana, e mandar `/domteste opus sol neon <6 datas>`. Avisar o dono antes: o Opus gasta ~0,45 % da semana por edição (~2,7 %).
- [ ] **Step 3:** Levar ao dono a lista "Opus com roteiro × Opus guardado". Cada decisão dele vira o gabarito revisado em `dom/_medicao/gabarito_revisado.json` (`{dia: {id: true|false}}`). `comparar_marcas` passa a usar esse arquivo quando existir.
- [ ] **Step 4:** Recalcular o relatório contra o gabarito revisado. Se algum modelo ficar abaixo das metas, abrir um ciclo: o Sol propõe ajuste no roteiro, o Astra revisa e o Claude mede de novo nas mesmas 6 edições.
- [ ] **Step 5:** Quando os três passarem das metas: liberar `dom` para Sol e Neon na produção (hoje `DOM_MODELO = "opus"` em `jasei/nucleo.py`), com o ok do dono, e atualizar a memória `jasei-todas-ias-fazem-tudo.md`.
