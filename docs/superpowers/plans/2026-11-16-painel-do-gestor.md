# Painel do gestor do Já SEI! — plano de construção

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Página web em três camadas (prefeito → secretário → diretor), servida pelo Pi, com entrada por matrícula confirmada pelo Telegram e registro de todo acesso.

**Architecture:** Serviço próprio `sei_painel.py` (biblioteca padrão, no molde do `sei_portal.py`) escutando em `127.0.0.1:8789`. Três arquivos por responsabilidade: acesso (quem entra e o que pode ver), dados (números por camada, só leitura, com validade em memória) e serviço (rotas HTTP). Página única em `painel/` (HTML, CSS, JS simples). O robô ganha só os comandos do administrador.

**Tech Stack:** Python 3.13 da `~/sei-venv`, `http.server`, `unittest`; HTML/CSS/JS sem biblioteca; SVG desenhado na página.

**Spec:** `docs/superpowers/specs/2026-11-16-painel-do-gestor-design.md` (ler antes de qualquer tarefa).

## Global Constraints

- Sem dependência nova; nada é buscado em outros sites na hora do uso (fontes, bibliotecas, imagens: tudo do Pi).
- Somente leitura sobre `caixa/`, `estado/`, `logs/` e `unidades/`; o painel grava só em `~/.config/sei_coleta/painel/` e em `logs/painel_acessos.jsonl`.
- O que a pessoa não pode ver não sai do servidor (filtro na resposta, nunca só na tela).
- Valores fixos: código de 6 dígitos, válido 5 min, uso único, 5 tentativas; 3 pedidos de código por hora por matrícula e 10 por hora por endereço de origem; sessão de 8 h; convite de 7 dias; contas em memória por 5 min; no máximo 8 conexões ao mesmo tempo.
- Textos de tela e de Telegram por `docs/LINGUAGEM.md`; todo texto vindo de dado é escapado antes de ir para a página.
- Trabalhar numa worktree nova (`.worktrees/painel-gestor`); testar com HOME isolado (pasta temporária com atalho `sei_coleta` para a worktree e `~/.config/sei_coleta/telegram.json` falso `{"token": "0:teste", "chat_id": 1}`). Comando da suíte: `HOME=<isolado> /home/gustavo/sei-venv/bin/python -W ignore -m unittest discover -s tests`.
- Instalar na produção só por cópia com backup em `backup/<AAAAmmdd-HHMMSS>/` e `VERSAO.txt` novo (README). Não reiniciar o `sei-bot`, não tocar no Chrome da 9222 e não mudar o Tailscale Funnel sem a autorização do dono na hora.
- Código do robô fica em `jasei/` e chama outros módulos pelo apelido (`N.enviar`); testes substituem no módulo dono (`patch.object(sei_bot.N, "enviar")`).

## Review Focus

1. **Cadastro ilegível ou pessoa suspensa:** ninguém entra (nem com sessão já aberta); a tela diz para avisar o administrador. Teste na Tarefa 1.
2. **Telegram fora do ar ao pedir o código:** a tela diz que não conseguiu enviar e não consome uma das 3 tentativas da hora. Teste na Tarefa 2.
3. **Varredura em curso ou unidade sem coleta:** os números vêm da última leitura completa, com a data; unidade sem dado nenhum aparece como "sem leitura ainda", sem erro. Teste na Tarefa 4.
4. **Nome, especificação ou observação com `<`, `&` ou aspas:** aparece como texto, nunca como marcação. Teste na Tarefa 7.
5. **Sessão que vence no meio do uso:** a próxima chamada devolve 401 e a página volta à entrada, sem tela quebrada. Teste na Tarefa 6.

---

### Task 1: Quem pode ver o quê

**Files:**
- Create: `sei_painel_acesso.py`
- Test: `tests/test_painel_acesso.py`

**Interfaces:**
- Produces:
  - `PASTA: Path` = `~/.config/sei_coleta/painel`; `ARQ_USUARIOS: Path` = `~/.config/sei_coleta/usuarios.json`; `ARQ_ACESSOS: Path` = `BASE / "logs" / "painel_acessos.jsonl"`.
  - `permissoes(pessoa: dict) -> dict` com as chaves `camadas` (lista de 1, 2, 3), `unidades` (siglas da camada 3), `pessoas` (siglas em que vê desempenho por servidor), `linhas` (siglas visíveis na camada 2) e `admin` (bool).
  - `pessoa_da_matricula(matricula: str) -> dict | None` com `chat` (int), `nome`, `nivel`, `matricula`, `unidades`; `None` para desconhecida, suspensa ou cadastro ilegível.
  - `registrar_acesso(quem: str, acao: str, **campos) -> None`: uma linha JSON com `t`, `quem`, `acao` e os campos.

- [ ] **Step 1: Teste que falha** — `tests/test_painel_acesso.py`, classe `Permissoes`, com a tabela do desenho:

```python
CASOS = [
    ({"nivel": "admin", "unidades": ["GEREST", "GERCON", "DIRPPO", "GERAAM"]},
     {"camadas": [1, 2, 3], "unidades": TODAS, "pessoas": TODAS, "linhas": TODAS, "admin": True}),
    ({"convidado": "prefeito"}, {"camadas": [1], "unidades": [], "pessoas": [], "linhas": [], "admin": False}),
    ({"convidado": "secretario"}, {"camadas": [1, 2, 3], "unidades": TODAS, "pessoas": [], "linhas": TODAS, "admin": False}),
    ({"nivel": "diretor", "unidades": ["DIRPPO"]},
     {"camadas": [1, 2, 3], "unidades": ["DIRPPO"], "pessoas": ["DIRPPO"], "linhas": ["DIRPPO"], "admin": False}),
    ({"nivel": "gerente", "unidades": ["GEREST"]},
     {"camadas": [1, 2, 3], "unidades": ["GEREST"], "pessoas": ["GEREST"], "linhas": ["GEREST"], "admin": False}),
    ({"nivel": "servidor", "unidades": ["GEREST"]},
     {"camadas": [1, 3], "unidades": ["GEREST"], "pessoas": [], "linhas": [], "admin": False}),
    ({"nivel": "observador", "unidades": ["GERCON"]},
     {"camadas": [1, 3], "unidades": ["GERCON"], "pessoas": [], "linhas": [], "admin": False}),
]
```

  E a classe `Cadastro`: matrícula achada sem diferenciar maiúsculas e espaços; pessoa sem `matricula` não é achada; pessoa com `suspenso` devolve `None`; `usuarios.json` ilegível devolve `None` para todos; o administrador (chat do `telegram.json`) é achado pela matrícula dele e sai com `nivel == "admin"` e todas as unidades de `sei_unidades.perfis()`.
- [ ] **Step 2: Rodar e ver falhar** — `... -m unittest tests.test_painel_acesso -v` → erro de importação.
- [ ] **Step 3: Implementar** as três funções. A unidade da pessoa vem de `sei_unidades.unidades_de(usuario)`; os níveis antigos (`consulta`, `completo`, `colaborador`) valem como em `jasei/usuarios.py` (`NIVEIS_ANTIGOS`). `registrar_acesso` acrescenta ao arquivo com `flock`.
- [ ] **Step 4: Rodar e ver passar.**
- [ ] **Step 5: Commit** — `git commit -m "painel: quem pode ver o quê"`.

### Task 2: Código, link de autorização e sessão

**Files:**
- Modify: `sei_painel_acesso.py`
- Test: `tests/test_painel_entrada.py`

**Interfaces:**
- Consumes: `pessoa_da_matricula`, `permissoes`, `registrar_acesso`.
- Produces:
  - `pedir_codigo(matricula: str, ip: str, navegador: str, enviar, agora=None) -> dict` → `{"pedido": str, "situacao": "enviado" | "limite" | "falha_envio"}`. `enviar(chat: int, texto: str, link: str) -> bool` é passado por quem chama. Matrícula desconhecida devolve `"enviado"` com um `pedido` que nunca autoriza.
  - `conferir_codigo(pedido: str, codigo: str, agora=None) -> str | None` (token de sessão).
  - `pedido_do_link(token: str, agora=None) -> dict | None` → `{"quando", "ip", "navegador"}` para a página de confirmação.
  - `autorizar_link(token: str, agora=None) -> bool`.
  - `situacao_do_pedido(pedido: str, agora=None) -> dict` → `{"situacao": "aguardando" | "autorizado" | "vencido", "sessao": str | None}`; a sessão é entregue uma vez só.
  - `sessao(token: str, agora=None) -> dict | None` → `{"quem", "nome", "permissoes"}`; relê o cadastro a cada chamada.
  - `encerrar(token: str) -> None`.

- [ ] **Step 1: Testes que falham** (com `agora` injetado e `enviar` falso que guarda as mensagens):
  - código certo dentro de 5 min abre sessão; depois de 5 min, não; usado duas vezes, só a primeira vale;
  - 6ª tentativa de código errado invalida o pedido mesmo com o código certo;
  - depois de um código errado, a próxima tentativa do mesmo pedido só é aceita após 2 s, depois 4 s, 8 s (espera crescente); antes disso é recusada sem contar como tentativa;
  - 4º pedido na mesma hora para a mesma matrícula devolve `"limite"` e não chama `enviar`; 11º pedido do mesmo endereço, idem;
  - `enviar` que devolve `False` → `"falha_envio"`, e esse pedido não conta no limite da hora (Review Focus 2);
  - `pedido_do_link` devolve horário, endereço e navegador do pedido e **não** autoriza; só `autorizar_link` autoriza; depois dele, `situacao_do_pedido` devolve a sessão uma vez e `None` na segunda;
  - matrícula desconhecida: mesma forma de resposta, `enviar` não é chamado, nenhum código serve;
  - sessão vale 8 h; pessoa suspensa depois de entrar → `sessao()` devolve `None` (Review Focus 1);
  - código, link e sessão são gravados só como SHA-256 (o arquivo de estado não contém o valor em claro);
  - cada entrada, recusa e limite gera uma linha em `ARQ_ACESSOS`.
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar.** Estado em `PASTA / "pedidos.json"` e `PASTA / "sessoes.json"`, gravação atômica (arquivo temporário de nome único + `os.replace`) sob uma trava; valores gerados com `secrets`; comparação com `hmac.compare_digest`; itens vencidos são apagados a cada gravação.
- [ ] **Step 4: Rodar e ver passar.**
- [ ] **Step 5: Commit** — `painel: entrada por código e link`.

### Task 3: Convidados

**Files:**
- Modify: `sei_painel_acesso.py`
- Test: `tests/test_painel_convites.py`

**Interfaces:**
- Produces:
  - `criar_convite(nome: str, papel: str, dias: int = 7, agora=None) -> dict` → `{"id", "token"}`; `papel` em `("prefeito", "secretario")`, senão `ValueError`.
  - `entrar_por_convite(token: str, ip: str, navegador: str, avisar, agora=None) -> str | None` (token de sessão); `avisar(texto: str) -> None` fala com o administrador.
  - `convites(agora=None) -> list[dict]` (`id`, `nome`, `papel`, `vence`, `usado_em`, `revogado`); `revogar_convite(ident: str) -> bool`.

- [ ] **Step 1: Testes que falham:** primeiro uso abre sessão com `permissoes({"convidado": papel})` e chama `avisar` uma vez; segundo uso com outro navegador é recusado e chama `avisar`; o mesmo navegador (mesma sessão ainda válida) continua entrando; vencido ou revogado não entra, e revogar derruba a sessão aberta; o token fica gravado só como SHA-256.
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar** em `PASTA / "convites.json"`. "Preso ao primeiro navegador": o convite guarda o resumo da sessão que criou; nova entrada só vale se o pedido trouxer essa sessão.
- [ ] **Step 4: Rodar e ver passar.**
- [ ] **Step 5: Commit** — `painel: convidados`.

### Task 4: Números de uma unidade (camada 3)

**Files:**
- Create: `sei_painel_dados.py`
- Test: `tests/test_painel_dados.py`

**Interfaces:**
- Produces: `unidade(sigla: str, pessoas: bool, agora=None) -> dict` com `sigla`, `lido_em`, `dias_de_dados`, `caixa` (total), `grupos` (lista de `{rotulo, quantidade}`), `prioritarios` e `atrasados` (listas de `{processo, especificacao, dias_na_unidade, prazo, etapa, responsavel}`), `gargalos` (`{etapa, quantidade, dias_medios}`), `serie` (`[[dia, na_caixa]]`), `afastamentos` (`{nome, de, ate}`) e, só com `pessoas=True`, `por_servidor` (`{nome, saidas, em_carga}`). Sem leitura: `{"sigla": ..., "sem_leitura": True}`.

- [ ] **Step 1: Testes que falham**, com uma pasta de exemplo de 6 processos montada no `setUp` (um de prioridade alta, um com prazo vencido, um atribuído, um em etapa interna):
  - os totais e os grupos são iguais aos que `sei_resumo.painel()` e `sei_resumo.gargalos()` dão para a mesma pasta sob `sei_unidades.usar(sigla)` (comparar os números, não o texto);
  - com `pessoas=False` o resultado não tem `por_servidor` e os itens de `prioritarios` e `atrasados` saem sem `responsavel`;
  - `afastamentos` traz só nome e período (nenhum outro campo de `sei_afastamentos.registros`);
  - unidade sem nenhuma pasta de coleta → `sem_leitura`; dia mais novo sem `_indice.tsv` (varredura em curso) → usa o dia anterior e `lido_em` é o desse dia (Review Focus 3).
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar** chamando, dentro de `sei_unidades.usar(sigla)`: `sei_resumo.processos_na_caixa`, `filtrar_caixa`, `PAINEL_GRUPOS`, `prazo_urgente`, `ETAPAS`, `carga_por_responsavel`; `sei_relatorio.serie_da_caixa`; `sei_relatorio_periodo.dados` para as saídas por servidor do mês corrente; `sei_afastamentos.registros`. Onde `sei_resumo` só devolve texto (tempo médio por etapa em `gargalos`), separar a conta numa função de `sei_resumo.py` e fazer `gargalos()` usá-la, sem mudar o texto que ele devolve.
- [ ] **Step 4: Rodar a suíte inteira** (a mudança em `sei_resumo.py` não pode alterar nenhum teste existente).
- [ ] **Step 5: Commit** — `painel: números da unidade`.

### Task 5: Unidades lado a lado, números gerais e validade em memória

**Files:**
- Modify: `sei_painel_dados.py`
- Test: `tests/test_painel_dados.py`

**Interfaces:**
- Consumes: `unidade(sigla, pessoas=False)`.
- Produces:
  - `comparativo(siglas: list[str], agora=None) -> dict` → `{"unidades": [{sigla, nome, caixa, prioridade_alta, prazo_vencido, entradas_semana, saidas_semana, dias_medianos_na_unidade, parados: {"até 30": n, "31 a 90": n, "mais de 90": n}, dias_de_dados}], "aviso": str}`, na ordem de `sei_unidades.perfis()`, sem ordenar por resultado.
  - `geral(agora=None) -> dict` → `unidades`, `processos_acompanhados`, `prioridade_alta`, `documentos_lidos`, `analises_feitas`, `minutas_preparadas`, `entradas_mes`, `saidas_mes`, `dias_medianos_na_unidade`, `desde` (`{sigla: primeiro dia}`).
  - `em_cache(chave: str, funcao, validade: int = 300, agora=None)`.

- [ ] **Step 1: Testes que falham:** `comparativo` não contém nome de pessoa nem número de processo (varrer o JSON em busca dos nomes e números da pasta de exemplo); mantém a ordem dos perfis; unidade sem leitura entra com `sem_leitura`; `geral` soma as unidades e não contém nomes nem números de processo; `em_cache` chama a função uma vez dentro de 300 s e de novo depois; exceção na função não fica guardada. A chave do que é guardado inclui a data de alteração do `_indice.tsv` mais novo da unidade: quando uma varredura termina, a conta é refeita mesmo antes dos 300 s (teste: tocar no arquivo e ver a função ser chamada de novo).
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar.** `documentos_lidos` vem da coluna "Lidos" do `_indice.tsv` do último dia completo de cada unidade; `analises_feitas` e `minutas_preparadas` são contagens de arquivos (`analise.json` no último dia, arquivos de `minutas/`), feitas uma vez por validade.
- [ ] **Step 4: Rodar e ver passar.**
- [ ] **Step 5: Commit** — `painel: comparativo e números gerais`.

### Task 6: Serviço HTTP

**Files:**
- Create: `sei_painel.py`
- Test: `tests/test_painel_servico.py`

**Interfaces:**
- Consumes: tudo das Tarefas 1 a 5.
- Produces: `PORTA = 8789`, `class Atendente(BaseHTTPRequestHandler)`, `servir(porta: int = PORTA, endereco: str = "127.0.0.1")`, `enviar_telegram(chat: int, texto: str, link: str) -> bool`, e as rotas (todas sob `/painel`):

| Rota | Método | Resposta |
|---|---|---|
| `/painel/` e arquivos de `painel/` | GET | página e estáticos (lista fixa de nomes) |
| `/painel/api/pedir` | POST `{matricula}` | `{pedido, situacao}` |
| `/painel/api/codigo` | POST `{pedido, codigo}` | 200 e cookie, ou 401 |
| `/painel/api/espera?pedido=` | GET | `{situacao}`; ao autorizar, grava o cookie |
| `/painel/autorizar?t=` | GET | página de confirmação (não autoriza) |
| `/painel/autorizar` | POST `t` | autoriza e mostra "pode voltar ao outro aparelho" |
| `/painel/convite?t=` | GET | entra como convidado ou recusa |
| `/painel/api/eu` | GET | `{nome, permissoes}` |
| `/painel/api/geral` | GET | `geral()` |
| `/painel/api/comparativo` | GET | `comparativo(permissoes["linhas"])` |
| `/painel/api/unidade?sigla=` | GET | `unidade(sigla, sigla in permissoes["pessoas"])` |
| `/painel/api/sair` | POST | encerra a sessão |

- [ ] **Step 1: Testes que falham**, subindo o servidor numa porta livre com `Atendente` e os módulos de dados substituídos por falsos:
  - sem sessão, toda rota `/painel/api/*` de dados devolve 401; com sessão vencida, 401 (Review Focus 5);
  - diretor da DIRPPO pedindo `unidade?sigla=GEREST` recebe 403 e a função de dados não é chamada; pedindo a própria, recebe com `pessoas=True`; servidor recebe com `pessoas=False`;
  - convidado "prefeito" recebe 403 em `comparativo` e em `unidade`;
  - `sigla` fora de `sei_unidades.perfis()` → 404; caminho com `..` ou arquivo fora da lista fixa → 404;
  - o cookie sai com `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/painel`;
  - toda resposta traz `X-Robots-Tag: noindex`, `X-Frame-Options: DENY`, `Cache-Control: no-store`, `Referrer-Policy: no-referrer` e uma `Content-Security-Policy` que só permite a própria origem;
  - `GET /painel/autorizar?t=` não autoriza (o pedido continua "aguardando"); o `POST` autoriza;
  - corpo maior que 4 KiB em qualquer POST → 413; a 9ª conexão simultânea espera ou recebe 503;
  - cada rota de dados grava uma linha de acesso com quem, camada e unidade.
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar.** Endereço de origem: o cabeçalho que o Tailscale Funnel repassa (conferir qual no `sei_portal.py`, que já faz isso para o limite por endereço), senão o do soquete. `enviar_telegram` usa o token de `~/.config/sei_coleta/telegram.json`, `sendMessage` com `disable_web_page_preview` e o texto: "🔐 Pedido de acesso ao Painel do Já SEI!, às HH:MM. Código: 123456 (vale 5 minutos). Ou toque no link para autorizar: <link>. Se não foi você, ignore esta mensagem." Dados passam por `em_cache`.
- [ ] **Step 4: Rodar e ver passar; rodar a suíte inteira.**
- [ ] **Step 5: Commit** — `painel: serviço`.

### Task 7: A página

**Files:**
- Create: `painel/index.html`, `painel/painel.css`, `painel/painel.js`, `painel/marca_prefeitura.png` (cópia de `modelos/marca_prefeitura.png`)
- Test: `tests/test_painel_pagina.py`

**Interfaces:**
- Consumes: as rotas da Tarefa 6.

- [ ] **Step 1: Levantar o modelo visual.** Abrir https://www.goiania.go.gov.br/ uma vez, anotar cores, tipografia, cabeçalho e estilo dos blocos, e registrar num comentário no topo do `painel.css`. Nada é carregado de lá na hora do uso: usar fontes do sistema na mesma família visual. Somar o verde `#006B3F` e o amarelo `#FFDD00` dos relatórios e a marca da Prefeitura.
- [ ] **Step 2: Esboço para o dono.** Montar as três camadas com dados de exemplo e mostrar ao dono (captura de tela ou página local) antes de ligar aos dados reais. Ajustar com o que ele disser.
- [ ] **Step 3: Testes que falham** (leitura dos arquivos, sem navegador): nenhum endereço externo em `index.html`, `painel.css` e `painel.js` (procurar `http://`, `https://` e `//` fora de comentários); `painel.js` não usa `innerHTML` com dado do servidor (todo texto entra por `textContent` ou por uma função `esc()` única, e o teste confere que cada uso de `innerHTML` passa por `esc(`) (Review Focus 4); a página tem `<meta name="robots" content="noindex">` e `lang="pt-BR"`.
- [ ] **Step 4: Implementar.** Tela de entrada (matrícula → espera com o código → entra sozinha quando o link é autorizado); três camadas numa página, com navegação "descer um nível" e só as camadas de `permissoes.camadas`; seletor de unidade na camada 3 com `permissoes.unidades`; gráficos em SVG (série da caixa, barras por etapa, barras lado a lado); cada número com a origem e a data ao tocar; aviso do período de dados de cada unidade; resposta 401 em qualquer chamada volta à entrada; funciona em celular e em projetor; contraste e navegação por teclado.
- [ ] **Step 5: Conferir à mão** com o serviço local (`http://127.0.0.1:8789/painel/`) e uma sessão de cada nível criada pelos testes; rodar a suíte.
- [ ] **Step 6: Commit** — `painel: página`.

### Task 8: Comandos do administrador no robô

**Files:**
- Modify: `jasei/usuarios.py` (funções), `jasei/roteador.py` (comando `/painel` e botões `pn:`), `jasei/menu.py` (item no menu Administração)
- Test: `tests/test_painel_bot.py`

**Interfaces:**
- Consumes: `criar_convite`, `convites`, `revogar_convite`, `ARQ_ACESSOS` de `sei_painel_acesso`.
- Produces: `cmd_painel()` (tela com o endereço, convites ativos e últimos 10 acessos), `tratar_botao_painel(resto: str, msg_id)` com `pn:novo:prefeito`, `pn:novo:secretario`, `pn:rev:<id>`, `pn:acessos`.

- [ ] **Step 1: Testes que falham** (com `sei_bot.N.enviar` e `sei_bot.N.api` substituídos): `/painel` de quem não é administrador é recusado; `pn:novo:prefeito` pergunta o nome, cria o convite e responde com o link completo e a validade; `pn:rev:<id>` revoga; `pn:` está em `BOTOES_ADMIN`; um botão `pn:` forjado por observador é recusado.
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar.** O endereço externo vem de uma constante `PAINEL_ENDERECO` em `jasei/nucleo.py` (vazia = "o painel ainda não foi publicado"). A pergunta do nome usa `N.ESPERAS` como as outras perguntas do robô.
- [ ] **Step 4: Rodar e ver passar; rodar a suíte inteira.**
- [ ] **Step 5: Commit** — `painel: comandos do administrador`.

### Task 9: Baixar apresentação

**Files:**
- Modify: `sei_painel.py` (rota `GET /painel/api/apresentacao`, só `admin`), `painel/painel.js` (botão)
- Test: `tests/test_painel_servico.py`

- [ ] **Step 1: Testes que falham:** quem não é administrador recebe 403; o arquivo devolvido é um HTML único (sem referência a outro arquivo), traz a data e a hora da geração em texto visível e não contém nenhum nome nem número de processo da pasta de exemplo.
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar** montando `index.html` + `painel.css` + a camada 1 com `geral()` embutido, com `Content-Disposition: attachment`.
- [ ] **Step 4: Rodar e ver passar.**
- [ ] **Step 5: Commit** — `painel: apresentação para abrir sem internet`.

### Task 10: Instalar

**Files:**
- Create: `sei-painel.service` (molde do `sei-portal.service`, com `Nice=10`, `MemoryMax=300M`, `ExecStart=%h/sei-venv/bin/python %h/sei_coleta/sei_painel.py servir`)
- Modify: `.gitignore` (`!/painel/`), `jasei/analise.py` (`"painel/**"` nos protegidos de `_regras_bloqueio`), `README.md` (módulos, serviço, como dar acesso, onde fica o registro), `tests/test_rev_bot_correcoes.py` (regra `Edit(//…/painel/**)` no teste das regras)

- [ ] **Step 1:** Teste da regra de proteção falhando, depois a regra; suíte inteira com a saída real guardada.
- [ ] **Step 2:** Mostrar ao dono a suíte e a lista de arquivos; instalar por cópia com backup e `VERSAO.txt` novo; `systemctl --user enable --now sei-painel`; conferir `http://127.0.0.1:8789/painel/` no próprio Pi e o journal do serviço. Reiniciar o `sei-bot` (para os comandos da Tarefa 8) **só com a autorização do dono**.
- [ ] **Step 3: Publicar, só com a confirmação do dono na hora:** `tailscale funnel --bg --set-path /painel http://127.0.0.1:8789` (conferir antes, com `tailscale funnel status`, que o caminho `/` do portal continua igual); preencher `PAINEL_ENDERECO`; entrar de fora com a matrícula do dono e conferir a linha em `logs/painel_acessos.jsonl`.
- [ ] **Step 4:** Relatório em português simples: o que entrou, saída da suíte, versão, o que não foi conferido.
