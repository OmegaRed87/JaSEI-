# Já SEI! • revisão 2026-12-20.1

Implementação da [revisão geral de 19/12](revisao_jasei_2026-12-19.md) sobre a versão 2026-12-18.5. A comparação local usa a base Git `11fe3afc` e os dados disponíveis em 20/12/2026, no horário de Brasília.

## O que muda para quem usa

- **Caixa.** Lista, cartão, planilha e painel usam a mesma leitura do processo. O responsável da listagem prevalece sobre uma atribuição antiga do histórico. Leituras incompletas ficam identificadas. O painel exclui travas e recibos da contagem de minutas e respeita o recorte de acesso.
- **Coleta.** Mudanças ambíguas de ordem, idade da coleta e texto novo de OCR podem reabrir uma leitura. A coleta completa registra o progresso separado do último fechamento. Uma lista incompleta continua impedindo a confirmação de saídas. O resumo em `/status` ajuda a identificar interrupções.
- **Fila e distribuição.** Saídas registradas ficam suspensas. A triagem e as entregas parciais não encerram o pedido de leitura completa. Sugestões de distribuição preservam as escolhas manuais e os itens pulados. A busca de pastas relacionadas conta uma única pista quando duas expressões identificam o mesmo lugar.
- **Assinatura.** Uma prévia obtida do SEI vale por dez minutos e só para o operador, unidade, processo, documento e versão apresentados. O texto, o acesso e os dados do assinante são conferidos de novo antes da ação. A posição na árvore pode mudar. Se o documento não puder ser identificado de forma única, o fluxo para.
- **Minutas.** A prévia, o HTML, a avaliação de conformidade, as evidências e a aprovação precisam corresponder à mesma versão. A confirmação de criação vale por quinze minutos. Uma edição pode exigir nova aprovação. Minutas já vinculadas ao SEI conservam o vínculo.
- **Anexos e gravações.** Telegram e portal compartilham as regras de nível de acesso. Uma escolha ambígua exige conferência. Arquivos removidos permanecem fora do conjunto confirmado. O aplicativo registra a tentativa de criação antes do clique e usa recibos para evitar repetição automática. Se a confirmação do SEI for inconclusiva, confira diretamente o processo antes de qualquer nova tentativa.

Reabra as prévias e aprovações antigas. A confirmação de assinatura fica em memória e expira também ao reiniciar o bot. A conferência de um anexo no SEI usa a árvore e os identificadores disponíveis. Não houve validação por download e comparação integral dos arquivos enviados.

## Caixa e fila medidas no acervo local

Na comparação feita entre 10h34 e 10h35, as duas versões encontraram os mesmos 1.162 pares de unidade e processo. Foram comparáveis 1.138. Outros 24 estavam sem visualização em pelo menos uma versão. A nova lista incluiu ainda dois registros sem visualização da DIRPPO, presentes na ordem e no estado ativo, sem saída registrada.

| Divergências da lista em relação ao cartão da própria versão | Antes | Revisão |
|---|---:|---:|
| Responsável | 184 | 0 |
| Pedido | 109 | 0 |
| Classificação | 21 | 0 |
| Prioridade | 13 | 0 |

O teste do filtro **Atribuídos a mim** usou a matrícula indicada em cada cartão elegível. A lista anterior recuperou 322 de 506 correspondências. A revisão recuperou 506 de 506. Em 11 pares pelo menos um campo do próprio cartão mudou. A medida verifica a coerência entre interfaces. Para confirmar a situação oficial do processo ainda é preciso consultar o SEI.

| Unidade | Inscrições na fila | Ativas | Suspensas por saída | Última coleta completa registrada |
|---|---:|---:|---:|---|
| GEREST | 0 | 0 | 0 | 19/12 às 23h23 |
| GERCON | 3 | 3 | 0 | 19/12 às 23h51 |
| GERAAM | 2 | 2 | 0 | 20/12 às 00h13 |
| DIRPPO | 421 | 236 | 185 | 20/12 às 04h57 |
| **Total** | **426** | **241** | **185** | |

Nenhum item ativo tinha saída confirmada. Entre os ativos, 37 tinham prioridade alta e 228 aguardavam havia mais de 48 horas. A existência de fila antiga continua sendo um ponto de atenção. Estes totais são uma fotografia dos registros lidos, sem exclusão nem alteração da fila de trabalho.

## IA e qualidade

O robô valida a entrega de cada provedor segundo a tarefa, a unidade, o processo, os campos obrigatórios e a versão das entradas. Preserva a leitura anterior quando a candidata falha. A revisão processual isolada passa a usar a raiz da área de trabalho para `revisao.json`. A escolha de camada considera os dados do caso. A triagem isolada deixa de copiar os demais processos. Na análise mais profunda a pesquisa de processos relacionados continua disponível. Revisões humanas só são reaproveitadas com evidências compatíveis.

### Volume de cópias na triagem

Às 11h04, medi o tamanho dos arquivos que a preparação isolada anterior selecionaria de outros processos da mesma unidade. A cada processo ativo considerado como alvo, somei os arquivos disponíveis dos demais, inclusive os que já saíram. Excluí o mapa da caixa e os arquivos do próprio processo. A revisão dispensa essas cópias na triagem isolada.

| Unidade | Alvos considerados | Mediana de arquivos evitados por triagem | Mediana de volume evitado |
|---|---:|---:|---:|
| GEREST | 621 | 2.467 | 32,30 MiB |
| GERCON | 77 | 359 | 8,89 MiB |
| GERAAM | 113 | 602 | 9,13 MiB |
| DIRPPO | 353 | 2.479 | 35,16 MiB |

São tamanhos lógicos calculados pelo inventário do disco. A medição não permite inferir o número de tokens que os modelos leram ou o tempo de processamento poupado.

### Consultas de cota e avaliação

A revisão começa em **Observar**, em **/ia → Consultas da fila**. O administrador pode escolher **Economizar** ou **Padrão anterior**. Os tetos de cota permanecem os mesmos. Em 448 cenários simulados por modo, as consultas automáticas passaram de 232 para 152 com **Economizar**, uma redução de 34,5%. Os três modos mantiveram as 80 consultas interativas e as mesmas decisões da simulação. A economia real ainda precisa ser medida. Compare a espera dos usuários, as entregas válidas, as urgências e as consultas por entrega antes de ativar a economia de forma contínua.

De 15 a 18/12 houve 701 registros de chamadas e 590 comparações de consumo utilizáveis. Em 76 dessas comparações o consumo na janela de cinco horas superou a previsão. Em 466 a leitura semanal ficou inalterada. A resolução do provedor pode esconder pequenas variações. Os registros rotativos podem cobrir apenas parte de um intervalo.

O gabarito registra a versão dos arquivos e da referência, separa competência e destinatário e inclui falhas no custo e no tempo por entrega válida. No acervo antigo, o critério atual encontrou 25 entregas válidas em 26 tentativas do Codex e 10 em 26 do agy2. Essas taxas medem entrega e estrutura. Os 26 casos antigos não têm versões de entrada registradas, 22 são da GEREST e nenhum é da GERCON. A amostra não permite escolher um vencedor por qualidade. Uma comparação futura deve incluir as quatro unidades e os mesmos casos em cada modelo.

## Como testar com segurança

1. Abra `/status` e confira unidade, última varredura e fila. Abra `/caixa`, use **Atribuídos a mim** e compare o responsável, o pedido e a prioridade com o cartão e a caixa oficial.
2. Em `/minutas`, confira a prévia de um rascunho de teste. Confira se uma edição pede nova aprovação. Pare antes de criar ou enviar qualquer documento.
3. Se houver um documento apropriado e acesso autorizado, abra a prévia de assinatura, confira a identificação e o texto e toque em **Cancelar**. Não informe senha ou confirme assinatura durante este teste.
4. Como administrador, abra `/ia → Consultas da fila` e confira o modo **Observar**. Monitore a espera e as entregas antes de considerar uma troca de modo.

Para repetir os testes e consultar as métricas locais, na pasta do aplicativo, use

```bash
~/sei-venv/bin/python -I -B ferramentas/testar_isolado.py
~/sei-venv/bin/python -I -B ferramentas/gabarito.py avaliar --somente-leitura
~/sei-venv/bin/python -I -B ferramentas/medir_ia.py 2026-12-20 2026-12-20
sha256sum -c --quiet .manifesto_instalacao
```

## Validação da revisão

**Todos os 3.207 casos passaram.** A execução em um processo foi interrompida por um sinal de encerramento. A repetição cobriu os 311 módulos em dois blocos isolados de 2.089 e 1.118 casos. O primeiro concluiu em 626,970 segundos e o segundo em 693,837 segundos. Dos 3.207 casos identificados de forma independente, 3.187 passaram nesses blocos e 20 ficaram para conferência complementar. Os registros foram comparados pelos identificadores, sem repetição ou omissão. A cópia de teste usou Telegram fictício.

Os 20 testes que dependem de arquivos locais passaram em uma rodada separada de 348,749 segundos, com cópias de tabelas, de capturas do SEI e de exemplos de leitura. A simulação do bot abriu `/status`, `/caixa`, `/minutas` e `/ia`, acessou o menu de consultas e alternou entre os três modos sem acesso externo.

A navegação e os cliques de confirmação foram simulados. Não foram enviados casos a modelos nem praticados atos reais no SEI durante os testes da revisão. O serviço da versão anterior continuou executando a rotina normal do computador.

O instalador verifica a versão da base, preserva mudanças locais, aguarda os serviços ficarem livres e faz uma cópia em `backup/AAAAMMDD-HHMMSS/`. O arquivo `.mapa-revisao.json` identifica arquivos anteriores e novos, permissões e resumos de integridade. O ensaio de recuperação confirmou a restauração em três situações. Foram simuladas uma interrupção após a 48ª troca, a reversão após as 97 substituições e uma falha ao iniciar os serviços. Uma recuperação manual exige conferir alterações posteriores e restaurar apenas o pacote correspondente com os três serviços parados. Os dados operacionais permanecem separados do código.

A regra de exclusão do Git cobre `unidades/*/medicoes/`. Os dois JSON operacionais recebem cópias privadas fora da árvore do aplicativo. A troca de versão não elimina os dados já presentes no histórico do Git.
