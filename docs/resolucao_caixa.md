# Resolução de caixa

Em **Caixa → Resolução de caixa**, ou com `/resolver_caixa`, a chefia e o administrador consultam a unidade selecionada. Antes de começar, confira a data e a hora da coleta. Atualize a caixa no Já SEI! se houve movimentação desde então.

## Conferir a rodada

1. Escolha a última lista para triagem ou os últimos 7 ou 30 dias para acompanhar as mudanças. A data final é a última conferência disponível. Confira no Painel a primeira lista efetivamente encontrada.
2. Consulte **Processos** para comparar a proposta com a situação observada. A aba **Saídas** mostra o andamento, o destino efetivo e o documento quando disponível. Uma conclusão vale para a unidade.
3. Use a pauta PDF e a aba **Reunião** na mesma ordem. Preencha as colunas verdes de decisão, responsável, prazo interno e observação. Guarde a cópia preenchida. Cada geração cria uma nova planilha e o robô não lê de volta as edições.
4. Veja **Etapas** para conferir presença e documento, e **Triagem** para consultar a análise disponível. Um prazo citado na minuta precisa de conferência. O prazo cadastrado tem coluna própria.

A lista inicial e os adicionais formam o conjunto de processos distintos no recorte autorizado. Um retorno à caixa conta uma vez e permanece em aberto. O saldo inclui enviados, concluídos, ausências a conferir e abertos. Uma ausência sem andamento de saída correspondente ao período exige conferência no SEI.

O histórico local em `estado/resolucao` começa com a última lista conferida disponível na instalação e acumula listas nas conferências seguintes. A ferramenta não reconstrói intervalos anteriores nem movimentações entre duas coletas. As análises e os documentos são os disponíveis ao gerar a pauta.

## Decidir no Telegram

O administrador pode abrir os grupos **Revisão externa**, **Ciência e conclusão**, **A conferir** e **Internos pendentes**. As unidades subordinadas vêm do cadastro da diretoria. Um despacho sem assinatura é uma proposta. Confira a orientação com a chefia.

- **Redigir despacho** inicia a redação individual quando não há despacho identificado. Informe a orientação, revise a minuta e confirme a criação no SEI pelo fluxo de documentos. Se já existe despacho, confira-o pelo cartão do processo.
- **Confirmar anotações** acrescenta as propostas exibidas para até cinco minutas externas na página. A confirmação pertence à unidade e à sessão de 30 minutos. Trocar de página invalida a confirmação anterior. O robô confere o processo, a última minuta, o trecho proposto, a capacidade do campo e a prioridade. Confira no SEI qualquer gravação sem confirmação. A aba Reunião mostra o último registro local da anotação após nova geração.
- A resolução não assina, envia nem conclui processos. A edição da planilha não autoriza ações no SEI.
