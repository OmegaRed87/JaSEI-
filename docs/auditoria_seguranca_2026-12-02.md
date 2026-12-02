# Auditoria de segurança do Já SEI! (02/12/2026)

Foco: portal do empreendedor (público na internet, raiz do Funnel `https://raspberrypi.tail15eb19.ts.net/` → 127.0.0.1:8787).
Trabalho pesado: Codex (2 auditorias só leitura: portal; bot+painel), agy (revisão independente do sei_portal.py).
Revisão: Claude conferiu no código cada achado marcado ✔; os marcados ◌ são do agente, plausíveis, não reproduzidos.

## Portal do empreendedor

| # | Grav. | Achado | Conf. |
|---|---|---|---|
| P1 | **Crítica** | Qualquer anônimo faz o robô **abrir processo real no SEI** sozinho (gerest.py:81–125), com identidade só declarada (CPF/CNPJ conferido só pela quantidade de dígitos, sem dígito verificador; procuração opcional). Depois o robô manda **e-mail pela caixa oficial da unidade** (sei_correio) para o endereço declarado, com o nome do empreendimento digitado pelo remetente → spam/golpe com remetente da Prefeitura. Até 20 por dia. Sem anti-robô. | ✔ |
| P2 | Alta | Arquivos conferidos só pelos 5 primeiros bytes (sei_portal.py:57, 250). PDF com JavaScript, ZIP qualquer renomeado para .docx/.xlsx e .xls com macro vão para o SEI e são abertos depois por servidores e pela coleta do robô (MuPDF, OCR, LibreOffice). | ✔ |
| P3 | Alta | Negação de serviço: teto de 20/dia é **global** (quem esgota bloqueia os empreendedores de verdade); 40 vagas × 2 GB = 80 GB e o disco tem 58 GB livres (disco cheio derruba o robô inteiro); cada PUT grava até 32 MB em `/tmp` (é RAM, tmpfs) antes de conferir campo e tamanho; threads sem limite (conexões lentas); pedidos abandonados liberados só pelo mtime da pasta. | ✔ |
| P4 | Média | Nome do empreendimento entra sem escape no título do painel do Telegram (`N.Painel`, nucleo.py:846): dá para pôr link enganoso no chat do administrador. | ✔ |
| P5 | Média | `portal/` com pastas 775 e `pedido.json` 664 (dados pessoais, token). Risco local. | ✔ |
| P6 | Baixa | Sem CSP/X-Frame-Options/`Cache-Control: no-store`; 404×403 revela pedido existente; corpo aceito sem `Content-Type: application/json`; CORS libera toda a conta omegared87.github.io; IP pelo `X-Forwarded-For` depende do Funnel sobrescrever (não testado); logs de acesso desligados. | ✔/◌ |

Verificado e OK: travessia de caminho (nome em disco montado pelo servidor), token de 192 bits com `compare_digest`, escape no requerimento e no e-mail, nenhum shell, nada do portal vai para `claude -p`.

## Robô, painel e servidor

| # | Grav. | Achado | Conf. |
|---|---|---|---|
| B1 | **Alta** | **Dados de processos no GitHub.** O push diário (06:30) leva 36.645 arquivos de `unidades/{GERCON,GERAAM}/consulta/` (6.441 `processo_completo.txt`, `dados.json`, análises) e 809 de `unidades/*/indice_busca/`. O `.gitignore` em lista branca libera `/unidades/` e não exclui essas pastas. Último envio hoje 06:30. | ✔ |
| B2 | Alta | A análise (`claude -p`, Read/Grep/Write/Edit, acceptEdits) enxerga a raiz inteira, não só o processo; um documento malicioso pode induzir mistura de dados de outro processo ou gravação em arquivos de trabalho. O detector `RE_INJECAO` só avisa. | ◌ |
| B3 | Alta (cond.) | Profunda com `WebSearch` sem restrição: canal para texto do processo sair como termo de busca. | ◌ |
| B4 | Média | Cadastrado sem lotação lista a caixa padrão pelo botão `go:caixa` (exceção em usuarios.py:306). | ✔ parcial |
| B5 | Média | Código de login do Claude (etapa `claude_codigo`) pode ir para o journal e para a linha de comando de `sei_plano.py`. | ◌ |
| B6 | Média | Pedido anônimo de acesso ao painel consome a cota de outra matrícula e, quando o Telegram falha, revela se a matrícula existe. | ◌ |
| B7 | Média | Cockpit (porta 9090) e rpcbind (111) abertos em todas as interfaces da rede local (não pela internet). | ✔ |
| B8 | Baixa | `X-Forwarded-For` no painel sem validação; POSTs sem conferir `Origin`; link de entrada transferível por 5 min; `logs/painel_acessos.jsonl` 664. | ◌ |

Verificado e OK (Codex): cookie do painel Secure/HttpOnly/SameSite=Strict, sessão de 256 bits com hash, link de uso único com trava; sem XSS no painel; ações de admin no Telegram (`ua:`, `apv:`, `ccl:`, `pe:`) bloqueadas para comuns; nada de `shell=True` nem `--dangerously-skip-permissions`; `~/.config/sei_coleta` em 0700/0600.

## Correções propostas (ordem)

1. **B1 hoje:** excluir `unidades/*/consulta/` e `unidades/*/indice_busca/` no `.gitignore`, tirar do índice (`git rm --cached`, os arquivos locais ficam). Apagar do histórico do GitHub exige reescrever e forçar o push (decisão do dono).
2. **P1:** pedido do portal vai para uma fila com botão "✅ Abrir no SEI" para um servidor aprovar; dígito verificador de CPF/CNPJ; e-mail de confirmação só depois da aprovação.
3. **P3:** validar tudo antes de ler o corpo, gravar direto na pasta do pedido (não em `/tmp`), reservar espaço livre mínimo (ex.: 20 GB), teto por IP em vez de só global, limite de conexões.
4. **P2:** validar o arquivo inteiro na última parte (PyMuPDF abre o PDF e recusa `/JavaScript`/`/Launch`; DOCX/XLSX precisam ter a estrutura certa e sem `vbaProject.bin`; XLS só se necessário).
5. P4, P5, P6, B4–B8.
