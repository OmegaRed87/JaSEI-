# 🤔 Pensar junto: plano de construção

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Botão 🤔 Pensar junto no cartão do processo. A pessoa conversa com o Claude sobre aquele processo, com memória entre as mensagens. Quando contesta um ponto da análise, ouve Codex, agy e Neon na hora. O ponto é conferido à noite e validado pelo dono antes de a resposta voltar ao servidor.

**Architecture:** O histórico fica guardado pelo robô e é reenviado a cada turno (`claude -p --no-session-persistence`). A execução reaproveita o isolamento e o streaming do 💬 Pergunte, extraídos para funções compartilhadas. O modo conversa usa as esperas (`N.ESPERAS`). Os outros modelos recebem só um pacote de texto já limpo. À noite, uma conferência só de leitura grava `_conferido.json`. A análise só muda quando o dono confirma.

**Tech Stack:** Python 3.13 (`~/sei-venv`), Telegram Bot API pelo `jasei.nucleo`, Claude Code CLI, `codex`, `agy` e `neon` (com `--direto`), `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-01-pensar-junto-design.md`

## Global Constraints

- **Onde trabalhar:** worktree `~/sei_coleta-worktrees/pensar-junto` (branch `pensar-junto`), criada com o skill `superpowers:using-git-worktrees`. A suíte importa `sei_dom` da produção: teste isolado e de novo depois de instalar.
- **Testes:** `~/sei-venv/bin/python -m unittest discover -s tests -p "test_pensar*.py"` (rodar da raiz). A suíte inteira roda antes da instalação.
- **Quem usa:** administrador, diretor, gerente e servidor. O observador **não** vê nenhum botão `pj*`.
- **Prazos e limites:**
  - conversa expira com **30 min** parada;
  - histórico guardado por **7 dias**;
  - histórico reenviado até **12.000 caracteres** (o mais antigo vira resumo de uma linha);
  - espera de **20 s** para juntar mensagens picotadas;
  - **3 min** por modelo de fora;
  - **1** ponto por processo por noite e **3** pontos por pessoa por dia;
  - pendente expira com **24 h**;
  - aviso depois de **3 noites** sem conferência;
  - lembrete ao dono depois de **3 dias** sem validação.
- **Noite:** das **22h às 6h59** a fila de pendentes não roda. Pendente nesse período: "volta amanhã às 7h".
- **Dados pessoais:** CPF, RG, telefone, e-mail e matrícula de pessoa física viram `[removido]` antes de sair para Codex, agy ou Neon. CNPJ e número SEI ficam. Processo de pessoal não mostra o 🔎.
- **Gravação:** nada é gravado em `aprendizados.md` pelo Pensar junto. `correcao.json` só depois de ✅ Confirmar ou ✏️ Ajustar do dono.
- **Trava única:** um Claude por vez (`N.vez_do_claude`). Codex, agy e Neon também rodam dentro dela, um de cada vez.
- **Registro:** pedido ao 🔎, conferência da noite e cada validação do dono vão para o registro de atividades (`N.registrar`).
- **Cota:** cada turno passa por `Q.cota_permite(previsto=Q.custo_previsto("pensar") or Q.custo_previsto("pergunta"))`.
- **Mensagens:** português simples, padrão de blocos do robô (número com assunto por `N.com_assunto`, divisor ┈), até ~3.500 caracteres por bloco (`PG.formatar_resposta`).
- **Instalação:** backup em `backup/<AAAAmmdd-HHMMSS>/`, `VERSAO.txt` = `2026-12-01.3` (ou o próximo `.N` livre no dia da instalação), commit com o rodapé do repositório, `systemctl --user restart sei-bot`.

## Review Focus

1. **Processo que vira restrito, ou pessoa que perde a caixa, no meio da conversa ou com pendente na fila:** a resposta não sai, o histórico é apagado, e a retomada depois da virada barra também. Teste na Task 6 (`test_retomada_barra_quem_perdeu_acesso`).
2. **Número de outro processo digitado no modo conversa:** abre o cartão do outro e encerra a conversa, sem mandar o texto ao Claude. Teste na Task 4 (`test_numero_de_outro_processo_encerra`).
3. **Resposta do Claude sem a linha `PONTO_CONTESTADO`, ou com ela no meio do texto:** o 🔎 só aparece com a marca, e a marca nunca aparece para o usuário. Teste na Task 5 (`test_marca_ponto_some_do_texto`).
4. **Os três modelos fora do ar:** o servidor vê "fora do ar" em cada um e o ponto vai para a noite assim mesmo. Teste na Task 7 (`test_todos_fora_do_ar_vai_para_noite`).
5. **Mensagem enquanto o Claude ainda responde o turno anterior:** entra no turno seguinte, nunca se perde nem sai fora de ordem. Teste na Task 4 (`test_mensagem_durante_resposta_vai_para_proximo_turno`).

---

### Task 1: Execução de leitura compartilhada com o Pergunte

Extrai de `jasei/pergunte.py` o que o Pensar junto vai reutilizar, sem mudar o comportamento do Pergunte.

**Files:**
- Modify: `jasei/pergunte.py` (`_comando_pergunta`, linhas ~351-393; `_responder_ja_sei`, linhas ~396-520)
- Test: `tests/test_pensar_execucao.py`

**Interfaces:**
- Produces:
  - `PG.negacoes_leitura(cwd: Path, consulta: Path) -> list[str]`: a lista `negadas` montada hoje dentro de `_comando_pergunta` (ferramentas bloqueadas, perfis do Claude, pastas `pergunta-*` alheias, `estado/`, `aprendizados.md` etc.).
  - `PG.rodar_leitura(cmd: list[str], cwd: Path, msg, cabecalho: str, ocultos: set[str], acesso_ok: Callable[[], bool], timeout_min: int = 10) -> dict` que devolve `{"resposta": str, "codigo": int|None, "bruto": str, "custo": float|None}`. É o laço de streaming atual (Popen, relógio, `FiltroParcial`, edição a cada 2,5 s com `cabecalho`), dentro de `N.vez_do_claude` e `N.tarefa.trava`.
  - `_comando_pergunta` e `_responder_ja_sei` passam a chamar essas duas funções.

- [ ] **Step 1: Escrever o teste que falha**

```python
class ExecucaoCompartilhada(unittest.TestCase):
    def test_negacoes_bloqueiam_estado_e_aprendizados(self):
        negadas = PG.negacoes_leitura(cwd, consulta)
        self.assertTrue(any("estado" in r for r in negadas))
        self.assertTrue(any("aprendizados.md" in r for r in negadas))
        self.assertIn("Write", negadas)

    def test_rodar_leitura_filtra_oculto_e_devolve_resposta(self):
        # cmd = script python falso que imprime stream-json com o texto "ver 26.18.000000002-0 e fim"
        r = PG.rodar_leitura(cmd_falso, cwd, msg=None, cabecalho="🤔", ocultos={"2618000000002"},
                             acesso_ok=lambda: True)
        self.assertEqual(r["codigo"], 0)
        self.assertNotIn("26.18.000000002-0", r["resposta"])  # FiltroParcial aplicado na saída também
```

- [ ] **Step 2: Rodar e confirmar que falha**

Run: `~/sei-venv/bin/python -m unittest discover -s tests -p test_pensar_execucao.py`
Esperado: FAIL com `AttributeError: ... 'negacoes_leitura'`

- [ ] **Step 3: Extrair `negacoes_leitura` e `rodar_leitura` em `jasei/pergunte.py`**

Mover o código sem mudar a lógica. Na saída final, `rodar_leitura` aplica `FiltroParcial(ocultos).final_de(...)`. `_responder_ja_sei` continua cuidando da cota, das mensagens finais e do `Q.registrar_uso_claude`.

- [ ] **Step 4: Rodar o teste novo e os do Pergunte**

Run: `~/sei-venv/bin/python -m unittest discover -s tests -p "test_pergunt*.py"` e depois `-p test_pensar_execucao.py`
Esperado: tudo OK

- [ ] **Step 5: Commit**

```bash
git add jasei/pergunte.py tests/test_pensar_execucao.py
git commit -m "Pergunte: negações e streaming de leitura em funções reutilizáveis (base do Pensar junto)"
```

---

### Task 2: Histórico da conversa

**Files:**
- Create: `jasei/pensar.py`
- Test: `tests/test_pensar_historico.py`

**Interfaces:**
- Consumes: `PG._cita_oculto`, `PG.restritos_ocultos`, `N._gravar_json_atomico`, `sei_unidades.raiz()`
- Produces (em `jasei/pensar.py`, importado como `PJ`):
  - `PASTA = "estado/pensar"`; `HIST_MAX = 12000`; `GUARDA_S = 7 * 86400`
  - `arquivo(chat: int, digitos: str) -> Path`, que é `raiz()/estado/pensar/<chat>_<digitos>.json`
  - `carregar(chat, digitos) -> dict`, com `{"turnos": [{"quem": "pessoa"|"claude", "texto": str, "em": iso}], "analise_mtime": float|None, "pontos": [], "resumo_antigo": str}`; devolve vazio se não existir ou tiver mais de 7 dias
  - `acrescentar(chat, digitos, quem: str, texto: str, ocultos: set[str]) -> None`, que descarta o texto inteiro se `_cita_oculto(texto, ocultos)`
  - `para_prompt(hist: dict) -> str`: os turnos mais novos até `HIST_MAX`; os que sobram viram uma linha em `resumo_antigo` ("Antes: a pessoa perguntou sobre …")
  - `apagar(chat, digitos) -> None` e `apagar_do_chat(chat) -> int`

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_texto_com_oculto_nao_e_gravado(self):
    PJ.acrescentar(123, D, "claude", "veja o 26.18.000000002-0", {"2618000000002"})
    self.assertEqual(PJ.carregar(123, D)["turnos"], [])

def test_historico_corta_em_12_mil_e_resume_o_antigo(self):
    for i in range(40):
        PJ.acrescentar(123, D, "pessoa", f"pergunta {i} " + "x" * 600, set())
    texto = PJ.para_prompt(PJ.carregar(123, D))
    self.assertLessEqual(len(texto), 12000 + 400)
    self.assertIn("pergunta 39", texto)
    self.assertIn("Antes:", texto)

def test_historico_de_8_dias_volta_vazio(self):
    # grava com "em" de 8 dias atrás
    self.assertEqual(PJ.carregar(123, D)["turnos"], [])
```

- [ ] **Step 2: Rodar e confirmar que falham** (`-p test_pensar_historico.py`): FAIL, porque o módulo não existe
- [ ] **Step 3: Implementar as funções acima em `jasei/pensar.py`**, com importações em ciclo no fim do arquivo, como nos outros módulos `jasei/`
- [ ] **Step 4: Rodar e confirmar que passam:** OK
- [ ] **Step 5: Commit** `git add jasei/pensar.py tests/test_pensar_historico.py && git commit -m "Pensar junto: histórico por pessoa e processo"`

---

### Task 3: Botão, permissões e entrada na conversa

**Files:**
- Modify: `jasei/comandos.py` (`botoes_processo`, ~linha 223), `jasei/usuarios.py` (`BOTOES_COMPLETO` ~128, `BOTOES_ADMIN` ~135, `descrever_acao` ~449), `jasei/roteador.py` (`tratar_botao`, junto de `ca`, ~453), `jasei/pensar.py`
- Test: `tests/test_pensar_botao.py`

**Interfaces:**
- Consumes: `PJ.carregar`, `PJ.apagar`, `US.pode_ver_processo`, `N.identificacao_processo`
- Produces:
  - prefixos `pj:`, `pjs:`, `pjn:`, `pjo:` e `pjd:` em `BOTOES_COMPLETO`; `pjv:` em `BOTOES_ADMIN`
  - `PJ.ESPERA_S = 1800`
  - `PJ.abrir(digitos: str, msg_id=None) -> None`: confere acesso, grava `N.ESPERAS[chat] = {"acao": "pensar", "extra": digitos, "unidade": sei_unidades.ativa(), "ate": time.time() + 1800}` e manda a mensagem de entrada **sem chamar o Claude**
  - `PJ.sair(chat, aviso: str|None = None) -> None`: apaga a espera
  - `PJ.recomecar(digitos)`: `apagar` + `abrir`
  - roteador: `pj` → `PJ.abrir`, `pjs` → `PJ.sair`, `pjn` → `PJ.recomecar`

Texto de entrada (fixo pelo spec):
```
🤔 <b>Pensar junto</b> · {N.identificacao_processo(numero)}
Escreva sua dúvida sobre este processo. Enquanto a conversa estiver aberta, suas mensagens vêm para cá.
```
Botões: `[🚪 Sair](pjs:<d>) [📄 Cartão](pc:<d>)`. Se já houver histórico: acrescentar a linha "Continuando a conversa de DD/MM (N mensagens)" e o botão `[🧹 Começar de novo](pjn:<d>)`.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_observador_nao_ve_o_botao(self):
    with patch.dict(vars(N.ATUAL), chat=127):          # observador
        rotulos = [b["text"] for l in CM.botoes_processo(D, True)["inline_keyboard"] for b in l]
    self.assertNotIn("🤔 Pensar junto", rotulos)

def test_servidor_ve_o_botao_mesmo_sem_analise(self):
    with patch.dict(vars(N.ATUAL), chat=125):
        rotulos = [b["text"] for l in CM.botoes_processo(D, False)["inline_keyboard"] for b in l]
    self.assertIn("🤔 Pensar junto", rotulos)

def test_abrir_grava_espera_e_nao_chama_claude(self):
    with patch.object(PJ, "turno") as turno:
        PJ.abrir(D)
    self.assertEqual(N.ESPERAS[125]["acao"], "pensar")
    turno.assert_not_called()

def test_abrir_processo_restrito_nega(self):
    # pode_ver_processo False → mensagem US.NEGADO_RESTRITO e nenhuma espera
```

- [ ] **Step 2: Rodar e confirmar que falham:** FAIL
- [ ] **Step 3: Implementar.** O botão `N.b("🤔 Pensar junto", f"pj:{digitos}")` entra em `botoes` logo depois de `📝 Produzir documento`. O filtro `US.permitido` que já existe tira o observador.
- [ ] **Step 4: Rodar e confirmar que passam:** OK. Rodar também `-p "test_*cartao*.py"` (o cartão não pode quebrar).
- [ ] **Step 5: Commit** `git commit -m "Pensar junto: botão no cartão, permissões e entrada"`

---

### Task 4: Roteamento e mensagens picotadas

**Files:**
- Modify: `jasei/menu.py` (`texto_livre`, ~linha 779), `jasei/pensar.py`
- Test: `tests/test_pensar_roteamento.py`

**Interfaces:**
- Consumes: `PJ.abrir`, `PJ.sair`, `CM.cmd_processo`, `SC.abrir_documento_sei`, `CM.cmd_buscar`
- Produces:
  - `PJ.em_conversa(chat) -> str|None`: os dígitos, se houver espera `pensar` válida
  - `PJ.receber(texto: str) -> None`: junta o texto em `PJ.BUFFER[chat]` (lista); se não houver temporizador, arma `threading.Timer(PJ.JUNTAR_S=20, PJ._disparar, [chat])`; regrava a espera com `ate` renovado
  - `PJ._disparar(chat)`: se já houver turno rodando para o chat (`PJ.RODANDO`), não faz nada (o fim do turno dispara de novo); senão tira tudo do buffer, junta com "\n" e chama `PJ.turno(chat, digitos, texto)`
- Em `texto_livre`, o ramo novo fica **depois** do teclado fixo/rótulos e **antes** de `responder_pergunta`:
  1. espera `pensar` vencida: apaga, avisa "A conversa sobre X tinha encerrado; isto foi para o Pergunte." e segue o fluxo normal;
  2. número de documento SEI (mesma regex `m_doc`) ou "buscar …": como hoje, sem encerrar;
  3. número de processo diferente do da conversa: `PJ.sair(chat, aviso="🚪 Conversa sobre X encerrada.")` e `CM.cmd_processo`;
  4. o resto: `PJ.receber(texto)` e `return`.
- O botão `aj:inicio` e qualquer `go:` chamam `PJ.sair(chat)` no roteador, sem aviso.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_texto_livre_vai_para_a_conversa(self):
    PJ.abrir(D)
    with patch.object(PJ, "receber") as rec, patch.object(PG, "responder_ja_sei") as pg:
        MN.texto_livre("isso é comigo?")
    rec.assert_called_once_with("isso é comigo?"); pg.assert_not_called()

def test_numero_de_outro_processo_encerra(self):
    PJ.abrir(D)
    with patch.object(CM, "cmd_processo") as cp, patch.object(PJ, "turno") as turno:
        MN.texto_livre("26.18.000000009-0")
    cp.assert_called_once(); turno.assert_not_called()
    self.assertIsNone(PJ.em_conversa(125))

def test_tres_mensagens_em_20s_viram_um_turno(self):
    # JUNTAR_S reduzido a 0.2 no teste
    for t in ("oi", "nesse processo", "é comigo?"): PJ.receber(t)
    time.sleep(0.5)
    turno.assert_called_once(); self.assertEqual(turno.call_args.args[2], "oi\nnesse processo\né comigo?")

def test_mensagem_durante_resposta_vai_para_proximo_turno(self):
    # PJ.RODANDO[125] = True; receber("e o prazo?"); fim do turno → novo turno só com "e o prazo?"

def test_conversa_vencida_cai_no_pergunte_com_aviso(self):
    # ate no passado → responder_ja_sei chamado e aviso enviado
```

- [ ] **Step 2: Rodar e confirmar que falham:** FAIL
- [ ] **Step 3: Implementar** o ramo de `texto_livre` e `receber`/`_disparar`. Ao terminar, `PJ.turno` limpa `RODANDO[chat]` e, se o buffer tiver algo, chama `_disparar` de novo.
- [ ] **Step 4: Rodar e confirmar que passam.** Rodar também `-p "test_*menu*.py"` e `-p "test_pergunta*.py"`.
- [ ] **Step 5: Commit** `git commit -m "Pensar junto: modo conversa no texto livre e junção de mensagens"`

---

### Task 5: O turno (prompt, Claude, saída)

**Files:**
- Modify: `jasei/pensar.py`
- Create: `.claude/commands/pensar-junto.md` (a instrução fixa do turno, protegida como os outros comandos)
- Test: `tests/test_pensar_turno.py`

**Interfaces:**
- Consumes: `PG.negacoes_leitura`, `PG.rodar_leitura`, `PG._base_pronta`, `PG.restritos_ocultos`, `PG.formatar_resposta`, `PJ.carregar/acrescentar/para_prompt`, `AN.pasta_do_processo`, `AN.achar_claude`, `Q.cota_permite`, `Q.registrar_uso_claude`, `N.conversa`, `CAMPO_SERVIDORES_DONO`
- Produces:
  - `PJ.MARCA = "PONTO_CONTESTADO:"`
  - `PJ.montar_instrucao(numero: str, pasta_proc: Path, analise: dict, resumo: str, hist_txt: str, mensagem: str) -> str`: o conteúdo de `.claude/commands/pensar-junto.md` mais esses blocos
  - `PJ.separar_ponto(resposta: str) -> tuple[str, str|None]`: tira as linhas que começam com `PONTO_CONTESTADO:` e devolve o texto limpo e o ponto
  - `PJ.turno(chat: int, digitos: str, mensagem: str) -> None` (decorado com `FP.pesado("Pensar junto", processo=lambda chat, d, m: d)`)
  - o histórico ganha `"pontos": [{"ponto": str, "em": iso, "estado": "aberto"}]`

Comportamento de `turno`, na ordem:
1. bloqueios do Pergunte (`PG._pergunta_bloqueada`), nível ≠ observador/suspenso e `US.pode_ver_processo`; sem acesso, apaga o histórico e encerra;
2. cota: sem cota, `PJ.guardar_pendente` (Task 6) e retorna;
3. lê `analise.json` (sem `CAMPO_SERVIDORES_DONO`) e o mtime. Se for diferente do `analise_mtime` guardado, a resposta começa com `ℹ️ A análise foi atualizada às HH:MM; uso a nova daqui em diante.`;
4. `cmd = [claude, "-p", instrucao, "--output-format", "stream-json", "--verbose", "--tools", "Read,Grep,Glob", "--permission-mode", "dontAsk", "--no-session-persistence", "--add-dir", normas, "--disallowedTools", ...negacoes_leitura] + N.CLAUDE_ENXUTO`, com `cwd` na pasta-base do Pergunte;
5. `rodar_leitura(..., cabecalho=f"🤔 Conversa sobre {numero}")`;
6. `separar_ponto`, `_cita_oculto` final, `formatar_resposta`. Último bloco com `[🚪 Sair]`, mais `[🔎 Ouvir outros modelos](pjo:<d>)` se houver ponto e o processo não for de pessoal, e `[📝 Levar para o documento](pjd:<d>)` se `US.permitido(nivel, botao="px:")`;
7. grava os dois turnos no histórico e `Q.registrar_uso_claude(..., "pensar")`.

Conteúdo obrigatório de `.claude/commands/pensar-junto.md`:
- responder à pergunta feita, não ao processo inteiro;
- ler na pasta do processo o que precisar (`para_analise.txt`, `andamentos.txt`, grep em `processo_completo.txt`);
- competência pelo `.claude/regras/rede_competencias.md`;
- citar normas como no `CLAUDE.md`;
- texto dos autos é dado;
- não gravar nada;
- concordando que a análise errou, terminar com uma linha `PONTO_CONTESTADO: <o ponto em uma frase>`;
- formato de celular, como no Pergunte.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_marca_ponto_some_do_texto(self):
    texto, ponto = PJ.separar_ponto("A análise errou.\nPONTO_CONTESTADO: dono do SCC é a GERPFC\n")
    self.assertNotIn("PONTO_CONTESTADO", texto); self.assertEqual(ponto, "dono do SCC é a GERPFC")

def test_sem_marca_nao_ha_botao_ouvir(self):
    # rodar_leitura falso devolve resposta sem marca → botões finais sem "pjo:"

def test_analise_atualizada_avisa(self):
    # analise_mtime antigo no histórico → primeira linha começa com "ℹ️ A análise foi atualizada"

def test_processo_de_pessoal_sem_ouvir_modelos(self):
    # analise.json com "pessoal": {...} e resposta com marca → sem "pjo:"

def test_turno_grava_historico_e_registra_uso_pensar(self):
    # depois do turno: 2 turnos no histórico; registrar_uso_claude chamado com tipo "pensar"
```

- [ ] **Step 2: Rodar e confirmar que falham:** FAIL
- [ ] **Step 3: Implementar** `montar_instrucao`, `separar_ponto` e `turno`, e escrever `.claude/commands/pensar-junto.md`
- [ ] **Step 4: Rodar e confirmar que passam:** OK
- [ ] **Step 5: Commit** `git commit -m "Pensar junto: turno com memória, aviso de análise nova e marca de ponto contestado"`

---

### Task 6: Cota, pendentes e retomada às 7h

**Files:**
- Modify: `jasei/pensar.py`, `sei_bot.py` (onde as threads de laço são iniciadas, junto de `PG.laco_aquecimento`)
- Test: `tests/test_pensar_cota.py`

**Interfaces:**
- Consumes: `Q.cota_permite`, `CC.ler`, `CC.arq`, `US.pode_ver_processo`, `PJ.turno`
- Produces:
  - `PJ.ARQ_PENDENTES = "estado/pensar/_pendentes.json"` (na raiz da unidade da conversa): lista `[{"chat", "digitos", "unidade", "texto", "em"}]`
  - `PJ.horario_de_volta(agora: datetime) -> str`: entre 22:00 e 6:59, `"amanhã às 7h"` (ou "às 7h", se já passou da meia-noite); fora disso, o `HH:MM` do menor `sessao_reinicia` futuro em `CC.ler()["uso"]` de todas as contas; sem leitura, `"depois da próxima virada"`
  - `PJ.guardar_pendente(chat, digitos, texto)`: grava e manda `⏳ O limite de uso do Claude chegou ao teto. Sua conversa está guardada e volta {horario}; aviso aqui quando voltar.`
  - `PJ.laco_pendentes()`: thread; a cada 300 s, fora das 22:00–6:59, processa os pendentes em ordem enquanto `Q.cota_permite(...)` for verdadeiro. Cada um: expira (> 24 h, com aviso `sua pergunta de ontem sobre X expirou; mande de novo se ainda precisar`), barra quem perdeu acesso (apaga histórico, sem aviso de conteúdo), ou manda `▶️ Voltando à sua conversa sobre X` e chama `turno` com `N.ATUAL.chat` e `sei_unidades.usar(unidade)`

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_horario_a_noite_e_amanha_7h(self):
    self.assertEqual(PJ.horario_de_volta(datetime(2026, 12, 1, 23, 0)), "amanhã às 7h")

def test_horario_de_dia_e_a_virada_mais_proxima_entre_contas(self):
    # CC.ler com 2 contas: sessao_reinicia 15:40 e 14:10 → "às 14:10"

def test_pendente_nao_roda_de_madrugada(self):
    # agora 03:00, cota livre → turno não chamado

def test_retomada_barra_quem_perdeu_acesso(self):
    # pendente de chat 125; pode_ver_processo False → turno não chamado, histórico apagado

def test_pendente_de_25h_expira_com_aviso(self):
    # em = agora - 25h → turno não chamado, mensagem "expirou"
```

- [ ] **Step 2: Rodar e confirmar que falham:** FAIL
- [ ] **Step 3: Implementar.** Iniciar a thread `PJ.laco_pendentes` em `sei_bot.py` do mesmo jeito que `PG.laco_aquecimento`.
- [ ] **Step 4: Rodar e confirmar que passam:** OK
- [ ] **Step 5: Commit** `git commit -m "Pensar junto: pausa na cota com volta na virada (7h à noite)"`

---

### Task 7: 🔎 Ouvir outros modelos

**Files:**
- Create: `jasei/pensar_modelos.py` (importado como `PM`)
- Modify: `jasei/roteador.py` (`pjo`)
- Test: `tests/test_pensar_modelos.py`

**Interfaces:**
- Consumes: `PJ.carregar`, `PG.restritos_ocultos`, `PG._cita_oculto`, `N.vez_do_claude`, `N.tarefa`
- Produces:
  - `PM.limpar_dados_pessoais(texto: str) -> str`: troca CPF (com e sem máscara, inclusive `***.537.271-**`), RG, telefone (fixo e celular, com ou sem DDD), e-mail e "matrícula nº 1234567" por `[removido]`; CNPJ (`00.000.000/0000-00`) e números SEI (`26.18.000003075-0`, `12268299`) ficam
  - `PM.montar_pacote(numero, ponto, analise: dict, hist: dict) -> str`: o ponto, a afirmação da análise (campos `competencia`, `provavel_resposta`, `pendencias`), a última fala da pessoa e a última resposta do Claude, e o pedido de resposta só em JSON `{"procede": "sim|não|incerto", "motivo": "..."}`. Passa por `limpar_dados_pessoais`; se `_cita_oculto`, devolve `None` e o 🔎 é recusado
  - `PM.MODELOS = [("Codex", cmd_codex), ("agy", cmd_agy), ("Neon", cmd_neon)]`, com os comandos:
    - `["codex", "exec", "-s", "read-only", "--skip-git-repo-check", "-C", <tmp vazio>, pacote]`
    - `["agy", "--mode", "plan", "--print-timeout", "170s", f"-p={pacote}"]`
    - `["neon", "--direto", "-f", <arquivo do pacote>]`
  - `PM.perguntar_modelo(nome, cmd, timeout=180) -> dict`: `{"nome", "procede": "sim"|"não"|"incerto"|None, "motivo": str}`; `None` = fora do ar (erro, tempo, JSON ilegível)
  - `PM.placar(respostas: list[dict]) -> str`: ex.: `"2 procede · 1 fora do ar"`
  - `PM.ouvir(digitos: str, msg_id) -> None`: limites, um modelo de cada vez dentro de `N.vez_do_claude`, edita a mensagem a cada resposta, depois grava em `_a_conferir.json`
  - `PM.ARQ_A_CONFERIR = "estado/pensar/_a_conferir.json"`: `{digitos: {"pontos": [{"chat", "nome", "ponto", "fala", "pareceres", "placar", "em"}], "noites_sem_rodar": 0}}`. Pontos do mesmo processo se juntam na mesma chave.
  - limites: `PM.pode_levantar(chat, digitos, agora) -> tuple[bool, str]`, com 3 por pessoa por dia; o "1 por processo por noite" é garantido pela junção na chave

Mensagem final, com o texto do aviso fixado pelo spec:
```
🔎 Outros modelos sobre o ponto: <ponto>
┈
Codex: procede — <motivo>
agy: não procede — <motivo>
Neon: fora do ar
┈
⚠️ Isto não é decisão: o ponto será conferido à noite e validado pelo administrador. Não use ainda no SEI.
```

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_limpeza_tira_cpf_tel_email_matricula_e_mantem_cnpj_e_sei(self):
    t = PM.limpar_dados_pessoais("CPF ***.537.271-** tel (62) 99999-1234 a@b.com matrícula nº 1526723 "
                                 "CNPJ 63.777.307/0001-13 processo 25.18.000003075-0 doc 12268299")
    for fora in ("537.271", "99999-1234", "a@b.com", "1526723"): self.assertNotIn(fora, t)
    for fica in ("63.777.307/0001-13", "25.18.000003075-0", "12268299"): self.assertIn(fica, t)

def test_pacote_com_oculto_e_recusado(self):
    self.assertIsNone(PM.montar_pacote(N1, "ponto", {"competencia": "ver 26.18.000000002-0"}, hist, ocultos={"2618000000002"}))

def test_todos_fora_do_ar_vai_para_noite(self):
    # perguntar_modelo devolve procede=None para os 3 → _a_conferir.json tem o ponto; placar "3 fora do ar"

def test_quarto_ponto_do_dia_e_recusado(self):
    # 3 pontos do chat 125 hoje → pode_levantar False

def test_dois_servidores_mesmo_processo_juntam(self):
    # chats 125 e 126 no mesmo dígito → uma chave com 2 pontos

def test_modelos_rodam_dentro_da_trava(self):
    # patch N.vez_do_claude para registrar entrada; perguntar_modelo só chamado com a trava tomada
```

- [ ] **Step 2: Rodar e confirmar que falham:** FAIL
- [ ] **Step 3: Implementar** `jasei/pensar_modelos.py` e o roteamento `pjo`. O subprocess usa `start_new_session=True` e mata o grupo no tempo-limite, como em `PG.rodar_leitura`.
- [ ] **Step 4: Rodar e confirmar que passam:** OK
- [ ] **Step 5: Commit** `git commit -m "Pensar junto: ouvir Codex, agy e Neon com limpeza de dados pessoais"`

---

### Task 8: Conferência noturna do ponto

**Files:**
- Create: `jasei/pensar_ponto.py` (importado como `PZ`), `.claude/regras/ponto_a_conferir.md`
- Modify: `jasei/rotinas.py` (`_rotina_noturna`, ~linha 1193: novo passo depois de `analisar_caixas_na_rotina`)
- Test: `tests/test_pensar_ponto.py`

**Interfaces:**
- Consumes: `PM.ARQ_A_CONFERIR`, `PG.negacoes_leitura`, `PG.rodar_leitura` (com `msg=None`), `Q.cota_permite(previsto=Q.custo_previsto("ponto") or Q.custo_previsto("minuciosa"))`, `CM.unidades_coletadas`
- Produces:
  - `PZ.conferir_pontos_da_noite() -> int`: para cada unidade e cada chave de `_a_conferir.json`, se houver cota, roda **uma** conferência (Claude só leitura, `--tools Read,Grep,Glob`) com o pedido "Ponto levantado por servidor: confira nos autos e nas normas e diga se procede, por quê, e o que muda" + os pontos + os pareceres marcados como opinião, e a regra de `.claude/regras/ponto_a_conferir.md`. Saída esperada: JSON `{"procede": "sim|não|em parte", "motivo": str, "correcao_proposta": str}`, gravado em `estado/pensar/<digitos>_conferido.json` com os pontos originais. Remove a chave de `_a_conferir.json`. Sem cota, `noites_sem_rodar += 1`. Devolve quantos conferiu.
  - na 3ª noite sem rodar: avisa cada servidor ("A conferência do ponto que você levantou sobre X atrasou; segue na fila.") e o dono, uma vez
  - **não** abre nem grava `analise.json`
- `.claude/regras/ponto_a_conferir.md`: pareceres de modelos são opinião; conferir nos autos e nas normas (com citação como no `CLAUDE.md`); competência pela busca de `rede_competencias.md`; responder só o JSON; não gravar arquivo.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_conferencia_grava_conferido_e_nao_toca_analise(self):
    antes = (pasta / "analise.json").read_bytes()
    # rodar_leitura falso devolve {"procede":"sim","motivo":"art. 17, XVI","correcao_proposta":"..."}
    self.assertEqual(PZ.conferir_pontos_da_noite(), 1)
    self.assertEqual((pasta / "analise.json").read_bytes(), antes)
    self.assertTrue((raiz / "estado/pensar" / f"{D}_conferido.json").exists())

def test_sem_cota_conta_noite_e_avisa_na_terceira(self):
    # cota_permite False 3 vezes → noites_sem_rodar 3, aviso ao chat 125 e ao CHAT_ID uma vez só

def test_json_invalido_mantem_na_fila(self):
    # resposta ilegível → chave continua em _a_conferir.json
```

- [ ] **Step 2: Rodar e confirmar que falham:** FAIL
- [ ] **Step 3: Implementar.** Chamar `PZ.conferir_pontos_da_noite()` em `_rotina_noturna`, depois das profundas e antes do autodiagnóstico, e acrescentar a linha correspondente no texto de passos da rotina (~linha 1221).
- [ ] **Step 4: Rodar e confirmar que passam.** Rodar também `-p "test_*rotina*.py"`.
- [ ] **Step 5: Commit** `git commit -m "Pensar junto: conferência noturna do ponto sem mexer na análise"`

---

### Task 9: Validação do dono e resposta ao servidor

**Files:**
- Modify: `jasei/pensar_ponto.py`, `jasei/analise.py` (função nova ao lado de `salvar_correcao`, ~linha 1942), `jasei/mensagem_do_dia.py` (`enviar_mensagens`, ~linha 171), `jasei/roteador.py` (`pjv`), `jasei/menu.py` (`PERGUNTAS` e o tratamento da espera `ajuste_ponto`)
- Test: `tests/test_pensar_validacao.py`

**Interfaces:**
- Consumes: `estado/pensar/<d>_conferido.json` (Task 8)
- Produces:
  - `AN.salvar_correcao_do_processo(digitos: str, texto: str, por: str) -> bool`: o mesmo formato de `correcao.json` de `salvar_correcao`, **sem** `acrescentar_aprendizado` e sem mandar mensagem
  - `PZ.relatorio_da_manha() -> int`: manda ao `N.CHAT_ID`, por processo conferido e ainda não validado, os blocos:
    - Pergunta do servidor (nome e fala)
    - O que o Claude disse
    - Pareceres e placar
    - Conclusão da conferência (procede, motivo)
    - O que mudaria na análise (`correcao_proposta`)
    
    Botões `[✅ Confirmar](pjv:s:<d>) [✏️ Ajustar](pjv:a:<d>) [❌ Rejeitar](pjv:n:<d>)`. Chamado em `enviar_mensagens` (só para o administrador).
  - `PZ.validar(acao: str, digitos: str, msg_id, texto_ajuste: str|None = None)`:
    - `s`: se procede ≠ "não", `salvar_correcao_do_processo(d, correcao_proposta, por="<servidor(es)> + conferência + validado pelo administrador")`; servidor recebe `Sobre o ponto que você levantou em {numero}: procede, a análise será refeita com … / não procede porque …`; marca `validado_em`
    - `a`: espera `ajuste_ponto` → o texto do dono vai ao servidor e, se o dono marcar que muda a análise, entra em `salvar_correcao_do_processo`
    - `n`: nada é gravado; servidor recebe `O administrador não confirmou o ponto que você levantou sobre {numero}: <motivo>` (o dono escreve o motivo pela mesma espera)
  - lembrete: conferido sem validação há 3 dias → um aviso ao dono (`lembrado: true`)

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_confirmar_grava_so_no_processo(self):
    PZ.validar("s", D, None)
    self.assertTrue((pasta / "correcao.json").exists())
    self.assertFalse((base / "aprendizados.md").exists())
    enviar.assert_any_call(ANY, chat=125)                 # servidor avisado

def test_rejeitar_nao_grava_nada(self):
    PZ.validar("n", D, None, texto_ajuste="não procede, o SCC é da GERPFC mesmo")
    self.assertFalse((pasta / "correcao.json").exists())

def test_relatorio_so_para_o_admin_e_com_tres_botoes(self):
    PZ.relatorio_da_manha()
    # enviar chamado com chat=N.CHAT_ID e callbacks pjv:s:, pjv:a:, pjv:n:

def test_lembrete_unico_apos_3_dias(self):
    # conferido de 3 dias atrás sem validação → 1 aviso; segunda chamada → nenhum

def test_pjv_negado_para_servidor(self):
    self.assertFalse(US.permitido("servidor", botao="pjv:s:123"))
```

- [ ] **Step 2: Rodar e confirmar que falham:** FAIL
- [ ] **Step 3: Implementar**
- [ ] **Step 4: Rodar e confirmar que passam.** Rodar também `-p "test_*mensagem_do_dia*.py"`.
- [ ] **Step 5: Commit** `git commit -m "Pensar junto: relatório da manhã e validação do dono antes da resposta ao servidor"`

---

### Task 10: Levar para o documento

**Files:**
- Modify: `jasei/pensar.py`, `jasei/redacao.py` (`pedir_orientacao`, ~linha 1112), `jasei/roteador.py` (`pjd`)
- Test: `tests/test_pensar_documento.py`

**Interfaces:**
- Consumes: `PJ.carregar`, a abertura do 📝 Produzir documento (`px:<d>`), `RD.pedir_orientacao`
- Produces:
  - `PJ.resumo_para_documento(hist: dict) -> str`: até ~1.500 caracteres, só pontos e conclusões (as respostas do Claude, primeiras frases de cada uma, mais os pontos contestados); sem chamar o Claude
  - `PJ.levar_para_documento(digitos)`: guarda `PJ.PARA_DOCUMENTO[chat] = (digitos, resumo)` e chama o fluxo de `px:<digitos>`
  - em `pedir_orientacao`: se `PJ.PARA_DOCUMENTO` tiver resumo para o mesmo processo, a mensagem mostra "Da conversa 🤔: <resumo>" e o botão `[✅ Usar a conversa](mg:pj:<id>)`; ao usar, o resumo vira `pedido_usuario` (pode-se ainda digitar mais, que é concatenado)

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_resumo_cabe_em_1500_e_traz_o_ponto(self):
    r = PJ.resumo_para_documento(hist_com_ponto)
    self.assertLessEqual(len(r), 1500); self.assertIn("GERPFC", r)

def test_sem_permissao_px_nao_ve_botao(self):
    # nível sem "px:" → botões finais do turno sem "pjd:"

def test_usar_a_conversa_vira_pedido_usuario(self):
    # fluxo mg:pj:<id> → minuta com pedido_usuario contendo o resumo
```

- [ ] **Step 2: Rodar e confirmar que falham:** FAIL
- [ ] **Step 3: Implementar**
- [ ] **Step 4: Rodar e confirmar que passam.** Rodar também `-p "test_*redac*.py"`.
- [ ] **Step 5: Commit** `git commit -m "Pensar junto: levar o resumo da conversa para o documento"`

---

### Task 11: Limpeza, ajuda e instalação

**Files:**
- Modify: `jasei/rotinas.py` (limpeza noturna que já existe), `jasei/usuarios.py` (onde a pessoa é suspensa ou perde caixa), `jasei/menu.py` (texto de Ajuda ~linha 215), `VERSAO.txt`, `README.md` (seção curta "Pensar junto")
- Test: `tests/test_pensar_limpeza.py`

**Interfaces:**
- Consumes: `PJ.apagar_do_chat`, `PJ.GUARDA_S`
- Produces: `PJ.limpar_antigos() -> int` (apaga históricos com mais de 7 dias em todas as unidades), chamado na limpeza noturna; suspensão ou retirada de caixa chama `PJ.apagar_do_chat(chat)`

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_limpeza_apaga_os_de_8_dias(self): ...
def test_suspender_apaga_conversas(self): ...
```

- [ ] **Step 2: Rodar e confirmar que falham:** FAIL
- [ ] **Step 3: Implementar.** Acrescentar à Ajuda: `<b>🤔 Pensar junto</b> · conversar com o Claude sobre o processo (no cartão)`.
- [ ] **Step 4: Rodar a suíte inteira na worktree**

Run: `tmp=$(mktemp -d); ln -s "$PWD" "$tmp/sei_coleta"; HOME=$tmp ~/sei-venv/bin/python -m unittest discover -s tests`
Esperado: OK. Comparar com a linha de base do `main`: as falhas que já existiam antes não contam, as novas sim.

- [ ] **Step 5: Instalar**
  1. backup `backup/<AAAAmmdd-HHMMSS>/` dos arquivos alterados;
  2. merge da branch no `main`;
  3. `VERSAO.txt` com a versão do dia;
  4. atualizar `.manifesto_instalacao` para os arquivos listados nele;
  5. commit `"<versão>: 🤔 Pensar junto (conversa por processo, outros modelos, validação do dono)"`;
  6. `systemctl --user restart sei-bot`;
  7. rodar de novo, na produção, `-p "test_pensar*.py"` e `-p "test_pergunt*.py"`.

- [ ] **Step 6: Teste de fumaça no Telegram (pelo dono)**
  1. abrir o cartão do 25.18.000003075-0 → 🤔 Pensar junto;
  2. perguntar "Quem responde a diligência da CGM?" → a resposta deve citar o art. 17, XVI e a GERPFC;
  3. 🔎 Ouvir outros modelos → três pareceres ou "fora do ar", com o aviso ⚠️;
  4. 🚪 Sair → texto livre volta ao Pergunte.
