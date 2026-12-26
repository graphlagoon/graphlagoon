# 09 · A plataforma é agentic-first para investigar, descobrir padrões e dar crédito?

> Status (2026-12-26): **proposta, nada implementado.** Avaliação com quatro agentes que não conheciam o código, usando o MCP no servidor local com dados sintéticos.

## Resposta

**Para conduzir um caso, sim. Para aprender com os casos, ainda não.** Um agente abre o caso, acha o problema, guarda evidência e propõe a decisão. Mas o que ele descobre fica preso naquele caso: um padrão de fraude ou um score não vira algo que o próximo agente encontre, use na mesma versão e que se possa medir depois.

## O que os testes mostraram

| Trabalho pedido | Resultado | O que faltou |
|---|---|---|
| Mapa do Brasil com 142 lojistas | Achou os 6 lojistas plantados; deixou mapa, tabelas, evidência e resumo em 34 chamadas | Clicar no mapa e chegar aos lojistas no grafo |
| Descobrir um padrão novo | Definiu, reexecutou e comparou com a versão fixada | O padrão virou um caso "General". Casos abertos um a um, ligados por texto; acerto contado à mão |
| Score de crédito e decisão | Score explicável, decisão proposta; o agente refez o número a partir do caso | O cálculo roda fora. Nada aponta o score ao próximo agente nem impede que ele crie outro |
| Aprender com 326 casos | Respondeu bem só a soma por motivo e bandeira | Cerca de 1,05 milhão de caracteres lidos (262 mil tokens). Nada ficou salvo para repetir |

## O que falta

### 1. Definição reutilizável: o principal

Um objeto da organização, fora de qualquer caso, para "isto é o que procuramos" ou "é assim que calculamos".

| Parte | Padrão de fraude | Score de crédito |
|---|---|---|
| Definição | consulta que devolve entidades | consulta que devolve nota e fatores |
| Versão imutável | v1, v2… | v1, v2… |
| Publicação | agente ou pessoa publica; autor, motivo e versão ficam registrados | igual |
| Execução | quem casa hoje, quem é novo | nota da empresa, com os valores de entrada |
| Ligação com casos | casos abertos a partir dela | casos que a usaram |
| Retorno | % confirmado nas decisões | inadimplência observada por faixa |

- **Começar só com SQL/Cypher.** Um score linear cabe em SQL, e assim não é preciso executar código novo no servidor.
- **O tipo de caso aponta para a definição em vigor.** É isso que leva o próximo agente ao mesmo score.
- **Por que a biblioteca atual não basta:** `org_library` guarda texto e sobrescreve. Não tem versão, execução nem ligação com casos, e hoje só um superusuário publica nela. Serve como paliativo: o score pode ir num playbook.

### 2. Perguntar ao conjunto de casos

Somar, agrupar e cruzar casos no servidor, com as permissões de quem pergunta: "valor aberto por motivo", "entidades em mais de um caso", "resultado por tipo". Hoje o agente baixa a fila inteira. O item 1 depende disto para medir acerto.

### 3. Página do agente ligada ao caso

A página HTML poderia enviar uma única mensagem ao app: "selecione estas entidades". O app confere se os ids são do caso e só então seleciona. A página nunca grava, confirma ou decide. Isso serve a mapa, matriz, linha do tempo e curva de score, sem o produto construir cada um.

### 4. Acordar o agente

Reexecutar uma definição por agenda e avisar quando houver novidade. Já é o item A1 do [07](07-ai-first-runtime.md). Só faz sentido depois do item 1.

## O que sobra

O código mostra o tamanho, não o uso. **Medir antes de remover.**

| O que pesa | Evidência | Proposta |
|---|---|---|
| Formas vizinhas de "rodar uma lógica" | Métrica, programa de cluster, ação de menu, enriquecimento, fonte e template de consulta, cada uma com configuração própria | Não criar a sétima: a definição do item 1 reaproveita a consulta que já existe |
| Lista de ferramentas do agente | 55 ferramentas, cerca de 21 mil tokens por conexão; as descrições são 38%, o resto é quase todo esquema | Enxugar os esquemas antes de cortar ferramentas |
| Fila devolvida ao agente | Cerca de 1.350 caracteres por caso | Resposta curta por padrão |
| Grafo como centro de todo caso | Só 26 dos 326 casos testados tinham grafo (dados de seed, não uso real) | Abrir no resumo quando não houver grafo |

## O que não construir

| Ideia | Motivo | O que cobre |
|---|---|---|
| **Quadro livre (canvas)** | Nenhum dos quatro trabalhos precisou. Posição na tela não é registro: não se busca, não se audita | Itens do caso, resumo e página HTML |
| **Mapa nativo** | O agente fez um bom mapa sozinho; o que faltou foi a ligação | Item 3 |
| **Editor de gráficos e painéis** | Mesmo motivo | Item 3 |
| **Motor de decisão em tempo real** | É outro produto; aqui se investiga e se aprende | Exportar a definição aprovada |

Reabrir o quadro livre se equipes reais passarem a montar um por fora para comparar hipóteses.

## Defeitos encontrados, a corrigir antes

1. **Link interno troca o relatório pelo app.** Num HTML do caso, clicar em `<a href="#secao">` carrega o Graph Lagoon dentro do quadro (no teste, a tela de login). Afeta qualquer relatório com índice. Reproduzido isoladamente; rolar por script funciona. Local: `frontend/src/utils/htmlSandbox.ts`.
2. **"Aparece em outros casos" responde vazio sem avisar.** Sem chave de identidade, o id leva o sufixo do item e não casa entre casos. A conta `4471-0` está em dois casos e a busca por `4471-0` devolve `[]`. O agente pode concluir que ela é inédita. A resposta deveria dizer que a entidade não é comparável.
3. **Erros sem explicação.**
   - O limite de 120 requisições por minuto (429) chegou aos quatro agentes como "Server returned an error response". Compartilhar um token entre os testes agravou o problema.
   - Um formato errado em `upload_file` virou `TypeError`, sem dizer o campo.

## Ordem

| Etapa | Entrega | Pronto quando |
|---|---|---|
| 0 | Os três defeitos | Um relatório com índice funciona; a busca diz quando não pode comparar; o 429 diz para esperar |
| 1 | Perguntar ao conjunto de casos | O teste dos 326 casos termina com menos de 50 mil caracteres |
| 2 | Definição com versão, execução e ligação com casos | Um segundo agente, em outro caso, usa o mesmo score sem ser avisado |
| 3 | Acerto por versão | "Quantas vezes este padrão estava certo?" sai numa chamada |
| 4 | Página que seleciona entidades | Clicar em Goiás seleciona os lojistas no grafo |
| 5 | Agenda e aviso | A definição roda sozinha e só avisa se houver novidade |

Os mesmos quatro trabalhos devem ser repetidos depois de cada etapa.

## Decisões necessárias

1. **Um objeto só para padrão e score, ou dois?** Recomendo um, com dois usos: versão, publicação e medição são iguais.
2. ~~Quem publica uma versão?~~ **Decidido em 2026-12-26: aprovação humana não é obrigatória; o agente pode publicar.** O controle passa a ser versão imutável, autor, comparação com a versão anterior e volta à anterior.
3. **O que conta como acerto?** Recomendo que cada resultado do tipo de caso diga se confirma, descarta ou não conclui.

## Limites desta avaliação

- Dados sintéticos, um teste por trabalho e nenhum usuário real.
- Nenhum agente independente tentou refutar a proposta; a checagem foi feita por quem a escreveu.
- Crédito foi testado com uma empresa e um score simples. Regulação, viés e monitoramento de modelo não foram avaliados.

## Referências externas

- Caçada com hipótese, consultas e evidências, que gera regra: [Microsoft Sentinel](https://learn.microsoft.com/en-us/azure/sentinel/hunts).
- Proposta de mudança com revisor: [Foundry Rules](https://www.palantir.com/docs/foundry/foundry-rules/object-model).
- Mapa como modo da mesma visualização: [Linkurious](https://doc.linkurious.com/user-manual/latest/page.html).
- Página isolada que conversa com o app: [MCP Apps](https://raw.githubusercontent.com/modelcontextprotocol/ext-apps/main/specification/2026-01-26/apps.mdx). Não encontramos mensagem padrão de seleção.
