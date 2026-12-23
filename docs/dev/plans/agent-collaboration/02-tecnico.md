# 02 · Rascunho técnico

> **A rever depois da escolha da UX** ([01-ux.md](01-ux.md)). Nada aqui foi implementado.
> Levantado sobre o código em 2026-12-23.

## O que já existe

- Vários agentes por caso, um token nomeado para cada. O diário (`investigation_events`) guarda nome do agente e pessoa.
- Itens com versões imutáveis e hash; anotações com sugerido/confirmado; tarefas com `agent_name`; `changes_since`.
- Atualização ao vivo da página do caso.

## O que falta, por tela

| Tela | Falta |
|---|---|
| C1 resumo | Rota que junte pendências, agentes e mudanças desde a última visita |
| C2 história | Nome do agente em itens, versões e anotações; rota de história; posições por versão |
| C3 origem | `based_on` por versão (hoje só alguns resultados, como o join, guardam os pais) |
| C4 por agente | Filtro por agente no diário; início e fim do trabalho (`claim_task`) |
| C5 mensagens | Mensagens, respostas e posições |

## Etapa 1: base

- Migração `019`: `agent_name` em `case_items`, `case_item_versions` e `case_annotations` (backfill pelo diário, menos nas versões, que não guardam o token); `based_on` `[{item_id, version}]` em `case_item_versions`.
- `based_on` em `add_item`, `upload_file` e `write_brief`; preenchido pelo servidor em join, resultado promovido e `run_query`. Não adivinhar nos demais.
- `expected_version` em nova versão e no brief: `409 ITEM_CHANGED` se mudou. Hoje dois agentes que reescrevem o brief se sobrescrevem sem aviso.
- `claim_task` com prazo, atômico (linha travada). Alimenta "working until" e as barras de C4.

## Etapa 2: leitura humana

- `GET /api/investigations/{id}/collaboration` (C1) e `GET .../items/{item_id}/history` (C2), calculadas do diário, versões e decisões. Sem texto gerado por IA.
- "Still valid" (C3) grava quem conferiu e contra qual versão; não altera `based_on`.

## Etapa 3: conversa opcional

- Kind de anotação `message`: `{text, reply_to?, to?, stance?: agree|disagree, item_version?, state}`. Um nível de respostas; texto imutável; limite por thread contra agentes em loop.
- Um agente só resolve a thread que abriu; a pessoa com escrita resolve qualquer uma. Hoje `_agent_may_edit` aceita qualquer agente: precisa comparar o token.
- `case_entities.find_cases` deve ignorar `message`, ou uma conversa cria um falso "seen in other cases".
- MCP: `post_message` e `list_messages`. Ninguém é obrigado a usar.

## Regras

- Acordo entre agentes nunca confirma sugestão nem conta como quatro olhos.
- Mensagem não é ordem: trabalho se pede com tarefa; o texto chega ao agente como dado não confiável.
- Agentes não são acordados por mensagem; leem quando consultam o caso. A UI não deve sugerir resposta imediata.

## A testar

Dois agentes no mesmo brief (o segundo recebe 409 e nada se perde); dois `claim_task` simultâneos em Postgres; `based_on` inválido; hash da decisão ainda verificado; leitor só vê o que pode ver.
