# 04 · Dados, rotas e etapas

## Dados

**`budgets`**: `id`, `subject_kind` (`user`, `group`, `group_member`, `everyone`), `subject`, `bureau` (nulo = todos), `measure` (`requests`, `cost`), `limit`, `period` (`day`, `month`, `total`), `agents_allowed`, `created_by`, datas.

**`purchases`**:

| Grupo | Colunas |
|---|---|
| O quê | `bureau`, `provider`, `source`, `context_id`, `investigation_id` |
| Quem | `user_email`, `paid_by_group_id` e `paid_by_name` (cópias, sem chave estrangeira), `agent_token_id`, `agent_name` |
| Por quê | `purpose` |
| Quanto | `quoted_cost`, `actual_cost` (`Numeric`, nunca `float`) |
| Pedido | `state`, `client_key` (único por pessoa), `params_hmac`, `external_ref`, `next_check_at`, `give_up_at` |
| Resposta | `blob_key`, `answer_expires_at`, `reused_from` |
| Datas | `created_at`, `settled_at` |

- **As compras não são apagadas com o contexto ou o caso.** São registro financeiro.
- **O gasto é a soma das compras do período**, sem contador separado que possa divergir. Índices por equipe, pessoa e bureau com data.
- **Configuração nova:** moeda, fuso do período e chave do HMAC. Trocar a chave desfaz o reaproveitamento e a busca por documento.

### Reservar sem furar o limite

1. Abrir transação e travar as linhas dos orçamentos que valem, em ordem de `id` (`SELECT … FOR UPDATE`).
2. Somar as compras do período.
3. Se couber, inserir a compra em `reserved` e **confirmar a transação**.
4. Só então chamar o bureau. Nenhuma transação fica aberta durante a chamada.

Se o banco falhar em qualquer passo, a compra não acontece. É o contrário da auditoria, que nunca bloqueia.

## Rotas

| Rota | Para quê |
|---|---|
| As que já rodam uma fonte | Passam a aceitar `purchase` e a devolver `needs_purchase` ou `pending` |
| `GET /api/purchases`, `GET /api/purchases/{id}` | As da pessoa; estado e resposta |
| `/api/admin/budgets` (ler, criar, alterar, apagar) | Orçamentos |
| `/api/admin/purchases` (ler, CSV, corrigir custo) | Conferência com a fatura |

No MCP: `purchase` em `query_source` e `run_entity_action`, e a ferramenta nova `get_purchase`.

## Etapas

Cada uma é útil sozinha. Dá para parar em qualquer uma.

### Etapa 1 · Comprar com limite

`Bureau`, `Purchase`, as duas tabelas, reserva, confirmação na janela, Admin → Bureaus, agentes. Só respostas imediatas. Uma fonte simulada no servidor de desenvolvimento.

**Pronto quando:**
- 30 compras paralelas contra um limite de 10 resultam em exatamente 10, com PostgreSQL;
- nenhum caminho que roda uma fonte paga chama o bureau sem uma linha em `purchases`, com um teste por caminho;
- repetir a mesma `key` não cobra de novo;
- um agente sem permissão recebe a cotação e nada é gasto;
- uma fonte sem `purchase` responde como hoje, com os testes atuais sem mudança.

### Etapa 2 · Respostas que demoram

`Pending`, `collect`, `deliver_purchase`, o laço, a resposta guardada, *Minhas compras*, `get_purchase`, aviso no caso.

**Pronto quando:**
- um pedido sobrevive a reiniciar o servidor;
- dois processos não buscam o mesmo pedido ao mesmo tempo;
- um webhook que chega antes de `run` terminar encontra a compra;
- um webhook repetido não muda nada.

### Etapa 3 · Reaproveitar

Oferta da resposta anterior, `reuse_days`, busca de quem consultou um documento.

**Pronto quando:** quem não lê o caso da compra não fica sabendo que ela existe.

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
| Finalidade vira um clique sem pensar | Lista curta por produto, sem opção "outros" |

## Em aberto

1. **Quais são os dois primeiros bureaus?** Um imediato e um assíncrono reais validam o contrato melhor que qualquer revisão. Sem o segundo, a etapa 2 deve esperar.
2. **Quem administra o orçamento?** Hoje só superusuário. Um gestor por equipe exigiria um papel novo.
3. **O contrato dos bureaus permite guardar e reaproveitar a resposta?** Se não, a etapa 3 cai, e a 2 guarda só até a entrega.
4. **O jurídico confirma as finalidades por produto?**
