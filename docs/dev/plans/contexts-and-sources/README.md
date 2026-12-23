# Contextos e fontes: criar, conectar e deixar os agentes acharem

> Status (2026-12-23): **implementado**, as quatro etapas, com a criação em uma página (A). As telas de `screens/` são os mockups; o produto está em `docs/guide/sources.md` e `docs/guide/getting-started.md`, e as decisões no `decision_log.md`. A análise descreve o que havia **antes**.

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

## Decisões tomadas

1. **Criar em uma página (A).** A janela antiga deixou de criar; só edita, por partes.
2. **Kafka direto só como exceção**, dito no guia. O Graph Lagoon não ganhou dependência de Kafka.
3. **O último estado de cada fonte é guardado** (tabela `source_status`, migração 021).

## O que mudou em relação às telas

- As abas são quatro: **Settings** reúne o que os mockups separavam em *Graph*, *Case settings* e *Look*.
- **"Not answering" virou "Last question failed"**: uma falha pode ser da pergunta, não da fonte.
- Só se guarda o **código** da falha, não a mensagem, que pode citar o dado de quem perguntou.
- **"Last questions from agents" (D6) não foi feito**: mostraria a um leitor o que os agentes dos outros perguntam. Está na auditoria do admin.
- Trocar o que uma fonte lê é possível ao editar, mantendo o nome que ações e agentes usam.
