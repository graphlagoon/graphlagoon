# Contextos e fontes: criar, conectar e deixar os agentes acharem

> Status (2026-12-23): **plano, nada implementado**. As telas são mockups com dados fictícios. Falta escolher a forma de criar (A ou B) e decidir as perguntas no fim.

## O problema

Criar um contexto é um formulário único de quase três telas de altura. As fontes externas ficam no fim dele, com nomes que só quem programou entende. E um agente não acha uma fonte pelo que ela responde.

## Respostas curtas

| Pergunta | Resposta |
|---|---|
| Um provider pode consumir uma API? | **Sim, hoje.** É uma função Python assíncrona registrada no servidor. |
| E um tópico Kafka? | **Não há suporte pronto.** O código pode ler Kafka, mas o caminho certo é um job gravar o tópico numa tabela e a fonte ler a tabela. Ver [D9](02-ux.md#d9--api-e-kafka-por-onde-o-dado-passa). |
| O agente descobre as fontes pelo MCP? | **Só se já souber o contexto.** Dentro dele, a descrição é boa. A busca entre contextos ignora as fontes. |
| Ele sabe como chamar? | **Quase.** Recebe parâmetros, limites e colunas, mas monta a chamada sozinho e não sabe de onde vem o dado nem até quando ele vale. |

## Documentos

| Arquivo | Conteúdo |
|---|---|
| [01-analise.md](01-analise.md) | O que existe hoje, com o que foi testado |
| [02-ux.md](02-ux.md) | **As telas**, com imagens |
| [03-tecnico.md](03-tecnico.md) | O que mudar no servidor e no MCP, em etapas |

`screens/atual-*.png` são telas do produto de hoje. As outras saem de `mockups/`: `cd frontend && node ../docs/dev/plans/contexts-and-sources/mockups/shots.mjs`.

## Princípios

1. **Criar é curto.** Só as tabelas, a conferência e o nome. O resto tem lugar próprio depois.
2. **Mostrar o grafo antes de salvar.** Cinco arestas reais valem mais que nove campos de coluna.
3. **Nomear pelo que faz.** "Answers with a table", e não "table provider".
4. **A pessoa testa a mesma pergunta que o agente fará.**
5. **Quem registra é o desenvolvedor; quem libera é o autor do contexto.** Isso não muda: é a barreira de acesso atual.

## Decisões em aberto

1. **Criar em uma página (A) ou em passos (B)?** Recomendo A.
2. **Documentar a leitura direta do Kafka?** Recomendo só como exceção, para poucos eventos recentes de uma chave.
3. **Guardar o último estado de cada fonte?** Exige uma tabela nova. Recomendo, mas só na etapa 4.
