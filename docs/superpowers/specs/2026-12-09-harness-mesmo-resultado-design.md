# Mesmo resultado em qualquer IA — desenho do programa (09/12/2026)

## Intenção

O Já SEI! analisa processos com Claude, Gemini (Hydrogen) e Codex (Sol/Astra), conforme a cota de cada conta
("todas as IAs fazem tudo", 07/12). O dono quer que **a conclusão de uma análise não dependa da IA que estava
de turno**: o mesmo processo deve sair com a mesma classificação, competência, destino, prioridade e resposta
sugerida. Sem isso o servidor não pode confiar no robô.

Vale para **todo uso do robô**, não só a análise: Análises Técnicas, Termos, despachos, pareceres, conferências,
Pergunte, Pensar junto e a leitura do Diário (decisões do dono, 09/12).

O padrão de "certo" é a **decisão dos servidores** (escolha "b" do dono). Como o robô já produziu muito com o Claude
Opus, o gabarito é **a produção do Opus conferida pelo servidor**:
- minuta do Opus → o texto que o servidor assinou no SEI (a assinatura já é a confirmação; a diferença é a correção);
- análise do Opus → a mesma análise com o `correcao.json` aplicado, quando houver;
- leitura do Diário pelo Opus → as marcas ★/· por ato das 38 leituras guardadas em `dom/*/leituras/`;
- produção do Opus que ninguém conferiu entra como **provisória** e aparece à parte no relatório.

O dono confirma **20 casos de análise** (escolha "b" da validação). Nas outras frentes, a confirmação vem da
assinatura ou de amostra pequena.

## Frentes, na ordem

Cada frente segue o mesmo método (gabarito → medição → ciclos de ajuste → conferências automáticas) e tem
instalação própria. A frente 1 começa depois que o orçamento (branch `ed-t2`) for instalado, para não disputar a
memória do Pi. A frente 5 é pequena e já tem gabarito: pode correr em paralelo com a 1.

1. **Análises** (completa e minuciosa): detalhada nas fases 0 a 3 abaixo.
2. **Documentos** (AT, Termo, despacho, parecer): o gabarito é a minuta do Opus × o texto assinado (39 minutas
   guardadas com o número SEI). Os campos são tipo, destinatário, providência, itens exigidos e fundamentação citada.
3. **Conferências** (cálculos, medição da GERAAM, orçamento): elas já têm modelo aprovado ou teste próprio (T5 do
   orçamento). A medição compara os achados de cada IA com o despacho assinado.
4. **Pergunte e Pensar junto**: perguntas reais com a resposta do Opus. Outra IA julga se a nova resposta diz o mesmo
   (fatos, números, conclusão), e o dono confirma uma amostra.
5. **Diário Oficial**: deixa de ser só do Opus e passa a qualquer modelo do nível dele (Opus, Sol, Neon; o catálogo
   já põe "dom" em "complexa" = opus/sol/neon), seguindo o roteiro
   `2026-12-09-roteiro-diario-rascunho.md`. Gabarito: as marcas ★/· por ato do Opus; meta ≥ 90 % de concordância nas
   ★ e nenhuma ★ do Opus perdida em ato da SEINFRA. O roteiro vai dentro da instrução de cada parte (a leitura roda
   sem ferramentas e não abre arquivos), por isso precisa ser curto.

## Metas

1. Medir, por campo de decisão e por IA, quanto cada uma acerta contra o gabarito e quanto elas divergem entre si.
2. Reduzir essa diferença ajustando o que o robô entrega a toda IA (instruções, formato, conferências), em ciclos medidos.
3. Conferências automáticas de coerência no `analise.json`, iguais para toda IA, com uma devolução à mesma IA quando falham.

## Não-metas

- Texto idêntico entre IAs. Vale a decisão; a redação pode variar.
- Escolher ou trocar modelos, ou mexer no rodízio de contas.
- O caminho 2 (a IA levanta os fatos e o código decide). Vem **depois**, só nos campos que o gabarito mostrar ainda divergentes.
- Segunda opinião automática entre IAs (caminho 3).

## Antimetas (falhou, mesmo que "funcione")

- Uma IA piorar para as outras melhorarem, inclusive o Claude.
- O gabarito vazar a resposta para a IA (os arquivos da saída real não podem estar na pasta do caso; `gabarito.py` já retira).
- Aumentar de forma relevante o uso de cota nas análises de produção. A devolução por conferência é no máximo 1 por análise.
- Mexer na produção sem ok do dono, ou rodar a rotina e o gabarito ao mesmo tempo.

## Restrições

- Raspberry Pi com 8 GB: uma análise de gabarito por vez, nunca com o robô analisando (o `gabarito.py rodar` já recusa com
  MemAvailable < 2,5 GB). Suíte inteira só pelo Claude, sozinha.
- A cota do Claude é a mesma da rotina do robô. Medir o Claude no gabarito gasta essa cota: fazer de dia, avisando antes.
- Codex 2 a 6 estão no mesmo workspace, mas cada conta tem cota e créditos próprios (dono, 11/12/2026): uma sem crédito não para as outras.
- Os agentes de fora não fazem commit. O Claude revisa, roda os testes e commita. A instalação é feita de dia, com o robô
  ocioso e com o ok do dono.
- As instruções valem para todas as unidades (CLAUDE.md comum + perfil por unidade). Mudança no CLAUDE.md comum afeta todas.

## Caminhos considerados

1. **Ajustar instruções + conferir o JSON, em ciclos medidos** (escolhido agora). Muda pouco o robô e cada rodada mostra o efeito.
   A diferença diminui, mas a IA continua decidindo.
2. **A IA levanta os fatos e o código decide** (escolhido para depois). Prioridade, classificação e tipo de resposta por regra
   fixa a partir de fatos extraídos. Dá igualdade real nesses campos, mas é uma mudança maior.
3. **Segunda opinião quando discordam.** Dobra a cota e não muda a primeira resposta. Fica para depois, se sobrar divergência.

Escolha do dono: 1 agora e 2 depois, nos campos que continuarem divergindo.

## Frente 1 — Análises: como funciona

### Fase 0 — Gabarito ampliado

Hoje há 26 casos (`~/sei_coleta_arquivo/gabarito/casos`) e só "destino" e "tipo de documento" são avaliados. Em 15 casos o
destino é desconhecido, e só 4 vêm de correção.

- **Campos de decisão** (os que contam para aceitar ciclos e para o sucesso): `classificacao`, `competencia_gerest`
  (sim/não/em parte), **destino da resposta** (`resposta.destinatario` comparado com para onde o processo de fato foi,
  não `destino_sugerido`, que o CLAUDE.md reserva à competência "não"/"em parte"), `prioridade`, tipo do documento de
  resposta (`resposta.tipo_sei` / `modelo_id`) e **providência**, uma categoria fixa do que a resposta faz (aprovar, pedir
  correção ou complementação, encaminhar a outra unidade, informar/manifestar, atestar/liquidar, arquivar/ciência, outra).
  Dois despachos para o mesmo destino com providências opostas não contam como iguais. *(Decisão do Claude.)*
- **Campos auxiliares** (só aparecem no relatório): `prioridade_motivo`, `documento_pedido` (número SEI) e até 3
  pendências-chave, comparadas pelo assunto e não pelo texto.
- **Fontes do gabarito:** (1) as saídas reais do SEI (documento final assinado e para onde o processo foi, em `estado/saidas`);
  (2) os `correcao.json` (18 hoje); (3) prioridade e classificação pela regra escrita no CLAUDE.md, aplicada aos fatos do
  processo.
- **Rótulos:** a IA de outra família (Astra) propõe o rótulo de cada campo com a evidência (documento e trecho). O rótulo fica
  "provisório". Os que o dono validar em lote viram "confirmados". O relatório mostra os dois grupos separados.
  *(Decisão do Claude; o dono pode trocar.)*
- **Tamanho:** cerca de 60 casos, equilibrados entre GEREST, GERCON, GERAAM e DIRPPO. Um subconjunto fixo de 20 serve aos
  ciclos rápidos. Os 60 ficam para os marcos (antes e depois).

### Fase 1 — Medição inicial

Só a análise **completa**: a triagem é provisória por regra e a minuciosa custa demais para medir em série. Nos marcos,
rodar quatro motores: Claude (o modelo que a rotina usa), Hydrogen, Sol e Astra. Nos ciclos, três: Claude, Hydrogen e Sol.
Tudo nos 60 casos, com o mesmo pedido (`AG.pedido`, como
o gabarito já faz). O relatório traz o acerto por campo e por IA, a concordância entre as IAs por campo e a lista de casos
em que discordam, com o campo e o valor de cada uma. `gabarito.py avaliar` ganha os campos novos.

### Fase 2 — Ciclos de ajuste

Cada ciclo:
1. O Sol (Codex 5 ou 6, numa worktree) lê o relatório e propõe uma mudança pequena e explicada. Pode ser na redação das
   instruções (tirar frase que só serve ao Claude, explicitar regra ambígua, exemplo curto) ou uma conferência nova.
2. O Astra (Codex 4) revisa a proposta.
3. O Claude revisa e roda o subconjunto de 20 nos três motores.
4. **A mudança é aceita só se nenhuma IA piorar em nenhum campo de decisão e a média melhorar.** Senão volta. Uma piora
   num caso só conta se repetir ao rodar aquele caso de novo, porque a mesma IA nem sempre responde igual. Só esses casos
   são repetidos. *(Decisão do Claude.)*

**Conferências de coerência** (função nova em `jasei/analise.py`, junto de `travar_confianca`), por exemplo:
- competência "não" ou "em parte" sem `destino_sugerido`;
- prioridade alta sem `prazo_externo` quando o motivo exige prazo;
- `prioridade_motivo` incompatível com a prioridade;
- triagem sem "A definir depois da leitura completa";
- `resposta` vazia ou incoerente com `provavel_resposta`;
- confiança "alta" com documento não lido (já existe: rebaixa).

A conferência que falha devolve a análise **uma vez** à mesma IA, com a lista objetiva do que corrigir. Se falhar de novo,
grava como está e registra.

### Fase 3 — Instalação

1. As conferências entram primeiro **só registrando**, sem devolver, por 2 noites. Um relatório mostra quantas falhas houve
   por IA e por regra.
2. Depois, com o ok do dono, passam a devolver.
3. As mudanças de instrução entram com o ok do dono, na mesma versão ou em separado.

### Fase 4 (depois) — Caminho 2

Nos campos que, ao fim dos ciclos, continuarem divergindo acima da meta, a IA passa a só extrair os fatos e o código decide.
Esta fase terá desenho próprio.

## Critério de sucesso (proposta do Claude)

Nos 60 casos, por campo de decisão (classificação, competência, destino, prioridade e tipo de resposta):
- acerto de cada IA ≥ 80 % nos rótulos confirmados;
- diferença entre a melhor e a pior IA ≤ 10 pontos percentuais;
- **concordância entre cada par de IAs, caso a caso, ≥ 85 %.** Esta é a medida direta do que o dono pediu: duas IAs podem
  acertar 80 % cada uma errando em casos diferentes. Os campos que não chegarem lá vão para a fase 4.

Nas conferências de produção, as devoluções não podem passar de 10 % das análises de cada IA nas noites em sombra. Acima
disso, a regra que mais devolve é revista antes de ser ativada. *(Proposta do Claude.)*

## Quem faz o quê

- **Sol (Codex 5/6):** monta a ampliação do gabarito, as mudanças de instrução e as conferências, sempre numa worktree e sem commit.
- **Astra (Codex 4):** propõe os rótulos do gabarito e revisa cada mudança.
- **Claude:** revisa, roda o gabarito e a suíte, commita, mede e decide se aceita cada ciclo. Leva ao dono a validação dos
  rótulos e a instalação.
- **Gemini (agy/agy2):** só como motor medido. Está com pouca cota na semana.

## Custo e tempo

- Uma medição completa (60 casos × 3 IAs × 3 a 9 min) leva de 9 a 27 h de máquina: fazer em dias sem rotina pesada, em
  partes. Um ciclo rápido (20 × 3) leva de 3 a 9 h.
- Cota do Claude: 60 análises por medição completa e 20 por ciclo. Avisar o dono antes de cada uma.

## Deixado ao construtor

O formato exato dos campos novos no `gold.json`, o código das conferências e a mensagem de devolução, o formato do
relatório, a escolha dos 60 casos dentro das regras acima e a quantidade de noites em sombra, se houver motivo para mudar.
