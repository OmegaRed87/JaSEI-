# Entrega para revisão · Instruções por unidade

A reorganização está na cópia de trabalho do ramo `claude-md-secretaria`. O [inventário](inventario_instrucoes.md) relaciona as seções dos quatro manuais de origem com seus destinos e marca as regras que passaram a valer em comum.

## Arquivos

| Arquivo | Mudança |
|---|---|
| `CLAUDE.md` | Manual comum com a unidade definida pelo perfil. Mantém as regras invioláveis, a ordem do roteiro e da prioridade, os nove valores gerais e o modelo completo de análise. |
| `unidades/GEREST/perfil.md` | Art. 23, subordinação, estudos e projetos, análise e aprovação, normas, atos, siglas e limite da atuação em orçamento. A raiz continua sendo a pasta de trabalho da GEREST. |
| `unidades/DIRPPO/perfil.md` | Art. 21, coordenação, distribuição de pedido misto item por item, decisões da Diretoria, despacho consolidado, modelo e siglas. |
| `unidades/GERAAM/perfil.md` | Art. 24, medição, apostilamento, realinhamento, cadastro, desapropriação, classificação operacional, modelo e siglas. |
| `unidades/GERCON/perfil.md` | Art. 22, orçamento, licitação, convênios, vigências, classificação operacional, redação, siglas e campo `demanda`. |
| `unidades/DIRPPO/CLAUDE.md`, `unidades/GERAAM/CLAUDE.md`, `unidades/GERCON/CLAUDE.md` | Removidos após transferir instruções para os perfis, o manual e os arquivos de consulta. |
| `unidades/_modelo_perfil.md` | Modelo comentado para cadastrar instruções de outra unidade. |
| `README.md` | Cadastro por JSON e Markdown, descoberta e cache dos registros, criação das pastas e acesso à nova caixa. |
| `.claude/regras/estrutura_da_pasta.md` | Estrutura da coleta, arquivos e acervo compartilhado. |
| CLAUDE.md (seção comum; era `profundidade.md` no rascunho) | Incremental e critérios completos de triagem, análise completa e minuciosa. |
| CLAUDE.md (seção comum; era `pedidos_anteriores.md` no rascunho) | Detalhamento da busca, conferência e reiteração de pedidos e diligências. |
| CLAUDE.md (seção comum; era `situacao_na_unidade.md` no rascunho) | Identificação da produção na passagem atual, situação, próximo passo e processos gerados. |
| `.claude/regras/pedidos_especificos.md` | Projeto, vistoria, demanda judicial ou de controle e pessoal, com esquema do campo `pessoal`. |
| CLAUDE.md (seção comum; era `citacao_de_normas.md` no rascunho) | Forma oficial, dispositivo, transcrição do trecho e siglas técnicas. |
| `.claude/regras/palavras_chave.md` | Quantidade, seleção e exemplos, inclusive termos monitorados. |
| `.claude/regras/licitacao.md` | Diligências, acervo, citações, resposta e palavras-chave de licitação compartilhados. |
| `.claude/regras/biblioteca_normas.md` | Hierarquia com instruções normativas e consulta à literatura técnica no arquivo já usado pelo robô. |
| `.claude/regras/analise_de_outra_unidade.md` | Nomes técnicos dos campos da unidade ativa. |
| `.claude/regras/fora_ou_restrito.md` | A unidade ativa orienta a avaliação de processo externo ou restrito. |
| `.claude/regras/orcamento_e_regras_internas.md` | Limites de análise de projeto e avaliação de preços conforme o objeto e a competência. Preserva a vedação de usar regras internas como fundamento. |
| `.claude/regras/papel_da_unidade.md` | O perfil anexado passa a ser a referência para atribuições, matéria e normas. |
| `.claude/roteiros/gercon_conferencias.md` | Conferências de orçamento, orçamento a partir de projeto, pré-parecer e banco de exigências. |
| `.claude/roteiros/orcamento_gercon.md` | Referências ao perfil e ao roteiro de conferências nas etapas de orçamento. |
| `.claude/roteiros/empreendimento_profunda.md` | Eixo de revisão “Resposta da unidade”. A referência à IN da GEREST continua identificada. |
| `.claude/commands/analisar-documento.md` | Relação do documento com o pedido à unidade ativa. |
| `.claude/commands/analisar-minucioso.md` | Busca por pedidos anteriores da unidade ativa e das outras unidades técnicas. |
| `.claude/commands/analisar-processo.md` | Situação e pedidos anteriores da unidade ativa. A planilha continua a cargo do robô, conforme o manual. |
| `.claude/commands/atualizar-analise.md` | A atualização rápida considera o documento novo da unidade ativa. |
| `.claude/commands/classificar-anexos.md` | A classificação considera o tipo de pedido e os documentos esperados pela unidade ativa. |
| `.claude/commands/conferir-medicao.md` | A instrução de medição aponta para o perfil GERAAM. |
| `.claude/commands/orcar-projeto.md` | A instrução de orçamento a partir do projeto aponta para o perfil GERCON. |
| `.claude/commands/pre-parecer.md` | O pré-parecer aponta para o perfil GERCON. |
| `.claude/commands/redigir-documento.md` | Usa o perfil para escolher modelos, competência e padrão de redação. Identifica quais modelos e exemplos são próprios da GEREST. |
| `.claude/commands/revisar-processo.md` | A revisão e o trâmite usam a unidade ativa. O eixo de resposta tem rótulo neutro. |
| `normas/checklists/geral.md` | A lista carregada na revisão usa a unidade e o artigo do perfil. |
| `normas/checklists/saida.md` | A lista de saída usa a unidade ativa no eixo de resposta e nas checagens de encaminhamento. |
| `.claude/settings.json` | Deny de edição para `unidades/*/perfil.md` na configuração da raiz. |
| `jasei/analise.py` | Monta o argumento de perfil absoluto para as duas variantes do comando. Perfil ausente gera `N.evento("erro", onde="perfil_claude", ...)` e a chamada continua. Protege perfis e deixa de copiar manuais para as unidades. |
| `jasei/pergunte.py` | Acrescenta o perfil ativo ao comando de consulta. |
| `jasei/dom.py` | Acrescenta o perfil ativo à leitura do Diário Oficial, que tem seu próprio comando sem ferramentas. |
| `jasei/nucleo.py` | A descrição da pasta de trabalho reflete a nova estrutura. |
| `sei_unidades.py` | Fornece o rótulo com a sigla ativa. O cadastro continua descoberto por `unidades/*.json`. |
| `sei_resumo.py` | Aplica o rótulo visível no Completo. Preserva a chave histórica `Situação na GEREST` em `valores_das_colunas()`. |
| `sei_planilha.py` | Mostra a sigla curta no cabeçalho. Preserva as chaves e posições internas das colunas. |
| `sei_relatorio.py` | Reconhece o novo eixo “Resposta da unidade” e continua lendo revisões com “Resposta da GEREST”. |
| `atualizar_claude_md.py` | Reconhece o marcador no manual comum, informa “Nada a fazer” e sai antes de gravar. O formato legado continua recebendo seções e cópia de segurança. |
| `.manifesto_instalacao` | Substitui as entradas dos manuais locais pelos perfis e recalcula os hashes dos scripts alterados já listados. |
| `tests/test_instrucoes_por_unidade.py` | Oito testes para o comando por unidade, perfil ausente, arquivos, raiz da GEREST, contrato do manual, rótulos com suas chaves e os dois formatos do atualizador. |
| `tests/test_perfil_gercon.py` | Verifica o perfil GERCON, a montagem sem CLAUDE.md, os atalhos e o deny. |
| `tests/test_perfis_unidades.py` | Confere atribuições e classificações contra o perfil ou manual que agora as contém. |
| `tests/test_revisao_final.py` | Confere o deny de edição de perfil na regra da pasta de trabalho. |
| `docs/inventario_instrucoes.md` | Mapeia cada seção antiga, inclusive duplicatas e regras promovidas. |
| `docs/entrega_instrucoes.md` | Registra a implementação e a verificação. |

## Tamanho carregado por unidade

| Unidade | Antes · raiz + manual local | Depois · manual comum + perfil | Redução |
|---|---:|---:|---:|
| GEREST | 28.375 (28.375 + 0) | 19.296 (17.970 + 1.326) | 32,0% |
| DIRPPO | 47.331 (28.375 + 18.956) | 21.678 (17.970 + 3.708) | 54,2% |
| GERCON | 64.754 (28.375 + 36.379) | 28.888 (17.970 + 10.918) | 55,4% |
| GERAAM | 46.905 (28.375 + 18.530) | 21.656 (17.970 + 3.686) | 53,8% |

A medição inclui os arquivos de instruções carregados no início de uma análise comum, em bytes UTF-8. Antes, as unidades fora da raiz recebiam o manual raiz e o CLAUDE.md local. Agora, recebem o manual comum e o perfil anexado. Regras e roteiros chamados sob demanda, instrução da tarefa, configuração global do Claude Code e documentos do processo ficam fora desta medição. O Diário Oficial continua usando a pasta isolada e passa a receber o perfil ativo.

## Testes na cópia

| Rodada | Total | Passaram | Falhas | Erros | Pulados |
|---|---:|---:|---:|---:|---:|
| Linha de base | 1408 | 1349 | 1 | 42 | 16 |
| Depois | 1416 | 1357 | 1 | 42 | 16 |

**Nenhuma falha ou erro novo.** A comparação dos identificadores e resultados encontrou os mesmos 43 casos com problema e os mesmos 16 testes pulados. Os **8 testes novos passaram**.

As duas rodadas comparáveis usaram `/home/gustavo/sei-venv/bin/python -m unittest discover -s tests -v`, com HOME temporário, symlink para a cópia e configuração fictícia. A execução direta travou no teste de recuperação após falha de conexão. Nas duas rodadas comparáveis, um `sitecustomize.py` temporário simulou a resposta padrão da sondagem de conectividade do robô, com os mocks próprios dos testes ainda ativos. O LibreOffice foi executado em modo sem interface, com limite de 8 s por execução e ambiente de sessão temporário. Os ajustes de execução ficaram em `/tmp`.

Além dos testes automatizados, conferi os argumentos do Pergunte, do Diário Oficial e da avaliação semanal com o subprocesso simulado. Cada caminho recebeu o perfil ativo.

### Erros e falha já presentes antes da mudança

**`test_baixar_direto`** · 2 erros. O ambiente bloqueou a abertura dos sockets do servidor HTTP de teste.

- `test_baixar_direto.BaixarDiretoTests.test_baixa_com_cookie`
- `test_baixar_direto.BaixarDiretoTests.test_teto_pelo_cabecalho_e_sem_ele`

**`test_orcamento_conferencia`** · 3 erros. O LibreOffice não produziu o arquivo local `orc.xlsx`.

- `test_orcamento_conferencia.ConferenciaTests.test_acha_bdi_errado_e_item_sem_memoria`
- `test_orcamento_conferencia.ConferenciaTests.test_preco_diferente_da_tabela_oficial_do_mes_declarado`
- `test_orcamento_conferencia.ConferenciaTests.test_resumo_diferente_da_soma_vira_erro`

**`test_painel_servico`** · 31 erros. O ambiente bloqueou a abertura dos sockets do servidor HTTP de teste.

- `test_painel_servico.TestPainelServico.test_acesso_registrado_com_camada_e_unidade`
- `test_painel_servico.TestPainelServico.test_apresentacao_arquivo_unico_sem_nomes`
- `test_painel_servico.TestPainelServico.test_apresentacao_so_administrador`
- `test_painel_servico.TestPainelServico.test_caminho_sem_prefixo_painel_e_tolerado`
- `test_painel_servico.TestPainelServico.test_codigo_certo_da_cookie_e_errado_401`
- `test_painel_servico.TestPainelServico.test_convite_get_nao_consome_e_post_entra`
- `test_painel_servico.TestPainelServico.test_convite_invalido_403`
- `test_painel_servico.TestPainelServico.test_cookie_e_cabecalhos`
- `test_painel_servico.TestPainelServico.test_corpo_grande_413_e_json_invalido_400`
- `test_painel_servico.TestPainelServico.test_dados_usam_cache_com_siglas`
- `test_painel_servico.TestPainelServico.test_diretor_so_a_propria_unidade`
- `test_painel_servico.TestPainelServico.test_erro_ao_montar_dados_500`
- `test_painel_servico.TestPainelServico.test_eu_devolve_nome_e_permissoes`
- `test_painel_servico.TestPainelServico.test_eu_do_convidado_traz_o_papel_com_acento`
- `test_painel_servico.TestPainelServico.test_get_autorizar_nao_autoriza_e_post_autoriza`
- `test_painel_servico.TestPainelServico.test_head_e_503_trazem_cabecalhos`
- `test_painel_servico.TestPainelServico.test_ip_ignora_cf_e_usa_ultimo_do_xff`
- `test_painel_servico.TestPainelServico.test_limite_do_pedir_nao_espera`
- `test_painel_servico.TestPainelServico.test_link_direto_corpo_grande_413`
- `test_painel_servico.TestPainelServico.test_link_direto_get_escapa`
- `test_painel_servico.TestPainelServico.test_link_direto_get_nao_consome_e_post_entra`
- `test_painel_servico.TestPainelServico.test_link_direto_usado_ou_invalido`
- `test_painel_servico.TestPainelServico.test_matricula_desconhecida_mesma_resposta_nada_enviado`
- `test_painel_servico.TestPainelServico.test_nona_conexao_recebe_503`
- `test_painel_servico.TestPainelServico.test_pedir_espera_o_tempo_minimo`
- `test_painel_servico.TestPainelServico.test_prefeito_recusado_em_comparativo_e_unidade`
- `test_painel_servico.TestPainelServico.test_sair_encerra_sessao`
- `test_painel_servico.TestPainelServico.test_sem_sessao_ou_vencida_401`
- `test_painel_servico.TestPainelServico.test_servidor_sem_pessoas`
- `test_painel_servico.TestPainelServico.test_sessao_de_9_horas_atras_401_e_cookie_limpo`
- `test_painel_servico.TestPainelServico.test_sigla_desconhecida_404_e_estatico_fora_da_lista`

**`test_portal`** · 5 erros. O ambiente bloqueou a abertura dos sockets do servidor HTTP de teste.

- `test_portal.PortalTests.test_arquivo_falso_token_errado_e_fora_de_ordem`
- `test_portal.PortalTests.test_documentos_seguem_os_projetos_marcados`
- `test_portal.PortalTests.test_envio_so_passa_completo_e_guarda_com_nome_padronizado`
- `test_portal.PortalTests.test_limite_por_endereco_e_origem_permitida`
- `test_portal.PortalTests.test_requerimento_incompleto_e_recusado_com_a_lista`

**`test_termo_nome_arvore`** · 1 erro. A cópia não tem `estado/_tipos_documento.json`.

- `test_termo_nome_arvore.TermoNomeArvoreTests.test_modelo_usa_o_tipo_termo`

**`test_revisao_codex_2026_11_22`** · 1 falha. A fórmula da planilha ficou sem valor recalculado (`None` em vez de `6`).

- `test_revisao_codex_2026_11_22.TestXlsxSemCache.test_formulas_sem_resultado_gravado_sao_recalculadas`

## Decisões para o revisor confirmar

- Mantive os nove valores gerais e as taxonomias operacionais existentes nos perfis da GERCON (17 valores) e da GERAAM (9 valores). O cadastro de ambas e a seleção automática de orçamentos da GERCON já usam esses valores.
- Apliquei a regra de sessão marcada, esclarecimento, impugnação ou julgamento no passo de prazo da ordem comum. Também passei as diligências de licitação compartilhadas pelas três unidades para uma regra que se aplica quando a matéria aparecer.
- Mantive a citação de NBR presente no processo e explicitei a exceção já prevista na biblioteca para pesquisa autorizada na minuciosa. A hierarquia comum inclui as instruções normativas e o tratamento de conflitos.
- Alterei o eixo de revisão para “Resposta da unidade” e mantive a leitura dos rótulos antigos no relatório. As duas listas usadas pelo comando de revisão também passaram a seguir a unidade ativa.
- Incluí o perfil na avaliação semanal e na leitura do Diário Oficial, além de análise, redação, conferência e Pergunte. As sondagens de cota, ajuda e estado de autenticação ficam fora, pois não executam uma tarefa do robô.
- O atualizador legado reconhece o marcador HTML na raiz. A implantação deve levar as remoções dos três manuais locais junto com os novos perfis, para evitar que uma cópia antiga continue carregada pelo Claude Code.

## Operações fora desta entrega

- A aplicação em produção, o commit e a reinicialização ficam com o revisor. Nenhum desses passos foi executado.
- A validação usou chamadas simuladas ao Claude Code. A execução real consumiria a cota dos robôs. A produção, o SEI, Chrome, a porta 9222, Telegram, e-mail e credenciais reais ficaram fora do trabalho.
- Os problemas de ambiente pré-existentes listados acima ficam fora da reorganização de instruções.
