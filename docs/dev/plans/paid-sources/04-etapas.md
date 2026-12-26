# 04 · Dados, rotas e etapas

## Dados

**`budgets`**: `id`, `subject_kind` (`user`, `group`, `group_member`, `everyone`), `subject`, `bureau` (nulo = todos), `measure` (`requests`, `cost`), `limit`, `period` (`day`, `month`, `total`), `agents_allowed`, `created_by`, datas.

**`purchases`**:

| Grupo | Colunas |
|---|---|
| O quê | `bureau`, `provider`, `source`, `context_id`, `investigation_id` |
| Quem | `user_email`, `paid_by_group_id` e `paid_by_name` (cópias, sem chave estrangeira), `agent_token_id`, `agent_name` |
| Por quê | `purpose` (só se a fonte pedir) |
| Quanto | `quoted_cost`, `actual_cost` (`Numeric`, nunca `float`) |
| Pedido | `state`, `client_key` (único por pessoa) |
| Datas | `created_at`, `settled_at` |

- **As compras não são apagadas com o contexto ou o caso.** São registro financeiro.
- **O gasto é a soma das compras do período**, sem contador separado que possa divergir. Índices por equipe, pessoa e bureau com data.
- **Configuração nova:** moeda e fuso do período.
- **A etapa 2 acrescenta** `external_ref`, `next_check_at`, `give_up_at` e a resposta em espera. São colunas novas, sem mudar as da etapa 1.

### Reservar sem furar o limite

1. Abrir transação e travar as linhas dos orçamentos que valem, em ordem de `id` (`SELECT … FOR UPDATE`).
2. Somar as compras do período.
3. Se couber, inserir a compra em `reserved` e **confirmar a transação**.
4. Só então chamar o bureau. Nenhuma transação fica aberta durante a chamada.

Se o banco falhar em qualquer passo, a compra não acontece. É o contrário da auditoria, que nunca bloqueia.

## Rotas

| Rota | Para quê |
|---|---|
| As que já rodam uma fonte | Passam a aceitar `purchase` e a devolver `needs_purchase` |
| `GET /api/purchases` | As da pessoa, com saldos |
| `/api/admin/budgets` (ler, criar, alterar, apagar) | Orçamentos |
| `/api/admin/purchases` (ler, CSV, corrigir custo) | Conferência com a fatura |

No MCP: `purchase` em `query_source` e `run_entity_action`. A ferramenta `get_purchase` só vem com a etapa 2.

## Etapas

Cada uma é útil sozinha. Dá para parar em qualquer uma.

### Etapa 1 · Comprar com limite

`Bureau`, `Purchase`, as duas tabelas, reserva, confirmação na janela, *Minhas compras*, Admin → Bureaus, agentes. Só respostas imediatas, com os estados `reserved`, `answered`, `failed` e `uncertain` de [03](03-assincrono.md#os-estados). Uma fonte simulada no servidor de desenvolvimento.

**Pronto quando:**
- 30 compras paralelas contra um limite de 10 resultam em exatamente 10, com PostgreSQL;
- nenhum caminho que roda uma fonte paga chama o bureau sem uma linha em `purchases`, com um teste por caminho;
- repetir a mesma `key` não cobra de novo;
- um agente sem permissão recebe a cotação e nada é gasto;
- uma fonte sem `purchase` responde como hoje, com os testes atuais sem mudança.

### Etapa 2 · Respostas que demoram (adiada)

Só começa quando houver um sistema assíncrono real para ligar.

`Pending`, `collect`, `deliver_purchase`, o laço, a resposta em espera, `get_purchase`, aviso no caso.

**Pronto quando:**
- um pedido sobrevive a reiniciar o servidor;
- dois processos não buscam o mesmo pedido ao mesmo tempo;
- um webhook que chega antes de `run` terminar encontra a compra;
- um webhook repetido não muda nada.

### Depois, só com demanda real

| Ideia | Sinal de que chegou a hora |
|---|---|
| Comprar para muitos nós de uma vez, com cotação total | Pessoas repetindo a mesma compra dezenas de vezes |
| Pedido de aumento de limite | Superusuários recebendo isso por fora com frequência |
| Aviso ao passar de 80% | Bloqueios surpreendendo equipes no fim do mês |
| Preço editável na tela | Deploys feitos só para mudar preço |
| Cancelar no bureau | Um bureau em uso que devolva o dinheiro |

## Gates do repositório

- **Permissão:** nenhuma entrada nova no catálogo. O orçamento já decide quem compra; uma permissão ao lado criaria duas respostas para a mesma pergunta.
- **Admin:** as duas tabelas em `PRESERVED_TABLES`, `budgets` incluída na remoção de grupos, configurações classificadas, rotas auditadas, seed.
- **Docs:** `sources.md`, `python-api.md`, `permissions.md`, `agents-mcp.md`, `configuration.md`.

## Riscos

| Risco | Resposta |
|---|---|
| Um provider chama um bureau pago sem declarar `purchase` | O servidor não tem como saber. Fica na revisão de código e na conferência com a fatura |
| O preço no código fica velho | Custo real na resposta e comparação mensal pelo CSV |
| Somar as compras fica lento | Medir na etapa 1. Volume humano deve ser baixo; agentes podem mudar isso |
| Claims do IdP vencidas tiram a pessoa da equipe | A compra é negada, com o motivo. Afeta mais agentes, que rodam sem a pessoa presente |
| O sistema interno também limita gasto | Os dois limites valem. A recusa dele chega como `TableProviderError(…, charged=False)`, com a mensagem dele |

## Em aberto

1. **O sistema interno informa o preço antes e o custo depois?** Se só informa depois, a fonte precisa declarar um preço máximo.
2. **Ele exige um motivo da consulta?** Se sim, a fonte declara `purposes`. Se não, ninguém preenche nada.
3. **Ele aceita receber um número nosso** (o da compra) para cruzar os registros?
