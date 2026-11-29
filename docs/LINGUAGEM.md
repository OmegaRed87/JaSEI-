# Linguagem do Já SEI! (convenção obrigatória)

Vale para todo texto que chega ao servidor: mensagem e botão do Telegram, PDF, planilha, legenda. Não vale para
log, `print`, `evento(...)`, docstring, comentário nem prompt do Claude. O público vai do engenheiro ao servidor
administrativo sem formação técnica: o administrativo entende sem dicionário e o engenheiro não perde precisão.

## 1. Princípios

1. **Uma ideia por frase.** Frase com mais de 25 palavras vira duas. Mensagem com mais de 3 linhas tem título.
2. **Resultado antes da explicação.** Primeiro o que aconteceu ou o que foi achado; depois o porquê.
3. **Termo técnico com explicação curta na primeira vez**, quando a mensagem vai para todos os níveis:
   "análise aprofundada (lê todos os documentos e confere nas normas)". Mensagem só do administrador dispensa.
4. **Números com unidade e no padrão brasileiro:** `3 min`, `2 h 05 min`, `12,5 m`, `1.234 processos`,
   `R$ 1.234,56`, `75 %` (com espaço). Datas `09/11/2026` (ou `09/11` quando o ano é o corrente); horas `14:30`.
5. **Plural certo, sem "(s)":** use `plural(n, "processo")` → "1 processo", "3 processos".
6. **Sem gíria nem tom infantil:** nada de "Opa", "Beleza", "tá", "é só chamar", "Prontinho", 😊, 🙌, 👋.
   Exclamação só em cumprimento ("Bom dia!"). Nada de "robô amigo".
7. **Sem nome de arquivo, código de saída ou nome de função para quem não é administrador**
   (`sei_caixa.py`, "código 6", "terminal?"). Para o administrador, o detalhe vai no fim, em `<code>`.
8. **Sem estrangeirismo quando há palavra comum:** situação (não "status"), interromper tudo (não "kill switch"),
   registro (não "log", exceto o comando `/log`), limite (não "cota", exceto o comando `/cota`).

## 2. Voz e tratamento

- O Já SEI! fala na **1ª pessoa do singular, sem o pronome "eu"**: "Li o processo", "Não consegui entrar no SEI",
  "Aviso quando terminar". Motivo: o Telegram é conversa e o código já fala assim na maior parte.
- "O Já SEI!" em 3ª pessoa só na apresentação (boas-vindas, ajuda, convite). Não use "o robô" para o usuário;
  troque por 1ª pessoa ("Não assino nada sem sua confirmação"). "O Claude" é a IA que faz análises e redação;
  na primeira menção da ajuda: "o Claude (a inteligência artificial que lê e redige)".
- O servidor é **"você"**. Nunca "senhor(a)", "prezado", "amigo".
- Pedido ao usuário no imperativo educado e direto: "Mande o número do processo", "Toque em 🔑 Entrar no SEI".

## 3. Estrutura das mensagens

- **Título** (mais de 3 linhas): `<emoji> <b>Título curto</b>` na 1ª linha, sem ponto final. Depois, linha em branco.
- **Erro e aviso: o que aconteceu → o que fazer.** Sempre as duas partes; se o servidor não pode fazer nada,
  diga quem faz ou o que acontece sozinho.
  - antes (l. 9890): `⏳ Outra execução está usando o Chrome agora (terminal?).`
  - depois: `⏳ O navegador do SEI está ocupado com outra tarefa. Peça de novo em alguns minutos.`
- **Fila:** se um pedido pesado precisa esperar, use o aviso da fila com posição e o botão ✖️ Cancelar.
  `msg_ocupado()` fica para avisos informativos de tarefa em andamento. Navegador ocupado (código 6):
  use `MSG_NAVEGADOR_OCUPADO` e diga o que fazer.
- **Progresso** (`Painel`): título fixo; linha de etapa no formato `Etapa X de Y: <o que faz>` quando houver
  contagem, senão só `<o que faz>…`; barra; `Tempo: 3 min · faltam cerca de 5 min`. Fim (`painel.concluir`):
  uma frase com o resultado ("12 processos analisados; 2 com erro."), nunca só "Pronto.".
- **Tamanho:** mensagem comum até ~15 linhas; listas longas vão paginadas ou em `<blockquote expandable>`.
  O Telegram corta em 4.096 caracteres.
- **Formatação:** só as tags HTML do Telegram: `<b>` (título, número do processo, o que exige ação), `<i>`
  (observação secundária), `<code>` (comando ou texto a copiar), `<blockquote expandable>`. Sem markdown
  (`*`, `_`, `#`). Escape o que vem de fora com `esc()`/`h_()`.
- **Separadores:** ` · ` entre itens curtos na mesma linha; `•` no começo de item de lista; `→` para "vira".
- **Maiúsculas:** só na 1ª palavra, siglas e nomes próprios ("Diário Oficial", "Análise Técnica nº 87/2026").
  Nada em CAIXA ALTA para ênfase (use `<b>`).

## 4. Botões

- **Verbo no infinitivo ou substantivo claro**, até **20 caracteres sem contar o emoji**: "Atualizar do SEI",
  "Ver a caixa", "Documentos". Nada de "Clique aqui", "OK", "Sim" sozinho (use "Sim, finalizar").
- **No máximo um emoji, sempre à esquerda**, do conjunto da seção 6. Botão sem emoji é permitido.
- **Mesmo botão, mesmo rótulo** em todo o bot. Fixos: `🏠 Início`, `◀️ Voltar`, `✖️ Cancelar`, `🛑 Parar`,
  `◀️ Anterior`, `▶️ Próximo`, `⏳ Situação`.
- Selo de estado no rótulo (contagem, marca de escolhido) vai no fim, entre parênteses: "📌 Acompanhamento (3)",
  e a escolha atual leva `✅ ` no início, trocando o emoji do botão.

## 5. Glossário (forma canônica no texto para o usuário)

| Termo interno (código) | Escreva | Definição de uma linha |
|---|---|---|
| caixa, caixa de entrada | **caixa** | Lista de processos que estão na unidade no SEI. |
| varredura completa (`/varrer completa`, rotina 00:00) | **varredura completa** | Abre e lê no SEI todos os processos da caixa (cerca de 2 h). |
| varredura rápida (`/varrer`) | **atualização da caixa** | Abre no SEI só os processos novos e os que tiveram andamento. |
| conferência leve, leve, rápida (2 em 2 h) | **verificação de movimentações** | Confere a lista da caixa no SEI (entrou, saiu, subiu) e lê só o que mudou; quem chegou sem análise ganha a triagem inicial, e a análise completa fica para a rotina da noite. |
| triagem | **triagem** | Primeira leitura: pedido, prioridade, competência e classificação. |
| análise, análise padrão, completa | **análise** | Leitura do processo com sugestão de resposta e pendências. |
| profunda, minuciosa | **análise aprofundada** | Lê todos os documentos e confere cada ponto nas normas (5 a 15 min). |
| acelerar profundas, profunda contínua | **análises aprofundadas em sequência** | Uma atrás da outra, sem esperar a noite (administrador). |
| conferência | **conferência** | Só para checar algo contra regra: conferência técnica, dos cálculos, da planilha. Nunca para varredura. |
| empreendimento | **empreendimento** (loteamento, condomínio…) | Projeto de parcelamento ou obra privada que a unidade analisa e aprova. |
| andamento | **andamento** | Registro de movimentação do processo no SEI. |
| atribuído | **atribuído a você** | Processo marcado no SEI para a sua matrícula. |
| pendência | **pendência** | O que o servidor ou o interessado ainda precisa fazer ou conferir. |
| DOM | **Diário Oficial** (1ª vez: "Diário Oficial do Município de Goiânia") | Nunca "DOM" para o usuário. |
| GAP | **galerias de águas pluviais (GAP)** | Rede de drenagem subterrânea. |
| L. GAP, L. PAV, L. REC. | **aba L. GAP (levantamento da drenagem)**, **L. PAV (levantamento da pavimentação)**, **L. REC. (levantamento da recomposição)** | Abas de quantidades da planilha-modelo da GERCON. |
| SINAPI, SICRO, GOINFRA, ANP | **tabela SINAPI** etc. (1ª vez: "tabelas oficiais de preços") | Referências de custo federais, estadual e de combustível. |
| pré-parecer | **pré-parecer** | Conferência da instrução do processo de licitação contra o banco de exigências. |
| pacote de instrução | **pacote de instrução** | Conjunto de minutas da fase interna da licitação, redigidas em sequência. |
| nível (admin, diretor, gerente, servidor, observador) | **nível de acesso**: Administrador, Diretor, Gerente, Servidor, Observador | Sem emoji no nome do nível. |
| plano, cota, janela, teto, semana | **limite de uso do Claude** (administrador: "limite de 5 h", "limite semanal") | Só o administrador vê números de consumo. |
| kill switch, finalizar tudo | **interromper tudo** (botão `🛑 Finalizar tudo`) | Para todas as tarefas e trava o Já SEI! até liberar. |
| rotina noturna | **rotina da noite** | Varredura completa e análises de 00:00 às 07:00 (dias úteis). |
| Chrome, navegador do robô | **navegador do SEI** | O Chrome que o Já SEI! usa para ler o SEI. |
| sessão do SEI | **login no SEI** | "O login no SEI caiu", não "a sessão expirou". |
| Pergunte ao Já SEI! | **Pergunte ao Já SEI!** | Pergunta livre ao Claude (normas, competências, processos). |


**Acrescentados na fase 2** (escolhas dos redatores, já aplicadas no código):

| Termo interno | Escreva | Observação |
|---|---|---|
| coleta, coletado, varredura de um processo | **leitura do SEI**, **lido no SEI em 09/11 15:00**, **ler o processo no SEI** | "coleta parcial" fica só no alerta gerencial (há teste). |
| teto do dia / teto semanal (regra interna de consumo) | **teto do dia**, **teto semanal** | Diferente de "limite de uso do Claude", que é o limite do plano. |
| rotina diurna | **rotina do dia** | |
| log para estudo | **registro para estudo** | O comando `/log` fica. |
| pausa semanal do Claude | **Pausei o uso do Claude** | |
| aparelho do robô, Raspberry, Deck | **computador do Já SEI!** | |
| Opus | **Opus** | Nome do modelo; aparece só em botão do administrador ("🔬 Aprofundar com Opus"). |
| o robô, em PDF e planilha | **o Já SEI!** (3ª pessoa) | Documento não é conversa: nos PDFs e planilhas a 1ª pessoa não cabe. |
| ícones de classificação (cartão) | aditivo 💰 · projeto ou TR 📝 · diligência de controle ⚖️ · manifestação técnica 💬 · ciência ou arquivamento 📋 · outros 📄 | |
| afastamentos (férias, licenças) | **📅** para todos os tipos | Saíram 🏖️ 👶 🩺. |

## 6. Emojis

Regras: no máximo **um emoji por linha, no início**; nenhum dentro de frase ("toque em 🔑 Entrar no SEI" é
exceção: é nome de botão); decorativos saem; o mesmo emoji sempre com o mesmo sentido.

| Emoji | Significado | Emoji | Significado |
|---|---|---|---|
| ✅ | concluído, confere, escolhido | 📌 | acompanhar, palavras monitoradas |
| ⚠️ | atenção, alerta, conferir | 👤 | pessoa, usuário, servidor, responsável, equipe |
| ❌ | erro, não confere, falta | 📍 | caixa/unidade em que você está, trocar caixa |
| ❔ | não verificável, sem dado | 🔎 | buscar, pesquisar, revisão processual |
| ⏳ | em andamento, aguardando, situação | 🔄 | atualizar do SEI, varredura, verificação |
| 🛑 | parar, interromper, limite esgotado | 🧠 | análise, triagem |
| 🔒 | sem permissão, restrito, administração | 🔬 | análise aprofundada |
| 🔑 | entrar (login), senha, liberar | 📝 | minuta, redigir, corrigir, observação |
| 🏠 | início | ✍️ | assinatura (assinar, assinado) |
| ◀️ ▶️ | anterior/voltar, próximo | 📤 | enviar, criar no SEI, saída da unidade |
| ✖️ | cancelar, limpar, remover | 💬 | Pergunte ao Já SEI!, mensagem, aviso |
| 📥 | caixa | 📊 | relatório, desempenho, planilha, consumo |
| 📄 | processo, cartão | 📰 | Diário Oficial |
| 📎 | documento, anexo, arquivo, baixar | 📅 | data, prazo, agenda, afastamento |
| 📋 | novidades, lista, painel, histórico, registro | 🌙 | rotina da noite |
| 🆕 | novo, não visualizado | 📐 | projeto, desenho, conferência técnica |
| ⚖️ | norma, fundamentação, MP/Justiça/controle | 🧮 | cálculos |
| ℹ️ | ajuda, explicação | 💰 | orçamento, preços |
| 🔴 🟡 🟢 | escala de 3 níveis (alta/média/baixa; ruim/atenção/bom) | | |

São 40. **Marcadores funcionais (não trocar):** ícones das unidades em `unidades/*.json` (📐 GEREST, 💰 GERCON,
🧭 DIRPPO…), usados por `sei_unidades.rotulo()` e `prefixo_aviso()`; `📐`/`🧮` no início de pendências (gravados
pelo Claude em `analise.json`, ver CLAUDE.md); `✅ ❌ ⚠️ ❔` da conferência técnica (`sei_relatorio_conferencia`);
`★` dos atos do Diário; `▰▱` da barra; `→ ↳ •` são tipografia, não emoji.

**Troca dos atuais** (o que não está listado já é do conjunto). "ctx" = depende do sentido, leia a linha.

| Vira | Antigos |
|---|---|
| ✅ | ✔️ 👍 🏁 |
| ⚠️ | 🚨 📡 🛡️(detector de injeção) ❗(ctx: em `texto_conferencia` "❗ a confirmar" ≠ "⚠️ a verificar": usar ❌ para o que entra nas pendências) |
| ❔ | ❓ ⚪ |
| ⏳ | ⏱️ ⏸️(espera do limite) 🕐 🕑 🕘 🕛 🕧 ⏰(ctx: prazo → 📅) |
| 🛑 | ⏹️ ⛔ ✋ |
| 🔒 | 🚫 🛡️(Administração) ⏸️(acesso suspenso) |
| 🔑 | 🔐 🔓 🌐(abrir o navegador do SEI) |
| ◀️ / ▶️ | ⬅️ ↩️ ⏮️ / ➡️ ⏭️ (paginação: "◀️ 1ª", "Última ▶️" não; use "◀️ Primeira", "▶️ Última") |
| ✖️ | 🗑️ |
| 📎 | 📂 ⬇️ 📸 🌳 🔗 |
| 📋 | 📜 🗂️ 🧾 🧭(painel de pendências) |
| 🆕 | 👁️(não visualizados) |
| 👤 | 👥 🙋 🪪 🧑‍💼 🏖️ 🔔(pedido de acesso) |
| 📍 | 🏢 🔁(trocar caixa) 🏛️(órgão) |
| 🔎 | 🔍 🎯 |
| 🔄 | 🔁(fora "trocar caixa") ♻️ ⚙️(varrer e analisar) |
| 🔬 | ✨ |
| 📝 | ✏️ 📦 ✍️(ctx: só quando é redigir/minuta) |
| 📤 | 🚪 📨 ↪️ 🏛️(criar no SEI) |
| 💬 | 📣 |
| 📊 | 📈 📑 📗 🧭(avaliação dos agentes) |
| 📰 | 📬 📖(ctx: ler a edição) |
| 📅 | 🗓️ 📆 🔜 🔚 |
| ⚖️ | 📘 📚 🏛️(conformidade com a normativa da SEINFRA) |
| 📐 | 📏 |
| ℹ️ | 📖(Ajuda, Como funciona) 💡 |
| remover | 🤖 👋 😊 🙌 👆 👉 👑 ✂️ ⚡ 💤 🙈 🖥️ 🧪 🧹 🩺 ☀️ 🔢 🔹 ⭐ ⬆️ 🔕 ➕ 🛠️ 💼 ⌨️ |

## 7. Trocas globais

**Seguras (mecânicas, só em literais que vão ao usuário; nunca em comentário, chave, prompt ou JSON):**

| antes | depois | observação |
|---|---|---|
| `⏹️` | `🛑` | botão Parar incluído (o callback `go:parar` fica) |
| `🔍` | `🔎` | |
| `✏️` | `📝` | |
| `📈` | `📊` | `📈 Status` → `⏳ Situação` (botão) |
| `👥`, `🙋`, `🪪` | `👤` | |
| `🗓️`, `📆` | `📅` | |
| `🚪` | `📤` | saída da unidade (sei_resumo.py) |
| `🗑️ ` | `✖️ ` | |
| `✔️ ` | `✅ ` | |
| `❓ ` | `❔ ` | |
| `profunda contínua` | `análises aprofundadas em sequência` | texto ao usuário |
| `Análise profunda` / `análise profunda` | `Análise aprofundada` / `análise aprofundada` | rótulos e textos; não em `instrucao_de`, nomes de comando, JSON |
| `conferência leve` | `verificação de movimentações` | texto ao usuário (o `evento("conferencia_leve")` fica) |
| `Varredura rápida`, `varredura rápida` | `Atualização da caixa`, `atualização da caixa` | |
| `Diário Oficial do Município` | `Diário Oficial do Município de Goiânia` | só na 1ª menção da tela |
| `feita(s)`, `processo(s)` … | `plural(n, …)` | não é texto puro: exige o `n` |
| `kill switch` | `interromper tudo` | texto ao usuário |
| `Chrome do SEI`, `navegador do robô` | `navegador do SEI` | |

**Nunca trocar mecanicamente:**

- `callback_data` e prefixos (`ask:…`, `aj:…`, `go:…`, `cf:…`, `am:…`, `sx:…`, `ua:…`), chaves de `MENUS`,
  `CONFIRMAR`, `PERGUNTAS`, `ESPERAS`.
- Nomes de comando (`/varrer`, `/analisar`, `/dom`, `/cota`, `/log`, `/p_…`, `/d_…`) e a lista de
  `setMyCommands` (perto do fim do `sei_bot.py`): o nome fica; a descrição pode mudar.
- Rótulos comparados em código: `ROTULOS_FIXOS`, `botao_do_rotulo()`, os filtros `"@alta"` etc. de
  `sei_resumo.FILTROS` (o texto do rótulo é mostrado e também procurado), `NIVEIS` (chave), `STATUS_MINUTA` (chave).
- Texto que entra em prompt do Claude (`instrucao_de`, `aviso_roteiro`, `preparar_cad`, `proxima_peca_pacote`
  a partir de "Leia antes…", tudo em `.claude/`), e os textos gravados em JSON (`analise.json`, `_rotina.json`,
  `minutas/*.json`) ou lidos de volta por regex (`"Gerado documento"`, `"PARADO:"`, `"LEVE:"`, `"SEM ACESSO"`).
- Nomes de arquivo, de aba de planilha (`"L. GAP"`) e de tipo de documento do SEI ("Análise Técnica", "Despacho").
- Marcadores funcionais da seção 6.

## 8. Compatibilidade do teclado fixo

O teclado fixo fica salvo no celular de cada servidor e manda **o texto do rótulo** como mensagem. Quando um
rótulo do 🏠 Início (o teclado sai de `MENUS["inicio"]`) muda, o celular continua mandando o rótulo antigo até
receber o teclado novo. Por isso, a cada rótulo de teclado que mudar:

1. acrescente o rótulo antigo, **em minúsculas**, a `ROTULOS_FIXOS` em `jasei/menu.py`, apontando para o comando
   (`"/status"`), a pergunta (`"ask:buscar"`) ou o `callback_data` do botão (`"aj:acoes"`);
2. troque `TECLADO_VERSAO`, para cada pessoa receber o teclado novo uma vez (`garantir_teclado`);
3. procure o rótulo antigo em `tests/` e em todo o repositório (`grep -rn`).

Nunca apague entradas de `ROTULOS_FIXOS`. Rótulos de botões inline (dentro das mensagens) não precisam disso:
o que vale é o `callback_data`.

## 9. Antes → depois (do código)

| Onde | Antes | Depois |
|---|---|---|
| boas-vindas a quem não tem acesso | `Olá, Ana! 👋 Eu sou o Já SEI! 🤖 … são 3 perguntas rápidas.` (eram 4) | `Olá, Ana. O Já SEI! é o assistente da caixa do SEI da SEINFRA. … São 4 perguntas.` |
| agradecimento | `De nada! 😊 Se precisar, é só chamar.` | `De nada. Estou à disposição.` |
| ocupado (12 variantes) | `Há uma tarefa em andamento (X).` | `⏳ Estou fazendo outra tarefa: X. Peça de novo quando ela terminar.` |
| erro do Chrome | `⏳ Outra execução está usando o Chrome agora (terminal?).` | `⏳ O navegador do SEI está ocupado com outra tarefa. Peça de novo em alguns minutos.` |
| botões de varredura | `🔄 Varrer a caixa (rápida)` · `🔄 Varredura completa` | `🔄 Atualizar a caixa` · `🔄 Varredura completa` |
| confirmação | `As profundas já são feitas sozinhas … sem travas: não segue o passo da semana, a folga das 06:00 …` | `As análises aprofundadas já rodam sozinhas à noite. Isto faz todas agora, em sequência, e pode gastar o limite semanal do Claude antes do expediente.` |
| guia de segurança | `🔒 O SEI é só lido: nada é tramitado, assinado ou editado.` (não é mais verdade) | `🔒 Não envio, não tramito e não assino nada sem a sua confirmação.` |
| aviso de custo | `🔬 profunda` | `🔬 análise aprofundada` |
| fim de tarefa | `Pronto.` | `Concluído. O resultado está nas mensagens abaixo.` |
| nível | `🧑‍💼 Servidor` | `Servidor` |
