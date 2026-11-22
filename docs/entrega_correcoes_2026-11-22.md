# Entrega das correções de 22/11/2026

Ramo `correcoes-revisao-2`, base `15c84b8`. Os testes da tabela ficam em `tests/test_revisao_codex_2026_11_22_b.py`, salvo onde indicado.

| Achado | Decisão | Arquivos | Teste que cobre |
|---|---|---|---|
| Cache misto pode excluir item de orçamento | corrigido | `sei_orcamento.py` | `test_cache_misto_reporta_celula_pendente` |
| Vazão declarada em trecho de passagem substitui contribuições externas | corrigido | `sei_calculos.py` | `test_continuidade_vazoes_sem_area` |
| Unidade m³/s descartada em campo de L/s | corrigido | `sei_calculos.py` | `test_unidade_vazao_declarada` |
| Data-base textual das abas seguintes ignorada | corrigido | `sei_orcamento.py` | `test_data_base_abas_e_conflito` |
| Descarga negativa recebe OK | corrigido | `sei_calculos.py` | `test_descarga_invalida` |
| Segmento curvo do DXF medido pela corda | corrigido | `sei_dwg.py` | `test_dxf_bulge_no_segmento_e_no_fechamento` |
| Pontas igualmente rasas sob a via recebem ALERTA | corrigido | `sei_calculos.py` | `test_pontas_igualmente_rasas` |
| Nota de serviço decrescente perde a figura do greide | corrigido | `sei_desenho.py` | `test_figura_greide_decrescente` |
| Volume depende da ordem de seções conflitantes na mesma posição | corrigido | `sei_calculos.py` | `test_secoes_coincidentes` |
| Leitor aceita JSON de DWG truncado | corrigido | `sei_dwg.py` | `test_json_dwg_truncado` |
| Cd vazio recebe tratamento de coeficiente declarado | corrigido | `sei_calculos.py` | `test_cd_vazio_no_orificio_e_na_soleira` |
| SAF recebe OK sem Froude ou vazão | corrigido | `sei_calculos.py` | `test_saf_sem_froude_ou_vazao` |
| Recobrimento zero desaparece da tabela | corrigido | `sei_calculos.py` | `test_recobrimento_zero` |
| Alínea do coeficiente pré-ocupação citada como máximo de descarga | corrigido | `sei_calculos.py` | `test_coeficiente_pre_ocupacao_citado` |
| Substituição de 1 m do subleito com CBR < 2% pelo DNER 667 | descartado por decisão do dono | `sei_calculos.py` | `test_dner_subleito_abaixo_de_2_exige_um_metro` confirma VERIFICAR |
| Tabela 7 ignora tipo de revestimento | corrigido | `sei_calculos.py` | `test_tabela_7_confere_tipo` |
| Dossiê exporta texto livre da exceção do roteador e do journal | corrigido | `jasei/roteador.py`, `jasei/rotinas.py` | `test_dossie_saneia_excecoes_e_journal` |
| Limpeza ameaça PDF compartilhado quando um estado é ilegível | corrigido | `sei_manutencao.py` | `test_pdf_compartilhado_com_estado_ilegivel` |
| Janela de 5 h acima do teto permite chamada | corrigido | `jasei/nucleo.py`, `jasei/cota_claude.py`, `jasei/rotinas.py`, `jasei/pergunte.py` | `test_tetos_janela_por_periodo_e_leitura_velha`, `test_teto_chega_as_entradas_diretas` |
| Mudança semanal após o horário antigo simula renovação | corrigido | `jasei/rotinas.py` | `tests/test_melhoria_relogio.py`, `test_mudanca_descoberta_depois_do_horario_antigo` |
| Plano semanal com horário inválido cai no calendário fixo | corrigido | `jasei/rotinas.py`, `jasei/cota_claude.py` | `tests/test_melhoria_relogio.py`, `test_controle_semanal_com_horario_invalido_nao_usa_calendario_fixo` |
| Falha na gravação da cota é suprimida | corrigido | `jasei/cota_claude.py` | `test_falha_escrita_cota_sinalizada` |
| Corte de memória é tratado primeiro como falha de rede | corrigido | `jasei/analise.py`, `tests/test_corte_memoria.py` | `test_corte_memoria_antes_da_queda_de_rede` |

## Suíte

A descoberta foi executada com `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests`, HOME temporário, ligação para a cópia sob teste e configuração fictícia do Telegram. A primeira execução foi interrompida no teste de recuperação de memória. A comparação usa o mesmo mock de rede para esse teste na base extraída de `15c84b8` em `/tmp` e no ramo corrigido.

| Execução | Testes | Aprovados | Erros | Falhas | Pulados |
|---|---:|---:|---:|---:|---:|
| Base `15c84b8` | 1.416 | 1.357 | 42 | 1 | 16 |
| Ramo corrigido | 1.440 | 1.381 | 42 | 1 | 16 |

Os 43 testes com erro ou falha coincidem nas duas execuções. Dos erros, 38 foram de permissão para abrir sockets no sandbox (download, painel e portal), três foram de planilhas que o LibreOffice não gerou e um foi a ausência esperada de `estado/_tipos_documento.json`. A falha foi o teste de recálculo de planilha sem cache, que recebeu uma célula vazia. Após os ajustes finais de versão do cache e da detecção de erros de célula, os recortes de CAD, cálculos e programação (59 testes) e de orçamento e regressões (30 testes) passaram integralmente, com sobreposição entre os recortes.

## Pontos para o revisor

- O teto usa a última medição da janela em curso, com validade de 30 minutos. A rotina usa a definição de período e extensão do código. A retomada avulsa de uma noite perdida continua classificada pelo horário do dia em que roda, conforme a mensagem de recuperação. Ao bater o teto, a própria sondagem de uso também aguarda. Uma leitura ausente ou antiga registra evento técnico e devolve a decisão às regras que já existiam. A indicação de horário usa o reinício informado da janela.
- A avaliação semanal só confirma a passagem do horário anterior quando o próximo reinício avança exatamente uma semana. Uma mudança de dia ou hora espera a próxima virada observada. Convém revisar a transição quando a conta muda de ciclo no mesmo momento em que o robô volta ao ar.
- O recálculo com LibreOffice pode continuar deixando vínculos externos sem resultado. A conferência sinaliza células de preço e quantidade pendentes e contabiliza fórmulas ainda sem resultado válido. Datas conflitantes ficam fora da seleção automática do mês da fonte na conferência. Na sugestão de composições, o chamador continua usando o índice mais recente quando a fonte não tem um mês inequívoco.
- No dossiê, confira se as categorias do journal e os campos estruturados dos eventos bastam para a triagem. Os detalhes das linhas do journal ficam no log original. A gravação da cota agora propaga erro de I/O e registra um código técnico. Vale conferir como a operação recebe esse erro se o disco ficar indisponível logo após uma análise.
- Em redes sem área, a primeira vazão declarada sem contribuição externa herdada vira origem. A jusante, a declaração é confrontada com a continuidade. Em terraplenagem, o volume calculado da via fica em branco se houver áreas ou cotas conflitantes na mesma distância.
- As versões do leitor CAD e da conferência de cálculos foram atualizadas para refazer resultados em cache no próximo uso. O custo da primeira leitura volta a contar no orçamento de tempo da análise.

## Revisão (Claude, 22/11/2026)
Ajustes feitos na revisão antes de ir para a produção:
- `ler_uso_pelo_claude_code` volta a ler o uso mesmo com o teto batido: o teto depende de leitura recente; bloqueada, a leitura envelhecia e o teto deixava de valer.
- `gravar_cota` registra a falha (evento erro) sem relançar: relançar derrubava no meio os 14 chamadores.
- Dossiê da 🧭: saneamento direcionado (erros do atendimento, ação dos eventos lentos, linhas "texto ·" e token do journal); os demais erros e o journal ficam legíveis. A origem do vazamento (repr da exceção no roteador) segue cortada.
- Tabela 7: com N ≤ 10⁶ (tratamento superficial recomendado) CBUQ não gera alerta.
- Recálculo do .xlsx: o LibreOffice só preenche as células pendentes; o restante fica com o valor gravado pelo Excel (vínculos externos não viram erro). Teste novo.
- DNER 667, substituição de 1 m: obrigatória (decisão do dono); mantido VERIFICAR.
- Suíte: 1441 testes, só o erro de ambiente conhecido (test_termo_nome_arvore, estado/ fora do git).
