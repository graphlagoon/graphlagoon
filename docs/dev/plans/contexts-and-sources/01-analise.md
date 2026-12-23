# 01 · O que existe hoje

Conferido em 2026-12-23, no código e no app local com 65 contextos de demonstração.

## Os tipos de "provider"

Todos são **código Python registrado quando o servidor sobe**. Ninguém cadastra URL, senha ou tópico pela tela.

| Tipo | O que faz | Quem escolhe | O agente alcança? |
|---|---|---|---|
| Conexão REST | O grafo inteiro vem de um serviço | Autor, ao criar o contexto | Como um contexto comum |
| Provider de enriquecimento | Dá propriedades a nós ou arestas | Autor, no contexto | Sim, se o contexto o declarar |
| Provider de tabela | Responde linhas sobre um nó ou aresta | Autor, no contexto | Sim, se o contexto o declarar |
| Grafo pré-computado | Resolve um grafo por nome | Quem abre o link | Nenhuma ferramenta própria |
| Similaridade | Anuncia um endpoint do app hospedeiro | Pessoa, no painel | Nenhuma ferramenta própria |

Este plano trata dos dois do meio, que a tela chama de "Enrichments and data sources", junto com consultas SQL e buscas por chave. Aqui, todos são **fontes**.

**Kafka:** não há menção a Kafka no código nem na documentação. Uma fonte responde a um pedido, com limite de 30 s por padrão. Um tópico é um fluxo: não se busca nele "o que há sobre a conta X" sem ler mensagens.

## O que o agente consegue achar

Testes com um cliente MCP real e um token de agente:

| O agente tenta | Resultado |
|---|---|
| `list_contexts(q="activity")` | **0 contextos**, embora um deles tenha a fonte `monthly_activity` |
| `list_contexts(q="transactions")` | 5 contextos, e **nenhum** é o que tem a fonte que responde transações |
| `list_contexts(limit=100)` | 65 contextos, 35 KB, com as fontes só pelo nome |
| `describe_context` do contexto certo | Boa resposta: descrição, colunas com unidade, parâmetros com limites, 7 KB |
| `query_source` sem o parâmetro | Erro claro: "node needs a value" |
| `query_source` com `ids=["1"]` | O mesmo erro, embora a descrição ofereça `ids` como opção |
| `query_source` com `months=99` | Erro claro: "above the maximum 24" |

**Conclusão:** a parte de dentro do contexto está bem resolvida. O que falta é chegar até ele.

### Os buracos

1. **A busca não olha as fontes.** `q` compara o texto inteiro com título, descrição e tags. Não vê nome, descrição nem colunas das fontes, e "monthly transactions" só casa se estiver escrito exatamente assim.
2. **Num caso, a fonte só aparece se alguém criou uma ação de clique direito.** `list_entity_actions` lista ações, não fontes.
3. **Fonte registrada e não declarada é invisível.** Para propor um contexto, o agente lê que "describe_context on any context shows them", o que é falso: só aparecem as já declaradas.
4. **Origem e idade do dado não têm campo.** O agente não distingue API ao vivo de tabela de ontem, a menos que o autor escreva.
5. **Nada diz que uma fonte caiu.** Só se descobre perguntando.

## O que a pessoa encontra

![Criar, hoje](screens/atual-1-criar.png)

- **Tudo num formulário só.** Ao criar: 18 campos e 2.214 px de altura numa janela de 810 px. Ao editar um contexto com duas fontes: 37 campos e 2.771 px.
- **Salva-se sem ver o grafo.** Trocar origem e destino, ou errar a chave, só aparece depois.
- **As colunas só se preenchem sozinhas com nomes exatos** (`src`, `dst`, `edge_id`, `relationship_type`…). Com `payer_id`, é tudo à mão. ([tela](screens/atual-2-mapeamento.png))
- **Três botões parecidos:** "Attach table", "Attach provider" e "Attach table source". É preciso saber a diferença antes de clicar. ([tela](screens/atual-3-fim-do-formulario.png))
- **Não dá para testar uma fonte ali.** ([tela](screens/atual-4-fontes.png))
- **A descrição não aparece na lista.** O formulário diz "People see this on the context card", mas o cartão não a mostra. É um defeito. ([tela](screens/atual-5-lista.png))
