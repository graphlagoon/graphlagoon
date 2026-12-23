# 03 · Rascunho técnico

> A rever depois de escolhidas as telas.

## Etapa 1 · O agente acha a fonte (sem migração, sem tela nova)

A menor mudança com o maior efeito. Nenhuma ferramenta MCP nova.

- **`list_contexts(q)`** passa a buscar também em nome, rótulo, descrição e colunas das fontes, exigindo todas as palavras em vez da frase exata e ignorando acentos. Quando a fonte casa, o contexto traz `matched_sources`:

```json
{"name": "monthly_activity", "answers": "…", "returns": ["month", "amount (BRL)"],
 "ask_with": {"tool": "query_source",
              "args": {"context_id": "…", "name": "monthly_activity", "params": {"node": "<node id>", "months": 6}}}}
```

- **`describe_context`** traz o mesmo `ask_with` em cada fonte.
- **`TableProvider.about`** (opcional): o parâmetro que recebe o id do item. Com ele, `query_source(ids=[…])` funciona e `list_entity_actions` pode oferecer a fonte sem uma ação de clique direito.
- **`describe_config(kind="context")`** lista as fontes registradas e corrige a dica errada.
- **A descrição aparece no cartão do contexto**, e a busca da página passa a olhar as fontes.

A busca só percorre contextos que o token já pode ler, com o mesmo filtro de casos de hoje.

**Pronto quando:** `q="activity"` e `q="monthly transactions"` trazem o contexto certo, e um agente sem instrução responde "quanto a conta X movimentou por mês" em até três chamadas.

## Etapa 2 · Página do contexto e fontes (D2 a D6)

- Rota `/contexts/:id`. A janela de edição atual é dividida nas abas; a API de gravação não muda.
- **Testar antes de adicionar** precisa de uma rota nova, que recebe a configuração ainda não salva. Exige `context.create`, como declarar uma fonte, e fica na auditoria. O teste de fonte já declarada usa a rota que existe.
- **What agents see** chama a mesma função que o MCP usa, para nunca divergir.
- YAML e "Ask an AI" continuam, no menu da aba.

## Etapa 3 · Criação curta (D1)

- Rota de prévia: lê o esquema das duas tabelas, propõe as colunas e devolve cinco arestas e a taxa de encontro entre arestas e nós. Mesma permissão e mesmo limite de tabelas da criação.
- A taxa vem de uma **amostra**, e a tela tem que dizer isso. Tabelas grandes não podem ser varridas para uma prévia.
- Neptune e conexões REST não têm tabelas: pulam para nome e descrição.

## Etapa 4 · Origem, idade e estado (D3, D7, D9)

Campos opcionais no registro, para que nenhum provider existente quebre:

```python
TableProvider(
    name="card-declines", run=card_declines, about="party",
    origin=Origin(kind="topic", label="card.declines.v1, through a table", max_age_minutes=60),
    ...
)
return TableProviderResult(columns=..., rows=..., data_until=last_event_at)
```

- `origin.label` é texto para pessoas e agentes. Nunca URL nem credencial.
- O estado vem das perguntas reais: último sucesso, última falha, `data_until`. **Sem sondas periódicas**, que custam e podem cair num serviço pago. Exige uma tabela nova e o equivalente em memória.
- Só se guarda a mensagem que o autor do provider escolheu mostrar (`TableProviderError`). Outras falhas ficam no log.
- Um guia "Dados de um tópico Kafka", com a receita do job e da tabela. O Graph Lagoon não ganha dependência de Kafka.

## Fora do escopo

- Cadastrar URL, senha ou tópico pela tela. Daria a quem cria contextos o poder de fazer o servidor chamar qualquer endereço.
- Consumidor de Kafka dentro do Graph Lagoon.
- Busca semântica. Primeiro medir se a busca por palavras, com boas descrições, basta.

## Riscos

- **A busca depende de boas descrições.** Por isso D2, D3 e D6 cobram a que falta.
- **`list_contexts` já é grande** (35 KB para 65 contextos). `matched_sources` só vem quando há `q`, e com limite.
- **Partir a janela de edição** mexe em um componente de 2.038 linhas, com testes. Convém fazer aba por aba.
