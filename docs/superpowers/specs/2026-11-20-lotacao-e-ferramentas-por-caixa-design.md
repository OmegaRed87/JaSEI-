# Lotação, acesso a processos e ferramentas por caixa — desenho

20/11/2026 · pedido do dono (administrador do Já SEI!)

## Por que

Hoje o administrador classifica cada pessoa só pelo nível (diretor, gerente, servidor, observador). As caixas da
pessoa existem (`unidades` no cadastro, botões `uy:`), mas convite e aprovação não as preenchem e quem fica sem marca
cai na GEREST. Em 20/11 um servidor lotado na GERCON tinha a caixa da GEREST (corrigido à mão nesse dia; cópia em
`usuarios.json.antes-lotacao-2026-11-20`). O "Local" é texto livre e não controla nada.

O dono quer:

1. classificar cada pessoa também pela **lotação**, escolhida por botões (fixa a escolha);
2. que a pessoa só use as **ferramentas da caixa** em que está;
3. que não veja **informação sensível** de outra caixa;
4. que o robô **responda como aquela unidade**, pelo Regimento dela.

## Regras decididas pelo dono

- **Lotação** é uma das caixas (DIRPPO, GEREST, GERCON, GERAAM), escolhida por botões no convite e na aprovação.
  A lotação define as caixas da pessoa. Diretor recebe também as gerências abaixo da diretoria dele (campo `diretoria`
  dos perfis). O administrador pode dar caixa extra como exceção (botões `uy:` de hoje).
- **Unidade informada pela pessoa não vale sozinha:** quem informa a unidade no pedido de acesso fica **sem acesso
  àquela caixa até o administrador confirmar** a lotação.
- **Acesso a processo:** qualquer usuário vê processo **público**. Processo **restrito ou sigiloso** só se tramitou
  por uma unidade da pessoa. Antes de mostrar, o robô faz uma **leitura rápida da tramitação** (andamentos) para
  conferir. Sem certeza, nega.
- **Ferramentas por caixa:**
  - **Todas as caixas:** 🧠 Analisar o processo — entende o que está acontecendo e sugere a resposta **como a
    unidade** — mais as comuns (revisão processual, etapa e responsável, prazo, preparar envio, peça).
  - **GEREST:** análise de projeto (análise aprofundada, 🧮 conferir cálculos, 📐 relatório técnico).
  - **GERCON:** orçamento, TR, pacote de instrução, pré-parecer, preços, composições (o que já aparece só lá).
  - **GERAAM:** por ora só 📏 Conferir medição, além das comuns.
  - **DIRPPO:** a análise faz **triagem** — para qual gerência distribuir — e, quando for o caso, sugere a resposta
    direta da diretoria.
- **Regimento:** a análise e a redação seguem o papel da caixa ativa (`regras/papel_da_unidade.md`), nunca a
  GEREST por padrão.

## Abordagens

- **A — cada caixa declara as ferramentas no próprio perfil (escolhida pelo dono).** `unidades/<SIGLA>.json` ganha
  `"ferramentas": [...]`. Um ponto central confere botão exibido, toque recebido e acesso a processo.
  Ligar/desligar ferramenta = mexer numa lista; caixa nova sem programar.
- B — regra no código de cada caixa (`jasei/unidades/*.py`), como a GERCON hoje. Menos mudança agora, mas espalha a
  regra; foi assim que a análise de projeto vazou para a GERCON.

## Como (decidido)

### 1. Lotação

- Cadastro do usuário ganha `"lotacao": "<SIGLA>"`. `unidades` passa a ser derivada: lotação + (se diretor) gerências
  da diretoria + extras marcadas pelo admin. Sem lotação confirmada = **nenhuma caixa** (deixa de cair na GEREST).
- **Pedido de acesso:** a pergunta 2 ("local de trabalho") continua livre (a pessoa pode ser de fora da SEINFRA).
  O cartão que chega ao admin passa a ter dois passos por botão: nível → lotação (as caixas + "Sem caixa").
  Nada é liberado antes do segundo toque.
- **Convite:** `/convidar` passa a pedir nível e lotação por botões antes de gerar o link; o convite carrega os dois.
- **Cartão do usuário (admin):** linha de botões "📍 Lotação" com as caixas (✅ na atual); os botões de caixa extra
  continuam. "📝 Local" (texto livre) fica como informação.
- **Migração:** script que propõe a lotação de cada usuário atual a partir de `gerencia`/`unidades` e mostra a lista
  ao dono **antes** de gravar. Usuários sem dedução clara ficam para o dono escolher pelos botões.

### 2. Acesso a processo restrito

- Função única `pode_ver_processo(chat, numero) -> (sim, motivo)`:
  - público → sim;
  - restrito/sigiloso (`restrito`/`acesso_restrito` já gravados pela coleta) → lê `andamentos.txt`; sim se alguma
    unidade dos andamentos é caixa da pessoa (comparar pela sigla do SEI do perfil, ex. `SEINFRA/GERCON`);
  - restrito sem histórico local (processo vindo da Pesquisa Rápida) → leitura rápida do histórico no SEI; se não
    der, nega.
- Chamada antes de: cartão, abrir documento por número, busca por número, envio de PDF/análise, painel (lista de
  processos), "Trabalhar como" (`tc:`).
- Negado: "🔒 Processo restrito, fora da sua unidade." Sem número de documentos, interessado ou assunto.
- Admin vê tudo.

### 3. Ferramentas por caixa

- Perfis ganham `"ferramentas"` com nomes curtos (ex.: `analise`, `projeto`, `orcamento`, `licitacao`, `medicao`,
  `triagem`). Tabela única em código: prefixo de botão/comando → ferramenta (ex.: `cc:`, `ctr:` → `projeto`;
  `op:`, `lp:`, `lq:` → `orcamento`/`licitacao`). Botão sem ferramenta = comum.
- `permitido()` passa a checar também se a ferramenta do botão está na caixa ativa (além do nível). Vale para
  o botão exibido (`botoes_mais_acoes`, cartão, menus) e para o toque (botão velho de outra caixa é recusado).
- Remover o `if sei_unidades.ativa() == "GERCON"` de `botoes_mais_acoes` e do roteador; passa a vir da lista.

### 4. Análise por caixa

- 🧠 Analisar o processo: a análise padrão já existe e já gera sugestão de resposta; garantir que roda com a caixa
  ativa da pessoa (perfil e `papel_da_unidade.md`) e que o rótulo é o mesmo em todas as caixas.
- Conferido no plano (20/11): cada caixa já roda o Claude na própria pasta (`unidades/<SIGLA>/CLAUDE.md`), com o
  papel da unidade. O `CLAUDE.md` da raiz é o da GEREST. A DIRPPO já tem a seção "Distribuição" e a GERAAM a
  conferência de medição. Nenhuma mudança de `CLAUDE.md` é necessária.
- **DIRPPO:** roteiro de triagem — gerência de destino (com o artigo do Regimento) ou resposta direta da diretoria
  quando o pedido é dela.
- **GERAAM — 📏 Conferir medição:** roteiro de análise (Claude) que lê boletim, contrato, cronograma e medições
  anteriores e aponta divergências. Calculadora própria de medição fica para depois.

## Fora do escopo

- Calculadora de medição (só o roteiro agora).
- Mudar o que o observador pode fazer (o nível continua valendo como hoje, por cima da caixa).
- Unidades novas além das 4.

## Restrições

- A coleta usa o login do SEI do dono, que enxerga mais que a caixa da pessoa: a proteção tem de estar no robô.
- Cadastro gravado atomicamente sob `USUARIOS_TRAVA` (como hoje).
- O painel (`sei_painel_acesso.permissoes`) usa `unidades_de`: herda a mudança; conferir que "sem caixa" dá lista
  vazia e não todas.
- Testes: suíte atual (≈1300) + testes de lotação, `pode_ver_processo` (público, restrito com/sem tramitação, sem
  histórico) e botão de outra caixa recusado.

## Decisões minhas (o dono pode corrigir)

- "Sua unidade" no acesso a restrito = qualquer caixa da pessoa (lotação, diretoria ou extra).
- Pessoa sem caixa vê só processos públicos pelo número, sem ferramentas de análise.
- Barrado vê só "processo restrito, fora da sua unidade".
- Na dúvida (histórico ilegível), nega.
