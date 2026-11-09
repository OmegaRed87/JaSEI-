# Relatórios de Desempenho Gerencial — Plano de Implementação

> **Para agentes:** use superpowers:executing-plans para executar este plano tarefa por tarefa.

**Objetivo:** transformar os relatórios do JáSEI! em uma visão gerencial clara do desempenho da unidade, com indicadores definidos, alertas de cobertura e controle de carga sem ranking individual injusto.

**Arquitetura:** reutilizar os dados existentes em `sei_relatorio.py`, `sei_relatorio_diario.py`, `sei_relatorio_periodo.py` e `sei_resumo.py`. Criar uma camada pequena de resumo executivo e contexto dos indicadores, mantendo o detalhamento atual no PDF e alinhando `/desempenho` às mesmas definições de movimentação.

**Tecnologias:** Python 3, `unittest`, HTML do Telegram e LaTeX já existente.

**Especificação:** diagnóstico consolidado na conversa de 2026-11-02 sobre desempenho da unidade e controle de servidores.

## Restrições globais

- Não executar `sei_caixa.py`, Chrome, SEI, porta 9222 ou Telegram real durante a implementação.
- Não alterar `CLAUDE.md`, `.claude/`, documentos coletados, normas, credenciais ou dados operacionais.
- Não criar ranking de servidores baseado somente em quantidade.
- Toda métrica deve informar denominador ou limitação quando houver dados incompletos.
- Saída é rascunho gerencial e não substitui avaliação funcional formal.

## Foco da revisão

- Período com coleta parcial: relatório deve impedir interpretação de tendência como fato completo.
- Saídas inferidas pela ausência na caixa: devem ser separadas das saídas confirmadas.
- Qualidade com ressalva: deve ser distinta de resposta plenamente correta.
- Carga atual versus produção histórica: deve aparecer como dimensões diferentes.
- Servidor com afastamento ou período incompleto: não deve ser comparado sem aviso.

---

### Tarefa 1: Contexto comum dos indicadores

**Arquivos:**
- Modificar: `sei_relatorio.py`
- Modificar: `sei_relatorio_diario.py`
- Modificar: `sei_relatorio_periodo.py`
- Testar: `tests/test_relatorios_gerenciais.py`

**Entregas:**
- adicionar ao resumo os totais e denominadores de saídas confirmadas, inferidas e respostas avaliadas;
- distinguir `correta` de `ressalvas` no texto executivo;
- informar quando cobertura ou datas confiáveis forem insuficientes;
- produzir alertas de estoque sem responsável, processos antigos e coleta parcial;
- incluir uma frase de situação: `estável`, `atenção` ou `crítica`, baseada em sinais explícitos, sem pontuar pessoas.

**Testes:**
- período parcial gera aviso e não afirma tendência completa;
- saída inferida não é chamada de confirmada;
- respostas corretas e com ressalva aparecem separadas com denominador;
- ausência de responsável e estoque antigo aparecem nos alertas.

### Tarefa 2: Visão gerencial de carga e gargalos

**Arquivos:**
- Modificar: `sei_relatorio.py`
- Modificar: `sei_relatorio_periodo.py`
- Modificar: `sei_relatorio_diario.py`
- Testar: `tests/test_relatorios_gerenciais.py`

**Entregas:**
- adicionar ao resumo executivo carga total, sem responsável, antigos, prazos e etapas/gargalos disponíveis nos dados atuais;
- reorganizar equipe por carga atual, antigos, produção documental e saídas, sem ranking de desempenho;
- mostrar ausência registrada como contexto e não como nota de produtividade;
- gerar recomendações de decisão: redistribuir, cobrar informação, assinar/decidir ou priorizar.

**Testes:**
- carga sem responsável vira alerta;
- servidor afastado aparece com contexto e não é tratado como baixa produção;
- recomendação é gerada apenas quando o dado correspondente existe.

### Tarefa 3: Alinhar `/desempenho`

**Arquivos:**
- Modificar: `sei_resumo.py`
- Modificar: `sei_bot.py` apenas se necessário para rótulo/legenda
- Testar: `tests/test_relatorios_gerenciais.py`

**Entregas:**
- renomear a visão para `Movimentações registradas no SEI`;
- separar eventos de movimentação de saídas/entregas;
- exibir janela, carga atual e limitações de qualidade/complexidade;
- evitar que o texto sugira produtividade individual medida.

**Testes:**
- mensagem usa o rótulo correto;
- eventos não são apresentados como saídas;
- carga atual mantém dimensão separada.

### Tarefa 4: PDF executivo e verificação final

**Arquivos:**
- Modificar: `modelos/relatorio_gerest.tex`
- Ajustar geradores LaTeX somente se necessário
- Testar: `tests/test_relatorios_gerenciais.py`

**Entregas:**
- inserir seção de resumo executivo no início do PDF;
- explicitar definições, cobertura, limitações e decisões sugeridas;
- manter o anexo detalhado processo a processo;
- não compilar PDF contra dados operacionais durante os testes.

**Verificação:**
- executar todos os testes disponíveis;
- `py_compile` dos módulos alterados;
- `git diff --check`;
- revisar que nenhum arquivo protegido ou dado coletado foi alterado.
