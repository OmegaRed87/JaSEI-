# Painel do gestor do Já SEI! — desenho

Data: 16/11/2026. Situação: **aprovado pelo dono em 16/11/2026** ("Correto"), com um acréscimo: além do visual do robô, seguir o modelo do site da Prefeitura (https://www.goiania.go.gov.br/).

## Para que serve

O dono quer apresentar o Já SEI! e a operação das unidades a gestores de níveis diferentes, numa página só, que
começa larga e vai descendo:

1. **Prefeito:** o que é o robô, o que faz, o que melhora, e os números grandes.
2. **Secretário:** as unidades da SEINFRA lado a lado e as vantagens de usar a ferramenta.
3. **Diretor (e gerente):** o desempenho da própria unidade, em detalhe.

A página tem a identidade visual do Já SEI! e da Prefeitura, é privada, e o dono precisa poder abri-la de qualquer
lugar, inclusive para deixar o endereço com um gestor ou servidor.

## Objetivos

- Uma página em três camadas; quem apresenta para na profundidade que a plateia pede.
- Acesso por pessoa: cada um entra com a própria matrícula e só vê o que o seu nível permite.
- Todo acesso fica registrado (quem, quando, que camada e que unidade abriu).
- Dados do momento, lidos do que o robô já coleta e calcula. Nenhum cálculo novo de mérito.

## Fora do escopo

- Não substitui o robô do Telegram nem os relatórios em PDF.
- Não mostra o texto dos documentos dos processos, nem análises completas, nem minutas.
- Não faz nenhuma ação no SEI, não pede análise, não altera cadastro.
- Não cobre unidades que o robô não coleta. O nível do prefeito diz com clareza que os números são das quatro
  unidades acompanhadas (GEREST, GERCON, DIRPPO, GERAAM), não da Prefeitura inteira.

## O que tornaria isto um fracasso, mesmo funcionando

- Nome de servidor, desempenho individual ou número de processo aparecer para quem não é da unidade.
- O painel abrir uma porta para o Pi (ler arquivo fora do previsto, rodar comando, derrubar o robô).
- O painel deixar o robô mais lento ou disputar o Chrome, o Claude ou a memória com ele.
- Números que o gestor não consegue conferir com o que o robô mostra no Telegram.

## Restrições

- Roda no Raspberry Pi, ao lado do `sei-bot` e do `sei-portal`. Sem dependência nova: só a biblioteca padrão do
  Python e o que o projeto já usa, como o `sei_portal.py`.
- Sem o Pi ligado e com internet não há painel. Aceito pelo dono em troca de dados do momento e registro garantido.
- A página não busca nada em outros sites (fontes, bibliotecas de gráfico, medidores de acesso): tudo é servido
  pelo Pi. Gráficos em SVG desenhado na própria página.
- Textos seguem `docs/LINGUAGEM.md`.
- O Claude das análises não pode ler nem gravar os arquivos do painel (regras de `_regras_bloqueio`).
- A divisão em módulos de 16/11/2026 vale: o que for do robô entra em `jasei/`; o serviço do painel é um arquivo
  próprio na raiz, como o `sei_portal.py`.

## Caminhos considerados

1. **Página cifrada no GitHub Pages**, gerada pelo robô uma vez por dia. Abre mesmo com o Pi desligado, mas é uma
   fotografia do dia, a senha fica exposta a tentativas sem limite (o arquivo é público) e não há como registrar
   quem entrou.
2. **Painel servido pelo Pi, com entrada por pessoa.** Dados do momento, acesso individual, registro garantido;
   depende do Pi no ar. **Escolhido pelo dono em 16/11/2026**, depois de saber que o caminho 1 não registra acessos.
3. **Painel público só com totais.** Sem risco, mas não mostra o que está atrasado nem com quem. Descartado.

## Decisões do dono

- A operação das unidades tratadas pelo robô é o assunto; a apresentação do robô abre a página.
- Três camadas: prefeito, secretário, diretor.
- Servido direto do Pi.
- Entra-se com a matrícula; a matrícula identifica, não é a senha.
- Quando alguém pede acesso, o robô manda o link pelo Telegram dessa pessoa.

## Como se entra

1. A pessoa abre o endereço do painel e digita a matrícula.
2. Se a matrícula está no cadastro, o robô manda no Telegram dela uma mensagem com um **link de autorização** e um
   **código de 6 dígitos**, válidos por 5 minutos e de uso único.
3. Tocar no link autoriza o navegador que fez o pedido, mesmo sendo outro aparelho (o caso de apresentar no
   computador com o Telegram no celular): a tela de espera percebe a autorização e entra sozinha. Quem preferir
   digita o código.
4. A sessão vale 8 horas e fica só naquele navegador.

A resposta da tela é a mesma para matrícula cadastrada e não cadastrada ("Se a matrícula estiver cadastrada, o
código chegou no seu Telegram"), para a página não servir de consulta de matrículas.

**Quem não usa o robô** (prefeito, secretário, convidado): o administrador gera pelo robô um **link pessoal de
convidado**, com nome, nível e validade (padrão: 7 dias). Esse link entra direto, sem Telegram, e pode ser revogado.

**O que cada um vê** (proposta do construtor, a conferir pelo dono):

| Quem | Camada 1 (robô e números gerais) | Camada 2 (unidades lado a lado) | Camada 3 (unidade em detalhe) |
|---|---|---|---|
| Administrador | sim | sim | todas as unidades |
| Convidado "prefeito" | sim | não | não |
| Convidado "secretário" | sim | sim | todas, sem desempenho por servidor |
| Diretor e gerente | sim | só a linha da própria unidade | a própria unidade, completa |
| Servidor e observador | sim | não | a própria unidade, sem desempenho por servidor |

A unidade de cada um vem do cadastro do robô (os mesmos campos que hoje decidem quem recebe os relatórios).
O servidor decide o que entrega: o que a pessoa não pode ver não sai do Pi, não é só escondido na tela.

## O que cada camada mostra

**Camada 1 — Prefeito.** Em linguagem de quem não conhece o robô:
- o que é o Já SEI! em três frases e o caminho de um processo (chega à caixa → o robô lê inteiro → analisa e
  sugere a resposta → o servidor revisa e assina);
- o que melhora: nada fica sem leitura, prioridade pelos critérios do dono (judicial e controle, cobrança, prazo),
  resposta sugerida com a norma citada, relatórios sem trabalho manual;
- números grandes, sem nomes: processos acompanhados, unidades, documentos lidos, análises feitas, minutas
  preparadas, processos de prioridade alta, entradas e saídas no mês, tempo mediano na unidade;
- desde quando há dados de cada unidade.

**Camada 2 — Secretário.** As unidades lado a lado: caixa atual, prioridade alta, com prazo vencido ou vencendo,
entradas e saídas por semana, tempo na unidade, o que está parado há mais tempo (em faixas, sem nomes); e as
vantagens de uso, com os números de cada unidade.

**Camada 3 — Diretor.** Uma unidade por vez: painel de pendências, lista dos processos prioritários e dos
atrasados (número, assunto, dias na unidade, prazo, etapa interna, responsável), gargalos por etapa, movimentação
por servidor (para quem pode ver), afastamentos em curso e próximos, evolução da caixa.

Cada número traz, ao passar o cursor ou tocar, de onde vem e de quando é. Onde o histórico da unidade for curto
(DIRPPO e GERAAM têm 6 dias; GERCON, 9; GEREST, 41), a tendência aparece com o aviso do período coberto.

**Para apresentar sem internet:** botão "baixar apresentação", só para o administrador, que gera um arquivo único
com a camada 1 (sem nomes nem números de processo) para abrir em qualquer computador.

## Como é construído

- **Serviço próprio** `sei_painel.py`, no molde do `sei_portal.py`: escuta só em `127.0.0.1`, numa porta própria,
  com a unidade `sei-painel` do systemd. O Tailscale Funnel que já publica o portal ganha o caminho `/painel`
  apontando para ele. Publicar esse caminho é ação voltada para fora: só com a confirmação do dono na hora.
- **Somente leitura.** O serviço lê `caixa/`, `estado/`, `logs/` e as pastas das unidades pelos módulos que já
  existem (`sei_resumo`, `sei_relatorio`, `sei_relatorio_diario`, `sei_relatorio_periodo`, `sei_afastamentos`,
  `sei_unidades`). Grava só os próprios arquivos: sessões, convites e o registro de acessos.
- **Contas em memória, com validade.** Os números de cada unidade são calculados uma vez e guardados por alguns
  minutos (e refeitos quando uma varredura termina), para o painel não pesar no Pi a cada clique.
- **Uma página só**, HTML, CSS e JavaScript simples, sem etapa de montagem; os dados chegam em JSON por endereços
  do próprio serviço, já filtrados pelo nível de quem pediu.
- **Mensagem no Telegram:** o serviço envia direto pela API do Telegram com o token do robô (enviar não interfere
  na leitura de mensagens do `sei-bot`). O link de autorização é uma página do painel, não um botão do robô, então
  o `sei-bot` não muda para isso.
- **No robô (`jasei/`):** só o que é do administrador: gerar e revogar link de convidado, e ver os últimos acessos.
- **Registro:** uma linha por entrada e por camada ou unidade aberta, em `logs/`, com matrícula ou nome do
  convidado, horário e endereço de origem. Tentativas recusadas também.

## Segurança

- Limite de pedidos de código por matrícula e por endereço de origem; limite de tentativas de código; espera
  crescente depois de erros.
- Código e link de uso único, guardados só como resumo criptográfico; sessão por cookie que o JavaScript não lê,
  só por HTTPS, com validade.
- O serviço não aceita caminho de arquivo vindo do navegador: cada endereço devolve um conjunto fixo de dados.
- Cabeçalhos para não entrar em buscadores nem ser embutido em outras páginas.
- Pedido de acesso de matrícula cadastrada avisa o dono? Não: o Telegram da própria pessoa já recebe o aviso, e o
  registro guarda a tentativa.

## Pontos levantados na revisão do desenho e como ficam

Decisões do construtor (não do dono), para o dono conferir:

- **Quem não tem matrícula no cadastro** (o robô deixa pular esse campo) não entra; a tela orienta a pedir ao
  administrador que complete o cadastro. Não há segundo caminho de entrada para servidores.
- **Matrícula não é segredo:** quem só sabe a matrícula de alguém consegue, no máximo, fazer chegar uma mensagem ao
  Telegram dessa pessoa. Por isso: no máximo 3 pedidos por hora por matrícula, e a mensagem diz "se não foi você,
  ignore".
- **O link não autoriza sozinho.** O Telegram abre os links para montar a pré-visualização, e a mensagem pode ser
  encaminhada. O link leva a uma página de confirmação que mostra quando e de onde veio o pedido (horário, endereço
  de origem, navegador) e só autoriza quando a pessoa toca em "Autorizar este acesso". A mensagem vai sem
  pré-visualização.
- **Nível e unidade** saem do cadastro do robô pelas mesmas regras que o robô usa hoje para caixas e relatórios
  (nível, gerência e unidades de cada pessoa). Quem atua em mais de uma unidade vê cada uma delas. As regras ficam
  numa função única, usada pelo robô e pelo painel, com teste.
- **Mesmo endereço do portal:** o painel fica em `/painel` no endereço que já existe; o cookie vale só para esse
  caminho. O portal é página nossa, sem conteúdo de terceiros.
- **De onde vêm os números:** só entram indicadores que já existem ou que saem direto dos arquivos que o robô
  grava (índice do dia, mapa da caixa, estado, registros). Quando um módulo hoje só devolve texto, a conta é
  separada numa função do próprio módulo e o texto do Telegram passa a usar a mesma função; o teste compara os
  dois. Indicador que exigiria varrer todas as pastas a cada acesso fica de fora ou é contado uma vez por
  varredura.
- **Peso no Pi:** serviço com prioridade baixa, teto de memória, poucas conexões ao mesmo tempo e contas guardadas
  por 5 minutos.
- **Link de convidado:** fica preso ao primeiro navegador que o abrir; aberto em outro aparelho, é recusado e o
  administrador é avisado. O administrador também é avisado no primeiro uso.
- **Pessoas na camada 3:** a movimentação por servidor segue o que o relatório mensal já mostra a gerente e
  diretor. Afastamento aparece só como período ("afastado de … a …"), sem motivo.
- **"Baixar apresentação":** leva os números do momento, com a data e a hora bem visíveis, só totais.
- **Unidades lado a lado, sem classificação:** a camada 2 não ordena nem pontua as unidades, e avisa que cada uma
  tem papel e período de dados diferentes.

## Testes

No padrão do projeto (`unittest`, em `tests/`, sem rede e sem Telegram de verdade):
- entrada: código vencido, usado duas vezes, tentativas demais, matrícula desconhecida com a mesma resposta;
- autorização por link vinda de outro navegador;
- nível: diretor não recebe dados de outra unidade; convidado "prefeito" não recebe a camada 2; servidor não
  recebe desempenho individual; tudo conferido na resposta do serviço, não na tela;
- números: pasta de exemplo com poucos processos e resultado esperado, comparado com o que `sei_resumo` e os
  relatórios dão para a mesma pasta;
- registro de acesso gravado em cada caso.

## O que fica para quem constrói

- A aparência (pedido do dono): seguir o modelo do site da Prefeitura de Goiânia (https://www.goiania.go.gov.br/: cabeçalho, cores, tipografia, estilo dos blocos), sem carregar nada de lá na hora do uso (copiar para o Pi só o que for preciso). Somar a isso as cores institucionais dos relatórios (verde `#006B3F`, amarelo `#FFDD00`), da marca da
  Prefeitura usada no portal do empreendedor (`~/portal-gerest/marca_prefeitura.png`) e do nome e emoji do robô;
  mostrar ao dono um esboço das três camadas antes de fechar.
- A lista exata de indicadores de cada camada, escolhendo entre o que os módulos de relatório já calculam.
- A porta do serviço, os nomes dos arquivos de estado e o tempo de validade das contas em memória.
- O texto das mensagens do Telegram, por `docs/LINGUAGEM.md`.
- Ordem de entrega sugerida: (1) serviço com entrada e registro e a camada 3 da GEREST; (2) camadas 2 e 1;
  (3) convidados e "baixar apresentação"; (4) publicação no endereço externo, com a confirmação do dono.
