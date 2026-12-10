# Frente 1 — Análises com o mesmo resultado em qualquer IA: plano de execução

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Medir as análises de Claude, Hydrogen, Sol e Astra campo a campo contra a decisão dos servidores e reduzir a diferença com instruções neutras e conferências de coerência.

**Architecture:** O `ferramentas/gabarito.py` ganha rótulos por campo de decisão, com origem e situação (provisório ou confirmado), avaliação por campo e concordância entre motores. O `jasei/analise.py` ganha `conferir_coerencia`, chamada em `carimbar_arquivo`: primeiro só registra (sombra) e depois devolve uma vez à mesma IA. Os ciclos de ajuste são tarefas repetidas, com regra fixa de aceitação.

**Tech Stack:** Python 3 (`/home/gustavo/sei-venv/bin/python`), unittest, CLIs `claude`/`agy`/`codexN` via `jasei/antigravity.py`.

**Spec:** `docs/superpowers/specs/2026-12-09-harness-mesmo-resultado-design.md` (frente 1, fases 0 a 3).

## Global Constraints

- Começa depois que o orçamento (`ed-t2`) estiver instalado. Worktree `~/sei_coleta-wt/mesmo-resultado`, branch `mesmo-resultado`, a partir do `main`.
- O Sol (Codex 5 ou 6) escreve sem commit; o Astra (Codex 4) revisa; o Claude revisa, roda os testes e commita.
- `gabarito.py rodar` uma análise por vez, só com o robô ocioso (`esperar_ocioso.sh`) e MemAvailable ≥ 2,5 GB (já checado). Medir o Claude: avisar o dono antes (cota compartilhada com a rotina).
- Campos de decisão: `classificacao`, `competencia_gerest`, `destino` (de `resposta.destinatario`), `prioridade`, `tipo_resposta` (`resposta.tipo_sei` ou `modelo_id`), `providencia`.
- Valores de `providencia`: `aprovar`, `pedir_correcao`, `encaminhar`, `informar`, `atestar_liquidar`, `arquivar_ciencia`, `outra`.
- Campos auxiliares (só no relatório): `prioridade_motivo`, `documento_pedido` (número SEI), `pendencias_chave` (até 3 assuntos).
- Situação do rótulo: `provisorio` ou `confirmado`. O dono confirma os 20 casos do ciclo (`casos/_ciclo20.txt`).
- Só a análise completa. Motores dos marcos: `claude-opus` (ou o da rotina), `agy`, `codex` (Sol), `codex2`/`codex4` (Astra). Motores dos ciclos: Claude, `agy`, Sol.
- Aceitar um ciclo: nenhum motor piora em nenhum campo de decisão nos rótulos confirmados e a média melhora. Uma piora só conta se repetir ao rodar o caso de novo.
- Metas finais: acerto ≥ 80 % por motor e campo; diferença entre o melhor e o pior motor ≤ 10 pp; concordância caso a caso entre cada par ≥ 85 %.
- Conferências: em sombra por 2 noites; ativar a devolução só com o ok do dono e com devoluções ≤ 10 % das análises de cada IA.
- O gabarito não pode vazar a resposta: `montar` já retira os arquivos da saída (`vazamento_retirado`), e os casos novos passam pelo mesmo caminho.

## Review Focus

1. Caso sem destino conhecido (processo arquivado ou ainda na unidade): o campo `destino` fica `null` e não conta, nem como acerto nem como erro. → teste em Task 2.
2. Análise que não gravou JSON válido: conta como erro em todos os campos do motor, e não como caso ignorado, senão o motor que falha mais pareceria melhor. → teste em Task 2.
3. Sigla escrita de jeitos diferentes ("SEINFRA/GERAAM", "GERAAM", "Gerência de Acompanhamento…"): o destino é comparado pela sigla normalizada. → teste em Task 2.
4. Conferência que falharia em quase toda análise de um motor (ex.: Codex sempre sem `resposta`): na sombra isso aparece por regra e por motor, e a regra não é ativada acima de 10 %. → teste em Task 4.
5. Devolução que volta pior ou sem JSON: vale a primeira versão, e a devolução fica registrada. → teste em Task 5.

---

### Task 1: Rótulos por campo no gold.json

**Files:**
- Modify: `ferramentas/gabarito.py` (`montar`; novas `propor_rotulos`, `confirmar`)
- Test: `tests/test_gabarito_rotulos.py` (novo)

**Interfaces:**
- Produces: `gold["decisao"] = {campo: {"valor": str|None, "fonte": str, "evidencia": str, "situacao": "provisorio"|"confirmado"}}` para os seis campos de decisão, e `gold["auxiliar"]` no mesmo formato para os três auxiliares.
- `rotulos_automaticos(gold: dict, caso_dir: Path) -> dict`: preenche, sem IA, o que tem fonte direta. `destino` sai do andamento de remessa da saída real (`estado/saidas/*_andamentos.json`). `tipo_resposta` sai do tipo do documento final. `classificacao` e `competencia_gerest` saem do `correcao.json`, quando houver. Tudo como `provisorio`, com `fonte` = o arquivo.
- `pedido_rotulos(caso_dir: Path) -> str`: o pedido que o Claude manda ao Astra (`codex4 exec -s read-only`) para propor os campos que faltam, com evidência (documento e trecho), respondendo só JSON no formato de `gold["decisao"]`.
- `aplicar_proposta(caso_dir: Path, proposta: dict) -> None`: grava no `gold.json` só os campos ainda vazios e nunca sobrescreve um `confirmado`.
- CLI: `gabarito.py rotular [--caso X]` (automáticos + gravar `pedido_rotulos.txt` em cada caso), `gabarito.py confirmar --caso X campo=valor ...` (grava `confirmado`) e `gabarito.py revisao --lista casos/_ciclo20.txt` (gera `revisao_rotulos.md`: por caso, número, unidade e os seis campos com a evidência, para o dono aceitar ou corrigir).

- [ ] **Step 1: Write the failing tests:** `test_destino_vem_da_remessa_real`, `test_correcao_vira_classificacao_e_competencia`, `test_proposta_nao_sobrescreve_confirmado`, `test_confirmar_grava_situacao` e `test_revisao_lista_os_seis_campos`, com um caso montado em pasta temporária.
- [ ] **Step 2:** Rodar `tests.test_gabarito_rotulos`. Esperado: FAIL.
- [ ] **Step 3:** Implementar as funções e os subcomandos.
- [ ] **Step 4:** Rodar `tests.test_gabarito_rotulos` e o teste atual do gabarito (`ls tests | grep gabarito`). Esperado: OK.
- [ ] **Step 5 (Claude):** revisão → commit "Gabarito: rótulos por campo de decisão".

### Task 2: Avaliação por campo e concordância entre motores

**Files:**
- Modify: `ferramentas/gabarito.py` (`avaliar_caso_deterministico`, `avaliar`)
- Test: `tests/test_gabarito_avaliar_campos.py` (novo)

**Interfaces:**
- Consumes: `gold["decisao"]` (Task 1).
- Produces: `valor_do_motor(analise: dict, campo: str) -> str|None` (normaliza siglas: tira "SEINFRA/" e acentos, deixa em maiúsculas; mapeia `provavel_resposta` + `resposta` para `providencia` pelas palavras-chave definidas numa tabela no módulo); `avaliar_campos(gold: dict, analise: dict|None) -> {campo: True|False|None}` (`None` = sem rótulo; análise ausente ou inválida = `False` em tudo); `concordancia(por_motor: {motor: {caso: {campo: valor}}}) -> {(m1, m2): {campo: float}}`.
- `avaliar` passa a gravar `relatorio_campos.md`: uma tabela motor × campo com o acerto em confirmados e em provisórios, separados; a tabela de concordância por par; e a lista dos casos com divergência (campo e valor de cada motor). Aceita `--casos casos/_ciclo20.txt` para limitar.

- [ ] **Step 1: Write the failing tests:** `test_destino_sem_rotulo_nao_conta`, `test_analise_invalida_erra_tudo`, `test_sigla_normalizada` ("SEINFRA/GERAAM" == "GERAAM"), `test_concordancia_par` (2 motores, 4 casos, 3 iguais → 0,75) e `test_providencia_por_palavras` ("Assinar o Termo de Aprovação" → `aprovar`; "Encaminhar à SEMAD" → `encaminhar`).
- [ ] **Step 2:** Rodar → FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Rodar → OK. Rodar `gabarito.py avaliar` nos resultados de 05/12. Esperado: o relatório sai sem erro.
- [ ] **Step 5 (Claude):** revisão → commit "Gabarito: acerto por campo e concordância entre motores".

### Task 3: 60 casos e o subconjunto de 20 (Claude + Astra + dono)

- [ ] **Step 1:** `gabarito.py montar --n 60`, completando os 26 atuais com casos novos de saídas reais e correções, equilibrados entre GEREST, GERCON, GERAAM e DIRPPO (no máximo 20 de uma unidade). Conferir que nenhum caso novo traz os arquivos da saída (`vazamento_retirado`).
- [ ] **Step 2:** `gabarito.py rotular`. Para cada caso com campo vazio, rodar o Astra com o `pedido_rotulos.txt` (Codex 4 ou 5, um por vez) e aplicar com `aplicar_proposta`.
- [ ] **Step 3:** Escolher 20 casos (5 por unidade, com pelo menos 4 em que a competência não é "sim") e gravar em `casos/_ciclo20.txt`. Gerar `revisao_rotulos.md` e levar ao dono. Gravar as respostas com `gabarito.py confirmar`.
- [ ] **Step 4:** Commit dos casos e rótulos em `~/sei_coleta_arquivo/gabarito` (fora do git do robô; registrar a data no `rodar_tudo.log`).

### Task 4: Conferência de coerência em sombra

**Files:**
- Create: `jasei/coerencia.py`
- Modify: `jasei/analise.py` (`carimbar_arquivo`, logo depois de `travar_confianca(a)`)
- Test: `tests/test_coerencia.py` (novo)

**Interfaces:**
- Produces: `conferir_coerencia(a: dict) -> list[dict]`, cada item `{"regra": str, "texto": str}`, com as regras:
  - `competencia_sem_destino`: `competencia_gerest` em ("não", "em parte") e `destino_sugerido` vazio;
  - `alta_sem_prazo`: `prioridade` "alta" com motivo em (`mp_prazo`, `decisao_prazo`, `controle_prazo`, `licitacao_prazo`, `prazo_proximo`) e `prazo_externo` sem `prazo`;
  - `motivo_incompativel`: `prioridade_motivo` fora da faixa da prioridade (alta: os 7 motivos de alta; média: `externo_sem_prazo` ou `normal`; baixa: `normal`);
  - `triagem_decidindo`: `profundidade` "triagem" e `provavel_resposta` sem "A definir depois da leitura completa";
  - `resposta_vazia`: `resposta` ausente, ou `modelo_id` e `tipo_sei` vazios sem `motivo`;
  - `atendimento_triagem`: `profundidade` "triagem" e `atendimento_anteriores` diferente de `None`.
- `COERENCIA_MODO` em `jasei/nucleo.py`: `"sombra"` (padrão) ou `"devolver"`.
- Em sombra, `carimbar_arquivo` grava uma linha por análise em `estado/_coerencia_sombra.jsonl`: `{"numero", "unidade", "em", "motor", "modelo", "profundidade", "falhas": [regras]}`.
- `ferramentas/coerencia_relatorio.py --dias N`: tabela motor × regra com a taxa de falha e a lista dos processos.

- [ ] **Step 1: Write the failing tests:** um teste por regra (passa/falha) e `test_carimbar_registra_em_sombra` (`carimbar_arquivo` numa pasta temporária com HOME de teste grava a linha e não altera o `analise.json` além do que já altera).
- [ ] **Step 2:** Rodar → FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Rodar `tests.test_coerencia` e os testes atuais de `carimbar_arquivo` (`grep -l carimbar_arquivo tests/*.py`). Esperado: OK.
- [ ] **Step 5 (Claude):** revisão do Astra → suíte inteira → commit "Análise: conferência de coerência em sombra".

### Task 5: Devolução à mesma IA

**Files:**
- Modify: `jasei/coerencia.py`; o chamador de `carimbar_arquivo` na análise completa e na minuciosa (achar com `grep -n "carimbar_arquivo(" jasei/*.py`)
- Test: `tests/test_coerencia.py`

**Interfaces:**
- Produces: `devolver_se_incoerente(arq: Path, refazer: Callable[[str], bool]) -> dict`. Se `COERENCIA_MODO == "devolver"` e `conferir_coerencia` achar falhas, chama `refazer(texto)` uma vez. O `texto` é a lista objetiva do que corrigir, começando por "Corrija no analise.json só estes pontos:". Se a nova versão tiver menos falhas e JSON válido, fica com ela. Senão restaura a anterior. Devolve `{"devolvida": bool, "antes": [regras], "depois": [regras]}`, que vai para a mesma linha do `.jsonl`.
- `refazer` usa a mesma conta e o mesmo modelo da análise (o `pedido_ia` do chamador). Nunca troca de IA.

- [ ] **Step 1: Write the failing tests:** `test_sombra_nao_devolve`, `test_devolve_uma_vez_e_fica_com_a_melhor`, `test_devolucao_sem_json_restaura_anterior` e `test_nao_troca_de_ia` (o `refazer` recebe o mesmo `pedido_ia`).
- [ ] **Step 2:** Rodar → FAIL.
- [ ] **Step 3:** Implementar e ligar nos chamadores.
- [ ] **Step 4:** Rodar → OK.
- [ ] **Step 5 (Claude):** revisão → suíte → commit "Análise: devolução por coerência (desligada)".

### Task 6: Medição inicial, instalação em sombra e ciclos (Claude, com o dono)

- [ ] **Step 1:** Com o ok do dono, instalar as Tasks 1 a 5 com `COERENCIA_MODO = "sombra"` (merge, `VERSAO.txt`, `esperar_ocioso.sh`, reinício).
- [ ] **Step 2:** Medição do marco 0: rodar os 4 motores nos 60 casos (`gabarito.py rodar --motor X`), em partes, de dia e com o robô ocioso. Avisar o dono antes do Claude. Gerar `relatorio_campos.md`.
- [ ] **Step 3:** Depois de 2 noites, rodar `coerencia_relatorio.py --dias 2`. Com taxa ≤ 10 % por IA e o ok do dono, passar para `"devolver"`. Regra acima de 10 % volta para ajuste.
- [ ] **Step 4:** Ciclo de ajuste (repetir): o Sol, com o relatório e o `CLAUDE.md` comum, propõe uma mudança pequena de redação neutra (sem frases que só o Claude entende, como "não use ferramentas" para quem só lê pelo terminal) numa worktree. O Astra revisa. O Claude roda os 3 motores dos ciclos nos 20 confirmados e aplica a regra de aceitação. Aceito → commit e instalação com o ok do dono. Recusado → descartar.
- [ ] **Step 5:** Ao atingir as metas, ou parar de melhorar por 2 ciclos: medição do marco final nos 60. Os campos que ainda divergem acima da meta vão para o desenho da fase 4 (o código decide). Atualizar a memória do projeto.
