# Contas do Claude no Já SEI! (2026-11-26) — especificação

> Especificação de 26/11/2026 do modo anterior do Claude. Com 🎠 ligado, a escolha é por chamada. Consulte `/ia` e `jasei/ia/` para o funcionamento atual.

Pedido do dono: na aba do administrador, controlar qual conta (perfil) do Claude Code o robô usa nas leituras e
análises. Há 3 perfis no Pi. O robô troca sozinho quando a cota da conta em uso acaba e troca quando o
administrador mandar.

## Fatos (conferidos em 26/11)

| perfil | pasta (CLAUDE_CONFIG_DIR) | conta (`.claude.json` → oauthAccount) | plano |
|---|---|---|---|
| conta1 | `~/.claude` (padrão: **sem** CLAUDE_CONFIG_DIR; o `.claude.json` fica em `~/.claude.json`) | lucas.barreto… (org "lucas…'s Organization") | pro |
| conta2 | `~/.claude-conta2` (`.claude.json` dentro da pasta) | gustavolemos@… org LDT-UFG | team |
| conta3 | `~/.claude-conta3` | gustavolemos@… org LI2T UFG Transportes | team |

- Toda chamada do robô ao Claude passa por `jasei/analise.py: ambiente_claude()` (env do subprocess). É o
  ÚNICO ponto onde a conta entra.
- `claude auth status` da conta1 devolve `email: null` (login por token); o e-mail/org estão em `~/.claude.json`.
- A cota já é guardada por conta (`estado/_cotas/<email_org_plano>.json`) e `cota_claude.conferir_conta()` troca a
  cota ativa (`estado/_cota_claude.json`) quando `conta_logada()` muda. `relogio_conta()` (thread, a cada 60 s)
  chama `conferir_conta()`.
- `cota_claude.cota_batida(agora)` diz se a conta em uso bateu limite (5 h, semana, teto do dia do robô).
- `cota_claude.ler_uso_pelo_claude_code()` lê o uso real (haiku mínimo, rate_limit_event) com `ambiente_claude()`.

## O que fazer (menor mudança que resolve)

### 1. Novo módulo `jasei/contas_claude.py`
- Registro em `N.arquivo_privado("contas_claude.json")`:
  `{"perfis": [{"id": "conta1", "dir": "~/.claude"}, {"id": "conta2", "dir": "~/.claude-conta2"},
  {"id": "conta3", "dir": "~/.claude-conta3"}], "ativo": "conta1", "auto": true, "uso": {id: leitura}}`.
  Sem arquivo: cria com os perfis cujas pastas existem, `ativo` = conta1, `auto` = true. Trava (Lock) e gravação
  atômica (`N._gravar_json_atomico`).
- `pasta(perfil)`, `ativo()`, `env_do_perfil(pid, base_env)`: para `~/.claude` REMOVE `CLAUDE_CONFIG_DIR` do env;
  para as outras, define `CLAUDE_CONFIG_DIR`.
- `identidade(pid)`: lê o `oauthAccount` do `.claude.json` do perfil (`~/.claude.json` para `~/.claude`;
  `<dir>/.claude.json` para as outras) → `{"email", "org"}` (minúsculo no e-mail).
- `usar(pid, por="administrador")`: grava `ativo`, chama `Q.conferir_conta()` (troca a cota) e, em thread,
  `Q.ler_plano_auto(forcar=True)`; registra `N.evento("conta_claude", etapa="usar", ...)`.
- `ler_uso(pid)`: como `Q.ler_uso_pelo_claude_code()` mas com o env do perfil pedido (refatorar
  `ler_uso_pelo_claude_code(env=None)`); guarda em `uso[pid]` com `lido_em`.
- `trocar_se_esgotada(agora=None)`: se `auto` e `Q.cota_batida(agora)` não é None e a última tentativa foi há
  > 20 min: para cada outro perfil na ordem da lista (começando depois do ativo, circular), `ler_uso(pid)`;
  o candidato serve se a leitura deu certo e `sessao_pct < teto` (`N.TETO_JANELA_NOITE` na rotina da noite,
  `N.TETO_JANELA_DIA` fora; use `Q.periodo_atual`) e `semana_pct < 0.95`. O primeiro que servir: `usar(pid,
  por="troca automática")` e avisa o administrador (motivo da troca, de qual para qual, uso lido). Nenhum
  serve: avisa uma vez por dia "todas as contas estão no limite" com o reinício mais cedo. Não troca se uma
  chamada do Claude estiver rodando? — NÃO precisa: o env é lido na hora de cada chamada.
  `# shortcut:` o consumo de uma chamada que termina depois da troca vai para a cota da conta nova.
- `tela(msg_id=None)`: mensagem HTML (para o administrador), ex.:
  ```
  🤖 Contas do Claude
  O robô usa a conta marcada com ✅ nas análises, no Pergunte e no Diário.

  ✅ Conta 1 · lucas.barreto… (Pro) — em uso
     5 h: 41 % · semana: 97 % · lido às 08:57
  ▫️ Conta 2 · gustavolemos… · LDT-UFG (Team)
     5 h: 3 % · semana: 16 % · lido às 09:10
  ▫️ Conta 3 · …

  🔁 Troca automática: ligada. Quando a conta em uso bater o limite, passo para a próxima com folga.
  ```
  Botões: uma linha por perfil não ativo `▶️ Usar a conta N` (`ccl:usar:<id>`); `🔄 Ler o uso de todas`
  (`ccl:ler`); `🔁 Troca automática: desligar/ligar` (`ccl:auto`); `🔒 Administração` (`aj:admin`).
  Textos seguem docs/LINGUAGEM.md (frases curtas, sem jargão: "conta", "limite de 5 h", "semana").
  E-mail encurtado (até o @ e 3 letras).
- `tratar_botao(acao_resto, msg_id)` para `ccl:`.

### 2. Integração (só isto)
- `jasei/analise.py: ambiente_claude()`: o retorno passa por `CC.env_do_perfil(CC.ativo(), env)`.
- `jasei/cota_claude.py`:
  - `conta_logada()`: sem e-mail no `auth status`, usa `CC.identidade(CC.ativo())`.
  - `ARQS_LOGIN`/`assinatura_login()`: usar os arquivos do perfil ativo (`.credentials.json` da pasta e o
    `.claude.json` do perfil).
  - `relogio_conta()`: depois de `conferir_conta()`, a cada volta, `CC.trocar_se_esgotada()` (com try/except).
  - mensagem de `conferir_conta()`: tirar a frase do claude.ai no navegador (não vale mais: o uso é lido pelo
    Claude Code) e dizer qual perfil.
  - `ler_plano_auto`: depois de ler com sucesso, guardar também em `CC` (`uso[ativo]`).
- `jasei/menu.py`: no menu `admin`, botão `🤖 Contas do Claude` (`go:contas_claude`), e no texto do menu uma
  linha explicando.
- `jasei/roteador.py`: `go:contas_claude` → `CC.tela(msg_id)`; ação `ccl` → `CC.tratar_botao`.
- `jasei/usuarios.py`: `"ccl:"` e `"go:contas_claude"` em `BOTOES_ADMIN`.
- Comando `/contas` (admin, em `SO_ADMIN`) abre a mesma tela.

### 3. Testes (`tests/test_contas_claude.py`)
- env: conta1 tira `CLAUDE_CONFIG_DIR`; conta2 define.
- identidade lida de `.claude.json` falso (HOME temporário).
- `trocar_se_esgotada`: com a conta em uso batida e leituras falsas (conta2 0,96 semana, conta3 0,10/0,20) troca
  para a conta3; com `auto` falso não troca; dentro dos 20 min não tenta de novo; nenhuma com folga → não troca.
- botões admin: `ccl:` bloqueado para servidor (`US.permitido`).

## Fora do escopo
Login/logout das contas (feito no terminal pelo dono), ordem configurável pelo bot, contas novas pelo bot.
