ACHADOS: 4

# Já SEI! · 14ª revisão · 2026-11-23.10

Versão publicada em `main`, commit `0e31db7`. Conferência em clone local com HOME temporário. Os dados do projeto instalado foram lidos apenas para validar o comportamento da conferência e o formato dos arquivos. Os resultados do acervo aparecem em agregado.

## A — Instruções para o Claude

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Média | A1 — A minuciosa recebe instruções incompatíveis sobre abrir a imagem do DWG quando a mesma prancha está legível no PDF. | `.claude/commands/analisar-minucioso.md:6,12–13`, `.claude/regras/pranchas.md:5,8`, `.claude/roteiros/empreendimento_profunda.md:23` | Na minuciosa de empreendimento da GEREST, o passo 2 manda “confira todas as pranchas de todos os desenhos” e remete a `pranchas.md`. Os passos 3e e 3f incluem o roteiro, que ordena abrir “as imagens `NNN_dwg_pN.png` (todas as folhas: `.claude/regras/pranchas.md`)”. A regra comum manda abrir “cada folha dos DWG (`NNN_dwg_pN.png`, junto com o `NNN_dwg.txt`)”, mas para a mesma folha diz “Abra a imagem do DWG quando o PDF não der leitura ou quando a folha não existir em PDF.” O conflito ocorre quando as duas versões estão disponíveis e o PDF é legível. | Explicitar em uma única regra quando a imagem do DWG é obrigatória. Fazer o roteiro remeter a essa condição e manter o registro de uma linha por prancha. |

## B — Programação

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | B1 — Uma análise completa interrompida pode ser declarada concluída e incorporar cálculos da tentativa abortada. | `jasei/analise.py:959–966,980–1001,1033,1082–1100` | Uma completa vigente gravada há menos de cinco segundos tem zero pendências. A nova tentativa grava apenas a entrada de pavimento de uma via sintética, com CBR de 1%, e encerra com código −9. O executor devolve `(True, "")` e incorpora pendências 🧮 da tentativa abortada à completa anterior. Esperado: devolver falha e preservar a análise e seus insumos. A janela de cinco segundos aceita até um `analise.json` que a tentativa nunca tocou. [Reprodução](reproducoes/programacao.py) | Exigir término bem-sucedido e publicação válida da tentativa atual. Vincular os insumos de cálculo à publicação aceita e restaurar ou descartar os insumos da tentativa em caso de falha. |
| Média | B2 — A conferência avulsa reaproveita a cobertura limitada da completa e a apresenta como cobertura do processo. A correção da 13ª rodada preserva as linhas recebidas, mas falta verificar a origem da cobertura. | `.claude/commands/conferir-calculos.md:9–11`, `jasei/analise.py:1131–1141,1149–1172`, `sei_calculos.py:2127–2128` | A extração limitada grava só a folha 1/2 de um projeto de duas folhas, como permite o comando. Com a conferência já em cache, o primeiro pedido avulso envia “1 de 1 folhas conferidas” e uma aba Pranchas com uma única linha de cobertura. A folha 2/2 some e o robô não inicia a extração. Esperado: solicitar a leitura integral e contar duas folhas, com motivo se a segunda estiver indisponível. O controle com `refazer=True` chama a extração. [Reprodução](reproducoes/programacao.py) | Marcar a abrangência da extração e reutilizar na avulsa apenas uma cobertura integral e vigente. Para o cache legado sem abrangência comprovada, acionar a extração integral. |

## C — Técnica

| Prioridade | Achado | Arquivo:linha | Evidência | Correção sugerida |
|---|---|---|---|---|
| Alta | C1 — Sem área de contribuição, um trecho de rede com vazão declarada é presumido fora da via na conferência de recobrimento e na escolha da carga rodoviária. | `sei_calculos.py:448–457,475–479,501–541`, `.claude/commands/conferir-calculos.md:20`, `.claude/roteiros/empreendimento_profunda.md:10` | PV1 → PV2, DN 600, Q declarada de 100 L/s, área e posição desconhecidas, profundidades de 1,80 m e 1,00 m. A jusante o recobrimento é 1,00 − 0,60 − 0,06 = 0,34 m. Obtido: ALERTA de trecho fora da via ou em estrutura terminal, sem pendência. Esperado: VERIFICAR, pois a posição é desconhecida e o PV comum não identifica lançamento. O mesmo indicador de área desliga a hipótese de carga rodoviária no tubo de concreto. A carga estimada do caso é 15,9 kN/m e passa a 70,7 kN/m com a hipótese conservadora de tráfego. Os controles de `fora_da_via: false`, `true` e destino PVEL preservam suas classificações. [Reprodução e comparação com o acervo](reproducoes/tecnica.py) | Manter `sem_area` na lógica hidráulica e decidir localização pelas evidências da planta, do destino e da descrição. Se a posição seguir desconhecida, manter a verificação de recobrimento e explicitar a premissa de tráfego no diagnóstico do tubo. |

## Sugestões não obrigatórias

- Usar “folhas registradas” também no resumo sempre que a origem da cobertura for limitada, inclusive quando o analista consultar essa versão deliberadamente.

## Suspeitas não confirmadas

- Admissões simultâneas podem ler a mesma folga de cota antes do registro de consumo. A rodada confirmou a previsão no caminho da minuciosa de fundo, mas não mediu um excesso de cota causado por duas chamadas simultâneas.
- Os três XLS reais de orçamento e memorial foram encontrados no acervo instalado. A conversão de cópias locais com perfil temporário produziu zero XLSX. A leitura das células resultantes pelo LibreOffice ficou sem validação neste sandbox.

## O que conferiu

- Cruzei os relatórios e as entregas anteriores, incluindo as seções de revisão sobre o recalculador de XLSX, títulos de orçamento e quadros de BDI. Rodei 68 regressões das rodadas de 23/11, todas aprovadas. As sete da 13ª rodada passam isoladamente: restauração dos insumos de minuciosa, custo previsto antes e depois do preparo, cobertura registrada no cache, resumo e planilha, precedência de `fora_da_via`, nomes reais abreviados de lançamento e mantissa na notação científica. C1 desta rodada usa outro gatilho, independente do reconhecedor de destinos.
- **A.** Cruzei 40 arquivos de instrução e confirmei 87 referências literais a comandos, regras e roteiros. Montei 16 combinações de manual, perfil e comando com os quatro perfis ativos. Conferi a minuciosa de empreendimento da GEREST, a competência e os atos da DIRPPO, as conferências operacionais da GERAAM e o roteiro de orçamento da GERCON. Cruzei os campos legados com o esquema, a seleção do perfil anexado, a barreira contra ordens embutidas e as regras geradas de `deny` para edição das instruções.
- **B.** Conferi a admissão por cota e o uso dos tetos de 70% e 90%, as duas checagens da minuciosa de fundo, a captura do par unidade–processo e sua propagação entre threads, a restauração da minuciosa, a mesclagem da conferência sob trava, o saneamento do dossiê e as proteções da limpeza para anexos compartilhados. Examinei o fluxo de autorização e persistência do painel e o recebimento e a conclusão de pedidos no portal. As reproduções interceptam as chamadas externas.
- **C.** Recalculei Manning em tubo cheio DN 600, PEAD com n = 0,010 a 1% (0,798215 m³/s), sarjeta triangular com guia, lâmina de 0,15 m, inclinações de 1% e 3% e n = 0,016 (408,571 L/s), volume por semi-distância (260 m³) e o recobrimento de C1. No recorte técnico de cálculo, CAD, desenho, tubos, montagem, tabelas, composições, orçamento e BDI, foram 330 testes, com 322 aprovados e oito pulados.
- **Arquivos reais.** Rodei a conferência publicada em memória sobre 180 entradas de cálculo (179 na caixa e uma em backup), com 4.105 linhas de rede e zero falhas de seção. Comparei com a retirada de `sem_area` apenas da decisão de localização. Das 180 entradas, sete mudariam, todas na caixa. Em seis, um recobrimento passaria de ALERTA a VERIFICAR, acrescentando uma pendência em cada conferência. As sete entradas também mudariam uma carga estimada de tubo de concreto cada. O BDI real foi lido com o módulo publicado: 29 quadros em 25 arquivos civis e quatro quadros em dois arquivos de infraestrutura, em 14 edições, sem alertas. Nenhuma correção proposta modifica os leitores de planilhas de orçamento, BDI ou DWG/DXF. No acervo CAD, os 217 resumos da caixa trazem a linha de imagens e têm pelo menos uma imagem CAD local. A1 muda quais imagens o Claude abre na minuciosa quando também houver PDF legível. A correção textual preserva os resumos e as imagens produzidos pelo leitor.
- **Suíte completa.** Em 252,962 s, foram 1.553 testes, 1.494 aprovados, 16 pulados, 42 erros e uma falha. Os 43 nomes coincidem com a entrega da 13ª rodada: 38 testes de socket, três de orçamento dependentes de XLSX recalculado, `test_termo_nome_arvore` e a falha no recálculo de fórmulas sem resultado gravado. O clone permaneceu sem alterações versionadas.

### Executar as reproduções

Na pasta do relatório, com a versão publicada em `./repo`:

```bash
rev_home=$(mktemp -d)
ln -s "$PWD/repo" "$rev_home/sei_coleta"
mkdir -p "$rev_home/.config/sei_coleta"
printf '%s\n' '{"token":"0:FALSO","chat_id":1}' > "$rev_home/.config/sei_coleta/telegram.json"
export HOME="$rev_home" PYTHONPATH=./repo PYTHONDONTWRITEBYTECODE=1
/home/gustavo/sei-venv/bin/python reproducoes/programacao.py
/home/gustavo/sei-venv/bin/python reproducoes/tecnica.py
/home/gustavo/sei-venv/bin/python reproducoes/tecnica.py --acervo /home/gustavo/sei_coleta
```
