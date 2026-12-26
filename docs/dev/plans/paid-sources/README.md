# Fontes pagas: bureaus, compras e orçamentos

> Status (2026-12-26): **proposta, nada implementado.** Decisões 1 e 2 tomadas; as demais são recomendação.

## O problema

Investigar custa dinheiro por pergunta: um score, um relatório de crédito, um processo judicial. Hoje uma fonte registrada pode chamar um bureau, mas o Graph Lagoon não sabe que a chamada é paga. Não há preço, limite, registro do gasto, nem como esperar uma resposta que leva horas.

## Respostas curtas

| Pergunta | Resposta |
|---|---|
| Precisa de um cadastro de bureaus? | **Não de um cadastro pela tela.** O bureau é declarado no código, ao lado da fonte. O que se edita na tela são os orçamentos. |
| Bureau pode ser só semântica sobre os providers? | **O bureau, sim. A compra, não.** O bureau é um nome que agrupa fontes. A compra precisa de registro próprio, porque é ela que gasta, espera e responde. |
| E os bureaus assíncronos? | **O provider ganha dois caminhos para a resposta:** o servidor busca (polling) ou o bureau entrega (webhook). O pedido fica gravado no banco. |
| Dá para usar os jobs que já existem? | **Não.** `services/async_job.py` guarda os jobs em memória: um reinício perderia uma consulta já paga. |
| Orçamento por pessoa e equipe? | **Sim, em pedidos ou em custo.** A equipe é o grupo que já existe em Admin → Groups. |

## A ideia em uma frase

**Uma fonte paga é uma fonte comum que declara preço, e cada pergunta a ela vira uma linha em uma tabela de compras.** Essa linha serve para somar o orçamento, acompanhar o pedido assíncrono e reaproveitar a resposta.

## Documentos

| Arquivo | Conteúdo |
|---|---|
| [01-analise.md](01-analise.md) | O que existe hoje e o que o mercado faz, com fontes e lacunas |
| [02-desenho.md](02-desenho.md) | Conceitos, orçamento, telas, agentes, dados pessoais |
| [03-assincrono.md](03-assincrono.md) | Bureaus assíncronos: contrato, estados, falhas |
| [04-etapas.md](04-etapas.md) | Dados, rotas, etapas com critério de pronto, riscos |

## O que evita a maçaroca e a rigidez

| Regra | Evita |
|---|---|
| **Três conceitos:** bureau (nome), compra (registro), orçamento (limite) | Maçaroca: tipos paralelos de fonte, de job e de permissão |
| **Um só ponto de cobrança**, em `menu_action_tables.run_provider` | Maçaroca: um caminho que gasta sem contar |
| **Orçamento é uma linha com campos fixos**, sem linguagem de regras | Maçaroca: ninguém saber por que foi bloqueado |
| **Preço pode ser um número ou uma função** | Rigidez: faixas, pacotes e preço por parâmetro |
| **O que varia por bureau fica no código do provider** | Rigidez: um formulário que nunca cobre o próximo bureau |
| **Fonte sem preço continua igual** | Rigidez: obrigar todo provider a mudar |

## Decisões

**Tomadas em 2026-12-26**

1. **Cada compra sai de uma equipe só.** Com várias possíveis, a pessoa escolhe ao confirmar.
2. **Um agente só gasta onde o orçamento permitir.** A opção vem desligada.

**Recomendadas, a confirmar antes da etapa 1**

3. **Sem orçamento, não compra.** O orçamento é também a permissão, e superusuário não escapa dele.
4. **Uma moeda por instalação**, sem câmbio.
5. **Só fontes que respondem com tabela podem ser pagas.** Enriquecimento pode rodar sozinho a cada consulta e fica de fora.
6. **Compra real exige banco.** Em memória, só fontes marcadas como simulação.
