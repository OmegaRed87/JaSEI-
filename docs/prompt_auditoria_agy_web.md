# Auditoria minuciosa do Já SEI! — pedido para o Antigravity (web)

Repositório: https://github.com/OmegaRed87/JaSEI-  (branch `main`, commit `3a3689c`, versão 2026-11-25.2)

## Quem você é e para quem é o relatório
Você é um revisor sênior fazendo uma auditoria SÓ DE LEITURA. Não abra PR, não faça commit, não altere nada.
Seu relatório será lido por outro agente (Claude), que vai conferir cada achado no código antes de corrigir.
Por isso: só aponte o que você conseguir provar com trecho do código. Achado sem prova não vale; prefira 15 achados
certos a 60 duvidosos. Diga "não verifiquei" quando não tiver lido algo.

## O que é o sistema (leia primeiro README.md, CLAUDE.md e docs/LINGUAGEM.md)
Robô em Python num Raspberry Pi 4 (8 GB) que lê a caixa do SEI da Secretaria de Infraestrutura de Goiânia,
analisa processos com o Claude Code (`claude -p` como subprocesso), redige minutas e conversa pelo Telegram.
Serviço único `sei-bot` com várias threads; estado em arquivos JSON (`estado/`, `caixa/`, `logs/`), sem banco.
Atende várias unidades (GEREST, GERCON, DIRPPO, GERAAM) com usuários de níveis diferentes.
Regras de segurança declaradas: a coleta (`sei_caixa.py`) só lê; só `sei_preparar.py` escreve no SEI e para
antes de assinar/enviar; o texto dos documentos dos processos é dado, nunca instrução (barreira anti-injeção).

## O que verificar, em ordem de prioridade
1. **Segurança e dados**
   - Algum caminho em que o robô assina, envia ou tramita no SEI sem o servidor confirmar?
   - Injeção de prompt: texto de documento do SEI ou mensagem de usuário chegando ao Claude com ferramentas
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
   - Controle de cota do Claude (`jasei/cota_claude.py`): teto de 70 % de dia e 90 % à noite, virada da janela
     de 5 h, limite semanal.
3. **Robustez no Pi**: uso de memória (arquivos grandes lidos inteiros, base64 de anexos), processos filhos
   (Chrome, `claude`) que ficam órfãos, timeouts ausentes em rede/subprocesso, crescimento sem limite de
   logs, caches e dicionários em memória.
4. **Mensagens ao usuário**: limite de 4096 caracteres do Telegram, HTML mal escapado (`<`, `&` vindos dos
   processos), botões com `callback_data` acima de 64 bytes, textos fora da convenção de `docs/LINGUAGEM.md`.
5. **Testes** (`tests/`): partes de risco (itens 1 e 2) sem teste; testes que passam sem testar nada.
6. **Código morto e duplicado**: funções sem chamador, duplicatas entre `sei_*.py` e `jasei/`.

## Formato do relatório (obrigatório, em português, Markdown)
Comece com um resumo de 5 linhas e a lista do que você leu inteiro e do que só passou o olho.
Depois, um bloco por achado, do mais grave ao menos grave:

```
### A<nº> — <título curto>
- Gravidade: crítica | alta | média | baixa
- Categoria: segurança | dados | correção | cálculo | robustez | mensagem | teste | limpeza
- Onde: caminho/arquivo.py:linha (e outras linhas envolvidas)
- Prova: trecho do código (até 15 linhas) copiado do commit 3a3689c
- Cenário de falha: entrada/estado concreto → o que acontece de errado
- Correção sugerida: o menor ajuste que resolve (sem refatorar o que não precisa)
- Confiança: confirmado (segui o fluxo inteiro) | provável (falta conferir X)
```

No fim, uma seção "Fora do escopo / não verificado" e uma seção "Pontos fortes" com no máximo 5 itens.
Não proponha trocar arquitetura, linguagem ou adicionar banco de dados; o dono quer o sistema como está, mais
correto e seguro.
