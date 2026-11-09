# Já SEI! multiunidade — Fase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the single-unit (GEREST) bot into a multi-unit bot for DIRPPO, GEREST, GERCON and GERAAM: per-unit caixas, users linked to units, a caixa picker for multi-unit users, analysis/drafting as the active unit, multi-unit notices, and a complete GERCON profile — with GEREST behaving exactly as today.

**Architecture:** A new module `sei_unidades.py` owns unit profiles, the per-unit data root and a thread-local "active unit". GEREST's root stays `~/sei_coleta` (zero migration); every other unit gets `~/sei_coleta/unidades/<SIGLA>/` with its own `caixa/`, `estado/`, `envios/`, `minutas/`, `relatorios/`, `CLAUDE.md` and `.claude/`. Code that reads unit-scoped data asks `sei_unidades.raiz()` instead of `BASE`; subprocesses get the unit through the `SEI_UNIDADE` environment variable; the Claude Code analysis runs with `cwd = raiz(unidade)`, so it reads that unit's `CLAUDE.md`.

**Tech Stack:** Python 3 (`~/sei-venv`), Playwright (SEI), Telegram Bot API (urllib), Claude Code CLI, unittest.

**Spec:** `docs/superpowers/specs/2026-11-06-multi-unidade-gercon-licitacao-design.md` (Portuguese). This plan covers spec §6 phase 1 only; phases 2 (orçamento) and 3 (licitação) get their own plans.

## Global Constraints

- GEREST-only users must see no difference (menu, analyses, notices, files). Spec antiobjetivo 1.
- Units of phase 1: `DIRPPO` (art. 21), `GERCON` (art. 22), `GEREST` (art. 23), `GERAAM` (art. 24). SEI siglas `SEINFRA/<SIGLA>`.
- Access level stays **one per person** (`nivel` unchanged). Units only say which caixas a person sees.
- Every existing user gets `unidades: ["GEREST"]`; field `gerencia` stays a free-text workplace and never decides the caixa.
- New units follow the same Claude rules and limits as GEREST; the **same total budget is divided** among collected caixas (no extra spend).
- Only caixas with ≥1 linked user **and** SEI access are collected. A unit without SEI access: warn the admin once, never block other units.
- Documents go out as text in the SEI editor + minuta in Telegram (existing ✍️ flow). No `.docx`.
- GERCON classifications (exact strings, spec §5.1 as amended): "Orçamento: elaboração a partir de projeto", "Orçamento: análise/aprovação", "Orçamento: atualização de data-base / revisão", "TR / ETP / Projeto Básico / instrução de licitação", "Licitação: diligência, esclarecimento ou impugnação", "Licitação: análise de proposta de preços / qualificação técnica", "Aditivo / reajuste / reequilíbrio / reprogramação", "Acompanhamento de contrato ou convênio", "Adesão a ata / contratação direta / emergencial", "Diligência de órgão de controle sobre custos", "Não é competência da unidade (encaminhar)", "Ciência / arquivamento", "Outros". GERCON does **not** handle medição.
- `analise.json` keeps `competencia_gerest` / `documento_gerest` as technical names; adds `"unidade": "<SIGLA>"`. User-visible text uses the unit sigla.
- `CLAUDE.md` of GEREST: the 14 `## ` titles and CAMPOS markers must survive; `HOME=<tmp> python3 atualizar_claude_md.py` must print "Nada a fazer".
- Every delivery: bump `VERSAO.txt` (`2026-11-DD.N`), recompute `.manifesto_instalacao` hashes for changed listed files, restart `systemctl --user restart sei-bot`. New tracked paths must be whitelisted in `.gitignore`.
- Baseline: `~/sei-venv/bin/python -m unittest discover -s tests` = 53 tests, 1 pre-existing failure (`test_melhoria_modelo.test_as_ferramentas_da_avaliacao_nao_mudam`). No task may add failures.

## Review Focus

1. **A GEREST-only user mid-conversation when the bot restarts** — expects the same menu and caixa; no picker, no 📍. (Task 4 test `test_usuario_so_gerest_nao_ve_seletor`.)
2. **Background threads (rotina, profundas, avisos) with no chat** — must run in the unit they were started for, never leak the previous thread's unit. (Task 1 test `test_unidade_nao_vaza_entre_threads`; Task 7 test `test_rotina_coleta_cada_unidade_no_seu_contexto`.)
3. **Old links / buttons (`/p_…`, `pc:` callbacks) pressed by a multi-unit user for a process that exists only in another caixa** — expects the card with "Trabalhar como <SIGLA>", not "processo não encontrado". (Task 5 test `test_cartao_de_outra_caixa_oferece_trabalhar_como`.)
4. **Unit without SEI access yet (GERCON today)** — collection exits with code 7, admin warned once per day, other units collected. (Task 3 test `test_unidade_sem_acesso_sai_com_7`; Task 7 test `test_unidade_sem_acesso_avisa_uma_vez`.)
5. **Same process in two caixas** — two folders, two analyses, notices tagged with each unit; neither overwrites the other. (Task 2 test `test_mesmo_processo_em_duas_unidades_nao_colide`.)

---

### Task 1: `sei_unidades.py` — profiles, roots, active unit

**Files:**
- Create: `sei_unidades.py`, `unidades/DIRPPO.json`, `unidades/GERCON.json`, `unidades/GEREST.json`, `unidades/GERAAM.json`
- Modify: `.gitignore` (whitelist `!/unidades/` then ignore `/unidades/*/caixa/`, `/unidades/*/estado/`, `/unidades/*/envios/`, `/unidades/*/minutas/`, `/unidades/*/relatorios/`)
- Test: `tests/test_unidades.py`

**Interfaces:**
- Produces:
  - `PADRAO = "GEREST"`
  - `perfis() -> dict[str, dict]` — loaded from `unidades/*.json`; keys `sigla, sei, nome, artigo, diretoria, icone, curto, dom_palavras, classificacoes` (list[str]).
  - `raiz(sigla: str | None = None) -> Path` — `BASE` for GEREST; `BASE/"unidades"/sigla` otherwise (created on demand with `caixa/ estado/ envios/ minutas/ relatorios/`). `sigla=None` → `ativa()`.
  - `ativa() -> str` — thread-local unit, else env `SEI_UNIDADE`, else `PADRAO`.
  - `usar(sigla: str)` — context manager that sets the thread-local unit and restores the previous one.
  - `estado(nome: str, sigla=None) -> Path` — `BASE/"estado"/nome` if `nome` in `ESTADO_GLOBAL`, else `raiz(sigla)/"estado"/nome`.
  - `ESTADO_GLOBAL = {"_afastamentos.json","_conta_claude.json","_cota_claude.json","_cotas","_dom.json","_fundo_pausa.json","_geocode.json","_hipoteses_legais.json","_manutencao.json","_melhorias.json","_rotina.json","_teclado.json","_tipos_documento.json","_usuarios.json","_ultima_hipotese.json","_unidade_ativa.json"}`
  - `unidades_de(usuario: dict) -> list[str]` — `usuario.get("unidades") or ["GEREST"]`, filtered to known profiles, order of `perfis()`.
  - `rotulo(sigla) -> str` — e.g. `"💰 GERCON"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_unidades.py`: `test_gerest_raiz_e_base` (`raiz("GEREST") == BASE`), `test_outra_unidade_raiz_em_unidades` (`raiz("GERCON") == BASE/"unidades"/"GERCON"` and subfolders exist; use a temp BASE via `patch.object(sei_unidades, "BASE", tmp)`), `test_usar_restaura_unidade`, `test_unidade_nao_vaza_entre_threads` (thread A inside `usar("GERCON")`, thread B sees `"GEREST"`), `test_env_define_unidade_padrao` (`SEI_UNIDADE=GERCON` → `ativa()=="GERCON"`), `test_estado_global_fica_na_base` (`estado("_cota_claude.json","GERCON").parent == BASE/"estado"`), `test_estado_da_unidade` (`estado("_ordem_caixa.json","GERCON").parent == raiz("GERCON")/"estado"`), `test_usuario_sem_unidades_e_gerest`, `test_perfis_tem_as_quatro_unidades` (keys == {"DIRPPO","GERCON","GEREST","GERAAM"}; GERCON `classificacoes` == the 13 strings of Global Constraints; GERCON `artigo` == 22).
- [ ] **Step 2: Run** `~/sei-venv/bin/python -m unittest tests.test_unidades -v` → FAIL (module missing).
- [ ] **Step 3: Implement** `sei_unidades.py` and the four JSON profiles (GEREST `classificacoes` = the 9 values of `CLAUDE.md` "## Classificação"; `dom_palavras` of GEREST = current `DOM_PALAVRAS_PADRAO`; icons: DIRPPO 🧭, GERCON 💰, GEREST 📐, GERAAM 🏗️).
- [ ] **Step 4: Run** the same command → PASS; run the full suite → only the baseline failure.
- [ ] **Step 5: Commit** `git add sei_unidades.py unidades/*.json tests/test_unidades.py .gitignore && git commit -m "feat(unidades): perfis, raiz por unidade e unidade ativa"`

### Task 2: Data modules read the active unit's root

**Files:**
- Modify: `sei_resumo.py` (line 27 `CAIXA = BASE / "caixa"` and every unit-scoped `BASE /`), `sei_busca.py`, `sei_planilha.py`, `sei_relatorio.py`, `sei_relatorio_diario.py`, `sei_relatorio_periodo.py`, `sei_relatorio_conferencia.py`, `sei_relacionados.py`, `sei_manutencao.py`, `sei_preparar.py`, `sei_afastamentos.py`, `sei_mapa.py`, `sei_docs.py`
- Test: `tests/test_unidades_dados.py`

**Interfaces:**
- Consumes: `sei_unidades.raiz()`, `sei_unidades.estado(nome)`.
- Produces: `sei_resumo.caixa_dir() -> Path` (= `raiz()/"caixa"`), replacing the `CAIXA` constant everywhere (keep `CAIXA` only as a module `__getattr__` alias returning `caixa_dir()` for callers not yet migrated).

Rule for every file: `BASE/"caixa"`, `BASE/"envios"`, `BASE/"minutas"`, `BASE/"relatorios"` → `sei_unidades.raiz()/…`; `BASE/"estado"/X` → `sei_unidades.estado(X)`; `BASE/"normas"`, `BASE/"modelos"`, `BASE/".claude"`, `BASE/"logs"`, `BASE/"cache_*"`, `BASE/"dom"` stay on `BASE` (shared).

- [ ] **Step 1: Write the failing tests:** `test_caixa_pagina_le_a_caixa_da_unidade_ativa` (temp BASE with one fake process folder under `unidades/GERCON/caixa/2026-11-06/<proc>/dados.json`; inside `usar("GERCON")`, `sei_resumo.processos_na_caixa()` returns it; inside `usar("GEREST")` returns `[]`), `test_gerest_continua_lendo_caixa_da_base`, `test_mesmo_processo_em_duas_unidades_nao_colide` (same number in both roots, different `analise.json` classificação; each unit reads its own).
- [ ] **Step 2: Run** `~/sei-venv/bin/python -m unittest tests.test_unidades_dados -v` → FAIL.
- [ ] **Step 3: Apply the rule** to the listed files. Verify no unit-scoped literal is left: `grep -nE 'BASE / "(caixa|envios|minutas|relatorios)"' sei_*.py | grep -v sei_bot.py | grep -v sei_caixa.py` prints nothing.
- [ ] **Step 4: Run** the new tests → PASS; full suite → baseline only.
- [ ] **Step 5: Commit** `git commit -am "refactor: módulos de dados usam a raiz da unidade ativa"` (add the new test file).

### Task 3: Collector `sei_caixa.py --unidade`

**Files:**
- Modify: `sei_caixa.py` (lines 101–103 `BASE/UNIDADE`, 2554, 3070 and all unit-scoped paths; `main()` arg parsing ~3036–3070; unit detection at ~3129)
- Test: `tests/test_caixa_unidade.py`

**Interfaces:**
- Consumes: `sei_unidades.raiz`, `sei_unidades.estado`, `sei_unidades.perfis()[s]["sei"]`.
- Produces:
  - CLI: `sei_caixa.py --unidade SIGLA [...]` (default: env `SEI_UNIDADE` or GEREST). Sets env `SEI_UNIDADE` for the run so all paths resolve to that unit.
  - `async trocar_unidade(page, sei_sigla: str) -> bool` — if `detectar_unidade(page)` already equals `sei_sigla`, return True; else open the unit selector (`#selInfraUnidades` change, or click `#lnkInfraUnidade` and pick the row whose text equals `sei_sigla`), wait for reload, return `detectar_unidade(page) == sei_sigla`.
  - Exit code `7` = "sem acesso à unidade" (prints `SEM ACESSO: <sei_sigla>`). After collecting a non-default unit, switch back to the unit that was active at start.
  - `--ping` unchanged (reports the current SEI unit).

- [ ] **Step 1: Write the failing tests:** `test_argumento_unidade_define_raiz` (parse `["--unidade","GERCON","26.18.000001400-8"]` → `os.environ["SEI_UNIDADE"]=="GERCON"` and `pasta_dia.parent.parent == raiz("GERCON")`; factor arg parsing into `opcoes_da_linha(args) -> dict` to test it without a browser), `test_unidade_sem_acesso_sai_com_7` (patch `trocar_unidade` → False; the run returns 7 and touches no folder), `test_sem_unidade_continua_gerest`.
- [ ] **Step 2: Run** `~/sei-venv/bin/python -m unittest tests.test_caixa_unidade -v` → FAIL.
- [ ] **Step 3: Implement** `opcoes_da_linha`, `trocar_unidade`, exit code 7 and the path rule of Task 2 inside `sei_caixa.py`.
- [ ] **Step 4: Run** tests → PASS. Manual check (session must be up, no other run): `~/sei-venv/bin/python sei_caixa.py --unidade GEREST --leve` behaves exactly as `--leve` today; `~/sei-venv/bin/python sei_caixa.py --unidade GERCON --leve; echo $?` prints `7` while the login lacks GERCON.
- [ ] **Step 5: Commit** `git commit -am "feat(coleta): --unidade, troca de unidade no SEI e código 7 sem acesso"`

### Task 4: Users linked to units + persisted active unit

**Files:**
- Modify: `sei_bot.py` — `ler_usuarios` (3404), `gravar_usuarios` (3419), approval flow (~3669–3720), `chat_atual`/`ATUAL` (904–911), the update dispatcher that sets `ATUAL.chat` (wrap each handled update in `sei_unidades.usar(unidade_ativa_de(chat))`)
- Test: `tests/test_bot_unidades.py`

**Interfaces:**
- Consumes: `sei_unidades.unidades_de`, `usar`, `estado("_unidade_ativa.json")`.
- Produces:
  - `unidades_do_chat(chat) -> list[str]` (admin `CHAT_ID` → all four).
  - `unidade_ativa_de(chat) -> str` — stored in `estado/_unidade_ativa.json` `{chat: sigla}`; default = first of `unidades_do_chat`.
  - `definir_unidade_ativa(chat, sigla) -> None` (rejects siglas outside `unidades_do_chat`).
  - `multiunidade(chat) -> bool` (`len(unidades_do_chat(chat)) > 1`).
  - Migration in `ler_usuarios`: user without `unidades` → `["GEREST"]` (in memory; written on next `gravar_usuarios`).
  - Approval keyboard gains one toggle per unit (`ap:u:<chat>:<SIGLA>`), pre-checked GEREST; stored in `usuarios[chat]["unidades"]`.

- [ ] **Step 1: Write the failing tests:** `test_usuario_antigo_vira_gerest`, `test_admin_tem_todas_as_unidades`, `test_unidade_ativa_persiste` (write, re-read from a temp `_unidade_ativa.json`), `test_nao_aceita_unidade_fora_da_lotacao`, `test_usuario_so_gerest_nao_ve_seletor` (`multiunidade(chat)` False → menu builder output identical to today's for a GEREST-only chat; compare with a snapshot captured before the change), `test_aprovacao_grava_unidades_marcadas`.
- [ ] **Step 2: Run** `~/sei-venv/bin/python -m unittest tests.test_bot_unidades -v` → FAIL.
- [ ] **Step 3: Implement** the functions, migration, approval toggles and the per-update `usar(...)` wrapper.
- [ ] **Step 4: Run** → PASS; full suite → baseline only.
- [ ] **Step 5: Commit** `git commit -am "feat(bot): usuários com unidades e unidade ativa por chat"`

### Task 5: Telegram UI — picker, 📍, 🔁, "Trabalhar como"

**Files:**
- Modify: `sei_bot.py` — `mostrar_menu` (12429), `MENUS`, `teclado_fixo` (12202), `ROTULOS_FIXOS`/`texto_livre` (12970), `cmd_caixa` header, process card builder and `/p_` handler, `tratar_botao` (4660) prefix table and permission map
- Test: `tests/test_bot_seletor.py`

**Interfaces:**
- Consumes: Task 4 functions; `sei_unidades.rotulo`, `perfis`.
- Produces:
  - `teclado_seletor(chat) -> dict` — one button per unit `"{icone} {sigla} · {curto}  {n}"` (`n` = processes in that caixa via `usar(s)`+`sei_resumo.processos_na_caixa()`, cached 5 min), callback `un:<SIGLA>`.
  - Callback `un:<SIGLA>` → `definir_unidade_ativa` then `mostrar_menu("inicio")`.
  - Multi-unit chats: `aj:inicio` and `/start` show the picker when no unit chosen in this session (since bot start) else the menu; menu and Caixa texts start with `📍 <SIGLA>`; menu gains row `🔁 Trocar caixa` (`un:?`); fixed keyboard gains `🔁 Trocar caixa` (only for multi-unit chats).
  - Card of a process not in the active caixa but in another of the user's units: header `"{rotulo(s)} · processo da caixa {s}"` and button `"Trabalhar como {s}"` → callback `ua:<SIGLA>:<digits>` that opens the card inside `usar(s)` without changing the active unit. Permission: same level rules as `pc:`.

- [ ] **Step 1: Write the failing tests:** `test_seletor_lista_unidades_do_usuario`, `test_escolher_unidade_abre_menu_com_marcador` (text starts with `"📍 GERCON"`), `test_teclado_fixo_tem_trocar_caixa_so_para_multiunidade`, `test_cartao_de_outra_caixa_oferece_trabalhar_como`, `test_ua_nao_muda_unidade_ativa`, `test_usuario_so_gerest_menu_inalterado` (reuse Task 4 snapshot).
- [ ] **Step 2: Run** `~/sei-venv/bin/python -m unittest tests.test_bot_seletor -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS; full suite → baseline only.
- [ ] **Step 5: Commit** `git commit -am "feat(bot): seletor de caixa, 📍 e 🔁, Trabalhar como"`

### Task 6: Subprocesses and Claude run in the unit

**Files:**
- Modify: `sei_bot.py` — every `subprocess`/`rodar_em_segundo_plano` call of `sei_caixa.py`/`sei_planilha.py` (lines 1267, 1415, 1832, 2678, 6408 and the rotina calls), `comando_claude` (1522) callers using `cwd=BASE` (17 sites), `instrucao_de` (1766), `pasta_do_processo` (1857), `carimbar_modelo`/analysis post-processing that writes `analise.json`
- Test: `tests/test_bot_subprocessos.py`

**Interfaces:**
- Consumes: `sei_unidades.ativa`, `raiz`.
- Produces:
  - `env_unidade(sigla=None) -> dict` — `os.environ` copy with `SEI_UNIDADE` set; passed to every `sei_*.py` subprocess.
  - Claude subprocesses: `cwd = raiz(ativa())` (GEREST → `BASE`, unchanged).
  - After any analysis, `analise.json` gets `"unidade": ativa()` if missing.
  - `rodar_em_segundo_plano` and `em_thread` capture `ativa()` at call time and re-enter `usar(...)` in the worker thread.

- [ ] **Step 1: Write the failing tests:** `test_coleta_recebe_unidade_no_ambiente` (patch `subprocess.Popen`/`run`; inside `usar("GERCON")` the collector call has `env["SEI_UNIDADE"]=="GERCON"`), `test_claude_roda_na_raiz_da_unidade` (`cwd == raiz("GERCON")`), `test_gerest_claude_continua_na_base`, `test_thread_herda_unidade`, `test_analise_ganha_campo_unidade`.
- [ ] **Step 2: Run** `~/sei-venv/bin/python -m unittest tests.test_bot_subprocessos -v` → FAIL.
- [ ] **Step 3: Implement.** Check: `grep -n 'cwd=BASE' sei_bot.py` only remains on calls that are not unit-scoped (e.g. `sei_plano.py`, `sei_dom.py`); list them in the commit message.
- [ ] **Step 4: Run** → PASS; full suite → baseline only.
- [ ] **Step 5: Commit** `git commit -am "feat(bot): coleta e Claude rodam na unidade ativa"`

### Task 7: Notices and rotina for several caixas

**Files:**
- Modify: `sei_bot.py` — `enviar_novidades` (1420) and all notice senders (novidades, andamento, prazo, rotina summaries, relatórios), recipient selection, `rotina_noturna` (7988), `varrer_na_rotina` (8051), `rotina_continuar` (8159), rápidas 12h/20h scheduler, quota/teto helpers (`controle_semanal` 5041 and the daily ceiling)
- Test: `tests/test_bot_avisos_rotina.py`

**Interfaces:**
- Consumes: Tasks 4 and 6.
- Produces:
  - `destinatarios_da_unidade(sigla) -> list[int]` — chats whose `unidades_do_chat` contains `sigla` (respecting the existing per-notice opt-ins and levels).
  - Notice text for a multi-unit chat is prefixed `"{rotulo(sigla)} · "`; GEREST-only chats get the text unchanged. Buttons inside the notice use `ua:<SIGLA>:<digits>`.
  - `unidades_coletadas() -> list[str]` — profiles with ≥1 linked user (admin counts), GEREST first.
  - Rotina: for each `s` in `unidades_coletadas()`, run the same steps inside `usar(s)`; collector exit 7 → mark `estado/_rotina.json["sem_acesso"][s] = date` and warn admin once per day ("🔒 Sem acesso à caixa {s} no SEI; pulei."), continue with the next unit.
  - Diário Oficial: `DOM_PALAVRAS_PADRAO` (11745) becomes the union of `dom_palavras` of the reader's units (GEREST-only reader → same list as today).
  - Budget: daily/weekly Claude ceilings and the number of automatic profundas are divided by `len(unidades com acesso)` per unit (GEREST alone → same values as today).

- [ ] **Step 1: Write the failing tests:** `test_aviso_multiunidade_tem_prefixo`, `test_aviso_so_gerest_sem_prefixo`, `test_aviso_vai_so_para_quem_tem_a_unidade`, `test_rotina_coleta_cada_unidade_no_seu_contexto` (patch collector; record `ativa()` per call → `["GEREST","GERCON"]`), `test_unidade_sem_acesso_avisa_uma_vez` (two runs same day → one admin message), `test_teto_dividido_entre_unidades` (2 units with access → half the per-unit ceiling; 1 unit → unchanged), `test_dom_palavras_seguem_unidades_do_leitor`.
- [ ] **Step 2: Run** `~/sei-venv/bin/python -m unittest tests.test_bot_avisos_rotina -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS; full suite → baseline only.
- [ ] **Step 5: Commit** `git commit -am "feat(bot): avisos e rotina por unidade, orçamento do plano dividido"`

### Task 8: GERCON profile content

**Files:**
- Create: `unidades/GERCON/CLAUDE.md`, `unidades/GERCON/.claude/settings.json` (copy of `.claude/settings.json` adjusted to the unit root), `unidades/GERCON/.claude/commands` → symlink to `../../../.claude/commands`, `unidades/GERCON/.claude/regras/` (symlink of shared rules that apply + `gercon.md`), `unidades/GERCON/normas` → symlink to `../../normas`, `normas/gercon/*.txt` + `normas/gercon/_como_citar.txt`, `modelos/gercon/` (already has `projeto_basico_padrao.*`, `LEIA-ME.md`)
- Modify: `.gitignore` (whitelist `unidades/*/CLAUDE.md`, `unidades/*/.claude/`), `sei_bot.py` `modelos.json`/model picker so "Redigir" lists models of the active unit (`modelos/<sigla minúscula>/` + shared ones)
- Test: `tests/test_perfil_gercon.py`

**Interfaces:**
- Consumes: Tasks 1, 6.
- Produces: an analysis of a process run in `usar("GERCON")` reads `unidades/GERCON/CLAUDE.md`, which: defines "a unidade" = SEINFRA/GERCON (art. 22, read from `normas/regimento/art_022_gerencia_de_contratos_e_convenios.txt`); lists the 13 classifications verbatim; keeps the GEREST priority rule; **drops** the "Orçamento fora das análises" rule (orçamento is GERCON's matter) and keeps "nunca avaliar preço" out; keeps all "Regras invioláveis", the "Interessado × chefia" rule and the analise.json model (same field names, plus `"unidade": "GERCON"`); points to `normas/gercon/_como_citar.txt` and `modelos/gercon/LEIA-ME.md`; same 14 `## ` titles as GEREST so `atualizar_claude_md.py` tooling stays valid for GEREST.
- Normas to convert (`pdftotext -layout`, one `.txt` per norm, from `~/GERCON/20_Legislação`): Lei 14.133/2021; Decreto 7.983/2013; Súmulas TCU 247, 258/259, 263; Acórdãos TCU 2.622/2013 (BDI), 1.977/2013; IN TCMGO 10/2015, 15/2023, 32/2023; IN CGM 02/2018, 002/2022, OT 001/2023; Decretos municipais 963–967/2022; Lei 9.525 (SRP Goiânia); IN 004/2025 SEFAZ; Manual de Despesa; IN DNIT de reajuste; IN 06/2026 DNIT (riscos); Notas Técnicas IBRAOP (pasta "Orientações IBRAOP"); Licitações e Contratos — Orientações e Jurisprudência do TCU 5ª ed. `_como_citar.txt` follows the format of `normas/_como_citar.txt`.

- [ ] **Step 1: Write the failing tests:** `test_claude_md_gercon_cita_art_22_e_classificacoes` (file contains "art. 22" and each of the 13 strings), `test_claude_md_gercon_sem_regra_orcamento_fora`, `test_titulos_iguais_aos_da_gerest` (same set of `## ` lines), `test_normas_gercon_existem` (`lei_14133_2021.txt` contains "Art. 69."), `test_redigir_lista_modelos_da_unidade`.
- [ ] **Step 2: Run** `~/sei-venv/bin/python -m unittest tests.test_perfil_gercon -v` → FAIL.
- [ ] **Step 3: Create the content.** GEREST check: `cd /tmp && HOME=$(mktemp -d) python3 ~/sei_coleta/atualizar_claude_md.py` → "Nada a fazer".
- [ ] **Step 4: Run** tests → PASS. Real check (one Claude call, Sonnet): in `usar("GERCON")`, copy the collected folder of `23.18.000001744-2` into `unidades/GERCON/caixa/2026-11-06/`, run `analisar_processo_agora("23.18.000001744-2")` → `analise.json` has `"unidade": "GERCON"`, a classification from the GERCON list, `competencia_gerest` = "sim" or "em parte" citing art. 22, and mentions the índices/valor items.
- [ ] **Step 5: Commit** `git commit -am "feat(gercon): perfil, CLAUDE.md, normas e modelos da GERCON"`

### Task 9: DIRPPO and GERAAM skeletons

**Files:**
- Create: `unidades/DIRPPO/CLAUDE.md`, `unidades/GERAAM/CLAUDE.md` (+ `.claude/` and `normas` symlinks as in Task 8)
- Test: extend `tests/test_perfil_gercon.py` → `tests/test_perfis_unidades.py`

**Interfaces:**
- Produces: GERAAM `CLAUDE.md` = GEREST structure with "a unidade" = art. 24 and its competences (incl. apoio à desapropriação, art. 24 § 4º). DIRPPO `CLAUDE.md` = art. 21; extra rule: in `provavel_resposta`, split the request **item by item and name the gerência that answers each one** (GERCON art. 22, GEREST art. 23, GERAAM art. 24), using the João Leite case as the example; classifications = GEREST's list.

- [ ] **Step 1: Write the failing tests:** `test_dirppo_tem_regra_de_distribuicao` (contains "qual gerência responde"), `test_geraam_cita_art_24`, `test_titulos_iguais_aos_da_gerest` for both.
- [ ] **Step 2: Run** → FAIL. **Step 3:** create. **Step 4:** run → PASS.
- [ ] **Step 5: Commit** `git commit -am "feat(unidades): esqueleto DIRPPO e GERAAM"`

### Task 10: Release

**Files:** `VERSAO.txt`, `.manifesto_instalacao`, `sei_bot.py` help texts ("Como funciona": seletor de caixa e 🔁), memory note

- [ ] **Step 1:** Update the "📖 Como funciona" text with one paragraph on caixas/🔁 (shown only to multi-unit users).
- [ ] **Step 2:** Full suite → baseline only. `python -m py_compile sei_*.py`.
- [ ] **Step 3:** Bump `VERSAO.txt` to the next `2026-11-DD.N`; recompute hashes in `.manifesto_instalacao` for every changed listed file (`sha256sum`).
- [ ] **Step 4:** `systemctl --user restart sei-bot && sleep 15 && systemctl --user is-active sei-bot` → `active`. Smoke test in Telegram as admin: 🏠 Início shows the picker with 4 units; choose GEREST → menu identical to before plus `📍 GEREST` and 🔁; choose GERCON → caixa empty (no access yet) without errors. Ask Ludmilla's chat state unchanged (GEREST-only → no picker).
- [ ] **Step 5: Commit** `git commit -am "release: multiunidade fase 1 (VERSAO …)"`
