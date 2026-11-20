# Lotação, acesso a processos e ferramentas por caixa — plano

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** cada usuário tem uma lotação confirmada pelo administrador; só usa as ferramentas da caixa em que está; só
vê processo restrito/sigiloso que tramitou por uma caixa dele.

**Architecture:** lotação no cadastro (`usuarios.json`) deriva as caixas (`sei_unidades.unidades_de`). Os perfis
`unidades/<SIGLA>.json` ganham `"ferramentas"`. `jasei/usuarios.permitido()` — o ponto por onde já passam todos os
botões e comandos — passa a checar a ferramenta da caixa ativa e o acesso ao processo do botão.

**Tech Stack:** Python 3 (venv `~/sei-venv`), unittest, bot do Telegram (`jasei/`).

**Spec:** `docs/superpowers/specs/2026-11-20-lotacao-e-ferramentas-por-caixa-design.md`

## Global Constraints

- Trabalhar na worktree `.worktrees/lotacao-caixa` (branch `lotacao-caixa`), a partir de `main`.
- Suíte: `tmp=$(mktemp -d); ln -s "$PWD" "$tmp/sei_coleta"; HOME=$tmp ~/sei-venv/bin/python -m unittest discover -s tests` (hoje ≈1297 OK).
- Cadastro sempre sob `USUARIOS_TRAVA` + `gravar_usuarios` (gravação atômica). Nunca gravar `usuarios.json` da produção nos testes.
- Prefixos novos de botão: `ul:` (lotação no pedido), `cv:` (lotação no convite), `ut:` (lotação no cartão do usuário) — todos admin; `mdc:` (conferir medição).
- Ferramentas por caixa: GEREST `["projeto"]`, GERCON `["orcamento", "licitacao"]`, GERAAM `["medicao"]`, DIRPPO `[]`.
- Mapa botão → ferramenta: `cc:`, `ctr:` → `projeto`; `op:` → `orcamento`; `lp:`, `lq:` → `licitacao`; `mdc:` → `medicao`. Botão fora do mapa = comum.
- A regra de ferramenta vale também para o admin (decisão do plano: funcionalidade depende da caixa; o admin troca de caixa).
- Texto ao barrado por processo: `🔒 Processo restrito, fora da sua unidade.` (nada mais do processo).
- Linguagem das mensagens: português claro, sem jargão do robô (docs/LINGUAGEM.md).

## Review Focus

1. Usuário atual sem `lotacao` (antes da migração) não pode perder as caixas que tem: com `unidades` gravado, vale `unidades`.
2. Usuário sem caixa nenhuma: `unidade_ativa_de` não pode quebrar o atendimento (`atender_update` usa a sigla em `sei_unidades.usar`).
3. Botão velho de outra caixa (ex.: `op:ok:<dig>` tocado depois de trocar para a GEREST) deve ser recusado.
4. Processo restrito sem `andamentos.txt` (coleta incompleta) deve ser negado, não liberado.
5. Diretor da DIRPPO deve receber GERCON, GEREST e GERAAM pela diretoria (`"diretoria": "SEINFRA/DIRPPO"` nos perfis).

---

### Task 1: Lotação deriva as caixas

**Files:**
- Modify: `sei_unidades.py:63-65` (`unidades_de`)
- Modify: `jasei/usuarios.py:150-155` (tirar o `setdefault("unidades", [PADRAO])`), `:204-208` (`unidade_ativa_de`)
- Test: `tests/test_bot_lotacao.py` (novo); ajustar `tests/test_bot_unidades.py::test_usuario_antigo_vira_gerest`

**Interfaces:**
- Produces: `sei_unidades.unidades_de(usuario: dict) -> list[str]`; `sei_unidades.gerencias_da_diretoria(sigla: str) -> list[str]`.

- [ ] **Step 1: testes que falham**

```python
def test_lotacao_define_caixa(self):
    self.assertEqual(U.unidades_de({"nivel": "servidor", "lotacao": "GERCON"}), ["GERCON"])
def test_diretor_recebe_gerencias(self):
    self.assertEqual(U.unidades_de({"nivel": "diretor", "lotacao": "DIRPPO"}), ["DIRPPO", "GERCON", "GEREST", "GERAAM"])  # ordem dos perfis
def test_extra_soma(self):
    self.assertEqual(U.unidades_de({"nivel": "servidor", "lotacao": "GEREST", "extras": ["GERAAM"]}), ["GEREST", "GERAAM"])
def test_antigo_sem_lotacao_mantem_unidades(self):
    self.assertEqual(U.unidades_de({"nivel": "gerente", "unidades": ["GEREST", "GERAAM"]}), ["GEREST", "GERAAM"])
def test_sem_lotacao_sem_caixa(self):
    self.assertEqual(U.unidades_de({"nivel": "servidor"}), [])
    self.assertEqual(U.unidades_de(None), [])
def test_sem_caixa_ativa_padrao_sem_erro(self):   # chat sem caixa: contexto PADRAO, lista vazia
    self.assertEqual(sei_bot.US.unidades_do_chat(111), [])
    self.assertEqual(sei_bot.US.unidade_ativa_de(111), U.PADRAO)
```
(conferir a ordem real dos perfis pelo campo `ordem` e ajustar o esperado do diretor.)

- [ ] **Step 2: rodar e ver falhar** — `HOME=$tmp ~/sei-venv/bin/python -m unittest tests.test_bot_lotacao -v`
- [ ] **Step 3: implementar.** `unidades_de`: se tem `lotacao` → lotação + `gerencias_da_diretoria(lotacao)` se nível `diretor` + `extras`; senão `unidades` gravado; senão `[]`. Sempre filtrado e ordenado por `perfis()`. `gerencias_da_diretoria(s)` = perfis cujo `diretoria` == `perfis()[s]["sei"]`. O botão `uy:` (cartão do usuário) passa a mexer em `extras` quando há `lotacao` (lotação não se desmarca por ele). `unidade_ativa_de` com lista vazia devolve `PADRAO`.
- [ ] **Step 4: suíte inteira verde** (atualizar o teste antigo `test_usuario_antigo_vira_gerest` para o novo comportamento: sem nada → `[]`).
- [ ] **Step 5: commit** `feat: lotação define as caixas do usuário`

### Task 2: Quem não tem caixa só consulta processo público

**Files:**
- Modify: `jasei/usuarios.py` (`permitido`, `avisar_bloqueio`), `jasei/menu.py` (📥 Caixa sem caixa)
- Test: `tests/test_bot_lotacao.py`

**Interfaces:**
- Consumes: `unidades_de` (Task 1).
- Produces: `US.sem_caixa(chat: int) -> bool`.

- [ ] **Step 1: testes** — usuário sem caixa: `permitido("servidor", botao="anl:26180000036710")` é `False`; `permitido("servidor", botao="aj:inicio")` é `True`; `permitido("servidor", comando="/processo")` é `True`; admin nunca é sem caixa.
- [ ] **Step 2: ver falhar.**
- [ ] **Step 3: implementar.** Em `permitido`, para não-admin com `sem_caixa`: só `aj:`, `go:caixa`, `docs:`, `full:`, `pv:` e os comandos `/start`, `/ajuda`, `/processo`, `/buscar`. 📥 Caixa e `avisar_bloqueio` dizem: "Sua lotação ainda não foi confirmada pelo administrador. Até lá, você só consulta processos públicos pelo número."
- [ ] **Step 4: suíte verde.**
- [ ] **Step 5: commit** `feat: usuário sem lotação confirmada fica sem caixa`

### Task 3: Lotação por botões (pedido, convite, cartão do usuário)

**Files:**
- Modify: `jasei/usuarios.py` (`conceder`, mensagem do pedido ~linha 515, `cmd_convidar`, `/start` com convite ~linha 462, `cmd_usuarios`, `tratar_botao_admin`, `BOTOES_ADMIN`)
- Modify: `sei_painel_acesso.py:86,101` só se quebrar (usa `unidades_de`; conferir que sem caixa → `[]`)
- Test: `tests/test_bot_lotacao.py`

**Interfaces:**
- Produces: `conceder(chat, nivel, nome, usuario="", por="convite", gerencia="", matricula="", orgao="", lotacao="")`; convite gravado `{"nivel", "lotacao", "ate"}`.

- [ ] **Step 1: testes**
  - `tratar_botao_admin("ua", "555:servidor", 1)` **não** grava o usuário; edita a mensagem com botões `ul:555:servidor:<SIGLA>` para cada perfil + `ul:555:servidor:-` ("Sem caixa").
  - `tratar_botao_admin("ul", "555:servidor:GERCON", 1)` grava `nivel=servidor`, `lotacao=GERCON`, sem `unidades`; `unidades_do_chat(555) == ["GERCON"]`.
  - `ul:...:-` grava sem lotação → `unidades_do_chat == []`.
  - `cmd_convidar("servidor")` sem lotação não gera link (mostra botões `cv:servidor:<SIGLA>`); `tratar_botao_admin("cv", "servidor:GEREST", 1)` gera convite com `lotacao="GEREST"`; o `/start c…` concede com essa lotação.
  - `tratar_botao_admin("ut", "111:GERAAM", 1)` troca a lotação e remove `GERAAM` de `extras` se estiver lá.
  - `"ul:"`, `"cv:"`, `"ut:"` em `BOTOES_ADMIN` (`permitido("gerente", botao="ul:1:servidor:GEREST") is False`).
- [ ] **Step 2: ver falhar.**
- [ ] **Step 3: implementar.** A mensagem do pedido continua mostrando o "📍 local" que a pessoa escreveu (texto livre, informativo). O cartão do usuário ganha a linha "📍 Lotação: <SIGLA ou não confirmada>" e uma linha de botões `ut:` (✅ na atual); os botões `uy:` ficam com o rótulo "➕ Caixa extra". O aviso de acesso liberado à pessoa diz a caixa.
- [ ] **Step 4: suíte verde.**
- [ ] **Step 5: commit** `feat: lotação escolhida por botões no pedido, no convite e no cartão do usuário`

### Task 4: Ferramentas por caixa

**Files:**
- Modify: `unidades/GEREST.json`, `GERCON.json`, `GERAAM.json`, `DIRPPO.json` (+ `"ferramentas"`)
- Modify: `jasei/usuarios.py` (`FERRAMENTA_DO_BOTAO`, `tem_ferramenta`, `permitido`)
- Modify: `jasei/comandos.py:347` e `jasei/roteador.py:85` (trocar `ativa() == "GERCON"` por `tem_ferramenta`); `jasei/unidades/gercon.py:71,428,1581` idem
- Test: `tests/test_bot_ferramentas_caixa.py` (novo)

**Interfaces:**
- Produces: `US.tem_ferramenta(nome: str, sigla: str | None = None) -> bool` (sigla padrão = `sei_unidades.ativa()`); `US.FERRAMENTA_DO_BOTAO: dict[str, str]`.

- [ ] **Step 1: testes**
  - `with sei_unidades.usar("GERCON")`: `permitido("servidor", botao="cc:26180000036710")` False; `permitido("servidor", botao="op:ini:26180000036710")` True.
  - `with usar("GEREST")`: `cc:` True, `op:ok:…` False (botão velho), `mdc:` False.
  - `with usar("GERAAM")`: `mdc:` True; `with usar("DIRPPO")`: `cc:`, `op:`, `mdc:` False; `anl:` True em todas.
  - admin em GEREST: `op:` False.
  - `botoes_mais_acoes` em GERCON não tem "🧮 Conferir cálculos"; em GEREST não tem "📐 Orçar projeto".
- [ ] **Step 2: ver falhar.**
- [ ] **Step 3: implementar.** Em `permitido`, antes de qualquer outra regra (inclusive a do admin): se o prefixo do botão está em `FERRAMENTA_DO_BOTAO` e a caixa ativa não tem a ferramenta → `False`. `avisar_bloqueio` diferencia: "🔒 Esta função é de outra caixa." No cartão, adicionar `N.b("📏 Conferir medição", f"mdc:{digitos}")` em `botoes_mais_acoes` (o filtro por `permitido` já esconde fora da GERAAM). Renomear o botão `anl:` sem análise para "🧠 Analisar o processo" (`comandos.py:205`).
- [ ] **Step 4: suíte verde** (testes antigos de GERCON que dependem de `ativa() == "GERCON"` devem continuar passando).
- [ ] **Step 5: commit** `feat: ferramentas de cada caixa declaradas no perfil e conferidas no toque`

### Task 5: Acesso a processo restrito pela tramitação

**Files:**
- Modify: `jasei/usuarios.py` (`pode_ver_processo`, uso em `permitido` não — ver Step 3)
- Modify: `jasei/roteador.py:297` (botões), `jasei/comandos.py` (`enviar_cartao` ~linha 381, `enviar_completo`), `jasei/sei_chrome.py:343` (depois de `coletar_processo`, o cartão já passa por `enviar_cartao`: só conferir), `jasei/pergunte.py` (se carregar processo pelo número, mesmo portão)
- Test: `tests/test_bot_acesso_restrito.py` (novo)

**Interfaces:**
- Consumes: `unidades_do_chat` (Task 1), `N.modulo_resumo().carregar(numero) -> (pasta, reg, a, origem)`.
- Produces: `US.pode_ver_processo(chat: int, numero: str) -> bool`; `US.NEGADO_RESTRITO = "🔒 Processo restrito, fora da sua unidade."`.

- [ ] **Step 1: testes** (pasta temporária com `dados.json` e `andamentos.txt` no formato `dd/mm/aaaa hh:mm | SEINFRA/GEREST | m123 | texto`)
  - público (`acesso_restrito` ausente/falso) → True para qualquer chat, inclusive sem caixa.
  - restrito com andamento em `SEINFRA/GERCON`, chat com caixa GERCON → True.
  - restrito só com andamentos em `SEINFRA/GAB`, chat GEREST → False.
  - restrito sem `andamentos.txt` → False.
  - restrito, diretor DIRPPO, andamento só em `SEINFRA/GEREST` → True (caixas pela diretoria).
  - admin → True sempre. Processo não coletado (pasta None) → True (o portão é da busca no SEI, que coleta e volta a passar aqui).
  - `tratar_botao` com `dado="anl:26180000036710"` de processo negado → envia `NEGADO_RESTRITO` e não chama `AN`.
- [ ] **Step 2: ver falhar.**
- [ ] **Step 3: implementar.** Restrito = `reg.get("acesso_restrito") or reg.get("restrito")`. Unidades do processo = 2º campo de cada linha de `andamentos.txt` (só a pasta da última coleta; leitura de texto, sem SEI). Siglas da pessoa = `perfis()[s]["sei"]` de `unidades_do_chat(chat)`. No `tratar_botao`, depois de `permitido`: achar `re.search(r"(?<!\d)\d{13,17}(?!\d)", dado)`; se achar e `not pode_ver_processo` → `N.enviar(NEGADO_RESTRITO)` e return. Em `enviar_cartao`/`enviar_completo` e no `/processo`: mesmo portão antes de montar o texto.
- [ ] **Step 4: suíte verde.**
- [ ] **Step 5: commit** `feat: processo restrito só para quem tem caixa por onde ele tramitou`

### Task 6: 📏 Conferir medição (GERAAM)

**Files:**
- Create: `.claude/commands/conferir-medicao.md` (vale para todas as caixas pelo link simbólico; só a GERAAM tem o botão)
- Modify: `jasei/analise.py` (`conferir_medicao`, `mostrar_medicao`), `jasei/roteador.py` (`acao == "mdc"`)
- Test: `tests/test_bot_ferramentas_caixa.py`

**Interfaces:**
- Produces: `AN.conferir_medicao(digitos: str) -> None` (via `tarefa_claude(titulo="Conferência da medição de <nº>", icone="📏", numero, "conferir-medicao.md", "medicao.json", lambda: mostrar_medicao(digitos), "lê boletim, contrato e medições anteriores; 5 a 15 min")`); `AN.mostrar_medicao(digitos: str) -> None`.

- [ ] **Step 1: teste** — `mostrar_medicao` com `medicao.json` de exemplo `{"resumo": "...", "itens": [{"item": "Item 3.1 escavação", "situacao": "diverge", "observacao": "acumulado 120 m³ > contratado 100 m³"}]}` envia uma mensagem com o resumo e a linha do item; roteador com `mdc:<dig>` em GERAAM chama `conferir_medicao`.
- [ ] **Step 2: ver falhar.**
- [ ] **Step 3: implementar.** O comando segue a seção "Medição" de `unidades/GERAAM/CLAUDE.md` (planilha × contrato: preços unitários contratuais, quantidades acumuladas, saldo; memória de cálculo da fiscalização; documentos exigidos pela CGM/TCM) e grava `medicao.json` com `resumo`, `itens[{item, situacao: "confere"|"diverge"|"não verificável", observacao, onde}]` e `pendencias`. Nada de avaliar preço novo (é da GERCON). Respeitar as regras invioláveis e a leitura completa.
- [ ] **Step 4: suíte verde.**
- [ ] **Step 5: commit** `feat: 📏 conferir medição na caixa da GERAAM`

### Task 7: Migração dos usuários atuais, versão e instalação

**Files:**
- Create: `ferramentas/lotacao_migrar.py` (propõe; `--gravar` aplica)
- Modify: `VERSAO.txt` (próxima versão do dia, ex. `2026-11-20.1`), `README.md` (seção de usuários: lotação, caixas, ferramentas)

- [ ] **Step 1:** script lê `usuarios.json` e propõe `lotacao` = `sigla_curta(gerencia)` se for um perfil; senão a única caixa de `unidades`; senão "escolher". Imprime tabela nome · nível · local · caixas hoje · lotação proposta · caixas depois. Sem `--gravar` não grava.
- [ ] **Step 2:** rodar sem `--gravar` e **mostrar ao dono**; aplicar só depois do ok dele (os "escolher" ficam para os botões `ut:`).
- [ ] **Step 3:** suíte inteira verde na worktree e, depois do merge em `main`, de novo na produção.
- [ ] **Step 4:** merge em `main`, `systemctl --user restart sei-bot`, conferir `journalctl --user -u sei-bot -n 30` sem erro.
- [ ] **Step 5:** commit `chore: versão 2026-11-20.x — lotação e ferramentas por caixa`
