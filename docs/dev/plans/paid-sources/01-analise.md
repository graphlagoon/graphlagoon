# 01 · O que existe e o que o mercado faz

## No Graph Lagoon

| Peça | O que já dá | O que falta |
|---|---|---|
| `TableProvider` (`services/table_providers.py`) | Função assíncrona registrada em código, com parâmetros tipados, origem e `about` | Preço, bureau, resposta que chega depois |
| `run_provider` (`services/menu_action_tables.py`) | **Ponto único:** clique direito, teste da fonte e agentes passam por ele | Nunca devolve `running`; corta no `timeout_seconds` |
| `EnrichmentProvider` | Propriedades para muitos itens de uma vez | Pode rodar após cada consulta de cada usuário. A própria documentação avisa que não há cache nem limite |
| Grupos (`services/groups.py`) | Equipes por e-mail, grupo Databricks ou claim do IdP | Nenhum limite de uso |
| Auditoria (`services/audit.py`) | Quem fez o quê | **Não serve de registro de gasto:** se gravar falha, a ação segue |
| `source_status` | Última resposta e última falha | Só a última, por contexto e fonte |
| `services/async_job.py` | Enviar, acompanhar, cancelar | Vive na memória de um processo |
| Itens de caso | Evidência versionada, com hash e proveniência | Ligação com a compra que a gerou |

A base de providers serve. Faltam o preço, o registro da compra e a espera.

**Ponto a corrigir no caminho:** `query_source` grava os `params` na auditoria. Em uma fonte paga, isso pode ser um CPF.

## No mercado

| Produto | O que faz | O que aproveitar |
|---|---|---|
| **Maltego** | Créditos mensais. Admin limita cada pessoa a uma [porcentagem do total](https://docs.maltego.com/en/support/solutions/articles/15000061980-assign-credit-limits-of-maltego-data). [Logs de uso](https://support.maltego.com/en/support/solutions/articles/15000059916-credits-usage-logs) por pessoa e execução. Conectores com chave própria ficam fora dos créditos | Limite por pessoa com gasto visível. Evitar o ponto cego: aqui, a chave do cliente é o caso principal |
| **Cortex / TheHive** | Limite por dia ou mês, por organização e analisador. [Cache de relatórios](https://github.com/TheHive-Project/Cortex/blob/master/conf/application.sample) e opção de forçar consulta nova. [Jobs com estado](https://docs.strangebee.com/cortex/api/api-guide/) | O modelo mais próximo: código define o analisador, admin define o limite. Um [pedido de usuários](https://github.com/TheHive-Project/Cortex/issues/125) mostra o erro a evitar: limite por variação do analisador, quando a cota costuma valer para ele inteiro |
| **Palantir Foundry** | [Checkpoints](https://www.palantir.com/docs/foundry/checkpoints/overview): pede justificativa configurável antes de ações sensíveis e guarda para revisão | Pedir a finalidade no momento da compra |
| **LiteLLM** (gasto com IA) | Orçamentos por equipe, membro e pessoa. [Reserva](https://docs.litellm.ai/docs/proxy/budget_reservation) antes da chamada e acerto depois | Reservar antes de chamar. Em um [teste de terceiro](https://dev.to/harshit3355/30-requests-a-cap-of-10-do-litellm-budgets-hold-under-load-49m1), sem reserva, 30 chamadas paralelas furaram um limite de 10 |
| **Taktile, Provenir, Alloy** (decisão de crédito) | Catálogos de conexões prontas; a Taktile cita [cache](https://taktile.com/articles/maximizing-third-party-data-roi-a-3-step-process) nos conectores | Não competir em catálogo. O valor aqui é comprar **dentro do caso** e guardar a resposta como evidência |

**Não encontrado:** controle de gasto com bureaus em Quantexa, Gotham, Taktile, Provenir ou Alloy. Pode existir em documentação fechada.

## Os bureaus no Brasil

**O preço varia centenas de vezes.** A [BigDataCorp](https://docs.bigdatacorp.com.br/plataforma/docs/tabela-de-pre%C3%A7os) tem conjuntos de dados a R$ 0,06. Uma [revenda da Serasa](https://www.soawebservices.com.br/serasa-experian) cobra até R$ 24,00. Contar só pedidos trata os dois como iguais, então o orçamento precisa das duas medidas.

**O preço pode ser consultado antes.** A BigDataCorp tem uma [API de preços](https://docs.bigdatacorp.com.br/plataforma/reference/api-de-pre%C3%A7os-requisicao) gratuita, que recebe a API e os conjuntos de dados. Por isso o preço pode ser uma função.

**O assíncrono tem mais de um formato:**

| Bureau | Como a resposta chega |
|---|---|
| [BigDataCorp](https://docs.bigdatacorp.com.br/plataforma/reference/chamadas-assincronas-requisicao) | Devolve um `QueryId` e entrega por **webhook ou e-mail**. A página não descreve polling do resultado. [Outra chamada](https://docs.bigdatacorp.com.br/plataforma/reference/chamadas-assincronas-obter-metadado) informa o estado do envio |
| [Persona](https://docs.withpersona.com/api-reference/reports) | Relatório `pending`, `ready` ou `errored`, com webhook |
| [Middesk](https://docs.middesk.com/lifecycle-of-business) | Estados próprios, por webhook ou polling |

Não achei documentação pública da Serasa nem da Neoway sobre chamadas assíncronas.

## O que a lei pede do desenho

> Leitura técnica, não parecer. Validar com o jurídico antes da etapa 1.

- **A finalidade importa.** O [art. 7º da Lei 12.414](https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2011/lei/l12414.htm) limita os dados do cadastro positivo a análise de risco de crédito e a apoio a crédito e a transações com risco financeiro. Investigação de fraude não aparece com esse nome. Cada produto deve declarar as finalidades que aceita.
- **O consultado pode saber quem consultou.** O art. 6º prevê informar os consulentes dos seis meses anteriores. É preciso saber responder quem consultou, em qual caso e por quê.
- **Reaproveitar uma resposta é um novo uso do dado.** Também precisa de finalidade e registro, mesmo sem custo.
