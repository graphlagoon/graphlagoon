/**
 * Agent guides: the reference half of the "Ask an AI" prompts (label
 * templates, looks and icons, cluster programs, custom metrics, right-click
 * actions, enrichments), rewritten only where they say where an answer goes.
 *
 * One source: every section below comes from the same functions and constants
 * the "Ask an AI" builders use, so the prompt a person copies and what an MCP
 * agent reads cannot drift apart. `npm run agent-guides` writes them as
 * markdown into the Python package (api/graphlagoon/mcp/guides/), where the
 * MCP server serves them as `guide://<topic>` resources and the `get_guide`
 * tool; `agentGuides.test.ts` fails when those files are stale.
 */

import { LAYOUT_ALGORITHMS } from '@/types/graph'
import { CLUSTER_PROGRAM_ANSWER_FORMAT, CLUSTER_PROGRAM_EXAMPLE, CLUSTER_PROGRAM_RUNTIME } from './clusterProgramSkill'
import { contextMenuActionReference } from './contextMenuActionSkill'
import { CUSTOM_METRIC_EXAMPLES, CUSTOM_METRIC_JSON_SHAPE, CUSTOM_METRIC_RUNTIME } from './customMetricSkill'
import {
  ENRICHMENT_ENTRY_REFERENCE,
  PROVIDER_ENTRY_RULES,
  TABLE_SOURCE_ENTRY_RULES,
  TABLE_SOURCE_INTRO,
  enrichmentQueryReference,
} from './enrichmentTablesSkill'
import { labelTemplateReference } from './labelTemplateSkill'
import { iconCatalog, stylePresetReference } from './stylePresetSkill'

export interface AgentGuide {
  topic: string
  title: string
  /** One line: what the guide covers, for the guide list. */
  summary: string
  markdown: string
}

/** Where a look goes, said once for the guides that write one. */
const LOOK_PLACES = `- **An exploration**: the \`look\` argument of \`create_exploration\` /
  \`edit_exploration\` (only the keys you give change; a key given as null goes
  back to its default).
- **A context's default look** (applied when the context opens with no
  exploration, and on a case canvas whose item has no look):
  \`default_behaviors.look\` in \`apply_config(kind="context")\` — author-scoped
  tokens only, on a context the person owns and nobody else sees.`

const READ_FIRST = `Read the context first: \`describe_context\` gives its node and relationship
types, properties, query templates, sources and enrichments. Use only names it
lists. Check a document with \`validate_config\` before \`apply_config\`.`

function guide(topic: string, title: string, summary: string, intro: string, ...sections: string[]): AgentGuide {
  const body = sections.map((s) => s.trim()).join('\n\n')
  return {
    topic,
    title,
    summary,
    markdown: `# ${title}\n\n${intro.trim()}\n\n${body}\n`,
  }
}

export function buildAgentGuides(): AgentGuide[] {
  const layouts = LAYOUT_ALGORITHMS.filter((a) => a !== 'trace-layers')
  return [
    guide(
      'labels',
      'Label templates',
      'The text on nodes and edges and in tooltips: placeholders, modifiers, dates, conditionals (textFormat).',
      `Label templates decide the text drawn on each node and edge and the hover
tooltips. They live in a look's \`textFormat\`:

${LOOK_PLACES}

\`textFormat\` is \`{"defaults": {"nodeTemplate", "edgeTemplate",
"nodeTooltipTemplate", "edgeTooltipTemplate"}, "rules": [...]}\`. In a look, give
each rule an \`id\` and \`"scope": "context"\` (see the \`look\` guide for the
whole shape).

${READ_FIRST}`,
      labelTemplateReference(),
    ),
    guide(
      'look',
      'Looks: colors, icons, labels, layout, sizing',
      'The style-preset block a look is made of: colors and icons per type, textFormat, layout, visual mapping, property visibility, and the icon names.',
      `A look is how a graph is drawn. Its keys are a style preset's:

${LOOK_PLACES}

${READ_FIRST}`,
      stylePresetReference(layouts, null),
    ),
    guide(
      'icons',
      'Icon names',
      'Every icon name the canvas can draw; any other name draws nothing.',
      `Icons are set per type in a look (\`nodeTypeIcons\`, \`edgeTypeIcons\`) and per
property value (\`nodePropertyIconConfigs\`); see the \`look\` guide.`,
      iconCatalog(),
    ),
    guide(
      'cluster-programs',
      'Cluster programs',
      'JavaScript that groups nodes into clusters: what it receives, what it returns, its parameters.',
      `A cluster program is a context's \`cluster_programs\` entry, written with
\`apply_config(kind="context")\` (author-scoped tokens only). Each entry is the
object under "Answer format" plus a \`program_id\`: a stable unique string, kept
when you change the program. Whatever you write or change is saved held:
by default it never runs until a person reads it and turns it on.

${READ_FIRST}`,
      CLUSTER_PROGRAM_RUNTIME,
      CLUSTER_PROGRAM_ANSWER_FORMAT,
      CLUSTER_PROGRAM_EXAMPLE,
    ),
    guide(
      'custom-metrics',
      'Custom metrics',
      'JavaScript evaluated per node or edge that yields a number, text or flag: inputs, sandbox, examples.',
      `A custom metric is a context's \`metric_definitions\` entry, written with
\`apply_config(kind="context")\` (author-scoped tokens only). Each entry is the
object below plus an \`id\` (letters, digits, \`_\` and \`-\`; keep it when you
change the metric); \`describe_config("context")\` has the full schema. What
you write or change is saved held (by default) and never runs until a person
turns it on.
A numeric metric can size nodes in a look as \`custom:<id>\`.

${READ_FIRST}`,
      CUSTOM_METRIC_RUNTIME,
      CUSTOM_METRIC_EXAMPLES,
      `## The entry\n\n${CUSTOM_METRIC_JSON_SHAPE}`,
    ),
    guide(
      'context-menu-actions',
      'Right-click actions',
      'Context-menu actions: open a URL, copy text, run a query template or a table source, show a table, show the same value.',
      `Right-click actions are a context's \`context_menu_actions\`, written with
\`apply_config(kind="context")\` (author-scoped tokens only). Give each action a
unique \`id\`. An action that runs code (an \`open-url\`, a \`show-table\`
program) is saved turned off (by default) until a person turns it on.

Where this guide says "the template list below" or "Table sources of this
context below", read them from \`describe_context\` (query templates and
\`sources\`): use only names and ids it lists. \`YOUR_APP_HOST\`,
\`YOUR_CONTEXT_ID\` and \`YOUR_EXPLORATION_ID\` stand for the real values.

${READ_FIRST}`,
      contextMenuActionReference([], 'https://YOUR_APP_HOST/graph/YOUR_CONTEXT_ID', 'exploration=YOUR_EXPLORATION_ID'),
    ),
    guide(
      'enrichment-tables',
      'Enrichments',
      'A context\'s enrichment_tables: authorized tables, node lookups, enrichment queries over graph_edges/graph_nodes, providers and table sources.',
      `Enrichments are a context's \`enrichment_tables\`, written with
\`apply_config(kind="context")\` (author-scoped tokens only) as a JSON list
whose entries have the keys of the YAML below. The providers and table sources
registered on this server are under \`sources\` in \`describe_context\`: use
only those names. Before writing a query, read the tables' columns with
\`describe_context(tables=[...])\`; never guess column names.

${READ_FIRST}`,
      ENRICHMENT_ENTRY_REFERENCE,
      `## Providers\n\n${PROVIDER_ENTRY_RULES}`,
      `## Table sources\n\n${TABLE_SOURCE_INTRO}${TABLE_SOURCE_ENTRY_RULES}`,
      enrichmentQueryReference(undefined, undefined, undefined),
    ),
  ]
}
