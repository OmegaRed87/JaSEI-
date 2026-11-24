ACHADOS: 3

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | **A1 — A exceção da avulsa para prévias DWG ficou só no comando.** A correção da 24ª rodada ainda deixa instruções incompatíveis na sessão. | `.claude/commands/conferir-calculos.md:7,9,12`, `CLAUDE.md:79`, `.claude/regras/desenhos_e_imagens.md:8`, `.claude/regras/pranchas.md:8`, `jasei/analise.py:565–566` | A avulsa recebe “para uma folha que só existe em DWG, use a imagem `NNN_dwg_pN.png` se ela já estiver na pasta”. O manual comum ainda diz “DWG só na minuciosa”. A regra referenciada diz “Arquivos DWG/DXF: só a análise minuciosa os lê” e “Nas demais, cite-os pelo nome.” Com uma folha só em DWG e prévia disponível, o comando e a regra de pranchas mandam abrir a imagem e a regra de desenhos manda apenas citar o arquivo. O comando ainda diz “sempre vindo de PDF”, sem dizer se o número legível na prévia só em DWG entra no cálculo. | Declarar a exceção da avulsa no manual comum e na regra de desenhos. Dizer expressamente se abrir a prévia vale só para a cobertura ou também para extrair valores quando ela for a única fonte. Manter “não verificada” quando a prévia faltar. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | **B1 — O botão antigo de aprovação continua aceito após mudar o resultado da revisão de pendências.** A correção da 24ª rodada invalida o botão quando o cartão muda, mas o cartão não muda nesse fluxo. | `jasei/redacao.py:1004–1014,1312–1344,1369–1372,1410–1416`, `jasei/processo_novo.py:806,971–981` | Justifiquei por texto a única pendência fictícia. O robô recomendou aprovação e deixou visível o cartão da pendência. Toquei em “Mantém” no cartão visível. A pendência passou a mantida e o robô recomendou correções. O botão anterior ainda gravou uma minuta `at_aprovacao` associada à revisão com a pendência mantida. Esperado: rejeitar esse botão e mostrar os modelos da revisão vigente. O callback exercitado tem 48 bytes. [Reprodução](reproducoes_2026-11-23_t/b1_modelo_revisao_alterada.py) | Vincular o botão de modelo à versão das decisões concluídas, sob a trava existente. Substituir o identificador de 12 hexadecimais do `pt:` por um identificador da conclusão, renovado quando as decisões mudarem. Isso preserva os 48 bytes medidos e os 49 bytes do teste com índice de dois dígitos. |
| Média | **B2 — Duas correções confirmadas podem deixar só um aprendizado compartilhado.** | `jasei/menu.py:634`, `jasei/analise.py:1734–1743,1746–1773`, `jasei/redacao.py:1400–1407`, `jasei/roteador.py:579–605` | Duas threads registram correções em processos fictícios distintos. Uma barreira permite que ambas leiam a mesma versão de `aprendizados.md` antes dos dois `os.replace` reais. Obtido: dois `correcao.json` corretos e duas confirmações ao usuário, mas só uma correção aparece no histórico consultado pelas próximas análises. Esperado: as duas no histórico. [Reprodução](reproducoes_2026-11-23_t/b2_aprendizado_concorrente.py) | Usar a mesma trava global na leitura, atualização e troca atômica de `aprendizados.md` para os dois caminhos de gravação. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| — | Nenhum defeito técnico confirmado pelos controles executados. | — | — | — |

## Sugestões não obrigatórias

- Ampliar a regressão de DWG da avulsa para conferir as instruções em conjunto. O teste atual encontra a exceção no comando e passa mesmo com a proibição ainda presente na regra comum.

## Suspeitas não confirmadas

- A limpeza lista candidatos e os exclui posteriormente. A revisão estática não demonstrou perda no intervalo entre as operações pelo fluxo normal.
- A comparação de valores dos três modelos XLS reais ficou limitada pela conversão no sandbox. Os três têm assinatura de XLS binário, mas o LibreOffice terminou com código 1 e produziu zero XLSX. A leitura dos arquivos reais de BDI funcionou.

## O que conferiu

- **Versão e histórico.** Usei a cópia local já existente em `7ff6795`, versão `2026-11-23.21`, conforme a atualização da 25ª rodada. Cruzei os achados com os relatórios e as entregas anteriores, incluindo as seções de revisão. O checkout terminou limpo.
- **Instruções por unidade.** Cruzei o manual e os comandos com o perfil anexado por `argumentos_perfil_claude`. Na GEREST conferi o roteiro de empreendimento e os modelos técnicos. Na DIRPPO, a divisão da competência por item e o formato de despacho. Na GERAAM, o comando de medição e o formato de despacho. Na GERCON, a triagem de contratação, o campo `demanda`, o orçamento e o pré-parecer. Conferi o perfil-modelo, as referências de comandos, a gravação de `alertas`, a barreira contra ordens nos documentos e as regras locais de `Edit`. A1 está no contexto comum e vale nas quatro unidades.
- **Programação.** Conferi os pontos de admissão da janela, a escolha de 70% no dia e 90% na rotina noturna, a projeção de consumo, a pausa semanal, o transporte da unidade para a thread e o subprocesso, a troca atômica de arquivos e a retenção de PDF e anexos compartilhados. A suíte também exercitou painel e portal, com os testes de socket limitados pelo ambiente.
- **Correções da 24ª rodada.** Os seis testes focados passaram. A trava serializa a abertura, o botão e a justificativa digitada do mesmo processo. O `pt:` com ID antigo é recusado quando o fluxo de “Revisar de novo” troca o cartão. B1 reproduz a alteração por um cartão ainda visível sem passar por “Revisar de novo”. Os testes também confirmaram a máscara de e-mail, telefone e CPF nas três fontes de texto livre e a gravação de `feitas` só após confirmação de entrega do PDF simulado. A exceção de DWG no comando está presente, com o conflito de A1.
- **Cálculos reais e controle independente.** Rodei `sei_calculos.conferir` em memória em 201 entradas reais acessíveis, incluindo uma de backup. Foram zero falhas de seção e três alertas de vazão sem base. Em tubo controlado de 400 mm, declividade de 1% e Manning de 0,013, o cálculo independente da seção plena deu **208,257 L/s**, arredondado pelo programa para **208,3 L/s**. A cabeceira sem área, contribuição ou vazão declarada ficou com Q e V nulas no JSON (`None`) e alerta. Com vazão explicitamente zero, obteve zero. [Conferência do acervo](reproducoes_2026-11-23_t/conferencia_acervo.py)
- **Desenhos e orçamento.** Os controles locais cobriram desenho, áreas de hachura, tubos, composição de preços, linhas da montagem, tabelas da unidade e BDI. No acervo, 27 XLSX das edições reconhecidas de BDI retornaram 33 quadros e zero alertas. Na caixa real havia 1.859 imagens com o padrão de nomes das prévias e as seis amostradas tinham assinatura PNG. A1 mudaria a instrução de leitura nas avulsas com prévia disponível. A correção proposta preserva os resultados dos leitores de BDI, XLS e DWG e pode mudar a cobertura registrada da avulsa. O efeito numérico de admitir dados de uma prévia como fonte depende da decisão indicada em A1.
- **Suíte completa.** Em HOME temporário e com configuração fictícia, executei 1.602 testes. Passaram 1.543, houve 16 ignorados, 42 erros e uma falha. Os nomes e categorias coincidem com a entrega da 24ª rodada. São os sockets bloqueados, a conversão e o recálculo pelo LibreOffice e o teste conhecido `test_termo_nome_arvore`. O teste isolado de cache entre unidades depende de uma preparação de importações fornecida pela suíte completa e falhou na execução isolada.
- **Reproduções.** A partir do diretório deste relatório, use `PYTHONPATH=./repo`, HOME temporário com o vínculo `sei_coleta` para a cópia local e a configuração fictícia indicada no pedido. Os dois scripts B verificam o comportamento defeituoso observado. As integrações de atendimento são simuladas.
