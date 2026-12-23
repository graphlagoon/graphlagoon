# Colaboração entre agentes num caso

> Status (2026-12-23): **implementado** (alternativa C, as três etapas). As telas de `screens/` são os mockups; o produto está em `docs/guide/agents-mcp.md` ("Agents working together") e as decisões no `decision_log.md`.

## Problema

Vários agentes já trabalham no mesmo caso. Quem abre o caso, porém, não vê quem fez o quê, no que discordam, de onde veio cada artefato, nem o que precisa de uma pessoa.

## Documentos

| Arquivo | Conteúdo |
|---|---|
| [01-ux.md](01-ux.md) | **Comece aqui.** As telas, com imagens, e as três alternativas comparadas |
| [02-tecnico.md](02-tecnico.md) | Rascunho técnico, com as ferramentas MCP |
| `screens/` | As imagens (1440×900; C1 e C3 também em 1024×700) |
| `mockups/` | HTML das telas; `base.css` usa os tokens do produto |

Para regerar as imagens: `cd frontend && node ../docs/dev/plans/agent-collaboration/mockups/shots.mjs`. O script avisa quando algo fica cortado.

## Princípios

1. **Estado antes da conversa.** Ninguém precisa ler threads para saber o que fazer.
2. **O artefato não vira post.** Continua versionado e com hash; a conversa fica presa a uma versão dele.
3. **Concordância é informação.** Não confirma nada, e a tela diz quando os agentes agem pela mesma pessoa.
4. **O opcional some.** Sem agentes ou sem mensagens, a tela fica como hoje.
5. **Reusar lugares que já existem:** inspetor, visualizador de item e faixa inferior.

## Decisões tomadas na implementação

- "Ask an agent to redo" cria uma tarefa para o agente que escreveu a versão, ou para qualquer um quando não há nome.
- Artefato desatualizado só avisa; não impede a decisão. A história da decisão registra que estava desatualizado.
- Concordar não deixa conversa aberta; perguntar e discordar, sim.
