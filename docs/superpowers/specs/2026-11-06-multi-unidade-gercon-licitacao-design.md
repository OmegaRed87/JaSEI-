# Já SEI! multiunidade: DIRPPO, GERCON, orçamento e licitação (desenho)

Data: 06/11/2026 · Autor da demanda: Gustavo (administrador) · Situação: revisado (verificação de construtor feita); aguardando aprovação

## 1. Intenção e porquê

Hoje o Já SEI! é um robô de **uma unidade só**: coleta a caixa da SEINFRA/GEREST, analisa os processos como GEREST e redige documentos como GEREST. Isso está fixo no código, no `CLAUDE.md`, nos modelos e nos nomes de campo.

O Gustavo quer **um robô só para a SEINFRA inteira**. A primeira fase atende a **DIRPPO** (Diretoria de Políticas e Programação de Obras de Infraestrutura Urbana, art. 21 do Regimento) e as três gerências dela: **GERCON** (art. 22), **GEREST** (art. 23) e **GERAAM** (art. 24). Depois, outras diretorias entram como novos perfis, sem refazer o robô.

Há três motivos para começar agora:
- O login do Gustavo no SEI vai ganhar acesso às caixas da DIRPPO, da GERCON e da GERAAM (o pedido de acesso está em andamento). O robô precisa estar pronto quando isso acontecer.
- A GERCON gasta muito retrabalho com **orçamentos e licitações que voltam** em diligências da PGM, da SEMAD/GERELA, do Comitê de Gastos e dos órgãos de controle. Na Av. João Leite (23.18.000001744-2) o orçamento chegou à **R07**; na Rua da Divisa (26.18.000001400-8), à R03.
- Respostas que envolvem várias gerências, como a João Leite (GEREST: frentes do projeto; GERAAM: desapropriação; GERCON: índices e valor), hoje saem de forma manual.

**Como saberemos que deu certo:** o servidor com várias lotações trabalha em cada caixa sem confusão de unidade. Uma licitação que nasce na GERCON sai com a instrução completa e passa pelo pré-parecer antes de tramitar, de modo que as rodadas de diligência caiam. Cada diligência respondida ensina o robô para o processo seguinte.

## 2. Objetivos, não objetivos e antiobjetivos

**Objetivos**
1. **Multiunidade:** perfis de unidade; usuários ligados a uma ou mais caixas; seleção de caixa; análise e redação "como" a unidade certa; avisos de todas as caixas para quem tem mais de uma lotação.
2. **Perfil GERCON:** classificações, roteiros, normas e modelos próprios.
3. **Orçamento:** download automático das tabelas de referência; conferência de planilhas; atualização de data-base gerando a revisão R+1; montagem de orçamento a partir do projeto.
4. **Licitação:** instrução documental completa quando a licitação nasce na unidade; acompanhamento das fases quando ela chega; **pré-parecer** com base no **banco de exigências**, alimentado pelas diligências.

**Não objetivos (desta fase)**
- Outras diretorias além da DIRPPO (o desenho tem que permitir, mas não serão implementadas).
- Conteúdo detalhado dos perfis GERAAM e DIRPPO: nesta fase só a estrutura e o Regimento; os roteiros próprios ficam para depois.
- Avaliar preço em aditivo ou medição como GEREST (continua proibido; na GERCON, preço é a matéria da unidade).
- Assinar, incluir ou tramitar documentos no SEI sem pedido do servidor (vale o fluxo atual de ✍️ Responder e rascunho).

**Antiobjetivos (o que faria falhar mesmo "funcionando")**
- **Quebrar a GEREST de hoje.** Quem só tem GEREST não pode perceber diferença nenhuma, nem no menu, nem nas análises, nem nos avisos.
- Usuário trabalhando numa caixa e o robô respondendo como outra unidade sem deixar isso claro.
- Orçamento gerado com preço ou código inventado, ou com data-base que não bate com a tabela. Todo preço vem da tabela baixada ou de cotação registrada.
- Perder fórmulas ou formatação da planilha do servidor ao gerar uma revisão.
- Gastar o limite do plano Claude com análise de caixas que ninguém usa.

## 3. Restrições

- **Hardware:** Raspberry Pi (ARM, memória limitada; já houve reinício por memória ao carregar anexo grande). Downloads de tabelas e leitura de planilhas de 5 a 13 MB têm de ser em streaming ou por partes, sem levar tudo para a memória.
- **SEI:** um login só (o do Gustavo), um Chrome, uma trava (`fcntl`) para o `sei_caixa.py`. A coleta de várias caixas é **sequencial**: troca a unidade no seletor do SEI, coleta, troca de novo.
- **Plano Claude:** limites de 5 h e semanal; Opus nas profundas; os avisos de uso e o controle semanal continuam valendo para todas as unidades.
- **Regras invioláveis do `CLAUDE.md`** (barreira contra ordens nos documentos, nada inventado, dados pessoais) valem para todas as unidades.
- **`CLAUDE.md` e `.claude/`** são protegidos contra escrita pelo Claude das análises. O `atualizar_claude_md.py` exige que os 14 títulos `## ` e os marcadores CAMPOS continuem existindo (`HOME=<tmp> python3 atualizar_claude_md.py` tem de dizer "Nada a fazer").
- **Convenção do projeto:** cada entrega sobe o `VERSAO.txt` (AAAA-MM-DD.N) e recalcula o `.manifesto_instalacao`; o repositório usa lista branca no `.gitignore`.
- **Compatibilidade de dados:** `analise.json` antigos têm `competencia_gerest` e `documento_gerest`, e esses nomes são lidos em muitos lugares. Não podem quebrar.

## 4. O que o Gustavo decidiu

- Um robô único para a SEINFRA; agora focado na DIRPPO e nas gerências GEREST, GERCON e GERAAM, mais a própria DIRPPO.
- Cada usuário tem ligação com **uma ou mais caixas**. O Gustavo (administrador) terá todas as da DIRPPO.
- **Uma lotação só:** o menu atual, sem mudanças.
- **Mais de uma lotação:** uma **seleção de caixa antes do menu principal**. O robô deixa sempre claro em qual caixa e unidade está ligado naquele momento.
- **Avisos:** quem tem mais de uma lotação recebe os avisos de **todas** as suas caixas.
- **Ordem:** primeiro o multiunidade (com o perfil GERCON), depois orçamento, depois licitação.
- **Planilhas:** a GERCON usa planilha **Excel própria**. As revisões geradas pelo robô podem sair em **`.xlsx`**.
- **Projeto Básico padrão da GERCON:** `2.00_Projeto Básico_Av. João Leite_ REV08.docx`, já salvo em `modelos/gercon/projeto_basico_padrao.docx` (com `LEIA-ME.md`).
- As **revisões de orçamento nascem de diligências** de órgãos de controle e afins; cada revisão deve virar aprendizado reaproveitável em outros processos.
- **Licitação:** muitas vezes **nasce na unidade**. O robô deve fazer toda a instrução documental para iniciar o processo com pouco erro e tramitação rápida. **O ponto de partida é o projeto**, que já existe.
- **Tabelas de referência:** SINAPI, GOINFRA e SICRO (com ANP para betuminosos). O download deve ser automático, se possível.
- **Nível de acesso: um por pessoa**, como hoje. Várias lotações são raras e quase sempre de chefia; as unidades só dizem quais caixas a pessoa vê.
- **Uso do plano Claude:** as caixas novas seguem as **mesmas regras e limites da GEREST** (rápidas, completa, profundas, teto do dia e da semana), com o **mesmo orçamento total dividido** entre as caixas coletadas, sem aumentar o gasto.
- **Saída dos documentos (instrução de licitação e respostas):** **texto direto no editor do SEI**, com a **minuta no Telegram**, pelo fluxo atual de redação (✍️ Responder / rascunho no SEI). Não é preciso gerar `.docx`.
- **LibreOffice:** pode ser instalado no Pi, para converter `.xls` ↔ `.xlsx` e manter fórmulas e formatação.
- **Classificações da GERCON:** aprovadas, **sem medição** (a GERCON não trata de medição).

## 5. Desenho

### 5.1 Perfis de unidade

Cada unidade é descrita por um perfil (sugestão: `unidades/<SIGLA>.json` + regras em `.claude/unidades/<sigla>.md`):
- sigla SEI (`SEINFRA/GERCON`), nome, artigo do Regimento, diretoria superior;
- ícone e nome curto para botões (ex.: 💰 GERCON);
- lista de **classificações** e regra de prioridade própria, quando houver;
- **roteiros** por tipo de processo e **modelos** de documento (`modelos/<sigla>/`);
- palavras do Diário Oficial padrão da unidade (hoje `DOM_PALAVRAS_PADRAO` está fixo em GEREST/DIRPPO);
- cabeçalho dos documentos (Prefeitura / SEINFRA / nome da unidade).

O perfil GEREST nasce do que existe hoje, sem mudar comportamento.

**Classificações propostas para a GERCON** (o Gustavo revisa):
1. Orçamento: elaboração a partir de projeto
2. Orçamento: análise/aprovação (art. 22, IX)
3. Orçamento: atualização de data-base / revisão
4. TR / ETP / Projeto Básico / instrução de licitação
5. Licitação: diligência, esclarecimento ou impugnação
6. Licitação: análise de proposta de preços / qualificação técnica
7. Aditivo / reajuste / reequilíbrio / reprogramação
8. Acompanhamento de contrato ou convênio: prazos, obrigações, prestação de contas, agente financeiro (art. 22, IV, VII e VIII). A GERCON **não trata de medição**.
9. Adesão a ata / contratação direta / emergencial
10. Diligência de órgão de controle sobre custos (art. 22, XIII)
11. Não é competência da unidade (encaminhar)
12. Ciência / arquivamento
13. Outros

**Normas da GERCON:** converter para texto (como `normas/biblioteca/`) os documentos de `~/GERCON/20_Legislação` que forem fundamento: Lei 14.133/2021, Decreto 7.983/2013, Súmulas TCU 247/258/259/263/289, Acórdão TCU 2.622/2013 (BDI), Acórdão 1.977/2013 (regime de empreitada), INs do TCMGO e da CGM, Decretos municipais 963 a 967/2022 (contratação integrada e SRP), Lei 9.525 (SRP Goiânia), Manual de Despesa, IN 004/2025 SEFAZ, IN DNIT de reajuste e riscos, Notas Técnicas IBRAOP e o manual do TCU de licitações (5ª ed.). Com isso, um `_como_citar.txt` da unidade.

### 5.2 Coleta por caixa

- A coleta passa a receber a unidade (`sei_caixa.py --unidade GERCON …`), troca o seletor de unidade do SEI antes de ler a caixa e volta para a unidade inicial ao final.
- As pastas ficam separadas por unidade. O formato fica a cargo de quem constrói, desde que `caixa/<data>/` da GEREST continue funcionando (sugestão: `caixa/` = GEREST, como hoje; `caixas/<SIGLA>/<data>/` para as outras; ou migrar com link de compatibilidade).
- Rotina: as caixas entram em sequência nas mesmas janelas de hoje (rápidas 12h/20h, completa 00:00). **Só se coletam caixas que têm pelo menos um usuário ligado** e às quais o login tem acesso. Unidade sem acesso no SEI: avisar o administrador uma vez, sem travar as outras.
- Processo presente em duas caixas: uma pasta por unidade, uma análise por unidade (o mesmo processo pode ser "ciência" na GEREST e "orçamento" na GERCON).

### 5.3 Usuários e unidade ativa

- `usuarios.json`: cada usuário ganha `unidades: [...]`. **Decisão de quem desenhou:** todo usuário atual recebe `["GEREST"]` (é a caixa que ele usa hoje); o campo `gerencia` continua como "local de trabalho" (dado de pessoal, pode ser GERSOV etc.) e **não** define caixa. O administrador acrescenta as outras unidades. O campo `chefia` continua com o significado de hoje.
- **Aprovação de acesso:** o administrador, ao aprovar, escolhe o nível (como hoje) e marca as unidades.
- **Unidade ativa por pessoa** (por chat), gravada em disco: continua valendo depois de reinícios do robô.

### 5.4 Interface no Telegram

- **Uma unidade:** 🏠 Início igual a hoje.
- **Várias unidades:** 🏠 Início abre primeiro a tela "🏢 Em qual caixa você vai trabalhar agora?", com um botão por unidade e o total de processos de cada caixa. A escolha fica valendo até ser trocada.
- O menu e a Caixa mostram sempre **"📍 <SIGLA>"** no topo; o menu e o teclado fixo ganham **🔁 Trocar caixa**.
- Caixa, Painel, filtros (inclusive ⚖️), Buscar, relatórios, Desempenho, Diário e Redigir seguem a unidade ativa.
- Processo aberto de outra caixa (link `/p_…`, busca, aviso): o cartão diz a unidade dele e oferece **"Trabalhar como <SIGLA>"**, sem mudar a unidade ativa.
- **Avisos:** quem tem várias unidades recebe os de todas, cada um com o prefixo da unidade (ex.: "💰 GERCON · 🆕 …"). Tocar no aviso abre o cartão como essa unidade.

### 5.5 Análise e redação por unidade

- A instrução para o Claude passa a dizer qual é "a unidade" da análise e aponta as regras da unidade (`.claude/unidades/<sigla>.md`): competência pelo artigo próprio, classificações, roteiros, modelos e o que nunca é fundamento naquela unidade. Por exemplo, a regra "orçamento fora das análises" é da GEREST e **não vale** para a GERCON.
- `analise.json` ganha o campo `"unidade"`. Os campos `competencia_gerest` e `documento_gerest` continuam como nomes técnicos ("competência da unidade" e "documento da unidade"), para não quebrar o histórico; o texto mostrado ao usuário usa a sigla da unidade.
- As minutas usam o cabeçalho, os modelos e o estilo da unidade ativa (ou da escolhida em "Trabalhar como").
- A **DIRPPO**, nesta fase, faz a análise normal e diz, item por item, qual gerência responde cada parte. O despacho consolidado da diretoria fica como próximo passo.

### 5.6 Módulo de orçamento (fase 2)

**Tabelas de referência (download automático):**
- **SINAPI:** arquivo mensal em `https://www.caixa.gov.br/Downloads/sinapi-relatorios-mensais/SINAPI-AAAA-MM-formato-xlsx.zip`. O mais recente em 06/11/2026 era 2026-09. O site exige cookie: abrir antes a página de downloads com um "cookie jar".
- **GOINFRA:** site WordPress; a busca (`/goinfra/?s=tabela` ou a API `wp-json`) lista as tabelas novas ("Tabela 336 com desoneração – abril de 2026"). Os XLS ficam em `/goinfra/wp-content/uploads/sites/77/tabela-de-composicao/<N>/Custo_Referencial_de_Servicos.xls` (+ `Material.xls`, `Mao_de_obra.xls`). Com e sem desoneração são números diferentes.
- **SICRO (DNIT)** e **ANP** (preço de betuminosos): a localizar. O SICRO é a tabela base das planilhas da Rua da Divisa.
- Guardar por fonte e mês; consulta por código e por descrição; avisar quando sair um mês novo.

**Formato das planilhas da GERCON** (Rua da Divisa R03, 18 abas): RESUMO (com o quadro "TABELAS REFERENCIAIS" de fonte e mês, BDI cheio e reduzido); abas por disciplina (PREL, PAV, GAP, INT, PROJETO EXECUTIVO) com ITEM, TABELA, CÓD, DESCRIÇÃO, UN, DT, QUANT., unitário, unitário com BDI, parcial, total e **MEMÓRIA DE CÁLCULO**; abas de levantamento (L PAV, L GAP…); COMPOSIÇÕES próprias (CP nn, com insumos SICRO/SINAPI); MAPA DE COTAÇÃO (3 fornecedores, média); BDI (Acórdão TCU 2.622/2013: 22,00% e 18,98% reduzido); CRONOGRAMA; EVENTOGRAMA; ABC. Orçamento onerado e desonerado em arquivos separados, com a declaração de vantajosidade.

**Funções:**
1. **Conferir uma planilha recebida:** códigos e preços contra a tabela e o mês declarados, BDI pela fórmula e pelos limites do TCU, encargos, soma das composições, coerência entre abas e entre o onerado e o desonerado, valor igual em todas as peças, cotações com no máximo 6 meses (art. 23 e IN 001/2022-SEMAD).
2. **Atualizar a data-base (revisão R+1):** baixar as tabelas novas, trocar os preços pelo mesmo código, recalcular composições, BDI, resumo, cronograma e ABC, gerar a revisão em `.xlsx` mantendo abas, fórmulas e formatação, e redigir a justificativa do preço referencial e as declarações. Itens sem correspondência na tabela nova ou cotações vencidas ficam numa lista para o servidor.
3. **Montar orçamento a partir do projeto** (alimenta a fase 3): levantar quantitativos dos PDFs, DWGs e memoriais (reaproveitando a leitura de projetos da GEREST) e gerar a memória de cálculo e a planilha no formato acima. Todo quantitativo indica a origem (prancha, tabela, cálculo).

### 5.7 Módulo de licitação (fase 3)

**Quando a licitação nasce na unidade** (ponto de partida: o projeto aprovado), o robô monta a instrução na ordem usada na Rua da Divisa e na João Leite:
0. Memorando de autorização
1. DFD
2. ETP (art. 18, § 1º, da Lei 14.133)
3. Projeto Básico, a partir do padrão REV08
4. Requisitos BIM, quando couber
5. Mapa e Matriz de Riscos (modelo DNIT, como nas duas obras)
6. Índices de reajustamento
7. Orçamento e anexos: onerado/desonerado, memória de cálculo, cotações, encargos sociais, materiais betuminosos, justificativa do preço referencial, declarações de compatibilidade e de vantajosidade, ART do orçamento
8. Checklists exigidos (SEFAZ, CGM, dispensa/ARP quando couber)

**Pré-parecer:** antes de a instrução sair da unidade, o robô confere tudo contra o **banco de exigências** e entrega uma lista de "o que a PGM, a SEMAD ou o controle vão cobrar e ainda falta". Exemplos já conhecidos: valor igual em todas as peças; data do orçamento estimado na minuta do contrato; contemporaneidade das cotações; índices do art. 69 definidos e justificados; custo do projeto executivo na planilha quando a contratada o elabora; atestado de compatibilidade do projeto com o estágio físico da obra; licença ambiental vigente; situação das desapropriações e frentes liberadas, com a matriz de riscos coerente; deliberação do Comitê de Gastos; garantia de proposta definida no edital; prazo de garantia da obra; prazo para início dos serviços.

**Quando a licitação chega** (diligência, esclarecimento, impugnação, proposta de licitante): o robô reconhece a fase, faz a parte da GERCON (resposta item por item, como na minuta da João Leite; análise de proposta e de qualificação técnica) e diz quais peças precisam de nova revisão.

**Banco de exigências (aprendizado):** cada item de diligência respondido vira um registro com o texto da exigência, o órgão (PGM, SEMAD/GERELA, CGM, TCM, SEFAZ, Comitê de Gastos, MP), o processo e o documento de origem, o fundamento citado, a resposta que resolveu e a peça alterada. O banco alimenta o pré-parecer e sugere respostas já usadas. Pode nascer populado com as diligências da João Leite e da Rua da Divisa (pastas "Diligência PGM", "Atendimento GERELA 2025/2026", Parecer PGM), e com mais casos quando chegarem os processos de `~/Processos`.

## 6. Fases e entregas

1. **Fase 1, multiunidade + perfil GERCON:** perfis; cadastro com unidades; unidade ativa; seleção de caixa, 📍 e 🔁; avisos por unidade; coleta com `--unidade`; análise e redação por unidade; perfil GERCON (classificações, regras, modelos, normas convertidas); estrutura da GERAAM e da DIRPPO. Testável com a GEREST real e com a GERCON montada a partir dos processos já coletados (23.18.000001744-2, 26.18.000001400-8, 25.18.000003075-0), antes do acesso no SEI.
2. **Fase 2, orçamento:** tabelas automáticas; conferência; revisão R+1 em `.xlsx`; montagem de orçamento a partir do projeto.
3. **Fase 3, licitação:** instrução documental (texto no SEI + minuta no Telegram); pré-parecer; banco de exigências; fases do certame.

**Decisões de quem desenhou (o Gustavo pode mudar):**
- O plano detalha a fase 1 por inteiro; as fases 2 e 3 entram como esboço e ganham plano próprio quando a 1 estiver pronta (SICRO/ANP ainda a localizar).
- O banco de exigências nasce das pastas locais (`~/23.18.000001744-2_Av. João Leite`, `~/Processos/…`) e dos processos coletados; depois é alimentado por toda diligência que aparecer numa caixa coletada (documento de diligência detectado na análise), tenha a resposta sido feita pelo robô ou direto no SEI.

## 7. O que fica para quem constrói

- O layout das pastas por unidade e a migração, desde que nada da GEREST quebre.
- Como a instrução do Claude recebe as regras da unidade, respeitando a proteção do `.claude/` e o `atualizar_claude_md.py`.
- O formato do armazenamento das tabelas e do banco de exigências.
- A biblioteca para gravar `.xlsx` (openpyxl já está instalada). A conversão `.xls` → `.xlsx` (e de volta, se preciso) é pelo LibreOffice em modo sem tela (`soffice --headless --convert-to`); a instalação precisa de `sudo apt install libreoffice-calc`, que o Gustavo roda.
- Ícones, textos dos botões e da tela de seleção.
- Testes: os `tests/` existentes devem continuar passando, e cada parte nova traz o seu teste.
