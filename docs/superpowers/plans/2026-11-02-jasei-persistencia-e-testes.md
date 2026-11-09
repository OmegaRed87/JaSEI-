# JáSEI! Persistência e Fluxos Seguros Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Corrigir o bloqueio indevido da caixa, tornar estados críticos resistentes a interrupções e adicionar testes unitários para os fluxos modificados.

**Architecture:** Manter a arquitetura atual e aplicar mudanças pequenas: autorização continua centralizada em `permitido()`, gravações críticas usam arquivo temporário no mesmo diretório e `os.replace()`, e os testes isolam `BASE`/arquivos em diretórios temporários. Não haverá reescrita do bot nem banco de dados novo.

**Tech Stack:** Python 3, `unittest`/`unittest.mock` da biblioteca padrão, JSON, `pathlib`, `os.replace`, threads já existentes.

**Spec:** Diagnóstico e escopo aprovados na conversa de 2026-11-02.

## Global Constraints

- Não abrir o SEI, o Chrome ou a porta 9222.
- Não alterar documentos coletados, anexos, normas, credenciais ou `CLAUDE.md`.
- Não adicionar dependências externas.
- Preservar os comandos e a compatibilidade do bot.
- Não considerar JSON corrompido como estado vazio quando isso puder ocultar perda de dados.

## Review Focus

- Usuário observador consulta a caixa, pagina e filtra sem obter botões administrativos.
- Interrupção durante gravação não destrói pedidos, aprovações ou corte da reunião.
- Dois callbacks concorrentes não sobrescrevem o mesmo estado persistido.
- JSON ausente continua sendo estado inicial; JSON inválido é sinalizado sem apagar dados.
- Processo não é preparado enquanto seus anexos ainda estão baixando.

---

### Task 1: Acesso à caixa e persistência do bot

**Files:**
- Modify: `sei_bot.py:3284-3290, 3250-3274, 4481-4509, 583-592`
- Create: `tests/test_bot_persistencia.py`

**Interfaces:**
- Preserve `ler_aprovacoes()`, `pedir_aprovacao()`, `decidir_aprovacao()`, `ler_reuniao()` e `gravar_reuniao()`.
- Add one private helper for atomic JSON writes, with the existing path/data conventions.

- [ ] **Step 1: Write tests**
  - Assert `cx:` is allowed by `_filtrar()` for an observer while an administrative prefix remains hidden.
  - Assert atomic writes leave the previous file intact when replacement fails.
  - Assert approval and meeting state use the atomic writer.

- [ ] **Step 2: Implement minimal fixes**
  - Remove only `cx:` from `BOTOES_ADMIN`.
  - Add a same-directory temporary-file + `os.replace()` helper and use it for `pedidos.json`, `_aprovacoes.json`, and `_reuniao.json`; retain mode `0600` where already required.
  - Add a lock around approval read-modify-write operations.
  - Keep missing-file behavior, but do not silently overwrite an existing invalid file.

- [ ] **Step 3: Run tests**
  - `python3 -m unittest -v tests.test_bot_persistencia`

### Task 2: Persistência do coletor e validade mínima

**Files:**
- Modify: `sei_caixa.py:1994-1998` and the existing artifact-finalization path.
- Modify: `sei_resumo.py` only where it decides to reuse collected artifacts.
- Create: `tests/test_coleta_estado.py`

**Interfaces:**
- Preserve `marcar_estado()` and all callers.
- Add only a private atomic-write helper or reuse the helper if importing it does not execute bot startup code.

- [ ] **Step 1: Write tests**
  - Assert `marcar_estado()` writes valid JSON through replacement and preserves the prior file on a failed replacement.
  - Assert an incomplete marker is not treated as a completed collection.

- [ ] **Step 2: Implement minimal fixes**
  - Make state writes atomic.
  - Add a completion marker only at the end of the existing collection path, without changing the collected data schema unnecessarily.
  - Make reuse require that marker when present, while retaining compatibility for known legacy complete folders.

- [ ] **Step 3: Run tests and compile**
  - `python3 -m unittest -v tests.test_coleta_estado`
  - `python3 -m py_compile sei_caixa.py sei_resumo.py`

### Task 3: Downloads e preparação

**Files:**
- Modify: `sei_bot.py` download/preparation flow around `baixar_anexo()` and the “Terminei” handlers.
- Create or extend: `tests/test_downloads_preparacao.py`

**Interfaces:**
- Preserve Telegram callback data and user-facing command names.
- Track pending downloads per preparation request; completion must be observable by the existing handler.

- [ ] **Step 1: Write tests**
  - Assert preparation is rejected while a request has active downloads.
  - Assert preparation proceeds after all downloads finish.
  - Assert a failed download does not count as complete.

- [ ] **Step 2: Implement minimal synchronization**
  - Register each download before starting it and clear it in a `finally` block.
  - Gate “Terminei” on an empty pending set and show a concise retry message otherwise.
  - Keep file-size and filename validation unchanged.

- [ ] **Step 3: Run tests**
  - `python3 -m unittest -v tests.test_downloads_preparacao`

### Task 4: Regression verification

**Files:**
- Modify: only tests if a verified regression requires it.

- [ ] **Step 1: Run the complete test suite**
  - `python3 -m unittest discover -v tests`

- [ ] **Step 2: Compile all tracked Python modules**
  - `python3 -m py_compile *.py`

- [ ] **Step 3: Inspect the diff**
  - Confirm no collected data, credentials, norms, `CLAUDE.md`, or runtime service files changed.
  - Confirm no SEI/Chrome command was run.

- [ ] **Step 4: Report remaining risks**
  - Report any untested live Telegram/SEI behavior explicitly; do not claim end-to-end validation.
