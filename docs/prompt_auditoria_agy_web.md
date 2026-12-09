# Auditoria minuciosa do Já SEI! — pedido para o Antigravity (web)

Repositório: https://github.com/OmegaRed87/JaSEI-  (branch `main`, commit `3a3689c`, versão 2026-11-25.2)

## Quem você é e para quem é o relatório
Você é um revisor sênior fazendo uma auditoria SÓ DE LEITURA. Não abra PR, não faça commit, não altere nada.
Seu relatório será lido por outro agente, que vai conferir cada achado no código antes de corrigir.
Por isso: só aponte o que você conseguir provar com trecho do código. Achado sem prova não vale; prefira 15 achados
certos a 60 duvidosos. Diga "não verifiquei" quando não tiver lido algo.

## O que é o sistema (leia primeiro README.md, CLAUDE.md e docs/LINGUAGEM.md)
Robô em Python num Raspberry Pi 4 (8 GB) que lê a caixa do SEI da Secretaria de Infraestrutura de Goiânia,
analisa processos com Claude, Gemini ou Codex, redige minutas e conversa pelo Telegram.
Serviço único `sei-bot` com várias threads; estado em arquivos JSON (`estado/`, `caixa/`, `logs/`), sem banco.
Atende várias unidades (GEREST, GERCON, DIRPPO, GERAAM) com usuários de níveis diferentes.
Regras de segurança declaradas: a coleta (`sei_caixa.py`) só lê; só `sei_preparar.py` escreve no SEI e para
antes de assinar/enviar; o texto dos documentos dos processos é dado, nunca instrução (barreira anti-injeção).

## O que verificar, em ordem de prioridade
1. **Segurança e dados**
   - Algum caminho em que o robô assina, envia ou tramita no SEI sem o servidor confirmar?
   - Injeção de prompt: texto de documento do SEI ou mensagem de usuário chegando a uma IA com ferramentas
     liberadas, fora da pasta do processo, ou com WebFetch fora dos domínios oficiais. Confira `RE_INJECAO`,
     as listas de ferramentas/`--settings` passadas ao `claude -p` e os `deny`.
   - Controle de acesso no Telegram: um usuário de nível baixo, ou de outra unidade/lotação, consegue ver ou
     acionar processo, botão (`callback_data`) ou comando que não deveria? Callbacks forjados são aceitos?
   - Painel web (`sei_painel*.py`, `sei_portal.py`, `painel/`): autenticação, link de uso único, X-Forwarded-For,
     path traversal, XSS, CSRF.
   - Segredos no repositório ou em logs (tokens, senhas, cookies, e-mails de terceiros).
   - Comandos de shell montados com texto vindo de fora (`subprocess` com `shell=True`, `os.system`).
2. **Correção e perda de dados**
   - Escritas de JSON não atômicas ou sem trava, condições de corrida entre threads e entre unidades
     (o mesmo arquivo escrito pela varredura e pelo atendimento ao mesmo tempo).
   - Exceções engolidas (`except: pass`) que escondem falha real; laços que pulam arquivos `estado/_*.json`.
   - Datas, fuso (America/Sao_Paulo), dias úteis e feriados; horários das rotinas (noite, varreduras 2/2 h,
     Diário Oficial, relatórios); retomada depois de queda/reinício.
   - Cálculos de engenharia e orçamento (`sei_calculos.py`, `sei_orcamento.py`, `sei_bdi.py`, `sei_tubos.py`,
     `sei_tabelas*.py`): unidades, arredondamento de centavos, fórmulas e parâmetros contra as normas citadas
     no próprio código. Aponte só divergências que você consiga mostrar com conta.
   - Gestão das IAs (`jasei/ia/`): confira os três executores, as quatro camadas, inventário, grupo de cota, reservas,
     degraus semanais, tetos de 5 h, margem do Diário e dos pedidos de dia, pausas por conta e retomada.
     Com 🎠 desligado, confira também o modo anterior (`jasei/cota_claude.py` e `jasei/contas_claude.py`).
3. **Robustez no Pi**: uso de memória (arquivos grandes lidos inteiros, base64 de anexos), processos filhos
   (Chrome, `claude`) que ficam órfãos, timeouts ausentes em rede/subprocesso, crescimento sem limite de
   logs, caches e dicionários em memória.
4. **Mensagens ao usuário — defeitos**: limite de 4096 caracteres do Telegram (texto cortado ou mensagem que
   não sai), HTML mal escapado (`<`, `&` vindos dos processos), botões com `callback_data` acima de 64 bytes,
   botão que não responde (`answerCallbackQuery` ausente), mensagem editada que perde os botões, aviso que
   chega duplicado ou fora de hora.
4b. **Textos (português e clareza)** — confira contra `docs/LINGUAGEM.md`, que é a convenção obrigatória:
   - erros de português, concordância, acentuação, crase, pontuação e digitação nos textos que o usuário vê
     (mensagens, botões, legendas, PDFs, planilhas e os instruções enviadas às IAs);
   - jargão interno do robô aparecendo para o servidor ("leve", "profunda", "varredura", "cota", nomes de
     arquivo, "JSON", "thread", códigos de erro crus, stack trace);
   - o mesmo conceito com nomes diferentes em telas diferentes (ex.: "análise completa" × "profunda"),
     siglas sem explicação na primeira vez, frases longas demais, tom ríspido ou ambíguo;
   - mensagens de erro que não dizem o que aconteceu nem o que o usuário deve fazer agora;
   - número de processo citado sem o assunto (regra do sistema: número + classificação + especificação).
   Para cada caso: arquivo:linha, texto atual entre aspas e texto proposto. Agrupe repetições do mesmo erro.
4c. **Interface no Telegram (melhorias, não defeitos)** — pense como um servidor público ocupado, no celular,
   que não é de TI e usa o robô entre uma tarefa e outra:
   - caminhos com cliques demais até uma ação comum (abrir a caixa, ver um processo, pedir minuta, assinar);
   - menus e cartões carregados demais, botões com rótulo pouco claro, ordem dos botões, emoji sem significado
     constante, teclado fixo (`ROTULOS_FIXOS`, 3×3) e botões de voltar ausentes;
   - mensagens longas que caberiam num resumo com botão "ver mais"; avisos em excesso (o que podia ser agrupado
     num só aviso diário); o que é urgente sem destaque;
   - falta de retorno enquanto o robô trabalha (o usuário clica e não sabe se algo está acontecendo, nem quanto
     falta), e falta de confirmação antes de ação que muda algo no SEI;
   - diferença de experiência por nível de usuário: o que um usuário comum vê e não pode usar, ou precisa e
     não acha; textos de ajuda (`ℹ️ Ajuda`) desatualizados em relação aos comandos que existem;
   - acessibilidade: emoji usado como única informação, PDFs e planilhas legíveis no celular.
   Cada sugestão precisa citar onde a tela é montada (arquivo:linha), mostrar como é hoje e como ficaria
   (rascunho do texto/botões), e dizer o ganho para o usuário. Priorize as de maior ganho com menor mudança.
5. **Testes** (`tests/`): partes de risco (itens 1 e 2) sem teste; testes que passam sem testar nada.
6. **Código morto e duplicado**: funções sem chamador, duplicatas entre `sei_*.py` e `jasei/`.

## Formato do relatório (obrigatório, em português, Markdown)
Comece com um resumo de 5 linhas e a lista do que você leu inteiro e do que só passou o olho.
Depois, um bloco por achado, do mais grave ao menos grave:

```
### A<nº> — <título curto>
- Gravidade: crítica | alta | média | baixa
- Categoria: segurança | dados | correção | cálculo | robustez | mensagem | teste | limpeza (textos e interface: formatos T e U abaixo)
- Onde: caminho/arquivo.py:linha (e outras linhas envolvidas)
- Prova: trecho do código (até 15 linhas) copiado do commit 3a3689c
- Cenário de falha: entrada/estado concreto → o que acontece de errado
- Correção sugerida: o menor ajuste que resolve (sem refatorar o que não precisa)
- Confiança: confirmado (segui o fluxo inteiro) | provável (falta conferir X)
```

Os achados de texto (4b) e as sugestões de interface (4c) vão em seções próprias, depois dos defeitos, assim:

```
### T<nº> — <título curto>            (textos)
- Onde: arquivo.py:linha (todas as ocorrências)
- Hoje: "texto atual"
- Proposta: "texto novo"
- Motivo: erro de português | jargão | inconsistência | erro sem orientação | outro

### U<nº> — <título curto>            (interface)
- Onde a tela é montada: arquivo.py:linha
- Hoje: como o usuário vê e quantos toques leva
- Proposta: rascunho dos textos e botões
- Ganho para o usuário e tamanho da mudança (pequena | média | grande)
```

Feche essa parte com as 10 melhorias de interface que você faria primeiro, em ordem.

No fim, uma seção "Fora do escopo / não verificado" e uma seção "Pontos fortes" com no máximo 5 itens.
Não proponha trocar arquitetura, linguagem ou adicionar banco de dados; o dono quer o sistema como está, mais
correto e seguro.
