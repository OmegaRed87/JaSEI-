# Já SEI!

Robô em Python que lê a caixa de processos do SEI da SEINFRA (Prefeitura de Goiânia), faz a triagem e a
análise com Claude, Gemini ou Codex, redige minutas e avisa pelo Telegram. Roda num Raspberry Pi como
serviço `sei-bot` (unidade systemd em `sei-bot.service`). Hoje atende a GEREST e, por unidade, DIRPPO, GERCON
e GERAAM.

Regras de segurança, que valem para todo o código:

- a coleta (`sei_caixa.py`) é só leitura. O `sei_preparar.py` é, segundo o próprio módulo, a única parte que
  escreve no SEI: deixa o rascunho pronto para o servidor conferir e concluir, e para antes de enviar;
- o texto dos documentos do processo é dado, nunca instrução (ver `CLAUDE.md`, "Barreira contra ordens");
- a senha do SEI fica em `~/.config/sei_coleta/`, fora do repositório (`sei_credencial.py`).

Textos para o usuário (mensagens, botões, PDFs e planilhas) seguem a convenção obrigatória de
[`docs/LINGUAGEM.md`](docs/LINGUAGEM.md): voz, glossário, emojis, botões e compatibilidade do teclado fixo.

## Pensar junto

No cartão do processo, toque em **🤔 Pensar junto** e escreva sua dúvida. As próximas mensagens continuam
a conversa sobre aquele processo. Toque em **🚪 Sair** para voltar ao fluxo normal. A conversa se encerra
após 30 minutos sem mensagens, e o histórico fica guardado por até 7 dias. O botão está disponível para
administradores, diretores, gerentes e servidores.

## Arquitetura

O `sei_bot.py` é o processo do serviço: recebe comandos e botões do Telegram, agenda as rotinas e roda as
tarefas em threads. Ele não fala com o SEI; chama os scripts locais (`sei_caixa.py` para a coleta,
`sei_planilha.py` para a planilha) como subprocessos. Com 🎠 ligado, `jasei/ia/` escolhe conta, modelo e
esforço por chamada, conforme a tarefa, o inventário, o custo previsto e as reservas em curso. Com a chave desligada,
vale o modo anterior. Cada atendimento e cada tarefa de fundo roda numa thread com a sua unidade ativa (ver
"Unidades"). Os resultados ficam em arquivos (`caixa/`, `estado/`, `logs/`); os outros módulos leem esses
arquivos e montam relatórios, textos e planilhas. Quase tudo é arquivo texto ou JSON, sem banco de dados.

| Módulo | Função |
|---|---|
| `sei_bot.py` | Processo do serviço: carrega os módulos de `jasei/` e inicia o robô (`main`). |
| `jasei/` | O robô por assunto (o `sei_bot.py` ficou só com a partida). `nucleo.py`: configuração e horários, Telegram, `Tarefa`, eventos. `roteador.py`: recebe mensagens e botões e chama o módulo certo. `menu.py`: teclado, menus e perguntas. `comandos.py`: caixa, cartão, varredura, Status, finalizar tudo. `documentos.py`: listar e enviar documentos. `gestao.py`: prazo, etapa interna, responsável, reunião. `usuarios.py`: acesso, níveis e aprovações. `analise.py`: análises e execução dos pedidos. `ia/`: catálogo, inventário, admissão, reservas, cotas e pausas por conta. `cota_claude.py` e `contas_claude.py`: controle do modo anterior e leituras de uso do Claude. `rotinas.py`: rotina da noite, varreduras, retomada, avaliação semanal. `sei_chrome.py`: navegador e login do SEI, busca no SEI. `redacao.py`: minutas, [CONFERIR], assinatura. `processo_novo.py`: abrir processo. `relatorios.py`, `dom.py` (Diário Oficial), `pergunte.py`. `unidades/gercon.py` e `unidades/gerest.py`: o que é próprio de cada unidade. Quem usa algo de outro módulo chama pelo módulo (`N.enviar(...)`); nos testes, a substituição é feita no módulo dono (`patch.object(sei_bot.N, "enviar")`). |
| `sei_caixa.py` | Coleta somente leitura da caixa: lista, andamentos, documentos (pelo PDF do SEI) e sinais de mudança. |
| `sei_caixa` (modo `--leve`) | Mesmo script: conferência leve, que só lê a ordem da caixa e coleta o que mudou. |
| `sei_planilha.py` | Monta a planilha da caixa (Painel, Caixa, Saíram da unidade, Leia-me), sem IA e sem custo. |
| `sei_resumo.py` | Textos do Telegram sobre a caixa: cartão, resumo completo, painel, novidades. |
| `sei_busca.py` | Busca por palavras nos processos já coletados e campo "Palavras-chave". |
| `sei_docs.py` | Localiza um documento de um processo já coletado e o prepara para envio pelo Telegram. |
| `sei_classes.py` | Categoria de cada documento (normativo, ato, desenho...), igual na coleta e no robô. |
| `sei_normas.py` | Reconhece citações de normas no texto da análise e devolve o artigo do arquivo em `normas/`. |
| `sei_afastamentos.py` | Férias, licenças e afastamentos de servidores achados nos processos de pessoal, por regras. |
| `sei_relacionados.py` | Processos possivelmente relacionados, por regras (número citado, contrato, endereço, palavras). |
| `sei_dom.py` | Diário Oficial do Município: baixa as edições, pesquisa e prepara a leitura completa. |
| `sei_dwg.py` | Lê DWG (LibreDWG) e DXF (ezdxf) para a análise profunda: resumo em texto (textos por camada com "rótulo valor", números soltos resumidos, áreas de hachura, textos de cada folha em `[folha:<nome>]`) e imagens (até 10, uma por folha com viewport). |
| `sei_calculos.py` | Refaz as contas de drenagem, pavimentação e terraplenagem a partir de `calculos_entrada.json`. |
| `sei_desenho.py` | Desenho de apoio das justificativas do analista: perfil de trechos da rede (terreno, poços, tubos e cotas) em SVG, feito em Python a partir dos números da planilha. |
| `sei_tubos.py` | Classe de resistência dos tubos de concreto por trecho: tabela empírica da SEINFRA (regra interna) e estimativa pela ABNT NBR 8890:2020 com Marston–Spangler; usado pelo `sei_calculos.py`. |
| `sei_relatorio_conferencia.py` | PDF da conferência técnica de um empreendimento (resumo, detalhe, normas). |
| `sei_levantamento.py` | Levantamento de quantidades a partir do projeto: quadros do projetista cruzados com DWG/PDF. |
| `sei_mapa.py` | Localiza empreendimentos (coordenadas, UTM ou endereço) e gera o mapa do relatório. |
| `sei_orcamento.py` | Confere planilha orçamentária no padrão da GERCON (contas, erros, origem dos preços, data-base). |
| `sei_tabelas.py` | Baixa e indexa as tabelas oficiais de preços (SINAPI, SICRO, GOINFRA, ANP). |
| `sei_montagem.py` | Monta o orçamento na planilha-modelo da GERCON a partir do levantamento e aplica as decisões do orçamentista (aba DECISÕES). |
| `sei_tabelas_unidade.py` | Pasta de tabelas da unidade como biblioteca do robô: acha o arquivo e indexa edições de datas-base antigas. |
| `sei_bdi.py` | BDI adotado pela unidade e conferência com o BDI de uma planilha orçamentária. |
| `sei_composicoes.py` | Abre a composição de SINAPI, SICRO, GOINFRA e SEINFRA (esta com base SINAPI ou GOINFRA) com os preços do mês e do regime. |
| `sei_goinfra_comp.py` | Composições abertas da GOINFRA (obras civis e infraestrutura). |
| `sei_seinfra.py` | Tabela própria da SEINFRA para obras civis (preços e composições com coeficientes). |
| `sei_ligante.py` | Preço dos ligantes asfálticos (ANP) e frete (Portaria DNIT 1.977/2017). |
| `sei_recape.py` | Orçamento de recapeamento por m² (reconstrução, fresagem e recape, micro, lama), em Python. |
| `sei_projetos_preco.py` | Preços de projetos (GOINFRA, SUDECAP, DER-MG, tabelas da unidade) e pesquisa conforme a Instrução Normativa SEMAD nº 4, de 3 de dezembro de 2026 [IN 004/2026-SEMAD], arts. 20 a 22. |
| `sei_plano.py` | Lê o uso do plano do Claude na página de uso, pelo Chrome do robô (aba própria, fechada no fim). |
| `sei_tokens.py` | Soma os tokens das transcrições do Claude Code neste aparelho, por origem e modelo. |
| `sei_preparar.py` | "Preparar no SEI": cria rascunho, edita por trocas exatas o conteúdo de documento ainda sem assinatura, escolhe a unidade de destino e para antes de enviar. |
| `sei_relatorio.py` | Relatório semanal da unidade para a gestão (PDF, LaTeX). |
| `sei_relatorio_diario.py` | Relatório diário: chegadas, saídas e o que a unidade fez entre duas varreduras. |
| `sei_relatorio_periodo.py` | Relatórios mensal e anual da unidade (PDF). |
| `sei_manutencao.py` | Autodiagnóstico e limpeza no fim da rotina noturna (disco, Chrome, sessão, caches antigos). |
| `sei_unidades.py` | Perfis das unidades, pasta de dados de cada uma e a unidade ativa por thread. |
| `sei_painel.py` | Painel do gestor: serviço HTTP só de leitura (biblioteca padrão), em 127.0.0.1:8789, sob `/painel`. Não importa o robô; lê os arquivos prontos. As páginas ficam em `painel/` (`index.html`, `painel.css`, `painel.js`, marca da Prefeitura). |
| `sei_painel_acesso.py` | Entrada do painel: convites (prefeito e secretário), matrícula confirmada por código no Telegram, sessões de 8 horas, limites de tentativa e o registro de acessos. |
| `sei_painel_dados.py` | Números do painel, montados a partir de `caixa/` e `estado/` (só leitura, com cache curto). |

### Painel do gestor

- **Serviço:** `sei-painel.service` (usuário, `Nice=10`, `MemoryMax=300M`) roda `sei_painel.py servir` na porta 8789,
  só em 127.0.0.1. Fora do Pi ele aparece sob o caminho `/painel` do Tailscale Funnel
  (`tailscale funnel --bg --set-path /painel http://127.0.0.1:8789`); o caminho `/` continua sendo o do portal.
  Depois de publicar, confira `ENDERECO_PUBLICO` em `sei_painel_acesso.py`.
- **Dar acesso:** o administrador usa `/painel` no robô. Para prefeito e secretário ele cria um **convite** (vale 7
  dias, o link vem no Telegram). Os demais entram com a **matrícula**, que precisa estar no cadastro de usuários; o
  painel manda um código de 5 minutos ao Telegram da pessoa e só abre depois da confirmação.
- **Botão 📊 Painel:** quem já está no robô (e tem matrícula no cadastro) toca em 📊 Painel na Ajuda ou no Desempenho
  e recebe um link de uso único, válido por 5 minutos, que abre o painel já autenticado, sem matrícula nem código
  (`criar_link_direto` / `entrar_por_link_direto`; no máximo 5 links por hora). O `GET /painel/entrar` só mostra o
  botão Entrar; quem gasta o link é o `POST`.
- **Onde ficam os dados:** estado (convites, pedidos de entrada, sessões) em `~/.config/sei_coleta/painel/`, fora do
  repositório e fora do alcance do Claude. Registro de acessos em `logs/painel_acessos.jsonl` (uma linha por
  entrada, saída ou consulta; o `/painel` do robô mostra as últimas).
- **Proteção contra o Claude:** `_regras_bloqueio` nega gravar em `painel/**` (além de `*.py`) e ler
  `~/.config/sei_coleta/**` e `logs/**`.

Fora dos módulos: `atualizar_claude_md.py` (acrescenta ao `CLAUDE.md` as regras novas, sem mexer no que já foi
gravado), `abrir_chrome_sei.sh` (abre o Chrome da automação, porta 9222 e perfil próprio, oculto ou visível) e
`sei-bot.service`.

## Orçamento na caixa da GERCON: entradas sem IA

No cartão do processo, em "Mais ações" (só na caixa da GERCON, mesma permissão do 📐 Orçar projeto), há três
entradas que são contas em Python: respondem na hora, rodam numa thread e dispensam IA.

- **🛣️ Orçar recapeamento** (`op:rec`): formulário `campo: valor` (área, solução, data-base, regime e premissas);
  responde com o custo por m², o total, as premissas e os avisos, e manda a planilha (`sei_recape`).
- **💲 Preços de projetos** (`op:prc`, `op:prp`): busca por termo nas fontes de preço de projeto e, depois, monta a
  pesquisa a partir de linhas `serviço | unidade | quantidade | FONTE código` (`sei_projetos_preco`).
- **🧩 Abrir composição** (`op:cmp`): `FONTE código [regime] [MM/AAAA]` (na SEINFRA, também a base SINAPI ou GOINFRA); usa o índice de composições montado na
  atualização da noite (`sei_composicoes`).

## Unidades

- **GEREST** é a unidade-base: seus dados ficam direto em `~/sei_coleta` (`caixa/`, `estado/`, `normas/`,
  `modelos/`, `logs/` e as demais pastas da raiz).
- **DIRPPO, GERCON, GERAAM** (e as que vierem) têm `unidades/<SIGLA>/` com as subpastas `caixa/`, `estado/`,
  `envios/`, `minutas/` e `relatorios/`, criadas sozinhas por `sei_unidades.raiz()`.
- **Instruções:** o `CLAUDE.md` da raiz é comum. A análise usa o manual comum, o perfil `unidades/<SIGLA>/perfil.md` e o roteiro do serviço. A pasta `unidades/GEREST/` guarda o perfil de instruções da GEREST, cuja pasta de trabalho
  continua sendo a raiz.
- **Usuários:** cada usuário do Telegram tem uma `lotacao` (a caixa principal, trocada pelos botões `ut:`) e, só se
  o administrador marcar, `extras` (outras caixas, botões `uy:`). `unidades_de(usuario)` devolve a lotação, os
  extras e, para diretor, as gerências da diretoria; cadastro antigo sem lotação ainda usa a lista `unidades`. As
  ferramentas de cada caixa (GERCON, GERAAM…) aparecem só para quem tem aquela caixa. Para migrar o cadastro antigo:
  `python3 ferramentas/lotacao_migrar.py [--definir CHAT=SIGLA[:nivel]]...` mostra a proposta (só leitura);
  `--gravar` aplica.
- **Unidade ativa:** `sei_unidades.ativa()` devolve, nesta ordem, a unidade da thread (`usar(sigla)`), a variável
  `SEI_UNIDADE` (que o robô passa aos subprocessos) e, por último, a GEREST. Por isso `sei_caixa.py`, a IA e
  os relatórios gravam na pasta certa sem receber a sigla como argumento.
- **Estado global:** alguns arquivos de `estado/` valem para o robô inteiro, não para uma unidade (lista
  `ESTADO_GLOBAL` em `sei_unidades.py`): `_usuarios.json`, `_rotina.json`, `_dom.json`, `_cota_claude.json`, `ia_pausas.json`,
  `_afastamentos.json` e outros. `sei_unidades.estado(nome)` escolhe o caminho certo.

### Acrescentar uma unidade

1. Copie um cadastro em `unidades/<SIGLA>.json` e ajuste os campos para a nova unidade, incluindo
   `sigla`, nome e sigla no SEI, artigo do Regimento, subordinação, ordem, ícone e classificações aplicáveis.
2. Copie `unidades/_modelo_perfil.md` para `unidades/<SIGLA>/perfil.md` e preencha as orientações específicas.
   Deixe as instruções compartilhadas no manual comum.
3. Carregue o cadastro na próxima inicialização planejada do robô. `sei_unidades.perfis()` descobre os JSON
   automaticamente e guarda a lista em memória. As pastas de dados e os atalhos são criados pelo robô.
   A nova caixa fica disponível a usuários com lotação ou acesso extra a ela. Consulte a documentação das
   ferramentas específicas caso a unidade precise de algum fluxo além do atendimento comum.

## Pastas de dados

Nada disso vai para o git (ver "Versionamento").

| Pasta | Conteúdo |
|---|---|
| `caixa/AAAA-MM-DD/` | Cada coleta: `_novidades.txt`, `_indice.tsv`; e, por processo, `documentos/`, `andamentos.txt`, `dados.json`, `para_analise.txt` (índice com a linha de cada documento, curtos primeiro, cada corpo cortado em 20.000 caracteres com a marca de onde está o resto), `analise.json`. `caixa/_mapa.tsv` lista todos os processos, inclusive os que saíram. |
| `estado/` | Estado do robô: contas, cotas e pausas individuais, rotina, fila de análises, sessão, correções, usuários. Arquivos globais e por unidade. |
| `cache_pdf/` | PDF do processo, guardado para não abrir o SEI de novo. Limpo quando o processo sai da unidade há muito tempo. |
| `cache_docs/` | Registro de leitura de cada documento (um JSON por documento). |
| `cache_anexos/` | Anexos guardados (até `MAX_MB_GUARDAR`) para envio sem abrir o SEI. |
| `cache_dwg/` | Resultado da leitura de DWG/DXF, por arquivo (resumo e imagens; refeito se o tamanho, a data ou `VERSAO_LEITOR` mudarem — o JSON do `dwgread` não fica guardado, então subir a versão relê o DWG). |
| `cache_mapa/` | Tiles do OpenStreetMap usados nos mapas dos relatórios. |
| `indice_busca/` | Cópia normalizada do texto de cada processo, para a busca do Telegram. |
| `envios/` | Arquivos preparados para enviar (revisões, resultado do `sei_preparar.py`). |
| `minutas/` | Minutas redigidas (e, em `minutas/licitacao/`, pacotes de instrução e pré-pareceres). |
| `relatorios/` | PDFs dos relatórios (diário em `relatorios/diario/`, melhorias em `relatorios/melhorias/`). |
| `logs/` | Eventos, varreduras e processos (ver "Logs e eventos"). |
| `normas/` | Biblioteca de normas em texto: regimentos, leis, decretos, portarias, GOINFRA, DNIT, desenhos-padrão. |
| `modelos/` | Modelos de LaTeX dos relatórios, logomarca, planilhas-modelo da GERCON e guias. |
| `tabelas/` | Biblioteca das tabelas oficiais de preços (`downloads/`, `40_Tabelas Atuais/`, `indice/`). |
| `dom/` | Diário Oficial: uma pasta por dia, com PDF, texto e leituras feitas pela IA. |
| `backup/` | Cópias de versões anteriores (ver "Convenção de edição"). |
| `.claude/` | Instruções de análise e permissões do Claude: `commands/` (comandos como `analisar-caixa`), `roteiros/` (roteiro por tipo de processo), `regras/` (casos específicos, lidos quando o caso aparece), `settings.json` (permissões gravadas pela função `_regras_bloqueio` de `jasei/analise.py`: nega ler credenciais, logs e backup, e nega gravar em código, `VERSAO.txt`, `CLAUDE.md` e `.claude/`). |
| `~/.config/sei_coleta/` | Fora do repositório: credencial do SEI, token do Telegram e pasta privada (`atividade.jsonl`). Permissão só do usuário. |

`CLAUDE.md` e `siglas.md` são as instruções e a tabela de siglas usadas nas análises;
`aprendizados.md` guarda as correções dos servidores; `palavras_monitoradas.txt` é a lista de termos da busca.

### Versionamento

`.gitignore` é uma **lista branca**: começa com `/*` (ignora tudo na raiz) e depois libera, com `!`, só o que é
código ou texto de referência (`*.py`, `*.sh`, `*.service`, `CLAUDE.md`, `siglas.md`, `aprendizados.md`,
`VERSAO.txt`, `.manifesto_instalacao`, `README.md`, `docs/`, `.claude/`, `normas/`, `modelos/`, `unidades/`,
`tests/`). Dentro de `unidades/<SIGLA>/` perfis e código passam; `caixa/`, `estado/`, `envios/`,
`minutas/`, `relatorios/`, `.claude/` e as listas próprias da unidade ficam fora. `.claude/worktrees/` (checkouts
de trabalho do Claude Code) e `.claude/settings.local.json` também ficam fora. Ao criar uma pasta de dado nova,
confirme com `git check-ignore -v <caminho>` que ela cai no `/*`; e com `git status --short` que nada de dado
aparece.

## Rotina diária

Os horários estão em `jasei/nucleo.py` (constantes no começo do arquivo; horário de Brasília). Os de cada tarefa:

| Quando | O que roda | Constante |
|---|---|---|
| Domingo a quinta, 22:00–06:00, antes de dia útil | Rotina noturna: varredura completa das caixas, análise das novidades e pendências, revisão das saídas e aprofundadas. | `COMPLETA_DIAS`, `COMPLETA_HORA`, `ROTINA_DIAS`, `ROTINA_HORA`, `ROTINA_FIM` |
| Seg a sex, 07:15, 13:00 e 18:00 | Verificação dos processos acompanhados; avisa só se houver andamento novo. | `ACOMP_HORAS`, `ACOMP_DIAS` |
| Dias úteis, 09:00, 11:00, 13:00, 15:00, 17:00 e 19:00 | Conferência leve (única varredura rápida agendada): lê a ordem de cada caixa e coleta só o que mudou; registra cada verificação em `caixa/<dia>/_movimentacoes.json`. Novos processos sem análise podem receber triagem inicial e seguir na fila da noite. O robô envia os cartões das chegadas. | `CONFERENCIA_LEVE_HORARIOS`, `TRIAGEM_NA_LEVE` |
| Dias úteis, 06:00 | Relatório diário (mensagem; PDF sob pedido). Na segunda, cobre a sexta. | `RELATORIO_DIARIO_HORA` |
| Segunda, 05:00 | Relatório semanal da unidade (PDF). | `RELATORIO_DIA`, `RELATORIO_HORA` |
| 1º dia útil do mês | Relatório mensal (mês anterior); a partir de 2 de janeiro, o anual. | `RELATORIO_MENSAL_ATIVO`, `RELATORIO_ANUAL_ATIVO` |
| Sábado, 13:15 | Avaliação semanal dos agentes (sugestões, não aplica nada). | `MELHORIA_DIA`, `MELHORIA_HORA` |
| Dias úteis, a partir das 08:00 | Procura a edição do Diário Oficial a cada 5 min, até ela sair; quando sai, o robô lê a edição inteira e avisa. Com 🎠 ligado, a leitura usa a camada Complexa no catálogo padrão. | `DOM_INICIO`, `DOM_MINUTOS`, `DOM_LER_SOZINHO` |
| Sábado, domingo e feriado, 12:00 e 20:00 | Procura a edição do Diário Oficial. | `DOM_HORARIOS_FIXOS`, `DOM_FIM` |
| Fora da rotina noturna | As chegadas triadas podem receber análise econômica quando o robô fica livre. Continuam na fila da noite. | `ANALISE_ECONOMICA` |
| A cada 30 min | Atualiza o uso das contas elegíveis e o inventário de modelos. | `LEITURA_USO_MIN` |

Com 🎠 ligado, o teto semanal depende da virada de cada conta. Sobe 16 pontos percentuais por noite de rotina
até 80 % na última noite antes da reta final. Na reta final, o teto sobe de 90 % a 100 %.
O teto da janela de 5 h é 90 % à noite, 70 % para pedidos de dia e 55 % para trabalho automático de dia
no catálogo padrão. Pedidos de dia e o Diário têm margem de 10 pontos percentuais sobre os tetos,
sujeita ao custo previsto, às reservas e ao limite real. A janela das contas em teste tem teto de 70 %.

Quando o uso medido atinge o teto mais 10 pontos, o robô pausa só aquela conta e avisa o administrador,
se a virada for conhecida e o patamar estiver abaixo do limite real de 99 %. A conta pode voltar ao
caber de novo no teto com a margem, na virada ou por liberação do administrador. Para o automático
elegível fora das noites de rotina, o teto semanal sobe de 80 % a 90 % depois da última noite de rotina
antes da reta final, em até 48 h, conforme a virada da conta.

Com 🎠 desligado, o controle anterior do Claude usa a janela de 5 h, o limite semanal e a reserva da
manhã conforme o tipo de tarefa. A recuperação da noite perdida roda até `RECUPERAR_ATE` (18:00).

Lista da caixa incompleta: quando a lista lida no SEI vem com menos de 90 % dos processos da última conferência
(`LISTA_MINIMA`, `LISTA_PISO` em `sei_caixa.py`), a varredura para sem marcar saídas e o administrador é avisado. Se a
caixa diminuiu de verdade (redistribuição em massa), `/varrer aceitar` roda a varredura com `SEI_ACEITAR_LISTA_MENOR=1`.

## Testes

Os testes ficam em `tests/` (arquivos `test_*.py`, `unittest`). Rode a partir da raiz do repositório:

```
~/sei-venv/bin/python -m unittest discover -s tests
```

Os módulos usam `Path.home() / "sei_coleta"` como pasta base. Para rodar isolado, sem tocar nos dados de
produção (por exemplo num worktree), aponte um HOME temporário para um link com o nome `sei_coleta`:

```
tmp=$(mktemp -d); ln -s "$PWD" "$tmp/sei_coleta"; HOME=$tmp ~/sei-venv/bin/python -m unittest discover -s tests
```

Com `unittest` em `sys.modules`, `evento()` grava o log em uma pasta temporária, não em `logs/` (a menos que
`SEI_EVENTOS_REAIS` esteja definida).

## Convenção de edição

- **Backup antes de editar:** copie o arquivo para `backup/<AAAAmmdd-HHMMSS>/`, no mesmo caminho relativo.
  `sei_manutencao.py` mantém os backups mais novos e os dos últimos dias; o `sei_bot.py` mostra os de 14 dias
  no relatório de versões.
- **Versão:** `VERSAO.txt` tem uma linha no formato `AAAA-MM-DD.N` (data da mudança e número da alteração do
  dia). O robô lê o arquivo na subida e o mostra na mensagem de início. Cada alteração de código sobe o `N`.
- **Instalar uma versão:** depois de copiar os arquivos, reiniciar o `sei-bot` (`systemctl --user restart sei-bot`).
  Reiniciar também o `sei-painel` (`systemctl --user restart sei-painel`): ele importa `sei_unidades.py` e o cadastro
  de usuários e, sem reiniciar, continua com as regras de caixa antigas.
- **Hashes:** `.manifesto_instalacao` lista o SHA-256 de cada arquivo instalado, no formato `hash  arquivo`.
  Os commits "Atualização automática" atualizam esse arquivo junto com `VERSAO.txt`. O gerador não está neste
  repositório.
- **Arquivos protegidos:** as regras de `_regras_bloqueio` negam ao Claude gravar em `*.py`, `*.sh`,
  `VERSAO.txt`, `CLAUDE.md` e `.claude/**`. Alterações nesses arquivos são feitas por quem mantém o projeto.
- **Testes:** rode a suíte antes de subir uma versão; ela tem que terminar OK.

## Logs e eventos

Para investigar uma chamada com 🎠 ligado, confira o catálogo, o inventário por conta, a decisão no histórico,
as reservas em curso e as leituras de uso. As contas com cota compartilhada usam o mesmo grupo de cota.

`logs/eventos.jsonl` tem uma linha por evento: `t` (hora), `tipo`, `unidade` (a unidade ativa, ou o campo
`unidade` do próprio evento quando ele já traz uma) e os campos do evento. Quando passa de 8 MB, fica só com as
últimas 30 mil linhas. Nunca grava senha nem texto digitado pelos usuários.

Os tipos, da chamada `evento("…")` nos módulos de `jasei/`:

| Tipo | Significado |
|---|---|
| `acompanhamento` | Verificação dos processos acompanhados: quantos têm novidade e quantos não têm dados. |
| `aprovacao` | Pedido de aprovação feito a um usuário (`etapa=pedido`) e a resposta (`aprovado` ou `recusado`). |
| `cad` | Leitura de DWG/DXF de um processo: total, lidos, sem arquivo, falhas e pendentes de tempo. |
| `chrome` | Abertura ou fechamento do Chrome de automação, com o modo e se deu certo. |
| `ia_pausa` | Pausa individual por uso observado, em `estado/ia_pausas.json`. |
| `claude` | Chamada ao Claude Code (`claude -p`): comando, segundos, código de saída, se bateu no limite e os tokens. |
| `claude_reservado` | Chamada ao Claude que não rodou: kill switch ativo ou limite de cota (`motivo`). |
| `conexao` | Queda e volta da conexão com o SEI durante uma tarefa, e a decisão de retomar. |
| `conferencia_leve` | Conferência leve de cada caixa (2 em 2 h): processos novos, que subiram ou saíram na ordem. |
| `conta_claude` | Troca de conta do Claude Code detectada (conta antes e depois, plano). |
| `cota` | Controle da cota do plano Claude: janelas, semana, login e logout, leitura do uso, virada e triagem prioritária. |
| `dom` | Diário Oficial: download, leitura, pedidos do usuário, horário fixo e edições novas. |
| `erro` | Exceção capturada num ponto do robô (`onde` diz qual) e a mensagem resumida. |
| `kill` | Botão de parada total: finaliza as tarefas em curso (`etapa=finalizar`) e libera a fila (`liberar`). |
| `lento` | Ação do Telegram que demorou acima do limite de lentidão (`acao` e `segundos`). |
| `log_estudo` | Pacote de estudo gerado pelo comando de log (resumo, log do serviço e eventos). |
| `login` | Tentativa de login no SEI: ok, motivo e se foi automática. |
| `manutencao` | Autodiagnóstico e limpeza da noite: alertas, bytes liberados e erro, se houver. |
| `melhoria` | Avaliação semanal dos agentes (🧭): se rodou, quantas sugestões e se foi manual. |
| `minuciosa_<origem>` | Análise minuciosa de um processo; `origem` diz de onde veio (`fundo` ou `continua`). |
| `minuciosa_continua` | Fila de análises minuciosas em segundo plano: início, disjuntor, fim e contagem. |
| `parar` | Botão ⏹️ Parar: quantas tarefas foram paradas e até quando o fundo fica parado. |
| `pergunta` | Pergunta livre ao Já SEI! pelo Telegram: tokens, tempo e tamanho da resposta. |
| `preparar` | Ação do `sei_preparar.py` (`criar`, `enviar`, `entrar`) e se deu certo. |
| `profunda_interrompida` | Análise profunda parada pelo teto de consumo do dia. |
| `relatorio` | Relatório semanal: semana, se saiu e se foi automático. |
| `relatorio_conferencia` | PDF da conferência técnica de um empreendimento. |
| `relatorio_diario` | Relatório diário: se saiu, PDF e erro. |
| `relatorio_mensal`, `relatorio_anual` | Relatório mensal ou anual (o nome vem de `"relatorio_" + tipo`). |
| `rotina` | Etapas da rotina noturna e diurna: início, unidade, minuciosas, saídas, recuperação, retomada e fim. |
| `sessao` | Verificação da sessão do SEI (código e tarefa em curso) e tentativa de recuperar a sessão. |
| `tabelas` | Atualização das tabelas oficiais de preços: novidades, indexados, erros e planilhas reavaliadas. |
| `tarefa` | Comando externo que terminou: nome, comando, código de saída. |

Outros arquivos de log:

- `logs/processos.jsonl`: uma linha por processo de cada varredura (`varredura`, hora, posição, segundos, `modo`,
  andamentos e documentos lidos). Escrito pelo `sei_caixa.py`.
- `logs/varreduras.jsonl`: uma linha por varredura completa, ao fim (`fim`, pasta do dia, minutos totais, contagem
  por modo e média dos processos abertos). Escrito pelo `sei_caixa.py`. O relatório diário usa os dois para
  montar a janela entre duas varreduras.
- `~/.config/sei_coleta/atividade.jsonl`: quem usou o robô e quando (fica na pasta privada, não em `logs/`).
- `logs/plano_pagina.txt`: texto da última página de uso do plano lida pelo `sei_plano.py`, para ajustar a leitura
  se o layout mudar. Não é JSON.

## Outros pontos

- Um processo só é analisado de novo quando entra na caixa ou ganha andamento novo (`_novidades.txt`).
- A análise de um processo fica em `caixa/<data>/<processo>/analise.json`, com a sugestão de resposta, a
  competência, a prioridade e as pendências. O servidor sempre revisa antes de qualquer ato.
- Para mudar o comportamento do robô, prefira mexer nas constantes do topo de `jasei/nucleo.py` e nos prompts em
  `.claude/` em vez de espalhar números pelo código.
