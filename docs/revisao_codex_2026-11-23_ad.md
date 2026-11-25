ACHADOS: 3

# Já SEI! · 35ª revisão

Versão `2026-11-23.31`, main `531806f`. A revisão usou a cópia local no commit solicitado e o acervo instalado em modo de leitura. As reproduções de código e instruções usam dados fictícios. A verificação opcional do acervo imprime somente contagens e valores técnicos.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | O pré-parecer da GERCON recebe ordens incompatíveis para consultar o material extraído do DWG. | `jasei/unidades/gercon.py:393`, `.claude/commands/pre-parecer.md:29`, `.claude/regras/pranchas.md:3,5,8`, `CLAUDE.md:79`, `.claude/regras/desenhos_e_imagens.md:8–9` | O botão monta o pedido com o comando de pré-parecer. Quando ele avalia o projeto básico, recebe “vale `.claude/regras/pranchas.md`: todas as pranchas abertas e conferidas”. A regra manda “consulte o `NNN_dwg.txt` para obter os valores exatos” e manda abrir a imagem do DWG quando o PDF não dá leitura. O manual remete à regra de desenhos, que diz “Arquivos DWG/DXF: só a análise minuciosa os lê” e “Nas demais, cite os arquivos pelo nome e siga a exceção abaixo para a imagem na avulsa”. A exceção é da conferência de cálculos. No caso controlado em que a largura da pista só está legível no resumo CAD já produzido, uma instrução manda conferir os 7 m e a outra manda só citar o arquivo. No acervo, os 217 resumos CAD localizados têm a primeira prévia com assinatura PNG e 55 têm marca de folha no texto. [Reprodução](reproducoes_2026-11-23_ad/pre_parecer.py) | Explicitar no pré-parecer e nas regras comuns que, para conferir projeto básico, o Claude pode usar as extrações locais já disponíveis. Indicar como marcar a folha indisponível quando a extração não existir. A alteração muda a fonte que o pré-parecer usa em casos com extração disponível e preserva os resultados dos leitores de CAD, orçamento e BDI. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | O pré-parecer perde a localização das pendências na mensagem entregue ao servidor. | `.claude/commands/pre-parecer.md:20–22`, `jasei/unidades/gercon.py:399–414,436–455` | O JSON válido traz duas pendências “Corrigir prazo divergente”, uma no item 4.1 e outra no 8.2 do Projeto Básico, com o mesmo texto de providência. A mensagem enviada pelo caminho normal contém duas linhas idênticas. O formatador usa exigência, quem cobra, providência e fundamento, mas descarta `onde` e esse fluxo entrega a mensagem, sem anexar o JSON. O esperado é que o servidor consiga localizar os dois pontos distintos que precisa corrigir. [Reprodução](reproducoes_2026-11-23_ad/pre_parecer.py) | Mostrar `onde`, quando preenchido, nas linhas de “falta” e “a conferir”, com escape HTML. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | A conferência aprova curva vertical com K declarado abaixo de 8 quando comprimento e rampas dão um valor acima de 8. | `sei_calculos.py:2007–2018,2089–2099`, `sei_desenho.py:413–420`, `.claude/commands/conferir-calculos.md:85`, `normas/diretrizes_pavimentacao_2010.txt:388–392,407` no acervo instalado | Entrada com `K_declarado=7.795`, `L_m=46.192` e rampas de 2% e −3,33%. A conta independente dá 46,192 ÷ 5,33 = 8,6664. O conferidor entrega “OK K = 8,7 (mínimo 8)” e nenhuma pendência dessa curva, embora o K adotado no perfil esteja abaixo do mínimo. O desenho da justificativa já reconhece `K_declarado`. A execução em 201 entradas reais encontrou 16 ocorrências com exatamente esses valores, duas curvas em cada uma de oito coletas de um mesmo processo. O K declarado e o recalculado ficam em lados opostos do limite, inclusive com as rampas em ordem inversa. Isso justifica pedir conferência da compatibilidade, deixando a medida correta para verificação na peça. No controle com K de 5,878 e sem L e rampas, o código também omite a curva. As 456 curvas reais com apenas K declarado estavam acima do mínimo. [Reprodução](reproducoes_2026-11-23_ad/curvas_verticais.py) | Copiar o K declarado quando constar da fonte e compará-lo com o K recalculado. Quando os dois implicarem classificações diferentes, emitir VERIFICAR para a inconsistência, com ambos os valores, o limite e a referência da curva. Quando houver apenas K declarado válido abaixo de 8, apontar o valor declarado sem apresentá-lo como recalculado. O critério proposto muda os 16 OK reais para VERIFICAR e preserva os demais resultados do acervo conferido. |

## Robustez (não reabre o ciclo)

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum item novo confirmado nesta rodada. | — | — | — |

## Sugestões não obrigatórias

Nenhuma adicional.

## Suspeitas não confirmadas

O leitor atual recebeu as três planilhas reais em `modelos/gercon/orcamento/*.xls`. O LibreOffice do sandbox encerrou sem produzir os XLSX intermediários nos três casos. A leitura completa delas ficou sem validação neste ambiente. A conferência de BDI abriu as edições reais disponíveis, duas de infraestrutura e doze de civil, sem alerta do leitor.

## O que conferiu

- **Histórico.** Cruzei os achados e entregas disponíveis de 22 e 23/11, incluindo as notas de revisão do Claude e as correções das rodadas 33 e 34. Mantive as decisões do dono sobre a coleta limitada da completa e as regras de reabertura do ciclo.
- **A.** Revisei os 40 arquivos do escopo e resolvi 42 referências literais a arquivos Markdown, JSON, texto e Python na cópia ou no acervo instalado. Montei, sem executar o Claude, os pedidos de triagem, análise completa, revisão processual e redação para GEREST, DIRPPO, GERCON e GERAAM. Em cada combinação, o comando apontou para o perfil esperado. Cruzei a parte comum com os roteiros de cada unidade, a barreira de conteúdo com o campo de saída e as proteções `deny` de escrita do projeto. A exceção de folhas, quadros e recortes necessários ao cálculo aparece tanto na regra geral de imagens como no parágrafo específico dos recortes.
- **B.** Conferi a seleção de unidade em threads e filas, as travas e restaurações de saída, a retenção de PDFs e anexos compartilhados, os filtros do dossiê e os caminhos de validação do painel e do portal. Os controles admitiram 69% às 14h e 89% às 02h, com recusa a 70% e a 90%, respectivamente. A regressão do Diário confirmou, com subprocesso simulado, a admissão a 80%, a recusa antes da chamada com leitura de 100% da janela ou da semana e a liberação após ambos os reinícios. Nenhum contato com serviço externo foi usado para esses controles.
- **C.** Refiz Manning em tubo PEAD DN 600 cheio a 1% (0,798215 m³/s), Manning em sarjeta triangular com guia (0,577807 m³/s para lâmina de 0,15 m, inclinações longitudinal de 2% e transversal de 3% e n de 0,016) e volume por semi-distância (340 m³ para as áreas 2, 4 e 6 m² nas distâncias 0, 30 e 80 m). A conferência atual rodou em memória em 201 entradas reais sob `caixa/`, sem seguir links e sem falha de seção. Cruzei os caminhos de desenho e CAD, classes e carga de tubo, leitura e montagem de orçamento, tabelas, composições e BDI com a suíte. Confirmei o limiar de K no item 2.4.3, II, das Diretrizes de Pavimentação.
- **Suíte.** `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests` na cópia, com HOME temporário e configuração fictícia, rodou 1.624 testes. Foram 1.565 aprovados, 16 pulados, 42 erros e uma falha. Os nomes e tipos das 43 ocorrências coincidem com a entrega da 34ª revisão, incluindo restrições de socket, conversões do LibreOffice e a falta de estado em `test_termo_nome_arvore`. O subconjunto das rodadas 32 a 34 passou nos nove testes.
- **Integridade.** A cópia continuou limpa no Git. O projeto instalado ficou em somente leitura, sem commits ou reinício de serviço.

### Como rodar as reproduções

Na raiz da entrega, com o clone em `./repo`:

```sh
AUDIT_HOME=$(mktemp -d)
ln -s "$PWD/repo" "$AUDIT_HOME/sei_coleta"
mkdir -p "$AUDIT_HOME/.config/sei_coleta"
printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$AUDIT_HOME/.config/sei_coleta/telegram.json"
export HOME="$AUDIT_HOME" PYTHONPATH=./repo PYTHONDONTWRITEBYTECODE=1

/home/gustavo/sei-venv/bin/python reproducoes/pre_parecer.py
/home/gustavo/sei-venv/bin/python reproducoes/curvas_verticais.py
/home/gustavo/sei-venv/bin/python reproducoes/controles.py
```

Para repetir a verificação agregada das entradas reais, acrescente `--acervo /home/gustavo/sei_coleta/caixa` ao comando de `curvas_verticais.py`.
