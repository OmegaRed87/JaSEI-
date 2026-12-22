# Orçamentos de edificação e infraestrutura no Já SEI!

## Como obter uma prévia

Na GERCON, abra **Orçar projeto**. Se aparecer **Abrir prévia R1**, toque para receber a planilha onerada, a desonerada, a memória de cálculo e o rascunho da justificativa do preço referencial. O número da revisão muda quando o robô refaz o orçamento. Confira o escopo, a origem dos recursos e as pendências antes de comparar os totais.

| Situação | Ação |
| --- | --- |
| Processo com pedido claro e documentos já coletados | A fila confere a caixa a cada cinco minutos após terminar a rodada anterior. Consulte o cartão. |
| Iniciar agora ou abrir o resultado vigente | Escreva `orçar automático 00.00.000000000-0` usando o número real do processo. |
| Incluir uma planilha ou um projeto | Envie o arquivo com essa mesma legenda. Para vários arquivos, envie um único ZIP. |
| Conferir o cartão antes de calcular | Use a legenda `orçar 00.00.000000000-0`. |
| Preparar um levantamento | No cartão, baixe **Modelo de quantitativos**. Preencha as medições e devolva o arquivo com a legenda. |
| Envio incompleto | Confira os nomes indicados no cartão e reenvie os arquivos faltantes com os mesmos nomes. |

O processamento em segundo plano salva a prévia localmente. O administrador recebe um aviso no Telegram, sem arquivos, quando a prévia fica pronta ou quando o orçamento para por pendência ou falha. O aviso só se repete se o resultado mudar. A entrega das planilhas requer um pedido do usuário com acesso. A juntada no SEI exige conferência, resolução dos impedimentos e confirmação expressa.

### O que entra na fila

O robô consulta a caixa vigente da GERCON, verifica o acesso e exige análise completa ou minuciosa atualizada, classificação de elaboração de orçamento (ou de TR/ETP, somente quando a peça é o orçamento do remanescente), pedido novo, peça, tipo de obra, escopo e fonte. O atendimento manual permite esclarecer os demais casos. A fila preserva revisões manuais, decisões, devoluções e aprovações.

Quando o projeto, os dados da obra ou as referências mudam, a fila reavalia a demanda. Se faltar uma medição, o cartão indica a pendência. Uma tarefa interativa tem prioridade. Se faltar cota de IA, o robô registra quando poderá tentar novamente. Após três falhas técnicas seguidas, consulte o cartão e revise os arquivos. Em caso de queda de energia, a primeira rodada verifica o que foi salvo e recupera uma revisão completa sem duplicá-la.

## Como o Já SEI! identifica a obra

Na opção **Orçar projeto**, o robô consulta a análise do processo e os pedidos expressos nos despachos, ofícios, memorandos e documentos de formalização coletados. O cartão informa a intervenção, a fonte e o recorte. O robô pode usar o nome dos arquivos enviados quando faltam dados do processo. Confira a fonte antes de aprovar.

| Pedido | Quantidade usada |
| --- | --- |
| Construção nova | Quantidade prevista no projeto |
| Reforma, ampliação, manutenção ou demolição | Quantidade dos serviços da intervenção |
| Retomada por quantitativos | Saldo declarado no levantamento, conferido contra o projeto e o executado quando ambos constam |
| Somente um grupo, como Pintura | Apenas as linhas com esse grupo no levantamento |

Uma reforma pode ser integral. Um pedido parcial precisa indicar o grupo de serviços. Se os despachos pedirem intervenções diferentes ou se houver dúvida entre infraestrutura e edificação, confira os documentos e atualize a análise. A área de acesso viário a uma escola pode pertencer ao orçamento de infraestrutura.

## Quadro de quantitativos para edificação ou infraestrutura

Use uma linha por serviço e localização. A primeira linha deve conter os cabeçalhos. O robô lê XLSX, XLSM, XLS antigo, CSV e TSV. As colunas facultativas **Tabela** e **Código** identificam a referência do serviço, com os zeros iniciais preservados. Se preencher o código, confira também a descrição e a unidade. O exemplo abaixo é fictício.

| Bloco | Grupo | Descrição | Localização | Unidade | Quantidade de projeto | Executado | A concluir |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | Pintura | Pintura interna | Sala 1 | m² | 100 | 70 | 30 |

Para retomada, o exemplo fornece 30 m². Para uma contratação integral de projeto, a coluna de projeto registra 100 m². Confira qualquer indicação de execução anterior antes de considerar a obra integral. A coluna Executado serve para conferência. É possível omitir as colunas de quantidade que não se aplicam. Em CSV use UTF-8 e ponto e vírgula.

Preencha quantidades, sem preços, subtotais ou linhas de exemplo. Em células numéricas, use o valor decimal da planilha. Em texto, `1.234,56` significa mil duzentos e trinta e quatro vírgula cinquenta e seis. Para o remanescente, informe o saldo expressamente. Uma diferença superior a 0,01 entre o saldo e a conta projeto menos executado deixa a linha pendente.

Se o quadro já incluir as medições de todos os demais documentos, informe `levantamento: quadro` em **Dados da obra**. O robô passa a usar os quadros reconhecidos. Em infraestrutura, quando chegam quadros e desenhos juntos, a montagem aguarda essa confirmação para evitar duplicidade. Confira se todas as disciplinas estão no quadro antes de confirmar.

A leitura direta dispensa transcrição por IA nas tabelas reconhecidas. Outros documentos podem exigir transcrição e validação. O robô não deduz serviços omitidos no levantamento. Na aba **Escopo**, confira as condições impostas no processo, inclusive prazo, lotes, revisão, BDI e data-base. Essas condições ficam registradas para conferência e podem exigir ajuste dos dados da obra. Antes de usar os totais, confira preços, composições e pendências. Barravento é uma referência para testar retomadas, sem reaproveitar quantidades ou preços.

### Áreas em plantas de demolição

Para uma obra civil por projeto, o robô também confere notas de demolição de piso cerâmico. A área em m² precisa estar escrita na nota do serviço e vinculada ao ambiente. Quando o desenho distribui as palavras em linhas diferentes, a leitura da imagem precisa identificar quais trechos do texto pertencem à mesma nota. Áreas genéricas de ambientes, medidas divergentes e repetições ficam para conferência. A área de projeto não comprova saldo de uma obra já iniciada.

Na planilha de memória, confira a área de cada ambiente. A aba **Triagem SINAPI** pode apresentar composições para métodos de execução diferentes. Verifique se o serviço será manual ou mecanizado, se há reaproveitamento e se a remoção está coberta. As opções ficam sem preço até a decisão técnica.

Quando o projeto definir o método, abra **Decisões do orçamentista**, escolha o item de demolição e toque em **Conferir SINAPI** no código correspondente. Confira a composição e a competência. Informe o documento ou a orientação técnica que sustenta a escolha. Para sair sem alterar a decisão, escreva `cancelar`.

Toque em **Refazer decisões**. A nova revisão consulta o catálogo, verifica código, descrição, unidade, mês e custos nos dois regimes e registra o motivo em **DECISÕES** e na justificativa do preço referencial. Se o projeto, a medição, o recorte ou as alternativas mudarem, confira o item novamente. A escolha vale apenas para aquele serviço. Se o método estiver indefinido ou a composição cobrir só parte do serviço, mantenha a pendência.

### Como interpretar um orçamento incompleto

**Total pendente** significa que ainda faltam dados para calcular um valor com BDI. **Total parcial** indica que há valores calculados e ainda há itens ou medições para conferir. A planilha preserva as fórmulas de soma. Use o rótulo na aba **Orçamento**, a curva **ABC** e a justificativa para conferir o estado da prévia. O robô aguarda as condições de comparação antes de indicar o regime de menor valor.

### Como resolver medições pendentes

Quando o cartão oferecer **Conferir levantamento**, toque para receber uma planilha com a lista de pendências. A aba **Resumo** mostra as mesmas linhas por origem, grupo e motivo, em ordem decrescente de frequência. Comece pelas páginas com mais dúvidas. Cada linha entra uma vez em cada quadro, então use o total no fim da aba. Na aba **Pendências**, filtre por documento, grupo ou local. Esse relatório também pode estar disponível quando nenhuma quantidade pôde ser confirmada. Ele serve para localizar as dúvidas. Use o modelo de quantitativos ou corrija o arquivo original para informar as medições.

Na prévia por quantitativos, abra **DECISÕES**, filtre a coluna **Decisão** por **a decidir** e confira o motivo. Nas pendências do levantamento, as colunas de **Documento** até **Localização** indicam onde procurar o dado, conforme as informações disponíveis no projeto. A referência de uma imagem pode indicar uma região da página.

Para incluir uma linha sem medição confirmada, corrija o levantamento e refaça o orçamento. Para excluir uma duplicidade ou uma linha fora do escopo, use **Decisões do orçamentista** no cartão, escolha **Retirar**, justifique e toque em **Refazer decisões**. A medição volta para conferência se os arquivos, o recorte ou os dados da linha mudarem. Uma retirada antiga sem dados para conferir o vínculo também volta para revisão.

## Infraestrutura por desenho ou planilha

**Por quantitativos.** Para uma pavimentação isolada, drenagem ou obra mista, preencha o modelo de infraestrutura com o grupo e o trecho de cada serviço. O cálculo usa as medições do quadro. Nos grupos de transporte, a busca começa no SICRO. Nos demais, começa no SINAPI. Quando faltar preço em um dos regimes, confira a cotação correspondente.

**Por desenho.** Use os quadros GAP, as notas de pavimentação e os desenhos da obra. O modelo padrão da unidade é o conjunto R07 da Avenida João Leite. A montagem automática parte dos modelos originais e exige medições compatíveis. Para remanescente, confira os trechos, ramais e bocas de lobo identificados como executados e excluídos. Uma rede sem medições no projeto impede usar automaticamente os comprimentos do modelo.

A aba **NOTAS PAV** confere comprimento vezes largura do corte para recomposição ou largura da pista para pavimentação. A diferença é a área calculada menos a informada. A aba auxilia a conferência e não lança custos adicionais. Revise os campos mantidos do modelo, os avisos e as divergências antes de usar os valores.

### BDI de infraestrutura por quantitativos

O robô lê o demonstrativo disponível até a competência do orçamento e exige identificação inequívoca dos dois percentuais por regime. Se o cartão indicar BDI pendente, consulte o demonstrativo da obra e preencha em **Dados da obra** apenas os regimes a informar. Substitua os campos entre colchetes pelos dados conferidos.

```text
bdi onerado: [percentual normal] | [percentual reduzido]
bdi desonerado: [percentual normal] | [percentual reduzido]
data bdi: [AAAA-MM]
fonte bdi: [identificação do demonstrativo]
```

Informe percentuais, com vírgula ou ponto decimal. O percentual reduzido deve ser igual ou inferior ao normal. Sem o demonstrativo necessário, o total daquele regime permanece pendente. Ao trabalhar com o modelo R07, confira o BDI na própria planilha.

## Como conferir as bases de preços

O robô procura serviços de transporte no SICRO e serviços de edificação e demais obras no SINAPI. No fluxo de sugestões sem código, a classificação do grupo, a descrição integral, a unidade e a edição da tabela orientam a busca. Se o grupo ficar indefinido ou houver códigos ambíguos, confira o item. O robô registra as consultas e limita os preços encontrados à mediana disponível em cada regime.

Quando o formulário confirma a ausência de recursos da União, a busca também pode consultar a GOINFRA do ramo da obra. Na montagem civil, se o SINAPI não tiver preço em nenhum dos regimes e a GOINFRA tiver nos dois, confira a substituição e justifique a adequação da fonte em **DECISÕES**. Na montagem de infraestrutura, referências sugeridas para itens em cotação aparecem para conferência e ficam fora da soma automática.

### Material ou serviço instalado

Quando há correspondência exata com um único insumo SINAPI e o robô encontra composições compatíveis na mesma unidade, a aba **Triagem SINAPI** apresenta até cinco alternativas por linha. Use o ID da decisão para localizar a pendência em **DECISÕES**. Confira no projeto se há fornecimento, instalação e mão de obra em separado. As alternativas não lançam preços. A confirmação do escopo por si só não escolhe um código. A cotação permanece aberta até a definição do preço.

A planilha avulsa `~/jasei-orcamentos/Barravento_triagem_SINAPI.xlsx` usa o levantamento histórico R1 e o índice SINAPI de novembro de 2026 para testar a busca. Entre 647 linhas, 40 corresponderam a insumos e 28 tiveram alternativas. As 48 alternativas incluem repetições da mesma linha de origem. Não some essas quantidades nem use a triagem como orçamento atualizado.

## Modalidade do BDI

Ao orçar uma edificação, o robô procura a modalidade de execução nos atos que consulta para identificar o pedido. Uma cláusula em linha própria, como “Regime de execução: empreitada por preço global”, pode indicar a modalidade. Confira a indicação no cartão e a fonte na aba **Escopo**. Se os documentos forem omissos ou divergentes, a prévia fica pendente. A modalidade de um projeto de referência não substitui a confirmação no processo atual.

Em **Dados da obra**, use `modalidade bdi: P.U.` para preço unitário ou `modalidade bdi: GLOBAL` para preço global. A informação do formulário tem prioridade. Gere outra prévia e confira a aba **BDI** nos dois regimes. A escolha entre onerado e desonerado depende também das demais pendências.

Para conferir o Barravento na data-base histórica, use `~/jasei-orcamentos/Barravento_conferencia_2026-08.xlsx`. A aba **Levantamento** preserva a ordem das 647 linhas da previsão R1. Cruze o número da linha com **Opções de serviço**. Os valores unitários são referências sem BDI. A aba **BDI** usa a edição de julho disponível até agosto. A planilha não aplica as alternativas ao total.

## Operação no equipamento da GERCON

A fila inicia dentro do serviço de usuário `sei-bot.service`. Consulte `/status` para ver a última conferência. Se o serviço estiver parado ou a fila ainda não tiver iniciado no bot em execução, use o terminal do próprio equipamento quando o robô estiver livre.

```bash
~/sei-venv/bin/python ~/sei_coleta/ferramentas/orcamento_gercon.py --ativar
```

O comando consulta a instalação vinculada ao serviço e a atividade atual. Se a fila já estiver ativa no mesmo processo, ele preserva o bot. Botões e rotinas novos entram em uso na próxima inicialização do serviço. A passagem local usa a versão já salva no disco. Se houver trabalho em andamento, ele termina e informa o motivo. Quando inicia ou reinicia o Já SEI!, o bot emite o aviso habitual de inicialização. A ferramenta aguarda até dois minutos pelo registro da fila no processo identificado pelo systemd. Depois de uma queda de energia, o serviço habilitado volta com a sessão de usuário e a fila retoma as revisões locais.

### Conferência e diagnóstico

Como administrador na GERCON, abra `/status` e confira a hora da última rodada ou o início da conferência em curso. Durante a leitura de um projeto, o progresso indica quantas páginas ou grupos de serviços foram processados e o horário do último registro. O cartão do processo indica também o motivo de uma espera, quando disponível, a partir de quando a fila poderá tentar novamente e as cotações em aberto de uma prévia. No terminal, consulte o estado e as referências disponíveis com o comando abaixo.

```bash
~/sei-venv/bin/python ~/sei_coleta/ferramentas/orcamento_gercon.py --verificar-servico
```

Confira em `conferencia_das_previas` quantas prévias têm impedimentos, quantas cotações estão abertas e quantas linhas de medição seguem pendentes. O diagnóstico conta somente as revisões vigentes com arquivos conferidos. O número de linhas inclui dúvidas sobre o escopo e possíveis duplicidades. Uma linha pendente pode representar apenas uma anotação do projeto.

Compare `versao_instalada` e `versao_do_servico`. Se a versão do serviço aparecer como `null`, verifique a hora da rodada. As versões mais antigas não registravam esse dado. Para carregar os ajustes antes da próxima inicialização normal, o operador pode executar o comando abaixo. Ele consulta a atividade e os pedidos da fila e preserva o processo se a versão em uso já for a instalada. O reinício do bot emite o aviso habitual no Telegram.

```bash
~/sei-venv/bin/python ~/sei_coleta/ferramentas/orcamento_gercon.py --recarregar
```

O campo `registro_recente_do_servico` considera apenas a execução do bot. Uma passagem concluída vale por dez minutos. Enquanto houver uma rodada em curso, o diagnóstico considera até uma hora após o início ou o último registro de etapa da rodada atual. O código de saída 3 indica pausa ou ausência de confirmação recente. O código 1 indica falha em algum pedido ou na leitura da fila. O código 0 admite pedidos aguardando dados ou cota de IA. Confira a contagem por estado.

Para processar uma vez os documentos locais sem IA, downloads, Telegram ou juntada, use `--uma-vez-local`. A passagem pode salvar revisões e pendências. Além das planilhas, ela pode reaproveitar as páginas já transcritas quando todos os arquivos, imagens e instruções conferem. Uma página ausente ou alterada volta para atendimento pelo bot. Depois de criar um índice de preços, a fila confere as referências novamente antes de apresentar a prévia. Para apenas consultar os dados, omita os argumentos.

### Pausa e recuperação

O estado fica em `~/sei_coleta/unidades/GERCON/estado/orcamento_automatico/`. A fila respeita a parada geral do Já SEI!. Para pausar só o orçamento, crie o arquivo vazio `_pausado` nessa pasta ou use `JASEI_ORCAMENTO_AUTOMATICO=0` no ambiente do serviço. Ao retirar a pausa, a rotina volta na rodada seguinte. Uma variável de ambiente alterada exige recarregar o serviço.

As planilhas e a justificativa ficam em `unidades/GERCON/minutas/orcamento/<número sem pontuação>/R<revisão>/`. Preserve os arquivos publicados. Para corrigir uma planilha, devolva uma cópia pelo fluxo de revisão do bot. Um botão antigo perde a validade quando os documentos, a revisão, a integridade dos arquivos ou o acesso mudam.
