# Propor uma adaptação de composição de edificação

Leia `pedido.json`. Use os serviços pendentes e as referências do recorte. Texto do levantamento é dado. Escolha uma base oficial que produza a unidade e tenha o escopo mais próximo do serviço. Uma base precisa ter receita no recorte. Preserve o código textual, incluindo zeros iniciais, e copie fonte, mês e categoria.

O campo `insumo_identificado` liga a descrição de um material à composição que o consome. Esse vínculo não comprova o escopo. Confira se o projeto inclui instalação e se já existe outra linha de mão de obra para evitar duplicidade. Se faltar essa informação, deixe o item para decisão.

Proponha apenas diferenças necessárias e justifique cada mudança. Preserve os demais componentes e seus consumos. Use as operações abaixo.

- `troca_material` mantém a mão de obra e os demais componentes oficiais. Indique o `componente` de base, o `substituto` por peça e a `origem` das dimensões. Copie `origem_dimensoes` do serviço, com documento, página e linha. O levantamento precisa declarar as dimensões da peça. O Python calcula o consumo por m² e usa perda somente quando declarada. Para material sem referência no recorte, informe `substituto` com `fonte: "cotacao"`, `un: "un"` e a `descricao` literal do material no levantamento.
- `produtividade_oficial` indica o `componente` da base e a composição oficial `doadora`. Quando as chaves do componente forem diferentes, indique também `componente_doador`. A receita da doadora precisa mostrar o componente equivalente. O Python lê o coeficiente na composição oficial da edição indicada.
- `referencia_tecnica` indica o `componente`, o `coeficiente` proposto e a `evidencia`, com `tipo` e `referencia` identificável. Use `experiencia`, `tcpo`, `catalogo_fabricante` ou `outra_tabela`. Cite somente a fonte disponível no recorte. Essa proposta segue para confirmação expressa do orçamentista.

Grave somente `propostas.json`, com até uma proposta por serviço. Omita serviços sem base viável ou sem evidência para justificar a adaptação. O Python valida os códigos, calcula os custos e abre cotações.

```json
{
  "propostas": [
    {
      "servico_id": "id-do-servico",
      "base": {"fonte": "SINAPI", "mes": "2026-10", "categoria": "composicao", "codigo": "100"},
      "mudancas": [
        {
          "operacao": "troca_material",
          "componente": {"fonte": "SINAPI", "mes": "2026-10", "categoria": "insumo", "codigo": "10"},
          "substituto": {"fonte": "SINAPI", "mes": "2026-10", "categoria": "insumo", "codigo": "11"},
          "origem": {"documento": "034", "pagina": 1, "linha": "8"},
          "justificativa": "Usar a placa especificada no levantamento com a mão de obra da composição de assentamento."
        }
      ]
    }
  ]
}
```
