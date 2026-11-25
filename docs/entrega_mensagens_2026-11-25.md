# Entrega de mensagens do Já SEI! — 25/11/2026

Versão **2026-11-25.1** no ramo `melhoria-mensagens`. Foi mantida a recuperação da especificação a partir de outra leitura ou do pedido da análise e o reconhecimento dos dois formatos de número do SEI. Nas amostras, `{identificação}` representa `<b>{número}</b> - {classificação} - {especificação}` no Telegram. Nos PDFs, o número também fica em negrito.

## CODEX

| Item | Antes → depois |
| --- | --- |
| 1 | A leitura incompleta podia mostrar só a classificação → `{identificação}`, seguida de `Objeto identificado na análise.` ou `Especificação da última leitura disponível.` conforme a origem. Na identificação de processos conhecidos, campos ausentes aparecem como `Classificação indisponível` e `Especificação indisponível`. Se o histórico falhou e o objeto segue desconhecido, aparece `Não consegui ler o histórico do SEI.` A classificação e a especificação têm limites próprios no Telegram. |
| 2 | Uma descrição semelhante na mesma linha podia impedir o complemento ou deixá-lo em negrito → cada citação é verificada no seu ponto da linha e o complemento vem depois do fechamento do negrito ou do código. Os processos com um ou dois dígitos no segundo grupo seguem a mesma apresentação. |
| 3 | Lista de números e até oito botões → cada saída recebe a identificação, `Conformidade entre os itens verificáveis · {c} %`, `Itens que pude verificar · {v} %` e o botão `🔎 Ver revisão`. Medida ausente aparece como `Sem dados`. |
| 4 | Quatro números separados por vírgula → `⚠️ Saídas a confirmar no SEI`, `A lista da caixa indica {N} saídas. Não encontrei o registro de envio no histórico.` e um processo por item. Quando a lista é abreviada, termina com `… e mais N`. A instrução de acesso ao PDF fica no fim do relatório automático. |
| 5 | Número no título, conclusão depois dos eixos → `📤 Revisão da saída`, identificação, `Destino · {unidade}` ou `Concluído na {unidade}`, conclusão e primeira recomendação quando disponíveis. `Detalhes da revisão` recolhe medidas, tramitação, eixos e comentários. O arquivo começa com `# Revisão da saída` e identificação completa no contexto de saída. |
| 6 | Assunto separado do número por detalhes da movimentação → identificação na primeira linha e `Enviado para {unidade} por {servidor} · {avaliação}` ou `Concluído na {unidade} · {avaliação}` abaixo. Uma saída inferida aparece como `Saída a confirmar no SEI`. |
| 7 | Cartão da saída abria com número e descrição abreviada separados → `📤 Saída da unidade`, identificação, `Enviado para {destino} em {data} às {hora}` quando confirmado, `Motivo registrado · {motivo}` quando disponível e `Tramitação e documentos` recolhido. |
| 8 | PDF diário separava `Processo` e `Assunto` → coluna única `Processo e assunto`, com identificação também nas listas de sobrestamentos, retomadas e aprovações. |
| 10 | PDFs cortavam ou repetiam assuntos e citavam relacionados só pelo número → `Processo e assunto` com quebra natural nas tabelas, identificação nos pontos de atenção e um item por referência relacionada com `Situação · {situação}`. |
| 11 | Prazos no fim → `📊 Relatório diário · {unidade} · {data}`, `{N} entradas · {N} saídas` e `Atenção hoje` antes dos grupos de movimentações. |
| 12 | Ícone e atalho ao lado de cada número → `📤 Saídas da unidade ({N})`, identificação por item e `Para {destino} · {data e hora} · /p_…` abaixo. O documento e o motivo ficam no mesmo detalhe e o aviso diz `⚠️ Saída sem documento oficial da unidade`. |
| 14 | Acompanhamento encerrado e histórico indisponível em listas por vírgula → `✖️ Acompanhamento encerrado` e `⚠️ Histórico indisponível` com um processo por linha. O aviso pede `Confira o número e se você consegue abrir o processo no SEI.` |
| 15 | Legenda e capa citavam só o número → `📐 Conferência técnica`, identificação e `{ok} conferem · {nc} não conferem · {at} pedem atenção · {nv} sem dados para verificar` na legenda. A capa traz a identificação por extenso. |
| 17 | Aviso de geração ficava no chat e erro exibia detalhe bruto → quando o arquivo chega, o aviso passa a `✅ Conferência técnica pronta. O PDF está abaixo.` Se falhar, vira `⚠️ Relatório técnico indisponível`, identificação e `Tente gerar o PDF de novo pelo cartão do processo. Se o problema continuar, avise o administrador.` |
| 18 | Resultado dizia `subiram` e repetia uma linha por unidade sem alteração → `✅ Verificação de movimentações concluída`, linhas com `{unidade} · {N} entradas · {N} processos mudaram de posição na caixa · {N} saídas` e `Sem mudanças · {unidades}` ao final. |

## ANTIGRAVITY

| Item | Antes → depois |
| --- | --- |
| 1 | `📄 Cartão` trocava o teclado na própria mensagem → abre o cartão pelo callback `pc:` na conferência de cálculos e de medição. `🧮 Conferência dos cálculos` e `📏 Conferência da medição` trazem a identificação na linha seguinte. A planilha chega com `📊 Conferência dos cálculos · {número} - {classificação} - {especificação}`. |
| 2 | Listas por vírgula e até seis pares de avisos e cartões → `Entradas ({N})`, `Mudaram de posição na caixa ({N})` e `Saídas ({N})` com um processo por item. Se houver triagem pronta, o fechamento diz `Triagem inicial pronta · estudo completo na rotina da noite.` Um processo abre direto. Para vários, `📄 Cartões dos processos` oferece um índice numerado com botões de cartão pelo assunto curto. |
| 4 | Cadastro por vírgula e comando no início de cada item → `📌 Acompanhamento atualizado ({N})`, com `Já lidos no SEI` e `Aguardando primeira leitura no SEI`. Painel e novidades mostram a identificação primeiro e o atalho na linha abaixo. Processos sem registro aparecem pelo número. |
| 5 | Relacionados e processos de pessoal no Início citavam números isolados → `↳ Relacionado · {identificação}` e `Situação · {situação} · {motivo} · /p_…`. No Início, a linha com o tipo, o nome e o período é seguida por `Processo · {identificação}`. |
| 6 | Assunto só entrava depois de montar as mensagens → Painel, Gargalos, Reunião e Prazos já montam `• {identificação}` e `{detalhe} · {responsável} · /p_…`. A pauta admite até cinco itens por grupo, com limite de tamanho e `… e mais N`. |
| 7 | Mensal do servidor cortava antes da inclusão do assunto → `Respostas que pedem atenção` lista cada processo identificado e `{ponto} · /p_…` na linha seguinte. Os blocos entram inteiros em mensagens de até 3.500 caracteres. |
| 8 | `há 5 d`, `desde a coleta anterior` e detalhes omitidos em silêncio → `há 5 dias`, `desde a última leitura no SEI` e `Parte dos detalhes (como pedidos anteriores) não coube nesta mensagem. Toque em 📋 Completo para ver tudo.` quando aqueles blocos não cabem. |
| 12 | Minutas apareciam apenas nos botões → lista numerada com identificação, `{situação} · {tipo}` e botão com o ícone inteiro, número, tipo e objeto abreviado. |
| 13 | Código, saída técnica e caminho apareciam para qualquer pessoa → aviso em linguagem comum e, para administrador, detalhes onde o comando já os mostrava. Erro geral do serviço de análise: `⚠️ Não consegui concluir o pedido. Tente de novo em alguns minutos. Se o problema continuar, avise o administrador.` Para arquivo grande no processo novo, a orientação indica a pasta do processo no computador onde o Já SEI! funciona e pede apoio ao administrador. |
| 14 | Chegadas e andamentos traziam tipo abreviado e incentivo a `/analisar` em lote → identificação por item, detalhes e atalho abaixo. O aviso passou a `{N} aguardando análise na rotina da noite. Para antecipar um processo, abra o cartão e toque em Analisar.` |
| 15 | Busca repetia a identificação em duas linhas e cortava o objeto em 60 caracteres → `• {identificação}` e `⏳ {N} dias na unidade · /p_…`, seguidos do campo e do trecho encontrados. |
| 16 | Pergunte exibia asteriscos e cortava em posições fixas → resposta em HTML escapado com `**texto**` em negrito. A divisão privilegia parágrafos e preserva palavras e números de processo quando cabem. |
| 19 | Nota semanal ensinava `/afastamento` → `Se alguma data ou nome estiver desatualizado, peça ao administrador do Já SEI! para ajustar.` Chegadas usam `Processo e assunto` e, sem objeto, `Especificação indisponível — conferir no SEI`. |
| 21 | PDF técnico expunha nome do script e arquivo interno → `com os dados extraídos dos documentos do processo`. A referência traz o nome da norma e o dispositivo, sem o identificador do arquivo. |
| 22 | Chegada dizia `processo sem especificação` ou isolava o número → `• {identificação}` e `De {origem} · {responsável ou sem responsável}` no Telegram, e coluna `Processo e assunto` no PDF. |

## Correções da revisão Antigravity

1. Os prazos entram em **Atenção hoje** antes da divisão no limite do Telegram, junto com os avisos de saídas.
2. O relatório automático confirma o anexo após o envio do PDF. Se o arquivo faltar ou o envio falhar, só os demais destinatários recebem a orientação de procurar o administrador. A tela do relatório diário informa que ele inclui mensagem e PDF quando disponível.
3. Sem registro em `estado/`, a consulta de assunto devolve texto vazio. Os rótulos de indisponibilidade ficam na identificação de processos conhecidos no Telegram e no LaTeX. Trechos de código com comandos ou outros argumentos são preservados. Um número sozinho em código recebe o assunto após o fechamento da tag.
4. Os botões de Minutas e Cartões dos processos usam o campo de especificação. Minutas com situação vazia usam 📝, e os botões de cartões têm até 20 caracteres de texto junto ao ícone.
5. O PDF diário mostra o objeto da aprovação uma vez. As listas do diário seguem sem nota de origem, a saída sem registro mantém o destino e quem a enviou, e a linha de detalhe do ❌ mantém o recuo e a inicial maiúscula.
6. Os cartões abreviados apontam para o botão **📋 Completo**.

## Validação

Com o HOME de teste indicado e o ambiente Python do projeto, passaram **514 testes** dos módulos tocados e **50 testes** de `test_painel_dados` em execução isolada. A validação incluiu a compilação dos PDFs diário, semanal, mensal e anual com dados de teste. Na execução combinada mais ampla, testes do portal exigiram sockets locais bloqueados pelo ambiente, faltou a base de tipos de documento para um teste do termo e dois testes de cache do painel, que passaram isoladamente, falharam na combinação.

Após as correções da revisão, passaram **151 testes** dos módulos afetados e **50 testes** de `test_painel_dados` em execução isolada, com o mesmo HOME de teste e `~/sei-venv/bin/python -m unittest`. A rodada incluiu regressões para comandos copiáveis, processos sem registro, rótulos dos botões e o objeto da aprovação no PDF diário, além da compilação dos relatórios com dados controlados.
