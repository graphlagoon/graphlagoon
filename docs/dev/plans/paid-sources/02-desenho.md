# 02 · O desenho

## Três conceitos

| Conceito | O que é | Onde se define | Quem define |
|---|---|---|---|
| **Bureau** | Nome que agrupa fontes de um mesmo contrato | Código | Desenvolvedor |
| **Compra** | Uma pergunta paga: quem, para quê, quanto, estado e resposta | Tabela `purchases` | Criada a cada pergunta |
| **Orçamento** | Limite de pedidos ou de custo por período | Tabela `budgets`, em Admin | Superusuário |

A fonte continua sendo um `TableProvider`. Declarar a compra é o que a torna paga:

```python
serasa = Bureau("serasa", label="Serasa Experian")

TableProvider(
    name="serasa-credit-report", run=credit_report, about="cpf",
    params=[ParamSpec("cpf", required=True), ParamSpec("detail", choices=["basic", "full"], default="basic")],
    purchase=Purchase(
        bureau=serasa,
        price=lambda params: Decimal("24.00") if params["detail"] == "full" else Decimal("5.40"),
        purposes=("credit_risk",),      # o que o contrato e a lei aceitam
        reuse_days=30,                  # 0 (padrão): nunca reaproveita
        keep_days=180,                  # por quanto tempo guardar a resposta
    ),
)
```

Os valores são ilustrativos.

- **`price`** é um `Decimal` ou uma função dos parâmetros, que pode ser assíncrona. Devolve o **máximo** que a pergunta pode custar.
- **O custo real** pode vir na resposta (`TableProviderResult(cost=…)`). Sem ele, vale o preço cotado.
- **Se não der para saber o preço, não compra.**

### Por que não cadastrar bureaus pela tela

Um cadastro útil teria URL, credencial e mapeamento de campos. Quem o editasse faria o servidor chamar qualquer endereço, o que o [plano de fontes](../contexts-and-sources/03-tecnico.md) já recusou. E cada bureau tem autenticação, erros e assincronia próprios: o formulário viraria uma linguagem de programação ruim.

O custo dessa escolha é que mudar um preço fixo exige deploy. Quem precisar evitar isso faz `price` ler de uma tabela ou da API de preços do bureau.

## Orçamento

Uma linha, sempre com os mesmos campos:

| Campo | Valores | Exemplo |
|---|---|---|
| Para quem | uma pessoa, uma equipe, **cada membro** de uma equipe, todos | Cada membro de *Fraude PJ* |
| Em quê | um bureau ou todos | Serasa |
| Medida | pedidos ou custo | custo |
| Limite e período | por dia, por mês ou total | R$ 500 por mês |
| Agentes podem gastar | sim ou não (padrão) | não |

### Como se decide uma compra

1. **Quem paga.** O servidor lista as equipes da pessoa que têm orçamento para o bureau. Uma: é ela. Várias: a pessoa escolhe, e a última escolha vem marcada. Nenhuma: vale o orçamento da pessoa ou o de todos.
2. **Quais limites valem.** Os da equipe pagadora, o de cada membro dela, o da pessoa e o de todos.
3. **Precisa haver ao menos um, e todos precisam ter saldo.** Se um agente compra, todos precisam permitir agentes.
4. **Reserva.** O custo máximo é gravado antes de chamar o bureau e acertado depois.

O bloqueio diz qual limite barrou e quando renova: *"Fraude PJ usou R$ 492 de R$ 500 em Serasa neste mês. Esta consulta custa R$ 24,00. Renova em 1º de janeiro."*

**Exemplo.** Ana está em *Fraude PJ* (R$ 5.000 por mês, R$ 500 por membro) e tem limite pessoal de 10 pedidos por dia. Ao comprar pela equipe, os três precisam ter saldo. A soma da equipe conta a compra uma vez.

### O que muda com o tempo

- **Sair da equipe não muda o passado.** A equipe pagadora fica gravada na compra, com o nome.
- **Apagar uma equipe apaga seus orçamentos, não suas compras.**
- **Mudar o limite vale na hora**, contando o que já foi gasto no período.
- **O custo real pode passar da reserva.** É registrado como veio, e a próxima compra é barrada.

### O que fica de fora

Hierarquia de equipes, transferência de saldo, acúmulo de um mês para o outro, câmbio e fluxo de aprovação. Se um limite for apertado, um superusuário o aumenta, e isso fica na auditoria.

## As telas

### Antes de comprar

A janela da tabela, que já existe, ganha um passo. Nada é gasto até confirmar.

```
┌ Relatório de crédito · Serasa Experian ─────────────────────┐
│ CPF     ***.456.789-**          Detalhe  [ completo ▾ ]     │
│                                                             │
│ Custa até R$ 24,00                                          │
│ Pagar com   (•) Fraude PJ       restam R$ 312 este mês      │
│             ( ) Crédito Varejo  restam R$ 1.040 este mês    │
│ Finalidade  [ Análise de risco de crédito ▾ ]               │
│                                                             │
│ Comprada há 6 dias neste caso.      [ Usar essa, sem custo ]│
│                              [ Cancelar ] [ Comprar ]       │
└─────────────────────────────────────────────────────────────┘
```

O preço também aparece antes do clique, no menu de contexto e na página de fontes. **Testar uma fonte paga também compra**, e passa pela mesma confirmação.

### Depois

- **Resposta imediata:** a tabela, como hoje, com custo e data. *Add to case* leva o número da compra na proveniência.
- **Resposta demorada:** *"Pedido enviado. Pode fechar; ele aparece no caso quando chegar."* Ver [03](03-assincrono.md).

### Quem acompanha

| Tela | Mostra |
|---|---|
| **Minhas compras** | Pedidos pendentes, respostas, saldo da pessoa e das suas equipes |
| **Admin → Bureaus** | Bureaus e suas fontes; orçamentos com gasto e barra; compras com filtro e CSV para conferir com a fatura |
| **O caso** | Compras feitas nele e o total |

## Agentes

Sem ferramenta nova para comprar: as que perguntam passam a responder com a cotação.

1. O agente chama `query_source` e recebe `needs_purchase`: preço, equipes com saldo, finalidades e compra reaproveitável.
2. **Se o orçamento permite agentes**, chama de novo com `purchase={"max_cost": "24.00", "pay_with": "…", "purpose": "…", "key": "…"}`.
3. **Se não permite**, recebe `AGENT_MAY_NOT_BUY` e pode criar uma tarefa no caso para uma pessoa comprar. As tarefas já existem.

`max_cost` é o que foi aceito: se o preço subiu, volta uma nova cotação. `key` evita comprar duas vezes ao repetir a chamada. A tela usa os mesmos dois campos.

`list_contexts` e `describe_context` mostram o preço, para o agente preferir o que já é grátis.

## Reaproveitar uma resposta

- **Vale para a mesma fonte com os mesmos parâmetros**, dentro de `reuse_days`.
- **Só para quem comprou ou para quem lê o caso onde foi comprada.** Ler o contexto não basta: a compra teve uma finalidade.
- **É sempre oferecida, nunca automática**, com a idade à vista. Um score de 29 dias pode não servir.
- **Gera uma linha de custo zero**, com a nova finalidade.

## Dados pessoais

| Dado | Tratamento |
|---|---|
| Parâmetros (CPF, CNPJ) | Na compra, só um HMAC com chave do servidor, para achar repetições. Hash simples de CPF se quebra por tentativa |
| Resposta | Arquivo separado, apagado após `keep_days`. A linha da compra fica |
| O que foi para o caso | Segue a retenção do caso |
| Auditoria | Fonte, custo e finalidade, sem parâmetros |

Consequência do HMAC: para saber quem consultou um CPF, o admin digita o CPF e o servidor compara. A lista de compras nunca mostra o documento.
