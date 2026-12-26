# 03 · Bureaus assíncronos

> **Adiado.** A primeira versão é só síncrona. Este desenho serve para a etapa 1 não fechar a porta, e deve ser revisto com o primeiro sistema assíncrono real.
>
> Aqui o Graph Lagoon precisa guardar a resposta entre a chegada e a leitura. É uma espera curta, com prazo, não um cache.

## O contrato

`run` pode devolver um pedido no lugar da tabela. A resposta chega por um de dois caminhos, e o bureau é que determina qual:

| Caminho | Quando usar | Quem escreve o quê |
|---|---|---|
| **Buscar** | O bureau tem uma consulta de estado | O provider declara `collect`; o Graph Lagoon chama de tempos em tempos |
| **Entregar** | O bureau só chama um webhook | O desenvolvedor recebe na aplicação dele e chama `deliver_purchase` |

**Buscar:**

```python
async def lawsuits(request):
    order = await bureau.create(request.params["cnpj"], idempotency_key=str(request.purchase_id))
    return Pending(ref=order.id, check_after=timedelta(minutes=2), give_up_after=timedelta(hours=48))

async def collect(order):                    # order.ref, order.purchase_id
    report = await bureau.get(order.ref)
    if report.status == "pending":
        return Pending(ref=order.ref, check_after=timedelta(minutes=5))
    return TableProviderResult(columns=[...], rows=[...], cost=report.cost)

TableProvider(name="lawsuits", run=lawsuits, collect=collect, purchase=Purchase(...))
```

**Entregar:**

```python
@host_app.post("/hooks/bureau/{purchase_id}")
async def hook(purchase_id: UUID, request: Request):
    verify_signature(request)                # do desenvolvedor: cada bureau assina de um jeito
    await deliver_purchase(purchase_id, to_result(await request.json()))
```

- **O número da compra existe antes da chamada.** Ele vai na URL do webhook, então a resposta encontra a compra mesmo que chegue antes de `run` terminar.
- **O Graph Lagoon não abre rota pública.** Autenticar um webhook depende do bureau, e a rota aceita conteúdo de fora. Se a rede não deixa o bureau entrar, só serve um bureau com busca.
- **`collect` e `deliver_purchase` não têm o token do usuário.** Usam as credenciais do serviço.

## Os estados

| Estado | Significa | Conta no orçamento |
|---|---|---|
| `reserved` | Saldo separado, bureau ainda não respondeu à chamada | Preço máximo |
| `pending` | O bureau aceitou; a resposta vem depois | Preço máximo |
| `answered` | Resposta guardada | Custo real |
| `failed` | O provider informou a falha e se houve cobrança | Real, ou zero |
| `uncertain` | Não se sabe se cobrou | Preço máximo |
| `expired` | Passou de `give_up_after` | Preço máximo |

**Na dúvida, conta como gasto.** Só o provider libera o saldo, com `TableProviderError("…", charged=False)`. Um superusuário pode corrigir o custo com motivo, e isso fica na auditoria.

`expired` ainda aceita uma entrega atrasada: a resposta foi paga e não deve ser jogada fora.

## Quem busca

Um laço no servidor verifica os pedidos vencidos. Ele só liga se houver uma fonte com `collect`.

- **Vários processos não buscam o mesmo pedido.** Cada um toma o pedido com um `UPDATE` condicionado a `next_check_at`, que já adia a próxima verificação. Se o processo cair, outro retoma.
- **Quem abre a janela não espera o laço.** Ler um pedido vencido também dispara a busca, pelo mesmo `UPDATE`.

Isso não contraria a regra de que [nada sonda uma fonte](../contexts-and-sources/03-tecnico.md): aqui se busca um pedido já pago. Buscar só quando alguém olha seria mais simples, mas uma resposta paga poderia vencer no bureau sem ninguém ver.

## O que pode dar errado

| Situação | O que acontece |
|---|---|
| Clique duplo ou repetição do agente | Mesma `key`: devolve a mesma compra |
| Servidor cai durante a chamada | A compra fica em `reserved`; passado o `timeout_seconds`, é lida como `uncertain`, sem depender do laço |
| `run` passa do tempo | `uncertain`. **Não tenta de novo sozinho**: poderia pagar duas vezes |
| Webhook repetido | A primeira entrega vale; as outras são ignoradas |
| Webhook nunca chega | `expired` em `give_up_after`. Se o bureau guarda o resultado, o desenvolvedor chama `deliver_purchase` depois |
| Falha ao buscar | Tenta de novo com espera crescente. Buscar não cobra; se o bureau cobrar por busca, `collect` não serve |
| Pessoa perdeu acesso ao caso ou contexto | A resposta é guardada, e o acesso é conferido ao ler |
| Fonte removida do código com pedidos abertos | O pedido fica parado, e Admin → Bureaus o mostra |
| Pessoa cancela | Fecha a espera, não a compra. Cancelar no bureau fica fora desta proposta |

## O que a pessoa e o agente veem

- **No caso:** *Relatório de processos · pedido há 3 h · até R$ 18,00*. Quando chega, entra em "o que precisa de você" de quem pediu.
- **Fora de um caso:** em *Minhas compras*.
- **Agente:** `query_source` devolve `pending` com `purchase_id` e quando voltar. Uma ferramenta nova, `get_purchase`, lê o estado e a resposta. O agente não fica preso esperando.

**A resposta não vira evidência sozinha.** Uma pessoa ou um agente a adiciona ao caso, como hoje.
